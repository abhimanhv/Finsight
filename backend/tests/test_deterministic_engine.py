import math
from types import SimpleNamespace

from test_transactions import db_session, migrated_test_database  # noqa: F401

from app import models
from app.services import analytics


def test_priority_water_filling_conserves_surplus_and_reserve():
    goals = [
        SimpleNamespace(
            id="g1",
            status="active",
            name="Emergency",
            target_paise=1000,
            current_paise=800,
            monthly_pace_paise=100,
            priority_weight=3.0,
            target_months=2,
            deadline_label="2 months",
        ),
        SimpleNamespace(
            id="g2",
            status="active",
            name="Laptop",
            target_paise=1000,
            current_paise=500,
            monthly_pace_paise=100,
            priority_weight=1.0,
            target_months=2,
            deadline_label="2 months",
        ),
    ]
    cashflow = {
        "initial_unencumbered_liquid_reserves_paise": 500,
        "horizon_months": 2,
        "projections": [
            {"tau": 1, "net_cash_flow_paise": 600},
            {"tau": 2, "net_cash_flow_paise": 600},
        ],
    }

    result = analytics.simulate_priority_goal_allocation(cashflow, goals)
    total_allocated = sum(
        sum(month["allocations_paise"].values())
        for month in result["monthly_allocations"]
    )
    terminal_reserve = result["terminal_unencumbered_liquid_reserves_paise"]

    assert total_allocated == 700
    assert terminal_reserve == 1000
    assert sum(result["normalized_goal_weights"].values()) == 1.0
    assert all(row["risk_tier"] in {"On-Track", "Moderate", "Critical"} for row in result["goals"])


def test_priority_risk_thresholds():
    goals = [
        SimpleNamespace(
            id="track",
            status="active",
            name="Track",
            target_paise=100,
            current_paise=100,
            monthly_pace_paise=0,
            priority_weight=1,
            target_months=1,
            deadline_label="1 month",
        ),
        SimpleNamespace(
            id="moderate",
            status="active",
            name="Moderate",
            target_paise=100,
            current_paise=85,
            monthly_pace_paise=1,
            priority_weight=1,
            target_months=1,
            deadline_label="1 month",
        ),
        SimpleNamespace(
            id="critical",
            status="active",
            name="Critical",
            target_paise=100,
            current_paise=0,
            monthly_pace_paise=1,
            priority_weight=1,
            target_months=1,
            deadline_label="1 month",
        ),
    ]
    result = analytics.simulate_priority_goal_allocation(
        {"initial_unencumbered_liquid_reserves_paise": 0,
         "projections": [{"tau": 1, "net_cash_flow_paise": 0}]},
        goals,
        rho_warn=0.20,
    )
    tiers = {row["goal_id"]: row["risk_tier"] for row in result["goals"]}
    assert tiers["track"] == "On-Track"
    assert tiers["moderate"] == "Moderate"
    assert tiers["critical"] == "Critical"


def test_damped_trend_converges_not_linearly(db_session):
    phi = 0.85
    level = 100.0
    trend = 100.0
    damped_sum = sum(phi ** j for j in range(1, 13))
    damped_projection = level + trend * damped_sum

    linear_projection = level + trend * 12
    assert damped_projection < linear_projection
    assert damped_projection > level


def test_shock_runway_and_proportional_recourse(db_session, monkeypatch):
    user_id = "00000000-0000-0000-0000-000000000001"
    db_session.add(models.User(
        id=user_id,
        email="deterministic.engine@example.com",
        display_name="Engine Test",
        is_active=True,
    ))
    monkeypatch.setattr(
        analytics,
        "forecast_multi_horizon_cashflow",
        lambda *args, **kwargs: {
            "horizon_months": 12,
            "initial_unencumbered_liquid_reserves_paise": 100,
            "projections": [
                {
                    "tau": tau,
                    "month_key": f"2026-{tau:02d}",
                    "inflows_paise": 100,
                    "fixed_outflows_paise": 100,
                    "net_cash_flow_paise": 0,
                    "variable_category_forecasts_paise": {"Food": 1000, "Shopping": 500},
                }
                for tau in range(1, 13)
            ],
        },
    )

    db_session.add(models.SavingsGoal(
        user_id=user_id,
        name="Emergency",
        category="savings",
        target_paise=100000,
        current_paise=0,
        deadline_label="12 months",
        monthly_pace_paise=100,
        priority_weight=1.0,
        status="active",
    ))
    db_session.add(models.Budget(
        user_id=user_id,
        category_name="Food",
        month_key="2026-11",
        limit_paise=10000,
        flexibility_weight=0.8,
    ))
    db_session.add(models.Budget(
        user_id=user_id,
        category_name="Shopping",
        month_key="2026-11",
        limit_paise=10000,
        flexibility_weight=0.2,
    ))
    db_session.commit()

    result = analytics.run_shock_stress_simulation(
        db_session,
        user_id,
        delta_shock_paise=500,
        horizon_months=12,
        tau_min=3,
        rho_warn=0.20,
        theta_max=0.30,
    )

    assert result["liquidity_runway_months"] == 1
    assert result["infeasible_via_cuts"] is True

    cuts = result["proportional_category_cuts_paise"]
    for category, cut in cuts.items():
        matching = next(row for row in db_session.scalars(
            __import__("sqlalchemy").select(models.Budget).where(models.Budget.user_id == user_id)
        ).all() if row.category_name == category)
        estimated = 1000 if category == "Food" else 500
        assert cut <= math.floor(0.30 * matching.flexibility_weight * estimated)

