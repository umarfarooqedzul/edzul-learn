from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.auth.jwt import AuthUser, require_ask_user
from app.db.session import database_ready, get_session
from app.retrieve.service import ask as run_ask

router = APIRouter(tags=["ask"])


class HistoryTurn(BaseModel):
    role: str
    content: str = ""


class AskRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    question: str = Field(min_length=1, max_length=4000)
    conversation_history: list[HistoryTurn] = Field(default_factory=list, alias="conversationHistory")
    scope: dict | None = None
    pending: dict | None = None


@router.post("/v1/ask")
def post_ask(
    body: AskRequest,
    _user: AuthUser = Depends(require_ask_user),
    session: Session = Depends(get_session),
) -> dict:
    if not database_ready():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "Learn index is not ready.", "code": "INDEX_NOT_READY"},
        )
    history = [turn.model_dump() for turn in body.conversation_history]
    return run_ask(
        session,
        question=body.question,
        history=history,
        scope=body.scope,
        pending=body.pending,
    )
