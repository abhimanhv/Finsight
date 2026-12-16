import os
from datetime import datetime, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker
from dotenv import dotenv_values

# Load application environment (including .env) before constructing test DB URL.
import app.database as _db_mod

TEST_DATABASE_NAME = "finsight_test_disposable"


def _configured_test_url():
    raw_url = os.getenv("FINSIGHT_TEST_DATABASE_URL")
    if not raw_url:
        raise RuntimeError(
            "FINSIGHT_TEST_DATABASE_URL must explicitly identify the disposable test database."
        )

    try:
        configured_url = make_url(raw_url)
    except Exception:
        raise RuntimeError(
            "Could not safely parse the configured test database URL."
        ) from None

    env_values = dotenv_values(_db_mod.env_path) if _db_mod.env_path.exists() else {}
    configured_application_url = env_values.get("DATABASE_URL")
    if configured_application_url:
        application_url = make_url(configured_application_url)
    else:
        application_url = URL.create(
            "postgresql+psycopg",
            username=env_values.get("DB_USER") or os.getenv("DB_USER", "postgres"),
            password=env_values.get("DB_PASSWORD") or os.getenv("DB_PASSWORD", ""),
            host=env_values.get("DB_HOST") or os.getenv("DB_HOST", "localhost"),
            port=int(env_values.get("DB_PORT") or os.getenv("DB_PORT", "5432")),
            database=env_values.get("DB_NAME") or os.getenv("DB_NAME", "postgres"),
        )

    if configured_url.drivername not in {"postgresql", "postgresql+psycopg"}:
        raise RuntimeError("The disposable test database URL must use PostgreSQL with psycopg.")
    if not configured_url.host or configured_url.port is None or not configured_url.database:
        raise RuntimeError(
            "FINSIGHT_TEST_DATABASE_URL must include a host, port, and database name."
        )
    if configured_url.database != TEST_DATABASE_NAME:
        raise RuntimeError(
            f"The test database name must be exactly '{TEST_DATABASE_NAME}'."
        )
    if (
        configured_url.database == application_url.database
        and (configured_url.host or "").casefold() == (application_url.host or "").casefold()
        and (configured_url.port or 5432) == (application_url.port or 5432)
    ):
        raise RuntimeError(
            "The disposable test database must not match the application database target."
        )

    return configured_url


test_url = _configured_test_url()

_test_engine = create_engine(test_url, pool_pre_ping=True, connect_args={"connect_timeout": 3})

# Patch the application's global engine and SessionLocal to use the test engine.
_db_mod.engine = _test_engine
_db_mod.SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=_test_engine)

# Use the patched Base (same declarative base) for creating/dropping tables.
engine = _test_engine
SessionLocal = _db_mod.SessionLocal
Base = _db_mod.Base

from app import models
from app.services import transactions


def _assert_disposable_database(connection) -> None:
    database_name = connection.execute(text("SELECT current_database()")).scalar_one()
    if database_name != TEST_DATABASE_NAME:
        raise RuntimeError(
            f"Refusing destructive test setup outside '{TEST_DATABASE_NAME}'."
        )


# The application schema is migration-managed.  Do not use Base.metadata.create_all()
# here: on PostgreSQL it attempts ENUM DDL checks/creation outside Alembic and can
# block on the enum lock.  Only the dedicated test database is rebuilt from the
# migration chain once per run; its rows are then truncated between tests.
def _prepare_test_database() -> None:
    try:
        with engine.begin() as connection:
            _assert_disposable_database(connection)
            for table_name in (
                "finai_chat_messages",
                "notifications",
                "savings_goals",
                "recurring_expenses",
                "budgets",
                "auth_sessions",
                "ledger_entries",
                "transactions",
                "categories",
                "accounts",
                "users",
            ):
                connection.execute(text(f"DROP TABLE IF EXISTS {table_name} CASCADE"))
            for type_name in (
                "ledger_direction_enum",
                "transaction_status_enum",
                "transaction_type_enum",
                "account_type_enum",
            ):
                connection.execute(text(f"DROP TYPE IF EXISTS {type_name}"))
            if connection.execute(text("SELECT to_regclass('public.alembic_version')")).scalar_one() is not None:
                connection.execute(text("DELETE FROM alembic_version"))

        config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
        # ConfigParser treats '%' specially; escape it only for Alembic's config layer.
        config.set_main_option(
            "sqlalchemy.url",
            test_url.render_as_string(hide_password=False).replace("%", "%%"),
        )
        command.upgrade(config, "head")
    except OperationalError:
        raise RuntimeError(
            f"Could not connect to the configured disposable database '{TEST_DATABASE_NAME}'. "
            "Check FINSIGHT_TEST_DATABASE_URL."
        ) from None

@pytest.fixture(scope="session", autouse=True)
def migrated_test_database():
    _prepare_test_database()
    yield
    engine.dispose()


def _truncate_test_data() -> None:
    with engine.begin() as connection:
        _assert_disposable_database(connection)
        connection.execute(
            text(
                "TRUNCATE TABLE finai_chat_messages, notifications, savings_goals, recurring_expenses, budgets, "
                "auth_sessions, ledger_entries, transactions, categories, accounts, users CASCADE"
            )
        )


# Helper fixture to create a fresh DB and session for each test.

@pytest.fixture(scope="function")
def db_session():
    """Create an isolated test session with robust cleanup.

    All setup steps (table creation and session) are performed inside a ``try`` block
    so that the ``finally`` clause always runs, even if an error occurs during setup.
    """
    _truncate_test_data()
    session_created = False
    try:
        # Use the global SessionLocal bound to the test engine.
        session = SessionLocal()
        session_created = True
        yield session
    finally:
        if session_created:
            session.close()
        _truncate_test_data()


# Helper to create a user and return its id.
def create_user(db, email="user@example.com"):
    user = models.User(
        email=email.lower(),
        display_name="Test User",
        is_active=True,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user.id

# Helper to create an account for a user.
def create_account(db, user_id, account_type=models.AccountType.SAVINGS, balance=0):
    # Note: balance is derived; we seed with an opening balance transaction.
    account = models.Account(
        user_id=user_id,
        account_type=account_type,
        name="Test Account",
        currency="INR",
        is_active=True,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    db.add(account)
    db.commit()
    db.refresh(account)
    if balance:
        # create opening balance transaction
        transactions.deposit(
            user_id=user_id,
            amount_paise=balance,
            destination_account_id=account.id,
        )
    return account.id

def test_ownership_validation(db_session):
    user1 = create_user(db_session, "alice@example.com")
    user2 = create_user(db_session, "bob@example.com")
    acc1 = create_account(db_session, user1)
    # Attempt to use user2's id with account belonging to user1 – should raise PermissionError.
    with pytest.raises(PermissionError):
        transactions.deposit(
            user_id=user2,
            amount_paise=1000,
            destination_account_id=acc1,
        )

def test_successful_transfer(db_session):
    user = create_user(db_session)
    src = create_account(db_session, user, balance=5000)  # 50.00 INR
    dst = create_account(db_session, user)
    txn = transactions.transfer(
        user_id=user,
        amount_paise=3000,
        source_account_id=src,
        destination_account_id=dst,
    )
    assert txn.transaction_type == models.TransactionType.TRANSFER
    # Verify balances derived from ledger entries.
    src_bal = transactions._account_balance(db_session, src)
    dst_bal = transactions._account_balance(db_session, dst)
    assert src_bal == 2000  # 5000 - 3000
    assert dst_bal == 3000

def test_insufficient_funds(db_session):
    user = create_user(db_session)
    src = create_account(db_session, user, balance=2000)
    dst = create_account(db_session, user)
    with pytest.raises(transactions.InsufficientFundsError):
        transactions.transfer(
            user_id=user,
            amount_paise=3000,
            source_account_id=src,
            destination_account_id=dst,
        )

def test_idempotent_retry(db_session):
    user = create_user(db_session)
    dst = create_account(db_session, user)
    key = "unique-key-123"
    txn1 = transactions.deposit(
        user_id=user,
        amount_paise=1500,
        destination_account_id=dst,
        idempotency_key=key,
    )
    txn2 = transactions.deposit(
        user_id=user,
        amount_paise=1500,
        destination_account_id=dst,
        idempotency_key=key,
    )
    assert txn1.id == txn2.id
    # Changing amount with same key should raise conflict.
    with pytest.raises(transactions.IdempotencyConflictError):
        transactions.deposit(
            user_id=user,
            amount_paise=2000,
            destination_account_id=dst,
            idempotency_key=key,
        )

def test_refund_limit(db_session):
    user = create_user(db_session)
    src = create_account(db_session, user, balance=5000)
    # Original payment (simulated outgoing UPI) – we treat it as a withdrawal for test.
    original = transactions.withdrawal(
        user_id=user,
        amount_paise=3000,
        source_account_id=src,
        idempotency_key="pay-1",
    )
    # First refund of 2000 succeeds.
    refund1 = transactions.create_transaction(
        user_id=user,
        transaction_type=models.TransactionType.REFUND,
        amount_paise=2000,
        destination_account_id=src,
        original_transaction_id=original.id,
    )
    assert refund1.id
    # Second refund that would exceed original amount should fail.
    with pytest.raises(transactions.InvalidTransactionError):
        transactions.create_transaction(
            user_id=user,
            transaction_type=models.TransactionType.REFUND,
            amount_paise=1500,
            destination_account_id=src,
            original_transaction_id=original.id,
        )

def test_deposit_refund_is_rejected_without_writes(db_session):
    """Deposits have no source account, so they cannot use the refund contract."""
    user = create_user(db_session)
    account_id = create_account(db_session, user, balance=2500)
    original_deposit = transactions.deposit(
        user_id=user,
        amount_paise=1200,
        destination_account_id=account_id,
        idempotency_key="deposit-refund-original",
    )

    before_txn_count = db_session.query(models.Transaction).count()
    before_ledger_count = db_session.query(models.LedgerEntry).count()

    with pytest.raises(
        transactions.InvalidTransactionError,
        match="Refunds of this transaction type are not supported",
    ):
        transactions.create_transaction(
            user_id=user,
            transaction_type=models.TransactionType.REFUND,
            amount_paise=500,
            destination_account_id=account_id,
            original_transaction_id=original_deposit.id,
        )

    assert db_session.query(models.Transaction).count() == before_txn_count
    assert db_session.query(models.LedgerEntry).count() == before_ledger_count


def test_reversal(db_session):
    user = create_user(db_session)
    src = create_account(db_session, user, balance=4000)
    dst = create_account(db_session, user)
    # Perform a transfer.
    original = transactions.transfer(
        user_id=user,
        amount_paise=2500,
        source_account_id=src,
        destination_account_id=dst,
    )
    # Reverse it.
    reversal = transactions.create_transaction(
        user_id=user,
        transaction_type=models.TransactionType.REVERSAL,
        amount_paise=2500,
        original_transaction_id=original.id,
    )
    # Balances should be back to initial state.
    src_bal = transactions._account_balance(db_session, src)
    dst_bal = transactions._account_balance(db_session, dst)
    assert src_bal == 4000
    assert dst_bal == 0

# ---------------------------------------------------------------------------
# Additional regression tests for edge‑case behavior
# ---------------------------------------------------------------------------

def test_reversal_amount_mismatch(db_session):
    """Reversing with a different amount than the original must be rejected.
    The service should raise InvalidTransactionError when the amount differs.
    """
    user = create_user(db_session)
    src = create_account(db_session, user, balance=3000)
    dst = create_account(db_session, user)
    original = transactions.transfer(
        user_id=user,
        amount_paise=1500,
        source_account_id=src,
        destination_account_id=dst,
    )
    # Attempt reversal with a mismatched amount; should raise error.
    with pytest.raises(transactions.InvalidTransactionError):
        transactions.create_transaction(
            user_id=user,
            transaction_type=models.TransactionType.REVERSAL,
            amount_paise=1000,  # mismatched amount
            original_transaction_id=original.id,
        )
    # Balances should remain unchanged.
    src_bal = transactions._account_balance(db_session, src)
    dst_bal = transactions._account_balance(db_session, dst)
    assert src_bal == 1500  # original source balance after transfer
    assert dst_bal == 1500  # original destination balance after transfer

def test_double_reversal(db_session):
    """A second reversal of the same transaction must be rejected."""
    user = create_user(db_session)
    src = create_account(db_session, user, balance=2000)
    dst = create_account(db_session, user)
    original = transactions.transfer(
        user_id=user,
        amount_paise=800,
        source_account_id=src,
        destination_account_id=dst,
    )
    transactions.create_transaction(
        user_id=user,
        transaction_type=models.TransactionType.REVERSAL,
        amount_paise=800,
        original_transaction_id=original.id,
    )
    with pytest.raises(transactions.InvalidTransactionError):
        transactions.create_transaction(
            user_id=user,
            transaction_type=models.TransactionType.REVERSAL,
            amount_paise=800,
            original_transaction_id=original.id,
        )

def test_refund_invalid_destination(db_session):
    """Refunds must be credited to the original source account. Using a different destination should be rejected.
    """
    user = create_user(db_session)
    src = create_account(db_session, user, balance=5000)
    other = create_account(db_session, user)
    original = transactions.withdrawal(
        user_id=user,
        amount_paise=2000,
        source_account_id=src,
        idempotency_key="pay-2",
    )
    # Refund to a different account (other) should be rejected.
    with pytest.raises(transactions.InvalidTransactionError):
        transactions.create_transaction(
            user_id=user,
            transaction_type=models.TransactionType.REFUND,
            amount_paise=1000,
            destination_account_id=other,
            original_transaction_id=original.id,
        )
    # Verify that the balances remain unchanged.
    src_bal = transactions._account_balance(db_session, src)
    other_bal = transactions._account_balance(db_session, other)
    assert src_bal == 3000  # after withdrawal of 2000
    assert other_bal == 0

def test_failed_transaction_cleanup(db_session):
    """A transaction that fails validation must leave no partial ledger entries or posted transaction.

    We use an invalid (negative) amount to trigger a failure and then verify that no
    transaction record exists with the supplied idempotency key and that the ledger is empty.
    """
    user = create_user(db_session)
    dst = create_account(db_session, user)
    key = "fail-key-123"
    with pytest.raises(ValueError):
        transactions.deposit(
            user_id=user,
            amount_paise=-500,
            destination_account_id=dst,
            idempotency_key=key,
        )
    stmt = select(models.Transaction).where(models.Transaction.idempotency_key == key)
    assert db_session.execute(stmt).scalar_one_or_none() is None
    le_stmt = select(models.LedgerEntry).join(models.Transaction, models.LedgerEntry.transaction_id == models.Transaction.id).where(models.Transaction.idempotency_key == key)
    assert db_session.execute(le_stmt).first() is None


def test_concurrent_idempotent_same_key(db_session):
    """Concurrent identical requests with the same idempotency key must both succeed and return the same transaction without duplicate ledger entries."""
    import concurrent.futures
    import threading
    user = create_user(db_session)
    dst = create_account(db_session, user)
    key = "conc-idemp-key"
    start = threading.Barrier(2)
    def call_deposit():
        start.wait()
        return transactions.deposit(
            user_id=user,
            amount_paise=1000,
            destination_account_id=dst,
            idempotency_key=key,
        )
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(call_deposit) for _ in range(2)]
        results = [f.result() for f in futures]
    # Both calls should return the same transaction ID
    assert results[0].id == results[1].id
    # Only one ledger entry should exist for the deposit
    stmt = select(models.LedgerEntry).where(models.LedgerEntry.transaction_id == results[0].id)
    entries = db_session.execute(stmt).scalars().all()
    assert len(entries) == 1

def test_concurrent_idempotent_conflict(db_session):
    """Concurrent requests with the same idempotency key but differing payloads must result in a conflict for at least one thread."""
    import concurrent.futures
    import threading
    user = create_user(db_session)
    dst = create_account(db_session, user)
    key = "conflict-key"
    start = threading.Barrier(2)
    def call_deposit(amount):
        start.wait()
        return transactions.deposit(
            user_id=user,
            amount_paise=amount,
            destination_account_id=dst,
            idempotency_key=key,
        )
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
        f1 = executor.submit(call_deposit, 1500)
        f2 = executor.submit(call_deposit, 2000)
        outcomes = []
        for f in (f1, f2):
            try:
                outcomes.append(('ok', f.result()))
            except Exception as e:
                outcomes.append(('err', type(e)))
    err_types = [t for status, t in outcomes if status == 'err']
    assert len(err_types) == 1 and err_types[0] is transactions.IdempotencyConflictError
    stmt = select(models.Transaction).where(models.Transaction.idempotency_key == key)
    txns = db_session.execute(stmt).scalars().all()
    assert len(txns) == 1

def test_concurrent_refund_race(db_session):
    """Concurrent refunds must not exceed the original transaction amount. Only one refund should succeed if total would exceed limit."""
    import concurrent.futures
    import threading
    user = create_user(db_session)
    src = create_account(db_session, user, balance=5000)
    original = transactions.withdrawal(
        user_id=user,
        amount_paise=3000,
        source_account_id=src,
        idempotency_key="orig-pay",
    )
    start = threading.Barrier(2)
    def refund(amount):
        start.wait()
        return transactions.create_transaction(
            user_id=user,
            transaction_type=models.TransactionType.REFUND,
            amount_paise=amount,
            destination_account_id=src,
            original_transaction_id=original.id,
        )
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
        f1 = executor.submit(refund, 2000)
        f2 = executor.submit(refund, 1500)
        results = []
        for f in (f1, f2):
            try:
                results.append(('ok', f.result()))
            except Exception as e:
                results.append(('err', type(e)))
    err_types = [t for status, t in results if status == 'err']
    assert len(err_types) == 1 and err_types[0] is transactions.InvalidTransactionError
    from sqlalchemy import func
    stmt = select(func.coalesce(func.sum(models.Transaction.amount_paise), 0)).where(
        models.Transaction.original_transaction_id == original.id,
        models.Transaction.transaction_type == models.TransactionType.REFUND,
        models.Transaction.status == models.TransactionStatus.POSTED,
    )
    total_refunded = db_session.execute(stmt).scalar_one()
    assert total_refunded <= original.amount_paise

def test_concurrent_reversal_race(db_session):
    """Concurrent reversal attempts must allow only one successful reversal of a transaction."""
    import concurrent.futures
    import threading
    user = create_user(db_session)
    src = create_account(db_session, user, balance=4000)
    dst = create_account(db_session, user)
    original = transactions.transfer(
        user_id=user,
        amount_paise=2500,
        source_account_id=src,
        destination_account_id=dst,
    )
    start = threading.Barrier(2)
    def reverse():
        start.wait()
        return transactions.create_transaction(
            user_id=user,
            transaction_type=models.TransactionType.REVERSAL,
            amount_paise=2500,
            original_transaction_id=original.id,
        )
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
        f1 = executor.submit(reverse)
        f2 = executor.submit(reverse)
        outcomes = []
        for f in (f1, f2):
            try:
                outcomes.append(('ok', f.result()))
            except Exception as e:
                outcomes.append(('err', type(e)))
    err_types = [t for status, t in outcomes if status == 'err']
    assert len(err_types) == 1 and err_types[0] is transactions.InvalidTransactionError
    src_bal = transactions._account_balance(db_session, src)
    dst_bal = transactions._account_balance(db_session, dst)
    assert src_bal == 4000 and dst_bal == 0


def test_cross_user_upi_payment_reversal_rejected_while_transfer_reversal_preserved(db_session):
    sender_id = create_user(db_session, email="rev-sender@example.com")
    receiver_id = create_user(db_session, email="rev-receiver@example.com")
    sender_acc = create_account(db_session, sender_id, balance=10_000)
    sender_sav = create_account(db_session, sender_id)
    receiver_acc = create_account(db_session, receiver_id)

    p2p = transactions.create_transaction(
        user_id=sender_id,
        transaction_type=models.TransactionType.UPI_PAYMENT,
        amount_paise=2_000,
        source_account_id=sender_acc,
        destination_account_id=receiver_acc,
        allow_cross_user_destination=True,
        idempotency_key="rev-p2p",
    )

    with pytest.raises(transactions.InvalidTransactionError, match="Cross-user UPI payments"):
        transactions.create_transaction(
            user_id=sender_id,
            transaction_type=models.TransactionType.REVERSAL,
            amount_paise=2_000,
            original_transaction_id=p2p.id,
            idempotency_key="rev-p2p-attempt",
        )

    assert transactions._account_balance(db_session, sender_acc) == 8_000
    assert transactions._account_balance(db_session, receiver_acc) == 2_000
    reversals = db_session.scalars(
        select(models.Transaction).where(
            models.Transaction.original_transaction_id == p2p.id,
            models.Transaction.transaction_type == models.TransactionType.REVERSAL,
        )
    ).all()
    assert reversals == []

    # Same-user transfer reversal still works cleanly
    internal = transactions.create_transaction(
        user_id=sender_id,
        transaction_type=models.TransactionType.TRANSFER,
        amount_paise=1_500,
        source_account_id=sender_acc,
        destination_account_id=sender_sav,
        idempotency_key="rev-internal",
    )
    assert transactions._account_balance(db_session, sender_acc) == 6_500
    assert transactions._account_balance(db_session, sender_sav) == 1_500

    rev = transactions.create_transaction(
        user_id=sender_id,
        transaction_type=models.TransactionType.REVERSAL,
        amount_paise=1_500,
        original_transaction_id=internal.id,
        idempotency_key="rev-internal-undo",
    )
    assert rev.status == models.TransactionStatus.POSTED
    assert transactions._account_balance(db_session, sender_acc) == 8_000
    assert transactions._account_balance(db_session, sender_sav) == 0
