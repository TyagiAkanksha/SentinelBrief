"""Docs guard: the deploy env checklist documents the optional `PAUSED_SINCE` web variable."""

from __future__ import annotations

from pathlib import Path

CHECKLIST = Path(__file__).resolve().parent.parent / "infra" / "deploy" / "env-checklist.md"


def test_env_checklist_lists_paused_since_as_an_optional_web_runtime_variable() -> None:
    lines = CHECKLIST.read_text(encoding="utf-8").splitlines()

    assert any("`PAUSED_SINCE`" in line and "YYYY-MM-DD" in line for line in lines)
