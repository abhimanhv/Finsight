"""
FinSight SQLAlchemy database models — Stage B.

Design notes:
  - All primary keys are server-generated UUIDs (gen_random_uuid()) for global uniqueness.
  - Monetary amounts are stored as integer paise (1 INR = 100 paise) to avoid floating-point errors.
  - There is deliberately NO authoritative balance column on Account. Balances are always
    derived at query time by summing LedgerEntry rows for a given account, filtered to
    POSTED transactions. This prevents silent balance drift from direct column updates.
  - Multi-row financial invariants (e.g., that a transfer's two ledger entries net to zero)
    CANNOT be fully enforced by single-table DB constraints alone. These invariants are the
    responsibility of the service layer. See comments on LedgerEntry.

Idempotency:
  - Transaction.idempotency_key + Transaction.user_id forms a unique pair so that retried
    payment submissions (e.g. from the mobile client) do not create duplicates.
"""

import enum
from datetime import date, datetime, timezone

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Float,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------

class AccountType(str, enum.Enum):
    """Simulated account types supported by FinSight."""
    SAVINGS   = "SAVINGS"
    CURRENT   = "CURRENT"
    WALLET    = "WALLET"    # e.g. simulated UPI wallet
    GOAL_SAVINGS = "GOAL_SAVINGS"


class TransactionType(str, enum.Enum):
    """
    Describes the nature of the financial event.

    TRANSFER         – movement between two FinSight accounts owned by the user.
    UPI_PAYMENT      – simulated outgoing UPI payment (to external party).
    UPI_RECEIPT      – simulated incoming UPI credit (from external party).
    CASH_INCOME      – manual cash / card income (offline; no account balance change).
    CASH_EXPENSE     – manual cash / card expense (offline; no account balance change).
    OPENING_BALANCE  – synthetic entry that seeds a demo account with an initial balance.
    REVERSAL         – explicit reversal/refund, linked to an original transaction.
    """
    TRANSFER        = "TRANSFER"
    UPI_PAYMENT     = "UPI_PAYMENT"
    UPI_RECEIPT     = "UPI_RECEIPT"
    CASH_INCOME     = "CASH_INCOME"
    CASH_EXPENSE    = "CASH_EXPENSE"
    OPENING_BALANCE = "OPENING_BALANCE"
    REVERSAL        = "REVERSAL"
    DEPOSIT         = "DEPOSIT"
    WITHDRAWAL      = "WITHDRAWAL"
    REFUND          = "REFUND"


class TransactionStatus(str, enum.Enum):
    """
    Lifecycle status of a transaction.

    Only POSTED transactions must be included when deriving account balances.
    PENDING transactions are in-flight; FAILED / CANCELLED never affected any balance.
    REVERSED transactions have a corresponding REVERSAL transaction that negates them.
    """
    PENDING   = "PENDING"
    POSTED    = "POSTED"
    FAILED    = "FAILED"
    CANCELLED = "CANCELLED"
    REVERSED  = "REVERSED"


class LedgerDirection(str, enum.Enum):
    """
    Canonical direction for a ledger entry.
    DEBIT  – money leaves the account (balance decreases).
    CREDIT – money enters the account (balance increases).
    """
    DEBIT  = "DEBIT"
    CREDIT = "CREDIT"


# ---------------------------------------------------------------------------
# Helper: reusable timestamp mixin
# ---------------------------------------------------------------------------

def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# User
# ---------------------------------------------------------------------------

class User(Base):
    """
    Represents a FinSight application user.

    Emails are stored lower-cased via a DB-level check constraint so the
    uniqueness index is case-insensitive without requiring a function index.
    The service layer must normalise the value before writing.

    upi_id is the user's simulated UPI handle (e.g. "abhi@finsight").
    It is optional (nullable) because it is assigned after account creation,
    and unique when present.

    is_active allows soft-deactivation without cascading deletes.
    phone_e164 is optional at the schema level so existing rows can be migrated
    safely, but new registrations always require a normalized E.164 number.
    """
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(
    UUID(as_uuid=False),
    primary_key=True,
    server_default=text("gen_random_uuid()"),
    )
    email: Mapped[str] = mapped_column(
        String(254),
        nullable=False,
        comment="Stored lower-cased. Service layer must normalise before write.",
    )
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    phone_e164: Mapped[str | None] = mapped_column(
        String(16),
        nullable=True,
        comment="Normalized E.164 phone number; verification is a future milestone",
    )
    upi_id: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        comment="Simulated UPI handle, e.g. user@finsight",
    )
    password_hash: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        comment="Argon2id password hash",
    )
    payment_pin_hash: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        comment="Argon2id payment PIN hash",
    )
    payment_pin_failed_attempts: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )
    payment_pin_locked_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    # Relationships
    accounts: Mapped[list["Account"]] = relationship(
        "Account", back_populates="user", cascade="all, delete-orphan"
    )
    categories: Mapped[list["Category"]] = relationship(
        "Category", back_populates="user", cascade="all, delete-orphan"
    )
    transactions: Mapped[list["Transaction"]] = relationship(
        "Transaction", back_populates="user", cascade="all, delete-orphan"
    )
    auth_sessions: Mapped[list["AuthSession"]] = relationship(
        "AuthSession", back_populates="user", cascade="all, delete-orphan"
    )
    budgets: Mapped[list["Budget"]] = relationship(
        "Budget", back_populates="user", cascade="all, delete-orphan"
    )
    recurring_expenses: Mapped[list["RecurringExpense"]] = relationship(
        "RecurringExpense", back_populates="user", cascade="all, delete-orphan"
    )
    savings_goals: Mapped[list["SavingsGoal"]] = relationship(
        "SavingsGoal", back_populates="user", cascade="all, delete-orphan"
    )
    notifications: Mapped[list["Notification"]] = relationship(
        "Notification", back_populates="user", cascade="all, delete-orphan"
    )
    finai_chat_messages: Mapped[list["FinAIChatMessage"]] = relationship(
        "FinAIChatMessage", back_populates="user", cascade="all, delete-orphan"
    )

    __table_args__ = (
        UniqueConstraint("email", name="uq_users_email"),
        UniqueConstraint("phone_e164", name="uq_users_phone_e164"),
        UniqueConstraint("upi_id", name="uq_users_upi_id"),
        # Enforce lower-case storage at DB level
        CheckConstraint("email = lower(email)", name="ck_users_email_lowercase"),
        CheckConstraint(
            "phone_e164 IS NULL OR phone_e164 ~ '^\\+[1-9][0-9]{7,14}$'",
            name="ck_users_phone_e164_format",
        ),
        CheckConstraint(
            "upi_id IS NULL OR upi_id = lower(upi_id)",
            name="ck_users_upi_id_lowercase",
        ),
        # upi_id uniqueness index ignores NULLs automatically in PostgreSQL
        Index("ix_users_email", "email"),
    )

    def __repr__(self) -> str:
        return f"<User id={self.id!r} email={self.email!r}>"


class AuthSession(Base):
    """A server-stored, rotating refresh-token session.

    Only a SHA-256 digest of the opaque refresh token is stored. A revoked
    session can never be refreshed again, which detects token replay after a
    successful rotation.
    """
    __tablename__ = "auth_sessions"

    id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), primary_key=True, server_default=text("gen_random_uuid()")
    )
    user_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rotated_from_session_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("auth_sessions.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    user: Mapped["User"] = relationship("User", back_populates="auth_sessions")

    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_auth_sessions_token_hash"),
        Index("ix_auth_sessions_user_id", "user_id"),
        Index("ix_auth_sessions_expires_at", "expires_at"),
    )


# ---------------------------------------------------------------------------
# Account
# ---------------------------------------------------------------------------

class Account(Base):
    """
    Represents a simulated bank / wallet account belonging to a User.

    IMPORTANT — there is no balance column here. The authoritative balance
    must be derived by the service layer:
        SELECT COALESCE(SUM(amount_paise * CASE direction WHEN 'CREDIT' THEN 1 ELSE -1 END), 0)
        FROM ledger_entries le
        JOIN transactions t ON t.id = le.transaction_id
        WHERE le.account_id = <id> AND t.status = 'POSTED'

    currency defaults to "INR".

    upi_vpa is the Virtual Payment Address tied to this specific account
    (distinct from the user-level upi_id). It is optional and globally unique.

    Cross-user constraint: account.user_id is FK to users.id. The service
    layer must verify that the requesting user owns the account before
    allowing any write operation.
    """
    __tablename__ = "accounts"

    id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), primary_key=True, server_default=text("gen_random_uuid()")
    )
    user_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    account_type: Mapped[AccountType] = mapped_column(
        Enum(AccountType, name="account_type_enum"), nullable=False
    )
    name: Mapped[str] = mapped_column(
        String(120), nullable=False, comment="Human-readable label, e.g. 'HDFC Savings'"
    )
    institution_name: Mapped[str | None] = mapped_column(
        String(120),
        nullable=True,
        comment="Simulated bank or wallet name",
    )
    masked_number: Mapped[str | None] = mapped_column(
        String(4),
        nullable=True,
        comment="Last 4 digits of simulated account/card number",
    )
    currency: Mapped[str] = mapped_column(
        String(3), nullable=False, default="INR"
    )
    upi_vpa: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        comment="Simulated UPI Virtual Payment Address for this account",
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    # Relationships
    user: Mapped["User"] = relationship("User", back_populates="accounts")
    ledger_entries: Mapped[list["LedgerEntry"]] = relationship(
        "LedgerEntry", back_populates="account", cascade="all, delete-orphan"
    )

    __table_args__ = (
        UniqueConstraint("upi_vpa", name="uq_accounts_upi_vpa"),
        CheckConstraint(
            "upi_vpa IS NULL OR upi_vpa = lower(upi_vpa)",
            name="ck_accounts_upi_vpa_lowercase",
        ),
        Index("ix_accounts_user_id", "user_id"),
        Index("ix_accounts_user_id_active", "user_id", "is_active"),
    )

    def __repr__(self) -> str:
        return f"<Account id={self.id!r} name={self.name!r} user_id={self.user_id!r}>"


# ---------------------------------------------------------------------------
# Category
# ---------------------------------------------------------------------------

class Category(Base):
    """
    User-defined spending / income category.

    Categories are per-user; a user can maintain a private taxonomy.
    is_system marks seed categories provided by FinSight at registration;
    those should not be deleted or renamed by the user (enforced by service layer).

    Cross-user constraint: category.user_id FK enforces that a category
    belongs to one user. Queries joining Category must always filter by user_id.
    """
    __tablename__ = "categories"

    id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), primary_key=True, server_default=text("gen_random_uuid()")
    )
    user_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default="expense", server_default="expense")
    icon: Mapped[str | None] = mapped_column(String(64), nullable=True)
    icon_symbol: Mapped[str | None] = mapped_column(String(64), nullable=True)
    color_hex: Mapped[str | None] = mapped_column(String(7), nullable=True)
    is_system: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        comment="True for categories seeded by FinSight at user creation",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    # Relationships
    user: Mapped["User"] = relationship("User", back_populates="categories")
    transactions: Mapped[list["Transaction"]] = relationship(
        "Transaction", back_populates="category"
    )

    __table_args__ = (
        # A user cannot have two categories with the same name
        UniqueConstraint("user_id", "name", name="uq_categories_user_id_name"),
        Index("ix_categories_user_id", "user_id"),
    )

    def __repr__(self) -> str:
        return f"<Category id={self.id!r} name={self.name!r}>"


# ---------------------------------------------------------------------------
# Transaction
# ---------------------------------------------------------------------------

class Transaction(Base):
    """
    Describes a financial event from the user's perspective.

    Key design decisions:
    ─────────────────────
    amount_paise  – Always a positive integer (paise). The *direction* of money
                    is captured by the transaction_type and the associated
                    LedgerEntry rows. A DB CHECK constraint enforces positivity.

    status        – Only POSTED transactions contribute to derived account balances.
                    The service layer must not create ledger entries for non-POSTED
                    transactions, or must exclude non-POSTED entries during balance
                    derivation.

    idempotency_key – A client-supplied opaque string used to deduplicate retried
                    submissions. The unique constraint (user_id, idempotency_key)
                    ensures that retries from the same user do not insert duplicates.
                    The client generates this key before sending the request.

    source_account_id / destination_account_id:
    ─────────────────────────────────────────────
    For TRANSFER type: both are set; both must be owned by the same user
    (cross-user constraint enforced by service layer — the schema only has
    FK integrity to the accounts table, not a CHECK that
    source.user_id = destination.user_id = transaction.user_id).

    For UPI_PAYMENT:    source_account_id is set, destination_account_id is NULL.
    For UPI_RECEIPT:    source_account_id is NULL, destination_account_id is set.
    For CASH_INCOME/EXPENSE: both are NULL (offline; no simulated account balance change).
    For OPENING_BALANCE: destination_account_id is set, source_account_id is NULL.
    For REVERSAL:        mirrors the original transaction's account assignment in reverse.

    original_transaction_id:
    ─────────────────────────
    For REVERSAL type, points to the transaction being reversed/refunded.
    The DB enforces referential integrity; the service layer enforces that
    you can only reverse a POSTED transaction that hasn't already been reversed.

    Ledger integrity:
    ─────────────────
    A Transaction record alone does not change balances. Balance changes happen
    ONLY through LedgerEntry rows linked to this transaction.
    For TRANSFER: exactly two LedgerEntry rows (one DEBIT, one CREDIT) with
    equal absolute amounts must be written atomically by the service layer.
    The schema CANNOT enforce this multi-row invariant; it is a service contract.
    """
    __tablename__ = "transactions"

    id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), primary_key=True, server_default=text("gen_random_uuid()")
    )
    user_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        comment="Owner of this transaction record",
    )
    transaction_type: Mapped[TransactionType] = mapped_column(
        Enum(TransactionType, name="transaction_type_enum"), nullable=False
    )
    status: Mapped[TransactionStatus] = mapped_column(
        Enum(TransactionStatus, name="transaction_status_enum"),
        nullable=False,
        default=TransactionStatus.PENDING,
    )
    amount_paise: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        comment="Positive integer, 1 INR = 100 paise",
    )
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")

    # Accounts involved
    source_account_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("accounts.id", ondelete="RESTRICT"),
        nullable=True,
        comment="Account money is debited from; NULL for cash income / UPI receipts",
    )
    destination_account_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("accounts.id", ondelete="RESTRICT"),
        nullable=True,
        comment="Account money is credited to; NULL for cash expenses / UPI payments",
    )

    # UPI metadata
    upi_reference: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        comment="Simulated UPI transaction reference number",
    )
    counterparty_upi_id: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        comment="External UPI handle of the counterparty (sender or receiver)",
    )
    counterparty_name: Mapped[str | None] = mapped_column(
        String(120), nullable=True
    )

    # Categorisation & description
    category_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("categories.id", ondelete="SET NULL"),
        nullable=True,
    )
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Idempotency
    idempotency_key: Mapped[str | None] = mapped_column(
        String(128),
        nullable=True,
        comment="Client-generated key for deduplication; unique per user when present",
    )

    # Reversal linkage
    original_transaction_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("transactions.id", ondelete="RESTRICT"),
        nullable=True,
        comment="For REVERSAL type: the transaction this reversal negates",
    )

    # Timestamps
    transacted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utcnow,
        comment="When the financial event occurred (may differ from created_at for imports)",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    # Relationships
    user: Mapped["User"] = relationship("User", back_populates="transactions")
    category: Mapped["Category | None"] = relationship(
        "Category", back_populates="transactions"
    )
    source_account: Mapped["Account | None"] = relationship(
        "Account", foreign_keys=[source_account_id]
    )
    destination_account: Mapped["Account | None"] = relationship(
        "Account", foreign_keys=[destination_account_id]
    )
    ledger_entries: Mapped[list["LedgerEntry"]] = relationship(
        "LedgerEntry", back_populates="transaction", cascade="all, delete-orphan"
    )
    original_transaction: Mapped["Transaction | None"] = relationship(
        "Transaction", remote_side="Transaction.id", foreign_keys=[original_transaction_id]
    )

    __table_args__ = (
        # Amount must be a positive number of paise
        CheckConstraint("amount_paise > 0", name="ck_transactions_amount_positive"),
        # Idempotency: a user cannot submit two distinct events with the same key
        UniqueConstraint(
            "user_id", "idempotency_key", name="uq_transactions_user_idempotency_key"
        ),
        Index("ix_transactions_user_id", "user_id"),
        Index("ix_transactions_user_id_status", "user_id", "status"),
        Index("ix_transactions_user_id_transacted_at", "user_id", "transacted_at"),
        Index("ix_transactions_source_account_id", "source_account_id"),
        Index("ix_transactions_destination_account_id", "destination_account_id"),
        Index("ix_transactions_original_transaction_id", "original_transaction_id"),
    )

    def __repr__(self) -> str:
        return (
            f"<Transaction id={self.id!r} type={self.transaction_type.value!r} "
            f"status={self.status.value!r} amount_paise={self.amount_paise!r}>"
        )


# ---------------------------------------------------------------------------
# LedgerEntry
# ---------------------------------------------------------------------------

class LedgerEntry(Base):
    """
    Records how a specific account balance was affected by a Transaction.

    One LedgerEntry = one line in the account's statement.

    amount_paise:
    ─────────────
    Always stored as a POSITIVE integer. The *direction* of the movement is
    captured by the `direction` enum column (DEBIT or CREDIT). A DB CHECK
    constraint enforces amount_paise > 0.

    Balance derivation from ledger entries:
        balance = SUM(CASE direction WHEN 'CREDIT' THEN amount_paise ELSE -amount_paise END)
                  WHERE account_id = <id> AND transaction status = 'POSTED'

    Ledger integrity limitations (service-layer responsibilities):
    ─────────────────────────────────────────────────────────────
    1. For TRANSFER transactions: the service layer must atomically insert
       exactly one DEBIT entry (source account) and one CREDIT entry
       (destination account) with equal amount_paise values. The database
       cannot enforce this multi-row equality constraint within a single
       CHECK clause across tables.
    2. The service layer must ensure account_id.user_id == transaction.user_id
       to prevent cross-user ledger contamination. A DB CHECK across two FK
       targets is not supported by PostgreSQL without a trigger; this is an
       explicit service-layer contract.
    3. LedgerEntry rows must only be created for POSTED transactions (or as
       part of the atomic transition to POSTED). This is also a service
       contract.

    Cross-user guard:
    ─────────────────
    account_id FK → accounts.user_id is one hop away. The DB cannot directly
    verify that the account's owner matches the transaction's user_id without
    a trigger. The service layer verifies this before any insert.
    """
    __tablename__ = "ledger_entries"

    id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), primary_key=True, server_default=text("gen_random_uuid()")
    )
    transaction_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("transactions.id", ondelete="CASCADE"),
        nullable=False,
    )
    account_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("accounts.id", ondelete="RESTRICT"),
        nullable=False,
    )
    direction: Mapped[LedgerDirection] = mapped_column(
        Enum(LedgerDirection, name="ledger_direction_enum"), nullable=False
    )
    amount_paise: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        comment="Positive integer. Direction is captured by the `direction` column.",
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    # Relationships
    transaction: Mapped["Transaction"] = relationship(
        "Transaction", back_populates="ledger_entries"
    )
    account: Mapped["Account"] = relationship(
        "Account", back_populates="ledger_entries"
    )

    __table_args__ = (
        # Amount must be a positive number of paise
        CheckConstraint("amount_paise > 0", name="ck_ledger_entries_amount_positive"),
        Index("ix_ledger_entries_transaction_id", "transaction_id"),
        Index("ix_ledger_entries_account_id", "account_id"),
        # Composite index for balance derivation queries: account + created_at ordering
        Index("ix_ledger_entries_account_id_created_at", "account_id", "created_at"),
    )

    def __repr__(self) -> str:
        return (
            f"<LedgerEntry id={self.id!r} account_id={self.account_id!r} "
            f"direction={self.direction.value!r} amount_paise={self.amount_paise!r}>"
        )


# ---------------------------------------------------------------------------
# Budget
# ---------------------------------------------------------------------------

class Budget(Base):
    """
    User budget configured per category and month (YYYY-MM).
    """
    __tablename__ = "budgets"

    id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), primary_key=True, server_default=text("gen_random_uuid()")
    )
    user_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    category_name: Mapped[str] = mapped_column(String(80), nullable=False)
    month_key: Mapped[str] = mapped_column(String(7), nullable=False, comment="YYYY-MM")
    limit_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    alert_threshold_pct: Mapped[int] = mapped_column(Integer, nullable=False, default=80)
    flexibility_weight: Mapped[float] = mapped_column(
        Float, default=0.6, server_default="0.6", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    user: Mapped["User"] = relationship("User", back_populates="budgets")

    __table_args__ = (
        CheckConstraint("limit_paise > 0", name="ck_budgets_limit_positive"),
        CheckConstraint(
            "alert_threshold_pct >= 1 AND alert_threshold_pct <= 100",
            name="ck_budgets_threshold_pct",
        ),
        UniqueConstraint("user_id", "category_name", "month_key", name="uq_budgets_user_category_month"),
        Index("ix_budgets_user_id", "user_id"),
        Index("ix_budgets_category_name", "category_name"),
        Index("ix_budgets_month_key", "month_key"),
    )

    def __repr__(self) -> str:
        return f"<Budget id={self.id!r} category={self.category_name!r} month={self.month_key!r}>"


# ---------------------------------------------------------------------------
# RecurringExpense
# ---------------------------------------------------------------------------

class RecurringExpense(Base):
    """
    Subscription or scheduled bill expected on a recurring cadence.
    """
    __tablename__ = "recurring_expenses"

    id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), primary_key=True, server_default=text("gen_random_uuid()")
    )
    user_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    account_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("accounts.id", ondelete="SET NULL"),
        nullable=True,
    )
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    category_name: Mapped[str] = mapped_column(String(80), nullable=False)
    amount_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    cadence: Mapped[str] = mapped_column(String(16), nullable=False, default="monthly")
    next_due_date: Mapped[date] = mapped_column(Date, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    user: Mapped["User"] = relationship("User", back_populates="recurring_expenses")
    account: Mapped["Account | None"] = relationship("Account")

    __table_args__ = (
        CheckConstraint("amount_paise > 0", name="ck_recurring_expenses_amount_positive"),
        Index("ix_recurring_expenses_user_id", "user_id"),
        Index("ix_recurring_expenses_next_due_date", "next_due_date"),
        Index("ix_recurring_expenses_user_active", "user_id", "is_active"),
    )

    def __repr__(self) -> str:
        return f"<RecurringExpense id={self.id!r} title={self.title!r} cadence={self.cadence!r}>"


# ---------------------------------------------------------------------------
# SavingsGoal
# ---------------------------------------------------------------------------

class SavingsGoal(Base):
    """
    User savings target with progress tracking and milestone alerts.
    """
    __tablename__ = "savings_goals"

    id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), primary_key=True, server_default=text("gen_random_uuid()")
    )
    user_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    target_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    current_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    deadline_label: Mapped[str] = mapped_column(String(64), nullable=False)
    monthly_pace_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    priority_weight: Mapped[float] = mapped_column(
        Float, default=1.0, server_default="1.0", nullable=False
    )
    target_months: Mapped[int | None] = mapped_column(Integer, nullable=True)
    icon_symbol: Mapped[str] = mapped_column(String(16), nullable=False, default="🎯")
    is_auto_debit: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    user: Mapped["User"] = relationship("User", back_populates="savings_goals")

    __table_args__ = (
        CheckConstraint("target_paise > 0", name="ck_savings_goals_target_positive"),
        CheckConstraint("current_paise >= 0", name="ck_savings_goals_current_non_negative"),
        CheckConstraint("monthly_pace_paise >= 0", name="ck_savings_goals_pace_non_negative"),
        Index("ix_savings_goals_user_id", "user_id"),
        Index("ix_savings_goals_user_status", "user_id", "status"),
    )

    def __repr__(self) -> str:
        return f"<SavingsGoal id={self.id!r} name={self.name!r} status={self.status!r}>"


# ---------------------------------------------------------------------------
# Notification
# ---------------------------------------------------------------------------

class Notification(Base):
    """
    In-app notification for budget alerts, milestone achievements, and bills.
    """
    __tablename__ = "notifications"

    id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), primary_key=True, server_default=text("gen_random_uuid()")
    )
    user_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    type: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    is_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    user: Mapped["User"] = relationship("User", back_populates="notifications")

    __table_args__ = (
        Index("ix_notifications_user_id", "user_id"),
        Index("ix_notifications_user_is_read", "user_id", "is_read"),
        Index("ix_notifications_created_at", "created_at"),
    )

    def __repr__(self) -> str:
        return f"<Notification id={self.id!r} type={self.type!r} is_read={self.is_read!r}>"


# ---------------------------------------------------------------------------
# FinAI Chat Message
# ---------------------------------------------------------------------------

class FinAIChatMessage(Base):
    """Persisted deterministic FinAI conversation scoped to one user."""

    __tablename__ = "finai_chat_messages"

    id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), primary_key=True, server_default=text("gen_random_uuid()")
    )
    user_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    intent: Mapped[str | None] = mapped_column(String(32), nullable=True)
    grounded_metrics_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    user: Mapped["User"] = relationship(
        "User", back_populates="finai_chat_messages"
    )

    __table_args__ = (
        CheckConstraint("role IN ('user', 'assistant')", name="ck_finai_chat_messages_role"),
        Index("ix_finai_chat_messages_user_id", "user_id"),
    )

    def __repr__(self) -> str:
        return f"<FinAIChatMessage id={self.id!r} role={self.role!r}>"


FinAIMessage = FinAIChatMessage
finai_messages = FinAIChatMessage.__table__

