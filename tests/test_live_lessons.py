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
from tests.sections import placement_for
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
    return path.read_bytes().decode("utf-8")


def _lesson_line(text: str, lesson_id: str, body: str, token: str = "") -> bool:
    """The accepted lesson is on this seat's `lessons-json-<token>:` line.

    With no token, any well-formed line counts. A line that is not JSON is skipped.
    """

    import json as _json
    import re as _re

    marker = f"lessons-json-{token}:" if token else None
    # Keep a JSON \n escape intact. Only a real CR or CRLF starts a line.
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        stripped = line.lstrip(" ")
        if marker is not None:
            if not stripped.startswith(marker):
                continue
            payload = _json.loads(stripped[len(marker) :])
            return [lesson_id, body] in payload["lessons"]
        if not _re.match(r"lessons-json-[0-9a-f]{16}:", stripped):
            continue
        try:
            payload = _json.loads(stripped.split(":", 1)[1])
        except _json.JSONDecodeError:
            continue
        if [lesson_id, body] in payload.get("lessons", []):
            return True
    return False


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
        "model": "",
        "fallback": [],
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
    # Spawn already stored the lessons token. An empty record would drop it.
    record["lesson_token"] = load_record(board, "implementer-1")["lesson_token"]
    save_record(board, "implementer-1", record)
    # The plan is where a live seat's plan is, because a lesson re-render reads it.
    plan_path = foil_root(repo) / "fleets" / "main" / "run" / "plans" / "implementer-1.json"
    plan_path.parent.mkdir(parents=True, exist_ok=True)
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
        assert _lesson_line(text, lesson_id, "prefer small diffs")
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
    seat = load_registry(repo)["seats"]["implementer-1"]
    assert _state(load_registry(repo), "implementer-1", seat) == "dead"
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
        "model": "",
        "fallback": [],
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


def test_learning_a_session_id_keeps_a_lesson_revision_written_during_the_turn(
    tmp_path: Path,
) -> None:
    """The session-id write merges the revision on disk. It does not replace it."""

    import threading

    from foil.runner import Runner, mark_lessons

    board = tmp_path / "fleet" / "board"
    board.mkdir(parents=True)
    instruction = tmp_path / "fleet" / "run" / "instructions" / "seat-1.md"
    instruction.parent.mkdir(parents=True)
    instruction.write_text("Accepted lessons: none yet\n", encoding="utf-8")
    plan = {
        "start": [sys.executable, "-c", "import sys; sys.exit(0)", "{prompt}"],
        "turn": [sys.executable, "-c", "import sys; sys.exit(0)", "{prompt}"],
        "model": "",
        "fallback": [],
        "session_key": "thread_id",
        "session_id": "",
        "cwd": str(tmp_path.resolve()),
        "env": {"FOIL_SEAT_ID": "seat-1"},
        "env_forward": [],
        "instruction": str(instruction.resolve()),
        "system": False,
        "board": str(board.resolve()),
        "seat": "seat-1",
        "reader": "lead",
        "worker": True,
        "turn_timeout": 30,
        "retry": [0.1],
        "first": "start",
        "restarted": False,
    }
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    runner = Runner(plan_path)
    entered = threading.Event()
    release = threading.Event()
    original = Runner._relay

    def held(self, child) -> None:
        entered.set()
        assert release.wait(timeout=5)
        original(self, child)

    runner._relay = held.__get__(runner, Runner)
    child = subprocess.Popen(
        [sys.executable, "-c", "import json; print(json.dumps({'thread_id': 'learned-1'}))"],
        stdout=subprocess.PIPE,
    )
    worker = threading.Thread(target=runner._relay, args=(child,))
    worker.start()
    assert entered.wait(timeout=5)
    mark_lessons(board, "seat-1")
    assert load_record(board, "seat-1")["lesson_rev"] == 1
    release.set()
    worker.join(timeout=5)
    child.wait(timeout=5)
    stored = load_record(board, "seat-1")
    assert stored["session_id"] == "learned-1"
    assert stored["lesson_rev"] == 1


def test_a_second_publish_is_not_covered_by_the_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Two publishers cannot leave the file behind the revision they record."""

    import threading

    from foil.lifecycle import _accepted

    repo = _repo(tmp_path, monkeypatch)
    _commit(repo)
    _launch(monkeypatch)
    assert main(["seat", "spawn", "lead"]) == 0
    registry = load_registry(repo)
    _seat(repo, "implementer-1", window=registry["seats"]["lead"]["window_id"])
    planted = (
        foil_root(repo) / "fleets" / "main" / "run" / "instructions" / "implementer-1.md"
    )
    planted.write_text("Accepted lessons: none yet\n", encoding="utf-8")
    monkeypatch.setattr(
        "foil.lifecycle.TmuxController.matches_window",
        lambda self, fleet, name, session, window: name == "implementer-1" and bool(window),
    )
    monkeypatch.delenv("FOIL_SEAT_ID", raising=False)
    assert main(["memory", "add", "prefer small diffs"]) == 0
    first = capsys.readouterr().out.strip().splitlines()[-1]
    monkeypatch.setenv("FOIL_SEAT_ID", "lead")
    assert main(["memory", "accept", first]) == 0
    monkeypatch.delenv("FOIL_SEAT_ID", raising=False)
    assert main(["memory", "add", "name the test"]) == 0
    second = capsys.readouterr().out.strip().splitlines()[-1]
    entered = threading.Event()
    release = threading.Event()
    original = _accepted

    def held(root: Path):
        found = original(root)
        if not entered.is_set():
            entered.set()
            assert release.wait(timeout=5)
            return found
        return original(root)

    monkeypatch.setattr("foil.lifecycle._accepted", held)
    calls = {"n": 0}
    real_raise = __import__("foil.lifecycle", fromlist=["raise_lesson"]).raise_lesson

    def counting(board: Path, seat: str) -> None:
        calls["n"] += 1
        real_raise(board, seat)

    monkeypatch.setattr("foil.lifecycle.raise_lesson", counting)
    worker = threading.Thread(target=publish_lessons, args=(repo,))
    worker.start()
    assert entered.wait(timeout=5)
    monkeypatch.setenv("FOIL_SEAT_ID", "lead")
    assert main(["memory", "accept", second]) == 0
    release.set()
    worker.join(timeout=5)
    text = _instruction(repo, "implementer-1")
    stored = load_record(_board(repo), "implementer-1")
    assert _lesson_line(text, first, "prefer small diffs")
    assert _lesson_line(text, second, "name the test")
    # The first accept also publishes, so the two overlapping publishes are
    # the second and third bumps. Both lessons are in the file at that rev.
    assert calls["n"] == 2
    assert stored["lesson_rev"] == 3


def test_a_failed_delivery_append_does_not_acknowledge_the_lesson(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The revision is told only after the turn process has started."""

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
        "path.write_text(sys.argv[-1])\n",
        encoding="utf-8",
    )
    plan = {
        "start": [sys.executable, str(probe), "{prompt}"],
        "turn": [sys.executable, str(probe), "{prompt}"],
        "model": "",
        "fallback": [],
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
        "retry": [30],
        "first": "turn",
        "restarted": False,
    }
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    from foil.runner import empty_record, save_record

    record = empty_record()
    record["started"] = True
    record["session_id"] = "s-1"
    record["lesson_rev"] = 2
    save_record(board, "seat-1", record)

    def fail_append(*_args, **_kwargs) -> None:
        raise OSError("delivery log interrupted")

    monkeypatch.setattr("foil.runner.append", fail_append)
    from foil.runner import Runner

    runner = Runner(plan_path)
    with pytest.raises(OSError):
        runner.loop()
    stored = load_record(board, "seat-1")
    assert not seen.is_file()
    assert stored["lesson_told"] == 0
    assert stored["lesson_rev"] == 2


def test_publishing_keeps_the_task_line_written_at_launch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A lesson before the first turn rewrites the lessons, not the task line."""

    repo = _repo(tmp_path, monkeypatch)
    _commit(repo)
    _launch(monkeypatch)
    monkeypatch.setenv("FOIL_SEAT_ID", "lead")
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["seat", "spawn", "implementer", "--task", "Do the small thing."]) == 0
    monkeypatch.setattr(
        "foil.lifecycle.TmuxController.matches_window",
        lambda self, fleet, name, session, window: name == "implementer-1" and bool(window),
    )
    before = _instruction(repo, "implementer-1")
    assert "Your task is `" in before
    task_line = next(line for line in before.splitlines() if line.startswith("Your task is `"))
    monkeypatch.delenv("FOIL_SEAT_ID", raising=False)
    assert main(["memory", "add", "prefer small diffs"]) == 0
    lesson_id = capsys.readouterr().out.strip().splitlines()[-1]
    monkeypatch.setenv("FOIL_SEAT_ID", "lead")
    assert main(["memory", "accept", lesson_id]) == 0
    text = _instruction(repo, "implementer-1")
    assert _lesson_line(text, lesson_id, "prefer small diffs")
    assert task_line in text


def test_a_publish_between_a_renew_read_and_its_save_keeps_the_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A publish after renew has read the record is not erased by the save."""

    from foil.lifecycle import renew_seat
    from foil.runner import load_record as read_record

    repo = _repo(tmp_path, monkeypatch)
    _commit(repo)
    _launch(monkeypatch)
    monkeypatch.setenv("FOIL_SEAT_ID", "lead")
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["seat", "spawn", "implementer"]) == 0
    monkeypatch.setattr(
        "foil.lifecycle.TmuxController.matches_window",
        lambda self, fleet, name, session, window: name == "implementer-1" and bool(window),
    )
    board = _board(repo)
    record_file = board.parent / "run" / "turns" / "implementer-1.json"
    record_file.unlink()
    path = foil_root(repo) / "fleets" / "main" / "run" / "instructions" / "implementer-1.md"
    raw = path.read_bytes()
    start = raw.index(b"\nlessons-json-")
    end = start + 1
    while end < len(raw) and raw[end : end + 1] not in (b"\n", b"\r"):
        end += 1
    if raw[end : end + 2] == b"\r\n":
        end += 2
    elif end < len(raw):
        end += 1
    path.write_bytes(raw[:start] + raw[end:])
    handoff = board / "handoffs"
    handoff.mkdir(parents=True, exist_ok=True)
    (handoff / "implementer-1.md").write_text("continue\n", encoding="utf-8")
    monkeypatch.delenv("FOIL_SEAT_ID", raising=False)
    assert main(["memory", "add", "prefer small diffs"]) == 0
    lesson_id = capsys.readouterr().out.strip().splitlines()[-1]
    real = read_record

    def publish_after_the_empty_read(board_path, seat):
        loaded = real(board_path, seat)
        if seat == "implementer-1" and not loaded["lesson_token"]:
            monkeypatch.setattr("foil.lifecycle.load_record", real)
            monkeypatch.setenv("FOIL_SEAT_ID", "lead")
            assert main(["memory", "accept", lesson_id]) == 0
        return real(board_path, seat)

    monkeypatch.setattr("foil.lifecycle.load_record", publish_after_the_empty_read)
    monkeypatch.setenv("FOIL_SEAT_ID", "lead")
    renew_seat(repo, "implementer-1")
    stored = real(board, "implementer-1")
    written = path.read_bytes()
    assert stored["lesson_token"]
    assert stored["lesson_rev"] >= 1
    assert written.count(b"lessons-json-" + stored["lesson_token"].encode("ascii")) == 1
    assert _lesson_line(
        written.decode("utf-8"), lesson_id, "prefer small diffs", stored["lesson_token"]
    )


def test_a_renew_write_does_not_cover_a_lesson_published_while_it_renders(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A renew writer paused at its write cannot cover a lesson published then."""

    import threading

    from foil.lifecycle import _write_instruction
    from foil.store import write_bytes

    repo = _repo(tmp_path, monkeypatch)
    _commit(repo)
    _launch(monkeypatch)
    monkeypatch.setenv("FOIL_SEAT_ID", "lead")
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["seat", "spawn", "implementer"]) == 0
    monkeypatch.setattr(
        "foil.lifecycle.TmuxController.matches_window",
        lambda self, fleet, name, session, window: bool(window),
    )
    monkeypatch.delenv("FOIL_SEAT_ID", raising=False)
    assert main(["memory", "add", "prefer small diffs"]) == 0
    first = capsys.readouterr().out.strip().splitlines()[-1]
    monkeypatch.setenv("FOIL_SEAT_ID", "lead")
    assert main(["memory", "accept", first]) == 0
    monkeypatch.delenv("FOIL_SEAT_ID", raising=False)
    assert main(["memory", "add", "name the test"]) == 0
    second = capsys.readouterr().out.strip().splitlines()[-1]
    entered = threading.Event()
    release = threading.Event()

    def held(path: Path, payload: bytes) -> None:
        if path.name == "implementer-1.md" and not entered.is_set():
            entered.set()
            assert release.wait(timeout=5)
        write_bytes(path, payload)

    monkeypatch.setattr("foil.lifecycle.write_bytes", held)
    template = __import__(
        "foil.presets", fromlist=["load_template"]
    ).load_template(repo, "implementer")
    path = (
        foil_root(repo) / "fleets" / "main" / "run" / "instructions" / "implementer-1.md"
    )
    worker = threading.Thread(
        target=_write_instruction,
        args=(repo, "implementer-1", template),
        kwargs={
            "restarted": False,
            "placement": placement_for(repo, "implementer-1", "own"),
            "handoff": path,
            "predecessor": ("fake", "old"),
        },
    )
    worker.start()
    assert entered.wait(timeout=5)
    published = threading.Thread(
        target=lambda: main(["memory", "accept", second]) == 0 or (_ for _ in ()).throw(
            AssertionError("accept failed")
        )
    )
    monkeypatch.setenv("FOIL_SEAT_ID", "lead")
    published.start()
    # The writer holds the record lock across this write, so accept waits.
    time.sleep(0.3)
    release.set()
    worker.join(timeout=5)
    published.join(timeout=5)
    text = _instruction(repo, "implementer-1")
    assert _lesson_line(text, first, "prefer small diffs")
    assert _lesson_line(text, second, "name the test")
    assert "The predecessor harness is `fake`" in text


def test_replacing_a_two_line_lesson_leaves_no_line_of_the_old_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The delimited block is replaced whole, including a lesson that spans lines."""

    repo = _repo(tmp_path, monkeypatch)
    _commit(repo)
    _launch(monkeypatch)
    monkeypatch.setenv("FOIL_SEAT_ID", "lead")
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["seat", "spawn", "implementer"]) == 0
    monkeypatch.setattr(
        "foil.lifecycle.TmuxController.matches_window",
        lambda self, fleet, name, session, window: name == "implementer-1" and bool(window),
    )
    monkeypatch.delenv("FOIL_SEAT_ID", raising=False)
    assert main(["memory", "add", "keep the first line\nand drop the second"]) == 0
    old = capsys.readouterr().out.strip().splitlines()[-1]
    monkeypatch.setenv("FOIL_SEAT_ID", "lead")
    assert main(["memory", "accept", old]) == 0
    written = _instruction(repo, "implementer-1")
    assert "keep the first line" in written
    assert "and drop the second" in written
    monkeypatch.delenv("FOIL_SEAT_ID", raising=False)
    assert main(["memory", "add", "only the new lesson", "--replaces", old]) == 0
    new = capsys.readouterr().out.strip().splitlines()[-1]
    monkeypatch.setenv("FOIL_SEAT_ID", "lead")
    assert main(["memory", "accept", new]) == 0
    text = _instruction(repo, "implementer-1")
    assert "keep the first line" not in text
    assert "and drop the second" not in text
    assert _lesson_line(text, new, "only the new lesson")


def test_a_lesson_containing_the_closing_marker_is_replaced_whole(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Lesson text cannot be the closing marker, so a replacement removes every old line."""

    repo = _repo(tmp_path, monkeypatch)
    _commit(repo)
    _launch(monkeypatch)
    monkeypatch.setenv("FOIL_SEAT_ID", "lead")
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["seat", "spawn", "implementer"]) == 0
    monkeypatch.setattr(
        "foil.lifecycle.TmuxController.matches_window",
        lambda self, fleet, name, session, window: name == "implementer-1" and bool(window),
    )
    monkeypatch.delenv("FOIL_SEAT_ID", raising=False)
    assert main(["memory", "add", "before the marker\n/lessons\nafter the marker"]) == 0
    old = capsys.readouterr().out.strip().splitlines()[-1]
    monkeypatch.setenv("FOIL_SEAT_ID", "lead")
    assert main(["memory", "accept", old]) == 0
    written = _instruction(repo, "implementer-1")
    assert _lesson_line(written, old, "before the marker\n/lessons\nafter the marker")
    assert sum("lessons-json-" in line for line in written.splitlines()) == 1
    monkeypatch.delenv("FOIL_SEAT_ID", raising=False)
    assert main(["memory", "add", "only the new lesson", "--replaces", old]) == 0
    new = capsys.readouterr().out.strip().splitlines()[-1]
    monkeypatch.setenv("FOIL_SEAT_ID", "lead")
    assert main(["memory", "accept", new]) == 0
    text = _instruction(repo, "implementer-1")
    assert not _lesson_line(text, old, "before the marker\n/lessons\nafter the marker")
    assert _lesson_line(text, new, "only the new lesson")
    assert sum("lessons-json-" in line for line in text.splitlines()) == 1


def test_a_cr_around_the_closing_marker_round_trips(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """CRLF and a bare CR cannot put the closing marker at the start of a line."""

    repo = _repo(tmp_path, monkeypatch)
    _commit(repo)
    _launch(monkeypatch)
    monkeypatch.setenv("FOIL_SEAT_ID", "lead")
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["seat", "spawn", "implementer"]) == 0
    monkeypatch.setattr(
        "foil.lifecycle.TmuxController.matches_window",
        lambda self, fleet, name, session, window: name == "implementer-1" and bool(window),
    )
    monkeypatch.delenv("FOIL_SEAT_ID", raising=False)
    assert main(["memory", "add", "before the marker\r/lessons\r\nafter the marker"]) == 0
    old = capsys.readouterr().out.strip().splitlines()[-1]
    monkeypatch.setenv("FOIL_SEAT_ID", "lead")
    assert main(["memory", "accept", old]) == 0
    written = _instruction(repo, "implementer-1")
    assert _lesson_line(written, old, "before the marker\r/lessons\r\nafter the marker")
    assert sum("lessons-json-" in line for line in written.splitlines()) == 1
    monkeypatch.delenv("FOIL_SEAT_ID", raising=False)
    assert main(["memory", "add", "only the new lesson", "--replaces", old]) == 0
    new = capsys.readouterr().out.strip().splitlines()[-1]
    monkeypatch.setenv("FOIL_SEAT_ID", "lead")
    assert main(["memory", "accept", new]) == 0
    text = _instruction(repo, "implementer-1")
    assert not _lesson_line(text, old, "before the marker\r/lessons\r\nafter the marker")
    assert _lesson_line(text, new, "only the new lesson")
    assert sum("lessons-json-" in line for line in text.splitlines()) == 1


def test_a_publish_keeps_line_endings_outside_the_block(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """CRLF and a bare CR outside the lessons block survive a publish byte for byte."""

    repo = _repo(tmp_path, monkeypatch)
    _commit(repo)
    _launch(monkeypatch)
    monkeypatch.setenv("FOIL_SEAT_ID", "lead")
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["seat", "spawn", "implementer"]) == 0
    monkeypatch.setattr(
        "foil.lifecycle.TmuxController.matches_window",
        lambda self, fleet, name, session, window: name == "implementer-1" and bool(window),
    )
    path = foil_root(repo) / "fleets" / "main" / "run" / "instructions" / "implementer-1.md"
    raw = path.read_bytes()
    start = raw.index(b"\nlessons-json-")
    end = raw.index(b"\n", start + 1) + 1
    before = raw[:start].replace(b"\n", b"\r\n")
    after = raw[end:].replace(b"\n", b"\r")
    planted = before + raw[start:end] + after
    path.write_bytes(planted)
    monkeypatch.delenv("FOIL_SEAT_ID", raising=False)
    assert main(["memory", "add", "prefer small diffs"]) == 0
    lesson_id = capsys.readouterr().out.strip().splitlines()[-1]
    monkeypatch.setenv("FOIL_SEAT_ID", "lead")
    assert main(["memory", "accept", lesson_id]) == 0
    written = path.read_bytes()
    line_at = written.index(b"\nlessons-json-")
    line_end = written.index(b"\n", line_at + 1) + 1
    assert written[:line_at] == before
    assert written[line_end:] == after
    assert _lesson_line(written.decode("utf-8"), lesson_id, "prefer small diffs")


def test_persona_prose_that_says_lessons_does_not_hide_the_block(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """An inline persona line `lessons:` is prose, so publish keeps the task pointer."""

    from tests.test_spawn import _set_persona

    repo = _repo(tmp_path, monkeypatch)
    _commit(repo)
    _launch(monkeypatch)
    _set_persona(repo, "implementer", "lessons:\nStay inside the task.\n")
    monkeypatch.setenv("FOIL_SEAT_ID", "lead")
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["seat", "spawn", "implementer", "--task", "Do the small thing."]) == 0
    monkeypatch.setattr(
        "foil.lifecycle.TmuxController.matches_window",
        lambda self, fleet, name, session, window: name == "implementer-1" and bool(window),
    )
    before = _instruction(repo, "implementer-1")
    task_line = next(line for line in before.splitlines() if line.startswith("Your task is `"))
    assert "lessons:\nStay inside the task." in before
    monkeypatch.delenv("FOIL_SEAT_ID", raising=False)
    assert main(["memory", "add", "prefer small diffs"]) == 0
    lesson_id = capsys.readouterr().out.strip().splitlines()[-1]
    monkeypatch.setenv("FOIL_SEAT_ID", "lead")
    assert main(["memory", "accept", lesson_id]) == 0
    text = _instruction(repo, "implementer-1")
    assert task_line in text
    assert "lessons:\nStay inside the task." in text
    assert _lesson_line(text, lesson_id, "prefer small diffs")


def _live(monkeypatch: pytest.MonkeyPatch, repo: Path) -> Path:
    monkeypatch.setenv("FOIL_SEAT_ID", "lead")
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["seat", "spawn", "implementer"]) == 0
    monkeypatch.setattr(
        "foil.lifecycle.TmuxController.matches_window",
        lambda self, fleet, name, session, window: name == "implementer-1" and bool(window),
    )
    return foil_root(repo) / "fleets" / "main" / "run" / "instructions" / "implementer-1.md"


def _accept(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], text: str) -> str:
    monkeypatch.delenv("FOIL_SEAT_ID", raising=False)
    assert main(["memory", "add", text]) == 0
    lesson_id = capsys.readouterr().out.strip().splitlines()[-1]
    monkeypatch.setenv("FOIL_SEAT_ID", "lead")
    assert main(["memory", "accept", lesson_id]) == 0
    return lesson_id


def test_a_bare_cr_before_the_lessons_line_does_not_leave_a_second_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A bare CR immediately before the lessons line is still that line's start."""

    repo = _repo(tmp_path, monkeypatch)
    _commit(repo)
    _launch(monkeypatch)
    path = _live(monkeypatch, repo)
    raw = path.read_bytes()
    at = raw.index(b"\nlessons-json-")
    end = raw.index(b"\n", at + 1) + 1
    path.write_bytes(raw[:at] + b"\r" + raw[at + 1 : end - 1] + b"\r" + raw[end:])
    lesson_id = _accept(monkeypatch, capsys, "prefer small diffs")
    written = path.read_bytes()
    assert written.count(b"lessons-json-") == 1
    assert written[:at] == raw[:at]
    line_end = written.index(b"\r", at + 1)
    assert written[line_end:] == b"\r" + raw[end:]
    assert _lesson_line(written.decode("utf-8"), lesson_id, "prefer small diffs")


def test_crlf_and_bare_cr_elsewhere_survive_a_publish(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """CRLF before the line and a bare CR after it stay byte for byte."""

    repo = _repo(tmp_path, monkeypatch)
    _commit(repo)
    _launch(monkeypatch)
    path = _live(monkeypatch, repo)
    raw = path.read_bytes()
    at = raw.index(b"\nlessons-json-")
    end = raw.index(b"\n", at + 1) + 1
    before = raw[:at].replace(b"\n", b"\r\n")
    after = raw[end:].replace(b"\n", b"\r")
    path.write_bytes(before + b"\r\n" + raw[at + 1 : end - 1] + b"\r\n" + after)
    lesson_id = _accept(monkeypatch, capsys, "prefer small diffs")
    written = path.read_bytes()
    line_at = written.index(b"\r\nlessons-json-")
    line_end = written.index(b"\r\n", line_at + 2) + 2
    assert written[:line_at] == before
    assert written[line_end:] == after
    assert written.count(b"lessons-json-") == 1
    assert _lesson_line(written.decode("utf-8"), lesson_id, "prefer small diffs")


def test_prose_that_says_lessons_is_not_the_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Prose `lessons:` or `/lessons` is not the lessons line, so the task stays."""

    from tests.test_spawn import _set_persona

    repo = _repo(tmp_path, monkeypatch)
    _commit(repo)
    _launch(monkeypatch)
    _set_persona(repo, "implementer", "lessons:\nStay inside /lessons the task.\n")
    monkeypatch.setenv("FOIL_SEAT_ID", "lead")
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["seat", "spawn", "implementer", "--task", "Do the small thing."]) == 0
    monkeypatch.setattr(
        "foil.lifecycle.TmuxController.matches_window",
        lambda self, fleet, name, session, window: name == "implementer-1" and bool(window),
    )
    path = foil_root(repo) / "fleets" / "main" / "run" / "instructions" / "implementer-1.md"
    before = path.read_bytes()
    task = next(
        line for line in before.splitlines() if line.startswith(b"Your task is `")
    )
    lesson_id = _accept(monkeypatch, capsys, "prefer small diffs")
    written = path.read_bytes()
    assert task in written.splitlines()
    assert b"lessons:\nStay inside /lessons the task." in written
    assert written.count(b"lessons-json-") == 1
    assert _lesson_line(written.decode("utf-8"), lesson_id, "prefer small diffs")


def test_a_file_with_no_lessons_line_keeps_its_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """No lessons line means append one. The bytes already there stay."""

    repo = _repo(tmp_path, monkeypatch)
    _commit(repo)
    _launch(monkeypatch)
    path = _live(monkeypatch, repo)
    planted = b"Your task is `do it`.\r\nlessons:\rStay inside the task.\r\n"
    path.write_bytes(planted)
    lesson_id = _accept(monkeypatch, capsys, "prefer small diffs")
    written = path.read_bytes()
    assert written.startswith(planted)
    assert written.count(b"lessons-json-") == 1
    assert _lesson_line(written.decode("utf-8"), lesson_id, "prefer small diffs")


def test_an_accepted_lesson_round_trips_through_one_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Accept, replace, and read back the same id and text, including a CR and an LF."""

    repo = _repo(tmp_path, monkeypatch)
    _commit(repo)
    _launch(monkeypatch)
    path = _live(monkeypatch, repo)
    body = "line one\r\nline two\rstill two"
    old = _accept(monkeypatch, capsys, body)
    assert _lesson_line(path.read_bytes().decode("utf-8"), old, body)
    monkeypatch.delenv("FOIL_SEAT_ID", raising=False)
    assert main(["memory", "add", "only the new lesson", "--replaces", old]) == 0
    new = capsys.readouterr().out.strip().splitlines()[-1]
    monkeypatch.setenv("FOIL_SEAT_ID", "lead")
    assert main(["memory", "accept", new]) == 0
    text = path.read_bytes().decode("utf-8")
    assert not _lesson_line(text, old, body)
    assert _lesson_line(text, new, "only the new lesson")
    assert text.count("lessons-json-") == 1


def test_persona_prose_naming_the_sentinel_or_another_token_stays(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A plain `lessons-json:` line and another token's line are prose."""

    from tests.test_spawn import _set_persona

    repo = _repo(tmp_path, monkeypatch)
    _commit(repo)
    _launch(monkeypatch)
    _set_persona(
        repo,
        "implementer",
        "lessons-json: as a literal label, not a JSON object.\n"
        "lessons-json-0123456789abcdef: {\"lessons\": [[\"stale\", \"old\"]]}\n",
    )
    monkeypatch.setenv("FOIL_SEAT_ID", "lead")
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["seat", "spawn", "implementer"]) == 0
    monkeypatch.setattr(
        "foil.lifecycle.TmuxController.matches_window",
        lambda self, fleet, name, session, window: name == "implementer-1" and bool(window),
    )
    path = foil_root(repo) / "fleets" / "main" / "run" / "instructions" / "implementer-1.md"
    before = path.read_bytes()
    assert b"lessons-json: as a literal label, not a JSON object." in before
    assert b"lessons-json-0123456789abcdef:" in before
    lesson_id = _accept(monkeypatch, capsys, "prefer small diffs")
    written = path.read_bytes()
    assert b"lessons-json: as a literal label, not a JSON object." in written
    assert b'lessons-json-0123456789abcdef: {"lessons": [["stale", "old"]]}' in written
    assert written.count(b"lessons-json-") == 2
    from foil.runner import load_record

    text = written.decode("utf-8")
    token = load_record(_board(repo), "implementer-1")["lesson_token"]
    assert _lesson_line(text, lesson_id, "prefer small diffs", token)
    assert not _lesson_line(text, "stale", "old", token)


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
