"""Personal finance HTTP API: Categories, Budgets, Recurring Expenses, Goals, and Notifications."""

from datetime import date, datetime, timezone
import re
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app import models

router = APIRouter(prefix="/api", tags=["personal-finance"])


# ---------------------------------------------------------------------------
# Default Category Seeds
# ---------------------------------------------------------------------------

DEFAULT_CATEGORIES = [
    {"name": "Food", "kind": "expense", "icon_symbol": "🍴", "color_hex": "#F59E0B"},
    {"name": "Housing", "kind": "expense", "icon_symbol": "🏠", "color_hex": "#3B82F6"},
    {"name": "Transit", "kind": "expense", "icon_symbol": "🚗", "color_hex": "#10B981"},
    {"name": "Shopping", "kind": "expense", "icon_symbol": "🛍", "color_hex": "#EC4899"},
    {"name": "Utilities", "kind": "expense", "icon_symbol": "⚡", "color_hex": "#8B5CF6"},
    {"name": "Fitness", "kind": "expense", "icon_symbol": "🏋", "color_hex": "#EF4444"},
    {"name": "Income", "kind": "income", "icon_symbol": "💼", "color_hex": "#10B981"},
    {"name": "Transfer", "kind": "expense", "icon_symbol": "↗", "color_hex": "#6B7280"},
]


# ---------------------------------------------------------------------------
# Category Schemas & Endpoints
# ---------------------------------------------------------------------------

class CategoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    kind: str
    icon_symbol: str | None
    color_hex: str | None
    is_system: bool


class CategoryCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=80)
    kind: Literal["expense", "income"] = "expense"
    icon_symbol: str | None = Field(default=None, max_length=64)
    color_hex: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")

    @field_validator("name", mode="before")
    @classmethod
    def strip_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Category name cannot be blank")
        return value


def _seed_default_categories(db: Session, user_id: str) -> list[models.Category]:
    created: list[models.Category] = []
    for cat in DEFAULT_CATEGORIES:
        category = models.Category(
            user_id=user_id,
            name=cat["name"],
            kind=cat["kind"],
            icon_symbol=cat["icon_symbol"],
            color_hex=cat["color_hex"],
            is_system=True,
        )
        db.add(category)
        created.append(category)
    db.commit()
    for c in created:
        db.refresh(c)
    return created


@router.get("/categories", response_model=list[CategoryResponse])
def list_categories(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[CategoryResponse]:
    categories = db.scalars(
        select(models.Category)
        .where(models.Category.user_id == current_user.id)
        .order_by(models.Category.name)
    ).all()

    if not categories:
        categories = _seed_default_categories(db, current_user.id)

    return [
        CategoryResponse(
            id=c.id,
            name=c.name,
            kind=c.kind or "expense",
            icon_symbol=c.icon_symbol or c.icon,
            color_hex=c.color_hex,
            is_system=c.is_system,
        )
        for c in categories
    ]


@router.post("/categories", response_model=CategoryResponse, status_code=status.HTTP_201_CREATED)
def create_category(
    payload: CategoryCreateRequest,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CategoryResponse:
    existing = db.scalar(
        select(models.Category).where(
            models.Category.user_id == current_user.id,
            func.lower(models.Category.name) == payload.name.lower(),
        )
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Category '{payload.name}' already exists",
        )

    category = models.Category(
        user_id=current_user.id,
        name=payload.name,
        kind=payload.kind,
        icon_symbol=payload.icon_symbol,
        color_hex=payload.color_hex,
        is_system=False,
    )
    db.add(category)
    db.commit()
    db.refresh(category)
    return CategoryResponse(
        id=category.id,
        name=category.name,
        kind=category.kind or "expense",
        icon_symbol=category.icon_symbol or category.icon,
        color_hex=category.color_hex,
        is_system=category.is_system,
    )


@router.delete("/categories/{category_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_category(
    category_id: str,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    category = db.scalar(
        select(models.Category).where(
            models.Category.id == category_id,
            models.Category.user_id == current_user.id,
        )
    )
    if category is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Category not found")
    if category.is_system:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot delete standard system categories",
        )
    db.delete(category)
    db.commit()


# ---------------------------------------------------------------------------
# Budget Schemas & Endpoints
# ---------------------------------------------------------------------------

class BudgetResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    category_name: str
    month_key: str
    limit_paise: int
    alert_threshold_pct: int
    spent_paise: int
    remaining_paise: int
    utilization_pct: float
    is_over_threshold: bool
    flexibility_weight: float = 0.6
    created_at: str
    updated_at: str


class BudgetCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category_name: str = Field(min_length=1, max_length=80)
    month_key: str = Field(pattern=r"^\d{4}-\d{2}$")
    limit_paise: int = Field(gt=0)
    alert_threshold_pct: int = Field(default=80, ge=1, le=100)
    flexibility_weight: float = Field(default=0.6, ge=0.0, le=1.0)

    @field_validator("category_name", mode="before")
    @classmethod
    def strip_cat(cls, val: str) -> str:
        val = val.strip()
        if not val:
            raise ValueError("Category name cannot be blank")
        return val


def _calculate_category_spent(db: Session, user_id: str, category_name: str, month_key: str) -> int:
    """Calculates total paise spent by user on POSTED debit transactions in that category & month."""
    parts = month_key.split("-")
    year, month = int(parts[0]), int(parts[1])
    next_year = year if month < 12 else year + 1
    next_month = month + 1 if month < 12 else 1
    start_dt = datetime(year, month, 1, tzinfo=timezone.utc)
    end_dt = datetime(next_year, next_month, 1, tzinfo=timezone.utc)

    # Sum eligible expense transactions for this user within date range matching category
    # Exclude internal TRANSFERs and include offline CASH_EXPENSE transactions.
    stmt = (
        select(func.coalesce(func.sum(models.Transaction.amount_paise), 0))
        .join(models.Category, models.Transaction.category_id == models.Category.id, isouter=True)
        .where(
            models.Transaction.user_id == user_id,
            models.Transaction.status == models.TransactionStatus.POSTED,
            models.Transaction.transacted_at >= start_dt,
            models.Transaction.transacted_at < end_dt,
            models.Transaction.transaction_type.in_(
                (
                    models.TransactionType.UPI_PAYMENT,
                    models.TransactionType.WITHDRAWAL,
                    models.TransactionType.CASH_EXPENSE,
                )
            ),
            or_(
                func.lower(models.Category.name) == category_name.lower(),
                func.lower(models.Transaction.description) == category_name.lower(),
            ),
        )
    )
    return int(db.scalar(stmt) or 0)


def _enrich_budget(db: Session, budget: models.Budget) -> BudgetResponse:
    spent_paise = _calculate_category_spent(db, budget.user_id, budget.category_name, budget.month_key)
    remaining_paise = max(0, budget.limit_paise - spent_paise)
    utilization_pct = round((spent_paise / budget.limit_paise) * 100, 1) if budget.limit_paise > 0 else 0.0
    is_over_threshold = utilization_pct >= budget.alert_threshold_pct

    return BudgetResponse(
        id=budget.id,
        category_name=budget.category_name,
        month_key=budget.month_key,
        limit_paise=budget.limit_paise,
        alert_threshold_pct=budget.alert_threshold_pct,
        spent_paise=spent_paise,
        remaining_paise=remaining_paise,
        utilization_pct=utilization_pct,
        is_over_threshold=is_over_threshold,
        flexibility_weight=budget.flexibility_weight,
        created_at=budget.created_at.isoformat(),
        updated_at=budget.updated_at.isoformat(),
    )


@router.get("/budgets", response_model=list[BudgetResponse])
def list_budgets(
    month: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[BudgetResponse]:
    target_month = month or datetime.now(timezone.utc).strftime("%Y-%m")
    budgets = db.scalars(
        select(models.Budget)
        .where(
            models.Budget.user_id == current_user.id,
            models.Budget.month_key == target_month,
        )
        .order_by(models.Budget.category_name)
    ).all()
    return [_enrich_budget(db, b) for b in budgets]


@router.post("/budgets", response_model=BudgetResponse, status_code=status.HTTP_201_CREATED)
def create_or_update_budget(
    payload: BudgetCreateRequest,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BudgetResponse:
    budget = db.scalar(
        select(models.Budget).where(
            models.Budget.user_id == current_user.id,
            func.lower(models.Budget.category_name) == payload.category_name.lower(),
            models.Budget.month_key == payload.month_key,
        )
    )
    if budget is not None:
        budget.limit_paise = payload.limit_paise
        budget.alert_threshold_pct = payload.alert_threshold_pct
        budget.flexibility_weight = payload.flexibility_weight
    else:
        budget = models.Budget(
            user_id=current_user.id,
            category_name=payload.category_name,
            month_key=payload.month_key,
            limit_paise=payload.limit_paise,
            alert_threshold_pct=payload.alert_threshold_pct,
            flexibility_weight=payload.flexibility_weight,
        )
        db.add(budget)

    db.commit()
    db.refresh(budget)

    # Check alert threshold and trigger notification if exceeded
    enriched = _enrich_budget(db, budget)
    if enriched.is_over_threshold:
        notif = models.Notification(
            user_id=current_user.id,
            type="budget_alert",
            title=f"Budget Alert: {budget.category_name}",
            body=(
                f"You have reached {enriched.utilization_pct}% of your "
                f"{budget.category_name} budget for {budget.month_key}."
            ),
        )
        db.add(notif)
        db.commit()

    return enriched


@router.delete("/budgets/{budget_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_budget(
    budget_id: str,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    budget = db.scalar(
        select(models.Budget).where(
            models.Budget.id == budget_id,
            models.Budget.user_id == current_user.id,
        )
    )
    if budget is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Budget not found")
    db.delete(budget)
    db.commit()


# ---------------------------------------------------------------------------
# Recurring Expense Schemas & Endpoints
# ---------------------------------------------------------------------------

class RecurringExpenseResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    account_id: str | None
    title: str
    category_name: str
    amount_paise: int
    cadence: str
    next_due_date: str
    is_active: bool
    created_at: str


class RecurringExpenseCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=120)
    category_name: str = Field(min_length=1, max_length=80)
    amount_paise: int = Field(gt=0)
    cadence: Literal["weekly", "monthly", "yearly"] = "monthly"
    next_due_date: date
    account_id: str | None = None


class RecurringExpenseUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=120)
    category_name: str | None = Field(default=None, min_length=1, max_length=80)
    amount_paise: int | None = Field(default=None, gt=0)
    cadence: Literal["weekly", "monthly", "yearly"] | None = None
    next_due_date: date | None = None
    is_active: bool | None = None
    account_id: str | None = None


def _recurring_response(row: models.RecurringExpense) -> RecurringExpenseResponse:
    return RecurringExpenseResponse(
        id=row.id,
        account_id=row.account_id,
        title=row.title,
        category_name=row.category_name,
        amount_paise=row.amount_paise,
        cadence=row.cadence,
        next_due_date=row.next_due_date.isoformat(),
        is_active=row.is_active,
        created_at=row.created_at.isoformat(),
    )


@router.get("/recurring", response_model=list[RecurringExpenseResponse])
def list_recurring(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[RecurringExpenseResponse]:
    rows = db.scalars(
        select(models.RecurringExpense)
        .where(models.RecurringExpense.user_id == current_user.id)
        .order_by(models.RecurringExpense.next_due_date.asc())
    ).all()
    return [_recurring_response(r) for r in rows]


@router.post("/recurring", response_model=RecurringExpenseResponse, status_code=status.HTTP_201_CREATED)
def create_recurring(
    payload: RecurringExpenseCreateRequest,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RecurringExpenseResponse:
    if payload.account_id is not None:
        acct = db.scalar(
            select(models.Account).where(
                models.Account.id == payload.account_id,
                models.Account.user_id == current_user.id,
            )
        )
        if acct is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found")

    rec = models.RecurringExpense(
        user_id=current_user.id,
        account_id=payload.account_id,
        title=payload.title.strip(),
        category_name=payload.category_name.strip(),
        amount_paise=payload.amount_paise,
        cadence=payload.cadence,
        next_due_date=payload.next_due_date,
        is_active=True,
    )
    db.add(rec)
    db.commit()
    db.refresh(rec)
    return _recurring_response(rec)


@router.patch("/recurring/{recurring_id}", response_model=RecurringExpenseResponse)
def update_recurring(
    recurring_id: str,
    payload: RecurringExpenseUpdateRequest,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RecurringExpenseResponse:
    rec = db.scalar(
        select(models.RecurringExpense).where(
            models.RecurringExpense.id == recurring_id,
            models.RecurringExpense.user_id == current_user.id,
        )
    )
    if rec is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Recurring expense not found")

    updates = payload.model_dump(exclude_unset=True)
    if "account_id" in updates and updates["account_id"] is not None:
        acct = db.scalar(
            select(models.Account).where(
                models.Account.id == updates["account_id"],
                models.Account.user_id == current_user.id,
            )
        )
        if acct is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found")

    for k, v in updates.items():
        if isinstance(v, str):
            v = v.strip()
        setattr(rec, k, v)

    db.commit()
    db.refresh(rec)
    return _recurring_response(rec)


@router.delete("/recurring/{recurring_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_recurring(
    recurring_id: str,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    rec = db.scalar(
        select(models.RecurringExpense).where(
            models.RecurringExpense.id == recurring_id,
            models.RecurringExpense.user_id == current_user.id,
        )
    )
    if rec is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Recurring expense not found")
    db.delete(rec)
    db.commit()


# ---------------------------------------------------------------------------
# Savings Goal Schemas & Endpoints
# ---------------------------------------------------------------------------

class SavingsGoalResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    category: str
    target_paise: int
    current_paise: int
    deadline_label: str
    monthly_pace_paise: int
    icon_symbol: str
    is_auto_debit: bool
    status: str
    progress_pct: float
    priority_weight: float = 1.0
    target_months: int | None = None
    created_at: str
    updated_at: str


class SavingsGoalCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    category: str = Field(min_length=1, max_length=64)
    target_paise: int = Field(gt=0)
    current_paise: int = Field(default=0, ge=0)
    deadline_label: str = Field(min_length=1, max_length=64)
    monthly_pace_paise: int = Field(default=0, ge=0)
    icon_symbol: str = Field(default="🎯", max_length=16)
    is_auto_debit: bool = False
    priority_weight: float = Field(default=1.0, ge=0.0)
    target_months: int | None = Field(default=None, ge=1)


class SavingsGoalUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=120)
    category: str | None = Field(default=None, min_length=1, max_length=64)
    target_paise: int | None = Field(default=None, gt=0)
    deadline_label: str | None = Field(default=None, min_length=1, max_length=64)
    monthly_pace_paise: int | None = Field(default=None, ge=0)
    icon_symbol: str | None = Field(default=None, max_length=16)
    is_auto_debit: bool | None = None
    status: Literal["active", "completed"] | None = None
    priority_weight: float | None = Field(default=None, ge=0.0)
    target_months: int | None = Field(default=None, ge=1)


class GoalContributeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount_paise: int = Field(gt=0)


def _goal_response(goal: models.SavingsGoal) -> SavingsGoalResponse:
    pct = round((goal.current_paise / goal.target_paise) * 100, 1) if goal.target_paise > 0 else 0.0
    return SavingsGoalResponse(
        id=goal.id,
        name=goal.name,
        category=goal.category,
        target_paise=goal.target_paise,
        current_paise=goal.current_paise,
        deadline_label=goal.deadline_label,
        monthly_pace_paise=goal.monthly_pace_paise,
        icon_symbol=goal.icon_symbol,
        is_auto_debit=goal.is_auto_debit,
        status=goal.status,
        progress_pct=pct,
        priority_weight=goal.priority_weight,
        target_months=goal.target_months,
        created_at=goal.created_at.isoformat(),
        updated_at=goal.updated_at.isoformat(),
    )


@router.get("/goals", response_model=list[SavingsGoalResponse])
def list_goals(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[SavingsGoalResponse]:
    goals = db.scalars(
        select(models.SavingsGoal)
        .where(models.SavingsGoal.user_id == current_user.id)
        .order_by(models.SavingsGoal.created_at.desc())
    ).all()
    return [_goal_response(g) for g in goals]


@router.post("/goals", response_model=SavingsGoalResponse, status_code=status.HTTP_201_CREATED)
def create_goal(
    payload: SavingsGoalCreateRequest,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SavingsGoalResponse:
    goal_status = "completed" if payload.current_paise >= payload.target_paise else "active"
    goal = models.SavingsGoal(
        user_id=current_user.id,
        name=payload.name.strip(),
        category=payload.category.strip(),
        target_paise=payload.target_paise,
        current_paise=payload.current_paise,
        deadline_label=payload.deadline_label.strip(),
        monthly_pace_paise=payload.monthly_pace_paise,
        icon_symbol=payload.icon_symbol or "🎯",
        is_auto_debit=payload.is_auto_debit,
        priority_weight=payload.priority_weight,
        target_months=payload.target_months,
        status=goal_status,
    )
    db.add(goal)
    db.commit()
    db.refresh(goal)
    return _goal_response(goal)


@router.post("/goals/{goal_id}/contribute", response_model=SavingsGoalResponse)
def contribute_to_goal(
    goal_id: str,
    payload: GoalContributeRequest,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SavingsGoalResponse:
    goal = db.scalar(
        select(models.SavingsGoal)
        .where(models.SavingsGoal.id == goal_id, models.SavingsGoal.user_id == current_user.id)
        .with_for_update()
    )
    if goal is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Savings goal not found")

    prev_pct = (goal.current_paise / goal.target_paise) * 100 if goal.target_paise > 0 else 0.0
    goal.current_paise += payload.amount_paise
    new_pct = (goal.current_paise / goal.target_paise) * 100 if goal.target_paise > 0 else 0.0

    if goal.current_paise >= goal.target_paise:
        goal.status = "completed"

    # Milestone notification checks (50% and 100%)
    if prev_pct < 50.0 and new_pct >= 50.0:
        db.add(
            models.Notification(
                user_id=current_user.id,
                type="goal_milestone",
                title=f"Goal Halfway: {goal.name}",
                body=f"Congratulations! You've crossed 50% of your savings target for '{goal.name}'.",
            )
        )
    if prev_pct < 100.0 and new_pct >= 100.0:
        db.add(
            models.Notification(
                user_id=current_user.id,
                type="goal_milestone",
                title=f"Goal Achieved: {goal.name} 🎉",
                body=f"Incredible! You have reached 100% of your savings goal for '{goal.name}'.",
            )
        )

    db.commit()
    db.refresh(goal)
    return _goal_response(goal)


@router.patch("/goals/{goal_id}", response_model=SavingsGoalResponse)
def update_goal(
    goal_id: str,
    payload: SavingsGoalUpdateRequest,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SavingsGoalResponse:
    goal = db.scalar(
        select(models.SavingsGoal).where(
            models.SavingsGoal.id == goal_id,
            models.SavingsGoal.user_id == current_user.id,
        )
    )
    if goal is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Savings goal not found")

    for k, v in payload.model_dump(exclude_unset=True).items():
        if isinstance(v, str):
            v = v.strip()
        setattr(goal, k, v)

    if goal.current_paise >= goal.target_paise:
        goal.status = "completed"

    db.commit()
    db.refresh(goal)
    return _goal_response(goal)


@router.delete("/goals/{goal_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_goal(
    goal_id: str,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    goal = db.scalar(
        select(models.SavingsGoal).where(
            models.SavingsGoal.id == goal_id,
            models.SavingsGoal.user_id == current_user.id,
        )
    )
    if goal is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Savings goal not found")
    db.delete(goal)
    db.commit()


# ---------------------------------------------------------------------------
# Notification Schemas & Endpoints
# ---------------------------------------------------------------------------

class NotificationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    type: str
    title: str
    body: str
    is_read: bool
    created_at: str


class NotificationListResponse(BaseModel):
    notifications: list[NotificationResponse]
    unread_count: int


def _notification_response(n: models.Notification) -> NotificationResponse:
    return NotificationResponse(
        id=n.id,
        type=n.type,
        title=n.title,
        body=n.body,
        is_read=n.is_read,
        created_at=n.created_at.isoformat(),
    )


@router.get("/notifications", response_model=NotificationListResponse)
def list_notifications(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> NotificationListResponse:
    notifications = db.scalars(
        select(models.Notification)
        .where(models.Notification.user_id == current_user.id)
        .order_by(models.Notification.created_at.desc())
        .limit(30)
    ).all()

    unread_count = db.scalar(
        select(func.count(models.Notification.id)).where(
            models.Notification.user_id == current_user.id,
            models.Notification.is_read.is_(False),
        )
    ) or 0

    return NotificationListResponse(
        notifications=[_notification_response(n) for n in notifications],
        unread_count=unread_count,
    )


@router.patch("/notifications/{notification_id}/read", response_model=NotificationResponse)
def mark_notification_read(
    notification_id: str,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> NotificationResponse:
    notif = db.scalar(
        select(models.Notification).where(
            models.Notification.id == notification_id,
            models.Notification.user_id == current_user.id,
        )
    )
    if notif is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found")
    notif.is_read = True
    db.commit()
    db.refresh(notif)
    return _notification_response(notif)


@router.post("/notifications/read-all")
def mark_all_notifications_read(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, str | int]:
    notifs = db.scalars(
        select(models.Notification).where(
            models.Notification.user_id == current_user.id,
            models.Notification.is_read.is_(False),
        )
    ).all()
    count = len(notifs)
    for n in notifs:
        n.is_read = True
    db.commit()
    return {"status": "ok", "marked_read": count}
