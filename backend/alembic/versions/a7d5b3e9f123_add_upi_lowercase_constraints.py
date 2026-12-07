"""add lowercase checks for UPI handles

Revision ID: a7d5b3e9f123
Revises: 4d2e5f6a7b8c
Create Date: 2026-11-04 01:31:00.000000

This migration adds database-level lowercase checks for the simulated UPI handles
used on User.upi_id and Account.upi_vpa. It is intentionally narrow: it does not
alter payment logic, ledger logic, tables, or existing unique constraints.

Preflight: if a populated database contains duplicate handles after lowercasing,
this migration raises before creating the new constraints so the operator can resolve
those collisions first.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "a7d5b3e9f123"
down_revision = "4d2e5f6a7b8c"
branch_labels = None
depends_on = None


def _raise_if_duplicate_lowercase_handles(table_name: str, column_name: str) -> None:
    bind = op.get_bind()
    if bind is None:
        raise RuntimeError(
            "Database connection is required for UPI migration preflight."
        )

    normalized = bind.execute(
        sa.text(
            f"""
            SELECT lower({column_name}) AS normalized, COUNT(*) AS duplicates
            FROM {table_name}
            WHERE {column_name} IS NOT NULL
            GROUP BY lower({column_name})
            HAVING COUNT(*) > 1
            LIMIT 1
            """
        )
    ).first()

    if normalized is not None:
        raise RuntimeError(
            f"Cannot add lowercase check for {table_name}.{column_name}: "
            f"duplicate normalized values already exist. Normalize or resolve collisions "
            f"before applying this migration."
        )


def upgrade() -> None:
    # Safe preflight: reject the migration before it changes schema if a populated
    # database already contains duplicate handles after lowercasing.
    _raise_if_duplicate_lowercase_handles("users", "upi_id")
    _raise_if_duplicate_lowercase_handles("accounts", "upi_vpa")

    op.create_check_constraint(
        "ck_users_upi_id_lowercase",
        "users",
        "upi_id IS NULL OR upi_id = lower(upi_id)",
    )
    op.create_check_constraint(
        "ck_accounts_upi_vpa_lowercase",
        "accounts",
        "upi_vpa IS NULL OR upi_vpa = lower(upi_vpa)",
    )


def downgrade() -> None:
    op.drop_constraint("ck_accounts_upi_vpa_lowercase", "accounts", type_="check")
    op.drop_constraint("ck_users_upi_id_lowercase", "users", type_="check")
