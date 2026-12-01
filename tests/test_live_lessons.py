"""A lesson accepted while a seat runs reaches that seat on its next turn."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from foil.board import write_mail_at
from foil.cli import main
from foil.lifecycle import _state, publish_lessons
from foil.project import foil_root
from foil.runner import LESSONS, load_record, wake_prompt
from foil.store import load_registry, save_registry
from tests.test_spawn import _commit, _launch, _repo


def _until(predicate, timeout: float = 20) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.05)
    raise AssertionError("timed out")


def _instruction(repo: Path, seat: str) -> str:
    path = foil_root(repo) / "fleets" / "main" / "run" / "instructions" / f"{seat}.md"
    return path.read_text(encoding="utf-8")


def _board(repo: Path) -> Path:
    return foil_root(repo) / "fleets" / "main" / "board"


def _prompts(turns: list[dict]) -> list[str]:
    return [item["prompt"] for item in turns if "end" in item]


def _use_fake(repo: Path) -> None:
    from foil.presets import read_maps, save_maps

    maps = read_maps(repo)
    for item in maps:
        item["id"] = "fake"
        item["model"] = ""
    save_maps(repo, maps)


def _spawn_worker(repo: Path, monkeypatch: pytest.MonkeyPatch, script: dict) -> str:
    _use_fake(repo)
    fake = foil_root(repo) / "fleets" / "main" / "run" / "fake"
    fake.mkdir(parents=True, exist_ok=True)
    (fake / "implementer-1.json").write_text(json.dumps(script), encoding="utf-8")
    monkeypatch.setenv("FOIL_SEAT_ID", "lead")
    assert main(["seat", "spawn", "implementer"]) == 0
    monkeypatch.delenv("FOIL_SEAT_ID")
    return "implementer-1"


def _turns(repo: Path, seat: str) -> list[dict]:
    directory = foil_root(repo) / "fleets" / "main" / "run" / "fake" / f"{seat}.turns"
    if not directory.is_dir():
        return []
    return [json.loads(path.read_text()) for path in sorted(directory.glob("*.json"))]


def _idle(repo: Path, seat: str, count: int) -> bool:
    turns = _turns(repo, seat)
    if len(turns) < count or "end" not in turns[count - 1]:
        return False
    record = load_record(_board(repo), seat)
    return record["turn_started"] is None and record["last_exit"] == 0


def test_the_wake_line_is_one_line_and_is_absent_when_nothing_changed(tmp_path: Path) -> None:
    plan = {
        "seat": "seat-1",
        "system": True,
        "instruction": str(tmp_path / "seat.md"),
    }
    quiet = wake_prompt(plan, [], restarted=False)
    assert LESSONS not in quiet
    said = wake_prompt(plan, [], restarted=False, lessons=True)
    assert said.splitlines()[0] == LESSONS
    assert said.count(LESSONS) == 1


def _seat(repo: Path, name: str, *, window: str, state: str = "") -> None:
    """A registry seat whose window the stand-in tmux reports, without a runner."""

    registry = load_registry(repo)
    record = {key: "" for key in (
        "name", "template", "harness", "model", "window_id", "state",
        "worktree", "branch", "session_id",
    )}
    record.update(
        {
            "name": name,
            "template": "implementer",
            "harness": "fake",
            "window_id": window,
            "state": state,
            "session_id": "s-1",
        }
    )
    registry["seats"][name] = record
    if not registry.get("tmux_session"):
        registry["tmux_session"] = "foil-test"
    save_registry(repo, registry)


def test_accept_rewrites_a_live_seat_and_the_runner_says_it_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The seat is live by the same window check spawn uses. The runner is the real one."""

    repo = _repo(tmp_path, monkeypatch)
    _commit(repo)
    _launch(monkeypatch)
    assert main(["seat", "spawn", "lead"]) == 0
    registry = load_registry(repo)
    lead = registry["seats"]["lead"]
    _seat(repo, "implementer-1", window=lead["window_id"])
    monkeypatch.setattr(
        "foil.lifecycle.TmuxController.matches_window",
        lambda self, fleet, name, session, window: name == "implementer-1" and bool(window),
    )
    before = _instruction(repo, "implementer-1") if (
        foil_root(repo) / "fleets" / "main" / "run" / "instructions" / "implementer-1.md"
    ).is_file() else ""
    assert "prefer small diffs" not in before
    board = _board(repo)
    seen = tmp_path / "seen.txt"
    probe = tmp_path / "probe.py"
    probe.write_text(
        "import pathlib, sys\n"
        f"path = pathlib.Path({str(seen)!r})\n"
        "text = sys.argv[-1]\n"
        "path.write_text((path.read_text() if path.exists() else '') + '\\n' + text)\n",
        encoding="utf-8",
    )
    instruction = (
        foil_root(repo) / "fleets" / "main" / "run" / "instructions" / "implementer-1.md"
    )
    plan = {
        "start": [sys.executable, str(probe), "{prompt}"],
        "turn": [sys.executable, str(probe), "{prompt}"],
        "session_key": "",
        "session_id": "s-1",
        "cwd": str(tmp_path),
        "env": {"FOIL_SEAT_ID": "implementer-1"},
        "env_forward": [],
        "instruction": str(instruction),
        "system": True,
        "board": str(board),
        "seat": "implementer-1",
        "reader": "lead",
        "worker": True,
        "turn_timeout": 30,
        "retry": [0.1],
        "first": "turn",
        "restarted": False,
    }
    # No mail yet, so the runner waits between turns and can be flagged.
    from foil.runner import empty_record, save_record

    record = empty_record()
    record["started"] = True
    record["session_id"] = "s-1"
    save_record(board, "implementer-1", record)
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    runner = subprocess.Popen(
        [sys.executable, "-P", "-m", "foil.runner", str(plan_path)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        time.sleep(0.3)
        monkeypatch.delenv("FOIL_SEAT_ID", raising=False)
        assert main(["memory", "add", "prefer small diffs"]) == 0
        lesson_id = capsys.readouterr().out.strip().splitlines()[-1]
        monkeypatch.setenv("FOIL_SEAT_ID", "lead")
        assert main(["memory", "accept", lesson_id]) == 0
        text = _instruction(repo, "implementer-1")
        assert f"- {lesson_id}: prefer small diffs" in text
        assert "Accepted lessons changed. Read them in your instruction file." not in text
        _until(lambda: seen.is_file() and LESSONS in seen.read_text(encoding="utf-8"))
        assert seen.read_text(encoding="utf-8").count(LESSONS) == 1
        told = load_record(board, "implementer-1")
        assert told["lesson_told"] == told["lesson_rev"] and told["lesson_rev"] >= 1
        # A later wake, with nothing newly accepted, does not say it again.
        write_mail_at(board, "implementer-1", "a later fact", "lead")
        def twice() -> bool:
            body = seen.read_text(encoding="utf-8") if seen.is_file() else ""
            return body.count("a later fact") >= 1

        _until(twice)
        assert seen.read_text(encoding="utf-8").count(LESSONS) == 1
    finally:
        os.killpg(runner.pid, signal.SIGTERM)
        runner.wait(timeout=20)


def test_a_dead_seat_is_not_rewritten_when_a_lesson_is_accepted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _commit(repo)
    _launch(monkeypatch)
    assert main(["seat", "spawn", "lead"]) == 0
    registry = load_registry(repo)
    _seat(repo, "implementer-1", window=registry["seats"]["lead"]["window_id"])
    monkeypatch.setattr(
        "foil.lifecycle.TmuxController.matches_window",
        lambda self, fleet, name, session, window: False,
    )
    instruction = (
        foil_root(repo) / "fleets" / "main" / "run" / "instructions" / "implementer-1.md"
    )
    instruction.write_text("Accepted lessons: none yet\n", encoding="utf-8")
    stale = instruction.read_text(encoding="utf-8")
    assert _state(load_registry(repo), "implementer-1", load_registry(repo)["seats"]["implementer-1"]) == "dead"
    monkeypatch.delenv("FOIL_SEAT_ID", raising=False)
    assert main(["memory", "add", "prefer small diffs"]) == 0
    lesson_id = capsys.readouterr().out.strip().splitlines()[-1]
    assert main(["memory", "accept", lesson_id]) == 0
    assert instruction.read_text(encoding="utf-8") == stale
    assert load_record(_board(repo), "implementer-1")["lesson_rev"] == 0


def test_the_lessons_flag_survives_a_runner_restart(tmp_path: Path) -> None:
    """The flag is the runner record, so a stop between accept and wake keeps it."""

    board = tmp_path / "fleet" / "board"
    mail = board / "mail" / "seat-1" / "20260101T000000Z-lead-abcd1234.md"
    mail.parent.mkdir(parents=True)
    mail.write_text(
        "---\ncontract: mail/v1\nfrom: lead\nto: seat-1\ntime: 2026-01-01T00:00:00Z\n---\n"
        "go\n",
        encoding="utf-8",
    )
    instruction = tmp_path / "fleet" / "run" / "instructions" / "seat-1.md"
    instruction.parent.mkdir(parents=True)
    instruction.write_text("Accepted lessons:\n- abcd1234: prefer small diffs\n", encoding="utf-8")
    seen = tmp_path / "seen.txt"
    probe = tmp_path / "probe.py"
    probe.write_text(
        "import pathlib, sys\n"
        f"path = pathlib.Path({str(seen)!r})\n"
        "text = sys.argv[-1]\n"
        "path.write_text((path.read_text() if path.exists() else '') + text)\n",
        encoding="utf-8",
    )
    plan = {
        "start": [sys.executable, str(probe), "{prompt}"],
        "turn": [sys.executable, str(probe), "{prompt}"],
        "session_key": "",
        "session_id": "s-1",
        "cwd": str(tmp_path),
        "env": {"FOIL_SEAT_ID": "seat-1"},
        "env_forward": [],
        "instruction": str(instruction),
        "system": True,
        "board": str(board),
        "seat": "seat-1",
        "reader": "lead",
        "worker": False,
        "turn_timeout": 30,
        "retry": [0.1],
        "first": "turn",
        "restarted": False,
    }
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    from foil.runner import empty_record, save_record

    record = empty_record()
    record["started"] = True
    record["session_id"] = "s-1"
    record["lesson_rev"] = 1
    save_record(board, "seat-1", record)
    runner = subprocess.Popen(
        [sys.executable, "-P", "-m", "foil.runner", str(plan_path)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    try:
        _until(lambda: seen.is_file() and LESSONS in seen.read_text())
        stored = load_record(board, "seat-1")
        assert stored["lesson_told"] == stored["lesson_rev"] == 1
    finally:
        os.killpg(runner.pid, signal.SIGTERM)
        runner.wait(timeout=20)


def test_publish_skips_a_seat_whose_registry_says_killed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _commit(repo)
    calls = _launch(monkeypatch)
    assert main(["seat", "spawn", "lead"]) == 0
    registry = load_registry(repo)
    registry["seats"]["lead"]["state"] = "killed"
    save_registry(repo, registry)
    before = _instruction(repo, "lead")
    publish_lessons(repo)
    assert _instruction(repo, "lead") == before
    assert load_record(_board(repo), "lead")["lesson_rev"] == 0
    assert calls
