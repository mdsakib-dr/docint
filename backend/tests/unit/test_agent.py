import json
from types import SimpleNamespace

import pytest

from app.agents.loop import AgentResult, run_agent
from app.agents.tools import TOOL_SPECS, ToolError, execute_tool, search_invoices
from app.api.agent import agent_query
from app.api.errors import ApiError
from app.config import Settings
from app.extraction.llm import LLMError


def _tool_call(name, args, call_id="call_1"):
    return {"id": call_id, "type": "function",
            "function": {"name": name, "arguments": json.dumps(args)}}


def _settings():
    return Settings(llm_base_url="http://localhost:8080/v1", llm_model="qwen-invoice")


def test_tool_specs_expose_read_only_tools():
    names = {spec["function"]["name"] for spec in TOOL_SPECS}
    assert names == {"search_invoices", "get_invoice", "get_review_queue", "get_stats",
                     "compare_invoices"}


def test_agent_executes_tool_then_answers():
    calls = []
    llm_turns = iter([
        {"role": "assistant", "content": "", "tool_calls": [_tool_call("search_invoices", {"q": "Acme"})]},
        {"role": "assistant", "content": "Found 1 invoice from Acme."},
    ])

    def fake_llm(messages, tools):
        calls.append({"messages": len(messages), "tool_names": [t["function"]["name"] for t in tools]})
        return next(llm_turns)

    executed = []

    def fake_executor(session, settings, name, args):
        executed.append((name, args))
        return {"total": 1, "items": [{"invoice_id": "inv-1", "invoice_number": "INV-1"}]}

    result = run_agent(None, _settings(), "Find Acme invoices",
                       llm_call=fake_llm, executor=fake_executor)
    assert result.answer == "Found 1 invoice from Acme."
    assert result.steps == 2
    assert executed == [("search_invoices", {"q": "Acme"})]
    assert result.tool_trace[0]["tool"] == "search_invoices"
    assert result.tool_trace[0]["ok"] is True
    assert "search_invoices" in calls[0]["tool_names"]
    assert calls[1]["messages"] == 4


def test_agent_caps_reasoning_steps():
    def always_tool(messages, tools):
        return {"role": "assistant", "content": "", "tool_calls": [_tool_call("get_stats", {})]}

    result = run_agent(None, _settings(), "loop forever", max_steps=3,
                       llm_call=always_tool, executor=lambda *a: {"ok": 1})
    assert result.steps == 3
    assert len(result.tool_trace) == 3
    assert "maximum number" in result.answer


def test_agent_reports_bad_tool_arguments_back_to_model():
    turns = iter([
        {"role": "assistant", "content": "",
         "tool_calls": [{"id": "c1", "type": "function",
                         "function": {"name": "get_stats", "arguments": "not-json"}}]},
        {"role": "assistant", "content": "Sorry, retrying failed."},
    ])
    result = run_agent(None, _settings(), "stats", llm_call=lambda m, t: next(turns),
                       executor=lambda *a: {"ok": 1})
    assert result.tool_trace[0]["ok"] is False
    assert result.answer == "Sorry, retrying failed."


def test_tool_error_is_captured_not_raised():
    def bad_executor(*a):
        raise ToolError("bad args")

    turns = iter([
        {"role": "assistant", "content": "", "tool_calls": [_tool_call("get_stats", {})]},
        {"role": "assistant", "content": "done"},
    ])
    result = run_agent(None, _settings(), "q", llm_call=lambda m, t: next(turns),
                       executor=bad_executor)
    assert result.tool_trace[0]["ok"] is False
    assert "bad args" in result.tool_trace[0]["result_preview"]


def test_agent_requires_openai_compatible_endpoint():
    with pytest.raises(LLMError) as exc:
        run_agent(None, Settings(llm_base_url=""), "anything")
    assert exc.value.code == "LLM_UNAVAILABLE"


def test_unknown_tool_and_empty_question_validation():
    with pytest.raises(ToolError):
        execute_tool(None, _settings(), "drop_tables", {})
    with pytest.raises(ValueError):
        run_agent(None, _settings(), "   ")


def test_search_tool_clamps_limit_and_converts_amounts(monkeypatch):
    captured = {}

    def fake_search(session, settings, params, mode, limit, offset):
        captured.update(params=params, mode=mode, limit=limit, offset=offset)
        return {"total": 1, "mode": mode, "items": [{
            "invoice_id": "inv-1", "document_id": "doc-1", "invoice_number": "A-1",
            "supplier_name": "Acme", "invoice_date": "2024-03-15", "total": "1100",
            "currency": "USD", "review_status": "ok", "matched_by": ["fulltext"],
        }]}

    monkeypatch.setattr("app.agents.tools.run_search", fake_search)
    out = search_invoices(None, _settings(), {"q": "Acme", "min_total": "100", "limit": 999})
    assert captured["limit"] == 20
    assert str(captured["params"].min_total) == "100"
    assert out["items"][0]["invoice_number"] == "A-1"
    with pytest.raises(ToolError):
        search_invoices(None, _settings(), {"min_total": "abc"})


def test_agent_endpoint_wraps_result_and_errors(monkeypatch):
    monkeypatch.setattr("app.api.agent.run_agent",
                        lambda session, settings, question: AgentResult(
                            answer="2 need review", tool_trace=[{"tool": "get_stats"}],
                            model="m", steps=2))
    response = agent_query(SimpleNamespace(question="what needs review?"), session=None)
    assert response["answer"] == "2 need review"
    assert response["tool_trace"] == [{"tool": "get_stats"}]

    def failing(*a):
        raise LLMError("LLM_UNAVAILABLE", "no endpoint")

    monkeypatch.setattr("app.api.agent.run_agent", failing)
    with pytest.raises(ApiError) as exc:
        agent_query(SimpleNamespace(question="x"), session=None)
    assert exc.value.status_code == 503 and exc.value.code == "LLM_UNAVAILABLE"
