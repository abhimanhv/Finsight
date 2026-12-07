"""add persisted FinAI chat messages

Revision ID: c9f2e3d4b5a6
Revises: b8e1f2a3c4d5
Create Date: 2026-11-16 22:45:00.000000
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


revision = "c9f2e3d4b5a6"
down_revision = "b8e1f2a3c4d5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "finai_chat_messages",
        sa.Column(
            "id",
            UUID(as_uuid=False),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", UUID(as_uuid=False), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("intent", sa.String(length=32), nullable=True),
        sa.Column("grounded_metrics_json", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "role IN ('user', 'assistant')",
            name="ck_finai_chat_messages_role",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_finai_chat_messages_user_id_users",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_finai_chat_messages"),
    )
    op.create_index(
        "ix_finai_chat_messages_user_id",
        "finai_chat_messages",
        ["user_id"],
    )


def downgrade() -> None:
    op.drop_table("finai_chat_messages")
