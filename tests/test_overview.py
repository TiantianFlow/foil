"""Overview state and reason for synthetic boards. Fixed clock, invented names."""

from __future__ import annotations

import json
import os
import subprocess
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from foil.overview import collect, goal, timeline
from foil.project import foil_root
from tests.test_mail_board_ops import _repo

AT = datetime(2026, 12, 28, 15, 0, 0, tzinfo=UTC)


def _stamp(delta: timedelta) -> str:
    return (AT - delta).strftime("%Y-%m-%dT%H:%M:%SZ")


def _mail_name(when: datetime, sender: str, token: str) -> str:
    return when.strftime("%Y%m%dT%H%M%SZ") + f"-{sender}-{token}.md"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _board(repo: Path) -> Path:
    return foil_root(repo) / "fleets" / "main" / "board"


def _registry(repo: Path, seats: dict[str, dict[str, str]]) -> None:
    path = foil_root(repo) / "fleets" / "main" / "run" / "registry.json"
    payload = {
        "schema_version": 1,
        "fleet_id": "main",
        "tmux_session": "s",
        "lead": "lead",
        "seats": seats,
        "rotation": {},
    }
    path.write_text(json.dumps(payload) + "\n", encoding="utf-8")


def _seat(name: str, template: str, state: str = "alive") -> dict[str, str]:
    return {
        "name": name,
        "template": template,
        "harness": "fake",
        "model": "",
        "window_id": "@1",
        "state": state,
        "worktree": "",
        "branch": "",
        "session_id": "",
    }


def _rows(monkeypatch: pytest.MonkeyPatch, mapping: dict[str, str]) -> None:
    def fake(root, registry, directory=None, **_kwargs):
        rows = []
        for name, record in sorted(registry.get("seats", {}).items()):
            rows.append(
                {
                    "name": name,
                    "template": record.get("template", ""),
                    "state": mapping.get(name, "idle"),
                }
            )
        return rows

    monkeypatch.setattr("foil.overview._overview_seats", fake)
    monkeypatch.setattr("foil.lifecycle.seat_rows", fake)


def _status(
    board: Path,
    extra: str = "",
    state: str = "working",
    questions: str = "[]",
    ago: timedelta = timedelta(minutes=5),
) -> None:
    _write(
        board / "status.md",
        "---\ncontract: status/v1\n"
        f"state: {state}\nupdated: {_stamp(ago)}\n"
        f"questions: {questions}\n{extra}---\n## Mandate\nDone when: the export ships.\n",
    )


def _task(board: Path, name: str, owner: str) -> None:
    _write(
        board / "tasks" / f"{name}.md",
        f"---\ncontract: task/v1\nid: {name}\nowner: {owner}\nstate: open\n"
        f"acceptance: ok\n---\n# {name} title\n",
    )


def _dispatch(board: Path, owner: str, task: str, when: datetime) -> None:
    _write(
        board / "mail" / owner / _mail_name(when, "lead", "aaaaaaaa"),
        "---\ncontract: mail/v1\nfrom: lead\n"
        f"to: {owner}\ntime: {when.strftime('%Y-%m-%dT%H:%M:%SZ')}\n---\n\n"
        f"Please do tasks/{task}.md\n",
    )


def _return(board: Path, author: str, task: str, when: datetime) -> None:
    _write(
        board / "results" / f"{task}.md",
        f"---\ncontract: result/v1\ntask: {task}\nauthor: {author}\noutcome: pass\n---\nDone.\n",
    )
    _write(
        board / "mail" / "lead" / _mail_name(when, author, "bbbbbbbb"),
        "---\ncontract: mail/v1\nfrom: "
        f"{author}\nto: lead\ntime: {when.strftime('%Y-%m-%dT%H:%M:%SZ')}\n---\n\n"
        f"See results/{task}.md\n",
    )


def _record(repo: Path, monkeypatch: pytest.MonkeyPatch, seats: dict[str, str]) -> dict:
    _rows(monkeypatch, seats)
    return goal(repo, "main", "demo", at=AT)


def test_01_open_human_question_beats_busy_worker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    board = _board(repo)
    _registry(repo, {"lead": _seat("lead", "lead"), "builder-1": _seat("builder-1", "implementer")})
    _status(board, questions="\n  - id: ask1\n    ask: Which reading?\n    owner: human\n")
    rec = _record(repo, monkeypatch, {"lead": "idle", "builder-1": "working"})
    assert rec["state"] == "needs_you" and rec["reason"] == "question"


def test_02_question_answered_five_minutes_ago(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    board = _board(repo)
    _registry(repo, {"lead": _seat("lead", "lead")})
    _status(board, questions="\n  - id: ask1\n    ask: Which reading?\n    owner: human\n")
    when = AT - timedelta(minutes=5)
    _write(
        board / "mail" / "lead" / _mail_name(when, "user", "cccccccc"),
        "---\ncontract: mail/v1\nfrom: user\nto: lead\n"
        f"time: {when.strftime('%Y-%m-%dT%H:%M:%SZ')}\n---\n\nquestion: ask1\n\nkeep\n",
    )
    rec = _record(repo, monkeypatch, {"lead": "idle"})
    assert rec["state"] == "moving" and rec["reason"] == "answered"


def test_03_old_answer_then_busy_worker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _repo(tmp_path, monkeypatch)
    board = _board(repo)
    _registry(repo, {"lead": _seat("lead", "lead"), "builder-1": _seat("builder-1", "implementer")})
    _status(
        board,
        questions="\n  - id: ask1\n    ask: Which reading?\n    owner: human\n",
        ago=timedelta(minutes=40),
    )
    when = AT - timedelta(minutes=40)
    _write(
        board / "mail" / "lead" / _mail_name(when, "user", "cccccccc"),
        "---\ncontract: mail/v1\nfrom: user\nto: lead\n"
        f"time: {when.strftime('%Y-%m-%dT%H:%M:%SZ')}\n---\n\nquestion: ask1\n\nkeep\n",
    )
    rec = _record(repo, monkeypatch, {"lead": "idle", "builder-1": "idle"})
    assert rec["state"] == "stalled" and rec["reason"] == "answer_unread"
    rec = _record(repo, monkeypatch, {"lead": "idle", "builder-1": "working"})
    assert rec["state"] == "moving" and rec["reason"] == "running"


def test_04_master_question_active(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _repo(tmp_path, monkeypatch)
    board = _board(repo)
    _registry(repo, {"lead": _seat("lead", "lead")})
    _status(board, questions="\n  - id: askm\n    ask: Merge now?\n    owner: master\n")
    rec = _record(repo, monkeypatch, {"lead": "idle"})
    assert rec["state"] == "waiting" and rec["reason"] == "master"


def test_05_task_dispatched_ten_minutes_ago(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    board = _board(repo)
    _registry(repo, {"lead": _seat("lead", "lead"), "builder-1": _seat("builder-1", "implementer")})
    _status(board)
    _task(board, "t1", "builder-1")
    _dispatch(board, "builder-1", "t1", AT - timedelta(minutes=10))
    rec = _record(repo, monkeypatch, {"lead": "idle", "builder-1": "idle"})
    assert rec["state"] == "moving" and rec["reason"] == "running"


def test_06_open_task_quiet_holder_idle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _repo(tmp_path, monkeypatch)
    board = _board(repo)
    _registry(repo, {"lead": _seat("lead", "lead"), "builder-1": _seat("builder-1", "implementer")})
    _status(board, ago=timedelta(minutes=45))
    _task(board, "t1", "builder-1")
    _dispatch(board, "builder-1", "t1", AT - timedelta(minutes=45))
    rec = _record(repo, monkeypatch, {"lead": "idle", "builder-1": "idle"})
    assert rec["state"] == "stalled" and rec["reason"] == "quiet"


def test_07_open_task_holder_working(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _repo(tmp_path, monkeypatch)
    board = _board(repo)
    _registry(repo, {"lead": _seat("lead", "lead"), "builder-1": _seat("builder-1", "implementer")})
    _status(board)
    _task(board, "t1", "builder-1")
    _dispatch(board, "builder-1", "t1", AT - timedelta(minutes=45))
    rec = _record(repo, monkeypatch, {"lead": "idle", "builder-1": "working"})
    assert rec["state"] == "moving" and rec["reason"] == "running"


def test_08_open_task_holder_dead(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _repo(tmp_path, monkeypatch)
    board = _board(repo)
    _registry(repo, {"lead": _seat("lead", "lead"), "builder-1": _seat("builder-1", "implementer")})
    _status(board, ago=timedelta(minutes=45))
    _task(board, "t1", "builder-1")
    _dispatch(board, "builder-1", "t1", AT - timedelta(minutes=45))
    rec = _record(repo, monkeypatch, {"lead": "idle", "builder-1": "dead"})
    assert rec["state"] == "stalled" and rec["reason"] == "seat_down"


def test_09_archived_holder_is_lost(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _repo(tmp_path, monkeypatch)
    board = _board(repo)
    _registry(repo, {"lead": _seat("lead", "lead")})
    _status(board)
    _task(board, "t1", "builder-1")
    _dispatch(board, "builder-1", "t1", AT - timedelta(minutes=10))
    rec = _record(repo, monkeypatch, {"lead": "idle"})
    assert rec["running"] == []
    assert any(item["kind"] == "lost_task" for item in rec["alerts"])


def test_10_resent_after_return_is_open(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _repo(tmp_path, monkeypatch)
    board = _board(repo)
    _registry(repo, {"lead": _seat("lead", "lead"), "builder-1": _seat("builder-1", "implementer")})
    _status(board)
    _task(board, "t1", "builder-1")
    _dispatch(board, "builder-1", "t1", AT - timedelta(minutes=40))
    _return(board, "builder-1", "t1", AT - timedelta(minutes=20))
    _write(
        board / "mail" / "builder-1" / _mail_name(AT - timedelta(minutes=5), "lead", "dddddddd"),
        "---\ncontract: mail/v1\nfrom: lead\nto: builder-1\n"
        f"time: {(AT - timedelta(minutes=5)).strftime('%Y-%m-%dT%H:%M:%SZ')}\n---\n\n"
        "Please do tasks/t1.md again\n",
    )
    rec = _record(repo, monkeypatch, {"lead": "idle", "builder-1": "idle"})
    assert rec["running"] and rec["running"][0]["task"] == "t1"


def test_11_result_file_without_message_closes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    board = _board(repo)
    _registry(repo, {"lead": _seat("lead", "lead"), "builder-1": _seat("builder-1", "implementer")})
    _status(board)
    _task(board, "t1", "builder-1")
    _dispatch(board, "builder-1", "t1", AT - timedelta(minutes=40))
    result = board / "results" / "t1.md"
    _write(
        result,
        "---\ncontract: result/v1\ntask: t1\nauthor: builder-1\noutcome: pass\n---\nDone.\n",
    )
    closed_at = (AT - timedelta(minutes=20)).timestamp()
    os.utime(result, (closed_at, closed_at))
    rec = _record(repo, monkeypatch, {"lead": "idle", "builder-1": "idle"})
    assert rec["running"] == []


def test_11b_resent_after_file_close_is_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    board = _board(repo)
    _registry(repo, {"lead": _seat("lead", "lead"), "builder-1": _seat("builder-1", "implementer")})
    _status(board)
    _task(board, "t1", "builder-1")
    _dispatch(board, "builder-1", "t1", AT - timedelta(minutes=40))
    result = board / "results" / "t1.md"
    _write(
        result,
        "---\ncontract: result/v1\ntask: t1\nauthor: builder-1\noutcome: pass\n---\nDone.\n",
    )
    past = (AT - timedelta(minutes=20)).timestamp()
    os.utime(result, (past, past))
    _write(
        board / "mail" / "builder-1" / _mail_name(AT - timedelta(minutes=5), "lead", "eeeeeeee"),
        "---\ncontract: mail/v1\nfrom: lead\nto: builder-1\n"
        f"time: {(AT - timedelta(minutes=5)).strftime('%Y-%m-%dT%H:%M:%SZ')}\n---\n\n"
        "Please do tasks/t1.md again\n",
    )
    rec = _record(repo, monkeypatch, {"lead": "idle", "builder-1": "idle"})
    assert rec["running"] and rec["running"][0]["task"] == "t1"


def test_12_wait_with_future_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _repo(tmp_path, monkeypatch)
    board = _board(repo)
    _registry(repo, {"lead": _seat("lead", "lead")})
    future = (AT + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    _status(board, extra=f'wait_on: "vendor"\ncheck_at: {future}\n')
    rec = _record(repo, monkeypatch, {"lead": "idle"})
    assert rec["state"] == "waiting" and rec["reason"] == "wait"


def test_13_wait_check_passed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _repo(tmp_path, monkeypatch)
    board = _board(repo)
    _registry(repo, {"lead": _seat("lead", "lead")})
    past = (AT - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    _status(board, extra=f'wait_on: "vendor"\ncheck_at: {past}\n')
    rec = _record(repo, monkeypatch, {"lead": "idle"})
    assert rec["state"] == "stalled" and rec["reason"] == "check_overdue"


def test_14_wait_without_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _repo(tmp_path, monkeypatch)
    board = _board(repo)
    _registry(repo, {"lead": _seat("lead", "lead")})
    _status(board, extra='wait_on: "vendor"\n')
    rec = _record(repo, monkeypatch, {"lead": "idle"})
    assert rec["state"] == "stalled" and rec["reason"] == "no_check_time"


def test_15_blocked_beats_busy_worker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _repo(tmp_path, monkeypatch)
    board = _board(repo)
    _registry(repo, {"lead": _seat("lead", "lead"), "builder-1": _seat("builder-1", "implementer")})
    _status(board, state="blocked")
    rec = _record(repo, monkeypatch, {"lead": "idle", "builder-1": "working"})
    assert rec["state"] == "stalled" and rec["reason"] == "blocked"


def test_16_done_with_followup_then_finished(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    board = _board(repo)
    _registry(repo, {"lead": _seat("lead", "lead")})
    _write(
        board / "status.md",
        "---\ncontract: status/v1\nstate: done\n"
        f"updated: {_stamp(timedelta(days=1))}\n"
        "questions:\n  - id: left\n    ask: Ship now?\n    owner: human\n---\n"
        "## Mandate\nDone when: shipped.\n",
    )
    rec = goal(repo, "main", "demo", at=AT)
    _rows(monkeypatch, {"lead": "idle"})
    rec = goal(repo, "main", "demo", at=AT)
    assert rec["state"] == "needs_you" and rec["reason"] == "followup"
    later = AT + timedelta(days=8)
    rec = goal(repo, "main", "demo", at=later)
    assert rec["state"] == "finished" and rec["reason"] == "done"


def test_17_done_in_refused_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _repo(tmp_path, monkeypatch)
    board = _board(repo)
    _registry(repo, {"lead": _seat("lead", "lead")})
    _write(
        board / "status.md",
        "---\ncontract: status/v1\nstate: done\nnow: working on #12\n"
        f"updated: {_stamp(timedelta(minutes=5))}\n---\n## Mandate\nDone when: shipped.\n",
    )
    rec = _record(repo, monkeypatch, {"lead": "idle"})
    assert rec["state"] == "finished" and rec["reason"] == "done"
    assert rec["status_file"] == "refused"
    assert any(item["kind"] == "status_refused" for item in rec["alerts"])


def test_18_working_refused_salvages_title(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    board = _board(repo)
    _registry(repo, {"lead": _seat("lead", "lead")})
    _write(
        board / "status.md",
        '---\ncontract: status/v1\nstate: working\ntitle: "Cedar export"\n'
        "now: working on #12\n"
        f"updated: {_stamp(timedelta(minutes=5))}\n---\n## Mandate\nDone when: shipped.\n",
    )
    rec = _record(repo, monkeypatch, {"lead": "idle"})
    assert rec["state"] == "unclear" and rec["reason"] == "refused"
    assert rec["title"] == "Cedar export"
    blob = json.dumps(rec)
    assert "contract: status/v1" not in blob
    assert "---" not in blob


def test_19_no_status_first_turn(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _registry(repo, {"lead": _seat("lead", "lead")})
    rec = _record(repo, monkeypatch, {"lead": "working"})
    assert rec["state"] == "moving" and rec["reason"] == "lead"


def test_20_empty_fleet_left_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _rows(monkeypatch, {})
    records = collect(at=AT)
    project = foil_root(repo).name
    assert all(item["fleet"] != "main" or item["project"] != project for item in records)


def test_21_fleet_paused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _repo(tmp_path, monkeypatch)
    board = _board(repo)
    _registry(repo, {"lead": _seat("lead", "lead")})
    _status(board)
    fleet = foil_root(repo) / "fleets" / "main"
    _write(fleet / "run" / "fleet.json", '{"paused": true}\n')
    rec = _record(repo, monkeypatch, {"lead": "idle"})
    assert rec["state"] == "stalled" and rec["reason"] == "paused"


def test_22_board_symlink(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _repo(tmp_path, monkeypatch)
    board = _board(repo)
    real = tmp_path / "board-real"
    board.rename(real)
    board.symlink_to(real)
    rec = goal(repo, "main", "demo", at=AT)
    assert rec["state"] == "unclear" and rec["reason"] == "linked"


def test_23_room_dispatch_and_return(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _repo(tmp_path, monkeypatch)
    board = _board(repo)
    _registry(repo, {"lead": _seat("lead", "lead"), "builder-1": _seat("builder-1", "implementer")})
    _status(board)
    _task(board, "t1", "builder-1")
    room = "aaaaaaaaaaaaaaaa"
    when = AT - timedelta(minutes=10)
    _write(
        board / "room" / room / f"{room}.md",
        "---\ncontract: room/v2\nfrom: lead\n"
        f"time: {when.strftime('%Y-%m-%dT%H:%M:%SZ')}\n"
        "members: [lead, builder-1]\nwakes: [builder-1]\n---\n\nSee tasks/t1.md\n",
    )
    rec = _record(repo, monkeypatch, {"lead": "idle", "builder-1": "idle"})
    assert rec["running"] and rec["running"][0]["task"] == "t1"
    later = AT - timedelta(minutes=2)
    _write(
        board / "results" / "t1.md",
        "---\ncontract: result/v1\ntask: t1\nauthor: builder-1\noutcome: pass\n---\nDone.\n",
    )
    _write(
        board / "room" / room / "20261228T145800000000Z-builder-1-bbbbbbbb.md",
        "---\ncontract: room/v2\nfrom: builder-1\n"
        f"time: {later.strftime('%Y-%m-%dT%H:%M:%SZ')}\n"
        "wakes: [lead]\n---\n\nSee results/t1.md\n",
    )
    rec = _record(repo, monkeypatch, {"lead": "idle", "builder-1": "idle"})
    assert rec["running"] == []


def test_24_brief_names_three_tasks_one_owned(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    board = _board(repo)
    _registry(repo, {"lead": _seat("lead", "lead"), "builder-1": _seat("builder-1", "implementer")})
    _status(board)
    _task(board, "t1", "builder-1")
    _task(board, "t2", "reviewer-1")
    _task(board, "t3", "reviewer-1")
    when = AT - timedelta(minutes=10)
    _write(
        board / "mail" / "builder-1" / _mail_name(when, "lead", "aaaaaaaa"),
        "---\ncontract: mail/v1\nfrom: lead\nto: builder-1\n"
        f"time: {when.strftime('%Y-%m-%dT%H:%M:%SZ')}\n---\n\n"
        "See tasks/t1.md tasks/t2.md tasks/t3.md\n",
    )
    rec = _record(repo, monkeypatch, {"lead": "idle", "builder-1": "idle"})
    assert [item["task"] for item in rec["running"]] == ["t1"]


def test_25_updated_a_day_in_the_future(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _repo(tmp_path, monkeypatch)
    board = _board(repo)
    _registry(repo, {"lead": _seat("lead", "lead")})
    future = (AT + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    path = board / "status.md"
    _write(
        path,
        "---\ncontract: status/v1\nstate: working\n"
        f"updated: {future}\nquestions: []\n---\n## Mandate\nDone when: shipped.\n",
    )
    rec = _record(repo, monkeypatch, {"lead": "working"})
    assert rec["state"] == "moving"


def test_26_one_fleet_raises(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _repo(tmp_path, monkeypatch)
    board = _board(repo)
    _registry(repo, {"lead": _seat("lead", "lead")})
    _status(board)
    _rows(monkeypatch, {"lead": "idle"})

    def boom(*_args, **_kwargs):
        raise OSError("broken")

    monkeypatch.setattr("foil.overview._tasks", boom)
    rec = goal(repo, "main", "demo", at=AT)
    assert rec["state"] == "unclear" and rec["reason"] == "error"


def _journal(repo: Path, event: str, when: datetime, **fields: str) -> None:
    fleet = foil_root(repo) / "fleets" / "main"
    path = fleet / "run" / "journal.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    line = {"time": when.strftime("%Y-%m-%dT%H:%M:%SZ"), "n": 1, "event": event, **fields}
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(line) + "\n")


def test_timeline_lists_dispatch_return_and_file_close(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    board = _board(repo)
    _registry(repo, {"lead": _seat("lead", "lead"), "builder-1": _seat("builder-1", "implementer")})
    _status(board)
    _task(board, "t1", "builder-1")
    _task(board, "t2", "builder-1")
    sent = AT - timedelta(minutes=20)
    back = AT - timedelta(minutes=5)
    _dispatch(board, "builder-1", "t1", sent)
    _return(board, "builder-1", "t1", back)
    later_send = AT - timedelta(minutes=15)
    _write(
        board / "mail" / "builder-1" / _mail_name(later_send, "lead", "dddddddd"),
        "---\ncontract: mail/v1\nfrom: lead\n"
        f"to: builder-1\ntime: {later_send.strftime('%Y-%m-%dT%H:%M:%SZ')}\n---\n\n"
        "Please do tasks/t2.md\n",
    )
    result = board / "results" / "t2.md"
    _write(
        result,
        "---\ncontract: result/v1\ntask: t2\nauthor: builder-1\noutcome: pass\n---\nDone.\n",
    )
    events = timeline(repo, "main")
    kinds = [(item["kind"], item["task"], item["approx"]) for item in events]
    assert ("dispatched", "t1", False) in kinds
    assert ("returned", "t1", False) in kinds
    assert ("dispatched", "t2", False) in kinds
    closed = [item for item in events if item["kind"] == "returned" and item["task"] == "t2"]
    assert len(closed) == 1 and closed[0]["approx"] is True
    assert closed[0]["target"] == "results/t2.md"
    assert events == sorted(events, key=lambda item: item["time"], reverse=True)
    for item in events:
        assert set(item) == {
            "time",
            "kind",
            "task",
            "title",
            "seat",
            "outcome",
            "text",
            "approx",
            "target",
        }


def test_timeline_asked_answered_status_seat_decided_merged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    board = _board(repo)
    fleet = foil_root(repo) / "fleets" / "main"
    _registry(repo, {"lead": _seat("lead", "lead")})
    asked = AT - timedelta(minutes=30)
    _write(
        board / "status.md",
        "---\ncontract: status/v1\nstate: working\n"
        f"updated: {asked.strftime('%Y-%m-%dT%H:%M:%SZ')}\n"
        "questions:\n  - id: ship\n    ask: Ship the notes?\n"
        "---\n## Mandate\nDone when: the export ships.\n",
    )
    from foil.statuslog import record

    record(fleet)
    answer_at = AT - timedelta(minutes=10)
    _write(
        board / "mail" / "lead" / _mail_name(answer_at, "user", "cccccccc"),
        "---\ncontract: mail/v1\nfrom: user\nto: lead\n"
        f"time: {answer_at.strftime('%Y-%m-%dT%H:%M:%SZ')}\n---\n\n"
        "question: ship\n\nyes\n",
    )
    _journal(repo, "decision", AT - timedelta(minutes=8), by="lead", text="Keep the notes.")
    _journal(repo, "pause", AT - timedelta(minutes=6), seat="builder-1")
    _journal(repo, "renew", AT - timedelta(minutes=4), seat="builder-1")
    _journal(repo, "kill", AT - timedelta(minutes=2), seat="builder-1")
    merged_at = (AT - timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    _write(
        fleet / "run" / "merged.json",
        json.dumps({"branch": "foil/goal-main", "into": "main", "at": merged_at}) + "\n",
    )
    events = timeline(repo, "main")
    kinds = [item["kind"] for item in events]
    assert "status" in kinds
    assert "asked" in kinds
    assert "answered" in kinds
    assert "decided" in kinds
    assert kinds.count("seat") == 3
    assert "merged" in kinds
    asked_event = next(item for item in events if item["kind"] == "asked")
    answered_event = next(item for item in events if item["kind"] == "answered")
    assert asked_event["text"] == "Ship the notes?"
    assert answered_event["time"] == answer_at.strftime("%Y-%m-%dT%H:%M:%SZ")
    assert asked_event["time"] <= answered_event["time"]


def _count_subprocesses(monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
    counts = {"git": 0, "tmux": 0}
    real = subprocess.run

    def wrapped(*args, **kwargs):
        argv = args[0] if args else kwargs.get("args")
        cmd = argv[0] if isinstance(argv, (list, tuple)) else str(argv)
        name = Path(str(cmd)).name
        if name == "git":
            counts["git"] += 1
        elif name == "tmux":
            counts["tmux"] += 1
        return real(*args, **kwargs)

    monkeypatch.setattr(subprocess, "run", wrapped)
    monkeypatch.setattr("foil.project.subprocess.run", wrapped)
    monkeypatch.setattr("foil.tmux.subprocess.run", wrapped)
    return counts


def _dead_seats(repo: Path, count: int) -> None:
    seats = {"lead": _seat("lead", "lead")}
    for index in range(count - 1):
        name = f"builder-{index}"
        seats[name] = _seat(name, "implementer")
        seats[name]["window_id"] = f"@{index + 2}"
    _registry(repo, seats)


def test_collect_subprocesses_do_not_grow_with_seats(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    board = _board(repo)
    _status(board)
    _dead_seats(repo, 50)
    counts = _count_subprocesses(monkeypatch)
    collect(at=AT)
    small_git, small_tmux = counts["git"], counts["tmux"]
    _dead_seats(repo, 550)
    counts["git"] = 0
    counts["tmux"] = 0
    collect(at=AT)
    assert counts["git"] == small_git
    assert counts["tmux"] == small_tmux
    assert counts["git"] <= 4
    assert counts["tmux"] <= 1
    from foil.inbox import collect_brief

    _dead_seats(repo, 50)
    counts["git"] = 0
    counts["tmux"] = 0
    collect_brief(repo, ["main"], "demo")
    brief_git, brief_tmux = counts["git"], counts["tmux"]
    _dead_seats(repo, 550)
    counts["git"] = 0
    counts["tmux"] = 0
    collect_brief(repo, ["main"], "demo")
    assert counts["git"] == brief_git
    assert counts["tmux"] == brief_tmux
    assert counts["git"] <= 4
    assert counts["tmux"] <= 2


def _age_clock(monkeypatch: pytest.MonkeyPatch, seconds: int = 3) -> None:
    later = time.time_ns() + seconds * 1_000_000_000
    monkeypatch.setattr("foil.store._now_ns", lambda: later)
    monkeypatch.setattr("foil.overview.time.time_ns", lambda: later)


def test_a_same_size_rewrite_is_read_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    board = _board(repo)
    _status(board)
    task = board / "tasks" / "same.md"
    task.parent.mkdir(parents=True, exist_ok=True)
    task.write_text("# AAAA\n", encoding="utf-8")
    from foil.overview import _read_file

    assert _read_file(task) == "# AAAA\n"
    goal(repo, "main", "demo", at=AT)
    _age_clock(monkeypatch)
    assert _read_file(task) == "# AAAA\n"
    before = task.stat()
    task.write_text("# BBBB\n", encoding="utf-8")
    os.utime(task, ns=(before.st_atime_ns, before.st_mtime_ns))
    assert task.stat().st_mtime_ns == before.st_mtime_ns
    assert task.stat().st_size == before.st_size
    _age_clock(monkeypatch)
    assert _read_file(task) == "# BBBB\n"
    goal(repo, "main", "demo", at=AT)


def test_a_file_changed_in_the_last_two_seconds_is_read_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    board = _board(repo)
    _status(board)
    task = board / "tasks" / "fresh.md"
    task.parent.mkdir(parents=True, exist_ok=True)
    task.write_text("# fresh\n", encoding="utf-8")
    from foil.overview import _read_file

    opened = {"n": 0}
    real = Path.open

    def counted(self: Path, *args: object, **kwargs: object):
        if self == task:
            opened["n"] += 1
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", counted)
    assert _read_file(task) == "# fresh\n"
    first = opened["n"]
    assert first >= 1
    assert _read_file(task) == "# fresh\n"
    assert opened["n"] > first
    _age_clock(monkeypatch)
    assert _read_file(task) == "# fresh\n"
    aged = opened["n"]
    assert _read_file(task) == "# fresh\n"
    assert opened["n"] == aged


def test_collect_reads_each_board_file_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    board = _board(repo)
    _registry(repo, {"lead": _seat("lead", "lead"), "builder-1": _seat("builder-1", "implementer")})
    _status(board, questions="\n  - id: ask1\n    ask: Which reading?\n    owner: human\n")
    _task(board, "t1", "builder-1")
    when = AT - timedelta(minutes=5)
    _write(
        board / "mail" / "lead" / _mail_name(when, "user", "cccccccc"),
        "---\ncontract: mail/v1\nfrom: user\nto: lead\n"
        f"time: {when.strftime('%Y-%m-%dT%H:%M:%SZ')}\n---\n\n"
        "question: ask1\nask: Which reading?\n\nkeep\n",
    )
    _write(
        board / "mail" / "user" / _mail_name(when, "lead", "dddddddd"),
        "---\ncontract: mail/v1\nfrom: lead\nto: user\n"
        f"time: {when.strftime('%Y-%m-%dT%H:%M:%SZ')}\n---\n\nhello\n",
    )
    from foil.board import write_mail_at

    write_mail_at(board, "user", "seat died.", "foil")
    opened: dict[str, int] = {}
    real = Path.open

    def counted(self: Path, *args: object, **kwargs: object):
        key = str(self)
        opened[key] = opened.get(key, 0) + 1
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", counted)
    collect(at=AT)
    board_opens = {path: n for path, n in opened.items() if str(board) in path}
    assert board_opens
    assert all(n == 1 for n in board_opens.values())


def test_two_names_for_one_file_are_read_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    board = _board(repo)
    task = board / "tasks" / "alias.md"
    task.parent.mkdir(parents=True, exist_ok=True)
    task.write_text("# alias\n", encoding="utf-8")
    other = board / "tasks" / "alias-link.md"
    os.link(task, other)
    from foil.overview import reading
    from foil.store import remembered_text

    opened = {"n": 0}
    real = Path.open

    def counted(self: Path, *args: object, **kwargs: object):
        if self in {task, other}:
            opened["n"] += 1
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", counted)
    with reading():
        assert remembered_text(task) == "# alias\n"
        assert remembered_text(other) == "# alias\n"
    assert opened["n"] == 1


def test_collect_checks_each_board_file_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    board = _board(repo)
    _registry(repo, {"lead": _seat("lead", "lead")})
    _status(board)
    _task(board, "t1", "lead")
    task = board / "tasks" / "t1.md"
    seen = {"n": 0}
    real_stat = Path.stat
    real_lstat = Path.lstat

    def counted_stat(self: Path, *, follow_symlinks: bool = True):
        if self == task and follow_symlinks:
            seen["n"] += 1
        return real_stat(self, follow_symlinks=follow_symlinks)

    def counted_lstat(self: Path):
        if self == task:
            seen["n"] += 1
        return real_lstat(self)

    monkeypatch.setattr(Path, "stat", counted_stat)
    monkeypatch.setattr(Path, "lstat", counted_lstat)
    collect(at=AT)
    assert seen["n"] == 1


def test_a_resolved_alias_is_read_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    board = _board(repo)
    task = board / "tasks" / "alias.md"
    task.parent.mkdir(parents=True, exist_ok=True)
    task.write_text("# alias\n", encoding="utf-8")
    linked = tmp_path / "board-link"
    linked.symlink_to(board)
    other = linked / "tasks" / "alias.md"
    from foil.overview import reading
    from foil.store import remembered_text

    opened = {"n": 0}
    real = Path.open

    def counted(self: Path, *args: object, **kwargs: object):
        if self.name == "alias.md":
            opened["n"] += 1
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", counted)
    with reading():
        assert remembered_text(task) == "# alias\n"
        assert remembered_text(other) == "# alias\n"
    assert opened["n"] == 1


def test_brief_indexes_each_delivery_log_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    board = _board(repo)
    _registry(repo, {"lead": _seat("lead", "lead")})
    _status(board)
    folder = board / "mail" / "builder-1"
    folder.mkdir(parents=True, exist_ok=True)
    for index in range(4):
        name = f"20200101T0000{index:02d}Z-lead-{index:08x}.md"
        (folder / name).write_text(
            "---\ncontract: mail/v1\nfrom: lead\nto: builder-1\n"
            "time: 2020-01-01T00:00:00Z\n---\n\nwork\n",
            encoding="utf-8",
        )
    from foil import mail_ops
    from foil.inbox import collect_brief

    calls = {"n": 0}
    real = mail_ops.read_log

    def counted(fleet: Path, seat: str):
        calls["n"] += 1
        return real(fleet, seat)

    monkeypatch.setattr(mail_ops, "read_log", counted)
    collect_brief(repo, ["main"], "demo")
    assert calls["n"] == 1


def test_stale_parse_does_not_hide_a_rewritten_task(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    board = _board(repo)
    _registry(repo, {"lead": _seat("lead", "lead"), "builder-1": _seat("builder-1", "implementer")})
    _status(board)
    task = board / "tasks" / "t1.md"
    _write(
        task,
        "---\ncontract: task/v1\nid: t1\nowner: builder-1\nstate: open\n"
        "acceptance: ok\n---\n# Old title\n",
    )
    _dispatch(board, "builder-1", "t1", AT - timedelta(minutes=10))
    _rows(monkeypatch, {"lead": "idle", "builder-1": "working"})
    from foil.overview import _parsed, _read_file, goal

    _age_clock(monkeypatch)
    text = _read_file(task)
    assert text is not None
    _parsed(task, text)
    _write(
        task,
        "---\ncontract: task/v1\nid: t1\nowner: builder-1\nstate: open\n"
        "acceptance: ok\n---\n# Newer title\n",
    )
    _age_clock(monkeypatch)
    fresh = _read_file(task)
    assert fresh is not None
    _parsed(task, fresh)
    record = goal(repo, "main", "demo", at=AT)
    assert [item["title"] for item in record["running"]] == ["Newer title"]


def test_unread_mail_with_bad_bytes_after_the_front_still_counts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    board = _board(repo)
    _registry(repo, {"lead": _seat("lead", "lead")})
    _status(board)
    when = AT - timedelta(minutes=5)
    path = board / "mail" / "user" / _mail_name(when, "lead", "bbbbbbbb")
    path.parent.mkdir(parents=True, exist_ok=True)
    head = (
        "---\ncontract: mail/v1\nfrom: lead\nto: user\n"
        f"time: {when.strftime('%Y-%m-%dT%H:%M:%SZ')}\n---\n\n"
    ).encode()
    path.write_bytes(head + b"x" * 9000 + b"\xff")
    record = collect(at=AT)[0]
    assert any(item["kind"] == "mail" for item in record["alerts"])
    from foil.inbox import collect as inbox_collect

    items = inbox_collect(repo, ["main"], "demo")
    assert any(item["kind"] == "mail" for item in items)


def test_unread_crlf_mail_still_counts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    board = _board(repo)
    _registry(repo, {"lead": _seat("lead", "lead")})
    _status(board)
    when = AT - timedelta(minutes=5)
    path = board / "mail" / "user" / _mail_name(when, "lead", "eeeeeeee")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(
        (
            "---\r\ncontract: mail/v1\r\nfrom: lead\r\nto: user\r\n"
            f"time: {when.strftime('%Y-%m-%dT%H:%M:%SZ')}\r\n---\r\n\r\nhello\r\n"
        ).encode()
    )
    record = collect(at=AT)[0]
    assert any(item["kind"] == "mail" for item in record["alerts"])
    from foil.inbox import collect as inbox_collect

    items = inbox_collect(repo, ["main"], "demo")
    assert any(item["id"] == f"mail:mail/user/{path.name}" for item in items)


class _FrozenStat:
    def __init__(self, info: os.stat_result, **fields: int) -> None:
        self._info = info
        self._fields = fields

    def __getattr__(self, name: str) -> int:
        if name in self._fields:
            return self._fields[name]
        return getattr(self._info, name)


def test_a_new_inode_is_read_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    board = _board(repo)
    _status(board)
    task = board / "tasks" / "inode.md"
    task.parent.mkdir(parents=True, exist_ok=True)
    task.write_text("# AAAA\n", encoding="utf-8")
    from foil.overview import _read_file
    from foil.store import read_lstat

    _age_clock(monkeypatch)
    assert _read_file(task) == "# AAAA\n"
    before = task.lstat()
    other = board / "tasks" / "inode-new.md"
    other.write_text("# BBBB\n", encoding="utf-8")
    os.replace(other, task)
    os.utime(task, ns=(before.st_atime_ns, before.st_mtime_ns))
    after = task.lstat()
    assert after.st_size == before.st_size
    assert after.st_ino != before.st_ino
    real = read_lstat

    def frozen(path: Path) -> os.stat_result:
        info = real(path)
        if path == task:
            return _FrozenStat(  # type: ignore[return-value]
                info,
                st_mtime_ns=before.st_mtime_ns,
                st_ctime_ns=before.st_ctime_ns,
                st_size=before.st_size,
            )
        return info

    monkeypatch.setattr("foil.store.read_lstat", frozen)
    monkeypatch.setattr("foil.overview.read_lstat", frozen)
    _age_clock(monkeypatch)
    assert _read_file(task) == "# BBBB\n"


def test_a_kept_parse_does_not_keep_the_file_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    board = _board(repo)
    _status(board)
    task = board / "tasks" / "kept.md"
    task.parent.mkdir(parents=True, exist_ok=True)
    task.write_text(
        "---\ncontract: task/v1\nid: kept\nowner: lead\nstate: open\n"
        "acceptance: ok\n---\n# Kept title\n",
        encoding="utf-8",
    )
    from foil.overview import _front_latest, _fronts, _parsed, _read_file

    _age_clock(monkeypatch)
    text = _read_file(task)
    assert text is not None
    _parsed(task, text)
    assert _fronts
    assert all(not isinstance(value, tuple) for value in _fronts.values())
    first_keys = set(_fronts)
    task.write_text(
        "---\ncontract: task/v1\nid: kept\nowner: lead\nstate: open\n"
        "acceptance: ok\n---\n# Later title\n",
        encoding="utf-8",
    )
    _age_clock(monkeypatch)
    later = _read_file(task)
    assert later is not None
    parsed = _parsed(task, later)
    assert parsed.fields["id"] == "kept"
    assert "# Later title" in later
    assert str(task) in _front_latest
    assert _front_latest[str(task)] in _fronts
    assert first_keys.isdisjoint(_fronts) or _front_latest[str(task)] not in first_keys


def test_timeline_linked_board_is_empty(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _repo(tmp_path, monkeypatch)
    board = _board(repo)
    real = tmp_path / "board-real"
    board.rename(real)
    board.symlink_to(real)
    assert timeline(repo, "main") == []
