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


def test_finai_conversational_intents_context_followup_and_isolation(db_session, monkeypatch):
    from app.models import SavingsGoal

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
        amount_paise=25_000,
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
        category_name="Transit",
    )
    db_session.add(
        Budget(
            user_id=user.id,
            category_name="Food",
            month_key=month_key,
            limit_paise=50_000,
        )
    )
    db_session.add(
        SavingsGoal(
            user_id=user.id,
            name="Laptop Upgrade",
            category="electronics",
            target_paise=200_000,
            current_paise=50_000,
            deadline_label="Within 12 months",
            monthly_pace_paise=25_000,
            icon_symbol="💻",
            status="active",
        )
    )
    db_session.commit()

    # 1. Natural greeting does not dump financial summary or fetch accounts
    greeting = client.post(
        "/api/finai/chat",
        headers=headers,
        json={"message": "Hey, how are you?"},
    )
    assert greeting.status_code == 200
    g_body = greeting.json()
    assert g_body["intent"] == "greeting"
    assert "accounts" not in g_body["grounded_metrics"]
    assert "₹" not in g_body["assistant_message"]["content"]

    # 2. Monthly cashflow query
    cashflow = client.post(
        "/api/finai/chat",
        headers=headers,
        json={"message": "How much did I spend this month?"},
    )
    assert cashflow.status_code == 200
    assert cashflow.json()["intent"] == "cashflow"
    assert cashflow.json()["grounded_metrics"]["cashflow"]["outflow_paise"] == 35_000
    assert "₹350.00" in cashflow.json()["assistant_message"]["content"]

    # 3. Context-aware follow-up ("Where did most of it go?")
    followup = client.post(
        "/api/finai/chat",
        headers=headers,
        json={"message": "Where did most of it go?"},
    )
    assert followup.status_code == 200
    f_body = followup.json()
    assert f_body["intent"] == "category_spending"
    assert "Food" in f_body["assistant_message"]["content"]
    assert "₹250.00" in f_body["assistant_message"]["content"]

    # 4. Account balance query
    balance = client.post(
        "/api/finai/chat",
        headers=headers,
        json={"message": "What is my account balance?"},
    )
    assert balance.status_code == 200
    assert balance.json()["intent"] == "balance"
    assert balance.json()["grounded_metrics"]["total_liquid_paise"] == 65_000
    assert "₹650.00" in balance.json()["assistant_message"]["content"]

    # 5. Budget analysis
    budget = client.post(
        "/api/finai/chat",
        headers=headers,
        json={"message": "How are my budgets looking?"},
    )
    assert budget.status_code == 200
    assert budget.json()["intent"] == "budget"
    assert "Food" in budget.json()["assistant_message"]["content"]
    assert "₹500.00" in budget.json()["assistant_message"]["content"]

    # 6. Savings goal recommendation
    goals = client.post(
        "/api/finai/chat",
        headers=headers,
        json={"message": "Am I on track for my savings goals?"},
    )
    assert goals.status_code == 200
    assert goals.json()["intent"] == "goals"
    assert goals.json()["grounded_metrics"]["goals"][0]["name"] == "Laptop Upgrade"
    assert "On-Track" in goals.json()["assistant_message"]["content"]

    # 7. User data isolation: second user sees empty data & empty FinAI history
    other_reg = client.post(
        "/api/auth/register",
        json={
            "email": "isolated.other@example.com",
            "display_name": "Other User",
            "phone": "+919876543299",
            "password": "a-long-test-password",
        },
    )
    assert other_reg.status_code == 201
    other_headers = {"Authorization": f"Bearer {other_reg.json()['access_token']}"}
    assert client.get("/api/finai/history", headers=other_headers).json() == []
    other_bal = client.post(
        "/api/finai/chat",
        headers=other_headers,
        json={"message": "What is my balance?"},
    )
    assert other_bal.status_code == 200
    assert other_bal.json()["grounded_metrics"]["total_liquid_paise"] == 0
    assert "Laptop Upgrade" not in other_bal.json()["assistant_message"]["content"]


def test_finai_groq_primary_gemini_fallback_and_rate_limit_timeout(db_session, monkeypatch):
    client, user, account, headers = _client_and_user(db_session, monkeypatch)
    now = datetime.now(timezone.utc)
    _add_posted_transaction(
        db_session,
        user_id=user.id,
        account_id=account.id,
        amount_paise=80_000,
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

    monkeypatch.setenv("FINAI_DISABLE_REMOTE_LLM", "0")
    monkeypatch.setenv("FINAI_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "test-groq-key")
    monkeypatch.setenv("GROQ_MODEL", "openai/gpt-oss-120b")
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.8-flash")
    monkeypatch.setattr(finai, "_GROQ_RATE_LIMIT_UNTIL", 0.0)

    seen_urls: list[str] = []
    groq_mode = {"mode": "ok"}

    class MockHttpResponse:
        def __init__(self, body_dict: dict):
            self._raw = json.dumps(body_dict).encode("utf-8")
            self.headers = {}

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def read(self):
            return self._raw

    def mock_urlopen(request, timeout):
        seen_urls.append(request.full_url)
        if "api.groq.com" in request.full_url:
            payload = json.loads(request.data)
            assert payload["model"] == "openai/gpt-oss-120b"
            assert payload["reasoning_effort"] == "low"
            if groq_mode["mode"] == "both_down":
                raise HTTPError(request.full_url, 503, "Groq down", {}, io.BytesIO(b""))
            if groq_mode["mode"] == "429":
                raise HTTPError(request.full_url, 429, "Rate limit", {"Retry-After": "30"}, io.BytesIO(b""))
            if groq_mode["mode"] == "timeout":
                raise TimeoutError("timed out")
            if groq_mode["mode"] == "fabricated":
                if "tools" in payload:
                    return MockHttpResponse({
                        "model": "openai/gpt-oss-120b",
                        "choices": [{"message": {"content": None, "tool_calls": []}}],
                        "usage": {"prompt_tokens": 50, "completion_tokens": 10, "total_tokens": 60},
                    })
                return MockHttpResponse({
                    "model": "openai/gpt-oss-120b",
                    "choices": [{"message": {"content": json.dumps({
                        "headline": "You spent ₹99,999 this month.",
                        "explanation": "Fabricated number.",
                        "action_steps": ["Check ledger."],
                        "cited_metrics": [{"field": "fake", "value": 99999}],
                    })}}],
                    "usage": {"prompt_tokens": 60, "completion_tokens": 20, "total_tokens": 80},
                })
            if "tools" in payload:
                return MockHttpResponse({
                    "model": "openai/gpt-oss-120b",
                    "choices": [{"message": {"content": None, "tool_calls": [{
                        "id": "call_1",
                        "type": "function",
                        "function": {"name": "get_monthly_cashflow", "arguments": "{\"month_offset\": 0}"},
                    }]}}],
                    "usage": {"prompt_tokens": 80, "completion_tokens": 15, "total_tokens": 95},
                })
            if payload.get("response_format") == {"type": "json_object"}:
                return MockHttpResponse({
                    "model": "openai/gpt-oss-120b",
                    "choices": [{"message": {"content": json.dumps({
                        "headline": "You spent ₹200.00 this month against ₹800.00 in inflows.",
                        "explanation": "Your net savings are ₹600.00.",
                        "action_steps": ["Keep tracking Food spending."],
                        "cited_metrics": [
                            {"field": "outflow_paise", "value": 20000},
                            {"field": "inflow_paise", "value": 80000},
                            {"field": "net_savings_paise", "value": 60000},
                        ],
                    })}}],
                    "usage": {"prompt_tokens": 120, "completion_tokens": 45, "total_tokens": 165},
                })
            return MockHttpResponse({
                "model": "openai/gpt-oss-120b",
                "choices": [{"message": {"content": "Hey there! How can I help with your finances today?"}}],
                "usage": {"prompt_tokens": 40, "completion_tokens": 12, "total_tokens": 52},
            })

        # Gemini secondary mock
        if groq_mode["mode"] == "both_down":
            raise HTTPError(request.full_url, 503, "Unavailable", {}, io.BytesIO(b""))
        payload = json.loads(request.data)
        if "tools" in payload:
            return MockHttpResponse({"candidates": [{"content": {"parts": []}}]})
        return MockHttpResponse({
            "candidates": [{"content": {"parts": [{"text": json.dumps({
                "headline": "Your current liquid balance is ₹600.00.",
                "explanation": "Backed by your FinSight wallet.",
                "action_steps": ["Keep your reserve steady."],
                "cited_metrics": [{"field": "total_liquid_paise", "value": 60000}],
            })}]}}],
            "usageMetadata": {"promptTokenCount": 90, "candidatesTokenCount": 30, "totalTokenCount": 120},
        })

    monkeypatch.setattr(finai.urllib.request, "urlopen", mock_urlopen)

    # A. Single-pass greeting on Groq (1 HTTP call only)
    seen_urls.clear()
    greet = client.post("/api/finai/chat", headers=headers, json={"message": "Hey, how are you?"})
    assert greet.status_code == 200
    assert len(seen_urls) == 1
    assert "api.groq.com" in seen_urls[0]
    assert greet.json()["grounded_metrics"]["provider_used"] == "groq"
    assert greet.json()["grounded_metrics"]["token_usage"]["total_tokens"] == 52

    # B. Two-pass Groq financial query with tool selection and numeric audit
    seen_urls.clear()
    cashflow = client.post("/api/finai/chat", headers=headers, json={"message": "How much did I spend this month?"})
    assert cashflow.status_code == 200
    c_body = cashflow.json()
    assert c_body["grounded_metrics"]["provider_used"] == "groq"
    assert c_body["grounded_metrics"]["synthesis_mode"] == "groq_grounded"
    assert c_body["grounded_metrics"]["fallback_used"] is False
    assert c_body["tools_used"] == ["get_monthly_cashflow"]
    assert "₹200.00" in c_body["assistant_message"]["content"]
    assert len(seen_urls) == 2

    # C. Fabricated Groq numbers caught by auditor -> falls back cleanly to Gemini
    groq_mode["mode"] = "fabricated"
    seen_urls.clear()
    aud = client.post("/api/finai/chat", headers=headers, json={"message": "What is my balance?"})
    assert aud.status_code == 200
    a_body = aud.json()
    assert a_body["grounded_metrics"]["provider_used"] == "gemini"
    assert a_body["grounded_metrics"]["synthesis_mode"] == "gemini_grounded"
    assert "groq_audit_failed" in a_body["grounded_metrics"]["fallback_reason"]
    assert "99,999" not in a_body["assistant_message"]["content"]

    # D. Groq timeout falls back to Gemini
    groq_mode["mode"] = "timeout"
    seen_urls.clear()
    tout = client.post("/api/finai/chat", headers=headers, json={"message": "What is my balance?"})
    assert tout.status_code == 200
    assert tout.json()["grounded_metrics"]["provider_used"] == "gemini"
    assert "groq_timeout" in tout.json()["grounded_metrics"]["fallback_reason"]

    # E. Groq HTTP 429 triggers Gemini fallback AND sets cooldown for subsequent requests
    groq_mode["mode"] = "429"
    seen_urls.clear()
    rl = client.post("/api/finai/chat", headers=headers, json={"message": "What is my balance?"})
    assert rl.status_code == 200
    assert rl.json()["grounded_metrics"]["provider_used"] == "gemini"
    assert "groq_http_429" in rl.json()["grounded_metrics"]["fallback_reason"]
    assert any("api.groq.com" in u for u in seen_urls)

    # Next request skips Groq during cooldown without hitting api.groq.com
    seen_urls.clear()
    cd = client.post("/api/finai/chat", headers=headers, json={"message": "What is my balance?"})
    assert cd.status_code == 200
    assert cd.json()["grounded_metrics"]["provider_used"] == "gemini"
    assert not any("api.groq.com" in u for u in seen_urls)
    assert "groq_rate_limit_cooldown" in cd.json()["grounded_metrics"]["fallback_reason"]

    # F. Both providers down -> deterministic fallback
    groq_mode["mode"] = "both_down"
    monkeypatch.setattr(finai, "_GROQ_RATE_LIMIT_UNTIL", 0.0)
    both = client.post("/api/finai/chat", headers=headers, json={"message": "What is my balance?"})
    assert both.status_code == 200
    b_body = both.json()
    assert b_body["grounded_metrics"]["provider_used"] == "deterministic"
    assert b_body["grounded_metrics"]["synthesis_mode"] == "deterministic_fallback"
    assert b_body["grounded_metrics"]["fallback_used"] is True
    assert "₹600.00" in b_body["assistant_message"]["content"]
    monkeypatch.setattr(finai, "_GROQ_RATE_LIMIT_UNTIL", 0.0)
