"""Idempotently create FinSight demo users and realistic ledger-backed activity."""

from __future__ import annotations

import os
import re
from datetime import date, datetime, timezone

from pwdlib import PasswordHash
from sqlalchemy import func, select, text, update

from app import database, models
from app.services import transactions


DEMO_PASSWORD_ENV = "FINSIGHT_DEMO_PASSWORD"
PASSWORD_HASHER = PasswordHash.recommended()
USERS = (
    {
        "email": "demo@finsight.local",
        "phone_e164": "+919876543210",
        "display_name": "Abhi Gowda",
        "upi_id": "abhi@finsight",
    },
    {
        "email": "vikram@finsight.local",
        "phone_e164": "+919876543211",
        "display_name": "Vikram Seth",
        "upi_id": "vikram@finsight",
    },
)


def _month_at(now: datetime, offset: int, day: int = 5) -> datetime:
    month_index = now.year * 12 + now.month - 1 + offset
    year, month = divmod(month_index, 12)
    return datetime(year, month + 1, min(day, now.day), 9, tzinfo=timezone.utc)


def _get_or_create_user(db, values: dict, password: str) -> tuple[models.User, bool]:
    email_user = db.scalar(select(models.User).where(models.User.email == values["email"]))
    phone_user = db.scalar(
        select(models.User).where(models.User.phone_e164 == values["phone_e164"])
    )
    if email_user is not None and phone_user is not None and email_user.id != phone_user.id:
        raise RuntimeError(
            f"Demo identity conflict for {values['email']}: email and phone belong to different users."
        )
    user = email_user or phone_user
    created = user is None
    if created:
        user = models.User(
            email=values["email"],
            phone_e164=values["phone_e164"],
            display_name=values["display_name"],
            upi_id=values["upi_id"],
            password_hash=PASSWORD_HASHER.hash(password),
            is_active=True,
        )
        db.add(user)
        db.flush()
    else:
        if user.email != values["email"] or user.phone_e164 != values["phone_e164"]:
            raise RuntimeError(
                f"Demo identity conflict for {values['email']}; refusing to rewrite an existing account."
            )
        if user.upi_id not in (None, values["upi_id"]):
            raise RuntimeError(
                f"UPI handle conflict for {values['email']}; refusing to replace an existing handle."
            )
        if user.upi_id is None:
            user.upi_id = values["upi_id"]
        if not user.password_hash:
            user.password_hash = PASSWORD_HASHER.hash(password)
    return user, created


def _get_or_create_wallet(db, user: models.User, handle: str) -> models.Account:
    account = db.scalar(
        select(models.Account)
        .where(
            models.Account.user_id == user.id,
            models.Account.account_type == models.AccountType.WALLET,
        )
        .order_by(models.Account.created_at)
    )
    handle_owner = db.scalar(
        select(models.Account).where(models.Account.upi_vpa == handle)
    )
    if handle_owner is not None and handle_owner.user_id != user.id:
        raise RuntimeError(f"Wallet handle {handle} is already assigned to another user.")
    if account is None:
        account = models.Account(
            user_id=user.id,
            account_type=models.AccountType.WALLET,
            name="FinSight Wallet",
            institution_name="FinSight",
            upi_vpa=handle,
            currency="INR",
            is_active=True,
        )
        db.add(account)
        db.flush()
    else:
        account.upi_vpa = handle
        account.is_active = True
    return account


def _get_or_create_category(db, user_id: str, name: str, kind: str = "expense"):
    category = db.scalar(
        select(models.Category).where(
            models.Category.user_id == user_id,
            models.Category.name == name,
        )
    )
    if category is None:
        category = models.Category(
            user_id=user_id,
            name=name,
            kind=kind,
            is_system=True,
        )
        db.add(category)
        db.flush()
    return category


def _seed_ledger(
    *,
    user_id: str,
    account_id: str,
    category_id: str | None,
    amount_paise: int,
    transaction_type: models.TransactionType,
    description: str,
    counterparty_name: str,
    idempotency_key: str,
    transacted_at: datetime,
) -> None:
    transaction = transactions.create_transaction(
        user_id=user_id,
        transaction_type=transaction_type,
        amount_paise=amount_paise,
        source_account_id=(
            account_id if transaction_type == models.TransactionType.WITHDRAWAL else None
        ),
        destination_account_id=(
            account_id if transaction_type == models.TransactionType.DEPOSIT else None
        ),
        category_id=category_id,
        description=description,
        counterparty_name=counterparty_name,
        idempotency_key=idempotency_key,
    )
    with database.SessionLocal() as db:
        db.execute(
            update(models.Transaction)
            .where(models.Transaction.id == transaction.id)
            .values(transacted_at=transacted_at)
        )
        db.commit()


def _seed_personal_finance(db, user: models.User, account: models.Account, now: datetime) -> None:
    month_key = now.strftime("%Y-%m")
    budgets = {
        "Food": 1_200_000,
        "Housing": 3_000_000,
        "Shopping": 1_500_000,
    }
    for category_name, limit in budgets.items():
        row = db.scalar(
            select(models.Budget).where(
                models.Budget.user_id == user.id,
                models.Budget.category_name == category_name,
                models.Budget.month_key == month_key,
            )
        )
        if row is None:
            db.add(
                models.Budget(
                    user_id=user.id,
                    category_name=category_name,
                    month_key=month_key,
                    limit_paise=limit,
                    alert_threshold_pct=80,
                )
            )

    recurring = (
        ("Apartment Rent", "Housing", 2_800_000, 1),
        ("Airtel Broadband", "Utilities", 99_900, 12),
    )
    for title, category_name, amount, due_day in recurring:
        row = db.scalar(
            select(models.RecurringExpense).where(
                models.RecurringExpense.user_id == user.id,
                models.RecurringExpense.title == title,
            )
        )
        if row is None:
            row = models.RecurringExpense(
                user_id=user.id,
                account_id=account.id,
                title=title,
                category_name=category_name,
                amount_paise=amount,
                cadence="monthly",
                next_due_date=date(now.year, now.month, min(due_day, 28)),
                is_active=True,
            )
            db.add(row)
        else:
            row.account_id = account.id
            row.category_name = category_name
            row.amount_paise = amount
            row.cadence = "monthly"
            row.next_due_date = date(now.year, now.month, min(due_day, 28))
            row.is_active = True

    goals = (
        ("Emergency Fund", "emergency", 1_000_000_000, 250_000_000, 15_000_000, "🛟"),
        ("Laptop Upgrade", "electronics", 150_000_000, 35_000_000, 8_000_000, "💻"),
    )
    for name, category, target, current, pace, icon in goals:
        row = db.scalar(
            select(models.SavingsGoal).where(
                models.SavingsGoal.user_id == user.id,
                models.SavingsGoal.name == name,
            )
        )
        if row is None:
            row = models.SavingsGoal(
                user_id=user.id,
                name=name,
                category=category,
                target_paise=target,
                current_paise=current,
                deadline_label="Within 12 months",
                monthly_pace_paise=pace,
                icon_symbol=icon,
                status="active",
            )
            db.add(row)
        else:
            row.category = category
            row.target_paise = target
            row.current_paise = current
            row.deadline_label = "Within 12 months"
            row.monthly_pace_paise = pace
            row.icon_symbol = icon
            row.status = "active"

    notifications = (
        (
            "budget_alert",
            "Food budget reminder",
            "Your Food budget is ready to track this month.",
        ),
        (
            "bill_reminder",
            "Upcoming apartment rent",
            "Your monthly apartment rent is due soon.",
        ),
    )
    for notification_type, title, body in notifications:
        existing = db.scalar(
            select(models.Notification).where(
                models.Notification.user_id == user.id,
                models.Notification.type == notification_type,
                models.Notification.title == title,
            )
        )
        if existing is None:
            db.add(
                models.Notification(
                    user_id=user.id,
                    type=notification_type,
                    title=title,
                    body=body,
                    is_read=False,
                )
            )
    db.commit()


def seed_demo_data() -> dict:
    password = os.getenv(DEMO_PASSWORD_ENV)
    if not password or len(password) < 12:
        raise RuntimeError(
            f"Set {DEMO_PASSWORD_ENV} to the requested demo password before running this script."
        )
    if not re.fullmatch(r"\+[1-9][0-9]{7,14}", USERS[0]["phone_e164"]):
        raise RuntimeError("Invalid configured demo phone number.")

    now = datetime.now(timezone.utc)
    with database.SessionLocal() as db:
        db_name = db.execute(text("SELECT current_database()")).scalar_one()
        if db_name != "postgres":
            raise RuntimeError(
                "Refusing live demo seeding: application database must be postgres."
            )

        users: dict[str, tuple[models.User, models.Account]] = {}
        created_count = 0
        for values in USERS:
            user, created = _get_or_create_user(db, values, password)
            created_count += int(created)
            account = _get_or_create_wallet(db, user, values["upi_id"])
            users[values["email"]] = (user, account)
        db.commit()

        demo_user, wallet = users["demo@finsight.local"]
        categories = {
            name: _get_or_create_category(db, demo_user.id, name)
            for name in ("Income", "Housing", "Food", "Transit", "Utilities", "Fitness", "Shopping")
        }
        db.commit()

        expense_rows = (
            ("Apartment Rent", "Housing", 2_800_000),
            ("Weekly groceries", "Food", 600_000),
            ("Swiggy dinner", "Food", 220_000),
            ("Zomato dining", "Food", 180_000),
            ("Metro commute", "Transit", 250_000),
            ("Uber rides", "Transit", 180_000),
            ("Airtel Fiber", "Utilities", 99_900),
            ("Cult.fit membership", "Fitness", 180_000),
            ("Household shopping", "Shopping", 450_000),
        )
        transaction_count = 0
        for month_offset in (-2, -1, 0):
            month_at = _month_at(now, month_offset)
            month_key = month_at.strftime("%Y-%m")
            _seed_ledger(
                user_id=demo_user.id,
                account_id=wallet.id,
                category_id=categories["Income"].id,
                amount_paise=12_500_000,
                transaction_type=models.TransactionType.DEPOSIT,
                description="Monthly salary deposit",
                counterparty_name="Employer Payroll",
                idempotency_key=f"demo:v1:{month_key}:salary",
                transacted_at=month_at,
            )
            transaction_count += 1
            for index, (description, category_name, amount) in enumerate(expense_rows):
                _seed_ledger(
                    user_id=demo_user.id,
                    account_id=wallet.id,
                    category_id=categories[category_name].id,
                    amount_paise=amount,
                    transaction_type=models.TransactionType.WITHDRAWAL,
                    description=description,
                    counterparty_name=description,
                    idempotency_key=f"demo:v1:{month_key}:expense:{index}",
                    transacted_at=month_at,
                )
                transaction_count += 1
            if month_offset == 0:
                _seed_ledger(
                    user_id=demo_user.id,
                    account_id=wallet.id,
                    category_id=categories["Shopping"].id,
                    amount_paise=3_450_000,
                    transaction_type=models.TransactionType.WITHDRAWAL,
                    description="Emergency electronics repair",
                    counterparty_name="Emergency electronics repair",
                    idempotency_key=f"demo:v1:{month_key}:emergency-repair",
                    transacted_at=month_at,
                )
                transaction_count += 1

        _seed_personal_finance(db, demo_user, wallet, now)

        peer_user, _ = users["vikram@finsight.local"]
        return {
            "created_users": created_count,
            "demo_user_id": demo_user.id,
            "peer_user_id": peer_user.id,
            "seeded_transaction_attempts": transaction_count,
            "budget_count": db.scalar(
                select(func.count(models.Budget.id)).where(
                    models.Budget.user_id == demo_user.id,
                    models.Budget.month_key == now.strftime("%Y-%m"),
                )
            ),
            "recurring_expense_count": db.scalar(
                select(func.count(models.RecurringExpense.id)).where(
                    models.RecurringExpense.user_id == demo_user.id,
                    models.RecurringExpense.is_active.is_(True),
                )
            ),
            "savings_goal_count": db.scalar(
                select(func.count(models.SavingsGoal.id)).where(
                    models.SavingsGoal.user_id == demo_user.id,
                    models.SavingsGoal.status == "active",
                )
            ),
            "notification_count": db.scalar(
                select(func.count(models.Notification.id)).where(
                    models.Notification.user_id == demo_user.id,
                )
            ),
            "posted_transaction_count": db.scalar(
                select(func.count(models.Transaction.id)).where(
                    models.Transaction.user_id == demo_user.id,
                    models.Transaction.status == models.TransactionStatus.POSTED,
                    models.Transaction.idempotency_key.like("demo:v1:%"),
                )
            ),
        }


def main() -> None:
    result = seed_demo_data()
    print(
        "Demo data seeded idempotently: "
        f"{result['created_users']} user(s) created; "
        f"{result['posted_transaction_count']} seeded ledger transactions; "
        f"{result['budget_count']} budgets, "
        f"{result['recurring_expense_count']} recurring expenses, "
        f"{result['savings_goal_count']} active goals, "
        f"{result['notification_count']} notifications."
    )


if __name__ == "__main__":
    main()
