"""Pins Claude as the default LLM provider (claude-default task 1, owner decision 2026-11-28).

`Settings().llm_provider` defaults to `"anthropic"`, `.env.example` ships the Claude tiers and
prices as its active LLM block, and the OpenAI-compatible client stays reachable as an explicit
opt-in fallback. Reads the real tracked `.env.example` (no fixture, no mock).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from core.config import Settings
from worker.anthropic_llm_client import AnthropicLLMClient
from worker.llm_client import OpenAICompatibleLLMClient
from worker.llm_factory import build_llm_client

_ENV_EXAMPLE = Path(__file__).resolve().parent.parent / ".env.example"
_ASSIGNMENT = re.compile(r"^([A-Z_][A-Z0-9_]*)=(.*)$")
_DUMMY_KEY = "sk-test-dummy"
_HAIKU = "claude-haiku-5-5"
_SONNET = "claude-sonnet-5-5"
_PRICE = {"input_per_mtok": "0.10", "output_per_mtok": "0.50"}


def _uncommented_values() -> dict[str, str]:
    """Every uncommented `NAME=value` line of `.env.example`, one quote pair stripped."""
    values: dict[str, str] = {}
    for line in _ENV_EXAMPLE.read_text().splitlines():
        match = _ASSIGNMENT.match(line)
        if match:
            value = match.group(2).strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
                value = value[1:-1]
            values[match.group(1)] = value
    return values


def test_settings_llm_provider_defaults_to_anthropic(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_PROVIDER", raising=False)

    assert Settings().llm_provider == "anthropic"


def test_env_example_active_provider_is_anthropic() -> None:
    assert _uncommented_values().get("LLM_PROVIDER") == "anthropic"


def test_env_example_model_tiers_are_distinct_claude_ids() -> None:
    values = _uncommented_values()
    cheap, strong = values.get("CHEAP_MODEL", ""), values.get("STRONG_MODEL", "")

    assert cheap.startswith("claude-")
    assert strong.startswith("claude-")
    assert cheap != strong


def test_env_example_both_tiers_are_priced() -> None:
    values = _uncommented_values()
    prices = json.loads(values["MODEL_PRICES_JSON"])

    assert values["CHEAP_MODEL"] in prices
    assert values["STRONG_MODEL"] in prices


def test_env_example_has_no_uncommented_gpt_model_id() -> None:
    offenders = {k: v for k, v in _uncommented_values().items() if "gpt-" in v}

    assert not offenders, f"uncommented gpt-* value(s) in .env.example: {sorted(offenders)}"


def test_default_provider_with_claude_ids_builds_anthropic_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    settings = Settings(
        llm_api_key=_DUMMY_KEY,
        cheap_model=_HAIKU,
        strong_model=_SONNET,
        model_prices_json={_HAIKU: _PRICE, _SONNET: _PRICE},
    )

    assert isinstance(build_llm_client(settings), AnthropicLLMClient)


def test_explicit_openai_provider_with_gpt_ids_still_builds_openai_client() -> None:
    settings = Settings(
        llm_provider="openai",
        llm_api_key=_DUMMY_KEY,
        cheap_model="gpt-5.4-mini",
        strong_model="gpt-5.4",
        model_prices_json={"gpt-5.4-mini": _PRICE, "gpt-5.4": _PRICE},
    )

    assert isinstance(build_llm_client(settings), OpenAICompatibleLLMClient)
