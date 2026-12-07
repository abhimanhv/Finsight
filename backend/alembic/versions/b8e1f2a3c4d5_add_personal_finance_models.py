"""add personal finance models (budgets, recurring expenses, savings goals, notifications)

Revision ID: b8e1f2a3c4d5
Revises: a7d5b3e9f123
Create Date: 2026-11-16 21:54:00.000000

"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


# revision identifiers, used by Alembic.
revision = "b8e1f2a3c4d5"
down_revision = "a7d5b3e9f123"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Categories additive columns
    op.add_column(
        "categories",
        sa.Column("kind", sa.String(length=16), server_default="expense", nullable=False),
    )
    op.add_column(
        "categories",
        sa.Column("icon_symbol", sa.String(length=64), nullable=True),
    )

    # 2. Budgets table
    op.create_table(
        "budgets",
        sa.Column("id", UUID(as_uuid=False), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", UUID(as_uuid=False), nullable=False),
        sa.Column("category_name", sa.String(length=80), nullable=False),
        sa.Column("month_key", sa.String(length=7), nullable=False),
        sa.Column("limit_paise", sa.BigInteger(), nullable=False),
        sa.Column("alert_threshold_pct", sa.Integer(), server_default=sa.text("80"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_budgets_user_id_users", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_budgets"),
        sa.CheckConstraint("limit_paise > 0", name="ck_budgets_limit_positive"),
        sa.CheckConstraint("alert_threshold_pct >= 1 AND alert_threshold_pct <= 100", name="ck_budgets_threshold_pct"),
        sa.UniqueConstraint("user_id", "category_name", "month_key", name="uq_budgets_user_category_month"),
    )
    op.create_index("ix_budgets_user_id", "budgets", ["user_id"])
    op.create_index("ix_budgets_category_name", "budgets", ["category_name"])
    op.create_index("ix_budgets_month_key", "budgets", ["month_key"])

    # 3. Recurring expenses table
    op.create_table(
        "recurring_expenses",
        sa.Column("id", UUID(as_uuid=False), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", UUID(as_uuid=False), nullable=False),
        sa.Column("account_id", UUID(as_uuid=False), nullable=True),
        sa.Column("title", sa.String(length=120), nullable=False),
        sa.Column("category_name", sa.String(length=80), nullable=False),
        sa.Column("amount_paise", sa.BigInteger(), nullable=False),
        sa.Column("cadence", sa.String(length=16), server_default="monthly", nullable=False),
        sa.Column("next_due_date", sa.Date(), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_recurring_expenses_user_id_users", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], name="fk_recurring_expenses_account_id_accounts", ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_recurring_expenses"),
        sa.CheckConstraint("amount_paise > 0", name="ck_recurring_expenses_amount_positive"),
    )
    op.create_index("ix_recurring_expenses_user_id", "recurring_expenses", ["user_id"])
    op.create_index("ix_recurring_expenses_next_due_date", "recurring_expenses", ["next_due_date"])
    op.create_index("ix_recurring_expenses_user_active", "recurring_expenses", ["user_id", "is_active"])

    # 4. Savings goals table
    op.create_table(
        "savings_goals",
        sa.Column("id", UUID(as_uuid=False), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", UUID(as_uuid=False), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("category", sa.String(length=64), nullable=False),
        sa.Column("target_paise", sa.BigInteger(), nullable=False),
        sa.Column("current_paise", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("deadline_label", sa.String(length=64), nullable=False),
        sa.Column("monthly_pace_paise", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("icon_symbol", sa.String(length=16), server_default="🎯", nullable=False),
        sa.Column("is_auto_debit", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="active", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_savings_goals_user_id_users", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_savings_goals"),
        sa.CheckConstraint("target_paise > 0", name="ck_savings_goals_target_positive"),
        sa.CheckConstraint("current_paise >= 0", name="ck_savings_goals_current_non_negative"),
        sa.CheckConstraint("monthly_pace_paise >= 0", name="ck_savings_goals_pace_non_negative"),
    )
    op.create_index("ix_savings_goals_user_id", "savings_goals", ["user_id"])
    op.create_index("ix_savings_goals_user_status", "savings_goals", ["user_id", "status"])

    # 5. Notifications table
    op.create_table(
        "notifications",
        sa.Column("id", UUID(as_uuid=False), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", UUID(as_uuid=False), nullable=False),
        sa.Column("type", sa.String(length=32), nullable=False),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("is_read", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_notifications_user_id_users", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_notifications"),
    )
    op.create_index("ix_notifications_user_id", "notifications", ["user_id"])
    op.create_index("ix_notifications_user_is_read", "notifications", ["user_id", "is_read"])
    op.create_index("ix_notifications_created_at", "notifications", ["created_at"])


def downgrade() -> None:
    op.drop_table("notifications")
    op.drop_table("savings_goals")
    op.drop_table("recurring_expenses")
    op.drop_table("budgets")
    op.drop_column("categories", "icon_symbol")
    op.drop_column("categories", "kind")
