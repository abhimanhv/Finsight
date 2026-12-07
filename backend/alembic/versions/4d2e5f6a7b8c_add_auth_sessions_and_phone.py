"""add refresh sessions and normalized user phone

Revision ID: 4d2e5f6a7b8c
Revises: 3c2d4e5f6a7b
Create Date: 2026-10-23 00:00:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "4d2e5f6a7b8c"
down_revision = "3c2d4e5f6a7b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Nullable preserves existing users; registration requires this field in
    # application code. Do not make password_hash non-null without a preflight.
    op.add_column(
        "users",
        sa.Column(
            "phone_e164",
            sa.String(length=16),
            nullable=True,
            comment="Normalized E.164 phone number; verification is a future milestone",
        ),
    )
    op.create_unique_constraint("uq_users_phone_e164", "users", ["phone_e164"])
    op.create_check_constraint(
        "ck_users_phone_e164_format",
        "users",
        "phone_e164 IS NULL OR phone_e164 ~ '^\\+[1-9][0-9]{7,14}$'",
    )

    op.create_table(
        "auth_sessions",
        sa.Column("id", sa.UUID(as_uuid=False), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", sa.UUID(as_uuid=False), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rotated_from_session_id", sa.UUID(as_uuid=False), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["rotated_from_session_id"], ["auth_sessions.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash", name="uq_auth_sessions_token_hash"),
    )
    op.create_index("ix_auth_sessions_user_id", "auth_sessions", ["user_id"])
    op.create_index("ix_auth_sessions_expires_at", "auth_sessions", ["expires_at"])


def downgrade() -> None:
    op.drop_index("ix_auth_sessions_expires_at", table_name="auth_sessions")
    op.drop_index("ix_auth_sessions_user_id", table_name="auth_sessions")
    op.drop_table("auth_sessions")
    op.drop_constraint("ck_users_phone_e164_format", "users", type_="check")
    op.drop_constraint("uq_users_phone_e164", "users", type_="unique")
    op.drop_column("users", "phone_e164")
