"""scripts/board_audit.py counts failed rounds per subject from board files."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "board_audit.py"


def _load():
    spec = importlib.util.spec_from_file_location("board_audit", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _write(path: Path, text: str, order: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    os.utime(path, (1_000_000 + order, 1_000_000 + order))


def _task(board: Path, task: str, subject: str, order: int) -> None:
    lines = ["---", "contract: task/v1", f"id: {task}", "owner: reviewer-1", "state: done"]
    if subject:
        lines.append(f"subject: {subject}")
    _write(board / "tasks" / f"{task}.md", "\n".join([*lines, "acceptance: x", "---", ""]), order)


def _result(board: Path, task: str, author: str, outcome: str, order: int) -> None:
    text = "\n".join(
        [
            "---",
            "contract: result/v1",
            f"task: {task}",
            f"author: {author}",
            f"outcome: {outcome}",
            "---",
            "",
        ]
    )
    _write(board / "results" / f"{task}.md", text, order)


def test_failed_rounds_count_per_subject_across_tasks(tmp_path: Path) -> None:
    board = tmp_path / "board"
    for order, outcome in enumerate(["fail", "fail", "fail", "pass"]):
        task = f"t{order}"
        _task(board, task, "issue-7", order)
        _result(board, task, "reviewer-1", outcome, order)
    _task(board, "t9", "", 9)
    _result(board, "t9", "implementer-2", "pass", 9)
    _write(
        board / "status.md",
        "---\ncontract: status/v1\nstate: blocked\nquestions:\n"
        "  - id: a\n    ask: one?\n    answer: yes\n  - id: b\n    ask: two?\n---\n",
        10,
    )

    report = _load().audit(board)

    assert report["subjects_failed_3_or_more"] == {"issue-7": 3}
    assert report["longest_fail_streak"] == ("issue-7", 3)
    assert report["longest_fail_streak_by_role"] == ("reviewer", 3)
    assert report["results_without_subject"] == 1
    assert report["pass_rate_by_role"] == {"implementer": 1.0, "reviewer": 0.25}
    assert report["state"] == "blocked"
    assert report["open_questions"] == 1


def test_a_result_subject_wins_over_its_task(tmp_path: Path) -> None:
    board = tmp_path / "board"
    _task(board, "t1", "from-task", 1)
    _write(
        board / "results" / "t1.md",
        "---\ncontract: result/v1\ntask: t1\nauthor: verifier-1\n"
        "outcome: fail\nsubject: from-result\n---\n",
        1,
    )
    report = _load().audit(board)
    assert report["longest_fail_streak"] == ("from-result", 1)


def test_questions_count_at_either_indent_and_with_crlf(tmp_path: Path) -> None:
    board = tmp_path / "board"
    (board / "tasks").mkdir(parents=True)
    (board / "status.md").write_bytes(
        b"---\r\nstate: blocked\r\nquestions:\r\n- id: a\r\n  ask: one?\r\n"
        b"- id: b\r\n  ask: two?\r\n  answer: no\r\n---\r\n"
    )
    report = _load().audit(board)
    assert report["state"] == "blocked"
    assert report["open_questions"] == 1


def test_a_folder_that_is_not_a_board_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _load().main([str(tmp_path)]) == 1
    assert "not a board" in capsys.readouterr().err
