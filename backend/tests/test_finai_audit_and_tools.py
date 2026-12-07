import io
import json
import urllib.error


import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import finai
import benchmarks.paper_benchmark as paper_benchmark
from benchmarks.paper_benchmark import (
    _force_table3_queries,
    _gemini_compatible_function_declarations,
    numeric_consistency,
)
from test_transactions import db_session, migrated_test_database  # noqa: F401

TEST_JWT_SECRET = "test-only-jwt-secret-that-is-at-least-thirty-two-characters"


def test_pii_redaction():
    text = (
        "Email jane.doe@example.com, call +91 98765 43210 or 9876543210, "
        "UPI jane@okbank, account 1234567890123456, "
        "PAN ABCDE1234F, Aadhaar 1234 5678 9012"
    )
    redacted = finai.redact_pii_text(text)
    assert "jane.doe@example.com" not in redacted
    assert "9876543210" not in redacted
    assert "jane@okbank" not in redacted
    assert "1234567890123456" not in redacted
    assert "[REDACTED_" in redacted


def test_tool_payload_sanitization():
    payload = {
        "name": "Jane",
        "email": "jane@example.com",
        "upi_vpa": "jane@okbank",
        "phone_e164": "+919876543210",
        "balance_paise": 100000,
        "account_snapshot": [{"masked_number": "1234", "balance_paise": 100000}],
    }
    sanitized = finai.sanitize_tool_payload(payload)
    assert "name" not in sanitized
    assert "email" not in sanitized
    assert "upi_vpa" not in sanitized
    assert "phone_e164" not in sanitized
    assert sanitized["balance_paise"] == 100000


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("₹42,000", 42000.0),
        ("15k", 15000.0),
        ("1.5 lakh", 150000.0),
        ("24%", 24.0),
    ],
)
def test_numeric_normalization(text, expected):
    assert expected in finai.extract_normalized_numbers(text)


def test_percentage_normalization_and_auditor_rejections():
    assert 0.24 in finai.extract_normalized_numbers("24%")
    mismatch = finai.audit_numeric_response(
        "The fabricated amount is ₹99,999.",
        {"risk": 0.24, "shortfall_paise": 2400},
        set(),
    )
    assert mismatch


def test_prompt_allowlist_exempts_explicit_query_numbers():
    allowlist = finai._prompt_origin_allowlist("Can I afford Rs. 15,000 for 6 months?")
    assert 15000.0 in allowlist
    assert 6.0 in allowlist
    mismatch = finai.audit_numeric_response(
        "A ₹15,000 purchase is affordable over 6 months.",
        {"total_liquid_paise": 100000},
        allowlist,
    )
    assert mismatch == []


def test_benchmark_numeric_consistency_checks_currency_ratio_and_prompt_values():
    assert numeric_consistency(
        "Your balance is ₹1,250.",
        "",
        {"balance_paise": 125000},
    ) == (True, 100.0)
    assert numeric_consistency(
        "Your savings rate is 0.0025.",
        "",
        {"savings_ratio": 0.25},
    ) == (True, 100.0)
    assert numeric_consistency(
        "The plan lasts 6 months.",
        "Can I cover six? Actually, over 6 months?",
        {},
    ) == (True, 100.0)


@pytest.mark.parametrize("response", ["", "No numeric claims here."])
def test_benchmark_numeric_consistency_scores_empty_claims_zero(response):
    assert numeric_consistency(response, "", {"balance_paise": 125000}) == (False, 0.0)


def test_benchmark_normalizes_nullable_tool_parameter_types():
    declarations = [{
        "parameters": {
            "properties": {
                "target_goal": {"type": ["string", "null"]},
                "horizon_months": {"type": "integer"},
            },
        },
    }]
    assert _gemini_compatible_function_declarations(declarations) == [{
        "parameters": {
            "properties": {
                "target_goal": {"type": "string", "nullable": True},
                "horizon_months": {"type": "integer"},
            },
        },
    }]


def test_production_function_declarations_use_gemini_nullable_strings():
    nullable_parameters = [
        declaration["parameters"]["properties"]["target_goal"]
        for declaration in finai.GEMINI_FUNCTION_DECLARATIONS
        if "target_goal" in declaration["parameters"]["properties"]
    ]
    assert nullable_parameters
    assert all(
        parameter == {"type": "STRING", "nullable": True}
        for parameter in nullable_parameters
    )


def test_force_table3_selects_three_queries_per_intent_and_each_risk_tier():
    intents = (
        "ledger_aggregation",
        "budget_variance",
        "goal_shortfall_risk",
        "shock_stress_test_recourse",
    )
    queries = []
    for intent in intents:
        for index in range(6):
            queries.append({
                "intent": intent,
                "risk_tier": (
                    ("On-Track", "Moderate", "Critical")[index % 3]
                    if intent == "goal_shortfall_risk"
                    else None
                ),
                "index": index,
            })

    selected = _force_table3_queries(queries)

    assert len(selected) == 12
    assert all(
        sum(item["intent"] == intent for item in selected) == 3
        for intent in intents
    )
    assert {
        item["risk_tier"]
        for item in selected
        if item["intent"] == "goal_shortfall_risk"
    } == {"On-Track", "Moderate", "Critical"}


def test_gemini_live_request_retries_transient_http_errors(monkeypatch):
    calls = []
    sleeps = []

    class SuccessfulResponse:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def read(self):
            return b'{"result":"ok"}'

    def fake_urlopen(_request, timeout):
        calls.append(timeout)
        if len(calls) == 1:
            raise urllib.error.HTTPError("https://example.test", 429, "limited", {}, io.BytesIO())
        if len(calls) == 2:
            raise urllib.error.HTTPError("https://example.test", 503, "unavailable", {}, io.BytesIO())
        return SuccessfulResponse()

    class FixedJitter:
        @staticmethod
        def uniform(_lower, _upper):
            return 0

    monkeypatch.setattr(paper_benchmark.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(paper_benchmark.time, "sleep", sleeps.append)
    monkeypatch.setattr(paper_benchmark.random, "Random", lambda *_: FixedJitter())
    monkeypatch.setattr(paper_benchmark, "_GEMINI_REQUEST_PACING_SECONDS", 0.0)
    monkeypatch.setattr(paper_benchmark, "_GEMINI_LAST_REQUEST_STARTED", 0.0)

    result = paper_benchmark._gemini_live_request("not-a-real-key", "test-model", "test", 0)

    assert result == {"result": "ok"}
    assert calls == [12, 12, 12]
    assert [delay for delay in sleeps if delay > 1] == [6, 15]


def test_two_pass_retry_succeeds_on_second_attempt(monkeypatch):
    calls = 0

    def mock_request(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            return {"candidates": [{"content": {"parts": []}}]}
        if calls == 2:
            return {"candidates": [{"content": {"parts": [{"text": "Fabricated ₹99,999."}]}}]}
        return {"candidates": [{"content": {"parts": [{"text": "Cashflow is ₹1,000."}]}}]}

    monkeypatch.setattr(finai, "_gemini_request", mock_request)
    result = finai._two_pass_gemini_orchestration(
        db=None,
        user_id="test-user",
        scrubbed_query="How is cashflow?",
        original_query="How is cashflow?",
        legacy_metrics={"total_liquid_paise": 100000},
        verified_payload={
            "legacy_metrics": {"total_liquid_paise": 100000},
            "cashflow": {"net_savings_paise": 1000},
        },
        model="gemini-test",
        api_key="test",
    )
    assert result["audited"] is True
    assert result["text"] == "Cashflow is ₹1,000."
    assert result["audit_retries"] == 1


def test_two_pass_fallback_after_two_retries(monkeypatch):
    calls = 0

    def mock_request(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            return {"candidates": [{"content": {"parts": []}}]}
        return {
            "candidates": [{
                "content": {"parts": [{"text": "A fabricated ₹99,999 appears."}]}
            }]
        }

    monkeypatch.setattr(finai, "_gemini_request", mock_request)
    result = finai._two_pass_gemini_orchestration(
        db=None,
        user_id="test-user",
        scrubbed_query="How is cashflow?",
        original_query="How is cashflow?",
        legacy_metrics={"total_liquid_paise": 100000},
        verified_payload={"legacy_metrics": {"total_liquid_paise": 100000}},
        model="gemini-test",
        api_key="test",
    )
    assert result["audited"] is False
    assert result["text"] is None
    assert result["audit_retries"] == 2


def test_tier3_tools_execute(db_session):
    user = finai.models.User(
        email="tier3.tools@example.com",
        display_name="Tier3",
        phone_e164="+919876543299",
        is_active=True,
    )
    db_session.add(user)
    db_session.commit()

    cashflow = finai._execute_tier3_tool(
        db_session, user.id, "get_cashflow_summary", {"horizon_months": 6}
    )
    assert "forecast" in cashflow

    goals = finai._execute_tier3_tool(
        db_session, user.id, "evaluate_goal_risk", {"horizon_months": 6}
    )
    assert "goal_allocation" in goals

    stress = finai._execute_tier3_tool(
        db_session,
        user.id,
        "run_stress_simulation",
        {"delta_inc": 0.1, "delta_exp": 0.2, "delta_shock": 15000.0, "horizon": 6},
    )
    assert stress["delta_shock_paise"] == 1500000
    assert stress["delta_shock_inr"] == 15000.0

    recourse = finai._execute_tier3_tool(
        db_session,
        user.id,
        "compute_recourse_plan",
        {"delta_inc": 0.1, "delta_exp": 0.2, "delta_shock": 15000.0},
    )
    assert "infeasible_via_cuts" in recourse


def test_tier3_forecast_and_stress_endpoints(db_session, monkeypatch):
    monkeypatch.setenv("JWT_SECRET", TEST_JWT_SECRET)
    client = TestClient(app)
    registered = client.post(
        "/api/auth/register",
        json={
            "email": "tier3.endpoints@example.com",
            "display_name": "Tier3 Endpoints",
            "phone": "+919876543298",
            "password": "a-long-test-password",
        },
    )
    assert registered.status_code == 201
    headers = {"Authorization": f"Bearer {registered.json()['access_token']}"}

    forecast = client.get("/api/insights/forecast?horizon=6", headers=headers)
    assert forecast.status_code == 200
    forecast_body = forecast.json()
    assert forecast_body["horizon_months"] == 6
    assert len(forecast_body["monthly_projections"]) == 6
    assert "initial_unencumbered_liquid_reserves_paise" in forecast_body
    assert "goal_risk_indices" in forecast_body

    stress = client.post(
        "/api/insights/stress-test",
        headers=headers,
        json={
            "delta_inc": 0.1,
            "delta_exp": 0.2,
            "delta_shock_paise": 1500000,
            "horizon_months": 6,
        },
    )
    assert stress.status_code == 200
    stress_body = stress.json()
    assert stress_body["liquid_before_paise"] >= 0
    assert stress_body["liquid_after_shock_paise"] == stress_body["liquid_before_paise"] - 1500000
    assert "recourse_plan" in stress_body
    assert "infeasible_via_cuts" in stress_body


def test_free_tier_fallback_model_list_and_429_503_fallback(monkeypatch):
    assert finai.FREE_TIER_MODELS == [
        "gemini-3.8-flash",
        "gemini-3.5-flash",
        "gemini-3.5-flash-lite",
        "gemini-3.1-flash-lite",
        "gemma-4-26b-a4b-it",
    ]
    requested_urls = []

    class MockResponse:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def read(self):
            return b'{"candidates":[{"content":{"parts":[{"text":"Fallback succeeded."}]}}]}'

    def fake_urlopen(request, timeout=15):
        url = request.full_url
        requested_urls.append(url)
        if "/models/gemini-3.8-flash:" in url:
            raise urllib.error.HTTPError(url, 429, "Too Many Requests", {}, io.BytesIO())
        if "/models/gemini-3.5-flash:" in url:
            raise urllib.error.HTTPError(url, 503, "Service Unavailable", {}, io.BytesIO())
        return MockResponse()

    monkeypatch.setattr(finai.urllib.request, "urlopen", fake_urlopen)
    result = finai._gemini_request(
        api_key="test-key",
        model="gemini-3.8-flash",
        system_instruction="system instruction",
        contents=[{"role": "user", "parts": [{"text": "Hello"}]}],
        temperature=0.0,
    )
    assert result is not None
    assert result["_model_used"] == "gemini-3.5-flash-lite"
    assert len(requested_urls) == 3
    assert "gemini-3.8-flash" in requested_urls[0]
    assert "gemini-3.5-flash" in requested_urls[1]
    assert "gemini-3.5-flash-lite" in requested_urls[2]


def test_free_tier_fallback_exhaustion_returns_none(monkeypatch):
    def fake_urlopen(request, timeout=15):
        raise urllib.error.HTTPError(request.full_url, 429, "Rate limited", {}, io.BytesIO())

    monkeypatch.setattr(finai.urllib.request, "urlopen", fake_urlopen)
    result = finai._gemini_request(
        api_key="test-key",
        model="gemini-3.8-flash",
        system_instruction="system",
        contents=[{"role": "user", "parts": [{"text": "Hello"}]}],
        temperature=0.0,
    )
    assert result is None


def test_structured_schema_audited_synthesis_success():
    payload = {
        "total_liquid_paise": 1000000,
        "cashflow": {
            "net_savings_paise": 500000,
            "savings_rate_pct": 25.0,
        },
    }
    structured_json = {
        "headline": "You have ₹10,000 in liquid reserves and saved ₹5,000 this month.",
        "explanation": "Your savings rate is 25%, maintaining healthy surplus.",
        "action_steps": [
            "1. Continue saving at the current pace.",
            "2. Keep a ₹10,000 emergency buffer.",
        ],
        "cited_metrics": [
            {"field": "total_liquid_paise", "value": 10000},
            {"field": "net_savings_paise", "value": 5000},
            {"field": "savings_rate_pct", "value": 25.0},
        ],
    }
    mismatch = finai.audit_numeric_response(structured_json, payload, set())
    assert mismatch == []

    markdown = finai.render_structured_response_to_markdown(structured_json)
    assert "**You have ₹10,000 in liquid reserves and saved ₹5,000 this month.**" in markdown
    assert "Your savings rate is 25%, maintaining healthy surplus." in markdown
    assert "* Continue saving at the current pace." in markdown
    assert "* Keep a ₹10,000 emergency buffer." in markdown
    assert "1." not in markdown


def test_structured_schema_audited_synthesis_catches_unverified_metrics():
    payload = {
        "total_liquid_paise": 1000000,
        "cashflow": {
            "net_savings_paise": 500000,
        },
    }
    # Unverified metric in cited_metrics
    invalid_metric_json = {
        "headline": "You have ₹10,000 in liquid reserves.",
        "explanation": "Your finances are steady.",
        "action_steps": ["Review your expenses."],
        "cited_metrics": [
            {"field": "fake_metric", "value": 99999},
        ],
    }
    mismatches = finai.audit_numeric_response(invalid_metric_json, payload, set())
    assert 99999.0 in mismatches

    # Unverified number in action_steps
    hallucinated_step_json = {
        "headline": "You have ₹10,000 in liquid reserves.",
        "explanation": "Your finances are steady.",
        "action_steps": ["Invest ₹88,888 into high risk stocks."],
        "cited_metrics": [
            {"field": "total_liquid_paise", "value": 10000},
        ],
    }
    mismatches2 = finai.audit_numeric_response(hallucinated_step_json, payload, set())
    assert 88888.0 in mismatches2


def test_two_pass_gemini_orchestration_with_structured_output(monkeypatch):
    structured_json = {
        "headline": "You have ₹10,000 in liquid funds.",
        "explanation": "Your monthly position is sound.",
        "action_steps": ["Maintain current reserve."],
        "cited_metrics": [{"field": "total_liquid_paise", "value": 10000}],
    }

    calls = 0

    def mock_request(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            return {"candidates": [{"content": {"parts": []}}]}
        return {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {"text": json.dumps(structured_json)}
                        ]
                    }
                }
            ]
        }

    monkeypatch.setattr(finai, "_gemini_request", mock_request)
    result = finai._two_pass_gemini_orchestration(
        db=None,
        user_id="test-user",
        scrubbed_query="How are my liquid funds?",
        original_query="How are my liquid funds?",
        legacy_metrics={"total_liquid_paise": 1000000},
        verified_payload={"legacy_metrics": {"total_liquid_paise": 1000000}},
        model="gemini-3.8-flash",
        api_key="test",
    )
    assert result["audited"] is True
    assert "**You have ₹10,000 in liquid funds.**" in result["text"]
    assert "* Maintain current reserve." in result["text"]
    assert result["structured_response"] == structured_json


def test_multi_turn_contents_building_and_pii_redaction():
    msg1 = finai.models.FinAIChatMessage(
        user_id="user1",
        role="user",
        content="My phone is +919876543210 and I want to save ₹5,000.",
    )
    msg2 = finai.models.FinAIChatMessage(
        user_id="user1",
        role="assistant",
        content="I can help you save ₹5,000 safely.",
    )
    history = [msg1, msg2]
    contents = finai.build_multi_turn_contents(history, "Can I afford it?")

    assert len(contents) == 3
    assert contents[0]["role"] == "user"
    assert "+919876543210" not in contents[0]["parts"][0]["text"]
    assert "[REDACTED_PHONE]" in contents[0]["parts"][0]["text"]
    assert contents[1]["role"] == "model"
    assert contents[1]["parts"][0]["text"] == "I can help you save ₹5,000 safely."
    assert contents[2]["role"] == "user"
    assert contents[2]["parts"][0]["text"] == "Can I afford it?"


def test_multi_turn_history_in_two_pass_orchestration(db_session, monkeypatch):
    user = finai.models.User(
        email="multiturn.test@example.com",
        display_name="MultiTurn User",
        phone_e164="+919876543211",
        is_active=True,
    )
    db_session.add(user)
    db_session.commit()

    for i in range(8):
        msg = finai.models.FinAIChatMessage(
            user_id=str(user.id),
            role="user" if i % 2 == 0 else "assistant",
            content=f"Message {i}",
            intent="cashflow",
        )
        db_session.add(msg)
    db_session.commit()

    loaded_history = finai.load_recent_conversation_history(db_session, user.id, limit=6)
    assert len(loaded_history) == 6

    captured_contents = []

    def mock_request(api_key, model, system_instruction, contents, *args, **kwargs):
        captured_contents.append(contents)
        return {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {
                                "text": json.dumps({
                                    "headline": "Follow-up answered.",
                                    "explanation": "Context was retained.",
                                    "action_steps": ["Proceed."],
                                    "cited_metrics": [],
                                })
                            }
                        ]
                    }
                }
            ]
        }

    monkeypatch.setattr(finai, "_gemini_request", mock_request)
    result = finai._two_pass_gemini_orchestration(
        db=db_session,
        user_id=user.id,
        scrubbed_query="What about my next goal?",
        original_query="What about my next goal?",
        legacy_metrics={"total_liquid_paise": 100000},
        verified_payload={"legacy_metrics": {"total_liquid_paise": 100000}},
        model="gemini-3.8-flash",
        api_key="test-key",
    )

    assert result["audited"] is True
    assert len(captured_contents) >= 1
    first_pass_contents = captured_contents[0]
    assert len(first_pass_contents) > 1
    assert any("Message" in part["text"] for turn in first_pass_contents for part in turn["parts"])


def test_app_api_routes_finai_import_and_helpers():
    from app.api.routes import finai as finai_routes

    assert hasattr(finai_routes, "router")
    assert hasattr(finai_routes, "FinAIChatRequest")
    assert hasattr(finai_routes, "load_recent_conversation_history")
    assert hasattr(finai_routes, "get_finai_history")
    assert hasattr(finai_routes, "finai_chat")
    assert hasattr(finai_routes, "delete_finai_history")


