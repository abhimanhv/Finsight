"""JWT-protected analytics and deterministic FinAI endpoints."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app import models
from app.auth import get_current_user
from app.database import get_db
from app.services import analytics, finai


router = APIRouter(tags=["analytics", "finai"])
_MONTH_PATTERN = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


class PurchaseSimulationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount_paise: int = Field(gt=0)
    category_name: str = Field(min_length=1, max_length=80)
    label: str = Field(default="Planned Purchase", min_length=1, max_length=120)

    @field_validator("category_name", "label", mode="before")
    @classmethod
    def strip_text(cls, value: str) -> str:
        if not isinstance(value, str):
            raise ValueError("Value must be text.")
        value = value.strip()
        if not value:
            raise ValueError("Value cannot be blank.")
        return value


class FinAIChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=4000)

    @field_validator("message", mode="before")
    @classmethod
    def strip_message(cls, value: str) -> str:
        if not isinstance(value, str):
            raise ValueError("Message must be text.")
        value = value.strip()
        if not value:
            raise ValueError("Message cannot be blank.")
        return value


class StressTestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    delta_inc: float = 0.0
    delta_exp: float = 0.0
    delta_shock_paise: int = 0
    horizon_months: int = Field(default=12, ge=1, le=24)
    target_goal_id: str | None = None


def _chat_message_response(message: models.FinAIChatMessage) -> dict[str, Any]:
    grounded_metrics = (
        json.loads(message.grounded_metrics_json)
        if message.grounded_metrics_json is not None
        else None
    )
    return {
        "id": message.id,
        "role": message.role,
        "content": message.content,
        "intent": message.intent,
        "grounded_metrics": grounded_metrics,
        "created_at": message.created_at,
    }


@router.get("/api/insights/overview")
def insights_overview(
    month: str | None = Query(default=None),
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    month_key = month or datetime.now(timezone.utc).strftime("%Y-%m")
    if not _MONTH_PATTERN.fullmatch(month_key):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="month must use YYYY-MM format.",
        )
    cashflow = analytics.compute_monthly_cashflow(db, current_user.id, month_key)
    return {
        "cashflow": cashflow,
        "category_breakdown": cashflow["category_breakdown"],
        "health_score": analytics.compute_financial_health_score(db, current_user.id, month_key),
        "anomalies": analytics.detect_spending_anomalies(db, current_user.id),
        "forecast": analytics.forecast_next_month_expenses(db, current_user.id),
        "goal_feasibility": analytics.evaluate_goals_feasibility(
            db, current_user.id, cashflow["net_savings_paise"]
        ),
    }


@router.post("/api/insights/simulate-purchase")
def simulate_purchase(
    payload: PurchaseSimulationRequest,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    try:
        return analytics.simulate_purchase_impact(
            db,
            current_user.id,
            payload.amount_paise,
            payload.category_name,
            payload.label,
        )
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(error),
        ) from error


@router.get("/api/insights/forecast")
def insights_forecast(
    horizon: int = Query(12, ge=1, le=24),
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    projection = analytics.forecast_multi_horizon_cashflow(
        db,
        current_user.id,
        horizon_months=horizon,
    )
    goals = db.scalars(
        select(models.SavingsGoal).where(
            models.SavingsGoal.user_id == current_user.id,
            models.SavingsGoal.status == "active",
        )
    ).all()
    allocation = analytics.simulate_priority_goal_allocation(
        projection,
        goals,
    )
    return {
        "initial_unencumbered_liquid_reserves_paise": projection[
            "initial_unencumbered_liquid_reserves_paise"
        ],
        "horizon_months": horizon,
        "monthly_projections": projection["projections"],
        "category_overrun_alerts": [
            {
                "tau": item["tau"],
                "categories": [
                    category
                    for category, overrun in item["category_overrun"].items()
                    if overrun
                ],
            }
            for item in projection["projections"]
            if any(item["category_overrun"].values())
        ],
        "goal_risk_indices": allocation["goals"],
        "normalized_goal_weights": allocation["normalized_goal_weights"],
    }


@router.post("/api/insights/stress-test")
def insights_stress_test(
    payload: StressTestRequest,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    result = analytics.run_shock_stress_simulation(
        db,
        current_user.id,
        delta_inc=payload.delta_inc,
        delta_exp=payload.delta_exp,
        delta_shock_paise=payload.delta_shock_paise,
        horizon_months=payload.horizon_months,
        target_goal_id=payload.target_goal_id,
    )
    liquid_before = result["initial_unencumbered_liquid_reserves_paise"]
    liquid_after = liquid_before - max(0, payload.delta_shock_paise)
    goal_risk = {
        str(row["goal_id"]): row["shortfall_risk_index"]
        for row in result["goals"]
    }
    goal_delay = {}
    goals_under_stress = []
    for row in result["goals"]:
        goals_under_stress.append(row["goal_id"])
        goal_delay[row["goal_id"]] = 0
    return {
        "liquid_before_paise": liquid_before,
        "liquid_after_shock_paise": liquid_after,
        "runway_months": result["liquidity_runway_months"],
        "goal_shortfall_risk": goal_risk,
        "goal_delay_months": goal_delay,
        "goals_under_stress": goals_under_stress,
        "recourse_plan": result["proportional_category_cuts_paise"],
        "required_monthly_recovery_paise": result["delta_r_required_paise"],
        "max_recoverable_capacity_paise": sum(
            bound for bound in result["cut_bounds"].values()
        ),
        "infeasible_via_cuts": result["infeasible_via_cuts"],
    }


@router.get("/api/finai/history")
def get_finai_history(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    messages = db.scalars(
        select(models.FinAIChatMessage)
        .where(models.FinAIChatMessage.user_id == current_user.id)
        .order_by(models.FinAIChatMessage.created_at.desc(), models.FinAIChatMessage.id.desc())
        .limit(100)
    ).all()
    return [_chat_message_response(message) for message in reversed(messages)]


@router.post("/api/finai/chat")
def finai_chat(
    payload: FinAIChatRequest,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    result = finai.chat(db, current_user.id, payload.message)
    response = {
        "user_message": _chat_message_response(result["user_message"]),
        "assistant_message": _chat_message_response(result["assistant_message"]),
        "intent": result["intent"],
        "grounded_metrics": result["grounded_metrics"],
    }
    response["audited"] = result["grounded_metrics"].get("audited", True)
    response["audit_retries"] = result["grounded_metrics"].get("audit_retries", 0)
    response["tools_used"] = result["grounded_metrics"].get("tools_used", [])
    response["disclaimer"] = result["grounded_metrics"].get(
        "disclaimer",
        "Financial guidance is informational and not a substitute for a licensed financial adviser.",
    )
    return response


@router.delete("/api/finai/history", status_code=status.HTTP_204_NO_CONTENT)
def delete_finai_history(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    db.execute(
        delete(models.FinAIChatMessage).where(
            models.FinAIChatMessage.user_id == current_user.id
        )
    )
    db.commit()
