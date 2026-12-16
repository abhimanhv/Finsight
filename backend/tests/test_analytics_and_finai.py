import io
import json
import os
from datetime import datetime, timezone
from urllib.error import HTTPError

from fastapi.testclient import TestClient
from sqlalchemy import select

os.environ["FINAI_DISABLE_REMOTE_LLM"] = "1"

from app.main import app
from app.models import (
    Account,
    AccountType,
    Budget,
    Category,
    LedgerDirection,
    LedgerEntry,
    Transaction,
    TransactionStatus,
    TransactionType,
    User,
)
from app.services.analytics import auto_categorize_text
from app.services import finai
from test_transactions import db_session, migrated_test_database  # noqa: F401


TEST_JWT_SECRET = "test-only-jwt-secret-that-is-at-least-thirty-two-characters"


def _client_and_user(db_session, monkeypatch):
    monkeypatch.setenv("JWT_SECRET", TEST_JWT_SECRET)
    client = TestClient(app)
    response = client.post(
        "/api/auth/register",
        json={
            "email": "analytics@example.com",
            "display_name": "Analytics User",
            "phone": "+919876543210",
            "password": "a-long-test-password",
        },
    )
    assert response.status_code == 201
    body = response.json()
    user = db_session.get(User, body["user"]["id"])
    account = db_session.scalar(
        select(Account).where(
            Account.user_id == user.id,
            Account.account_type == AccountType.WALLET,
        )
    )
    return client, user, account, {"Authorization": f"Bearer {body['access_token']}"}


def _month_offset(offset: int) -> datetime:
    now = datetime.now(timezone.utc)
    month_index = now.year * 12 + now.month - 1 + offset
    return datetime(month_index // 12, month_index % 12 + 1, 15, 12, tzinfo=timezone.utc)


def _add_category(db_session, user_id: str, name: str) -> Category:
    category = db_session.scalar(
        select(Category).where(Category.user_id == user_id, Category.name == name)
    )
    if category is None:
        category = Category(user_id=user_id, name=name, kind="expense", is_system=True)
        db_session.add(category)
        db_session.flush()
    return category


def _add_posted_transaction(
    db_session,
    *,
    user_id: str,
    account_id: str,
    amount_paise: int,
    transaction_type: TransactionType,
    transacted_at: datetime,
    category_name: str | None = None,
) -> Transaction:
    is_credit = transaction_type in {TransactionType.DEPOSIT, TransactionType.REFUND}
    category = _add_category(db_session, user_id, category_name) if category_name else None
    transaction = Transaction(
        user_id=user_id,
        transaction_type=transaction_type,
        status=TransactionStatus.POSTED,
        amount_paise=amount_paise,
        source_account_id=None if is_credit else account_id,
        destination_account_id=account_id if is_credit else None,
        category_id=category.id if category else None,
        note=category_name,
        counterparty_name=category_name,
        transacted_at=transacted_at,
    )
    db_session.add(transaction)
    db_session.flush()
    db_session.add(
        LedgerEntry(
            transaction_id=transaction.id,
            account_id=account_id,
            direction=LedgerDirection.CREDIT if is_credit else LedgerDirection.DEBIT,
            amount_paise=amount_paise,
        )
    )
    db_session.commit()
    db_session.refresh(transaction)
    return transaction


def test_auto_categorize_text_is_deterministic():
    assert auto_categorize_text("Swiggy dinner") == ("Food", 0.9)
    assert auto_categorize_text("unmatched merchant") == ("Shopping", 0.45)


def test_overview_returns_exact_cashflow_category_shares_and_health_score(db_session, monkeypatch):
    client, user, account, headers = _client_and_user(db_session, monkeypatch)
    now = datetime.now(timezone.utc)
    month_key = now.strftime("%Y-%m")
    _add_posted_transaction(
        db_session,
        user_id=user.id,
        account_id=account.id,
        amount_paise=100_000,
        transaction_type=TransactionType.DEPOSIT,
        transacted_at=now,
    )
    _add_posted_transaction(
        db_session,
        user_id=user.id,
        account_id=account.id,
        amount_paise=20_000,
        transaction_type=TransactionType.UPI_PAYMENT,
        transacted_at=now,
        category_name="Food",
    )
    _add_posted_transaction(
        db_session,
        user_id=user.id,
        account_id=account.id,
        amount_paise=10_000,
        transaction_type=TransactionType.UPI_PAYMENT,
        transacted_at=now,
        category_name="Housing",
    )

    response = client.get(f"/api/insights/overview?month={month_key}", headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert body["cashflow"] == {
        "month_key": month_key,
        "inflow_paise": 100_000,
        "outflow_paise": 30_000,
        "net_savings_paise": 70_000,
        "savings_rate_pct": 70.0,
        "transaction_count": 3,
        "category_breakdown": [
            {"category": "Food", "amount_paise": 20_000, "share_pct": 66.67},
            {"category": "Housing", "amount_paise": 10_000, "share_pct": 33.33},
        ],
    }
    assert body["category_breakdown"] == body["cashflow"]["category_breakdown"]
    assert body["health_score"]["total_score"] == 88
    assert body["health_score"]["grade"] == "Excellent"
    assert body["health_score"]["breakdown"]["savings_rate_score"]["score"] == 35
    assert body["health_score"]["breakdown"]["budget_adherence_score"]["score"] == 22
    assert body["health_score"]["breakdown"]["liquidity_runway_score"]["score"] == 16
    assert body["health_score"]["breakdown"]["spending_stability_score"]["score"] == 15


def test_anomaly_detection_flags_large_debit_outlier(db_session, monkeypatch):
    client, user, account, headers = _client_and_user(db_session, monkeypatch)
    for amount in [1_000] * 5 + [100_000]:
        _add_posted_transaction(
            db_session,
            user_id=user.id,
            account_id=account.id,
            amount_paise=amount,
            transaction_type=TransactionType.UPI_PAYMENT,
            transacted_at=datetime.now(timezone.utc),
            category_name="Food",
        )

    body = client.get("/api/insights/overview", headers=headers).json()
    assert body["anomalies"]["status"] == "ok"
    assert len(body["anomalies"]["anomalies"]) == 1
    anomaly = body["anomalies"]["anomalies"][0]
    assert anomaly["amount_paise"] == 100_000
    assert anomaly["baseline_median_paise"] == 1_000
    assert anomaly["z_score"] is None
    assert "IQR upper fence" in anomaly["reason"]


def test_forecast_uses_three_month_weighted_moving_average_and_trend(db_session, monkeypatch):
    client, user, account, headers = _client_and_user(db_session, monkeypatch)
    for offset, amount in [(-2, 10_000), (-1, 20_000), (0, 30_000)]:
        _add_posted_transaction(
            db_session,
            user_id=user.id,
            account_id=account.id,
            amount_paise=amount,
            transaction_type=TransactionType.UPI_PAYMENT,
            transacted_at=_month_offset(offset),
            category_name="Food",
        )

    body = client.get("/api/insights/overview", headers=headers).json()
    assert body["forecast"]["status"] == "ok"
    assert body["forecast"]["predicted_outflow_paise"] == 33_333
    assert body["forecast"]["trend_direction"] == "increasing"
    assert body["forecast"]["method"] == "weighted_moving_average_trend"
    assert body["forecast"]["low_estimate_paise"] <= 33_333 <= body["forecast"]["high_estimate_paise"]


def test_purchase_simulation_reports_budget_breach_and_liquid_balance(db_session, monkeypatch):
    client, user, account, headers = _client_and_user(db_session, monkeypatch)
    now = datetime.now(timezone.utc)
    month_key = now.strftime("%Y-%m")
    _add_posted_transaction(
        db_session,
        user_id=user.id,
        account_id=account.id,
        amount_paise=10_000,
        transaction_type=TransactionType.DEPOSIT,
        transacted_at=now,
    )
    _add_posted_transaction(
        db_session,
        user_id=user.id,
        account_id=account.id,
        amount_paise=1_000,
        transaction_type=TransactionType.UPI_PAYMENT,
        transacted_at=now,
        category_name="Food",
    )
    db_session.add(
        Budget(
            user_id=user.id,
            category_name="Food",
            month_key=month_key,
            limit_paise=5_000,
        )
    )
    db_session.commit()

    response = client.post(
        "/api/insights/simulate-purchase",
        headers=headers,
        json={"amount_paise": 4_500, "category_name": "Food", "label": "Lunch"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["current_liquid_paise"] == 9_000
    assert body["post_purchase_liquid_paise"] == 4_500
    assert body["can_afford_from_liquid"] is True
    assert body["budget_impact"]["projected_spend_paise"] == 5_500
    assert body["budget_impact"]["breaches_budget"] is True
    assert body["budget_impact"]["breach_amount_paise"] == 500


def test_finai_chat_is_grounded_and_history_is_user_scoped(db_session, monkeypatch):
    client, user, account, headers = _client_and_user(db_session, monkeypatch)
    now = datetime.now(timezone.utc)
    _add_posted_transaction(
        db_session,
        user_id=user.id,
        account_id=account.id,
        amount_paise=20_000,
        transaction_type=TransactionType.DEPOSIT,
        transacted_at=now,
    )
    _add_posted_transaction(
        db_session,
        user_id=user.id,
        account_id=account.id,
        amount_paise=6_000,
        transaction_type=TransactionType.UPI_PAYMENT,
        transacted_at=now,
        category_name="Food",
    )

    chat_response = client.post(
        "/api/finai/chat",
        headers=headers,
        json={"message": "How much did I spend this month?"},
    )
    assert chat_response.status_code == 200
    body = chat_response.json()
    assert body["intent"] == "cashflow"
    assert body["grounded_metrics"]["cashflow"]["inflow_paise"] == 20_000
    assert body["grounded_metrics"]["cashflow"]["outflow_paise"] == 6_000
    assert body["grounded_metrics"]["cashflow"]["outflow_formatted"] == "₹60.00"
    assert body["grounded_metrics"]["total_liquid_paise"] == 14_000
    assert body["grounded_metrics"]["accounts"][0]["balance_paise"] == 14_000
    assert body["grounded_metrics"]["recorded_transaction_count"] == 2
    assert body["grounded_metrics"]["synthesis_mode"] == "deterministic_fallback"
    assert "₹60.00" in body["assistant_message"]["content"]

    history = client.get("/api/finai/history", headers=headers)
    assert history.status_code == 200
    assert [message["role"] for message in history.json()] == ["user", "assistant"]
    assert history.json()[1]["grounded_metrics"]["cashflow"]["outflow_paise"] == 6_000

    deleted = client.delete("/api/finai/history", headers=headers)
    assert deleted.status_code == 204
    assert client.get("/api/finai/history", headers=headers).json() == []


def test_finai_endpoints_require_authentication():
    client = TestClient(app)
    assert client.get("/api/finai/history").status_code == 401
    assert client.post("/api/finai/chat", json={"message": "overview"}).status_code == 401


def test_finai_chat_explains_purchase_affordability_with_amount(db_session, monkeypatch):
    client, user, account, headers = _client_and_user(db_session, monkeypatch)
    _add_posted_transaction(
        db_session,
        user_id=user.id,
        account_id=account.id,
        amount_paise=100_000,
        transaction_type=TransactionType.DEPOSIT,
        transacted_at=datetime.now(timezone.utc),
    )

    response = client.post(
        "/api/finai/chat",
        headers=headers,
        json={"message": "Can I afford a ₹500 purchase?"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["intent"] == "affordability"
    assert body["grounded_metrics"]["required_amount_provided"] is True
    assert body["grounded_metrics"]["purchase_impact"]["amount_paise"] == 50_000
    assert "₹500.00" in body["assistant_message"]["content"]


def test_finai_gemini_grounded_synthesis_and_fallback(db_session, monkeypatch):
    client, _, _, headers = _client_and_user(db_session, monkeypatch)
    monkeypatch.setenv("FINAI_DISABLE_REMOTE_LLM", "0")
    monkeypatch.setenv("GEMINI_API_KEY", "unit-test-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-test-model")
    calls = 0

    def mock_urlopen(request, timeout):
        nonlocal calls
        calls += 1
        assert timeout == 15
        payload = json.loads(request.data)
        assert payload["generationConfig"]["temperature"] in {0.0, 0.2}
        assert (
            "GROUNDED_LEDGER_CONTEXT" in payload["systemInstruction"]["parts"][0]["text"]
            or "VERIFIED_TIER3_CONTEXT" in payload["systemInstruction"]["parts"][0]["text"]
            or "Choose one or more" in payload["systemInstruction"]["parts"][0]["text"]
        )
        if calls == 1:
            assert [item["role"] for item in payload["contents"]] == ["user"]
            return io.BytesIO(
                json.dumps(
                    {
                        "candidates": [
                            {
                                "content": {
                                    "parts": []
                                }
                            }
                        ]
                    }
                ).encode("utf-8")
            )
        if calls == 2:
            assert [item["role"] for item in payload["contents"]] == ["user"]
            return io.BytesIO(
                json.dumps(
                    {
                        "candidates": [
                            {
                                "content": {
                                    "parts": [
                                        {
                                            "text": "Your account has no recorded transactions yet. "
                                            "Add one when ready, or ask me to test a what-if purchase scenario."
                                        }
                                    ]
                                }
                            }
                        ]
                    }
                ).encode("utf-8")
            )
        raise HTTPError(request.full_url, 503, "service unavailable", {}, io.BytesIO(b""))

    monkeypatch.setattr(finai.urllib.request, "urlopen", mock_urlopen)
    success = client.post(
        "/api/finai/chat",
        headers=headers,
        json={"message": "Can you help me understand my finances?"},
    )
    assert success.status_code == 200
    success_body = success.json()
    assert success_body["grounded_metrics"]["synthesis_mode"] == "gemini_grounded"
    assert "no recorded transactions" in success_body["assistant_message"]["content"]

    fallback = client.post(
        "/api/finai/chat",
        headers=headers,
        json={"message": "How is my cash flow this month?"},
    )
    assert fallback.status_code == 200
    fallback_body = fallback.json()
    assert fallback_body["grounded_metrics"]["synthesis_mode"] == "deterministic_fallback"
    assert "no recorded transactions" in fallback_body["assistant_message"]["content"]
    assert calls == 6


def test_opening_balance_not_treated_as_income_in_cashflow_or_forecast(db_session, monkeypatch):
    from app.services import analytics

    client, user, account, headers = _client_and_user(db_session, monkeypatch)
    now = datetime.now(timezone.utc)
    month_key = now.strftime("%Y-%m")

    # Opening balance sets initial funds without inflating monthly cashflow or recurring income
    opening_tx = Transaction(
        user_id=user.id,
        transaction_type=TransactionType.OPENING_BALANCE,
        status=TransactionStatus.POSTED,
        amount_paise=400_000,
        destination_account_id=account.id,
        description="Opening balance",
        transacted_at=now,
    )
    db_session.add(opening_tx)
    db_session.flush()
    db_session.add(
        LedgerEntry(
            transaction_id=opening_tx.id,
            account_id=account.id,
            direction=LedgerDirection.CREDIT,
            amount_paise=400_000,
        )
    )
    db_session.commit()

    # Regular deposit is recorded income
    _add_posted_transaction(
        db_session,
        user_id=user.id,
        account_id=account.id,
        amount_paise=150_000,
        transaction_type=TransactionType.DEPOSIT,
        transacted_at=now,
    )

    cashflow = analytics.compute_monthly_cashflow(db_session, user.id, month_key)
    assert cashflow["inflow_paise"] == 150_000
    assert cashflow["outflow_paise"] == 0

    forecast = analytics.forecast_multi_horizon_cashflow(db_session, user.id, horizon_months=3)
    assert forecast["projections"][0]["variable_income_paise"] == 150_000
    assert forecast["initial_unencumbered_liquid_reserves_paise"] == 550_000
