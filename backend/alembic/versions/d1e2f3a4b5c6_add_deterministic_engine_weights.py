"""add deterministic engine flexibility and goal priority weights

Revision ID: d1e2f3a4b5c6
Revises: c9f2e3d4b5a6
Create Date: 2026-11-19
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "d1e2f3a4b5c6"
down_revision = "c9f2e3d4b5a6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "budgets",
        sa.Column("flexibility_weight", sa.Float(), server_default="0.6", nullable=False),
    )
    op.add_column(
        "savings_goals",
        sa.Column("priority_weight", sa.Float(), server_default="1.0", nullable=False),
    )
    op.add_column(
        "savings_goals",
        sa.Column("target_months", sa.Integer(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("savings_goals", "target_months")
    op.drop_column("savings_goals", "priority_weight")
    op.drop_column("budgets", "flexibility_weight")
