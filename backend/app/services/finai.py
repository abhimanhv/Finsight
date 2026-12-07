"""Deterministic-first FinAI intent routing, grounded synthesis, and persistence."""

from __future__ import annotations

import http.client
import json
import logging
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from uuid import UUID

from dotenv import dotenv_values
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app import models
from app.services import analytics


logger = logging.getLogger(__name__)

_CURRENCY_AMOUNT = re.compile(
    r"(?:₹\s*|rs\.?\s*)(\d[\d,]*(?:\.\d{1,2})?)",
    re.IGNORECASE,
)
_UNMARKED_AMOUNT = re.compile(r"(?<![\w-])(\d[\d,]{2,}(?:\.\d{1,2})?)(?![\w-])")
_RESPONSE_CURRENCY_AMOUNT = re.compile(
    r"(?:₹\s*|rs\.?\s*|inr\s*)(\d[\d,]*(?:\.\d{1,2})?)|"
    r"(\d[\d,]*(?:\.\d{1,2})?)\s*rupees?",
    re.IGNORECASE,
)
_PII_PATTERNS = (
    (re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE), "[REDACTED_EMAIL]"),
    (re.compile(r"(?<!\d)(?:\+91[\s-]?)?[6-9]\d{9}(?!\d)"), "[REDACTED_PHONE]"),
    (re.compile(r"\b[A-Z0-9._-]{2,64}@[A-Z0-9.-]{2,64}\b", re.IGNORECASE), "[REDACTED_UPI]"),
    (re.compile(r"(?<!\d)\d{10,16}(?!\d)"), "[REDACTED_ACCOUNT]"),
    (re.compile(r"(?<![A-Z0-9])[A-Z]{5}\d{4}[A-Z](?![A-Z0-9])", re.IGNORECASE), "[REDACTED_PAN]"),
    (re.compile(r"(?<!\d)\d{4}[\s-]?\d{4}[\s-]?\d{4}(?!\d)"), "[REDACTED_AADHAAR]"),
)


GEMINI_FUNCTION_DECLARATIONS = [
    {
        "name": "get_cashflow_summary",
        "description": "Get a ledger-grounded cash-flow forecast.",
        "parameters": {
            "type": "object",
            "properties": {"horizon_months": {"type": "integer", "minimum": 1, "maximum": 24}},
        },
    },
    {
        "name": "evaluate_goal_risk",
        "description": "Evaluate goal shortfall risk and deadline slippage.",
        "parameters": {
            "type": "object",
            "properties": {
                "target_goal": {"type": "STRING", "nullable": True},
                "horizon_months": {"type": "integer", "minimum": 1, "maximum": 24},
            },
        },
    },
    {
        "name": "run_stress_simulation",
        "description": "Run a ledger-grounded financial stress simulation.",
        "parameters": {
            "type": "object",
            "properties": {
                "delta_inc": {"type": "number"},
                "delta_exp": {"type": "number"},
                "delta_shock": {"type": "number"},
                "horizon": {"type": "integer", "minimum": 1, "maximum": 24},
                "target_goal": {"type": "STRING", "nullable": True},
            },
        },
    },
    {
        "name": "compute_recourse_plan",
        "description": "Compute proportional budget recourse after a financial shock.",
        "parameters": {
            "type": "object",
            "properties": {
                "target_goal": {"type": "STRING", "nullable": True},
                "delta_inc": {"type": "number"},
                "delta_exp": {"type": "number"},
                "delta_shock": {"type": "number"},
            },
        },
    },
]


def redact_pii_text(text: str) -> str:
    redacted = text or ""
    for pattern, placeholder in _PII_PATTERNS:
        redacted = pattern.sub(placeholder, redacted)
    return redacted


def sanitize_tool_payload(payload: dict) -> dict:
    forbidden = {
        "name",
        "display_name",
        "email",
        "phone",
        "phone_e164",
        "upi_id",
        "upi_vpa",
        "account_number",
        "masked_number",
        "counterparty_name",
        "counterparty_upi_id",
    }

    def visit(value):
        if isinstance(value, dict):
            return {
                key: visit(item)
                for key, item in value.items()
                if key not in forbidden
            }
        if isinstance(value, list):
            return [visit(item) for item in value]
        if isinstance(value, str):
            return redact_pii_text(value)
        return value

    return visit(payload)


def _extract_amount_paise(message: str) -> int | None:
    match = _CURRENCY_AMOUNT.search(message)
    if match is None:
        match = next(
            (
                candidate
                for candidate in _UNMARKED_AMOUNT.finditer(message)
                if not (
                    len(candidate.group(1).replace(",", "").split(".")[0]) == 4
                    and 1900 <= int(candidate.group(1).replace(",", "").split(".")[0]) <= 2099
                )
            ),
            None,
        )
    if match is None:
        return None
    try:
        amount = Decimal(match.group(1).replace(",", ""))
    except InvalidOperation:
        return None
    if amount <= 0:
        return None
    return int(amount * 100)


def classify_finai_intent(message: str) -> dict:
    normalized = message.casefold()
    if any(term in normalized for term in ("afford", "buy", "purchase", "spend on")):
        intent = "affordability"
    elif any(term in normalized for term in ("anomal", "unusual", "suspicious", "outlier")):
        intent = "anomaly"
    elif any(term in normalized for term in ("forecast", "predict", "next month", "upcoming expense")):
        intent = "forecast"
    elif any(term in normalized for term in ("budget", "budgeting", "budget limit")):
        intent = "budget"
    elif any(term in normalized for term in ("goal", "target", "savings goal")):
        intent = "goals"
    elif any(term in normalized for term in ("health score", "financial health", "score")):
        intent = "health_score"
    elif any(term in normalized for term in ("cash flow", "cashflow", "spend", "expense", "income", "save")):
        intent = "cashflow"
    else:
        intent = "overview"
    return {"intent": intent, "amount_paise": _extract_amount_paise(message)}


def format_inr_paise(amount_paise: int) -> str:
    rupees, paise = divmod(abs(int(amount_paise)), 100)
    digits = str(rupees)
    if len(digits) > 3:
        tail = digits[-3:]
        head = digits[:-3]
        groups = []
        while head:
            groups.append(head[-2:])
            head = head[:-2]
        digits = ",".join(reversed(groups)) + "," + tail
    sign = "-" if amount_paise < 0 else ""
    return f"{sign}₹{digits}.{paise:02d}"


def _with_formatted_amounts(value):
    if isinstance(value, dict):
        result = {key: _with_formatted_amounts(item) for key, item in value.items()}
        for key, item in value.items():
            if key.endswith("_paise") and isinstance(item, int) and not isinstance(item, bool):
                result[f"{key[:-6]}_formatted"] = format_inr_paise(item)
        return result
    if isinstance(value, list):
        return [_with_formatted_amounts(item) for item in value]
    return value


def _build_account_snapshot(
    db: Session,
    user_id: UUID | str,
    message: str,
    intent: str,
    amount_paise: int | None,
) -> dict:
    month_key = datetime.now(timezone.utc).strftime("%Y-%m")
    cashflow = analytics.compute_monthly_cashflow(db, user_id, month_key)
    cashflow["category_breakdown"] = sorted(
        cashflow["category_breakdown"],
        key=lambda item: item["amount_paise"],
        reverse=True,
    )

    accounts = db.scalars(
        select(models.Account)
        .where(
            models.Account.user_id == str(user_id),
            models.Account.is_active.is_(True),
        )
        .order_by(models.Account.name)
    ).all()
    account_ids = [account.id for account in accounts]
    account_balances: dict[str, int] = {}
    if account_ids:
        signed_amount = case(
            (models.LedgerEntry.direction == models.LedgerDirection.CREDIT, models.LedgerEntry.amount_paise),
            else_=-models.LedgerEntry.amount_paise,
        )
        balance_rows = db.execute(
            select(models.LedgerEntry.account_id, func.coalesce(func.sum(signed_amount), 0))
            .join(models.Transaction, models.Transaction.id == models.LedgerEntry.transaction_id)
            .where(
                models.LedgerEntry.account_id.in_(account_ids),
                models.Transaction.user_id == str(user_id),
                models.Transaction.status == models.TransactionStatus.POSTED,
            )
            .group_by(models.LedgerEntry.account_id)
        ).all()
        account_balances = {account_id: int(balance) for account_id, balance in balance_rows}

    account_snapshot = [
        {
            "name": account.name,
            "account_type": account.account_type.value,
            "currency": account.currency,
            "balance_paise": account_balances.get(account.id, 0),
        }
        for account in accounts
    ]
    liquid_types = {
        models.AccountType.SAVINGS,
        models.AccountType.CURRENT,
        models.AccountType.WALLET,
    }
    total_liquid = sum(
        account_balances.get(account.id, 0)
        for account in accounts
        if account.account_type in liquid_types
    )

    budgets = db.scalars(
        select(models.Budget)
        .where(
            models.Budget.user_id == str(user_id),
            models.Budget.month_key == month_key,
        )
        .order_by(models.Budget.category_name)
    ).all()
    category_spend = {
        item["category"].casefold(): item["amount_paise"]
        for item in cashflow["category_breakdown"]
    }
    budget_snapshot = []
    for budget in budgets:
        spent = category_spend.get(budget.category_name.casefold(), 0)
        budget_snapshot.append(
            {
                "category_name": budget.category_name,
                "limit_paise": budget.limit_paise,
                "spent_paise": spent,
                "remaining_paise": budget.limit_paise - spent,
                "utilization_pct": round(spent * 100 / budget.limit_paise, 2),
            }
        )

    recurring_bills = db.scalars(
        select(models.RecurringExpense)
        .where(
            models.RecurringExpense.user_id == str(user_id),
            models.RecurringExpense.is_active.is_(True),
            models.RecurringExpense.next_due_date >= datetime.now(timezone.utc).date(),
        )
        .order_by(models.RecurringExpense.next_due_date, models.RecurringExpense.title)
    ).all()
    recurring_snapshot = [
        {
            "title": item.title,
            "category_name": item.category_name,
            "amount_paise": item.amount_paise,
            "cadence": item.cadence,
            "next_due_date": item.next_due_date.isoformat(),
        }
        for item in recurring_bills
    ]

    goal_evaluations = {
        str(item["goal_id"]): item
        for item in analytics.evaluate_goals_feasibility(
            db, user_id, cashflow["net_savings_paise"]
        )
    }
    active_goals = db.scalars(
        select(models.SavingsGoal)
        .where(
            models.SavingsGoal.user_id == str(user_id),
            func.lower(models.SavingsGoal.status) == "active",
        )
        .order_by(models.SavingsGoal.created_at)
    ).all()
    goals_snapshot = []
    for goal in active_goals:
        evaluation = goal_evaluations[str(goal.id)]
        goals_snapshot.append(
            {
                "goal_id": str(goal.id),
                "name": goal.name,
                "current_paise": goal.current_paise,
                "target_paise": goal.target_paise,
                "remaining_paise": evaluation["remaining_paise"],
                "progress_pct": evaluation["progress_pct"],
                "feasibility": evaluation["feasibility"],
                "months_to_target_at_current_pace": evaluation[
                    "months_to_target_at_current_pace"
                ],
            }
        )

    anomaly_data = analytics.detect_spending_anomalies(db, user_id)
    anomaly_items = sorted(
        anomaly_data["anomalies"],
        key=lambda item: item["amount_paise"],
        reverse=True,
    )
    anomalies = {
        "status": anomaly_data["status"],
        "count": len(anomaly_items),
        "anomalies": [],
    }
    for item in anomaly_items[:5]:
        grounded_item = {**item, "transaction_id": str(item["transaction_id"])}
        grounded_item["reason"] = re.sub(
            r"the IQR upper fence of \d+ paise",
            "the IQR upper fence",
            grounded_item["reason"],
        )
        anomalies["anomalies"].append(grounded_item)

    forecast = analytics.forecast_next_month_expenses(db, user_id)
    forecast_snapshot = {
        **forecast,
        "low_estimate_paise": forecast.get("low_estimate_paise"),
        "high_estimate_paise": forecast.get("high_estimate_paise"),
        "trend_direction": forecast.get("trend_direction", forecast["status"]),
    }
    health_score = analytics.compute_financial_health_score(db, user_id, month_key)
    recorded_transaction_count = int(
        db.scalar(
            select(func.count(models.Transaction.id)).where(
                models.Transaction.user_id == str(user_id),
                models.Transaction.status == models.TransactionStatus.POSTED,
            )
        )
        or 0
    )

    metrics = {
        "month_key": month_key,
        "accounts": account_snapshot,
        "total_liquid_paise": total_liquid,
        "recorded_transaction_count": recorded_transaction_count,
        "cashflow": cashflow,
        "budgets": budget_snapshot,
        "recurring_bills": recurring_snapshot,
        "goals": goals_snapshot,
        "anomalies": anomalies,
        "forecast": forecast_snapshot,
        "health_score": health_score,
    }
    if amount_paise is not None:
        category, _ = analytics.auto_categorize_text(message)
        metrics["purchase_impact"] = analytics.simulate_purchase_impact(
            db,
            user_id,
            amount_paise,
            category,
            "Planned Purchase",
        )
    if intent == "affordability":
        metrics["required_amount_provided"] = amount_paise is not None
    return _with_formatted_amounts(metrics)


def build_grounded_metrics(
    db: Session,
    user_id: UUID | str,
    intent: str,
    amount_paise: int | None = None,
    message: str = "",
) -> dict:
    amount_paise = amount_paise if amount_paise is not None else _extract_amount_paise(message)
    return _build_account_snapshot(db, user_id, message, intent, amount_paise)


def _explain(intent: str, metrics: dict) -> str:
    if intent == "cashflow":
        cashflow = metrics["cashflow"]
        return (
            f"For {cashflow['month_key']}, recorded inflow is {cashflow['inflow_formatted']}, "
            f"outflow is {cashflow['outflow_formatted']}, and net savings are "
            f"{cashflow['net_savings_formatted']} ({cashflow['savings_rate_pct']}% savings rate)."
        )
    if intent == "anomaly":
        data = metrics["anomalies"]
        if data["status"] == "insufficient_data":
            return "There are not enough recent debit transactions to assess spending anomalies."
        if not data["anomalies"]:
            return "No recent debit transactions exceeded the deterministic anomaly thresholds."
        details = "; ".join(
            f"{item['title']}: {item['amount_formatted']} ({item['reason']})"
            for item in data["anomalies"][:3]
        )
        return f"Potential unusual spending was detected: {details}."
    if intent == "forecast":
        forecast = metrics["forecast"]
        if forecast["status"] == "insufficient_data":
            return (
                f"There is not enough monthly history for a trend forecast. "
                f"The current-month outflow baseline is {forecast['predicted_outflow_formatted']}."
            )
        return (
            f"The deterministic next-month outflow estimate is {forecast['predicted_outflow_formatted']} "
            f"({forecast['low_estimate_formatted']} to {forecast['high_estimate_formatted']}), "
            f"with a {forecast['trend_direction']} trend."
        )
    if intent == "budget":
        budgets = metrics["budgets"]
        if not budgets:
            return f"No budgets are set for {metrics['month_key']}."
        details = "; ".join(
            f"{item['category_name']}: {item['spent_formatted']} spent of "
            f"{item['limit_formatted']} limit"
            for item in budgets
        )
        return f"Current-month budget totals: {details}."
    if intent == "goals":
        goals = metrics["goals"]
        if not goals:
            return "There are no active savings goals to evaluate."
        details = "; ".join(
            f"{goal['name']}: {goal['progress_pct']}% complete, "
            f"{goal['remaining_formatted']} remaining ({goal['feasibility']})"
            for goal in goals
        )
        return f"Goal progress based on current monthly savings: {details}."
    if intent == "health_score":
        score = metrics["health_score"]
        return (
            f"Your deterministic financial health score is {score['total_score']} out of 100 "
            f"({score['grade']}). The score includes savings, budgets, liquidity, and spending stability."
        )
    if intent == "affordability":
        if not metrics["required_amount_provided"]:
            return "Tell me the purchase amount so I can compare it with your liquid balance and budget."
        purchase = metrics["purchase_impact"]
        budget = purchase["budget_impact"]
        budget_note = (
            f" The purchase would exceed the category budget by {budget['breach_amount_formatted']}."
            if budget["breaches_budget"]
            else " The purchase would not exceed the available category budget."
            if budget["has_budget"]
            else " No budget is set for this category."
        )
        return (
            f"A {purchase['amount_formatted']} planned purchase leaves "
            f"{purchase['post_purchase_liquid_formatted']} in liquid accounts. "
            f"{purchase['recommendation']}{budget_note}"
        )

    cashflow = metrics["cashflow"]
    score = metrics["health_score"]
    forecast = metrics["forecast"]
    return (
        f"For {cashflow['month_key']}, inflow is {cashflow['inflow_formatted']} and outflow is "
        f"{cashflow['outflow_formatted']}. The financial health score is {score['total_score']} "
        f"({score['grade']}); the next-month outflow estimate is "
        f"{forecast['predicted_outflow_formatted']}."
    )


def _explain_for_message(intent: str, metrics: dict, message: str) -> str:
    normalized_message = message.casefold().replace("’", "'")
    if any(
        phrase in normalized_message
        for phrase in ("don't message", "do not message", "stop messaging")
    ):
        return "Of course. I'll keep it brief and be here whenever you need me."
    has_empty_ledger = (
        metrics["total_liquid_paise"] == 0
        and metrics["recorded_transaction_count"] == 0
    )
    if any(
        phrase in normalized_message
        for phrase in ("breakfast", "lunch", "dinner", "had a meal", "had coffee")
    ):
        food_budget = next(
            (
                item
                for item in metrics["budgets"]
                if item["category_name"].casefold() == "food"
            ),
            None,
        )
        if food_budget:
            ledger_note = (
                "Your account has no recorded transactions yet. "
                if has_empty_ledger
                else ""
            )
            return (
                f"Hope you enjoyed it! {ledger_note}Your Food budget is at "
                f"{food_budget['spent_formatted']} spent of "
                f"{food_budget['limit_formatted']} this month."
            )
        if has_empty_ledger:
            return (
                "Your account has no recorded transactions yet. I can help track that expense "
                "if you'd like, or you can try a what-if purchase scenario."
            )
        return "Hope you enjoyed it! I can help track the expense if you'd like."
    if has_empty_ledger:
        if intent == "affordability":
            return (
                "Your account has no recorded transactions yet. "
                f"{_explain(intent, metrics)}"
            )
        return (
            "Your account has no recorded transactions yet. Add a transaction to get started, "
            "or ask me to test a what-if purchase scenario."
        )
    return _explain(intent, metrics)


FREE_TIER_MODELS: list[str] = [
    "gemini-3.8-flash",
    "gemini-3.5-flash",
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemma-4-26b-a4b-it",
]

FINAI_RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "headline": {
            "type": "string",
            "description": "Clear 1-sentence direct answer",
        },
        "explanation": {
            "type": "string",
            "description": "Helpful, natural financial coaching grounded in the verified tool payload",
        },
        "action_steps": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Concrete, practical recommendations",
        },
        "cited_metrics": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "field": {"type": "string"},
                    "value": {"type": "number"},
                },
                "required": ["field", "value"],
            },
            "description": "Array of objects binding numeric claims to exact Tier-3 payload keys",
        },
    },
    "required": ["headline", "explanation", "action_steps", "cited_metrics"],
}


def get_free_tier_fallback_models(primary_model: str | None = None) -> list[str]:
    if not primary_model:
        return list(FREE_TIER_MODELS)
    if primary_model in FREE_TIER_MODELS:
        return [primary_model] + [m for m in FREE_TIER_MODELS if m != primary_model]
    return [primary_model]



def _gemini_configuration() -> tuple[str | None, str]:
    env_path = Path(__file__).resolve().parents[2] / ".env"
    env_values = dotenv_values(env_path) if env_path.exists() else {}
    api_key = os.getenv("GEMINI_API_KEY") or env_values.get("GEMINI_API_KEY")
    model = (
        os.getenv("GEMINI_MODEL")
        or env_values.get("GEMINI_MODEL")
        or "gemini-3.8-flash"
    ).strip() or "gemini-3.8-flash"
    return (api_key.strip() if api_key and api_key.strip() else None, model)


def _grounded_currency_amounts(metrics: dict) -> set[int]:
    amounts: set[int] = set()

    def visit(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if key.endswith("_paise") and isinstance(item, int) and not isinstance(item, bool):
                    amounts.add(item)
                visit(item)
        elif isinstance(value, list):
            for item in value:
                visit(item)

    visit(metrics)
    return amounts


def _response_is_grounded(response_text: str, metrics: dict) -> bool:
    if (
        metrics["total_liquid_paise"] == 0
        and metrics["recorded_transaction_count"] == 0
        and "no recorded transactions" not in response_text.casefold()
    ):
        return False
    allowed_amounts = _grounded_currency_amounts(metrics)
    for match in _RESPONSE_CURRENCY_AMOUNT.finditer(response_text):
        amount_text = next(group for group in match.groups() if group is not None)
        try:
            amount_paise = int(Decimal(amount_text.replace(",", "")) * 100)
        except (InvalidOperation, ValueError):
            return False
        if amount_paise not in allowed_amounts:
            return False
    return True


def render_structured_response_to_markdown(data: dict) -> str:
    headline = (data.get("headline") or "").strip()
    explanation = (data.get("explanation") or "").strip()
    action_steps = data.get("action_steps") or []

    sections: list[str] = []
    if headline:
        headline_clean = headline
        if not (headline_clean.startswith("**") and headline_clean.endswith("**")):
            headline_clean = f"**{headline_clean}**"
        sections.append(headline_clean)
    if explanation:
        sections.append(explanation)
    if action_steps and isinstance(action_steps, list):
        cleaned_steps: list[str] = []
        for step in action_steps:
            if not step:
                continue
            step_text = str(step).strip()
            step_text = re.sub(
                r"^(?:[\*\-\•]|\d+[\.\)]|\bstep\s*\d+[\:\.\)]?)\s*",
                "",
                step_text,
                flags=re.IGNORECASE,
            ).strip()
            if step_text:
                cleaned_steps.append(f"* {step_text}")
        if cleaned_steps:
            sections.append("\n".join(cleaned_steps))

    return "\n\n".join(sections)


def _parse_structured_json(text: str) -> dict | None:
    if not text or not isinstance(text, str):
        return None
    raw = text.strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*", "", raw, flags=re.IGNORECASE)
        raw = re.sub(r"\s*```$", "", raw)
        raw = raw.strip()
    try:
        data = json.loads(raw)
        if isinstance(data, dict):
            return data
    except Exception:
        match = re.search(r"\{.*\}", raw, re.DOTALL)
        if match:
            try:
                data = json.loads(match.group(0))
                if isinstance(data, dict):
                    return data
            except Exception:
                pass
    return None


def _is_structured_response(obj: Any) -> bool:
    if isinstance(obj, dict):
        return any(k in obj for k in ("headline", "explanation", "action_steps", "cited_metrics"))
    return False


def _collect_field_values(payload: dict) -> dict[str, list[float]]:
    field_map: dict[str, list[float]] = {}

    def visit(obj, prefix=""):
        if isinstance(obj, dict):
            for k, v in obj.items():
                k_clean = str(k).casefold().strip()
                path = f"{prefix}.{k_clean}" if prefix else k_clean
                visit(v, path)
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    val = float(v)
                    field_map.setdefault(k_clean, []).append(val)
                    field_map.setdefault(path, []).append(val)
        elif isinstance(obj, list):
            for item in obj:
                visit(item, prefix)
        elif isinstance(obj, (int, float)) and not isinstance(obj, bool):
            if prefix:
                field_map.setdefault(prefix, []).append(float(obj))

    visit(payload)
    return field_map


def _numeric_match(val1: float, val2: float) -> bool:
    if abs(val1 - val2) <= 1e-2:
        return True
    if val2 != 0 and (abs(val1 - val2 / 100.0) <= 1e-2 or abs(val1 - val2 * 100.0) <= 1e-2):
        return True
    if val2 != 0 and (abs(val1 - val2 / 100000.0) <= 1e-2 or abs(val1 - val2 * 100000.0) <= 1e-2):
        return True
    if val2 != 0 and (abs(val1 - val2 / 10000000.0) <= 1e-2 or abs(val1 - val2 * 10000000.0) <= 1e-2):
        return True
    if val2 != 0 and (abs(val1 - val2 / 1000.0) <= 1e-2 or abs(val1 - val2 * 1000.0) <= 1e-2):
        return True
    return False


def verify_cited_metric(
    field: str,
    value: float | int,
    verified_payload: dict,
    prompt_allowlist: set[float],
) -> bool:
    try:
        val = float(value)
    except (ValueError, TypeError):
        return False

    for p_val in prompt_allowlist:
        if _numeric_match(val, p_val):
            return True

    if not field or not isinstance(field, str):
        return False

    field_map = _collect_field_values(verified_payload)
    field_clean = field.casefold().strip()

    candidate_keys: set[str] = set()
    for k in field_map:
        if (
            k == field_clean
            or k.endswith(f".{field_clean}")
            or field_clean.endswith(f".{k}")
            or (field_clean.endswith("_paise") and k == field_clean[:-6])
            or (k.endswith("_paise") and field_clean == k[:-6])
            or (field_clean.endswith("_inr") and k == field_clean[:-4])
            or (k.endswith("_inr") and field_clean == k[:-4])
            or (field_clean.endswith("_pct") and k == field_clean[:-4])
            or (k.endswith("_pct") and field_clean == k[:-4])
        ):
            candidate_keys.add(k)

    for k in candidate_keys:
        for expected in field_map[k]:
            if _numeric_match(val, expected):
                return True

    for k, values in field_map.items():
        if field_clean in k or k in field_clean:
            for expected in values:
                if _numeric_match(val, expected):
                    return True

    return False


def extract_normalized_numbers(text: str) -> list[float]:
    text = text or ""
    values: list[float] = []

    percent_matches = list(re.finditer(r"([\d][\d,]*(?:\.\d+)?)\s*%", text, re.IGNORECASE))
    for match in percent_matches:
        number = float(match.group(1).replace(",", ""))
        values.extend([number, number / 100.0])

    lakh_matches = list(re.finditer(r"\b([\d][\d,]*(?:\.\d+)?)\s*(lakh|lakhs)\b", text, re.IGNORECASE))
    for match in lakh_matches:
        values.append(float(match.group(1).replace(",", "")) * 100000.0)

    crore_matches = list(re.finditer(r"\b([\d][\d,]*(?:\.\d+)?)\s*cr(?:ore|ores)?\b", text, re.IGNORECASE))
    for match in crore_matches:
        values.append(float(match.group(1).replace(",", "")) * 10000000.0)

    k_matches = list(re.finditer(r"\b([\d][\d,]*(?:\.\d+)?)\s*k\b", text, re.IGNORECASE))
    for match in k_matches:
        values.append(float(match.group(1).replace(",", "")) * 1000.0)

    currency_matches = list(re.finditer(
        r"(?:₹|rs\.?|inr\s*)\s*([\d][\d,]*(?:\.\d+)?)",
        text,
        re.IGNORECASE,
    ))
    for match in currency_matches:
        values.append(float(match.group(1).replace(",", "")))

    span_mask = [False] * len(text)
    special_matches = (
        list(percent_matches)
        + lakh_matches
        + crore_matches
        + k_matches
        + currency_matches
    )
    for match in special_matches:
        span_mask[match.start():match.end()] = [True] * (match.end() - match.start())
    for match in re.finditer(r"(?<![\w])([\d][\d,]*(?:\.\d+)?)(?![\w])", text):
        if any(span_mask[match.start():match.end()]):
            continue
        values.append(float(match.group(1).replace(",", "")))
    return values


def _prompt_origin_allowlist(query: str) -> set[float]:
    values = set(extract_normalized_numbers(query))
    for match in re.finditer(r"\b(\d+(?:\.\d+)?)\s*(months?|years?|days?)\b", query or "", re.IGNORECASE):
        values.add(float(match.group(1)))
    return values


def _verified_numeric_allowlist(payload: dict) -> set[float]:
    allowed: set[float] = set()

    def visit(value):
        if isinstance(value, dict):
            for key, item in value.items():
                visit(item)
                if key.endswith("_paise") and isinstance(item, int) and not isinstance(item, bool):
                    allowed.add(float(item))
                    allowed.add(round(item / 100.0, 2))
                    allowed.add(round(item / 100000.0, 4))
                    allowed.add(round(item / 10000000.0, 4))
                elif (
                    (key.endswith("_pct") or "rate" in key or "utilization" in key or "progress" in key)
                    and isinstance(item, (int, float))
                    and not isinstance(item, bool)
                ):
                    allowed.add(float(item))
                    allowed.add(round(float(item) / 100.0, 4))
                elif isinstance(item, str):
                    for m in re.finditer(r"\b(19\d\d|20\d\d)\b", item):
                        allowed.add(float(m.group(1)))
        elif isinstance(value, list):
            for item in value:
                visit(item)
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            allowed.add(float(value))
            if 0.0 <= float(value) <= 1.0:
                allowed.add(round(float(value) * 100.0, 2))

    visit(payload)
    return allowed


def audit_numeric_response(
    response: str | dict,
    verified_payload: dict,
    prompt_allowlist: set[float],
) -> list[float]:
    parsed = None
    if isinstance(response, dict):
        parsed = response if _is_structured_response(response) else None
    elif isinstance(response, str):
        parsed = _parse_structured_json(response)
        if parsed and not _is_structured_response(parsed):
            parsed = None

    if parsed is not None:
        mismatches: list[float] = []
        cited_metrics = parsed.get("cited_metrics", [])
        if not isinstance(cited_metrics, list):
            cited_metrics = []

        verified_values: set[float] = set()
        for item in cited_metrics:
            if not isinstance(item, dict):
                continue
            field = item.get("field", "")
            val = item.get("value")
            if val is None or not isinstance(val, (int, float)) or isinstance(val, bool):
                continue
            num_val = float(val)
            if verify_cited_metric(field, num_val, verified_payload, prompt_allowlist):
                verified_values.add(num_val)
                verified_values.add(round(num_val / 100.0, 2))
                verified_values.add(round(num_val * 100.0, 2))
                verified_values.add(round(num_val / 100000.0, 4))
                verified_values.add(round(num_val * 100000.0, 2))
            else:
                mismatches.append(num_val)

        allowed = _verified_numeric_allowlist(verified_payload) | prompt_allowlist | verified_values

        headline = str(parsed.get("headline") or "")
        explanation = str(parsed.get("explanation") or "")
        action_steps = parsed.get("action_steps") or []
        if isinstance(action_steps, list):
            cleaned_steps = []
            for s in action_steps:
                s_clean = re.sub(
                    r"^(?:[\*\-\•]|\d+[\.\)]|\bstep\s*\d+[\:\.\)]?)\s*",
                    "",
                    str(s),
                    flags=re.IGNORECASE,
                )
                cleaned_steps.append(s_clean)
            steps_text = " ".join(cleaned_steps)
        else:
            steps_text = str(action_steps)

        combined_text = f"{headline} {explanation} {steps_text}"
        for number in extract_normalized_numbers(combined_text):
            if not any(abs(number - expected) <= 1e-2 for expected in allowed):
                mismatches.append(number)

        return mismatches

    allowed = _verified_numeric_allowlist(verified_payload)
    mismatches: list[float] = []
    text_to_audit = response if isinstance(response, str) else json.dumps(response)
    for number in extract_normalized_numbers(text_to_audit):
        if not any(abs(number - expected) <= 1e-2 for expected in allowed | prompt_allowlist):
            mismatches.append(number)
    return mismatches



def _execute_tier3_tool(db: Session, user_id: UUID | str, name: str, arguments: dict) -> dict:
    arguments = arguments or {}
    if name == "get_cashflow_summary":
        horizon = max(1, min(24, int(arguments.get("horizon_months", 6))))
        projection = analytics.forecast_multi_horizon_cashflow(db, user_id, horizon_months=horizon)
        goals = db.scalars(
            select(models.SavingsGoal).where(
                models.SavingsGoal.user_id == str(user_id),
                func.lower(models.SavingsGoal.status) == "active",
            )
        ).all()
        allocation = analytics.simulate_priority_goal_allocation(projection, goals)
        return sanitize_tool_payload({"forecast": projection, "goal_allocation": allocation})

    if name == "evaluate_goal_risk":
        horizon = max(1, min(24, int(arguments.get("horizon_months", 12))))
        target = arguments.get("target_goal")
        projection = analytics.forecast_multi_horizon_cashflow(db, user_id, horizon_months=horizon)
        goals = db.scalars(
            select(models.SavingsGoal).where(
                models.SavingsGoal.user_id == str(user_id),
                func.lower(models.SavingsGoal.status) == "active",
            )
        ).all()
        if target:
            goals = [
                goal for goal in goals
                if str(target).casefold() in goal.name.casefold()
                or str(goal.id) == str(target)
            ]
        return sanitize_tool_payload(
            {"goal_allocation": analytics.simulate_priority_goal_allocation(projection, goals)}
        )

    if name in {"run_stress_simulation", "compute_recourse_plan"}:
        horizon = max(1, min(24, int(arguments.get("horizon", arguments.get("horizon_months", 6)))))
        delta_shock_rupees = float(arguments.get("delta_shock", 0.0))
        target = arguments.get("target_goal")
        result = analytics.run_shock_stress_simulation(
            db,
            user_id,
            delta_inc=float(arguments.get("delta_inc", 0.0)),
            delta_exp=float(arguments.get("delta_exp", 0.0)),
            delta_shock_paise=int(round(delta_shock_rupees * 100)),
            horizon_months=horizon,
            target_goal_id=target if target and str(target).isdigit() else None,
        )
        verified = {
            "liquidity_runway_months": result["liquidity_runway_months"],
            "goal_shortfall_risk": {
                row["goal_id"]: row["shortfall_risk_index"] for row in result["goals"]
            },
            "recourse_plan_paise": result["proportional_category_cuts_paise"],
            "required_monthly_recovery_paise": result["delta_r_required_paise"],
            "max_recoverable_capacity_paise": sum(result["cut_bounds"].values()),
            "infeasible_via_cuts": result["infeasible_via_cuts"],
            "delta_shock_inr": delta_shock_rupees,
            "delta_shock_paise": int(round(delta_shock_rupees * 100)),
        }
        return sanitize_tool_payload(verified)

    return {}


def _deterministic_tool_payload(
    db: Session,
    user_id: UUID | str,
    intent: str,
    message: str,
) -> dict:
    amount_match = _extract_amount_paise(message)
    if intent in {"cashflow", "forecast", "health_score", "overview"}:
        horizon = 6 if intent == "forecast" else 12
        forecast = analytics.forecast_multi_horizon_cashflow(
            db,
            user_id,
            horizon_months=horizon,
        )
        goals = db.scalars(
            select(models.SavingsGoal).where(
                models.SavingsGoal.user_id == str(user_id),
                func.lower(models.SavingsGoal.status) == "active",
            )
        ).all()
        allocation = analytics.simulate_priority_goal_allocation(forecast, goals)
        return {
            "get_cashflow_summary": sanitize_tool_payload(
                {"forecast": forecast, "goal_allocation": allocation}
            )
        }
    if intent in {"goals", "affordability"}:
        horizon = 12
        forecast = analytics.forecast_multi_horizon_cashflow(db, user_id, horizon_months=horizon)
        goals = db.scalars(
            select(models.SavingsGoal).where(
                models.SavingsGoal.user_id == str(user_id),
                func.lower(models.SavingsGoal.status) == "active",
            )
        ).all()
        return {
            "evaluate_goal_risk": sanitize_tool_payload(
                {"goal_allocation": analytics.simulate_priority_goal_allocation(forecast, goals)}
            )
        }
    if intent in {"anomaly", "budget"}:
        return {
            "get_cashflow_summary": sanitize_tool_payload(
                {"cashflow_summary": build_grounded_metrics(db, user_id, intent, amount_match, message)}
            )
        }
    if "stress" in message.casefold() or "shock" in message.casefold():
        rupees = amount_match / 100 if amount_match is not None else 0.0
        return {
            "run_stress_simulation": _execute_tier3_tool(
                db,
                user_id,
                "run_stress_simulation",
                {"delta_shock": rupees, "horizon": 6},
            )
        }
    return {
        "get_cashflow_summary": sanitize_tool_payload(
            {"cashflow_summary": build_grounded_metrics(db, user_id, intent, amount_match, message)}
        )
    }


def _deterministic_tool_template(intent: str, verified_payload: dict) -> str:
    legacy = verified_payload.get("legacy_metrics", {})
    cashflow = legacy.get("cashflow", {})
    if (
        legacy.get("total_liquid_paise") == 0
        and legacy.get("recorded_transaction_count") == 0
    ):
        if intent == "affordability":
            return "Your account has no recorded transactions yet. " + _explain(intent, legacy)
        return (
            "Your account has no recorded transactions yet. Add a transaction to get started, "
            "or ask me to test a what-if purchase scenario."
        )
    if intent in {"cashflow", "forecast", "overview", "health_score"}:
        if cashflow:
            return _explain(intent, legacy)
    if intent in {"goals", "affordability"}:
        tool = verified_payload.get("evaluate_goal_risk", {})
        allocation = tool.get("goal_allocation", {})
        goals = allocation.get("goals", []) if allocation else []
        if goals:
            details = "; ".join(
                f"{goal.get('name', 'Goal')}: {goal.get('risk_tier', 'Unknown')} "
                f"risk ({goal.get('shortfall_risk_index', 0):.2f})"
                for goal in goals
            )
            return f"Goal risk assessment: {details}."
    if "run_stress_simulation" in verified_payload:
        stress = verified_payload["run_stress_simulation"]
        runway = stress.get("liquidity_runway_months")
        runway_text = "solvent across the horizon" if runway is None else f"month {runway}"
        return f"The stress test indicates liquidity runway through {runway_text}."
    return _explain(intent, legacy) if legacy else "I need more ledger data to provide a verified result."


def load_recent_conversation_history(
    db: Session | None,
    user_id: UUID | str | None,
    limit: int = 6,
) -> list[models.FinAIChatMessage]:
    """Load the last N messages (user and assistant) from finai_chat_messages in chronological order."""
    if db is None or user_id is None:
        return []
    try:
        messages = list(
            db.scalars(
                select(models.FinAIChatMessage)
                .where(models.FinAIChatMessage.user_id == str(user_id))
                .order_by(models.FinAIChatMessage.created_at.desc(), models.FinAIChatMessage.id.desc())
                .limit(limit)
            ).all()
        )
        return list(reversed(messages))
    except Exception as error:
        logger.warning("Failed to load FinAI conversation history: %s", error)
        return []


def build_multi_turn_contents(
    history: list[models.FinAIChatMessage],
    current_user_message: str,
) -> list[dict]:
    """Build alternating user/model contents list for Gemini API multi-turn memory."""
    contents: list[dict] = []
    for prior_message in history:
        role = "model" if prior_message.role == "assistant" else "user"
        if not contents and role == "model":
            continue
        text = (prior_message.content or "").strip()
        if not text:
            continue
        if role == "user":
            text = redact_pii_text(text)
        if contents and contents[-1]["role"] == role:
            contents[-1]["parts"].append({"text": text})
        else:
            contents.append({"role": role, "parts": [{"text": text}]})

    scrubbed = redact_pii_text(current_user_message).strip()
    if contents and contents[-1]["role"] == "user":
        contents[-1]["parts"].append({"text": scrubbed})
    else:
        contents.append({"role": "user", "parts": [{"text": scrubbed}]})

    return contents



def _gemini_request(
    api_key: str,
    model: str,
    system_instruction: str,
    contents: list[dict],
    temperature: float,
    tool_declarations: list[dict] | None = None,
    response_mime_type: str | None = None,
    response_schema: dict | None = None,
    max_output_tokens: int | None = None,
    fallback_models: list[str] | None = None,
) -> dict | None:
    candidate_models = (
        fallback_models
        if fallback_models is not None
        else get_free_tier_fallback_models(model)
    )

    for current_model in candidate_models:
        request_payload: dict = {
            "systemInstruction": {"parts": [{"text": system_instruction}]},
            "contents": contents,
            "generationConfig": {"temperature": temperature},
        }
        if max_output_tokens is not None:
            request_payload["generationConfig"]["maxOutputTokens"] = max_output_tokens
        if response_mime_type:
            request_payload["generationConfig"]["responseMimeType"] = response_mime_type
        if response_schema:
            request_payload["generationConfig"]["responseSchema"] = response_schema
        if tool_declarations:
            request_payload["tools"] = [{"functionDeclarations": tool_declarations}]

        endpoint = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{urllib.parse.quote(current_model, safe='')}:generateContent?"
            + urllib.parse.urlencode({"key": api_key})
        )
        request = urllib.request.Request(
            endpoint,
            data=json.dumps(request_payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                result = json.loads(response.read().decode("utf-8"))
                if isinstance(result, dict):
                    result["_model_used"] = current_model
                return result
        except urllib.error.HTTPError as error:
            if error.code in (429, 503):
                logger.warning(
                    "FinAI Gemini request to %s failed with HTTP %d; trying next free-tier model.",
                    current_model,
                    error.code,
                )
                continue
            logger.warning(
                "FinAI Gemini request to %s failed with HTTP %d; using deterministic fallback.",
                current_model,
                error.code,
            )
            return None
        except (
            urllib.error.URLError,
            http.client.HTTPException,
            TimeoutError,
            OSError,
            json.JSONDecodeError,
            UnicodeDecodeError,
        ) as error:
            logger.warning("FinAI Gemini request failed (%s); using deterministic fallback.", type(error).__name__)
            return None

    logger.warning("All free-tier fallback models failed with HTTP 429/503; using deterministic fallback.")
    return None


def _extract_response_text(result: dict | None) -> str:
    candidates = result.get("candidates") if isinstance(result, dict) else None
    first = candidates[0] if isinstance(candidates, list) and candidates else None
    content = first.get("content") if isinstance(first, dict) else None
    parts = content.get("parts") if isinstance(content, dict) else None
    if not isinstance(parts, list):
        return ""
    return "".join(
        part["text"]
        for part in parts
        if isinstance(part, dict) and isinstance(part.get("text"), str)
    ).strip()


def _extract_tool_calls(result: dict | None) -> list[dict]:
    candidates = result.get("candidates") if isinstance(result, dict) else None
    first = candidates[0] if isinstance(candidates, list) and candidates else None
    content = first.get("content") if isinstance(first, dict) else None
    parts = content.get("parts") if isinstance(content, dict) else None
    calls: list[dict] = []
    if not isinstance(parts, list):
        return calls
    for part in parts:
        if not isinstance(part, dict):
            continue
        function_call = part.get("functionCall")
        if isinstance(function_call, dict) and isinstance(function_call.get("name"), str):
            calls.append({
                "name": function_call["name"],
                "arguments": function_call.get("args", {}) if isinstance(function_call.get("args", {}), dict) else {},
            })
    return calls


def _two_pass_gemini_orchestration(
    db: Session | None,
    user_id: UUID | str | None,
    scrubbed_query: str,
    original_query: str,
    legacy_metrics: dict,
    verified_payload: dict,
    model: str,
    api_key: str,
) -> dict:
    history = load_recent_conversation_history(db, user_id, limit=6)
    tool_contents = build_multi_turn_contents(history, scrubbed_query)

    tool_result = _gemini_request(
        api_key,
        model,
        "Choose one or more available FinSight tools. Do not answer numerically in this pass.",
        tool_contents,
        0.0,
        tool_declarations=GEMINI_FUNCTION_DECLARATIONS,
    )
    active_model = (
        tool_result.get("_model_used")
        if isinstance(tool_result, dict) and tool_result.get("_model_used")
        else model
    )

    tool_calls = _extract_tool_calls(tool_result)
    tools_used: list[str] = []
    execution_payload: dict = {}
    if not tool_calls:
        for name in (key for key in verified_payload if key not in {"legacy_metrics"}):
            if name in {
                "get_cashflow_summary",
                "evaluate_goal_risk",
                "run_stress_simulation",
                "compute_recourse_plan",
            }:
                tools_used.append(name)
    else:
        for call in tool_calls:
            name = call["name"]
            if name not in {
                "get_cashflow_summary",
                "evaluate_goal_risk",
                "run_stress_simulation",
                "compute_recourse_plan",
            }:
                continue
            tools_used.append(name)
            if db is not None and user_id is not None:
                execution_payload[name] = sanitize_tool_payload(
                    _execute_tier3_tool(db, user_id, name, call["arguments"])
                )

    if not execution_payload:
        for name in tools_used:
            if name in {"get_cashflow_summary", "evaluate_goal_risk"}:
                execution_payload[name] = verified_payload.get(name, {})
            elif name in {"run_stress_simulation", "compute_recourse_plan"}:
                execution_payload[name] = verified_payload.get(name, {})

    synthesis_payload = sanitize_tool_payload(
        {"tier3_verified": execution_payload, "legacy_metrics": legacy_metrics}
    )
    prompt_allowlist = _prompt_origin_allowlist(original_query)
    mismatch: list[float] = []
    retries = 0

    synthesis_contents = build_multi_turn_contents(history, scrubbed_query)

    for attempt in range(3):
        mismatch_instruction = (
            ""
            if not mismatch
            else " Correct these mismatches exactly and remove unsupported numbers: "
            + ", ".join(str(value) for value in mismatch)
        )
        system_instruction = (
            "You are FinAI, an expert and empathetic personal financial coach for Indian users. "
            "Deliver a high-quality, conversational, schema-audited response strictly grounded in the verified Tier 3 data below. "
            "Return JSON matching the schema with: "
            "1. 'headline': A clear, direct 1-sentence answer to the user's question. "
            "2. 'explanation': Helpful, natural financial coaching grounded in the verified payload. "
            "3. 'action_steps': Concrete, practical recommendations (as a list of strings). "
            "4. 'cited_metrics': Array of { 'field': string, 'value': number } binding numeric claims to exact Tier-3 payload keys. "
            "Strict Grounding Rules: "
            "- Do not invent, hallucinate, or recalculate numeric values. "
            "- Every numeric claim must be bound to a cited_metric matching the verified payload. "
            "- Acknowledge PII was redacted if relevant."
            + mismatch_instruction
            + "\nVERIFIED_TIER3_CONTEXT:\n"
            + json.dumps(synthesis_payload, ensure_ascii=False, separators=(",", ":"))
        )
        synthesis_temperature = 0.25 if active_model in FREE_TIER_MODELS else 0.2
        synthesis_result = _gemini_request(
            api_key,
            active_model,
            system_instruction,
            synthesis_contents,
            synthesis_temperature,
            response_mime_type="application/json",
            response_schema=FINAI_RESPONSE_SCHEMA,
            max_output_tokens=1024,
        )
        draft = _extract_response_text(synthesis_result)
        if not draft:
            mismatch = [float("nan")]
            retries = attempt
            continue

        mismatch = audit_numeric_response(draft, synthesis_payload, prompt_allowlist)
        if not mismatch:
            parsed = _parse_structured_json(draft)
            if parsed and _is_structured_response(parsed):
                rendered_markdown = render_structured_response_to_markdown(parsed)
            else:
                rendered_markdown = draft
            return {
                "text": rendered_markdown,
                "structured_response": parsed if parsed and _is_structured_response(parsed) else None,
                "tools_used": tools_used,
                "audit_retries": retries,
                "audited": True,
                "synthesis_mode": "gemini_grounded",
            }
        retries = attempt + 1

    return {
        "text": None,
        "tools_used": tools_used,
        "audit_retries": 2,
        "audited": False,
        "synthesis_mode": "deterministic_fallback",
    }


def _gemini_content(db: Session, user_id: UUID | str, message: str, metrics: dict) -> str | None:
    api_key, model = _gemini_configuration()
    if os.getenv("FINAI_DISABLE_REMOTE_LLM") == "1" or not api_key:
        return None

    history = load_recent_conversation_history(db, user_id, limit=6)
    contents = build_multi_turn_contents(history, message)

    system_instruction = (
        "You are FinAI, FinSight's intelligent, empathetic, concise personal financial advisor "
        "for Indian users. Respond naturally to every message, including casual updates such as "
        "'Had breakfast' (be warm, mention current Food budget status only if present, or offer to "
        "help track it), meta-messages such as 'Don't message anything' (reply briefly and politely), "
        "and complex multi-part financial questions. Strict grounding: every rupee figure, account "
        "balance, budget limit, anomaly, forecast, and goal number must come only from the provided "
        "GROUNDED_LEDGER_CONTEXT. Do not estimate, recalculate, or invent any number. If "
        "total_liquid_paise is 0 and recorded_transaction_count is 0, clearly say the account has "
        "no recorded transactions yet and invite the user to add a transaction or test a what-if "
        "purchase scenario. Keep the answer clear and mobile-friendly, with short paragraphs or "
        "crisp bullets, and under about 160 words unless the user asks for detail.\n\n"
        "GROUNDED_LEDGER_CONTEXT:\n"
        + json.dumps(metrics, ensure_ascii=False, separators=(",", ":"))
    )
    result = _gemini_request(
        api_key,
        model,
        system_instruction,
        contents,
        0.35,
    )
    response_text = _extract_response_text(result)
    if not response_text or not _response_is_grounded(response_text, metrics):
        logger.warning("FinAI Gemini returned an empty or ungrounded response; using deterministic fallback.")
        return None
    return response_text


def chat(db: Session, user_id: UUID | str, message: str) -> dict:
    classified = classify_finai_intent(message)
    intent = classified["intent"]
    metrics = build_grounded_metrics(
        db,
        user_id,
        intent,
        amount_paise=classified["amount_paise"],
        message=message,
    )
    scrubbed_query = redact_pii_text(message)
    tools_used: list[str] = []
    audit_retries = 0
    audited = True

    tool_payload = _deterministic_tool_payload(db, user_id, intent, message)
    verified_payload = sanitize_tool_payload({"legacy_metrics": metrics, **tool_payload})

    if os.getenv("FINAI_DISABLE_REMOTE_LLM") == "1":
        tools_used = list(tool_payload.keys())
        assistant_text = _deterministic_tool_template(intent, verified_payload)
        synthesis_mode = "deterministic_fallback"
    else:
        api_key, model = _gemini_configuration()
        if not api_key:
            tools_used = list(tool_payload.keys())
            assistant_text = _deterministic_tool_template(intent, verified_payload)
            synthesis_mode = "deterministic_fallback"
        else:
            llm_result = _two_pass_gemini_orchestration(
                db,
                user_id,
                scrubbed_query,
                message,
                metrics,
                verified_payload,
                model,
                api_key,
            )
            assistant_text = llm_result["text"]
            tools_used = llm_result["tools_used"]
            audit_retries = llm_result["audit_retries"]
            audited = llm_result["audited"]
            synthesis_mode = llm_result["synthesis_mode"]
            if llm_result.get("structured_response"):
                metrics["structured_response"] = llm_result["structured_response"]
            if assistant_text is None:
                tools_used = list(tool_payload.keys())
                assistant_text = _deterministic_tool_template(intent, verified_payload)

    metrics["synthesis_mode"] = synthesis_mode
    metrics["audited"] = audited
    metrics["audit_retries"] = audit_retries
    metrics["tools_used"] = tools_used
    metrics["disclaimer"] = "Financial guidance is informational and not a substitute for a licensed financial adviser."
    user_message = models.FinAIChatMessage(
        user_id=str(user_id),
        role="user",
        content=message,
        intent=intent,
    )
    assistant_message = models.FinAIChatMessage(
        user_id=str(user_id),
        role="assistant",
        content=assistant_text,
        intent=intent,
        grounded_metrics_json=json.dumps(metrics, ensure_ascii=False, separators=(",", ":")),
    )
    try:
        db.add_all([user_message, assistant_message])
        db.commit()
        db.refresh(user_message)
        db.refresh(assistant_message)
    except Exception:
        db.rollback()
        raise

    return {
        "user_message": user_message,
        "assistant_message": assistant_message,
        "intent": intent,
        "grounded_metrics": metrics,
    }

