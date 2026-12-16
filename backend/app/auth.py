"""Authentication endpoints for FinSight's email/password onboarding flow."""

import hashlib
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID

import jwt
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt.exceptions import InvalidTokenError
from pydantic import BaseModel, ConfigDict, Field, field_validator
from pwdlib import PasswordHash
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Account, AccountType, AuthSession, User


router = APIRouter(prefix="/api/auth", tags=["auth"])
bearer_scheme = HTTPBearer(auto_error=False)
password_hasher = PasswordHash.recommended()

ACCESS_TOKEN_TTL_MINUTES = 15
REFRESH_TOKEN_TTL_DAYS = 30
PHONE_E164_PATTERN = re.compile(r"^\+[1-9][0-9]{7,14}$")
PAYMENT_PIN_PATTERN = re.compile(r"^\d{4,6}$")
MAX_PIN_FAILED_ATTEMPTS = 5
PIN_LOCKOUT_MINUTES = 15


class RegisterRequest(BaseModel):
    email: str
    display_name: str
    phone: str
    password: str


class LoginRequest(BaseModel):
    email: str
    password: str


class RefreshRequest(BaseModel):
    refresh_token: str


class LogoutRequest(BaseModel):
    refresh_token: str


class UserResponse(BaseModel):
    id: str
    email: str
    display_name: str
    phone_e164: str | None
    is_active: bool


class AuthResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    user: UserResponse


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _normalize_email(value: str) -> str:
    email = value.strip().lower()
    if not email or len(email) > 254 or "@" not in email or email.startswith("@") or email.endswith("@"):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Enter a valid email address")
    return email


def _normalize_phone(value: str) -> str:
    phone = value.strip().replace(" ", "").replace("-", "").replace("(", "").replace(")", "")
    if not PHONE_E164_PATTERN.fullmatch(phone):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Phone number must be in E.164 format, for example +919876543210",
        )
    return phone


def _require_jwt_secret() -> str:
    secret = os.getenv("JWT_SECRET")
    if not secret or len(secret) < 32:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Authentication service is not configured",
        )
    return secret


def _user_response(user: User) -> UserResponse:
    return UserResponse(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        phone_e164=user.phone_e164,
        is_active=user.is_active,
    )


def _create_access_token(user_id: str, session_id: str) -> str:
    now = _utcnow()
    return jwt.encode(
        {
            "sub": user_id,
            "sid": session_id,
            "type": "access",
            "iat": now,
            "exp": now + timedelta(minutes=ACCESS_TOKEN_TTL_MINUTES),
            "jti": secrets.token_urlsafe(16),
        },
        _require_jwt_secret(),
        algorithm="HS256",
    )


def _refresh_token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _create_refresh_session(
    db: Session,
    user_id: str,
    *,
    rotated_from_session_id: str | None = None,
) -> tuple[str, AuthSession]:
    raw_token = secrets.token_urlsafe(48)
    session = AuthSession(
        user_id=user_id,
        token_hash=_refresh_token_hash(raw_token),
        expires_at=_utcnow() + timedelta(days=REFRESH_TOKEN_TTL_DAYS),
        rotated_from_session_id=rotated_from_session_id,
    )
    db.add(session)
    db.flush()
    return raw_token, session


def _issue_tokens(db: Session, user: User) -> AuthResponse:
    _require_jwt_secret()
    refresh_token, session = _create_refresh_session(db, user.id)
    db.commit()
    return AuthResponse(
        access_token=_create_access_token(user.id, session.id),
        refresh_token=refresh_token,
        user=_user_response(user),
    )


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    try:
        payload = jwt.decode(credentials.credentials, _require_jwt_secret(), algorithms=["HS256"])
        session_id = payload.get("sid")
        if (
            payload.get("type") != "access"
            or not isinstance(payload.get("sub"), str)
            or not isinstance(session_id, str)
        ):
            raise InvalidTokenError("Wrong token type")
        try:
            UUID(session_id)
        except ValueError:
            raise InvalidTokenError("Invalid session identifier") from None
    except InvalidTokenError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired access token") from None

    auth_session = db.get(AuthSession, session_id)
    if (
        auth_session is None
        or auth_session.user_id != payload["sub"]
        or auth_session.revoked_at is not None
        or auth_session.expires_at <= _utcnow()
    ):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired access token")

    user = db.get(User, payload["sub"])
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired access token")
    return user


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, db: Session = Depends(get_db)) -> AuthResponse:
    _require_jwt_secret()
    email = _normalize_email(payload.email)
    phone = _normalize_phone(payload.phone)
    display_name = payload.display_name.strip()
    if not display_name or len(display_name) > 120:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Display name must be 1 to 120 characters")
    if len(payload.password) < 12:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Password must be at least 12 characters")

    if db.scalar(select(User.id).where((User.email == email) | (User.phone_e164 == phone))) is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="An account with that email or phone already exists")

    user = User(
        email=email,
        phone_e164=phone,
        display_name=display_name,
        password_hash=password_hasher.hash(payload.password),
        is_active=True,
    )
    try:
        db.add(user)
        db.flush()
        db.add(
            Account(
                user_id=user.id,
                account_type=AccountType.WALLET,
                name="FinSight Wallet",
                institution_name="FinSight",
                # This is an identifier for a simulated in-app recipient only;
                # it is neither a real VPA nor a payment authorisation secret.
                upi_vpa=f"fs-{user.id.replace('-', '')[:16]}@finsight",
                currency="INR",
                is_active=True,
            )
        )
        return _issue_tokens(db, user)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="An account with that email or phone already exists") from None


@router.post("/login", response_model=AuthResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> AuthResponse:
    _require_jwt_secret()
    email = _normalize_email(payload.email)
    user = db.scalar(select(User).where(User.email == email))
    if user is None or user.password_hash is None or not password_hasher.verify(payload.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account is inactive")
    return _issue_tokens(db, user)


@router.post("/refresh", response_model=AuthResponse)
def refresh(payload: RefreshRequest, db: Session = Depends(get_db)) -> AuthResponse:
    _require_jwt_secret()
    token_hash = _refresh_token_hash(payload.refresh_token)
    session = db.scalar(select(AuthSession).where(AuthSession.token_hash == token_hash).with_for_update())
    if session is None or session.revoked_at is not None or session.expires_at <= _utcnow():
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh session")
    user = db.get(User, session.user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh session")

    session.revoked_at = _utcnow()
    new_refresh_token, new_session = _create_refresh_session(
        db,
        user.id,
        rotated_from_session_id=session.id,
    )
    db.commit()
    return AuthResponse(
        access_token=_create_access_token(user.id, new_session.id),
        refresh_token=new_refresh_token,
        user=_user_response(user),
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(payload: LogoutRequest, db: Session = Depends(get_db)) -> None:
    session = db.scalar(select(AuthSession).where(AuthSession.token_hash == _refresh_token_hash(payload.refresh_token)).with_for_update())
    if session is not None and session.revoked_at is None:
        session.revoked_at = _utcnow()
        db.commit()


@router.get("/me", response_model=UserResponse)
def me(current_user: User = Depends(get_current_user)) -> UserResponse:
    return _user_response(current_user)


class UpdateProfileRequest(BaseModel):
    display_name: str


class PinStatusResponse(BaseModel):
    has_pin: bool
    is_locked: bool
    locked_until: datetime | None = None


class PinSetupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pin: str = Field(min_length=4, max_length=6)
    current_pin: str | None = Field(default=None, min_length=4, max_length=6)

    @field_validator("pin")
    @classmethod
    def validate_pin_digits(cls, value: str) -> str:
        if not isinstance(value, str) or not PAYMENT_PIN_PATTERN.fullmatch(value):
            raise ValueError("Payment PIN must be 4 to 6 numeric digits")
        return value

    @field_validator("current_pin")
    @classmethod
    def validate_current_pin_digits(cls, value: str | None) -> str | None:
        if value is not None and (not isinstance(value, str) or not PAYMENT_PIN_PATTERN.fullmatch(value)):
            raise ValueError("Current payment PIN must be 4 to 6 numeric digits")
        return value


def _pin_status_for_user(user: User, now: datetime | None = None) -> PinStatusResponse:
    current_time = now or _utcnow()
    is_locked = bool(user.payment_pin_locked_until and user.payment_pin_locked_until > current_time)
    return PinStatusResponse(
        has_pin=user.payment_pin_hash is not None,
        is_locked=is_locked,
        locked_until=user.payment_pin_locked_until if is_locked else None,
    )


def _check_and_verify_pin_row(db: Session, user: User, candidate_pin: str, now: datetime) -> None:
    if user.payment_pin_locked_until is not None:
        if user.payment_pin_locked_until > now:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many failed PIN attempts. Try again later.",
            )
        user.payment_pin_locked_until = None
        user.payment_pin_failed_attempts = 0

    if user.payment_pin_hash is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Payment PIN must be configured before making payments",
        )

    if not password_hasher.verify(candidate_pin, user.payment_pin_hash):
        user.payment_pin_failed_attempts = (user.payment_pin_failed_attempts or 0) + 1
        if user.payment_pin_failed_attempts >= MAX_PIN_FAILED_ATTEMPTS:
            user.payment_pin_locked_until = now + timedelta(minutes=PIN_LOCKOUT_MINUTES)
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many failed PIN attempts. Payment PIN is temporarily locked.",
            )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Incorrect payment PIN",
        )

    user.payment_pin_failed_attempts = 0
    user.payment_pin_locked_until = None


def verify_user_payment_pin(db: Session, user_id: str, pin: str) -> None:
    if not PAYMENT_PIN_PATTERN.fullmatch(pin):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Payment PIN must be 4 to 6 numeric digits",
        )
    user = db.scalar(select(User).where(User.id == user_id).with_for_update())
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    _check_and_verify_pin_row(db, user, pin, _utcnow())
    db.commit()


@router.get("/pin/status", response_model=PinStatusResponse)
def get_payment_pin_status(current_user: User = Depends(get_current_user)) -> PinStatusResponse:
    return _pin_status_for_user(current_user)


@router.post("/pin", response_model=PinStatusResponse)
def set_payment_pin(
    payload: PinSetupRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PinStatusResponse:
    user = db.scalar(select(User).where(User.id == current_user.id).with_for_update())
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")

    now = _utcnow()
    if user.payment_pin_hash is not None:
        if payload.current_pin is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Current payment PIN is required to update your PIN",
            )
        _check_and_verify_pin_row(db, user, payload.current_pin, now)

    user.payment_pin_hash = password_hasher.hash(payload.pin)
    user.payment_pin_failed_attempts = 0
    user.payment_pin_locked_until = None
    db.commit()
    db.refresh(user)
    return _pin_status_for_user(user, now)


@router.patch("/me", response_model=UserResponse)
def update_me(
    payload: UpdateProfileRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserResponse:
    display_name = payload.display_name.strip()
    if not display_name or len(display_name) > 120:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Display name must be between 1 and 120 characters.",
        )
    current_user.display_name = display_name
    db.commit()
    db.refresh(current_user)
    return _user_response(current_user)
