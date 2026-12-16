# -*- coding: utf-8 -*-
"""FinSight transaction service layer.

Provides high‑level functions for creating and processing financial transactions
with comprehensive safety guarantees:

* Ownership validation – a user can only operate on their own accounts, categories
  and transactions.
* Idempotency – identical requests with the same ``idempotency_key`` return the
  original transaction; conflicting requests raise an error.
* Atomic DB writes – all operations occur within a single transaction.
* Row‑level locking (FOR UPDATE) with deterministic lock ordering prevents
  deadlocks during concurrent transfers.
* Balance checks – withdrawals and transfers are rejected if they would cause a
  negative balance.
* Refunds are linked to an original posted transaction and respect cumulative
  refund limits.
* Reversals generate compensating ledger entries without removing the original
  transaction.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import select, func, case
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import database, models

# ---------------------------------------------------------------------------
# Custom exception classes used by the service layer
# ---------------------------------------------------------------------------

class IdempotencyConflictError(Exception):
    """Raised when a reused idempotency key does not match the original request."""

class InsufficientFundsError(Exception):
    """Raised when an account lacks sufficient balance for a debit operation."""

class InactiveAccountError(Exception):
    """Raised when an operation targets an inactive account."""

class InvalidTransactionError(Exception):
    """Raised for malformed transaction requests (missing/extra accounts, etc.)."""


def _idempotency_request_matches(
    existing: models.Transaction,
    *,
    transaction_type: models.TransactionType,
    amount_paise: int,
    source_account_id: Optional[str],
    destination_account_id: Optional[str],
    category_id: Optional[str],
    description: Optional[str],
    original_transaction_id: Optional[str],
) -> bool:
    """Return whether a retry has exactly the same financial intent."""
    return (
        existing.transaction_type == transaction_type
        and existing.amount_paise == amount_paise
        and existing.source_account_id == source_account_id
        and existing.destination_account_id == destination_account_id
        and existing.category_id == category_id
        and existing.description == description
        and existing.original_transaction_id == original_transaction_id
    )

# ---------------------------------------------------------------------------
# Helper utilities
# ---------------------------------------------------------------------------

def _lock_account(db: Session, account_id: str) -> models.Account:
    """Fetch an ``Account`` row and lock it ``FOR UPDATE``.

    Raises ``ValueError`` if the account does not exist.
    """
    stmt = select(models.Account).where(models.Account.id == account_id).with_for_update()
    account = db.execute(stmt).scalar_one_or_none()
    if account is None:
        raise ValueError(f"Account {account_id!r} not found")
    return account


def _ensure_user_owns_account(user_id: str, account: models.Account) -> None:
    if account.user_id != user_id:
        raise PermissionError("Account does not belong to the requesting user")


def _ensure_user_owns_category(user_id: str, category: Optional[models.Category]) -> None:
    if category and category.user_id != user_id:
        raise PermissionError("Category does not belong to the requesting user")


def derive_account_balances(db: Session, account_ids) -> dict[str, int]:
    """Derive current posted balances for the given accounts from ledger entries."""
    ids = list({str(aid) for aid in account_ids if aid})
    if not ids:
        return {}
    signed_amount = case(
        (models.LedgerEntry.direction == models.LedgerDirection.CREDIT, models.LedgerEntry.amount_paise),
        else_=-models.LedgerEntry.amount_paise,
    )
    rows = db.execute(
        select(models.LedgerEntry.account_id, func.coalesce(func.sum(signed_amount), 0))
        .join(models.Transaction, models.Transaction.id == models.LedgerEntry.transaction_id)
        .where(
            models.LedgerEntry.account_id.in_(ids),
            models.Transaction.status == models.TransactionStatus.POSTED,
        )
        .group_by(models.LedgerEntry.account_id)
    ).all()
    return {account_id: int(balance) for account_id, balance in rows}


def _account_balance(db: Session, account_id: str) -> int:
    """Derive the current balance of an account from posted ledger entries.

    Positive balance = sum of credits minus debits.
    """
    return derive_account_balances(db, [account_id]).get(account_id, 0)

# ---------------------------------------------------------------------------
def _lock_transaction(db: Session, txn_id: str) -> models.Transaction:
    """Fetch a ``Transaction`` row and lock it ``FOR UPDATE``.

    Raises ``ValueError`` if the transaction does not exist.
    """
    stmt = select(models.Transaction).where(models.Transaction.id == txn_id).with_for_update()
    txn = db.execute(stmt).scalar_one_or_none()
    if txn is None:
        raise ValueError(f"Transaction {txn_id!r} not found")
    return txn

# Core service function
# ---------------------------------------------------------------------------

def create_transaction(
    *,
    user_id: str,
    transaction_type: models.TransactionType,
    amount_paise: int,
    source_account_id: Optional[str] = None,
    destination_account_id: Optional[str] = None,
    category_id: Optional[str] = None,
    description: Optional[str] = None,
    idempotency_key: Optional[str] = None,
    original_transaction_id: Optional[str] = None,
    allow_cross_user_destination: bool = False,
    counterparty_upi_id: Optional[str] = None,
    counterparty_name: Optional[str] = None,
    upi_reference: Optional[str] = None,
) -> models.Transaction:
    """Create a transaction with full validation, balance checks, and idempotency.
    """
    # Resolve the factory at call time.  This keeps service writes aligned with
    # the application/test database configuration instead of retaining a stale
    # factory imported before the isolated test fixture installs its engine.
    with database.SessionLocal() as db:
        # ---------------------- Idempotency handling ----------------------
        if idempotency_key:
            # Fetch existing transaction with a row‑level lock to serialize concurrent retries
            stmt = select(models.Transaction).where(
                models.Transaction.user_id == user_id,
                models.Transaction.idempotency_key == idempotency_key,
            ).with_for_update()
            existing = db.execute(stmt).scalar_one_or_none()
            if existing:
                if not _idempotency_request_matches(
                    existing,
                    transaction_type=transaction_type,
                    amount_paise=amount_paise,
                    source_account_id=source_account_id,
                    destination_account_id=destination_account_id,
                    category_id=category_id,
                    description=description,
                    original_transaction_id=original_transaction_id,
                ):
                    raise IdempotencyConflictError(
                        "Idempotency key reuse with different transaction details"
                    )
                return existing
 # --------------------------- Basic checks ---------------------------
        # --------------------------- Amount validation ---------------------------
        if not isinstance(amount_paise, int) or isinstance(amount_paise, bool) or amount_paise <= 0:
            raise ValueError("amount_paise must be a positive integer (non-boolean)")

        # Determine required/forbidden accounts per type and validate supported types
        type_requirements = {
            models.TransactionType.TRANSFER: ("source", "destination"),
            # Internal P2P payments use the same balanced two-entry ledger shape
            # as transfers; the caller must opt in to a cross-user destination.
            models.TransactionType.UPI_PAYMENT: ("source", "destination"),
            models.TransactionType.DEPOSIT: (None, "destination"),
            models.TransactionType.WITHDRAWAL: ("source", None),
            models.TransactionType.REFUND: (None, "destination"),
            models.TransactionType.REVERSAL: (None, None),
        }
        if transaction_type not in type_requirements:
            raise InvalidTransactionError(f"Unsupported transaction type: {transaction_type}")
        req_src, req_dst = type_requirements[transaction_type]
        if req_src == "source" and not source_account_id:
            raise InvalidTransactionError("Source account required for this transaction type")
        if req_src is None and source_account_id:
            raise InvalidTransactionError("Source account must be omitted for this transaction type")
        if req_dst == "destination" and not destination_account_id:
            raise InvalidTransactionError("Destination account required for this transaction type")
        if req_dst is None and destination_account_id:
            raise InvalidTransactionError("Destination account must be omitted for this transaction type")

        # ---------------------- Load and lock accounts ----------------------
        account_ids = sorted({a for a in [source_account_id, destination_account_id] if a})
        accounts = {}
        for aid in account_ids:
            acct = _lock_account(db, aid)
            is_cross_user_p2p_destination = (
                transaction_type == models.TransactionType.UPI_PAYMENT
                and allow_cross_user_destination
                and aid == destination_account_id
            )
            if not is_cross_user_p2p_destination:
                _ensure_user_owns_account(user_id, acct)
            if not acct.is_active:
                raise InactiveAccountError(f"Account {aid!r} is inactive")
            accounts[aid] = acct
        source_account = accounts.get(source_account_id)
        destination_account = accounts.get(destination_account_id)
        # Reject transfers where source and destination accounts are the same
        if transaction_type in (models.TransactionType.TRANSFER, models.TransactionType.UPI_PAYMENT) and source_account_id == destination_account_id:
            raise InvalidTransactionError("Source and destination accounts must differ for a transfer")
        if transaction_type == models.TransactionType.UPI_PAYMENT:
            if not allow_cross_user_destination:
                raise InvalidTransactionError("UPI payments must use the internal P2P payment flow")
            if destination_account is None or destination_account.user_id == user_id:
                raise InvalidTransactionError("Cannot make a payment to yourself")

        # ---------------------- Category validation ----------------------
        category = None
        if category_id:
            category = db.get(models.Category, category_id)
            if not category:
                raise ValueError("Category not found")
            _ensure_user_owns_category(user_id, category)

        # ---------------------- Balance checks ----------------------
        if transaction_type in (models.TransactionType.WITHDRAWAL, models.TransactionType.TRANSFER, models.TransactionType.UPI_PAYMENT):
            if not source_account:
                raise InvalidTransactionError("Source account required for balance check")
            if _account_balance(db, source_account.id) < amount_paise:
                raise InsufficientFundsError("Insufficient funds for transaction")

        # ---------------------- Refund handling ----------------------
        if transaction_type == models.TransactionType.REFUND:
            if not original_transaction_id:
                raise InvalidTransactionError("original_transaction_id required for REFUND")
            # Lock the original transaction to prevent concurrent refunds exceeding amount
            original_txn = _lock_transaction(db, original_transaction_id)
            if original_txn.user_id != user_id:
                raise PermissionError("Original transaction does not belong to the requesting user")
            if original_txn.status != models.TransactionStatus.POSTED:
                raise InvalidTransactionError("Original transaction must be posted for refund")
            # Only allow refund of supported transaction types
            if original_txn.transaction_type not in (
                models.TransactionType.WITHDRAWAL,
                models.TransactionType.TRANSFER,
            ):
                raise InvalidTransactionError("Refunds of this transaction type are not supported")
# Ensure the destination account matches the original transaction's source account
            if destination_account_id != original_txn.source_account_id:
                raise InvalidTransactionError("Refund destination must be the original source account")
            # Verify cumulative refunds do not exceed original amount
            refunded_sum = (
                db.query(func.coalesce(func.sum(models.Transaction.amount_paise), 0))
                .filter(models.Transaction.original_transaction_id == original_transaction_id)
                .filter(models.Transaction.transaction_type == models.TransactionType.REFUND)
                .filter(models.Transaction.status == models.TransactionStatus.POSTED)
                .scalar()
            )
            if refunded_sum + amount_paise > original_txn.amount_paise:
                raise InvalidTransactionError("Refund amount exceeds original transaction amount")
 # ---------------------- Reversal handling ----------------------
        if transaction_type == models.TransactionType.REVERSAL:
            if not original_transaction_id:
                raise InvalidTransactionError("original_transaction_id required for REVERSAL")
            # Lock the original transaction to prevent race conditions and validate ownership
            original_txn = _lock_transaction(db, original_transaction_id)
            if original_txn.user_id != user_id:
                raise PermissionError("Original transaction does not belong to the requesting user")
            if original_txn.status != models.TransactionStatus.POSTED:
                raise InvalidTransactionError("Original transaction must be posted for reversal")
            if original_txn.transaction_type == models.TransactionType.UPI_PAYMENT:
                raise InvalidTransactionError("Cross-user UPI payments cannot be reversed")
            # Prevent double reversal
            existing_rev = (
                db.query(models.Transaction)
                .filter(models.Transaction.original_transaction_id == original_transaction_id)
                .filter(models.Transaction.transaction_type == models.TransactionType.REVERSAL)
                .first()
            )
            if existing_rev:
                raise InvalidTransactionError("Transaction already reversed")
            # Validate original transaction has ledger entries and amount matches
            original_entries = (
                db.query(models.LedgerEntry)
                .filter(models.LedgerEntry.transaction_id == original_transaction_id)
                .all()
            )
            if not original_entries:
                raise InvalidTransactionError("Original transaction has no ledger entries")
            for affected_account_id in sorted({entry.account_id for entry in original_entries}):
                affected_account = _lock_account(db, affected_account_id)
                _ensure_user_owns_account(user_id, affected_account)
            if amount_paise != original_txn.amount_paise:
                raise InvalidTransactionError("Reversal amount must match original transaction amount")

        # ---------------------- Create Transaction record ----------------------
        txn = models.Transaction(
            user_id=user_id,
            transaction_type=transaction_type,
            status=models.TransactionStatus.POSTED,
            amount_paise=amount_paise,
            source_account_id=source_account_id,
            destination_account_id=destination_account_id,
            category_id=category_id,
            description=description,
            counterparty_upi_id=counterparty_upi_id,
            counterparty_name=counterparty_name,
            upi_reference=upi_reference,
            idempotency_key=idempotency_key,
            original_transaction_id=original_transaction_id,
            transacted_at=datetime.now(timezone.utc),
        )
        db.add(txn)
        try:
            db.flush()  # assigns txn.id
        except IntegrityError as exc:
            # Two first-time requests can both observe an absent idempotency key.
            # PostgreSQL's unique constraint chooses the winner; translate only that
            # expected race into the same retry/conflict contract as the fast path.
            is_idempotency_collision = (
                idempotency_key is not None
                and getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
                == "uq_transactions_user_idempotency_key"
            )
            if not is_idempotency_collision:
                raise
            db.rollback()
            existing = db.execute(
                select(models.Transaction).where(
                    models.Transaction.user_id == user_id,
                    models.Transaction.idempotency_key == idempotency_key,
                )
            ).scalar_one_or_none()
            if existing is None:
                raise
            if _idempotency_request_matches(
                existing,
                transaction_type=transaction_type,
                amount_paise=amount_paise,
                source_account_id=source_account_id,
                destination_account_id=destination_account_id,
                category_id=category_id,
                description=description,
                original_transaction_id=original_transaction_id,
            ):
                return existing
            raise IdempotencyConflictError(
                "Idempotency key reuse with different transaction details"
            ) from exc

        # ---------------------- Ledger entries ----------------------
        if transaction_type in (models.TransactionType.TRANSFER, models.TransactionType.UPI_PAYMENT):
            debit = models.LedgerEntry(
                transaction_id=txn.id,
                account_id=source_account.id,
                direction=models.LedgerDirection.DEBIT,
                amount_paise=amount_paise,
            )
            credit = models.LedgerEntry(
                transaction_id=txn.id,
                account_id=destination_account.id,
                direction=models.LedgerDirection.CREDIT,
                amount_paise=amount_paise,
            )
            db.add_all([debit, credit])
        elif transaction_type == models.TransactionType.DEPOSIT:
            entry = models.LedgerEntry(
                transaction_id=txn.id,
                account_id=destination_account.id,
                direction=models.LedgerDirection.CREDIT,
                amount_paise=amount_paise,
            )
            db.add(entry)
        elif transaction_type == models.TransactionType.WITHDRAWAL:
            entry = models.LedgerEntry(
                transaction_id=txn.id,
                account_id=source_account.id,
                direction=models.LedgerDirection.DEBIT,
                amount_paise=amount_paise,
            )
            db.add(entry)
        elif transaction_type == models.TransactionType.REFUND:
            entry = models.LedgerEntry(
                transaction_id=txn.id,
                account_id=destination_account.id,
                direction=models.LedgerDirection.CREDIT,
                amount_paise=amount_paise,
            )
            db.add(entry)
        elif transaction_type == models.TransactionType.REVERSAL:
            # Create compensating entries opposite to each original ledger entry
            original_entries = (
                db.query(models.LedgerEntry)
                .filter(models.LedgerEntry.transaction_id == original_transaction_id)
                .all()
            )
            for le in original_entries:
                opposite = (
                    models.LedgerDirection.CREDIT
                    if le.direction == models.LedgerDirection.DEBIT
                    else models.LedgerDirection.DEBIT
                )
                rev_le = models.LedgerEntry(
                    transaction_id=txn.id,
                    account_id=le.account_id,
                    direction=opposite,
                    amount_paise=le.amount_paise,
                )
                db.add(rev_le)
        # else: non‑financial types – no ledger entries

        db.commit()
        db.refresh(txn)
        return txn

# ---------------------------------------------------------------------------
# Convenience wrappers
# ---------------------------------------------------------------------------

def transfer(
    *,
    user_id: str,
    amount_paise: int,
    source_account_id: str,
    destination_account_id: str,
    idempotency_key: Optional[str] = None,
    description: Optional[str] = None,
) -> models.Transaction:
    return create_transaction(
        user_id=user_id,
        transaction_type=models.TransactionType.TRANSFER,
        amount_paise=amount_paise,
        source_account_id=source_account_id,
        destination_account_id=destination_account_id,
        idempotency_key=idempotency_key,
        description=description,
    )


def deposit(
    *,
    user_id: str,
    amount_paise: int,
    destination_account_id: str,
    idempotency_key: Optional[str] = None,
    description: Optional[str] = None,
) -> models.Transaction:
    return create_transaction(
        user_id=user_id,
        transaction_type=models.TransactionType.DEPOSIT,
        amount_paise=amount_paise,
        destination_account_id=destination_account_id,
        idempotency_key=idempotency_key,
        description=description,
    )


def withdrawal(
    *,
    user_id: str,
    amount_paise: int,
    source_account_id: str,
    idempotency_key: Optional[str] = None,
    description: Optional[str] = None,
) -> models.Transaction:
    return create_transaction(
        user_id=user_id,
        transaction_type=models.TransactionType.WITHDRAWAL,
        amount_paise=amount_paise,
        source_account_id=source_account_id,
        idempotency_key=idempotency_key,
        description=description,
    )

# End of file
