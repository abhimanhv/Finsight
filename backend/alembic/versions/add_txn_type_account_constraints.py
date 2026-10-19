"""add transaction type account constraints

Revision ID: 2b1c3d4e5f6g
Revises: 1ddc9367b2ba
Create Date: 2026-10-18 20:30:00.000000
"""

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "2b1c3d4e5f6g"
down_revision = "1ddc9367b2ba"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Ensure appropriate accounts are set for each transaction type
    op.create_check_constraint(
        "ck_transactions_transfer_accounts",
        "transactions",
        "(transaction_type != 'TRANSFER') OR (source_account_id IS NOT NULL AND destination_account_id IS NOT NULL)"
    )
    op.create_check_constraint(
        "ck_transactions_deposit_destination",
        "transactions",
        "(transaction_type != 'DEPOSIT') OR (destination_account_id IS NOT NULL AND source_account_id IS NULL)"
    )
    op.create_check_constraint(
        "ck_transactions_withdrawal_source",
        "transactions",
        "(transaction_type != 'WITHDRAWAL') OR (source_account_id IS NOT NULL AND destination_account_id IS NULL)"
    )
    # Additional constraints for REFUND and REVERSAL can be added later.


def downgrade() -> None:
    op.drop_constraint("ck_transactions_transfer_accounts", "transactions", type_="check")
    op.drop_constraint("ck_transactions_deposit_destination", "transactions", type_="check")
    op.drop_constraint("ck_transactions_withdrawal_source", "transactions", type_="check")
