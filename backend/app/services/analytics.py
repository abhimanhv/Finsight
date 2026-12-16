"""Deterministic, user-scoped financial analytics over posted transactions and ledger data."""

from __future__ import annotations

import math
import re
import statistics
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import Session, joinedload

from app import models
from app.services import transactions as transactions_service


_CATEGORY_RULES: tuple[tuple[str, tuple[str, ...], float], ...] = (
    ("Income", ("salary", "payroll", "income", "dividend", "interest received"), 0.96),
    ("Housing", ("rent", "mortgage", "property", "landlord", "housing"), 0.94),
    ("Utilities", ("electric", "electricity", "water bill", "internet", "broadband", "utility", "gas bill"), 0.92),
    ("Transit", ("uber", "ola", "taxi", "metro", "bus", "fuel", "petrol", "transit", "train"), 0.91),
    ("Fitness", ("gym", "fitness", "cult.fit", "sports", "yoga"), 0.91),
    ("Food", ("restaurant", "grocery", "groceries", "swiggy", "zomato", "food", "cafe", "coffee"), 0.90),
    ("Transfer", ("transfer", "upi", "remittance", "withdrawal"), 0.86),
    ("Shopping", ("shopping", "amazon", "flipkart", "store", "market", "clothing"), 0.82),
)

_DEBIT_TYPES = {
    models.TransactionType.UPI_PAYMENT,
    models.TransactionType.WITHDRAWAL,
    models.TransactionType.CASH_EXPENSE,
}
_CREDIT_TYPES = {
    models.TransactionType.DEPOSIT,
    models.TransactionType.REFUND,
    models.TransactionType.UPI_RECEIPT,
    models.TransactionType.CASH_INCOME,
}
_PREDICTABLE_INCOME_TYPES = {
    models.TransactionType.DEPOSIT,
    models.TransactionType.UPI_RECEIPT,
    models.TransactionType.CASH_INCOME,
}
_LIQUID_ACCOUNT_TYPES = {
    models.AccountType.SAVINGS,
    models.AccountType.CURRENT,
    models.AccountType.WALLET,
}


def auto_categorize_text(text: str) -> tuple[str, float]:
    normalized = re.sub(r"\s+", " ", (text or "").casefold()).strip()
    for category, keywords, confidence in _CATEGORY_RULES:
        if any(keyword in normalized for keyword in keywords):
            return category, confidence
    return "Shopping", 0.45


def _month_bounds(month_key: str) -> tuple[datetime, datetime]:
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month_key):
        raise ValueError("month_key must use YYYY-MM format.")
    year, month = (int(value) for value in month_key.split("-"))
    start = datetime(year, month, 1, tzinfo=timezone.utc)
    if month == 12:
        end = datetime(year + 1, 1, 1, tzinfo=timezone.utc)
    else:
        end = datetime(year, month + 1, 1, tzinfo=timezone.utc)
    return start, end


def _month_key(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m")


def _month_shift(value: datetime, offset: int) -> datetime:
    month_index = value.year * 12 + value.month - 1 + offset
    return datetime(month_index // 12, month_index % 12 + 1, 1, tzinfo=timezone.utc)


def _owned_account_ids(
    db: Session,
    user_id: UUID | str,
    *,
    liquid_only: bool = False,
    active_only: bool = False,
) -> set[str]:
    stmt = select(models.Account.id).where(models.Account.user_id == str(user_id))
    if active_only:
        stmt = stmt.where(models.Account.is_active.is_(True))
    if liquid_only:
        stmt = stmt.where(models.Account.account_type.in_(_LIQUID_ACCOUNT_TYPES))
    return set(db.scalars(stmt).all())


def _user_transaction_visibility_clause(user_id: UUID | str, owned_account_ids: set[str]):
    user_key = str(user_id)
    if not owned_account_ids:
        return models.Transaction.user_id == user_key
    return or_(
        models.Transaction.user_id == user_key,
        and_(
            models.Transaction.transaction_type == models.TransactionType.UPI_PAYMENT,
            models.Transaction.destination_account_id.in_(owned_account_ids),
        ),
    )


def _is_incoming_p2p(
    transaction: models.Transaction,
    user_id: str | None = None,
    owned_account_ids: set[str] | None = None,
) -> bool:
    if user_id is None or owned_account_ids is None:
        return False
    return (
        transaction.transaction_type == models.TransactionType.UPI_PAYMENT
        and transaction.user_id != user_id
        and transaction.destination_account_id in owned_account_ids
    )


def _is_debit(
    transaction: models.Transaction,
    user_id: str | None = None,
    owned_account_ids: set[str] | None = None,
) -> bool:
    if transaction.transaction_type == models.TransactionType.TRANSFER:
        return False
    if transaction.transaction_type == models.TransactionType.UPI_PAYMENT:
        if user_id is not None and transaction.user_id != user_id:
            return False
        return True
    return transaction.transaction_type in _DEBIT_TYPES or (
        transaction.transaction_type == models.TransactionType.REVERSAL
        and transaction.source_account_id is not None
    )


def _is_credit(
    transaction: models.Transaction,
    user_id: str | None = None,
    owned_account_ids: set[str] | None = None,
) -> bool:
    if _is_incoming_p2p(transaction, user_id, owned_account_ids):
        return True
    return transaction.transaction_type in _CREDIT_TYPES or (
        transaction.transaction_type == models.TransactionType.REVERSAL
        and transaction.destination_account_id is not None
    )


def _transaction_category(transaction: models.Transaction, user_id: str | None = None) -> str:
    if user_id is not None and transaction.user_id != user_id:
        return "Transfer"
    if transaction.category is not None and transaction.category.name:
        return transaction.category.name
    category, _ = auto_categorize_text(
        " ".join(
            part for part in (transaction.counterparty_name, transaction.note, transaction.description)
            if part
        )
    )
    return category


def _monthly_transactions(
    db: Session,
    user_id: UUID | str,
    month_key: str,
    owned_account_ids: set[str] | None = None,
) -> list[models.Transaction]:
    start, end = _month_bounds(month_key)
    account_ids = owned_account_ids if owned_account_ids is not None else _owned_account_ids(db, user_id)
    return list(
        db.scalars(
            select(models.Transaction)
            .options(joinedload(models.Transaction.category))
            .where(
                _user_transaction_visibility_clause(user_id, account_ids),
                models.Transaction.status == models.TransactionStatus.POSTED,
                models.Transaction.transacted_at >= start,
                models.Transaction.transacted_at < end,
            )
        ).all()
    )


def compute_monthly_cashflow(db: Session, user_id: UUID, month_key: str) -> dict:
    user_key = str(user_id)
    owned_account_ids = _owned_account_ids(db, user_key)
    transactions = _monthly_transactions(db, user_key, month_key, owned_account_ids)
    inflow = 0
    outflow = 0
    by_category: dict[str, int] = {}

    for transaction in transactions:
        if _is_credit(transaction, user_key, owned_account_ids):
            inflow += transaction.amount_paise
        elif _is_debit(transaction, user_key, owned_account_ids):
            outflow += transaction.amount_paise
            category = _transaction_category(transaction, user_key)
            by_category[category] = by_category.get(category, 0) + transaction.amount_paise

    breakdown = [
        {
            "category": category,
            "amount_paise": amount,
            "share_pct": round(amount * 100 / outflow, 2) if outflow else 0.0,
        }
        for category, amount in sorted(by_category.items())
    ]
    return {
        "month_key": month_key,
        "inflow_paise": inflow,
        "outflow_paise": outflow,
        "net_savings_paise": inflow - outflow,
        "savings_rate_pct": round((inflow - outflow) * 100 / inflow, 2) if inflow else 0.0,
        "transaction_count": len(transactions),
        "category_breakdown": breakdown,
    }


def _percentile(sorted_values: list[int], fraction: float) -> float:
    if len(sorted_values) == 1:
        return float(sorted_values[0])
    position = (len(sorted_values) - 1) * fraction
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return float(sorted_values[lower])
    return sorted_values[lower] + (sorted_values[upper] - sorted_values[lower]) * (position - lower)


def detect_spending_anomalies(db: Session, user_id: UUID) -> dict:
    now = datetime.now(timezone.utc)
    recent = list(
        db.scalars(
            select(models.Transaction)
            .options(joinedload(models.Transaction.category))
            .where(
                models.Transaction.user_id == str(user_id),
                models.Transaction.status == models.TransactionStatus.POSTED,
                models.Transaction.transacted_at >= now - timedelta(days=90),
                models.Transaction.transacted_at <= now,
            )
            .order_by(models.Transaction.transacted_at.desc())
        ).all()
    )
    debits = [item for item in recent if _is_debit(item)]
    if len(debits) < 5:
        return {"status": "insufficient_data", "anomalies": []}

    amounts = sorted(item.amount_paise for item in debits)
    median = float(statistics.median(amounts))
    deviations = sorted(int(abs(amount - median)) for amount in amounts)
    mad = float(statistics.median(deviations))
    q1 = _percentile(amounts, 0.25)
    q3 = _percentile(amounts, 0.75)
    upper_fence = q3 + 1.5 * (q3 - q1)
    anomalies = []

    for transaction in debits:
        z_score = 0.6745 * (transaction.amount_paise - median) / mad if mad else None
        exceeds_z = z_score is not None and z_score > 2.5
        exceeds_iqr = transaction.amount_paise > upper_fence
        if not (exceeds_z or exceeds_iqr):
            continue
        reasons = []
        if exceeds_z:
            reasons.append(f"modified z-score {z_score:.2f} exceeds 2.5")
        if exceeds_iqr:
            reasons.append(f"amount exceeds the IQR upper fence of {round(upper_fence)} paise")
        anomalies.append(
            {
                "transaction_id": transaction.id,
                "title": transaction.counterparty_name or transaction.note or transaction.description or "Debit transaction",
                "category": _transaction_category(transaction),
                "amount_paise": transaction.amount_paise,
                "baseline_median_paise": int(median),
                "z_score": round(z_score, 2) if z_score is not None else None,
                "reason": " and ".join(reasons),
            }
        )

    return {"status": "ok", "anomalies": anomalies}


def _current_month_outflow(db: Session, user_id: UUID | str, now: datetime) -> int:
    return compute_monthly_cashflow(db, user_id, _month_key(now))["outflow_paise"]


def forecast_next_month_expenses(db: Session, user_id: UUID) -> dict:
    now = datetime.now(timezone.utc)
    current_month = datetime(now.year, now.month, 1, tzinfo=timezone.utc)
    first_month = _month_shift(current_month, -5)
    rows = db.scalars(
        select(models.Transaction).where(
            models.Transaction.user_id == str(user_id),
            models.Transaction.status == models.TransactionStatus.POSTED,
            models.Transaction.transacted_at >= first_month,
            models.Transaction.transacted_at < _month_shift(current_month, 1),
        )
    ).all()
    totals: dict[str, int] = {}
    for transaction in rows:
        if _is_debit(transaction):
            key = _month_key(transaction.transacted_at)
            totals[key] = totals.get(key, 0) + transaction.amount_paise

    data_month_keys = sorted(totals)
    current_outflow = totals.get(_month_key(now), 0)
    if len(data_month_keys) < 2:
        return {
            "status": "insufficient_data",
            "predicted_outflow_paise": current_outflow,
            "confidence": "low",
            "method": "baseline_current_month",
        }

    monthly_values = [totals[key] for key in data_month_keys]
    weights = list(range(1, len(monthly_values) + 1))
    weighted_average = sum(value * weight for value, weight in zip(monthly_values, weights)) / sum(weights)
    x_mean = (len(monthly_values) - 1) / 2
    y_mean = sum(monthly_values) / len(monthly_values)
    denominator = sum((index - x_mean) ** 2 for index in range(len(monthly_values)))
    slope = (
        sum((index - x_mean) * (value - y_mean) for index, value in enumerate(monthly_values)) / denominator
        if denominator
        else 0.0
    )
    prediction = max(0, round(weighted_average + slope))
    residuals = [
        value - (y_mean + slope * (index - x_mean))
        for index, value in enumerate(monthly_values)
    ]
    uncertainty = max(round(prediction * 0.10), round(statistics.pstdev(residuals) * 1.96))
    trend_threshold = max(1.0, y_mean * 0.05)
    trend = "increasing" if slope > trend_threshold else "decreasing" if slope < -trend_threshold else "stable"

    return {
        "status": "ok",
        "predicted_outflow_paise": prediction,
        "low_estimate_paise": max(0, prediction - uncertainty),
        "high_estimate_paise": prediction + uncertainty,
        "trend_direction": trend,
        "confidence": "high" if len(monthly_values) >= 5 else "medium",
        "method": "weighted_moving_average_trend",
    }


def _liquid_balance(db: Session, user_id: UUID | str) -> int:
    account_ids = _owned_account_ids(db, user_id, liquid_only=True, active_only=True)
    balances = transactions_service.derive_account_balances(db, account_ids)
    return sum(balances.values())


def _category_spend(monthly: dict, category_name: str) -> int:
    return sum(
        item["amount_paise"]
        for item in monthly["category_breakdown"]
        if item["category"].casefold() == category_name.casefold()
    )


def compute_financial_health_score(db: Session, user_id: UUID, month_key: str) -> dict:
    cashflow = compute_monthly_cashflow(db, user_id, month_key)
    savings_score = round(min(35.0, max(0.0, cashflow["savings_rate_pct"] / 20 * 35)))
    budgets = db.scalars(
        select(models.Budget).where(
            models.Budget.user_id == str(user_id),
            models.Budget.month_key == month_key,
        )
    ).all()
    if budgets:
        budget_score = round(
            sum(
                30 * min(1.0, budget.limit_paise / max(1, _category_spend(cashflow, budget.category_name)))
                for budget in budgets
            )
            / len(budgets)
        )
    else:
        budget_score = 22

    liquid_balance = _liquid_balance(db, user_id)
    monthly_outflow = cashflow["outflow_paise"]
    runway_months = liquid_balance / monthly_outflow if monthly_outflow else 3.0
    liquidity_score = round(min(20.0, max(0.0, runway_months / 3 * 20)))
    anomaly_data = detect_spending_anomalies(db, user_id)
    stability_score = max(0, 15 - len(anomaly_data["anomalies"]) * 3)
    breakdown = {
        "savings_rate_score": {"score": savings_score, "max_score": 35},
        "budget_adherence_score": {"score": budget_score, "max_score": 30},
        "liquidity_runway_score": {"score": liquidity_score, "max_score": 20, "runway_months": round(runway_months, 2)},
        "spending_stability_score": {"score": stability_score, "max_score": 15, "anomaly_count": len(anomaly_data["anomalies"])},
    }
    total = sum(pillar["score"] for pillar in breakdown.values())
    grade = "Excellent" if total >= 85 else "Good" if total >= 70 else "Fair" if total >= 50 else "Needs Attention"
    return {"total_score": total, "grade": grade, "breakdown": breakdown}


def evaluate_goals_feasibility(
    db: Session,
    user_id: UUID,
    net_monthly_savings_paise: int,
) -> list[dict]:
    goals = db.scalars(
        select(models.SavingsGoal)
        .where(
            models.SavingsGoal.user_id == str(user_id),
            func.lower(models.SavingsGoal.status) == "active",
        )
        .order_by(models.SavingsGoal.created_at)
    ).all()
    results = []
    for goal in goals:
        remaining = max(0, goal.target_paise - goal.current_paise)
        progress = min(100.0, round(goal.current_paise * 100 / goal.target_paise, 2))
        months = math.ceil(remaining / net_monthly_savings_paise) if remaining and net_monthly_savings_paise > 0 else (0 if not remaining else None)
        if not remaining:
            feasibility = "completed"
        elif goal.monthly_pace_paise > net_monthly_savings_paise:
            feasibility = "behind_pace"
        else:
            feasibility = "on_track"
        results.append(
            {
                "goal_id": goal.id,
                "name": goal.name,
                "remaining_paise": remaining,
                "progress_pct": progress,
                "months_to_target_at_current_pace": months,
                "feasibility": feasibility,
            }
        )
    return results


def simulate_purchase_impact(
    db: Session,
    user_id: UUID,
    amount_paise: int,
    category_name: str,
    label: str = "Planned Purchase",
) -> dict:
    if amount_paise <= 0:
        raise ValueError("amount_paise must be a positive integer.")
    now = datetime.now(timezone.utc)
    month_key = _month_key(now)
    liquid = _liquid_balance(db, user_id)
    monthly = compute_monthly_cashflow(db, user_id, month_key)
    budget = db.scalar(
        select(models.Budget).where(
            models.Budget.user_id == str(user_id),
            models.Budget.month_key == month_key,
            func.lower(models.Budget.category_name) == category_name.casefold(),
        )
    )
    current_spend = _category_spend(monthly, category_name)
    projected_spend = current_spend + amount_paise
    if budget:
        over_by = max(0, projected_spend - budget.limit_paise)
        budget_impact = {
            "has_budget": True,
            "limit_paise": budget.limit_paise,
            "current_spend_paise": current_spend,
            "projected_spend_paise": projected_spend,
            "breaches_budget": over_by > 0,
            "breach_amount_paise": over_by,
        }
    else:
        budget_impact = {
            "has_budget": False,
            "current_spend_paise": current_spend,
            "projected_spend_paise": projected_spend,
            "breaches_budget": False,
            "breach_amount_paise": 0,
        }

    post_purchase = liquid - amount_paise
    can_afford = liquid >= amount_paise
    if not can_afford:
        recommendation = "This purchase exceeds your current liquid balance."
    elif budget_impact["breaches_budget"]:
        recommendation = "This purchase is affordable from liquid funds but would exceed the category budget."
    else:
        recommendation = "This purchase is affordable from liquid funds."

    return {
        "label": label,
        "amount_paise": amount_paise,
        "category_name": category_name,
        "current_liquid_paise": liquid,
        "post_purchase_liquid_paise": post_purchase,
        "can_afford_from_liquid": can_afford,
        "budget_impact": budget_impact,
        "recommendation": recommendation,
    }


def _goal_value(goal: object, name: str, default=None):
    return getattr(goal, name, default) if not isinstance(goal, dict) else goal.get(name, default)


def _deadline_months(goal: object, horizon_months: int) -> int:
    target_months = _goal_value(goal, "target_months")
    if isinstance(target_months, int) and target_months > 0:
        return min(horizon_months, target_months)

    deadline_label = str(_goal_value(goal, "deadline_label", "") or "")
    numeric_match = re.search(r"(?<![A-Za-z])(\d+)\s*(?:month|months|mo)\b", deadline_label, re.IGNORECASE)
    if numeric_match:
        return min(horizon_months, max(1, int(numeric_match.group(1))))

    target = int(_goal_value(goal, "target_paise", 0) or 0)
    current = int(_goal_value(goal, "current_paise", 0) or 0)
    pace = int(_goal_value(goal, "monthly_pace_paise", 0) or 0)
    remaining = max(0, target - current)
    return min(horizon_months, max(1, math.ceil(remaining / max(pace, 1))))


def forecast_multi_horizon_cashflow(
    db: Session,
    user_id: UUID,
    horizon_months: int = 12,
    alpha_lvl: float = 0.35,
    beta_trd: float = 0.15,
    phi: float = 0.85,
) -> dict:
    horizon_months = max(1, int(horizon_months))
    now = datetime.now(timezone.utc)
    current_month = datetime(now.year, now.month, 1, tzinfo=timezone.utc)
    first_month = _month_shift(current_month, -11)

    user_key = str(user_id)
    owned_account_ids = _owned_account_ids(db, user_key)
    transactions = db.scalars(
        select(models.Transaction)
        .options(joinedload(models.Transaction.category))
        .where(
            _user_transaction_visibility_clause(user_key, owned_account_ids),
            models.Transaction.status == models.TransactionStatus.POSTED,
            models.Transaction.transacted_at >= first_month,
            models.Transaction.transacted_at < _month_shift(current_month, 1),
        )
    ).all()

    category_history: dict[str, dict[str, int]] = {}
    monthly_income: dict[str, list[int]] = {}
    for transaction in transactions:
        key = _month_key(transaction.transacted_at)
        if transaction.transaction_type in _PREDICTABLE_INCOME_TYPES and transaction.user_id == user_key:
            monthly_income.setdefault(key, []).append(transaction.amount_paise)
        elif _is_debit(transaction, user_key, owned_account_ids):
            category = _transaction_category(transaction, user_key)
            category_history.setdefault(category, {})
            category_history[category][key] = category_history[category].get(key, 0) + transaction.amount_paise

    month_keys = [_month_key(_month_shift(current_month, -offset)) for offset in range(11, -1, -1)]
    income_totals = [sum(monthly_income.get(key, [])) for key in month_keys]
    income_totals = [value for value in income_totals if value > 0]
    variable_income = int(statistics.median(income_totals)) if income_totals else 0

    recurring = db.scalars(
        select(models.RecurringExpense).where(
            models.RecurringExpense.user_id == str(user_id),
            models.RecurringExpense.is_active.is_(True),
        )
    ).all()
    fixed_category_names = {row.category_name.casefold() for row in recurring}
    fixed_outflows = 0
    for row in recurring:
        if row.cadence == "weekly":
            monthly_amount = round(row.amount_paise * 52 / 12)
        elif row.cadence == "yearly":
            monthly_amount = round(row.amount_paise / 12)
        else:
            monthly_amount = row.amount_paise
        fixed_outflows += monthly_amount

    forecasts: dict[str, dict] = {}
    for category, by_month in category_history.items():
        if category.casefold() in fixed_category_names:
            continue
        values = [int(by_month.get(key, 0)) for key in month_keys]
        if len(values) >= 2:
            level = float(values[-1])
            trend = float((values[-1] - values[0]) / max(1, len(values) - 1))
            previous_level = level
            for actual in values:
                updated_level = alpha_lvl * actual + (1.0 - alpha_lvl) * (previous_level + trend)
                updated_trend = beta_trd * (updated_level - previous_level) + (1.0 - beta_trd) * phi * trend
                previous_level = updated_level
                trend = updated_trend
            level = previous_level
        else:
            level = float(values[-1] if values else 0)
            trend = 0.0
        forecasts[category] = {"level": level, "trend": trend}

    projections = []
    current_reserves = _liquid_balance(db, user_id)
    for tau in range(1, horizon_months + 1):
        variable_categories = {}
        category_overrun = {}
        for category, state in forecasts.items():
            amount = max(
                0,
                round(state["level"] + state["trend"] * sum(phi ** j for j in range(1, tau + 1))),
            )
            variable_categories[category] = amount
            baseline = int(statistics.median(
                value for value in category_history[category].values() if value >= 0
            )) if category_history[category] else 0
            category_overrun[category] = amount > baseline

        variable_outflows = sum(variable_categories.values())
        inflows = variable_income
        net_cash_flow = inflows - fixed_outflows - variable_outflows
        projections.append(
            {
                "tau": tau,
                "month_key": _month_key(_month_shift(current_month, tau)),
                "inflows_paise": inflows,
                "recurring_inflows_paise": 0,
                "variable_income_paise": variable_income,
                "fixed_outflows_paise": fixed_outflows,
                "variable_category_forecasts_paise": variable_categories,
                "variable_outflows_paise": variable_outflows,
                "category_overrun": category_overrun,
                "net_cash_flow_paise": net_cash_flow,
                "unencumbered_liquid_reserves_paise": current_reserves,
            }
        )
        current_reserves += net_cash_flow

    return {
        "horizon_months": horizon_months,
        "initial_unencumbered_liquid_reserves_paise": _liquid_balance(db, user_id),
        "recurring_inflows_paise": 0,
        "variable_income_paise": variable_income,
        "fixed_outflows_paise": fixed_outflows,
        "projections": projections,
    }


def simulate_priority_goal_allocation(
    cashflow_projection: dict,
    goals: list,
    rho_warn: float = 0.20,
) -> dict:
    H = len(cashflow_projection.get("projections", []))
    active = [goal for goal in goals if str(_goal_value(goal, "status", "active")).casefold() != "completed"]
    positive_weights = [max(0.0, float(_goal_value(goal, "priority_weight", 1.0) or 0.0)) for goal in active]
    weight_sum = sum(positive_weights)
    if weight_sum <= 0:
        positive_weights = [1.0] * len(active)
        weight_sum = len(active)

    normalized = [weight / weight_sum for weight in positive_weights]
    reserve = int(cashflow_projection.get("initial_unencumbered_liquid_reserves_paise", 0))
    goal_savings = {str(_goal_value(goal, "id", index)): int(_goal_value(goal, "current_paise", 0) or 0)
                    for index, goal in enumerate(active)}
    allocations = []
    mean_allocations = {str(_goal_value(goal, "id", index)): [] for index, goal in enumerate(active)}

    for projection in cashflow_projection.get("projections", []):
        tau = int(projection["tau"])
        net_cash_flow = int(projection["net_cash_flow_paise"])
        investable = max(0, net_cash_flow)
        remaining_residual = investable
        remaining_ids = [
            str(_goal_value(goal, "id", index))
            for index, goal in enumerate(active)
            if goal_savings[str(_goal_value(goal, "id", index))]
            < int(_goal_value(goal, "target_paise", 0) or 0)
        ]
        month_allocations = {}
        while remaining_residual > 0 and remaining_ids:
            eligible_weights = {
                goal_id: normalized[index]
                for index, goal in enumerate(active)
                if (goal_id := str(_goal_value(goal, "id", index))) in remaining_ids
            }
            eligible_weight_sum = sum(eligible_weights.values())
            distributed = 0
            newly_completed = []
            for goal_id in remaining_ids:
                index = next(i for i, goal in enumerate(active)
                             if str(_goal_value(goal, "id", i)) == goal_id)
                goal = active[index]
                target = int(_goal_value(goal, "target_paise", 0) or 0)
                deadline = _deadline_months(goal, H)
                remaining_deficit = max(0, target - goal_savings[goal_id])
                desired_share = remaining_residual * eligible_weights[goal_id] / eligible_weight_sum
                allocation = min(max(0, remaining_deficit), round(desired_share))
                goal_savings[goal_id] += allocation
                month_allocations[goal_id] = month_allocations.get(goal_id, 0) + allocation
                mean_allocations[goal_id].append(allocation)
                distributed += allocation
                if goal_savings[goal_id] >= target:
                    newly_completed.append(goal_id)
            remaining_residual -= distributed
            if not distributed:
                break
            for goal_id in newly_completed:
                if goal_id in remaining_ids:
                    remaining_ids.remove(goal_id)
        allocated = investable - remaining_residual
        reserve += net_cash_flow - allocated
        allocations.append({
            "tau": tau,
            "investable_surplus_paise": investable,
            "allocations_paise": month_allocations,
            "unencumbered_liquid_reserves_paise": reserve,
        })

    goal_results = []
    for index, goal in enumerate(active):
        goal_id = str(_goal_value(goal, "id", index))
        target = int(_goal_value(goal, "target_paise", 0) or 0)
        savings = goal_savings[goal_id]
        risk = max(0.0, 1.0 - (savings / target if target > 0 else 1.0))
        if risk == 0:
            tier = "On-Track"
        elif risk <= rho_warn:
            tier = "Moderate"
        else:
            tier = "Critical"
        average = (sum(mean_allocations[goal_id]) / len(mean_allocations[goal_id])
                   if mean_allocations[goal_id] else 0.0)
        remaining = max(0, target - savings)
        slippage = math.ceil(remaining / average) if average > 0 and remaining > 0 else (0 if remaining == 0 else None)
        goal_results.append({
            "goal_id": goal_id,
            "name": _goal_value(goal, "name", ""),
            "target_paise": target,
            "terminal_corpus_paise": savings,
            "shortfall_risk_index": round(risk, 6),
            "risk_tier": tier,
            "projected_deadline_slippage_months": slippage,
            "target_months": _deadline_months(goal, H),
            "allocations_paise": sum(mean_allocations[goal_id]),
        })

    return {
        "horizon_months": H,
        "normalized_goal_weights": {
            str(_goal_value(goal, "id", index)): round(normalized[index], 6)
            for index, goal in enumerate(active)
        },
        "monthly_allocations": allocations,
        "terminal_unencumbered_liquid_reserves_paise": reserve,
        "goals": goal_results,
    }


def run_shock_stress_simulation(
    db: Session,
    user_id: UUID,
    delta_inc: float = 0.0,
    delta_exp: float = 0.0,
    delta_shock_paise: int = 0,
    horizon_months: int = 12,
    target_goal_id=None,
    tau_min: int = 3,
    rho_warn: float = 0.20,
    theta_max: float = 0.30,
) -> dict:
    base = forecast_multi_horizon_cashflow(db, user_id, horizon_months=horizon_months)
    stressed_reserve = int(base["initial_unencumbered_liquid_reserves_paise"]) - max(0, int(delta_shock_paise))
    stressed_projection = {"horizon_months": horizon_months,
                           "initial_unencumbered_liquid_reserves_paise": stressed_reserve,
                           "projections": []}
    discretionary: dict[str, int] = {}

    for projection in base["projections"]:
        inflows = round(projection["inflows_paise"] * (1.0 - max(0.0, float(delta_inc))))
        variable_categories = {
            name: round(amount * (1.0 + max(0.0, float(delta_exp))))
            for name, amount in projection["variable_category_forecasts_paise"].items()
        }
        for name, amount in variable_categories.items():
            discretionary[name] = max(discretionary.get(name, 0), amount)
        variable_outflows = sum(variable_categories.values())
        net = inflows - projection["fixed_outflows_paise"] - variable_outflows
        stressed_reserve += net
        stressed_projection["projections"].append({
            "tau": projection["tau"],
            "month_key": projection["month_key"],
            "net_cash_flow_paise": net,
            "inflows_paise": inflows,
            "fixed_outflows_paise": projection["fixed_outflows_paise"],
            "variable_category_forecasts_paise": variable_categories,
            "unencumbered_liquid_reserves_paise": stressed_reserve,
        })

    active_goals = db.scalars(
        select(models.SavingsGoal).where(
            models.SavingsGoal.user_id == str(user_id),
            func.lower(models.SavingsGoal.status) == "active",
        )
    ).all()
    if target_goal_id is not None:
        active_goals = [goal for goal in active_goals if str(goal.id) == str(target_goal_id)]

    runway = None
    reserve_trajectory = []
    for projection in stressed_projection["projections"]:
        reserve_trajectory.append({
            "tau": projection["tau"],
            "month_key": projection["month_key"],
            "reserve_paise": projection["unencumbered_liquid_reserves_paise"],
        })
        if projection["unencumbered_liquid_reserves_paise"] < 0 and runway is None:
            runway = projection["tau"]

    goal_risks = []
    shortfall_gap = 0
    for goal in active_goals:
        target = int(goal.target_paise)
        current = int(goal.current_paise)
        shortfall_gap = max(shortfall_gap, max(0, target - current))
        risk = max(0.0, 1.0 - (current / target if target > 0 else 1.0))
        goal_risks.append({
            "goal_id": str(goal.id),
            "name": goal.name,
            "shortfall_risk_index": round(risk, 6),
            "risk_tier": "On-Track" if risk == 0 else ("Moderate" if risk <= rho_warn else "Critical"),
        })

    need_recourse = any(row["shortfall_risk_index"] > rho_warn for row in goal_risks)
    need_recourse = need_recourse or (runway is not None and runway < tau_min)
    cuts: dict[str, int] = {}
    infeasible = False
    delta_required = 0
    if need_recourse:
        negative_gap = max(0, -min(row["reserve_paise"] for row in reserve_trajectory)) if reserve_trajectory else 0
        delta_required = max(negative_gap, shortfall_gap if need_recourse else 0)
        budgets = db.scalars(
            select(models.Budget).where(models.Budget.user_id == str(user_id))
        ).all()
        flexibility = {row.category_name: max(0.0, float(row.flexibility_weight)) for row in budgets}
        eligible = {
            name: amount for name, amount in discretionary.items()
            if flexibility.get(name, 0.0) > 0
        }
        weighted_total = sum(flexibility.get(name, 0.0) * amount for name, amount in eligible.items())
        max_cuts = sum(
            theta_max * flexibility.get(name, 0.0) * amount
            for name, amount in eligible.items()
        )
        infeasible = delta_required > max_cuts
        if weighted_total > 0:
            for name, amount in eligible.items():
                eta = flexibility.get(name, 0.0)
                exact_cut = delta_required * (eta * amount / weighted_total)
                per_category_cap = theta_max * eta * amount
                cuts[name] = int(min(round(exact_cut), math.floor(per_category_cap)))

    return {
        "horizon_months": horizon_months,
        "shock": {
            "delta_inc": delta_inc,
            "delta_exp": delta_exp,
            "delta_shock_paise": max(0, int(delta_shock_paise)),
        },
        "initial_unencumbered_liquid_reserves_paise": int(base["initial_unencumbered_liquid_reserves_paise"]),
        "reserve_trajectory_paise": reserve_trajectory,
        "liquidity_runway_months": runway if runway is not None else None,
        "liquidity_runway_status": "solvent" if runway is None else "insufficient",
        "goals": goal_risks,
        "delta_r_required_paise": delta_required,
        "proportional_category_cuts_paise": cuts,
        "infeasible_via_cuts": infeasible,
        "cut_bounds": {
            name: int(math.floor(theta_max * max(0.0, flexibility) * amount))
            for name, amount in discretionary.items()
            for flexibility in [next((row.flexibility_weight for row in db.scalars(
                select(models.Budget).where(
                    models.Budget.user_id == str(user_id),
                    func.lower(models.Budget.category_name) == name.casefold(),
                )
            ).all()), 0.0)]
        },
    }
