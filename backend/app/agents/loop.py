"""Minimal OpenAI-style function-calling agent loop with bounded steps."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import httpx
from sqlalchemy.orm import Session

from app.agents.tools import TOOL_SPECS, ToolError, execute_tool
from app.config import Settings
from app.extraction.llm import LLMError

PROMPT_DIR = Path(__file__).resolve().parent.parent / "prompts"
MAX_STEPS = 5
MAX_TOOL_OUTPUT_CHARS = 8000

ChatCall = Callable[[list[dict[str, Any]], list[dict[str, Any]]], dict[str, Any]]
ToolExecutor = Callable[[Session, Settings, str, dict[str, Any]], Any]


@dataclass
class AgentResult:
    answer: str
    tool_trace: list[dict[str, Any]] = field(default_factory=list)
    model: str = ""
    steps: int = 0


def load_agent_prompt() -> str:
    return (PROMPT_DIR / "agent_v1.md").read_text(encoding="utf-8")


def _preview(value: Any, limit: int = 300) -> str:
    text = json.dumps(value, default=str)
    return text if len(text) <= limit else text[:limit - 3] + "..."


def _map_response(response: httpx.Response) -> dict[str, Any]:
    if response.status_code == 429:
        raise LLMError("LLM_RATE_LIMIT", response.text[:300])
    if response.status_code >= 500:
        raise LLMError("LLM_5XX", response.text[:300])
    if response.status_code >= 400:
        raise LLMError("LLM_UNAVAILABLE", response.text[:300])
    return response.json()


def default_chat_call(settings: Settings) -> ChatCall:
    if not settings.llm_base_url:
        raise LLMError("LLM_UNAVAILABLE",
                       "The agent needs an OpenAI-compatible endpoint: set LLM_BASE_URL "
                       "(e.g. Groq https://api.groq.com/openai/v1 or Ollama http://localhost:11434/v1)")

    def call(messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
        payload = {
            "model": settings.llm_model,
            "temperature": 0,
            "max_tokens": 1024,
            "messages": messages,
            "tools": tools,
            "tool_choice": "auto",
        }
        headers = {"Authorization": f"Bearer {settings.llm_api_key or 'ollama'}"}
        url = settings.llm_base_url.rstrip("/") + "/chat/completions"
        try:
            response = httpx.post(url, headers=headers, json=payload, timeout=90)
        except httpx.TimeoutException as e:
            raise LLMError("LLM_TIMEOUT", str(e))
        except httpx.HTTPError as e:
            raise LLMError("LLM_UNAVAILABLE", str(e))
        body = _map_response(response)
        try:
            return body["choices"][0]["message"]
        except (KeyError, IndexError, TypeError):
            raise LLMError("LLM_SCHEMA_INVALID", "response has no message")

    return call


def run_agent(
    session: Session,
    settings: Settings,
    question: str,
    *,
    max_steps: int = MAX_STEPS,
    llm_call: ChatCall | None = None,
    executor: ToolExecutor | None = None,
) -> AgentResult:
    """Answer a question using tool calls, capped at ``max_steps`` model turns."""
    question = (question or "").strip()
    if not question:
        raise ValueError("question must not be empty")
    call = llm_call or default_chat_call(settings)
    run_tool = executor or execute_tool

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": load_agent_prompt()},
        {"role": "user", "content": question},
    ]
    trace: list[dict[str, Any]] = []

    for step in range(1, max_steps + 1):
        message = call(messages, TOOL_SPECS) or {}
        tool_calls = message.get("tool_calls") or []
        if not tool_calls:
            answer = (message.get("content") or "").strip()
            return AgentResult(answer or "No answer was produced.", trace, settings.llm_model, step)

        messages.append({
            "role": "assistant",
            "content": message.get("content") or "",
            "tool_calls": tool_calls,
        })
        for index, tool_call in enumerate(tool_calls):
            fn = tool_call.get("function") or {}
            name = fn.get("name") or ""
            raw_args = fn.get("arguments") or "{}"
            args: Any = raw_args
            if isinstance(raw_args, str):
                try:
                    args = json.loads(raw_args)
                except json.JSONDecodeError:
                    args = None
            call_id = tool_call.get("id") or f"call_{step}_{index}"
            if not isinstance(args, dict):
                result: Any = {"error": "tool arguments must be a JSON object"}
                ok = False
            else:
                try:
                    result = run_tool(session, settings, name, args)
                    ok = True
                except ToolError as e:
                    result, ok = {"error": str(e)}, False
                except Exception as e:                       # tool bug must not crash the loop
                    result, ok = {"error": f"{type(e).__name__}: {e}"}, False
            trace.append({
                "step": step, "tool": name, "arguments": args if isinstance(args, dict) else None,
                "ok": ok, "result_preview": _preview(result),
            })
            messages.append({
                "role": "tool",
                "tool_call_id": call_id,
                "name": name,
                "content": json.dumps(result, default=str)[:MAX_TOOL_OUTPUT_CHARS],
            })

    return AgentResult(
        answer="Stopped after the maximum number of reasoning steps without a final answer.",
        tool_trace=trace,
        model=settings.llm_model,
        steps=max_steps,
    )
