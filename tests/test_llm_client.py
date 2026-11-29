"""Pins `core.llm` (Protocol + `parse_structured` + `compute_cost_usd`), the OpenAI-compatible
`worker.llm_client.OpenAICompatibleLLMClient`, and `tests.fakes.FakeLLMClient` (m0 task-03).

PRD §4 (LLM row), §6.5 (structured output), §10.1 (LLM calls only ever happen in `worker/`).
CONVENTIONS.md §2 contract 3 (`core.llm` carries no SDK import) and §10 (the fake validates
through the real `parse_structured` path so bad JSON fails identically in tests and production).
"""

from __future__ import annotations

import json
from decimal import Decimal

import httpx
import openai
import pytest

from core.config import ModelPrice, Settings
from core.errors import ConfigError, LLMCallError, StructuredOutputError
from core.llm import LLMResult, LLMUsage, compute_cost_usd, parse_structured
from core.schemas.verdict import Verdict
from tests.fakes import FakeCall, FakeLLMClient
from worker.llm_client import OpenAICompatibleLLMClient

# A valid Verdict reply body, shared across the tests that need one (task brief's fixed example).
_VALID_VERDICT: dict[str, object] = {
    "severity": 2,
    "category": "brute_force",
    "confidence": 0.8,
    "reasoning": "ten failed logins with default credentials",
    "recommended_action": "monitor",
    "escalate": False,
}

_FAKE_PRICES = {
    "fake-model": ModelPrice(input_per_mtok=Decimal("0.15"), output_per_mtok=Decimal("0.60"))
}


def _chat_completion_body(content: str) -> dict[str, object]:
    """Build a minimal OpenAI-shaped chat-completion response body around `content`."""
    return {
        "id": "chatcmpl-test",
        "object": "chat.completion",
        "created": 0,
        "model": "fake-model",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150},
    }


def _mock_client(
    handler: httpx.MockTransport | None, *, max_retries: int = 2
) -> openai.AsyncOpenAI:
    """Build an `AsyncOpenAI` SDK client whose HTTP transport is fully mocked."""
    assert handler is not None
    return openai.AsyncOpenAI(
        api_key="test",
        base_url="http://test/v1",
        http_client=httpx.AsyncClient(transport=handler),
        max_retries=max_retries,
    )


def test_parse_structured_returns_model() -> None:
    raw_text = json.dumps(_VALID_VERDICT)
    usage = LLMUsage(100, 50)

    result = parse_structured(
        raw_text,
        Verdict,
        model="fake-model",
        usage=usage,
        cost_usd=Decimal("0.000123"),
        latency_ms=42,
    )

    assert isinstance(result, LLMResult)
    assert isinstance(result.parsed, Verdict)
    assert result.parsed.category == "brute_force"
    assert result.raw_text == raw_text
    assert result.model == "fake-model"
    assert result.usage == usage
    assert result.cost_usd == Decimal("0.000123")
    assert result.latency_ms == 42


def test_parse_structured_raises_with_raw_text_and_usage() -> None:
    raw_text = "{not json}"

    with pytest.raises(StructuredOutputError) as exc_info:
        parse_structured(
            raw_text,
            Verdict,
            model="fake-model",
            usage=LLMUsage(120, 40),
            cost_usd=Decimal("0.000123"),
            latency_ms=842,
        )

    err = exc_info.value
    assert err.raw_text == raw_text
    assert err.validation_error != ""
    assert err.input_tokens == 120
    assert err.output_tokens == 40
    assert err.cost_usd == Decimal("0.000123")
    assert err.latency_ms == 842


def test_compute_cost_usd_per_million_quantized() -> None:
    price = ModelPrice(input_per_mtok=Decimal("0.15"), output_per_mtok=Decimal("0.60"))
    usage = LLMUsage(100_000, 50_000)

    cost = compute_cost_usd(price, usage)

    assert cost == Decimal("0.045000")
    assert cost.as_tuple().exponent == -6


def test_from_settings_raises_when_cheap_model_empty() -> None:
    settings = Settings(cheap_model="", model_prices_json={})

    with pytest.raises(ConfigError):
        OpenAICompatibleLLMClient.from_settings(settings)


def test_from_settings_raises_when_model_unpriced() -> None:
    settings = Settings(cheap_model="m", model_prices_json={})

    with pytest.raises(ConfigError):
        OpenAICompatibleLLMClient.from_settings(settings)


async def test_complete_structured_sends_json_object_and_temperature_zero() -> None:
    captured: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content))
        return httpx.Response(200, json=_chat_completion_body(json.dumps(_VALID_VERDICT)))

    client = OpenAICompatibleLLMClient(
        client=_mock_client(httpx.MockTransport(handler)),
        prices=_FAKE_PRICES,
        json_mode="json_object",
    )

    result = await client.complete_structured(
        messages=[
            {"role": "system", "content": "system prompt"},
            {"role": "user", "content": "<<<ALERT_DATA>>>data<<<END_ALERT_DATA>>>"},
        ],
        response_model=Verdict,
        model="fake-model",
    )

    assert isinstance(result.parsed, Verdict)
    assert result.usage == LLMUsage(100, 50)
    assert len(captured) == 1
    request_body = captured[0]
    assert request_body["temperature"] in (0, 0.0)
    assert request_body["response_format"] == {"type": "json_object"}
    assert request_body["model"] == "fake-model"
    # I1 (m4 task-01 fix-1): `complete_structured` shares `_send` with `complete_with_tools`, whose
    # default path relies on the SDK's `openai.omit` sentinel to leave `tools`/`tool_choice` off
    # the wire entirely — pin that explicitly so a future SDK/refactor drift shows up here.
    assert "tools" not in request_body
    assert "tool_choice" not in request_body


async def test_complete_structured_maps_http_500_to_llm_call_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": {"message": "boom"}})

    client = OpenAICompatibleLLMClient(
        client=_mock_client(httpx.MockTransport(handler), max_retries=0),
        prices=_FAKE_PRICES,
        json_mode="json_object",
    )

    with pytest.raises(LLMCallError):
        await client.complete_structured(
            messages=[{"role": "user", "content": "hi"}],
            response_model=Verdict,
            model="fake-model",
        )


async def test_missing_usage_raises_llm_call_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = _chat_completion_body(json.dumps(_VALID_VERDICT))
        del body["usage"]
        return httpx.Response(200, json=body)

    client = OpenAICompatibleLLMClient(
        client=_mock_client(httpx.MockTransport(handler), max_retries=0),
        prices=_FAKE_PRICES,
        json_mode="json_object",
    )

    with pytest.raises(LLMCallError):
        await client.complete_structured(
            messages=[{"role": "user", "content": "hi"}],
            response_model=Verdict,
            model="fake-model",
        )


async def test_complete_structured_missing_price_raises_config_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_chat_completion_body(json.dumps(_VALID_VERDICT)))

    client = OpenAICompatibleLLMClient(
        client=_mock_client(httpx.MockTransport(handler)),
        prices={},
        json_mode="json_object",
    )

    with pytest.raises(ConfigError):
        await client.complete_structured(
            messages=[{"role": "user", "content": "hi"}],
            response_model=Verdict,
            model="fake-model",
        )


async def test_complete_structured_json_schema_mode_sends_schema() -> None:
    captured: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content))
        return httpx.Response(200, json=_chat_completion_body(json.dumps(_VALID_VERDICT)))

    client = OpenAICompatibleLLMClient(
        client=_mock_client(httpx.MockTransport(handler)),
        prices=_FAKE_PRICES,
        json_mode="json_schema",
    )

    result = await client.complete_structured(
        messages=[{"role": "user", "content": "hi"}],
        response_model=Verdict,
        model="fake-model",
    )

    assert isinstance(result.parsed, Verdict)
    assert len(captured) == 1
    response_format = captured[0]["response_format"]
    assert response_format["type"] == "json_schema"
    assert response_format["json_schema"]["name"] == "Verdict"
    assert response_format["json_schema"]["strict"] is True
    assert response_format["json_schema"]["schema"] == Verdict.model_json_schema()


async def test_fake_records_calls_and_replays() -> None:
    boom = LLMCallError("simulated failure")
    fake = FakeLLMClient([json.dumps(_VALID_VERDICT), boom])
    first_messages = [{"role": "user", "content": "first"}]

    result = await fake.complete_structured(
        messages=first_messages, response_model=Verdict, model="fake-model"
    )

    assert isinstance(result.parsed, Verdict)
    assert fake.calls == [
        FakeCall(messages=first_messages, response_model=Verdict, model="fake-model")
    ]

    with pytest.raises(LLMCallError) as exc_info:
        await fake.complete_structured(
            messages=[{"role": "user", "content": "second"}],
            response_model=Verdict,
            model="fake-model",
        )
    assert exc_info.value is boom
    assert len(fake.calls) == 2

    with pytest.raises(AssertionError, match="no responses left"):
        await fake.complete_structured(
            messages=[{"role": "user", "content": "third"}],
            response_model=Verdict,
            model="fake-model",
        )
    # Recorded even though the call had nothing left to replay — the call log is call-order
    # truth, independent of whether the reply could be produced.
    assert len(fake.calls) == 3


# --- m0 final-review fix wave (I2, I4, t3 M1): additive only, no existing test/helper changed. ---


async def test_unpriced_model_never_calls_provider() -> None:
    """I2: the price lookup runs before `chat.completions.create` — an unpriced model must never
    be billed (CONVENTIONS.md §7 "never a silent zero cost"), not merely have its cost silently
    dropped after the spend. The handler recording zero calls is the load-bearing assertion.
    """
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json=_chat_completion_body(json.dumps(_VALID_VERDICT)))

    client = OpenAICompatibleLLMClient(
        client=_mock_client(httpx.MockTransport(handler)),
        prices={},
        json_mode="json_object",
    )

    with pytest.raises(ConfigError):
        await client.complete_structured(
            messages=[{"role": "user", "content": "hi"}],
            response_model=Verdict,
            model="fake-model",
        )

    assert calls == []


async def test_empty_content_raises_llm_call_error() -> None:
    """t3 M1: an empty (falsy) `content` string is a guard the mutation sweep showed is a real
    behavioral fork (an unretried `LLMCallError` here vs. a retried `StructuredOutputError` if the
    guard is removed and the empty string reaches `parse_structured`), not mere defense-in-depth.
    """

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_chat_completion_body(""))

    client = OpenAICompatibleLLMClient(
        client=_mock_client(httpx.MockTransport(handler), max_retries=0),
        prices=_FAKE_PRICES,
        json_mode="json_object",
    )

    with pytest.raises(LLMCallError):
        await client.complete_structured(
            messages=[{"role": "user", "content": "hi"}],
            response_model=Verdict,
            model="fake-model",
        )


def test_from_settings_happy_path_configures_client() -> None:
    """I4: `from_settings`'s happy path is the module's only lines with no other test (75-81) —
    `LLM_BASE_URL` is the PRD §4 provider-swap knob, so a wiring slip (e.g. dropping `base_url=`)
    must fail here rather than only surface on the owner's live run. Reads the SDK client at
    `._client` — an external seam with no public accessor on `OpenAICompatibleLLMClient`; `tests/`
    is out of the mypy strict gate's scope (CONVENTIONS.md §9), so this private-attribute read
    does not affect it.
    """
    settings = Settings(
        llm_provider="openai",
        cheap_model="m",
        model_prices_json={"m": {"input_per_mtok": "0.15", "output_per_mtok": "0.60"}},
        llm_base_url="http://example.test/v1",
    )

    client = OpenAICompatibleLLMClient.from_settings(settings)

    sdk_client = client._client
    assert str(sdk_client.base_url) == "http://example.test/v1/"
    assert sdk_client.timeout == 60.0
    assert sdk_client.max_retries == 2
    assert sdk_client.api_key == "unset"  # empty LLM_API_KEY default -> the "unset" placeholder


# --- m4 task-01 fix-1 (M6): a `choices: []` reply must map to LLMCallError, not IndexError ---

_TOOL_SPEC: dict[str, object] = {
    "name": "get_session_commands",
    "description": "Return the full command list for a session.",
    "parameters": {"type": "object", "properties": {}},
}


async def test_complete_structured_empty_choices_raises_llm_call_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = _chat_completion_body(json.dumps(_VALID_VERDICT))
        body["choices"] = []
        return httpx.Response(200, json=body)

    client = OpenAICompatibleLLMClient(
        client=_mock_client(httpx.MockTransport(handler), max_retries=0),
        prices=_FAKE_PRICES,
        json_mode="json_object",
    )

    with pytest.raises(LLMCallError):
        await client.complete_structured(
            messages=[{"role": "user", "content": "hi"}],
            response_model=Verdict,
            model="fake-model",
        )


async def test_complete_with_tools_empty_choices_raises_llm_call_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = _chat_completion_body(json.dumps(_VALID_VERDICT))
        body["choices"] = []
        return httpx.Response(200, json=body)

    client = OpenAICompatibleLLMClient(
        client=_mock_client(httpx.MockTransport(handler), max_retries=0),
        prices=_FAKE_PRICES,
        json_mode="json_object",
    )

    with pytest.raises(LLMCallError):
        await client.complete_with_tools(
            messages=[{"role": "user", "content": "hi"}],
            tools=[_TOOL_SPEC],
            response_model=Verdict,
            model="fake-model",
        )


# --- m6 task-03 carried M5 item: worker/llm_client.py:94's `timeout=60.0` literal -> setting ---


def test_from_settings_uses_llm_timeout_s() -> None:
    """`worker/llm_client.py:94`'s `timeout=60.0` literal becomes
    `timeout=settings.llm_timeout_s` (CONVENTIONS.md §7: never hardcode a timeout). At RED,
    `Settings` has no `llm_timeout_s` field yet — pydantic-settings' `extra="ignore"`
    (`core/config.py`) silently drops the unknown constructor kwarg below rather than raising, so
    `client._client.timeout` still reads the hardcoded `60.0`, not `12.5`: the assertion, not
    construction, is what fails (mirrors `tests/test_ingest_body_cap.py`'s and
    `tests/test_worker_job.py`'s use of the same `extra="ignore"` RED shape).
    """
    settings = Settings(
        llm_provider="openai",
        cheap_model="m",
        model_prices_json={"m": {"input_per_mtok": "0.15", "output_per_mtok": "0.60"}},
        llm_timeout_s=12.5,
    )

    client = OpenAICompatibleLLMClient.from_settings(settings)

    # `client._client.timeout` is a plain float when the SDK is constructed with `timeout=<float>`
    # (verified against the installed SDK at briefing — same seam
    # `test_from_settings_happy_path_configures_client` reads above).
    assert client._client.timeout == 12.5
