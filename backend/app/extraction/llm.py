"""LLM providers and the schema-constrained extraction service.

Two providers are supported behind one interface:

* ``AnthropicProvider``  - real Claude tool-use extraction (needs an API key).
* ``HeuristicProvider``  - offline, deterministic fallback that only returns
  values literally present in the text. It keeps the whole product usable
  without network access and is the default when no key is configured.

The service adds retries, schema validation and per-call telemetry (``llm_calls``).
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any, Callable, Protocol

import httpx

from app.config import Settings
from app.extraction.normalize import parse_amount, parse_date
from app.validation import currency as currency_mod

PROMPT_DIR = Path(__file__).resolve().parent.parent / "prompts"
SCHEMA_PATH = PROMPT_DIR / "invoice_extraction.schema.json"

HEADER_MAP_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["mapping", "ambiguities", "sheet_role"],
    "properties": {
        "mapping": {"type": "object", "additionalProperties": {"type": ["string", "null"]}},
        "ambiguities": {"type": "array", "items": {"type": "string"}},
        "sheet_role": {"type": "string", "enum": ["invoice_header", "line_items", "unknown"]},
    },
}

# Stable, retryable error codes (mirrors ingestion errors).
RETRYABLE_LLM_CODES = {"LLM_TIMEOUT", "LLM_RATE_LIMIT", "LLM_5XX", "LLM_UNAVAILABLE"}


class LLMError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message

    @property
    def retryable(self) -> bool:
        return self.code in RETRYABLE_LLM_CODES


def load_prompt(name: str) -> str:
    return (PROMPT_DIR / name).read_text(encoding="utf-8")


def load_schema() -> dict[str, Any]:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def validate_schema(payload: dict[str, Any]) -> list[str]:
    """Return a list of human-readable schema errors (empty when valid)."""
    try:
        import jsonschema
    except ImportError:                      # pragma: no cover - optional in slim installs
        return []
    validator = jsonschema.Draft202012Validator(load_schema())
    return [f"{'.'.join(str(p) for p in e.absolute_path)}: {e.message}"
            for e in sorted(validator.iter_errors(payload), key=lambda e: list(e.absolute_path))]


# ---------------------------------------------------------------------------
# Provider protocol
# ---------------------------------------------------------------------------
class LLMProvider(Protocol):
    name: str
    model: str

    def extract(self, text: str, *, document_type_hint: str | None = None,
                model: str | None = None) -> dict[str, Any]: ...
    def map_headers(self, headers: list[str], samples: list[list[Any]]) -> dict[str, Any]: ...


# ---------------------------------------------------------------------------
# Offline heuristic provider
# ---------------------------------------------------------------------------
_FIELD_LABELS = {
    "invoice_number": ("invoice no", "invoice number", "invoice #", "inv no", "inv #", "bill no", "receipt no"),
    "invoice_date": ("date", "invoice date", "issue date", "dated"),
    "supplier_name": ("supplier", "vendor", "from", "seller", "issued by"),
    "customer_name": ("customer", "bill to", "billed to", "sold to", "client", "buyer"),
    "subtotal": ("subtotal", "sub total", "sub-total", "net amount", "net"),
    "tax": ("tax", "vat", "gst", "sales tax"),
    "total": ("total", "grand total", "amount due", "total due", "balance due", "gross total"),
    "discount": ("discount",),
    "shipping": ("shipping", "freight", "delivery"),
}
_INVOICE_NO = re.compile(
    r"(?:invoice|inv|bill|receipt|credit[ \t]*note)[ \t]*(?:no|number|nr|#)?\.?[ \t]*[:#]?[ \t]*([A-Z0-9\u0980-\u09FF][A-Z0-9\u0980-\u09FF/._-]{1,})",
    re.IGNORECASE,
)
_ISO_CODE = re.compile(
    r"\b(USD|EUR|GBP|CAD|AUD|NZD|CHF|JPY|CNY|INR|BDT|PKR|SGD|HKD|SEK|NOK|DKK|PLN|ZAR|AED|SAR|BRL|MXN)\b"
)
_NUMBER = re.compile(r"-?\d[\d\s.,]*\d|-?\d")
_NUMBER_NO_SPACE = re.compile(r"-?\d[\d.,]*\d|-?\d")


def _page_blocks(text: str) -> list[tuple[int, str]]:
    """Split ``=== PAGE n ===`` text back into (page_no, page_text)."""
    parts = re.split(r"=== PAGE (\d+) ===", text)
    if len(parts) == 1:
        return [(1, text)]
    blocks: list[tuple[int, str]] = []
    for i in range(1, len(parts) - 1, 2):
        blocks.append((int(parts[i]), parts[i + 1].strip()))
    return blocks or [(1, text)]


def _labeled_candidates(lines: list[str], labels: tuple[str, ...]) -> list[tuple[str, str]]:
    """All (line, value_text) candidates, longest label first.

    A header such as "TAX INVOICE" is a candidate for the tax label, so callers
    keep looking until a candidate actually parses (the real "Tax: 25.10" line).
    """
    patterns = [(label, re.compile(rf"(?<![a-z]){re.escape(label)}(?![a-z])", re.IGNORECASE))
                for label in sorted(labels, key=len, reverse=True)]
    out: list[tuple[str, str]] = []
    for line in lines:
        for label, pattern in patterns:
            for match in pattern.finditer(line):
                rest = line[match.end():]
                rest = re.sub(r"^\s*[:#\-–]\s*", "", rest).strip()
                if rest:
                    out.append((line.strip(), rest))
    return out


def _field(value: str | None, confidence: float, page: int | None, evidence: str | None) -> dict:
    return {"value": value, "confidence": confidence, "page": page, "evidence": evidence}


def _last_amount(tail: str) -> str | None:
    for token in reversed(_NUMBER.findall(tail)):
        amount, _ = parse_amount(token)
        if amount is not None:
            # Canonical decimal string, no thousands separators.
            return format(amount, "f")
    return None


class HeuristicProvider:
    """Regex extractor: every returned value is literally in the source text."""

    name = "heuristic"
    model = "heuristic-v1"

    def extract(self, text: str, *, document_type_hint: str | None = None,
                model: str | None = None) -> dict[str, Any]:
        fields = {name: _field(None, 0.0, None, None) for name in (*_FIELD_LABELS, "currency")}
        blocks = _page_blocks(text)
        all_lines = [(no, line.strip()) for no, page in blocks for line in page.splitlines() if line.strip()]
        notes: list[str] = []

        lower_all = text.lower()
        if "credit note" in lower_all:
            doctype = "credit_note"
        elif "receipt" in lower_all:
            doctype = "receipt"
        elif document_type_hint in ("invoice", "credit_note", "receipt", "other"):
            doctype = document_type_hint
        else:
            doctype = "invoice"

        # Invoice number: first labelled match anywhere.
        for no, line in all_lines:
            m = _INVOICE_NO.search(line)
            if m and any(c.isdigit() for c in m.group(1)):
                fields["invoice_number"] = _field(m.group(1).strip(".,;:"), 0.9, no, line)
                break

        # Labelled text/date/amount fields.
        for name, labels in _FIELD_LABELS.items():
            if name == "invoice_number":
                continue
            candidates = _labeled_candidates([ln for _, ln in all_lines], labels)
            if not candidates:
                continue
            if name == "invoice_date":
                for line, rest in candidates:
                    date_value, warnings = parse_date(rest)
                    if date_value:
                        page = next((no for no, ln in all_lines if ln == line), 1)
                        fields[name] = _field(date_value.isoformat(), 0.9, page, line)
                        break
                    if warnings:
                        notes.append(f"date could not be parsed: {rest}")
                continue
            if name in ("supplier_name", "customer_name"):
                line, rest = candidates[0]
                page = next((no for no, ln in all_lines if ln == line), 1)
                fields[name] = _field(rest[:300], 0.85, page, line)
                continue
            for line, rest in candidates:
                amount = _last_amount(rest)
                if amount is not None:
                    page = next((no for no, ln in all_lines if ln == line), 1)
                    fields[name] = _field(amount, 0.9, page, line)
                    break

        # Currency: explicit ISO code wins; a single-meaning symbol is safe.
        m = _ISO_CODE.search(text)
        if m:
            page = next((no for no, page_text in blocks if m.group(1) in page_text), 1)
            line = next((ln for no, ln in all_lines if m.group(1) in ln), m.group(1))
            fields["currency"] = _field(m.group(1), 0.95, page, line)
        else:
            for symbol in ("€", "£"):
                if symbol in text:
                    code = currency_mod.SYMBOL_TO_CODE[symbol]
                    line = next((ln for _, ln in all_lines if symbol in ln), symbol)
                    page = next((no for no, pt in blocks if symbol in pt), 1)
                    fields["currency"] = _field(code, 0.85, page, line)
                    break

        # Line items: table-looking rows (description + numeric columns). Header
        # lines such as "Invoice No: INV-1" are explicitly excluded so the
        # fallback never fabricates line items from metadata.
        _NOT_A_LINE = ("invoice", "inv no", "date", "supplier", "vendor", "customer",
                       "bill to", "sold to", "subtotal", "sub total", "tax", "vat",
                       "gst", "total", "balance", "amount due", "page ")
        line_items = []
        for no, line in all_lines:
            low = line.lower()
            if any(label in low for label in _NOT_A_LINE):
                continue
            numbers = _NUMBER_NO_SPACE.findall(line)
            if len(numbers) < 2:
                continue
            if not any("." in token or "," in token for token in numbers):
                continue          # real line amounts are normally decimal
            parsed = [parse_amount(n)[0] for n in numbers]
            if any(v is None for v in parsed):
                continue
            description = re.split(r"\s{2,}|\t", line)[0]
            description = _NUMBER.sub("", description).strip(" -|:")
            if len(description) < 3:
                continue
            amount = parsed[-1]
            quantity = parsed[-3] if len(parsed) >= 3 else None
            unit_price = parsed[-2] if len(parsed) >= 2 else None
            line_items.append({
                "description": description[:500],
                "quantity": format(quantity, "f") if quantity is not None else None,
                "unit_price": format(unit_price, "f") if unit_price is not None else None,
                "amount": format(amount, "f"),
                "page": no,
                "evidence": line[:300],
            })

        return {
            "document_type": doctype,
            "fields": fields,
            "line_items": line_items[:500],
            "notes": notes[:20],
        }

    # -- spreadsheet header mapping -----------------------------------------
    SYNONYMS = {
        "invoice_number": ("invoice no", "invoice number", "invoice #", "inv no", "inv #", "bill no", "receipt no"),
        "invoice_date": ("date", "invoice date", "issue date"),
        "supplier_name": ("supplier", "vendor", "seller", "from"),
        "customer_name": ("customer", "client", "buyer", "bill to"),
        "subtotal": ("subtotal", "sub total", "net", "net amount"),
        "tax": ("tax", "vat", "gst"),
        "total": ("total", "grand total", "gross", "amount due", "balance"),
        "currency": ("currency", "ccy"),
        "discount": ("discount",),
        "shipping": ("shipping", "freight", "delivery"),
        "line_description": ("description", "item", "product", "details"),
        "line_quantity": ("qty", "quantity", "units"),
        "line_unit_price": ("unit price", "price", "rate"),
        "line_amount": ("amount", "line total", "total"),
    }

    def map_headers(self, headers: list[str], samples: list[list[Any]]) -> dict[str, Any]:
        mapping: dict[str, str | None] = {}
        used: set[str] = set()
        for header in headers:
            norm = re.sub(r"[^a-z0-9 ]", " ", header.lower()).strip()
            target = None
            for field, synonyms in self.SYNONYMS.items():
                if field in used:
                    continue
                if any(norm == s or norm.startswith(s + " ") or s in norm for s in synonyms):
                    target = field
                    used.add(field)
                    break
            mapping[header] = target
        return {"mapping": mapping, "ambiguities": [], "sheet_role": "unknown"}


# ---------------------------------------------------------------------------
# Anthropic provider (real model; imported lazily)
# ---------------------------------------------------------------------------
class AnthropicProvider:
    name = "anthropic"

    def __init__(self, settings: Settings):
        self.settings = settings
        self.model = settings.llm_model
        self._client = None
        self._schema = load_schema()
        self._extract_prompt = load_prompt("extract_v1.md")

    @property
    def client(self):
        if self._client is None:
            try:
                import anthropic
            except ImportError as e:            # pragma: no cover
                raise LLMError("LLM_UNAVAILABLE", f"anthropic package not installed: {e}")
            if not self.settings.anthropic_api_key:
                raise LLMError("LLM_UNAVAILABLE", "ANTHROPIC_API_KEY is not set")
            self._client = anthropic.Anthropic(api_key=self.settings.anthropic_api_key)
        return self._client

    def _call(self, tool_name: str, system: str, user: str, schema: dict, model: str) -> tuple[dict, int, int]:
        try:
            resp = self.client.messages.create(
                model=model,
                max_tokens=4096,
                temperature=0,
                system=system,
                messages=[{"role": "user", "content": user}],
                tools=[{"name": tool_name, "description": "Record the structured result",
                        "input_schema": schema}],
                tool_choice={"type": "tool", "name": tool_name},
            )
        except Exception as e:                  # map SDK errors to stable codes
            msg = str(e).lower()
            if "timeout" in msg:
                raise LLMError("LLM_TIMEOUT", str(e))
            if "rate" in msg or "429" in msg:
                raise LLMError("LLM_RATE_LIMIT", str(e))
            if "500" in msg or "502" in msg or "503" in msg:
                raise LLMError("LLM_5XX", str(e))
            raise LLMError("LLM_UNAVAILABLE", str(e))
        for block in resp.content:
            if getattr(block, "type", None) == "tool_use":
                return block.input, resp.usage.input_tokens, resp.usage.output_tokens
        raise LLMError("LLM_SCHEMA_INVALID", "model returned no tool call")

    def extract(self, text: str, *, document_type_hint: str | None = None,
                model: str | None = None) -> dict[str, Any]:
        user = f"<document>\n{text}\n</document>"
        payload, _, _ = self._call("record_invoice", self._extract_prompt, user, self._schema, model or self.model)
        return payload

    def map_headers(self, headers: list[str], samples: list[list[Any]]) -> dict[str, Any]:
        user = json.dumps({"headers": headers, "sample_rows": samples[:3]})
        payload, _, _ = self._call("map_headers", load_prompt("header_map_v1.md"), user,
                                   HEADER_MAP_SCHEMA, self.model)
        return payload


# ---------------------------------------------------------------------------
# OpenAI-compatible provider (Groq, Ollama, vLLM, llama.cpp, fine-tuned models)
# ---------------------------------------------------------------------------
def _strip_code_fence(content: str) -> str:
    text = (content or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z0-9_-]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


class OpenAICompatProvider:
    """Open-weight models behind any OpenAI-compatible ``/chat/completions`` API."""

    name = "openai_compat"

    def __init__(self, settings: Settings, *, name: str | None = None):
        self.settings = settings
        self.name = name or "openai_compat"
        self.model = settings.llm_model
        self._schema = load_schema()
        prompt_name = settings.prompt_version or "extract_v1.md"
        if not (PROMPT_DIR / prompt_name).exists():
            prompt_name = "extract_v1.md"
        self._extract_prompt = load_prompt(prompt_name)

    def _url(self) -> str:
        return self.settings.llm_base_url.rstrip("/") + "/chat/completions"

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.settings.llm_api_key or 'ollama'}"}

    def _map_error(self, response: httpx.Response) -> None:
        if response.status_code < 400:
            return
        msg = response.text[:300].lower()
        if response.status_code == 429:
            raise LLMError("LLM_RATE_LIMIT", msg)
        if response.status_code >= 500:
            raise LLMError("LLM_5XX", msg)
        raise LLMError("LLM_UNAVAILABLE", msg)

    def _post(self, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            response = httpx.post(self._url(), headers=self._headers(), json=payload, timeout=150)
        except httpx.TimeoutException as e:
            raise LLMError("LLM_TIMEOUT", str(e))
        except httpx.HTTPError as e:
            raise LLMError("LLM_UNAVAILABLE", str(e))
        self._map_error(response)
        return response.json()

    def _call(self, tool_name: str, system: str, user: str, schema: dict[str, Any],
              model: str) -> dict[str, Any]:
        base = {
            "model": model,
            "temperature": 0,
            "max_tokens": 4096,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        content = self._complete(base, schema, system)
        try:
            return json.loads(_strip_code_fence(content))
        except (json.JSONDecodeError, TypeError):
            raise LLMError("LLM_SCHEMA_INVALID", "model did not return valid JSON")

    def _complete(self, base: dict[str, Any], schema: dict[str, Any], system: str) -> str:
        schema_format = {
            "type": "json_schema",
            "json_schema": {"name": "structured_output", "strict": True, "schema": schema},
        }
        if self.settings.llm_json_mode:
            try:
                body = self._post({**base, "response_format": schema_format})
                return self._content(body)
            except LLMError as e:
                # Some servers reject json_schema; fall back to json_object below.
                if e.code not in ("LLM_UNAVAILABLE",):
                    raise
        schema_hint = (f"{system}\n\nRespond with ONLY a JSON object matching this JSON schema:\n"
                       f"{json.dumps(schema)}")
        messages = [{"role": "system", "content": schema_hint}, *base["messages"][1:]]
        body = self._post({**base, "messages": messages, "response_format": {"type": "json_object"}})
        return self._content(body)

    @staticmethod
    def _content(body: dict[str, Any]) -> str:
        try:
            return body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            raise LLMError("LLM_SCHEMA_INVALID", "response has no message content")

    def extract(self, text: str, *, document_type_hint: str | None = None,
                model: str | None = None) -> dict[str, Any]:
        user = f"<document>\n{text}\n</document>"
        return self._call("record_invoice", self._extract_prompt, user, self._schema,
                          model or self.model)

    def map_headers(self, headers: list[str], samples: list[list[Any]]) -> dict[str, Any]:
        user = json.dumps({"headers": headers, "sample_rows": samples[:3]})
        return self._call("map_headers", load_prompt("header_map_v1.md"), user,
                          HEADER_MAP_SCHEMA, self.model)


_DEFAULT_BASE_URLS = {
    "groq": "https://api.groq.com/openai/v1",
    "ollama": "http://localhost:11434/v1",
}


def get_provider(settings: Settings) -> LLMProvider:
    provider = (settings.llm_provider or "auto").lower()
    if provider == "heuristic":
        return HeuristicProvider()
    if provider == "anthropic":
        return AnthropicProvider(settings)
    if provider in ("openai_compat", "openai", "groq", "ollama"):
        if not settings.llm_base_url and provider in _DEFAULT_BASE_URLS:
            settings.llm_base_url = _DEFAULT_BASE_URLS[provider]
        if not settings.llm_base_url:
            raise LLMError("LLM_UNAVAILABLE", "LLM_BASE_URL is not set for the OpenAI-compatible provider")
        return OpenAICompatProvider(settings, name="openai_compat" if provider in ("openai", "openai_compat")
                                    else provider)
    # auto: Anthropic if a key is configured, else OpenAI-compatible if a base URL
    # is configured, else the offline heuristic.
    if settings.anthropic_api_key:
        return AnthropicProvider(settings)
    if settings.llm_base_url:
        return OpenAICompatProvider(settings)
    return HeuristicProvider()


# ---------------------------------------------------------------------------
# Service with retries + telemetry
# ---------------------------------------------------------------------------
TelemetryCallback = Callable[[dict[str, Any]], None]


class LLMService:
    """Adds schema validation, one corrective retry and transient backoff."""

    def __init__(self, provider: LLMProvider, settings: Settings,
                 telemetry: TelemetryCallback | None = None):
        self.provider = provider
        self.settings = settings
        self.telemetry = telemetry

    def _record(self, *, purpose: str, model: str, attempt: int, latency_ms: int,
                outcome: str, input_tokens: int | None = None,
                output_tokens: int | None = None) -> None:
        if self.telemetry:
            self.telemetry({
                "purpose": purpose, "model": model, "prompt_version": self.settings.prompt_version,
                "input_tokens": input_tokens, "output_tokens": output_tokens,
                "latency_ms": latency_ms, "outcome": outcome, "attempt": attempt,
            })

    def extract_invoice(self, text: str, *, document_type_hint: str | None = None,
                        model: str | None = None) -> dict[str, Any]:
        chosen = model or self.provider.model
        return self._run("extract", chosen,
                         lambda: self.provider.extract(text, document_type_hint=document_type_hint, model=chosen))

    def map_headers(self, headers: list[str], samples: list[list[Any]]) -> dict[str, Any]:
        return self._run("header_map", self.provider.model,
                         lambda: self.provider.map_headers(headers, samples))

    def _run(self, purpose: str, model: str, call: Callable[[], dict[str, Any]]) -> dict[str, Any]:
        last_error: LLMError | None = None
        schema_retried = False
        for attempt in range(1, 4):
            started = time.perf_counter()
            try:
                payload = call()
                errors = validate_schema(payload)
                if errors and not schema_retried:
                    schema_retried = True
                    last_error = LLMError("LLM_SCHEMA_INVALID", "; ".join(errors[:3]))
                    self._record(purpose=purpose, model=model, attempt=attempt,
                                 latency_ms=int((time.perf_counter() - started) * 1000),
                                 outcome="schema_invalid")
                    continue
                if errors:
                    raise last_error or LLMError("LLM_SCHEMA_INVALID", "; ".join(errors[:3]))
                self._record(purpose=purpose, model=model, attempt=attempt,
                             latency_ms=int((time.perf_counter() - started) * 1000), outcome="ok")
                return payload
            except LLMError as e:
                last_error = e
                outcome = "schema_invalid" if e.code == "LLM_SCHEMA_INVALID" else (
                    "timeout" if e.code == "LLM_TIMEOUT" else
                    "rate_limited" if e.code == "LLM_RATE_LIMIT" else "error"
                )
                self._record(purpose=purpose, model=model, attempt=attempt,
                             latency_ms=int((time.perf_counter() - started) * 1000), outcome=outcome)
                if not e.retryable:
                    raise
                time.sleep(min(8.0, 0.5 * (2 ** attempt)))
        raise last_error or LLMError("LLM_UNAVAILABLE", "extraction failed")
