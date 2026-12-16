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
    assert client.post("/api/auth/pin", headers=sender, json={"pin": "1234"}).status_code == 200
    payment_payload = {
        "source_account_id": sender_wallet["id"], "amount_paise": 2_500,
        "qr_payload": my_qr.json()["payload"], "recipient_confirmed": True,
        "pin": "1234", "note": "Dinner split", "idempotency_key": "p2p-payment-001",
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
    assert client.post("/api/auth/pin", headers=sender, json={"pin": "1234"}).status_code == 200
    assert client.post("/api/payments/qr/resolve", headers=sender, params={"payload": receiver_qr + "x"}).status_code == 404
    assert client.get("/api/payments/recipient", headers=sender, params={"handle": "not a handle"}).status_code == 422
    bad_owner = client.post("/api/payments", headers=sender, json={
        "source_account_id": receiver_wallet["id"], "amount_paise": 100, "qr_payload": receiver_qr,
        "recipient_confirmed": True, "pin": "1234", "idempotency_key": "bad-owner",
    })
    assert bad_owner.status_code == 404
    insufficient = client.post("/api/payments", headers=sender, json={
        "source_account_id": sender_wallet["id"], "amount_paise": 100, "qr_payload": receiver_qr,
        "recipient_confirmed": True, "pin": "1234", "idempotency_key": "no-funds",
    })
    assert insufficient.status_code == 409
    assert client.get(f"/api/accounts/{sender_wallet['id']}", headers=sender).json()["balance_paise"] == before
    assert client.get("/api/payments", headers=sender).json() == []


def test_cross_user_p2p_balances_sanitized_history_analytics_and_finai(db_session, monkeypatch):
    from sqlalchemy import select
    from app import models

    monkeypatch.setenv("JWT_SECRET", TEST_JWT_SECRET)
    monkeypatch.setenv("FINAI_DISABLE_REMOTE_LLM", "1")
    client = TestClient(app)

    alice = _register_payment_user(client, "alice.p2p@example.com", "+919876500001", "Alice Sender")
    bob = _register_payment_user(client, "bob.p2p@example.com", "+919876500002", "Bob Receiver")
    carol = _register_payment_user(client, "carol.p2p@example.com", "+919876500003", "Carol Outsider")
    dan = _register_payment_user(client, "dan.p2p@example.com", "+919876500004", "Dan OnlyRecipient")

    alice_wallet = client.get("/api/accounts", headers=alice).json()[0]
    bob_wallet = client.get("/api/accounts", headers=bob).json()[0]
    dan_wallet = client.get("/api/accounts", headers=dan).json()[0]

    assert client.post(
        "/api/transactions",
        headers=alice,
        json={
            "transaction_type": "DEPOSIT",
            "amount_paise": 1_000_000,
            "destination_account_id": alice_wallet["id"],
            "idempotency_key": "seed-alice-10k",
        },
    ).status_code == 201
    assert client.post(
        "/api/transactions",
        headers=bob,
        json={
            "transaction_type": "DEPOSIT",
            "amount_paise": 500_000,
            "destination_account_id": bob_wallet["id"],
            "idempotency_key": "seed-bob-5k",
        },
    ).status_code == 201

    assert client.post("/api/auth/pin", headers=alice, json={"pin": "2468"}).status_code == 200
    bob_qr = client.get("/api/payments/my-qr", headers=bob).json()["payload"]
    pay_payload = {
        "source_account_id": alice_wallet["id"],
        "amount_paise": 200_000,
        "qr_payload": bob_qr,
        "recipient_confirmed": True,
        "pin": "2468",
        "note": "Private rent split",
        "idempotency_key": "p2p-10k-5k-001",
    }
    first = client.post("/api/payments", headers=alice, json=pay_payload)
    assert first.status_code == 201
    tx_id = first.json()["id"]

    # Idempotent retry reuses the same transaction and does not duplicate ledger postings
    retry = client.post("/api/payments", headers=alice, json=pay_payload)
    assert retry.status_code == 201
    assert retry.json()["id"] == tx_id
    ledger_rows = db_session.scalars(
        select(models.LedgerEntry).where(models.LedgerEntry.transaction_id == tx_id)
    ).all()
    assert len(ledger_rows) == 2

    # Balances on /api/accounts
    assert client.get(f"/api/accounts/{alice_wallet['id']}", headers=alice).json()["balance_paise"] == 800_000
    assert client.get(f"/api/accounts/{bob_wallet['id']}", headers=bob).json()["balance_paise"] == 700_000

    # Recipient sees sanitized incoming payment as UPI_RECEIPT without sender-private fields
    bob_txs = client.get("/api/transactions", headers=bob)
    assert bob_txs.status_code == 200
    received_rows = [row for row in bob_txs.json() if row["id"] == tx_id]
    assert len(received_rows) == 1
    bob_tx = received_rows[0]
    assert bob_tx["transaction_type"] == "UPI_RECEIPT"
    assert bob_tx["amount_paise"] == 200_000
    assert bob_tx["destination_account_id"] == bob_wallet["id"]
    assert bob_tx["source_account_id"] is None
    assert bob_tx["idempotency_key"] is None
    assert bob_tx["category_id"] is None
    assert bob_tx["note"] is None
    assert bob_tx["description"] is None
    assert bob_tx["original_transaction_id"] is None

    bob_detail = client.get(f"/api/transactions/{tx_id}", headers=bob)
    assert bob_detail.status_code == 200
    assert bob_detail.json()["transaction_type"] == "UPI_RECEIPT"
    assert bob_detail.json()["note"] is None
    assert bob_detail.json()["source_account_id"] is None

    # Recipient cannot mutate sender-owned metadata
    bob_patch = client.patch(
        f"/api/transactions/{tx_id}",
        headers=bob,
        json={"note": "Tampered"},
    )
    assert bob_patch.status_code == 404

    # Unrelated third party cannot view or mutate the transaction
    assert client.get("/api/transactions", headers=carol).json() == []
    assert client.get(f"/api/transactions/{tx_id}", headers=carol).status_code == 404
    assert client.get(f"/api/payments/{tx_id}", headers=carol).status_code == 404
    assert client.patch(f"/api/transactions/{tx_id}", headers=carol, json={"note": "X"}).status_code == 404

    # Recipient's /api/payments shows masked sender identity and omits private fields
    bob_payments = client.get("/api/payments", headers=bob)
    assert bob_payments.status_code == 200
    assert len(bob_payments.json()) == 1
    bob_pay = bob_payments.json()[0]
    assert bob_pay["direction"] == "RECEIVED"
    assert bob_pay["recipient"]["display_name_masked"] == "A***"
    assert bob_pay["recipient"]["handle"]
    assert bob_pay["source_account_id"] is None
    assert bob_pay["note"] is None
    assert bob_pay["amount_paise"] == 200_000

    # Analytics overview & forecast agree on ₹8,000 / ₹7,000 balances and user-perspective cashflow
    alice_overview = client.get("/api/insights/overview", headers=alice).json()
    assert alice_overview["cashflow"]["inflow_paise"] == 1_000_000
    assert alice_overview["cashflow"]["outflow_paise"] == 200_000
    assert alice_overview["cashflow"]["net_savings_paise"] == 800_000

    bob_overview = client.get("/api/insights/overview", headers=bob).json()
    assert bob_overview["cashflow"]["inflow_paise"] == 700_000
    assert bob_overview["cashflow"]["outflow_paise"] == 0
    assert bob_overview["cashflow"]["net_savings_paise"] == 700_000
    assert bob_overview["cashflow"]["transaction_count"] == 2

    alice_forecast = client.get("/api/insights/forecast", headers=alice).json()
    assert alice_forecast["initial_unencumbered_liquid_reserves_paise"] == 800_000

    bob_forecast = client.get("/api/insights/forecast", headers=bob).json()
    assert bob_forecast["initial_unencumbered_liquid_reserves_paise"] == 700_000
    # Incoming P2P is cashflow inflow, NOT recurring/predictable salary income in forecast
    assert bob_forecast["monthly_projections"][0]["variable_income_paise"] == 500_000

    # FinAI snapshot reports consistent liquid balances and recorded transaction counts
    bob_finai = client.post(
        "/api/finai/chat",
        headers=bob,
        json={"message": "What is my balance and cashflow?"},
    )
    assert bob_finai.status_code == 200
    bob_metrics = bob_finai.json()["grounded_metrics"]
    assert bob_metrics["total_liquid_paise"] == 700_000
    assert bob_metrics["accounts"][0]["balance_paise"] == 700_000
    assert bob_metrics["recorded_transaction_count"] == 2

    # User with only an incoming P2P payment still has non-zero FinAI transaction count & balance
    dan_qr = client.get("/api/payments/my-qr", headers=dan).json()["payload"]
    assert client.post(
        "/api/payments",
        headers=alice,
        json={
            "source_account_id": alice_wallet["id"],
            "amount_paise": 50_000,
            "qr_payload": dan_qr,
            "recipient_confirmed": True,
            "pin": "2468",
            "idempotency_key": "p2p-alice-to-dan",
        },
    ).status_code == 201
    dan_finai = client.post(
        "/api/finai/chat",
        headers=dan,
        json={"message": "How is my cash flow this month?"},
    )
    assert dan_finai.status_code == 200
    dan_metrics = dan_finai.json()["grounded_metrics"]
    assert dan_metrics["total_liquid_paise"] == 50_000
    assert dan_metrics["recorded_transaction_count"] == 1
    assert dan_metrics["accounts"][0]["balance_paise"] == 50_000
    assert dan_wallet["name"] == dan_metrics["accounts"][0]["name"]
    assert "no recorded transactions" not in dan_finai.json()["assistant_message"]["content"]


def test_payment_pin_setup_enforcement_and_update(db_session, monkeypatch):
    from sqlalchemy import select
    from app import models

    monkeypatch.setenv("JWT_SECRET", TEST_JWT_SECRET)
    client = TestClient(app)

    sender = _register_payment_user(client, "pin.sender@example.com", "+919876511101", "Pin Sender")
    receiver = _register_payment_user(client, "pin.receiver@example.com", "+919876511102", "Pin Receiver")
    sender_wallet = client.get("/api/accounts", headers=sender).json()[0]
    receiver_wallet = client.get("/api/accounts", headers=receiver).json()[0]
    receiver_qr = client.get("/api/payments/my-qr", headers=receiver).json()["payload"]

    assert client.post(
        "/api/transactions",
        headers=sender,
        json={
            "transaction_type": "DEPOSIT",
            "amount_paise": 50_000,
            "destination_account_id": sender_wallet["id"],
            "idempotency_key": "seed-pin-sender",
        },
    ).status_code == 201

    status_before = client.get("/api/auth/pin/status", headers=sender)
    assert status_before.status_code == 200
    assert status_before.json()["has_pin"] is False
    assert status_before.json()["is_locked"] is False

    # Missing PIN field -> 422, unconfigured PIN -> 403; neither moves funds
    assert client.post(
        "/api/payments",
        headers=sender,
        json={
            "source_account_id": sender_wallet["id"],
            "amount_paise": 5_000,
            "qr_payload": receiver_qr,
            "recipient_confirmed": True,
            "idempotency_key": "no-pin-field",
        },
    ).status_code == 422
    assert client.post(
        "/api/payments",
        headers=sender,
        json={
            "source_account_id": sender_wallet["id"],
            "amount_paise": 5_000,
            "qr_payload": receiver_qr,
            "recipient_confirmed": True,
            "pin": "1357",
            "idempotency_key": "pin-not-configured",
        },
    ).status_code == 403

    assert client.post("/api/auth/pin", headers=sender, json={"pin": "12a4"}).status_code == 422
    assert client.post("/api/auth/pin", headers=sender, json={"pin": "123"}).status_code == 422

    setup = client.post("/api/auth/pin", headers=sender, json={"pin": "1357"})
    assert setup.status_code == 200
    assert setup.json()["has_pin"] is True
    assert setup.json()["is_locked"] is False

    user_row = db_session.scalar(select(models.User).where(models.User.email == "pin.sender@example.com"))
    assert user_row is not None
    assert user_row.payment_pin_hash is not None
    assert user_row.payment_pin_hash != "1357"
    assert user_row.payment_pin_hash.startswith("$argon2")

    # Changing PIN requires valid current_pin
    assert client.post("/api/auth/pin", headers=sender, json={"pin": "2468"}).status_code == 403
    assert client.post("/api/auth/pin", headers=sender, json={"pin": "2468", "current_pin": "9999"}).status_code == 403
    assert client.post("/api/auth/pin", headers=sender, json={"pin": "2468", "current_pin": "1357"}).status_code == 200

    assert client.get(f"/api/accounts/{sender_wallet['id']}", headers=sender).json()["balance_paise"] == 50_000
    assert client.get(f"/api/accounts/{receiver_wallet['id']}", headers=receiver).json()["balance_paise"] == 0


def test_payment_pin_incorrect_lockout_and_idempotency(db_session, monkeypatch):
    from datetime import datetime, timedelta, timezone
    from sqlalchemy import select
    from app import models

    monkeypatch.setenv("JWT_SECRET", TEST_JWT_SECRET)
    client = TestClient(app)

    sender = _register_payment_user(client, "lock.sender@example.com", "+919876511103", "Lock Sender")
    receiver = _register_payment_user(client, "lock.receiver@example.com", "+919876511104", "Lock Receiver")
    sender_wallet = client.get("/api/accounts", headers=sender).json()[0]
    receiver_wallet = client.get("/api/accounts", headers=receiver).json()[0]
    receiver_qr = client.get("/api/payments/my-qr", headers=receiver).json()["payload"]

    assert client.post(
        "/api/transactions",
        headers=sender,
        json={
            "transaction_type": "DEPOSIT",
            "amount_paise": 50_000,
            "destination_account_id": sender_wallet["id"],
            "idempotency_key": "seed-lock-sender",
        },
    ).status_code == 201
    assert client.post("/api/auth/pin", headers=sender, json={"pin": "4321"}).status_code == 200

    for attempt in range(4):
        resp = client.post(
            "/api/payments",
            headers=sender,
            json={
                "source_account_id": sender_wallet["id"],
                "amount_paise": 5_000,
                "qr_payload": receiver_qr,
                "recipient_confirmed": True,
                "pin": "0000",
                "idempotency_key": f"wrong-pin-{attempt}",
            },
        )
        assert resp.status_code == 403

    # 5th failed attempt triggers lockout (429)
    fifth = client.post(
        "/api/payments",
        headers=sender,
        json={
            "source_account_id": sender_wallet["id"],
            "amount_paise": 5_000,
            "qr_payload": receiver_qr,
            "recipient_confirmed": True,
            "pin": "0000",
            "idempotency_key": "wrong-pin-4",
        },
    )
    assert fifth.status_code == 429

    status_locked = client.get("/api/auth/pin/status", headers=sender)
    assert status_locked.status_code == 200
    assert status_locked.json()["is_locked"] is True
    assert status_locked.json()["locked_until"] is not None

    # Correct PIN is still rejected while locked
    while_locked = client.post(
        "/api/payments",
        headers=sender,
        json={
            "source_account_id": sender_wallet["id"],
            "amount_paise": 5_000,
            "qr_payload": receiver_qr,
            "recipient_confirmed": True,
            "pin": "4321",
            "idempotency_key": "correct-while-locked",
        },
    )
    assert while_locked.status_code == 429
    assert client.get(f"/api/accounts/{sender_wallet['id']}", headers=sender).json()["balance_paise"] == 50_000
    assert client.get(f"/api/accounts/{receiver_wallet['id']}", headers=receiver).json()["balance_paise"] == 0

    # Expire lockout and verify payment succeeds atomically + idempotency preserved
    user_row = db_session.scalar(select(models.User).where(models.User.email == "lock.sender@example.com"))
    assert user_row is not None
    user_row.payment_pin_locked_until = datetime.now(timezone.utc) - timedelta(seconds=1)
    db_session.commit()

    valid_payload = {
        "source_account_id": sender_wallet["id"],
        "amount_paise": 5_000,
        "qr_payload": receiver_qr,
        "recipient_confirmed": True,
        "pin": "4321",
        "idempotency_key": "valid-after-unlock",
    }
    ok = client.post("/api/payments", headers=sender, json=valid_payload)
    assert ok.status_code == 201
    retry = client.post("/api/payments", headers=sender, json=valid_payload)
    assert retry.status_code == 201
    assert retry.json()["id"] == ok.json()["id"]
    # Wrong PIN on idempotent retry is still rejected
    wrong_retry = client.post("/api/payments", headers=sender, json={**valid_payload, "pin": "0000"})
    assert wrong_retry.status_code == 403

    assert client.get(f"/api/accounts/{sender_wallet['id']}", headers=sender).json()["balance_paise"] == 45_000
    assert client.get(f"/api/accounts/{receiver_wallet['id']}", headers=receiver).json()["balance_paise"] == 5_000
