from fastapi.testclient import TestClient
from sqlalchemy import select

from app.main import app
from app.models import Account, AccountType, AuthSession, LedgerEntry, User
# The existing guarded isolated-PostgreSQL fixture is defined with the legacy
# transaction tests. Re-export it here until the test suite is consolidated.
from test_transactions import db_session, migrated_test_database  # noqa: F401


TEST_JWT_SECRET = "test-only-jwt-secret-that-is-at-least-thirty-two-characters"


def _register(client: TestClient, **overrides):
    payload = {
        "email": "  New.User@Example.COM  ",
        "display_name": " New User ",
        "phone": "+91 98765-43210",
        "password": "a-long-test-password",
    }
    payload.update(overrides)
    return client.post("/api/auth/register", json=payload)


def test_register_creates_one_zero_balance_wallet_and_never_returns_hash(db_session, monkeypatch):
    monkeypatch.setenv("JWT_SECRET", TEST_JWT_SECRET)
    client = TestClient(app)

    response = _register(client)

    assert response.status_code == 201
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["user"] == {
        "id": body["user"]["id"],
        "email": "new.user@example.com",
        "display_name": "New User",
        "phone_e164": "+919876543210",
        "is_active": True,
    }
    assert "password_hash" not in str(body)

    user = db_session.get(User, body["user"]["id"])
    assert user is not None
    assert user.password_hash is not None
    assert user.password_hash != "a-long-test-password"
    wallets = db_session.scalars(
        select(Account).where(Account.user_id == user.id, Account.account_type == AccountType.WALLET)
    ).all()
    assert len(wallets) == 1
    assert wallets[0].name == "FinSight Wallet"
    assert db_session.scalars(select(LedgerEntry)).all() == []


def test_register_rejects_duplicate_normalized_email_or_phone(db_session, monkeypatch):
    monkeypatch.setenv("JWT_SECRET", TEST_JWT_SECRET)
    client = TestClient(app)
    assert _register(client).status_code == 201

    assert _register(client, email="new.user@example.com", phone="+919999999999").status_code == 409
    assert _register(client, email="other@example.com", phone="+919876543210").status_code == 409


def test_login_me_and_inactive_user_rejection(db_session, monkeypatch):
    monkeypatch.setenv("JWT_SECRET", TEST_JWT_SECRET)
    client = TestClient(app)
    registered = _register(client).json()

    login = client.post(
        "/api/auth/login",
        json={"email": "NEW.USER@example.com", "password": "a-long-test-password"},
    )
    assert login.status_code == 200
    access_token = login.json()["access_token"]
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {access_token}"})
    assert me.status_code == 200
    assert me.json()["id"] == registered["user"]["id"]

    user = db_session.get(User, registered["user"]["id"])
    user.is_active = False
    db_session.commit()
    inactive_login = client.post(
        "/api/auth/login",
        json={"email": "new.user@example.com", "password": "a-long-test-password"},
    )
    assert inactive_login.status_code == 403


def test_refresh_rotates_and_rejects_replay(db_session, monkeypatch):
    monkeypatch.setenv("JWT_SECRET", TEST_JWT_SECRET)
    client = TestClient(app)
    first = _register(client).json()
    first_access = {"Authorization": f"Bearer {first['access_token']}"}

    refreshed = client.post("/api/auth/refresh", json={"refresh_token": first["refresh_token"]})
    assert refreshed.status_code == 200
    second = refreshed.json()
    assert second["refresh_token"] != first["refresh_token"]
    assert client.get("/api/auth/me", headers=first_access).status_code == 401
    assert client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {second['access_token']}"},
    ).status_code == 200
    assert client.post("/api/auth/refresh", json={"refresh_token": first["refresh_token"]}).status_code == 401
    assert client.post("/api/auth/refresh", json={"refresh_token": second["refresh_token"]}).status_code == 200

    sessions = db_session.scalars(select(AuthSession)).all()
    assert len(sessions) == 3
    assert sum(session.revoked_at is not None for session in sessions) == 2


def test_logout_revokes_refresh_session(db_session, monkeypatch):
    monkeypatch.setenv("JWT_SECRET", TEST_JWT_SECRET)
    client = TestClient(app)
    registered = _register(client).json()

    logout = client.post("/api/auth/logout", json={"refresh_token": registered["refresh_token"]})
    assert logout.status_code == 204
    assert client.post("/api/auth/refresh", json={"refresh_token": registered["refresh_token"]}).status_code == 401
    assert client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {registered['access_token']}"},
    ).status_code == 401


def test_registration_requires_e164_phone_and_secure_password(db_session, monkeypatch):
    monkeypatch.setenv("JWT_SECRET", TEST_JWT_SECRET)
    client = TestClient(app)
    assert _register(client, phone="9876543210").status_code == 422
    assert _register(client, phone="+919876543210", password="short").status_code == 422


def test_patch_me_updates_display_name(db_session, monkeypatch):
    monkeypatch.setenv("JWT_SECRET", TEST_JWT_SECRET)
    client = TestClient(app)
    registered = _register(client).json()
    access_token = registered["access_token"]
    headers = {"Authorization": f"Bearer {access_token}"}

    # Valid update
    resp = client.patch("/api/auth/me", json={"display_name": "New Name"}, headers=headers)
    assert resp.status_code == 200
    assert resp.json()["display_name"] == "New Name"

    # Strips whitespace
    resp2 = client.patch("/api/auth/me", json={"display_name": "  Trimmed  "}, headers=headers)
    assert resp2.status_code == 200
    assert resp2.json()["display_name"] == "Trimmed"

    # Empty / whitespace-only → 422
    resp3 = client.patch("/api/auth/me", json={"display_name": "   "}, headers=headers)
    assert resp3.status_code == 422

    # Too long → 422
    resp4 = client.patch("/api/auth/me", json={"display_name": "A" * 121}, headers=headers)
    assert resp4.status_code == 422

    # Unauthenticated → 401
    resp5 = client.patch("/api/auth/me", json={"display_name": "Hacker"})
    assert resp5.status_code == 401
