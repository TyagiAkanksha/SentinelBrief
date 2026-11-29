"""The commented OpenAI fallback in `.env.example` must actually boot (the documented rollback).

Parses the three-space `#   KEY=VALUE` lines of the fallback block, builds `Settings` from them,
then runs the same construction chain `worker.main.startup` uses (`build_llm_client` +
`TriagePipeline.from_settings`), with no network and a dummy key.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from core.config import Settings
from worker.llm_client import OpenAICompatibleLLMClient
from worker.llm_factory import build_llm_client
from worker.triage import TriagePipeline

_ENV_EXAMPLE = Path(__file__).resolve().parent.parent / ".env.example"
_FALLBACK_HEADER = "# OpenAI / NVIDIA NIM fallback"
_FALLBACK_LINE = re.compile(r"^#\s{3}([A-Z][A-Z0-9_]*)=(.*)$")


def _fallback_env() -> dict[str, str]:
    """KEY=VALUE pairs from the run of `#   KEY=VALUE` lines under the fallback header only."""
    env: dict[str, str] = {}
    in_block = False
    for line in _ENV_EXAMPLE.read_text().splitlines():
        if line.startswith(_FALLBACK_HEADER):
            in_block = True
            continue
        match = _FALLBACK_LINE.match(line)
        if match is None:
            if in_block and env:
                break  # the block is the header's comment, then one run of `#   KEY=VALUE`
            continue
        if not in_block:
            continue
        value = match.group(2).strip()
        if len(value) >= 2 and value[0] == value[-1] == "'":
            value = value[1:-1]
        env[match.group(1)] = value
    return env


@pytest.fixture
def fallback_settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)
    for key, value in _fallback_env().items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("LLM_API_KEY", "sk-test-dummy")
    return Settings()


def test_fallback_block_sets_openai_provider_and_distinct_gpt_tiers() -> None:
    env = _fallback_env()

    assert env["LLM_PROVIDER"] == "openai"
    assert env["CHEAP_MODEL"].startswith("gpt-")
    assert env["STRONG_MODEL"].startswith("gpt-")
    assert env["CHEAP_MODEL"] != env["STRONG_MODEL"]


def test_fallback_prices_both_tiers(fallback_settings: Settings) -> None:
    prices = fallback_settings.model_prices_json

    assert {fallback_settings.cheap_model, fallback_settings.strong_model} <= set(prices)


def test_fallback_builds_openai_compatible_client(fallback_settings: Settings) -> None:
    assert isinstance(build_llm_client(fallback_settings), OpenAICompatibleLLMClient)


def test_fallback_boots_the_triage_pipeline(fallback_settings: Settings) -> None:
    llm = build_llm_client(fallback_settings)

    pipeline = TriagePipeline.from_settings(fallback_settings, llm=llm)

    assert pipeline.tool_names
