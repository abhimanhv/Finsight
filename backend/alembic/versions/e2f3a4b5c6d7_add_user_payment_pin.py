"""add payment pin columns to users

Revision ID: e2f3a4b5c6d7
Revises: d1e2f3a4b5c6
Create Date: 2026-12-09
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "e2f3a4b5c6d7"
down_revision = "d1e2f3a4b5c6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("payment_pin_hash", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "users",
        sa.Column("payment_pin_failed_attempts", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "users",
        sa.Column("payment_pin_locked_until", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("users", "payment_pin_locked_until")
    op.drop_column("users", "payment_pin_failed_attempts")
    op.drop_column("users", "payment_pin_hash")
