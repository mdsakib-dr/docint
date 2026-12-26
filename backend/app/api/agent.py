"""Read-only agent endpoint (tool-calling over search/DB/reconcile)."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.agents.loop import run_agent
from app.api.deps import get_session
from app.api.errors import ApiError
from app.api.schemas import AgentQueryRequest
from app.config import get_settings
from app.extraction.llm import LLMError

router = APIRouter(tags=["agent"])


@router.post("/agent/query")
def agent_query(body: AgentQueryRequest, session: Session = Depends(get_session)):
    settings = get_settings()
    try:
        result = run_agent(session, settings, body.question)
    except LLMError as e:
        raise ApiError(503, e.code, e.message)
    except ValueError as e:
        raise ApiError(422, "VALIDATION_ERROR", str(e))
    return {
        "answer": result.answer,
        "tool_trace": result.tool_trace,
        "model": result.model,
        "steps": result.steps,
    }
