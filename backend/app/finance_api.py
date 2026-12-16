"""Authenticated account and transaction HTTP API for the simulated FinSight ledger."""

import re
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import and_, or_, select, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.auth import get_current_user, verify_user_payment_pin
from app.database import get_db
from app import models
from app.services import transactions


router = APIRouter(prefix="/api", tags=["finance"])


class AccountCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_type: Literal[
        models.AccountType.SAVINGS,
        models.AccountType.CURRENT,
        models.AccountType.GOAL_SAVINGS,
    ]
    name: str = Field(min_length=1, max_length=120)
    institution_name: str | None = Field(default=None, max_length=120)
    masked_number: str | None = Field(default=None, pattern=r"^\d{4}$")
    upi_vpa: str | None = Field(default=None, min_length=3, max_length=64)

    @field_validator("name", mode="before")
    @classmethod
    def strip_required_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Account name cannot be blank")
        return value

    @field_validator("institution_name", mode="before")
    @classmethod
    def strip_institution_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None

    @field_validator("upi_vpa", mode="before")
    @classmethod
    def normalise_upi_vpa(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if value == "":
            return None
        return value.lower()


class AccountUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=120)
    institution_name: str | None = Field(default=None, max_length=120)
    masked_number: str | None = Field(default=None, pattern=r"^\d{4}$")
    upi_vpa: str | None = Field(default=None, min_length=3, max_length=64)

    @field_validator("name", mode="before")
    @classmethod
    def strip_name_if_present(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("Account name cannot be blank")
        return value

    @field_validator("institution_name", mode="before")
    @classmethod
    def strip_institution_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None

    @field_validator("upi_vpa", mode="before")
    @classmethod
    def normalise_upi_vpa(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if value == "":
            return None
        return value.lower()


class AccountResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    account_type: models.AccountType
    name: str
    institution_name: str | None
    masked_number: str | None
    currency: str
    upi_vpa: str | None
    is_active: bool
    balance_paise: int


class TransactionCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    transaction_type: Literal[
        models.TransactionType.TRANSFER,
        models.TransactionType.DEPOSIT,
        models.TransactionType.WITHDRAWAL,
        models.TransactionType.REFUND,
        models.TransactionType.REVERSAL,
    ]
    amount_paise: int = Field(gt=0, le=9_000_000_000_000_000)
    source_account_id: str | None = None
    destination_account_id: str | None = None
    category_id: str | None = None
    description: str | None = Field(default=None, max_length=2_000)
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)
    original_transaction_id: str | None = None

    @field_validator("description", "idempotency_key", mode="before")
    @classmethod
    def strip_transaction_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None


class TransactionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    transaction_type: models.TransactionType
    status: models.TransactionStatus
    amount_paise: int
    currency: str
    source_account_id: str | None
    destination_account_id: str | None
    category_id: str | None
    description: str | None
    note: str | None = None
    idempotency_key: str | None
    original_transaction_id: str | None
    transacted_at: str
    created_at: str


class RecipientPreview(BaseModel):
    """Deliberately small identity surface used only to confirm a simulated recipient."""
    handle: str
    display_name_masked: str


class QrPayloadResponse(BaseModel):
    schema_version: int = 1
    payload: str
    recipient: RecipientPreview


class PaymentCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_account_id: str
    amount_paise: int = Field(gt=0, le=9_000_000_000_000_000)
    recipient_handle: str | None = Field(default=None, min_length=3, max_length=64)
    qr_payload: str | None = Field(default=None, max_length=256)
    recipient_confirmed: Literal[True]
    pin: str = Field(min_length=4, max_length=6)
    note: str | None = Field(default=None, max_length=2_000)
    idempotency_key: str = Field(min_length=1, max_length=128)

    @field_validator("pin")
    @classmethod
    def validate_payment_pin(cls, value: str) -> str:
        if not isinstance(value, str) or not re.fullmatch(r"\d{4,6}", value):
            raise ValueError("Payment PIN must be 4 to 6 numeric digits")
        return value

    @field_validator("recipient_handle", "note", "idempotency_key", mode="before")
    @classmethod
    def strip_payment_text(cls, value: str | None) -> str | None:
        return value.strip() or None if value is not None else None


class PaymentResponse(BaseModel):
    id: str
    amount_paise: int
    status: models.TransactionStatus
    direction: Literal["SENT", "RECEIVED"]
    recipient: RecipientPreview
    source_account_id: str | None
    transacted_at: str
    reference: str | None
    note: str | None


_HANDLE_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,61}@[a-z0-9][a-z0-9.-]{1,61}$")
_QR_PREFIX = "FS-P2P:1:"


def _normalise_handle(value: str) -> str:
    handle = value.strip().lower()
    if not _HANDLE_RE.fullmatch(handle):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Invalid recipient handle")
    return handle


def _normalise_upi_handle(value: str | None) -> str | None:
    if value is None:
        return None
    return value.strip().lower() or None


def _masked_name(name: str) -> str:
    return (name[:1] + "***") if name else "***"


def _recipient_for_handle(db: Session, raw_handle: str) -> tuple[models.Account, models.User, str]:
    handle = _normalise_handle(raw_handle)
    row = db.execute(
        select(models.Account, models.User)
        .join(models.User, models.User.id == models.Account.user_id)
        .where(models.Account.is_active.is_(True))
        .where(or_(func.lower(models.Account.upi_vpa) == handle, func.lower(models.User.upi_id) == handle))
        .order_by(models.Account.created_at, models.Account.id)
    ).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Recipient not found")
    return row[0], row[1], handle


def _handle_from_qr(payload: str) -> str:
    if not payload.startswith(_QR_PREFIX):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Invalid or unsupported QR payload")
    # A QR has no signature or bearer credential: strict parsing prevents it
    # from being mistaken for an authorisation artifact.
    return _normalise_handle(payload[len(_QR_PREFIX):])


def _payment_response(transaction: models.Transaction, viewer_id: str) -> PaymentResponse:
    sent = transaction.user_id == viewer_id
    if sent:
        handle = transaction.counterparty_upi_id or "unknown@finsight"
        counterparty_name = transaction.counterparty_name or ""
    else:
        sender_handle = (
            (transaction.source_account.upi_vpa if transaction.source_account is not None else None)
            or (transaction.user.upi_id if transaction.user is not None else None)
            or "unknown@finsight"
        )
        handle = sender_handle
        counterparty_name = transaction.user.display_name if transaction.user is not None else ""
    return PaymentResponse(
        id=transaction.id,
        amount_paise=transaction.amount_paise,
        status=transaction.status,
        direction="SENT" if sent else "RECEIVED",
        recipient=RecipientPreview(handle=handle, display_name_masked=_masked_name(counterparty_name)),
        source_account_id=transaction.source_account_id if sent else None,
        transacted_at=transaction.transacted_at.isoformat(),
        reference=transaction.upi_reference,
        note=transaction.description if sent else None,
    )


def _account_response(db: Session, account: models.Account) -> AccountResponse:
    return AccountResponse(
        id=account.id,
        account_type=account.account_type,
        name=account.name,
        institution_name=account.institution_name,
        masked_number=account.masked_number,
        currency=account.currency,
        upi_vpa=account.upi_vpa,
        is_active=account.is_active,
        balance_paise=transactions._account_balance(db, account.id),
    )


def _owned_account_or_404(db: Session, user_id: str, account_id: str) -> models.Account:
    account = db.scalar(select(models.Account).where(models.Account.id == account_id, models.Account.user_id == user_id))
    if account is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found")
    return account


def _transaction_response(transaction: models.Transaction, viewer_id: str | None = None) -> TransactionResponse:
    is_incoming_p2p = (
        viewer_id is not None
        and transaction.user_id != viewer_id
        and transaction.transaction_type == models.TransactionType.UPI_PAYMENT
    )
    if is_incoming_p2p:
        return TransactionResponse(
            id=transaction.id,
            transaction_type=models.TransactionType.UPI_RECEIPT,
            status=transaction.status,
            amount_paise=transaction.amount_paise,
            currency=transaction.currency,
            source_account_id=None,
            destination_account_id=transaction.destination_account_id,
            category_id=None,
            description=None,
            note=None,
            idempotency_key=None,
            original_transaction_id=None,
            transacted_at=transaction.transacted_at.isoformat(),
            created_at=transaction.created_at.isoformat(),
        )
    return TransactionResponse(
        id=transaction.id,
        transaction_type=transaction.transaction_type,
        status=transaction.status,
        amount_paise=transaction.amount_paise,
        currency=transaction.currency,
        source_account_id=transaction.source_account_id,
        destination_account_id=transaction.destination_account_id,
        category_id=transaction.category_id,
        description=transaction.description,
        note=transaction.note,
        idempotency_key=transaction.idempotency_key,
        original_transaction_id=transaction.original_transaction_id,
        transacted_at=transaction.transacted_at.isoformat(),
        created_at=transaction.created_at.isoformat(),
    )


@router.get("/accounts", response_model=list[AccountResponse])
def list_accounts(current_user: models.User = Depends(get_current_user), db: Session = Depends(get_db)) -> list[AccountResponse]:
    accounts = db.scalars(
        select(models.Account)
        .where(models.Account.user_id == current_user.id)
        .order_by(models.Account.created_at, models.Account.id)
    ).all()
    return [_account_response(db, account) for account in accounts]


@router.post("/accounts", response_model=AccountResponse, status_code=status.HTTP_201_CREATED)
def create_account(payload: AccountCreateRequest, current_user: models.User = Depends(get_current_user), db: Session = Depends(get_db)) -> AccountResponse:
    account = models.Account(
        user_id=current_user.id,
        account_type=payload.account_type,
        name=payload.name,
        institution_name=payload.institution_name,
        masked_number=payload.masked_number,
        upi_vpa=_normalise_upi_handle(payload.upi_vpa),
        currency="INR",
        is_active=True,
    )
    db.add(account)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="That simulated UPI ID is already in use") from None
    db.refresh(account)
    return _account_response(db, account)


@router.get("/accounts/{account_id}", response_model=AccountResponse)
def get_account(account_id: str, current_user: models.User = Depends(get_current_user), db: Session = Depends(get_db)) -> AccountResponse:
    return _account_response(db, _owned_account_or_404(db, current_user.id, account_id))


@router.patch("/accounts/{account_id}", response_model=AccountResponse)
def update_account(account_id: str, payload: AccountUpdateRequest, current_user: models.User = Depends(get_current_user), db: Session = Depends(get_db)) -> AccountResponse:
    account = _owned_account_or_404(db, current_user.id, account_id)
    for field, value in payload.model_dump(exclude_unset=True).items():
        if field == "upi_vpa":
            value = _normalise_upi_handle(value)
        setattr(account, field, value)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="That simulated UPI ID is already in use") from None
    db.refresh(account)
    return _account_response(db, account)


@router.post("/accounts/{account_id}/deactivate", response_model=AccountResponse)
def deactivate_account(account_id: str, current_user: models.User = Depends(get_current_user), db: Session = Depends(get_db)) -> AccountResponse:
    account = _owned_account_or_404(db, current_user.id, account_id)
    account.is_active = False
    db.commit()
    db.refresh(account)
    return _account_response(db, account)


@router.get("/transactions", response_model=list[TransactionResponse])
def list_transactions(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> list[TransactionResponse]:
    owned_accounts = select(models.Account.id).where(models.Account.user_id == current_user.id)
    rows = db.scalars(
        select(models.Transaction)
        .where(
            or_(
                models.Transaction.user_id == current_user.id,
                and_(
                    models.Transaction.transaction_type == models.TransactionType.UPI_PAYMENT,
                    models.Transaction.destination_account_id.in_(owned_accounts),
                ),
            )
        )
        .order_by(models.Transaction.transacted_at.desc(), models.Transaction.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return [_transaction_response(row, viewer_id=current_user.id) for row in rows]


@router.get("/transactions/{transaction_id}", response_model=TransactionResponse)
def get_transaction(transaction_id: str, current_user: models.User = Depends(get_current_user), db: Session = Depends(get_db)) -> TransactionResponse:
    owned_accounts = select(models.Account.id).where(models.Account.user_id == current_user.id)
    transaction = db.scalar(
        select(models.Transaction).where(
            models.Transaction.id == transaction_id,
            or_(
                models.Transaction.user_id == current_user.id,
                and_(
                    models.Transaction.transaction_type == models.TransactionType.UPI_PAYMENT,
                    models.Transaction.destination_account_id.in_(owned_accounts),
                ),
            ),
        )
    )
    if transaction is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transaction not found")
    return _transaction_response(transaction, viewer_id=current_user.id)


@router.post("/transactions", response_model=TransactionResponse, status_code=status.HTTP_201_CREATED)
def create_transaction(payload: TransactionCreateRequest, current_user: models.User = Depends(get_current_user)) -> TransactionResponse:
    try:
        transaction = transactions.create_transaction(user_id=current_user.id, **payload.model_dump())
    except transactions.IdempotencyConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from None
    except transactions.InsufficientFundsError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from None
    except transactions.InactiveAccountError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from None
    except PermissionError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account, category, or transaction not found") from None
    except (transactions.InvalidTransactionError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from None
    return _transaction_response(transaction)


class TransactionUpdateMetadataRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str | None = None
    category_id: str | None = None


@router.patch("/transactions/{transaction_id}", response_model=TransactionResponse)
def update_transaction_metadata(
    transaction_id: str,
    payload: TransactionUpdateMetadataRequest,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TransactionResponse:
    """Updates ONLY metadata (note, category_id) on a transaction owned by the user.

    Financial amounts and ledger entries are strictly immutable.
    """
    transaction = db.scalar(
        select(models.Transaction).where(
            models.Transaction.id == transaction_id,
            models.Transaction.user_id == current_user.id,
        )
    )
    if transaction is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transaction not found")

    updates = payload.model_dump(exclude_unset=True)
    if "category_id" in updates:
        cat_id = updates["category_id"]
        if cat_id is not None:
            category = db.scalar(
                select(models.Category).where(
                    models.Category.id == cat_id,
                    models.Category.user_id == current_user.id,
                )
            )
            if category is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Category not found")
        transaction.category_id = cat_id

    if "note" in updates:
        transaction.note = updates["note"]

    db.commit()
    db.refresh(transaction)
    return _transaction_response(transaction)


@router.get("/payments/recipient", response_model=RecipientPreview)
def lookup_payment_recipient(
    handle: str,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RecipientPreview:
    account, recipient, resolved_handle = _recipient_for_handle(db, handle)
    if recipient.id == current_user.id:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Cannot make a payment to yourself")
    return RecipientPreview(handle=resolved_handle, display_name_masked=_masked_name(recipient.display_name))


@router.post("/payments/qr/resolve", response_model=RecipientPreview)
def resolve_payment_qr(
    payload: str,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RecipientPreview:
    account, recipient, resolved_handle = _recipient_for_handle(db, _handle_from_qr(payload))
    if recipient.id == current_user.id:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Cannot make a payment to yourself")
    return RecipientPreview(handle=resolved_handle, display_name_masked=_masked_name(recipient.display_name))


@router.get("/payments/my-qr", response_model=QrPayloadResponse)
def my_payment_qr(
    current_user: models.User = Depends(get_current_user), db: Session = Depends(get_db)
) -> QrPayloadResponse:
    account = db.scalar(
        select(models.Account)
        .where(models.Account.user_id == current_user.id, models.Account.is_active.is_(True), models.Account.upi_vpa.is_not(None))
        .order_by(models.Account.created_at, models.Account.id)
    )
    handle = account.upi_vpa if account else current_user.upi_id
    if handle is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="No simulated payment handle is available")
    handle = _normalise_handle(handle)
    return QrPayloadResponse(
        payload=f"{_QR_PREFIX}{handle}",
        recipient=RecipientPreview(handle=handle, display_name_masked=_masked_name(current_user.display_name)),
    )


@router.post("/payments", response_model=PaymentResponse, status_code=status.HTTP_201_CREATED)
def create_payment(
    
    payload: PaymentCreateRequest,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PaymentResponse:
    verify_user_payment_pin(db, current_user.id, payload.pin)
    _owned_account_or_404(
    db,
    current_user.id,
    payload.source_account_id,
)
    if bool(payload.recipient_handle) == bool(payload.qr_payload):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Provide exactly one recipient handle or QR payload")
    handle = _handle_from_qr(payload.qr_payload) if payload.qr_payload else _normalise_handle(payload.recipient_handle or "")
    destination, recipient, handle = _recipient_for_handle(db, handle)
    if recipient.id == current_user.id:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Cannot make a payment to yourself")
    # The recipient was resolved and confirmed before crossing the service boundary.
    try:
        transaction = transactions.create_transaction(
            user_id=current_user.id,
            transaction_type=models.TransactionType.UPI_PAYMENT,
            amount_paise=payload.amount_paise,
            source_account_id=payload.source_account_id,
            destination_account_id=destination.id,
            description=payload.note,
            idempotency_key=payload.idempotency_key,
            allow_cross_user_destination=True,
            counterparty_upi_id=handle,
            counterparty_name=recipient.display_name,
            upi_reference=f"SIM-{uuid.uuid4().hex[:16].upper()}",
        )
    except transactions.IdempotencyConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from None
    except (transactions.InsufficientFundsError, transactions.InactiveAccountError) as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from None
    except PermissionError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source account not found") from None
    except (transactions.InvalidTransactionError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from None
    return _payment_response(transaction, current_user.id)


def _payment_for_user_or_404(db: Session, user_id: str, payment_id: str) -> models.Transaction:
    owned_accounts = select(models.Account.id).where(models.Account.user_id == user_id)
    payment = db.scalar(
        select(models.Transaction)
        .options(joinedload(models.Transaction.user), joinedload(models.Transaction.source_account))
        .where(
            models.Transaction.id == payment_id,
            models.Transaction.transaction_type == models.TransactionType.UPI_PAYMENT,
            or_(
                models.Transaction.user_id == user_id,
                models.Transaction.source_account_id.in_(owned_accounts),
                models.Transaction.destination_account_id.in_(owned_accounts),
            ),
        )
    )
    if payment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payment not found")
    return payment


@router.get("/payments", response_model=list[PaymentResponse])
def list_payments(
    current_user: models.User = Depends(get_current_user), db: Session = Depends(get_db),
    limit: int = Query(default=50, ge=1, le=100), offset: int = Query(default=0, ge=0),
) -> list[PaymentResponse]:
    owned_accounts = select(models.Account.id).where(models.Account.user_id == current_user.id)
    rows = db.scalars(
        select(models.Transaction)
        .options(joinedload(models.Transaction.user), joinedload(models.Transaction.source_account))
        .where(models.Transaction.transaction_type == models.TransactionType.UPI_PAYMENT)
        .where(or_(models.Transaction.user_id == current_user.id, models.Transaction.destination_account_id.in_(owned_accounts)))
        .order_by(models.Transaction.transacted_at.desc(), models.Transaction.id.desc()).limit(limit).offset(offset)
    ).all()
    return [_payment_response(row, current_user.id) for row in rows]


@router.get("/payments/{payment_id}", response_model=PaymentResponse)
def get_payment(payment_id: str, current_user: models.User = Depends(get_current_user), db: Session = Depends(get_db)) -> PaymentResponse:
    return _payment_response(_payment_for_user_or_404(db, current_user.id, payment_id), current_user.id)
