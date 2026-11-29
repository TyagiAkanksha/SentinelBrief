"""The nightly's effective model configuration must equal `evals/baseline.json`'s.

Regression for a silently-disabled cost gate: the committed baseline's `model_config` had drifted
from what the nightly actually runs (judge off vs on, then gpt vs Claude ids), and PRD §7.4's
cost-rise condition only applies while the run's config equals the baseline's -- so for ~70 days
the condition never fired and the only signal was `config=CHANGED` on the GATE log line.

This runs the nightly's real `evals.run` argv through the real `evals.run.main` (no network: every
LLM call fails with an injected fake) under the workflow's real job `env`, captures the config
`evals.run.run_model_config` builds -- the one place the gate itself compares -- and asserts it
equals the committed baseline's. No config shape is re-implemented here.
"""

from __future__ import annotations

import shlex
import string
from pathlib import Path
from typing import Any

import pytest
import yaml

import evals.run as run_mod
from core.config import Settings
from core.errors import LLMCallError
from evals.gate import load_baseline

_REPO_ROOT = Path(__file__).resolve().parent.parent
_WORKFLOW_PATH = _REPO_ROOT / ".github" / "workflows" / "nightly-eval.yml"
_BASELINE_PATH = _REPO_ROOT / "evals" / "baseline.json"
_RUN_MODULE = "evals.run"


class _AlwaysFailingLLM:
    """Every call fails: no triage or judge call can succeed, and nothing touches the network."""

    async def complete_structured(self, **_: Any) -> Any:
        raise LLMCallError("nightly config test: no network")

    async def complete_with_tools(self, **_: Any) -> Any:
        raise LLMCallError("nightly config test: no network")


def _nightly_job_env_and_argv() -> tuple[dict[str, str], list[str]]:
    """The nightly job's `env` and the argv after `python -m evals.run`, `$VAR`s expanded."""
    workflow = yaml.safe_load(_WORKFLOW_PATH.read_text())
    job = workflow["jobs"]["nightly-eval"]
    env = {k: str(v) for k, v in job["env"].items()}
    steps = [s for s in job["steps"] if f"-m {_RUN_MODULE}" in str(s.get("run", ""))]
    assert len(steps) == 1, "expected exactly one step invoking evals.run"
    lines = [ln for ln in steps[0]["run"].splitlines() if f"-m {_RUN_MODULE}" in ln]
    assert len(lines) == 1
    expanded = string.Template(lines[0]).safe_substitute(env)
    argv = shlex.split(expanded)
    return env, argv[argv.index(_RUN_MODULE) + 1 :]


def test_nightly_effective_config_equals_committed_baseline(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    env, argv = _nightly_job_env_and_argv()
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("LLM_API_KEY", "sk-test-dummy")  # never the real repo secret
    monkeypatch.chdir(_REPO_ROOT)

    captured: list[dict[str, Any]] = []
    real = run_mod.run_model_config

    def spy(*args: Any, **kwargs: Any) -> dict[str, Any]:
        config = real(*args, **kwargs)
        captured.append(config)
        return config

    monkeypatch.setattr(run_mod, "run_model_config", spy)

    out_dir = tmp_path / "out"
    assert "--output-dir" in argv  # redirect the artifact away from the real evals/results
    argv[argv.index("--output-dir") + 1] = str(out_dir)
    run_mod.main(argv, llm=_AlwaysFailingLLM())  # type: ignore[arg-type]

    assert captured, "evals.run never built a model config (the run failed before scoring)"
    baseline = load_baseline(_BASELINE_PATH)
    assert captured[-1] == baseline.model_config, (
        "the nightly configuration differs from the baseline's, so the gate's cost condition is "
        "disabled (PRD §7.4 applies cost-rise only while the configs are equal) -- re-record the "
        "baseline with `evals.run --write-baseline --force-baseline` under the nightly's env.\n"
        f"nightly : {captured[-1]}\nbaseline: {baseline.model_config}"
    )
