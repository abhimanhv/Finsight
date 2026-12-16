"""Deterministic-first FinAI intent routing, grounded synthesis, and persistence."""

from __future__ import annotations

import http.client
import json
import logging
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from uuid import UUID

from dotenv import dotenv_values
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app import models
from app.services import analytics, transactions as transactions_service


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
        "name": "get_account_balances",
        "description": "Get the user's active accounts and current ledger-derived liquid balances.",
        "parameters": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "get_monthly_cashflow",
        "description": "Get inflow, outflow, net savings, savings rate, and category-wise spending breakdown for a month.",
        "parameters": {
            "type": "object",
            "properties": {
                "month_offset": {
                    "type": "integer",
                    "description": "0 for current month, -1 for previous month, etc.",
                }
            },
        },
    },
    {
        "name": "get_budget_status",
        "description": "Get current-month category budgets, spend, remaining buffer, and utilization percentages.",
        "parameters": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "get_spending_anomalies",
        "description": "Detect unusual spending outliers compared against the user's historical debit baseline.",
        "parameters": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "simulate_purchase_affordability",
        "description": "Simulate affordability, post-purchase liquid balance, and budget impact for a planned purchase.",
        "parameters": {
            "type": "object",
            "properties": {
                "amount_rupees": {"type": "number"},
                "category_name": {"type": "STRING", "nullable": True},
            },
        },
    },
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


_PERSONAL_MARKERS = (
    "my ",
    " i ",
    "i'm",
    "i am",
    "do i",
    "did i",
    "can i",
    "should i",
    "have i",
    "me ",
    "mine",
    "account",
    "wallet",
    "balance",
    "spend",
    "spent",
    "spending",
    "expense",
    "expenses",
    "income",
    "salary",
    "budget",
    "budgets",
    "goal",
    "goals",
    "afford",
    "purchase",
    "forecast",
    "predict",
    "anomal",
    "unusual",
    "suspicious",
    "outlier",
    "health score",
    "financial health",
    "cash flow",
    "cashflow",
    "stress",
    "shock",
    "transaction",
    "transactions",
    "ledger",
    "where did",
    "break it down",
    "breakdown",
    "this month",
    "last month",
    "finances",
)

_GREETING_PHRASES = (
    "hi",
    "hello",
    "hey",
    "hey there",
    "hi there",
    "hello there",
    "how are you",
    "how are you doing",
    "how's it going",
    "hows it going",
    "good morning",
    "good afternoon",
    "good evening",
    "good night",
    "what's up",
    "whats up",
    "sup",
    "yo",
    "thanks",
    "thank you",
    "thankyou",
    "ty",
    "ok",
    "okay",
    "cool",
    "great",
    "bye",
    "goodbye",
    "see you",
    "who are you",
    "what can you do",
    "help",
)

_EDUCATION_PHRASES = (
    "what is ",
    "what are ",
    "explain ",
    "how does ",
    "how do ",
    "define ",
    "meaning of ",
    "difference between ",
    "tips for ",
    "50/30/20",
    "compound interest",
    "rule of thumb",
    "inflation",
    "diversification",
)

_FOLLOWUP_CATEGORY_PHRASES = (
    "where did most",
    "where did it go",
    "where did my money go",
    "which category",
    "top categor",
    "category breakdown",
    "break it down",
    "breakdown",
    "what categories",
)

_FOLLOWUP_GENERIC_PHRASES = (
    "why",
    "how about",
    "what about",
    "and last month",
    "last month",
    "tell me more",
    "more details",
    "elaborate",
    "explain that",
)


def _has_personal_marker(normalized: str) -> bool:
    padded = f" {normalized} "
    return any(marker in padded for marker in _PERSONAL_MARKERS)


def _is_greeting_message(normalized: str, amount_paise: int | None) -> bool:
    if amount_paise is not None:
        return False
    cleaned = re.sub(r"[^\w\s']", " ", normalized).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    if not cleaned or len(cleaned) > 60:
        return False
    if cleaned in _GREETING_PHRASES:
        return True
    for prefix in ("hi ", "hey ", "hello ", "good morning", "good afternoon", "good evening", "thanks", "thank you"):
        if cleaned.startswith(prefix) and not _has_personal_marker(cleaned):
            return True
    return False


def _is_education_message(normalized: str, amount_paise: int | None) -> bool:
    if amount_paise is not None or _has_personal_marker(normalized):
        return False
    return any(phrase in normalized for phrase in _EDUCATION_PHRASES)


def classify_finai_intent(
    message: str,
    history: list[models.FinAIChatMessage] | None = None,
) -> dict:
    normalized = message.casefold().replace("’", "'").strip()
    amount_paise = _extract_amount_paise(message)

    if _is_greeting_message(normalized, amount_paise):
        return {"intent": "greeting", "amount_paise": None}

    if _is_education_message(normalized, amount_paise):
        return {"intent": "education", "amount_paise": None}

    if any(phrase in normalized for phrase in _FOLLOWUP_CATEGORY_PHRASES):
        intent = "category_spending"
    elif any(term in normalized for term in ("afford", "buy", "purchase", "spend on")):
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
    elif any(term in normalized for term in ("cash flow", "cashflow", "spend", "spent", "expense", "income", "save")):
        intent = "cashflow"
    elif any(term in normalized for term in ("balance", "how much money", "available funds", "liquid", "wallet")):
        intent = "balance"
    else:
        prior_intent = None
        if history:
            for item in reversed(history):
                if item.intent and item.intent not in {"greeting", "education"}:
                    prior_intent = item.intent
                    break
        if prior_intent and (
            len(normalized.split()) <= 8
            or any(phrase in normalized for phrase in _FOLLOWUP_GENERIC_PHRASES)
        ):
            intent = prior_intent
        else:
            intent = "overview"

    return {"intent": intent, "amount_paise": amount_paise}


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
    account_balances = transactions_service.derive_account_balances(db, account_ids)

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
    all_owned_account_ids = analytics._owned_account_ids(db, user_id)
    visibility_clause = analytics._user_transaction_visibility_clause(user_id, all_owned_account_ids)
    recorded_transaction_count = int(
        db.scalar(
            select(func.count(models.Transaction.id)).where(
                visibility_clause,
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
    if intent == "balance":
        accounts = metrics.get("accounts") or []
        if not accounts:
            return f"Your total liquid balance is {metrics.get('total_liquid_formatted', '₹0.00')}."
        details = "; ".join(
            f"{acct.get('name', 'Account')}: {acct.get('balance_formatted', '₹0.00')}"
            for acct in accounts
        )
        return (
            f"Your total liquid balance is {metrics.get('total_liquid_formatted', '₹0.00')} "
            f"across {len(accounts)} active account(s): {details}."
        )
    if intent == "category_spending":
        cashflow = metrics["cashflow"]
        breakdown = cashflow.get("category_breakdown") or []
        if not breakdown:
            return (
                f"For {cashflow['month_key']}, recorded outflow is {cashflow['outflow_formatted']} "
                "with no categorized spending entries yet."
            )
        top = "; ".join(
            f"{item['category']}: {item['amount_formatted']} ({item['share_pct']}%)"
            for item in breakdown[:5]
        )
        return (
            f"For {cashflow['month_key']}, total outflow is {cashflow['outflow_formatted']}. "
            f"Top categories: {top}."
        )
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



def _deterministic_conversational_reply(intent: str, message: str) -> str:
    normalized = message.casefold().replace("’", "'").strip()
    if intent == "greeting":
        if any(phrase in normalized for phrase in ("thank", "ty")):
            return "You're welcome! Let me know anytime you want to review your spending, budgets, or savings goals."
        if any(phrase in normalized for phrase in ("bye", "goodbye", "see you")):
            return "Take care! I'm here whenever you want to check in on your finances."
        return (
            "Hey! I'm FinAI, your personal financial assistant. I can help you understand your "
            "spending, manage budgets and plan your savings. What would you like to explore today?"
        )
    if "50/30/20" in normalized:
        return (
            "The 50/30/20 budgeting guideline allocates 50% of after-tax income to needs "
            "(housing, groceries, utilities), 30% to wants, and 20% to savings or debt repayment."
        )
    if "emergency fund" in normalized:
        return (
            "An emergency fund is a liquid cash reserve (typically 3 to 6 months of essential expenses) "
            "kept accessible for unexpected bills or income disruptions without derailing long-term goals."
        )
    return (
        "I can explain personal finance concepts like budgeting, emergency funds, and savings planning, "
        "or analyze your FinSight ledger data. What would you like to explore?"
    )


def _read_env_value(name: str) -> str | None:
    env_path = Path(__file__).resolve().parents[2] / ".env"
    env_values = dotenv_values(env_path) if env_path.exists() else {}
    val = os.getenv(name)
    if val is None:
        raw = env_values.get(name)
        val = str(raw) if raw is not None else None
    if val is None:
        return None
    stripped = val.strip()
    return stripped or None


def _gemini_configuration() -> tuple[str | None, str]:
    api_key = _read_env_value("GEMINI_API_KEY")
    model = _read_env_value("GEMINI_MODEL") or "gemini-3.8-flash"
    return (api_key, model)


def _groq_configuration() -> tuple[str | None, str]:
    api_key = _read_env_value("GROQ_API_KEY")
    model = _read_env_value("GROQ_MODEL") or "openai/gpt-oss-120b"
    return (api_key, model)


def _provider_configuration() -> dict[str, Any]:
    provider_pref = (_read_env_value("FINAI_PROVIDER") or "groq").lower()
    if provider_pref not in {"groq", "gemini", "deterministic"}:
        provider_pref = "groq"
    groq_api_key, groq_model = _groq_configuration()
    gemini_api_key, gemini_model = _gemini_configuration()
    disabled = os.getenv("FINAI_DISABLE_REMOTE_LLM") == "1" or provider_pref == "deterministic"

    chain: list[str] = []
    if not disabled:
        ordered = ["gemini", "groq"] if provider_pref == "gemini" else ["groq", "gemini"]
        for name in ordered:
            if name == "groq" and groq_api_key:
                chain.append("groq")
            elif name == "gemini" and gemini_api_key:
                chain.append("gemini")

    return {
        "provider_pref": provider_pref,
        "disabled": disabled,
        "chain": chain,
        "groq_api_key": groq_api_key,
        "groq_model": groq_model,
        "gemini_api_key": gemini_api_key,
        "gemini_model": gemini_model,
    }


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



_SUPPORTED_TOOLS = {
    "get_account_balances",
    "get_monthly_cashflow",
    "get_budget_status",
    "get_spending_anomalies",
    "simulate_purchase_affordability",
    "get_cashflow_summary",
    "evaluate_goal_risk",
    "run_stress_simulation",
    "compute_recourse_plan",
}

_GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
_GROQ_TIMEOUT_SECONDS = 12
_GROQ_RATE_LIMIT_UNTIL = 0.0
_GEMINI_SLOW_MODEL_UNTIL: dict[str, float] = {}


def _month_key_for_offset(month_offset: int = 0) -> str:
    now = datetime.now(timezone.utc)
    month_index = now.year * 12 + now.month - 1 + month_offset
    year, month = divmod(month_index, 12)
    return f"{year:04d}-{month + 1:02d}"


def _execute_tier3_tool(db: Session, user_id: UUID | str, name: str, arguments: dict) -> dict:
    arguments = arguments or {}
    if name == "get_account_balances":
        accounts = db.scalars(
            select(models.Account)
            .where(
                models.Account.user_id == str(user_id),
                models.Account.is_active.is_(True),
            )
            .order_by(models.Account.name)
        ).all()
        balances = transactions_service.derive_account_balances(db, [a.id for a in accounts])
        liquid_types = {
            models.AccountType.SAVINGS,
            models.AccountType.CURRENT,
            models.AccountType.WALLET,
        }
        total_liquid = sum(
            balances.get(a.id, 0) for a in accounts if a.account_type in liquid_types
        )
        all_owned = analytics._owned_account_ids(db, user_id)
        visibility_clause = analytics._user_transaction_visibility_clause(user_id, all_owned)
        recorded_count = int(
            db.scalar(
                select(func.count(models.Transaction.id)).where(
                    visibility_clause,
                    models.Transaction.status == models.TransactionStatus.POSTED,
                )
            )
            or 0
        )
        return sanitize_tool_payload(
            _with_formatted_amounts(
                {
                    "month_key": _month_key_for_offset(0),
                    "total_liquid_paise": total_liquid,
                    "recorded_transaction_count": recorded_count,
                    "accounts": [
                        {
                            "name": a.name,
                            "account_type": a.account_type.value,
                            "currency": a.currency,
                            "balance_paise": balances.get(a.id, 0),
                        }
                        for a in accounts
                    ],
                }
            )
        )

    if name == "get_monthly_cashflow":
        offset = max(-12, min(0, int(arguments.get("month_offset", 0))))
        month_key = _month_key_for_offset(offset)
        cashflow = analytics.compute_monthly_cashflow(db, user_id, month_key)
        cashflow["category_breakdown"] = sorted(
            cashflow["category_breakdown"],
            key=lambda item: item["amount_paise"],
            reverse=True,
        )
        return sanitize_tool_payload(_with_formatted_amounts({"month_key": month_key, "cashflow": cashflow}))

    if name == "get_budget_status":
        month_key = _month_key_for_offset(0)
        cashflow = analytics.compute_monthly_cashflow(db, user_id, month_key)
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
        budget_rows = []
        for budget in budgets:
            spent = category_spend.get(budget.category_name.casefold(), 0)
            budget_rows.append(
                {
                    "category_name": budget.category_name,
                    "limit_paise": budget.limit_paise,
                    "spent_paise": spent,
                    "remaining_paise": budget.limit_paise - spent,
                    "utilization_pct": round(spent * 100 / budget.limit_paise, 2),
                }
            )
        return sanitize_tool_payload(_with_formatted_amounts({"month_key": month_key, "budgets": budget_rows}))

    if name == "get_spending_anomalies":
        anomaly_data = analytics.detect_spending_anomalies(db, user_id)
        anomaly_items = sorted(
            anomaly_data["anomalies"],
            key=lambda item: item["amount_paise"],
            reverse=True,
        )
        cleaned = []
        for item in anomaly_items[:5]:
            entry = {**item, "transaction_id": str(item["transaction_id"])}
            entry["reason"] = re.sub(
                r"the IQR upper fence of \d+ paise",
                "the IQR upper fence",
                entry["reason"],
            )
            cleaned.append(entry)
        return sanitize_tool_payload(
            _with_formatted_amounts(
                {"anomalies": {"status": anomaly_data["status"], "count": len(anomaly_items), "anomalies": cleaned}}
            )
        )

    if name == "simulate_purchase_affordability":
        amount_rupees = float(arguments.get("amount_rupees", 0.0) or 0.0)
        amount_paise = max(1, int(round(amount_rupees * 100))) if amount_rupees > 0 else None
        if amount_paise is None:
            return {"required_amount_provided": False}
        raw_cat = arguments.get("category_name")
        category = str(raw_cat).strip() if raw_cat else "Shopping"
        impact = analytics.simulate_purchase_impact(db, user_id, amount_paise, category, "Planned Purchase")
        month_key = _month_key_for_offset(0)
        cashflow = analytics.compute_monthly_cashflow(db, user_id, month_key)
        goals = analytics.evaluate_goals_feasibility(db, user_id, cashflow["net_savings_paise"])
        return sanitize_tool_payload(
            _with_formatted_amounts(
                {
                    "required_amount_provided": True,
                    "purchase_impact": impact,
                    "monthly_net_savings_paise": cashflow["net_savings_paise"],
                    "goals": goals,
                }
            )
        )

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
    if intent == "balance":
        return {"get_account_balances": _execute_tier3_tool(db, user_id, "get_account_balances", {})}
    if intent == "category_spending":
        offset = -1 if "last month" in message.casefold() else 0
        return {"get_monthly_cashflow": _execute_tier3_tool(db, user_id, "get_monthly_cashflow", {"month_offset": offset})}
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
    if intent == "goals":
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
    if intent == "affordability":
        if amount_match is not None:
            category, _ = analytics.auto_categorize_text(message)
            return {
                "simulate_purchase_affordability": _execute_tier3_tool(
                    db,
                    user_id,
                    "simulate_purchase_affordability",
                    {"amount_rupees": amount_match / 100.0, "category_name": category},
                )
            }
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
    if intent == "budget":
        return {"get_budget_status": _execute_tier3_tool(db, user_id, "get_budget_status", {})}
    if intent == "anomaly":
        return {"get_spending_anomalies": _execute_tier3_tool(db, user_id, "get_spending_anomalies", {})}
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
    if intent in {"greeting", "education"}:
        return _deterministic_conversational_reply(intent, "")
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
    if intent in {"balance", "category_spending", "cashflow", "forecast", "overview", "health_score", "budget", "anomaly"}:
        if cashflow or intent == "balance":
            return _explain(intent, legacy)
    if intent in {"goals", "affordability"}:
        if intent == "affordability" and legacy.get("required_amount_provided"):
            return _explain(intent, legacy)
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


def _openai_tool_declarations(declarations: list[dict]) -> list[dict]:
    def convert_schema(schema: dict) -> dict:
        converted: dict = {}
        for key, value in schema.items():
            if key == "nullable":
                continue
            if key == "type" and isinstance(value, str):
                lowered = value.lower()
                converted[key] = [lowered, "null"] if schema.get("nullable") else lowered
            elif isinstance(value, dict):
                converted[key] = convert_schema(value)
            else:
                converted[key] = value
        return converted

    tools: list[dict] = []
    for item in declarations:
        tools.append(
            {
                "type": "function",
                "function": {
                    "name": item["name"],
                    "description": item["description"],
                    "parameters": convert_schema(item["parameters"]),
                },
            }
        )
    return tools


def _build_openai_messages(
    system_instruction: str,
    history: list[models.FinAIChatMessage],
    current_user_message: str,
) -> list[dict]:
    messages: list[dict] = [{"role": "system", "content": system_instruction}]
    for prior_message in history:
        role = "assistant" if prior_message.role == "assistant" else "user"
        text = (prior_message.content or "").strip()
        if not text:
            continue
        if role == "user":
            text = redact_pii_text(text)
        messages.append({"role": role, "content": text})
    messages.append({"role": "user", "content": redact_pii_text(current_user_message).strip()})
    return messages


def _extract_gemini_token_usage(result: dict | None) -> dict[str, int] | None:
    if not isinstance(result, dict):
        return None
    usage = result.get("usageMetadata")
    if not isinstance(usage, dict):
        return None
    return {
        "prompt_tokens": int(usage.get("promptTokenCount") or 0),
        "completion_tokens": int(usage.get("candidatesTokenCount") or 0),
        "total_tokens": int(usage.get("totalTokenCount") or 0),
    }


def _merge_token_usage(left: dict[str, int] | None, right: dict[str, int] | None) -> dict[str, int] | None:
    if left is None:
        return right
    if right is None:
        return left
    return {
        "prompt_tokens": left["prompt_tokens"] + right["prompt_tokens"],
        "completion_tokens": left["completion_tokens"] + right["completion_tokens"],
        "total_tokens": left["total_tokens"] + right["total_tokens"],
    }


def _parse_retry_after_seconds(headers: Any, default_seconds: float = 15.0) -> float:
    if headers is None:
        return default_seconds
    raw = headers.get("retry-after") or headers.get("x-ratelimit-reset-requests")
    if not raw:
        return default_seconds
    text = str(raw).strip().lower()
    try:
        if text.endswith("ms"):
            seconds = float(text[:-2]) / 1000.0
        elif text.endswith("s"):
            seconds = float(text[:-1])
        else:
            seconds = float(text)
        return max(1.0, min(60.0, seconds))
    except ValueError:
        return default_seconds


def _groq_request(
    api_key: str,
    model: str,
    system_instruction: str,
    messages: list[dict],
    temperature: float,
    tool_declarations: list[dict] | None = None,
    json_mode: bool = False,
    max_completion_tokens: int = 800,
    reasoning_effort: str = "low",
) -> tuple[dict | None, str | None]:
    global _GROQ_RATE_LIMIT_UNTIL
    now_mono = time.monotonic()
    if now_mono < _GROQ_RATE_LIMIT_UNTIL:
        return None, "groq_rate_limit_cooldown"

    payload: dict[str, Any] = {
        "model": model,
        "messages": [{"role": "system", "content": system_instruction}, *messages[1:]]
        if messages and messages[0].get("role") == "system"
        else [{"role": "system", "content": system_instruction}, *messages],
        "temperature": temperature,
        "max_completion_tokens": max_completion_tokens,
    }
    if model.startswith("openai/gpt-oss"):
        payload["reasoning_effort"] = reasoning_effort
        payload["reasoning_format"] = "parsed"
    if tool_declarations:
        payload["tools"] = _openai_tool_declarations(tool_declarations)
        payload["tool_choice"] = "auto"
    if json_mode:
        payload["response_format"] = {"type": "json_object"}

    request = urllib.request.Request(
        _GROQ_API_URL,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "FinSight-Backend/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=_GROQ_TIMEOUT_SECONDS) as response:
            result = json.loads(response.read().decode("utf-8"))
            headers = getattr(response, "headers", None)
            if headers is not None:
                rem_req = headers.get("x-ratelimit-remaining-requests")
                if rem_req is not None and str(rem_req).strip() == "0":
                    _GROQ_RATE_LIMIT_UNTIL = time.monotonic() + _parse_retry_after_seconds(headers, 10.0)
            if isinstance(result, dict):
                result["_model_used"] = result.get("model") or model
            return result, None
    except urllib.error.HTTPError as error:
        if error.code == 429:
            retry_after = _parse_retry_after_seconds(getattr(error, "headers", None), 15.0)
            _GROQ_RATE_LIMIT_UNTIL = time.monotonic() + retry_after
            logger.warning("FinAI Groq request to %s hit HTTP 429; falling back.", model)
            return None, "groq_http_429"
        logger.warning("FinAI Groq request to %s failed with HTTP %d; falling back.", model, error.code)
        return None, f"groq_http_{error.code}"
    except (
        urllib.error.URLError,
        http.client.HTTPException,
        TimeoutError,
        OSError,
        json.JSONDecodeError,
        UnicodeDecodeError,
    ) as error:
        reason = "groq_timeout" if isinstance(error, TimeoutError) else f"groq_{type(error).__name__}"
        logger.warning("FinAI Groq request failed (%s); falling back.", reason)
        return None, reason


def _extract_groq_text(result: dict | None) -> str:
    choices = result.get("choices") if isinstance(result, dict) else None
    first = choices[0] if isinstance(choices, list) and choices else None
    message = first.get("message") if isinstance(first, dict) else None
    content = message.get("content") if isinstance(message, dict) else None
    return content.strip() if isinstance(content, str) else ""


def _extract_groq_tool_calls(result: dict | None) -> list[dict]:
    choices = result.get("choices") if isinstance(result, dict) else None
    first = choices[0] if isinstance(choices, list) and choices else None
    message = first.get("message") if isinstance(first, dict) else None
    tool_calls = message.get("tool_calls") if isinstance(message, dict) else None
    calls: list[dict] = []
    if not isinstance(tool_calls, list):
        return calls
    for call in tool_calls:
        if not isinstance(call, dict):
            continue
        fn = call.get("function")
        if not isinstance(fn, dict) or not isinstance(fn.get("name"), str):
            continue
        raw_args = fn.get("arguments")
        parsed_args: dict = {}
        if isinstance(raw_args, dict):
            parsed_args = raw_args
        elif isinstance(raw_args, str) and raw_args.strip():
            try:
                loaded = json.loads(raw_args)
                if isinstance(loaded, dict):
                    parsed_args = loaded
            except json.JSONDecodeError:
                parsed_args = {}
        calls.append({"name": fn["name"], "arguments": parsed_args})
    return calls


def _extract_groq_token_usage(result: dict | None) -> dict[str, int] | None:
    if not isinstance(result, dict):
        return None
    usage = result.get("usage")
    if not isinstance(usage, dict):
        return None
    return {
        "prompt_tokens": int(usage.get("prompt_tokens") or 0),
        "completion_tokens": int(usage.get("completion_tokens") or 0),
        "total_tokens": int(usage.get("total_tokens") or 0),
    }


def _compact_account_summary(intent: str, legacy_metrics: dict) -> dict:
    summary: dict[str, Any] = {
        "month_key": legacy_metrics.get("month_key"),
        "total_liquid_paise": legacy_metrics.get("total_liquid_paise", 0),
        "total_liquid_formatted": legacy_metrics.get("total_liquid_formatted", "₹0.00"),
        "recorded_transaction_count": legacy_metrics.get("recorded_transaction_count", 0),
    }
    intent_fields = {
        "balance": ("accounts",),
        "cashflow": ("cashflow",),
        "category_spending": ("cashflow",),
        "budget": ("budgets", "cashflow"),
        "goals": ("goals", "cashflow"),
        "anomaly": ("anomalies",),
        "forecast": ("forecast", "recurring_bills"),
        "health_score": ("health_score", "cashflow"),
        "affordability": ("purchase_impact", "required_amount_provided", "goals", "cashflow"),
        "overview": ("accounts", "cashflow", "budgets", "goals", "health_score", "forecast"),
    }
    for key in intent_fields.get(intent, ("cashflow", "goals")):
        if key in legacy_metrics:
            summary[key] = legacy_metrics[key]
    return summary


def _two_pass_groq_orchestration(
    db: Session | None,
    user_id: UUID | str | None,
    scrubbed_query: str,
    original_query: str,
    legacy_metrics: dict,
    verified_payload: dict,
    model: str,
    api_key: str,
    *,
    intent: str = "overview",
    history: list[models.FinAIChatMessage] | None = None,
) -> dict:
    recent_history = history if history is not None else load_recent_conversation_history(db, user_id, limit=6)
    messages = _build_openai_messages(
        "Choose one or more available FinSight tools relevant to the user's request. Do not answer numerically in this pass.",
        recent_history,
        scrubbed_query,
    )

    tool_result, tool_err = _groq_request(
        api_key,
        model,
        "Choose one or more available FinSight tools relevant to the user's request. Do not answer numerically in this pass.",
        messages,
        0.0,
        tool_declarations=GEMINI_FUNCTION_DECLARATIONS,
        max_completion_tokens=250,
        reasoning_effort="low",
    )
    if tool_err is not None or tool_result is None:
        return {
            "text": None,
            "tools_used": [],
            "audit_retries": 0,
            "audited": False,
            "synthesis_mode": "deterministic_fallback",
            "model_used": model,
            "token_usage": None,
            "fallback_reason": tool_err or "groq_tool_pass_failed",
        }

    active_model = str(tool_result.get("_model_used") or model)
    total_usage = _extract_groq_token_usage(tool_result)
    tool_calls = _extract_groq_tool_calls(tool_result)
    tools_used: list[str] = []
    execution_payload: dict = {}

    for call in tool_calls:
        name = call["name"]
        if name not in _SUPPORTED_TOOLS:
            continue
        if name not in tools_used:
            tools_used.append(name)
        if db is not None and user_id is not None:
            execution_payload[name] = sanitize_tool_payload(
                _execute_tier3_tool(db, user_id, name, call["arguments"])
            )

    if not execution_payload:
        for name in (key for key in verified_payload if key != "legacy_metrics"):
            if name in _SUPPORTED_TOOLS:
                if name not in tools_used:
                    tools_used.append(name)
                execution_payload[name] = verified_payload[name]

    compact_context = sanitize_tool_payload(
        {
            "tier3_verified": execution_payload,
            "account_summary": _compact_account_summary(intent, legacy_metrics),
        }
    )
    audit_payload = sanitize_tool_payload(
        {"tier3_verified": execution_payload, "legacy_metrics": legacy_metrics}
    )
    prompt_allowlist = _prompt_origin_allowlist(original_query)
    mismatch: list[float] = []
    retries = 0

    for attempt in range(2):
        mismatch_instruction = (
            ""
            if not mismatch
            else " Correct these numeric mismatches using only verified values: "
            + ", ".join(str(value) for value in mismatch)
        )
        system_instruction = (
            "You are FinAI, a helpful, concise, empathetic personal financial assistant for Indian users. "
            "Use the conversation history to understand follow-up context (such as 'where did most of it go' referring to prior spending). "
            "Ground every figure strictly in VERIFIED_DATA below. Never invent balances, expenses, or savings. "
            "If recorded_transaction_count is 0 and total_liquid_paise is 0, clearly note there are no recorded transactions yet. "
            "Return valid JSON with keys: "
            "'headline' (1 concise sentence), "
            "'explanation' (natural, specific coaching grounded in VERIFIED_DATA), "
            "'action_steps' (array of short actionable strings), "
            "'cited_metrics' (array of {'field': string, 'value': number})."
            + mismatch_instruction
            + "\nVERIFIED_DATA:\n"
            + json.dumps(compact_context, ensure_ascii=False, separators=(",", ":"))
        )
        synth_messages = _build_openai_messages(system_instruction, recent_history, scrubbed_query)
        synthesis_result, synth_err = _groq_request(
            api_key,
            active_model,
            system_instruction,
            synth_messages,
            0.2,
            json_mode=True,
            max_completion_tokens=1200,
            reasoning_effort="low",
        )
        total_usage = _merge_token_usage(total_usage, _extract_groq_token_usage(synthesis_result))
        if synth_err is not None or synthesis_result is None:
            return {
                "text": None,
                "tools_used": tools_used,
                "audit_retries": retries,
                "audited": False,
                "synthesis_mode": "deterministic_fallback",
                "model_used": active_model,
                "token_usage": total_usage,
                "fallback_reason": synth_err or "groq_synthesis_failed",
            }

        draft = _extract_groq_text(synthesis_result)
        parsed_draft = _parse_structured_json(draft)
        if not draft or (draft.lstrip().startswith("{") and parsed_draft is None):
            mismatch = [float("nan")]
            retries = attempt + 1
            continue

        mismatch = audit_numeric_response(draft, audit_payload, prompt_allowlist)
        if not mismatch:
            parsed = parsed_draft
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
                "synthesis_mode": "groq_grounded",
                "model_used": str(synthesis_result.get("_model_used") or active_model),
                "token_usage": total_usage,
                "fallback_reason": None,
            }
        retries = attempt + 1

    return {
        "text": None,
        "tools_used": tools_used,
        "audit_retries": retries,
        "audited": False,
        "synthesis_mode": "deterministic_fallback",
        "model_used": active_model,
        "token_usage": total_usage,
        "fallback_reason": "groq_audit_failed",
    }


def _single_pass_conversational_inference(
    intent: str,
    scrubbed_query: str,
    history: list[models.FinAIChatMessage],
    config: dict[str, Any],
) -> dict:
    system_instruction = (
        "You are FinAI, a friendly, helpful personal financial assistant inside the FinSight app. "
        "Respond naturally, warmly, and concisely (2-4 sentences). "
        "Do NOT dump a financial summary unless asked, and do NOT invent or claim any personal account balances, "
        "transactions, or user-specific financial numbers because no private ledger data was queried for this conversational turn."
    )
    if intent == "education":
        system_instruction += " Give a clear, practical explanation of the financial concept for an Indian reader."

    fallback_reasons: list[str] = []
    for provider in config["chain"]:
        if provider == "groq":
            messages = _build_openai_messages(system_instruction, history, scrubbed_query)
            result, err = _groq_request(
                config["groq_api_key"],
                config["groq_model"],
                system_instruction,
                messages,
                0.4,
                max_completion_tokens=280,
                reasoning_effort="low",
            )
            text = _extract_groq_text(result)
            if err is None and text:
                if intent == "greeting" and _RESPONSE_CURRENCY_AMOUNT.search(text):
                    fallback_reasons.append("groq_greeting_currency_guard")
                    continue
                return {
                    "text": text,
                    "provider_used": "groq",
                    "model_used": str(result.get("_model_used") or config["groq_model"]),
                    "synthesis_mode": "groq_grounded",
                    "token_usage": _extract_groq_token_usage(result),
                    "fallback_reason": ";".join(fallback_reasons) if fallback_reasons else None,
                    "audited": True,
                }
            fallback_reasons.append(err or "groq_empty_response")
        elif provider == "gemini":
            contents = build_multi_turn_contents(history, scrubbed_query)
            result = _gemini_request(
                config["gemini_api_key"],
                config["gemini_model"],
                system_instruction,
                contents,
                0.4,
                max_output_tokens=280,
            )
            text = _extract_response_text(result)
            if text:
                if intent == "greeting" and _RESPONSE_CURRENCY_AMOUNT.search(text):
                    fallback_reasons.append("gemini_greeting_currency_guard")
                    continue
                return {
                    "text": text,
                    "provider_used": "gemini",
                    "model_used": str((result or {}).get("_model_used") or config["gemini_model"]),
                    "synthesis_mode": "gemini_grounded",
                    "token_usage": _extract_gemini_token_usage(result),
                    "fallback_reason": ";".join(fallback_reasons) if fallback_reasons else None,
                    "audited": True,
                }
            fallback_reasons.append("gemini_unavailable")

    return {
        "text": _deterministic_conversational_reply(intent, scrubbed_query),
        "provider_used": "deterministic",
        "model_used": "deterministic_template",
        "synthesis_mode": "deterministic_fallback",
        "token_usage": None,
        "fallback_reason": (
            "remote_llm_disabled"
            if config["disabled"]
            else ";".join(fallback_reasons) or "no_provider_configured"
        ),
        "audited": True,
    }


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
    now_mono = time.monotonic()
    fast_candidates = [
        m for m in candidate_models
        if _GEMINI_SLOW_MODEL_UNTIL.get(m, 0.0) <= now_mono
    ]
    if fast_candidates:
        candidate_models = fast_candidates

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
        except TimeoutError:
            _GEMINI_SLOW_MODEL_UNTIL[current_model] = time.monotonic() + 300.0
            logger.warning(
                "FinAI Gemini request to %s timed out; trying next free-tier model.",
                current_model,
            )
            continue
        except (
            urllib.error.URLError,
            http.client.HTTPException,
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
    *,
    intent: str = "overview",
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
            if name in _SUPPORTED_TOOLS:
                tools_used.append(name)
    else:
        for call in tool_calls:
            name = call["name"]
            if name not in _SUPPORTED_TOOLS:
                continue
            if name not in tools_used:
                tools_used.append(name)
            if db is not None and user_id is not None:
                execution_payload[name] = sanitize_tool_payload(
                    _execute_tier3_tool(db, user_id, name, call["arguments"])
                )

    if not execution_payload:
        for name in tools_used:
            if name in _SUPPORTED_TOOLS:
                execution_payload[name] = verified_payload.get(name, {})

    prompt_payload = sanitize_tool_payload(
        {
            "tier3_verified": execution_payload,
            "account_summary": _compact_account_summary(intent, legacy_metrics),
        }
    )
    synthesis_payload = sanitize_tool_payload(
        {"tier3_verified": execution_payload, "legacy_metrics": legacy_metrics}
    )
    prompt_allowlist = _prompt_origin_allowlist(original_query)
    mismatch: list[float] = []
    retries = 0
    total_usage = _extract_gemini_token_usage(tool_result)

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
            + json.dumps(prompt_payload, ensure_ascii=False, separators=(",", ":"))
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
            max_output_tokens=2048,
        )
        total_usage = _merge_token_usage(total_usage, _extract_gemini_token_usage(synthesis_result))
        draft = _extract_response_text(synthesis_result)
        parsed_draft = _parse_structured_json(draft)
        if not draft or (draft.lstrip().startswith("{") and parsed_draft is None):
            mismatch = [float("nan")]
            retries = attempt + 1
            continue

        mismatch = audit_numeric_response(draft, synthesis_payload, prompt_allowlist)
        if not mismatch:
            parsed = parsed_draft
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
                "model_used": str((synthesis_result or {}).get("_model_used") or active_model),
                "token_usage": total_usage,
                "fallback_reason": None,
            }
        retries = attempt + 1

    return {
        "text": None,
        "tools_used": tools_used,
        "audit_retries": 2,
        "audited": False,
        "synthesis_mode": "deterministic_fallback",
        "model_used": active_model,
        "token_usage": total_usage,
        "fallback_reason": "gemini_unavailable_or_audit_failed",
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
    started_at = time.perf_counter()
    history = load_recent_conversation_history(db, user_id, limit=6)
    classified = classify_finai_intent(message, history=history)
    intent = classified["intent"]
    scrubbed_query = redact_pii_text(message)
    config = _provider_configuration()

    tools_used: list[str] = []
    audit_retries = 0
    audited = True
    provider_used = "deterministic"
    model_used: str | None = "deterministic_template"
    token_usage: dict[str, int] | None = None
    fallback_reasons: list[str] = []

    if intent in {"greeting", "education"}:
        conv_result = _single_pass_conversational_inference(
            intent,
            scrubbed_query,
            history,
            config,
        )
        assistant_text = conv_result["text"]
        synthesis_mode = conv_result["synthesis_mode"]
        provider_used = conv_result["provider_used"]
        model_used = conv_result["model_used"]
        token_usage = conv_result["token_usage"]
        audited = conv_result["audited"]
        if conv_result.get("fallback_reason"):
            fallback_reasons.append(str(conv_result["fallback_reason"]))
        metrics: dict[str, Any] = {
            "month_key": _month_key_for_offset(0),
        }
    else:
        metrics = build_grounded_metrics(
            db,
            user_id,
            intent,
            amount_paise=classified["amount_paise"],
            message=message,
        )
        tool_payload = _deterministic_tool_payload(db, user_id, intent, message)
        verified_payload = sanitize_tool_payload({"legacy_metrics": metrics, **tool_payload})

        if config["disabled"] or not config["chain"]:
            tools_used = list(tool_payload.keys())
            assistant_text = _deterministic_tool_template(intent, verified_payload)
            synthesis_mode = "deterministic_fallback"
            fallback_reasons.append(
                "remote_llm_disabled" if config["disabled"] else "no_provider_configured"
            )
        else:
            assistant_text = None
            synthesis_mode = "deterministic_fallback"
            for provider in config["chain"]:
                if provider == "groq":
                    llm_result = _two_pass_groq_orchestration(
                        db,
                        user_id,
                        scrubbed_query,
                        message,
                        metrics,
                        verified_payload,
                        config["groq_model"],
                        config["groq_api_key"],
                        intent=intent,
                        history=history,
                    )
                else:
                    llm_result = _two_pass_gemini_orchestration(
                        db,
                        user_id,
                        scrubbed_query,
                        message,
                        metrics,
                        verified_payload,
                        config["gemini_model"],
                        config["gemini_api_key"],
                        intent=intent,
                    )
                token_usage = _merge_token_usage(token_usage, llm_result.get("token_usage"))
                if llm_result.get("text") is not None:
                    assistant_text = llm_result["text"]
                    tools_used = llm_result["tools_used"]
                    audit_retries = llm_result["audit_retries"]
                    audited = llm_result["audited"]
                    synthesis_mode = llm_result["synthesis_mode"]
                    provider_used = provider
                    model_used = llm_result.get("model_used") or (
                        config["groq_model"] if provider == "groq" else config["gemini_model"]
                    )
                    if llm_result.get("structured_response"):
                        metrics["structured_response"] = llm_result["structured_response"]
                    break
                audit_retries = max(audit_retries, int(llm_result.get("audit_retries") or 0))
                audited = bool(llm_result.get("audited", False))
                fallback_reasons.append(str(llm_result.get("fallback_reason") or f"{provider}_failed"))

            if assistant_text is None:
                tools_used = list(tool_payload.keys())
                assistant_text = _deterministic_tool_template(intent, verified_payload)
                synthesis_mode = "deterministic_fallback"
                provider_used = "deterministic"
                model_used = "deterministic_template"

    latency_ms = int(round((time.perf_counter() - started_at) * 1000))
    fallback_used = bool(fallback_reasons) or provider_used == "deterministic"
    fallback_reason = ";".join(fallback_reasons) if fallback_reasons else None

    logger.info(
        "FinAI chat completed: intent=%s provider=%s model=%s synthesis_mode=%s success=%s latency_ms=%d fallback_used=%s fallback_reason=%s audited=%s prompt_tokens=%s completion_tokens=%s total_tokens=%s",
        intent,
        provider_used,
        model_used,
        synthesis_mode,
        provider_used != "deterministic",
        latency_ms,
        fallback_used,
        fallback_reason,
        audited,
        token_usage["prompt_tokens"] if token_usage else None,
        token_usage["completion_tokens"] if token_usage else None,
        token_usage["total_tokens"] if token_usage else None,
    )

    metrics["synthesis_mode"] = synthesis_mode
    metrics["provider_used"] = provider_used
    metrics["model_used"] = model_used
    metrics["latency_ms"] = latency_ms
    metrics["token_usage"] = token_usage
    metrics["fallback_used"] = fallback_used
    metrics["fallback_reason"] = fallback_reason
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

