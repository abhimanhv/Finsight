from fastapi.testclient import TestClient

from app.main import app

# The guarded, isolated PostgreSQL fixture is maintained with transaction tests.
from test_transactions import db_session, migrated_test_database  # noqa: F401


TEST_JWT_SECRET = "test-only-jwt-secret-that-is-at-least-thirty-two-characters"


def _registered_client(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", TEST_JWT_SECRET)
    client = TestClient(app)
    response = client.post(
        "/api/auth/register",
        json={
            "email": "finance@example.com",
            "display_name": "Finance User",
            "phone": "+919876543210",
            "password": "a-long-test-password",
        },
    )
    assert response.status_code == 201
    return client, {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_accounts_are_authenticated_and_balances_are_ledger_derived(db_session, monkeypatch):
    client, headers = _registered_client(monkeypatch)
    accounts = client.get("/api/accounts", headers=headers)
    assert accounts.status_code == 200
    assert len(accounts.json()) == 1
    wallet = accounts.json()[0]
    assert wallet["account_type"] == "WALLET"
    assert wallet["balance_paise"] == 0

    created = client.post(
        "/api/accounts",
        headers=headers,
        json={"account_type": "SAVINGS", "name": "HDFC Savings", "masked_number": "1234"},
    )
    assert created.status_code == 201
    savings = created.json()
    assert savings["currency"] == "INR"
    assert savings["balance_paise"] == 0

    assert client.get("/api/accounts").status_code == 401


def test_upi_handles_are_normalized_case_insensitively(db_session, monkeypatch):
    monkeypatch.setenv("JWT_SECRET", TEST_JWT_SECRET)
    client = TestClient(app)
    sender = client.post(
        "/api/auth/register",
        json={"email": "sender@example.com", "display_name": "Sender User", "phone": "+919876543210", "password": "a-long-test-password"},
    )
    assert sender.status_code == 201
    sender_headers = {"Authorization": f"Bearer {sender.json()['access_token']}"}

    receiver = client.post(
        "/api/auth/register",
        json={"email": "receiver@example.com", "display_name": "Receiver User", "phone": "+919876543211", "password": "a-long-test-password"},
    )
    assert receiver.status_code == 201
    receiver_headers = {"Authorization": f"Bearer {receiver.json()['access_token']}"}

    created = client.post(
        "/api/accounts",
        headers=receiver_headers,
        json={"account_type": "SAVINGS", "name": "HDFC Savings", "masked_number": "1234", "upi_vpa": "HDFC@SAVINGS"},
    )
    assert created.status_code == 201
    assert created.json()["upi_vpa"] == "hdfc@savings"

    lookup = client.get("/api/payments/recipient", headers=sender_headers, params={"handle": "HDFC@SAVINGS"})
    assert lookup.status_code == 200
    assert lookup.json()["handle"] == "hdfc@savings"


def test_transaction_api_is_authenticated_idempotent_and_scoped(db_session, monkeypatch):
    client, headers = _registered_client(monkeypatch)
    wallet = client.get("/api/accounts", headers=headers).json()[0]
    payload = {
        "transaction_type": "DEPOSIT",
        "amount_paise": 12_345,
        "destination_account_id": wallet["id"],
        "description": "Manual simulated top-up",
        "idempotency_key": "manual-top-up-001",
    }
    first = client.post("/api/transactions", headers=headers, json=payload)
    assert first.status_code == 201
    second = client.post("/api/transactions", headers=headers, json=payload)
    assert second.status_code == 201
    assert second.json()["id"] == first.json()["id"]

    updated_wallet = client.get(f"/api/accounts/{wallet['id']}", headers=headers)
    assert updated_wallet.json()["balance_paise"] == 12_345
    listed = client.get("/api/transactions", headers=headers)
    assert [row["id"] for row in listed.json()] == [first.json()["id"]]

    conflicting = client.post(
        "/api/transactions",
        headers=headers,
        json={**payload, "amount_paise": 12_346},
    )
    assert conflicting.status_code == 409


def _register_payment_user(client: TestClient, email: str, phone: str, name: str) -> dict[str, str]:
    response = client.post("/api/auth/register", json={
        "email": email, "display_name": name, "phone": phone, "password": "a-long-test-password",
    })
    assert response.status_code == 201
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_simulated_p2p_payment_qr_idempotency_and_history_isolation(db_session, monkeypatch):
    monkeypatch.setenv("JWT_SECRET", TEST_JWT_SECRET)
    client = TestClient(app)
    sender = _register_payment_user(client, "sender@example.com", "+919876543211", "Sender Person")
    receiver = _register_payment_user(client, "receiver@example.com", "+919876543212", "Receiver Person")
    outsider = _register_payment_user(client, "outsider@example.com", "+919876543213", "Outsider Person")
    sender_wallet = client.get("/api/accounts", headers=sender).json()[0]
    client.post("/api/transactions", headers=sender, json={
        "transaction_type": "DEPOSIT", "amount_paise": 10_000,
        "destination_account_id": sender_wallet["id"], "idempotency_key": "seed-sender",
    })
    my_qr = client.get("/api/payments/my-qr", headers=receiver)
    assert my_qr.status_code == 200
    assert my_qr.json()["payload"].startswith("FS-P2P:1:")
    preview = client.post("/api/payments/qr/resolve", headers=sender, params={"payload": my_qr.json()["payload"]})
    assert preview.status_code == 200
    assert preview.json()["display_name_masked"] == "R***"
    payment_payload = {
        "source_account_id": sender_wallet["id"], "amount_paise": 2_500,
        "qr_payload": my_qr.json()["payload"], "recipient_confirmed": True,
        "note": "Dinner split", "idempotency_key": "p2p-payment-001",
    }
    first = client.post("/api/payments", headers=sender, json=payment_payload)
    assert first.status_code == 201
    second = client.post("/api/payments", headers=sender, json=payment_payload)
    assert second.status_code == 201 and second.json()["id"] == first.json()["id"]
    assert client.get(f"/api/payments/{first.json()['id']}", headers=receiver).status_code == 200
    assert client.get(f"/api/payments/{first.json()['id']}", headers=outsider).status_code == 404
    assert len(client.get("/api/payments", headers=sender).json()) == 1
    assert len(client.get("/api/payments", headers=receiver).json()) == 1
    assert client.get("/api/payments", headers=outsider).json() == []
    assert client.get(f"/api/accounts/{sender_wallet['id']}", headers=sender).json()["balance_paise"] == 7_500


def test_simulated_p2p_failures_do_not_change_ledger_or_balance(db_session, monkeypatch):
    monkeypatch.setenv("JWT_SECRET", TEST_JWT_SECRET)
    client = TestClient(app)
    sender = _register_payment_user(client, "fail-sender@example.com", "+919876543214", "Failure Sender")
    receiver = _register_payment_user(client, "fail-receiver@example.com", "+919876543215", "Failure Receiver")
    sender_wallet = client.get("/api/accounts", headers=sender).json()[0]
    receiver_wallet = client.get("/api/accounts", headers=receiver).json()[0]
    receiver_qr = client.get("/api/payments/my-qr", headers=receiver).json()["payload"]
    before = client.get(f"/api/accounts/{sender_wallet['id']}", headers=sender).json()["balance_paise"]
    assert client.post("/api/payments/qr/resolve", headers=sender, params={"payload": receiver_qr + "x"}).status_code == 404
    assert client.get("/api/payments/recipient", headers=sender, params={"handle": "not a handle"}).status_code == 422
    bad_owner = client.post("/api/payments", headers=sender, json={
        "source_account_id": receiver_wallet["id"], "amount_paise": 100, "qr_payload": receiver_qr,
        "recipient_confirmed": True, "idempotency_key": "bad-owner",
    })
    assert bad_owner.status_code == 404
    insufficient = client.post("/api/payments", headers=sender, json={
        "source_account_id": sender_wallet["id"], "amount_paise": 100, "qr_payload": receiver_qr,
        "recipient_confirmed": True, "idempotency_key": "no-funds",
    })
    assert insufficient.status_code == 409
    assert client.get(f"/api/accounts/{sender_wallet['id']}", headers=sender).json()["balance_paise"] == before
    assert client.get("/api/payments", headers=sender).json() == []
