"""FinAI conversational routes and multi-turn history loading."""

from __future__ import annotations

import json
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app import models
from app.auth import get_current_user
from app.database import get_db
from app.services import finai


router = APIRouter(tags=["finai"])


class FinAIChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


def _chat_message_response(message: models.FinAIChatMessage) -> dict[str, Any]:
    metrics = None
    if message.grounded_metrics_json:
        try:
            metrics = json.loads(message.grounded_metrics_json)
        except Exception:
            metrics = None
    return {
        "id": str(message.id),
        "role": message.role,
        "content": message.content,
        "intent": message.intent,
        "grounded_metrics": metrics,
        "created_at": message.created_at.isoformat(),
    }


def load_recent_conversation_history(
    db: Session,
    user_id: UUID | str,
    limit: int = 6,
) -> list[models.FinAIChatMessage]:
    """Load the last N messages (user and assistant) from finai_chat_messages."""
    return finai.load_recent_conversation_history(db, user_id, limit=limit)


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
