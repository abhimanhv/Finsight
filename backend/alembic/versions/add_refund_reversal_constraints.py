"""add constraints for refund and reversal transaction types

Revision ID: 3c2d4e5f6a7b
Revises: 2b1c3d4e5f6g
Create Date: 2026-10-18 20:40:00.000000
"""

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "3c2d4e5f6a7b"
down_revision = "2b1c3d4e5f6g"
branch_labels = None
depends_on = None

def upgrade() -> None:
    # REFUND must have destination_account_id set and source_account_id null
    op.create_check_constraint(
        "ck_transactions_refund_accounts",
        "transactions",
        "(transaction_type != 'REFUND') OR (destination_account_id IS NOT NULL AND source_account_id IS NULL)"
    )
    # REVERSAL must reference an original transaction
    op.create_check_constraint(
        "ck_transactions_reversal_original",
        "transactions",
        "(transaction_type != 'REVERSAL') OR (original_transaction_id IS NOT NULL)"
    )

def downgrade() -> None:
    op.drop_constraint("ck_transactions_refund_accounts", "transactions", type_= "check")
    op.drop_constraint("ck_transactions_reversal_original", "transactions", type_= "check")
