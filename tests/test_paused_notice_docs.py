"""Docs guard: the deploy env checklist documents the optional `PAUSED_SINCE` web variable."""

from __future__ import annotations

from pathlib import Path

CHECKLIST = Path(__file__).resolve().parent.parent / "infra" / "deploy" / "env-checklist.md"


def test_env_checklist_lists_paused_since_as_an_optional_web_runtime_variable() -> None:
    lines = CHECKLIST.read_text(encoding="utf-8").splitlines()

    assert any("`PAUSED_SINCE`" in line and "YYYY-MM-DD" in line for line in lines)


def _web_runtime_section() -> list[str]:
    lines = CHECKLIST.read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("## `web` — runtime"))
    end = next(
        (i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")),
        len(lines),
    )
    return lines[start:end]


def _paused_since_rows(section: list[str]) -> list[int]:
    return [i for i, line in enumerate(section) if line.startswith("| `PAUSED_SINCE` |")]


def test_paused_since_row_is_inside_the_web_runtime_table() -> None:
    section = _web_runtime_section()
    rows = _paused_since_rows(section)

    assert len(rows) == 1
    assert rows[0] > 0
    assert section[rows[0] - 1].startswith("|")


def test_paused_since_row_says_to_quote_the_date() -> None:
    section = _web_runtime_section()
    rows = _paused_since_rows(section)
    assert len(rows) == 1
    row = section[rows[0]]

    assert '"2026-12-05"' in row
    assert "quote it" in row.lower()


def test_paused_since_row_says_ending_the_pause_means_deleting_the_line() -> None:
    section = _web_runtime_section()
    rows = _paused_since_rows(section)
    assert len(rows) == 1

    assert "delete the line" in section[rows[0]].lower()


def test_web_runtime_closing_sentence_names_the_optional_variable() -> None:
    section = _web_runtime_section()
    last_table = max(i for i, line in enumerate(section) if line.startswith("|"))
    closing = " ".join(" ".join(section[last_table + 1 :]).split())

    assert "`PAUSED_SINCE`" in closing
    assert "never receives a backend secret" in closing
    assert "No other variables — the" not in closing
