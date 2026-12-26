import json

import pytest

from app.config import Settings
from app.extraction.llm import (
    HeuristicProvider,
    LLMError,
    LLMService,
    OpenAICompatProvider,
    get_provider,
)

INVOICE_TEXT = """INVOICE
Invoice No: INV-2024-0042
Date: 2024-03-15
Supplier: Acme Trading Ltd
Customer: Globex Corporation
Subtotal: 1000.00
Tax: 100.00
Total: 1100.00 USD
"""

VALID_PAYLOAD = HeuristicProvider().extract("=== PAGE 1 ===\n" + INVOICE_TEXT)


class FakeResponse:
    def __init__(self, status_code=200, payload=None, text=None):
        self.status_code = status_code
        self._payload = payload or {}
        self.text = text if text is not None else json.dumps(self._payload)

    def json(self):
        return self._payload


def _completion(content: str):
    return FakeResponse(200, {"choices": [{"message": {"content": content}}]})


def _settings(**overrides):
    defaults = dict(
        llm_provider="openai_compat",
        llm_base_url="http://localhost:8080/v1",
        llm_api_key="test-key",
        llm_model="qwen-invoice",
    )
    defaults.update(overrides)
    return Settings(**defaults)


def test_get_provider_selects_openai_compat_and_aliases():
    provider = get_provider(_settings())
    assert isinstance(provider, OpenAICompatProvider)
    assert provider.model == "qwen-invoice"

    groq = get_provider(Settings(llm_provider="groq", llm_model="llama-3.3-70b-versatile"))
    assert isinstance(groq, OpenAICompatProvider)
    assert groq.name == "groq"

    heuristic = get_provider(Settings(llm_provider="auto"))
    assert heuristic.name == "heuristic"

    auto_open = get_provider(Settings(llm_provider="auto", llm_base_url="http://x/v1"))
    assert isinstance(auto_open, OpenAICompatProvider)


def test_extract_uses_json_schema_and_parses_content(monkeypatch):
    calls = []

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append({"url": url, "headers": headers, "json": json})
        return _completion(__import__("json").dumps(VALID_PAYLOAD))

    monkeypatch.setattr("app.extraction.llm.httpx.post", fake_post)
    provider = OpenAICompatProvider(_settings())
    result = provider.extract("=== PAGE 1 ===\n" + INVOICE_TEXT)
    assert result["fields"]["total"]["value"] == "1100.00"
    assert calls[0]["url"] == "http://localhost:8080/v1/chat/completions"
    assert calls[0]["headers"]["Authorization"] == "Bearer test-key"
    assert calls[0]["json"]["model"] == "qwen-invoice"
    assert calls[0]["json"]["temperature"] == 0
    assert calls[0]["json"]["response_format"]["type"] == "json_schema"


def test_falls_back_to_json_object_when_json_schema_rejected(monkeypatch):
    calls = []

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append(json)
        if len(calls) == 1:
            return FakeResponse(400, text="response_format json_schema unsupported")
        return _completion(__import__("json").dumps(VALID_PAYLOAD))

    monkeypatch.setattr("app.extraction.llm.httpx.post", fake_post)
    provider = OpenAICompatProvider(_settings())
    result = provider.extract("=== PAGE 1 ===\n" + INVOICE_TEXT)
    assert result["fields"]["total"]["value"] == "1100.00"
    assert len(calls) == 2
    assert calls[1]["response_format"] == {"type": "json_object"}
    assert "JSON schema" in calls[1]["messages"][0]["content"]


def test_rate_limit_and_timeout_map_to_retryable_errors(monkeypatch):
    monkeypatch.setattr(
        "app.extraction.llm.httpx.post",
        lambda *a, **k: FakeResponse(429, text="rate limited"),
    )
    with pytest.raises(LLMError) as exc:
        OpenAICompatProvider(_settings()).extract("text")
    assert exc.value.code == "LLM_RATE_LIMIT" and exc.value.retryable

    def timeout(*a, **k):
        raise __import__("httpx").TimeoutException("slow")

    monkeypatch.setattr("app.extraction.llm.httpx.post", timeout)
    with pytest.raises(LLMError) as exc:
        OpenAICompatProvider(_settings()).extract("text")
    assert exc.value.code == "LLM_TIMEOUT" and exc.value.retryable


def test_invalid_json_raises_schema_invalid(monkeypatch):
    monkeypatch.setattr(
        "app.extraction.llm.httpx.post",
        lambda *a, **k: _completion("not json at all"),
    )
    with pytest.raises(LLMError) as exc:
        OpenAICompatProvider(_settings()).extract("text")
    assert exc.value.code == "LLM_SCHEMA_INVALID"


def test_service_retries_transient_error_then_succeeds(monkeypatch):
    attempts = []

    def fake_post(url, headers=None, json=None, timeout=None):
        attempts.append(json)
        if len(attempts) == 1:
            return FakeResponse(429, text="rate limited")
        return _completion(__import__("json").dumps(VALID_PAYLOAD))

    monkeypatch.setattr("app.extraction.llm.httpx.post", fake_post)
    monkeypatch.setattr("app.extraction.llm.time.sleep", lambda *_: None)
    events = []
    service = LLMService(OpenAICompatProvider(_settings()), _settings(), telemetry=events.append)
    payload = service.extract_invoice("=== PAGE 1 ===\n" + INVOICE_TEXT)
    assert payload["fields"]["total"]["value"] == "1100.00"
    assert [e["outcome"] for e in events] == ["rate_limited", "ok"]
    assert events[-1]["model"] == "qwen-invoice"


def test_code_fenced_json_is_accepted(monkeypatch):
    fenced = "```json\n" + __import__("json").dumps(VALID_PAYLOAD) + "\n```"
    monkeypatch.setattr("app.extraction.llm.httpx.post", lambda *a, **k: _completion(fenced))
    payload = OpenAICompatProvider(_settings()).extract("text")
    assert payload["document_type"] == "invoice"
