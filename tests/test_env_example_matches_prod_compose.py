"""`.env.example`'s model ids and prices must equal the production compose's `x-shared-env`.

Nothing else pins the example's VALUES: the structural tests only check shape, so a wrong price or
a mispaired id (e.g. `gpt-5.4-mini` priced at `gpt-4o-mini`'s rates) in either the active Claude
block or the commented OpenAI fallback block would pass every other test. The compose file prices
all four ids (Claude active, gpt for the rollback), so both blocks are compared against it.
"""

from __future__ import annotations

import json
import re
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

from tests.test_openai_fallback_example_boots import _fallback_env

_REPO_ROOT = Path(__file__).resolve().parent.parent
_ENV_EXAMPLE = _REPO_ROOT / ".env.example"
_COMPOSE = _REPO_ROOT / "infra" / "deploy" / "prod" / "docker-compose.yml"
_ASSIGNMENT = re.compile(r"^([A-Z_][A-Z0-9_]*)=(.*)$")


def _active_env() -> dict[str, str]:
    values: dict[str, str] = {}
    for line in _ENV_EXAMPLE.read_text().splitlines():
        match = _ASSIGNMENT.match(line)
        if match:
            value = match.group(2).strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
                value = value[1:-1]
            values[match.group(1)] = value
    return values


def _compose_shared_env() -> dict[str, Any]:
    shared = yaml.safe_load(_COMPOSE.read_text())["x-shared-env"]
    assert isinstance(shared, dict)
    return shared


def _assert_cheap_not_dearer_than_strong(env: dict[str, str]) -> None:
    prices = json.loads(env["MODEL_PRICES_JSON"])
    cheap, strong = prices[env["CHEAP_MODEL"]], prices[env["STRONG_MODEL"]]
    for key in ("input_per_mtok", "output_per_mtok"):
        assert Decimal(cheap[key]) <= Decimal(strong[key]), (
            f"CHEAP_MODEL {env['CHEAP_MODEL']} {key} exceeds STRONG_MODEL "
            f"{env['STRONG_MODEL']}: the tiers look swapped"
        )


def test_active_block_ids_and_prices_equal_prod_compose() -> None:
    active = _active_env()
    shared = _compose_shared_env()
    compose_prices = json.loads(shared["MODEL_PRICES_JSON"])
    example_prices = json.loads(active["MODEL_PRICES_JSON"])

    assert active["LLM_PROVIDER"] == shared["LLM_PROVIDER"]
    assert active["CHEAP_MODEL"] == shared["CHEAP_MODEL"]
    assert active["STRONG_MODEL"] == shared["STRONG_MODEL"]
    for model_id in (active["CHEAP_MODEL"], active["STRONG_MODEL"]):
        assert example_prices[model_id] == compose_prices[model_id], model_id
    _assert_cheap_not_dearer_than_strong(active)


def test_fallback_block_prices_equal_prod_compose_prices() -> None:
    fallback = _fallback_env()
    compose_prices = json.loads(_compose_shared_env()["MODEL_PRICES_JSON"])
    fallback_prices = json.loads(fallback["MODEL_PRICES_JSON"])

    assert fallback["CHEAP_MODEL"] in compose_prices
    assert fallback["STRONG_MODEL"] in compose_prices
    assert set(fallback_prices) == {fallback["CHEAP_MODEL"], fallback["STRONG_MODEL"]}
    for model_id, price in fallback_prices.items():
        assert price == compose_prices[model_id], model_id
    _assert_cheap_not_dearer_than_strong(fallback)
