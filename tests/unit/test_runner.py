"""The runner: plan validation, prompts, its record, and exec-time environment."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from foil.board import items_for, write_mail_at
from foil.errors import FoilError
from foil.journal import read_log
from foil.runner import (
    INLINE,
    INLINE_TOTAL,
    LISTED,
    RESTARTED,
    Runner,
    RunnerError,
    first_prompt,
    load_plan,
    load_record,
    opening_prompt,
    record_path,
    reminder,
    wake_prompt,
)


def _plan(tmp_path: Path, **changes: object) -> dict:
    board = tmp_path / "fleet" / "board"
    (board / "mail" / "seat-1").mkdir(parents=True, exist_ok=True)
    instruction = tmp_path / "fleet" / "run" / "instructions" / "seat-1.md"
    instruction.parent.mkdir(parents=True, exist_ok=True)
    instruction.write_text("Do the task.\n", encoding="utf-8")
    plan = {
        "start": [sys.executable, str(tmp_path / "probe.py"), "start", "{prompt}"],
        "turn": [sys.executable, str(tmp_path / "probe.py"), "turn", "{prompt}"],
        "model": "",
        "fallback": [],
        "session_key": "",
        "session_id": "s-1",
        "cwd": str(tmp_path),
        "env": {"FOIL_SEAT_ID": "seat-1"},
        "env_forward": [],
        "instruction": str(instruction),
        "system": False,
        "board": str(board),
        "seat": "seat-1",
        "reader": "lead",
        "worker": False,
        "turn_timeout": 60,
        "retry": [0.1, 0.1, 0.1],
        "first": "start",
        "restarted": False,
    }
    plan.update(changes)
    return plan


def _write(tmp_path: Path, plan: dict) -> Path:
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan), encoding="utf-8")
    return path


def _run(tmp_path: Path, plan: dict) -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, "-P", "-m", "foil.runner", str(_write(tmp_path, plan))],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        start_new_session=True,
    )


def _until(predicate, timeout: float = 20) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.1)
    raise AssertionError("timed out")


def test_a_plan_with_exactly_the_runner_fields_loads(tmp_path: Path) -> None:
    loaded = load_plan(_write(tmp_path, _plan(tmp_path, env_forward=["FOIL_FORWARD_ME"])))
    assert loaded["env_forward"] == ["FOIL_FORWARD_ME"]


@pytest.mark.parametrize(
    "change",
    [
        {"secrets": {"token": "sk-nope"}},
        {"env_forward": ["NAME=WITH-VALUE"]},
        {"start": ["claude", "-p"]},
        {"first": "resume"},
        {"turn_timeout": 0},
        {"retry": [-1]},
        {"seat": "../lead"},
        {"cwd": "relative"},
    ],
)
def test_a_plan_with_a_bad_field_is_refused(tmp_path: Path, change: dict) -> None:
    with pytest.raises(RunnerError):
        load_plan(_write(tmp_path, _plan(tmp_path, **change)))


def test_a_symlinked_plan_is_refused(tmp_path: Path) -> None:
    real = _write(tmp_path, _plan(tmp_path))
    link = tmp_path / "link.json"
    link.symlink_to(real)
    with pytest.raises(RunnerError, match="symlink"):
        load_plan(link)


def test_the_wake_prompt_inlines_short_mail_and_names_the_rest(tmp_path: Path) -> None:
    plan = _plan(tmp_path)
    board = Path(plan["board"])
    short = board / "mail" / "seat-1" / "a.md"
    long = board / "mail" / "seat-1" / "b.md"
    short.write_text("---\nfrom: lead\n---\n" + "a" * (INLINE - 1) + "\n", encoding="utf-8")
    long.write_text("---\nfrom: lead\n---\n" + "b" * INLINE + "\n", encoding="utf-8")
    items = [
        {"time": "t1", "from": "lead", "path": str(short), "relative": "mail/seat-1/a.md"},
        {"time": "t2", "from": "lead", "path": str(long), "relative": "mail/seat-1/b.md"},
    ]
    prompt = wake_prompt(plan, items, restarted=True)
    lines = prompt.splitlines()
    assert lines[0] == RESTARTED
    assert lines[1] == "New for seat-1 (2):"
    assert lines[2:4] == [f"t1 lead {short}", f"t2 lead {long}"]
    assert f"--- {short}" in prompt and f"--- {long}" not in prompt
    assert lines[-1].startswith("Read each item")
    assert "Re-read" not in prompt
    assert first_prompt(plan) == "Do the task.\n"
    assert wake_prompt(plan, [], restarted=False) == "Nothing new for seat-1.\n"
    restarted = wake_prompt(plan, [], restarted=True)
    assert restarted.startswith(RESTARTED)
    assert "Re-read" not in restarted


def test_a_damaged_record_loads_as_defaults(tmp_path: Path) -> None:
    board = tmp_path / "board"
    path = record_path(board, "seat-1")
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"delivered": "x", "failures": "2", "last_exit": True}))
    record = load_record(board, "seat-1")
    assert record["delivered"] == [] and record["failures"] == 0 and record["last_exit"] is None


def test_forwarded_values_are_read_at_exec_time_and_stdin_is_empty(tmp_path: Path) -> None:
    out = tmp_path / "out.json"
    (tmp_path / "probe.py").write_text(
        "import json, os, sys\n"
        f"open({str(out)!r}, 'w').write(json.dumps([os.environ.get('FOIL_FORWARD_ME', 'absent'),"
        " os.environ.get('FOIL_FORWARD_MISSING', 'absent'), sys.stdin.read(), sys.argv[1:]]))\n",
        encoding="utf-8",
    )
    plan = _plan(tmp_path, env_forward=["FOIL_FORWARD_ME", "FOIL_FORWARD_MISSING"])
    os.environ["FOIL_FORWARD_ME"] = "forwarded"
    try:
        runner = _run(tmp_path, plan)
    finally:
        del os.environ["FOIL_FORWARD_ME"]
    try:
        _until(out.is_file)
        _until(lambda: out.read_text() != "")
        forwarded, missing, stdin, argv = json.loads(out.read_text())
        assert (forwarded, missing, stdin) == ("forwarded", "absent", "")
        assert argv == ["start", "Do the task.\n"]
    finally:
        os.killpg(runner.pid, signal.SIGKILL)
        runner.wait()


def test_a_turn_killed_by_a_signal_records_128_plus_n(tmp_path: Path) -> None:
    (tmp_path / "probe.py").write_text(
        "import os, signal\nos.kill(os.getpid(), signal.SIGTERM)\n", encoding="utf-8"
    )
    runner = _run(tmp_path, _plan(tmp_path, retry=[30]))
    try:
        board = Path(_plan(tmp_path)["board"])
        _until(lambda: load_record(board, "seat-1")["last_exit"] is not None)
        record = load_record(board, "seat-1")
        assert record["last_exit"] == 128 + signal.SIGTERM and record["failures"] == 1
    finally:
        os.killpg(runner.pid, signal.SIGKILL)
        runner.wait()


def test_a_timed_out_turn_ends_without_waiting_out_the_leftover_grace(tmp_path: Path) -> None:
    """The turn's own exited process is not a leftover in its group (F43)."""

    from foil.runner import LEFTOVER_GRACE, execute_turn

    runner = Runner(_write(tmp_path, _plan(tmp_path)))
    children: list[subprocess.Popen | None] = []
    started = time.monotonic()
    code = execute_turn(
        [sys.executable, "-c", "import time; time.sleep(600)"],
        cwd=str(tmp_path),
        env=dict(os.environ),
        timeout=1,
        learn=False,
        relay=None,
        on_child=children.append,
        end_group=runner._end_group,
    )
    elapsed = time.monotonic() - started
    assert code == -1
    assert children[0] is not None and children[0].returncode is not None
    assert children[-1] is None
    assert elapsed < 1 + LEFTOVER_GRACE


def test_a_timed_out_turn_that_ignores_sigterm_is_killed_after_one_grace(tmp_path: Path) -> None:
    """A turn that ignores the stop signal is killed after one grace, not two (F43)."""
    from foil.runner import LEFTOVER_GRACE, execute_turn

    runner = Runner(_write(tmp_path, _plan(tmp_path)))
    children: list[subprocess.Popen | None] = []
    script = "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(600)"
    started = time.monotonic()
    code = execute_turn(
        [sys.executable, "-c", script],
        cwd=str(tmp_path),
        env=dict(os.environ),
        timeout=1,
        learn=False,
        relay=None,
        on_child=children.append,
        end_group=runner._end_group,
    )
    elapsed = time.monotonic() - started
    assert code == -1
    assert children[0] is not None and children[0].returncode == -signal.SIGKILL
    assert elapsed < 1 + LEFTOVER_GRACE + 1


@pytest.mark.skipif(not os.path.isdir("/proc"), reason="needs /proc")
def test_a_timed_out_turn_s_leftover_processes_are_ended(tmp_path: Path) -> None:
    """A process the timed-out turn left in its group is ended too (F43)."""
    from foil.runner import execute_turn

    runner = Runner(_write(tmp_path, _plan(tmp_path)))
    pid_file = tmp_path / "leftover.pid"
    leftover = (
        "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(600)"
    )
    script = (
        "import subprocess, sys, time; "
        f"p = subprocess.Popen([sys.executable, '-c', {leftover!r}]); "
        f"open({str(pid_file)!r}, 'w').write(str(p.pid)); time.sleep(600)"
    )
    code = execute_turn(
        [sys.executable, "-c", script],
        cwd=str(tmp_path),
        env=dict(os.environ),
        timeout=1,
        learn=False,
        relay=None,
        on_child=lambda child: None,
        end_group=runner._end_group,
    )
    assert code == -1
    pid = int(pid_file.read_text())
    _until(lambda: not Path(f"/proc/{pid}").exists() or "Z" in _proc_state(pid), timeout=5)


def _proc_state(pid: int) -> str:
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
    except OSError:
        return "Z"


def test_stopping_the_runner_ends_the_turn_and_its_children(tmp_path: Path) -> None:
    child = tmp_path / "child.pid"
    (tmp_path / "probe.py").write_text(
        "import subprocess, sys, time\n"
        "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(600)'])\n"
        f"open({str(child)!r}, 'w').write(str(p.pid))\n"
        "time.sleep(600)\n",
        encoding="utf-8",
    )
    runner = _run(tmp_path, _plan(tmp_path))
    _until(lambda: child.is_file() and child.read_text() != "")
    pid = int(child.read_text())
    runner.send_signal(signal.SIGTERM)
    runner.wait(timeout=20)

    def gone() -> bool:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        status = Path(f"/proc/{pid}/status")
        return status.is_file() and "State:\tZ" in status.read_text()

    _until(gone)


def test_the_wake_prompt_lists_at_most_50_items_and_inlines_at_most_16_kib(
    tmp_path: Path,
) -> None:
    plan = _plan(tmp_path)
    mailbox = Path(plan["board"]) / "mail" / "seat-1"
    items = []
    for number in range(LISTED + 10):
        path = mailbox / f"{number:03}.md"
        path.write_text("---\nfrom: lead\n---\n" + "x" * 500 + "\n", encoding="utf-8")
        relative = f"mail/seat-1/{path.name}"
        items.append(
            {"time": f"t{number}", "from": "lead", "path": str(path), "relative": relative}
        )
    prompt = wake_prompt(plan, items, restarted=False)
    assert prompt.count(" lead /") == LISTED
    overflow = (
        "...and 10 more: run foil mail list, "
        "and foil board list --open --mine for posts."
    )
    assert overflow in prompt
    assert prompt.count("--- ") == INLINE_TOTAL // 501
    assert len(prompt.encode()) < 64 * 1024


def test_a_failed_start_runs_start_again_on_a_fresh_generated_id(tmp_path: Path) -> None:
    log = tmp_path / "starts.log"
    (tmp_path / "probe.py").write_text(
        "import sys\n"
        f"log = open({str(log)!r}, 'a')\n"
        "log.write(sys.argv[2] + '\\n'); log.close()\n"
        f"sys.exit(1 if len(open({str(log)!r}).read().split()) == 1 else 0)\n",
        encoding="utf-8",
    )
    plan = _plan(tmp_path)
    probe = str(tmp_path / "probe.py")
    plan["start"] = [sys.executable, probe, "start", "{session_id}", "{prompt}"]
    runner = _run(tmp_path, plan)
    board = Path(plan["board"])
    try:
        _until(lambda: load_record(board, "seat-1")["started"])
        first, second = log.read_text().split()
        assert first == "s-1" and second != first
        assert load_record(board, "seat-1")["session_id"] == second
    finally:
        os.killpg(runner.pid, signal.SIGKILL)
        runner.wait()


def _facts(board: Path) -> list[dict]:
    return read_log(board.parent)


def test_a_turn_journals_its_start_end_and_delivery_without_the_body(tmp_path: Path) -> None:
    (tmp_path / "probe.py").write_text("raise SystemExit(0)\n", encoding="utf-8")
    plan = _plan(tmp_path, retry=[30])
    board = Path(plan["board"])
    body = "UNIQUE-BODY-NOT-IN-JOURNAL"
    write_mail_at(board, "seat-1", body, "lead")
    runner = _run(tmp_path, plan)
    try:
        _until(lambda: any(item["event"] == "mail_delivered" for item in _facts(board)))
    finally:
        os.killpg(runner.pid, signal.SIGKILL)
        runner.wait()
    facts = _facts(board)
    assert [item["event"] for item in facts[:2]] == ["turn_start", "turn_end"]
    assert facts[0]["kind"] == "start" and facts[1]["exit"] == 0
    delivered = [item for item in facts if item["event"] == "mail_delivered"]
    assert len(delivered) == 1
    assert delivered[0]["seat"] == "seat-1"
    assert delivered[0]["path"].startswith("mail/seat-1/")
    text = (board.parent / "run" / "journal.log").read_text(encoding="utf-8")
    assert body not in text
    assert "Do the task" not in text


def test_failed_turns_journal_one_retry_line_then_a_pause(tmp_path: Path) -> None:
    plan = _plan(tmp_path, start=[str(tmp_path / "missing"), "{prompt}"])
    runner = _run(tmp_path, plan)
    board = Path(plan["board"])
    try:
        _until(lambda: load_record(board, "seat-1")["paused"])
        _until(lambda: any(item["event"] == "pause" for item in _facts(board)))
    finally:
        os.killpg(runner.pid, signal.SIGKILL)
        runner.wait()
    facts = _facts(board)
    kinds = [item["event"] for item in facts]
    assert kinds.count("turn_start") == 4
    assert kinds.count("turn_end") == 4
    assert kinds.count("retry") == 3
    assert kinds.count("pause") == 1
    failed = {"turn_end", "retry", "pause"}
    assert all(item["exit"] == 127 for item in facts if item["event"] in failed)
    text = (board.parent / "run" / "journal.log").read_text(encoding="utf-8")
    assert "See foil seat peek" not in text
    assert any(item["event"] == "mail_sent" and item["from"] == "foil" for item in facts)


def test_a_journal_error_on_a_notice_does_not_stop_the_runner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*_args: object, **_kwargs: object) -> None:
        raise FoilError("foil: refusing symlink")

    monkeypatch.setattr("foil.runner.sent", refuse)
    plan = _plan(tmp_path)
    Runner(_write(tmp_path, plan)).mail("lead", "seat-1 paused")
    mail = Path(plan["board"]) / "mail" / "lead"
    assert any(mail.glob("*.md"))
    assert not (Path(plan["board"]).parent / "run" / "journal.log").exists()


def test_a_program_that_cannot_run_is_a_failed_turn_and_pauses(tmp_path: Path) -> None:
    plan = _plan(tmp_path, start=[str(tmp_path / "missing"), "{prompt}"])
    runner = _run(tmp_path, plan)
    board = Path(plan["board"])
    try:
        _until(lambda: load_record(board, "seat-1")["paused"])
        record = load_record(board, "seat-1")
        assert record["last_exit"] == 127 and record["failures"] == 4
        assert runner.poll() is None
        (notice,) = (board / "mail" / "lead").glob("*-foil-*.md")
        assert "seat-1 paused after 4 failed turns (exit 127)" in notice.read_text()
    finally:
        os.killpg(runner.pid, signal.SIGKILL)
        runner.wait()


def test_a_room_file_that_claims_to_be_from_foil_wakes_nobody(tmp_path: Path) -> None:
    board = Path(_plan(tmp_path)["board"])
    room = board / "room" / ("a" * 16)
    room.mkdir(parents=True)
    for sender in ("foil", "lead"):
        (room / f"{'a' * 16}.md").write_text(
            f"---\ncontract: room/v2\nfrom: {sender}\ntime: 2026-11-10T12:00:00Z\n"
            "wakes: [seat-1]\n---\nHello.\n",
            encoding="utf-8",
        )
        found = [item["from"] for item in items_for(board, "seat-1", set())]
        assert found == ([] if sender == "foil" else ["lead"])


def test_an_output_session_id_is_saved_before_the_turn_ends(tmp_path: Path) -> None:
    """An output preset's id is durable even if the runner dies mid-turn."""

    (tmp_path / "probe.py").write_text(
        "import json, sys, time\n"
        "print(json.dumps({'thread_id': 'learned-1'}), flush=True)\n"
        "time.sleep(600)\n",
        encoding="utf-8",
    )
    plan = _plan(
        tmp_path,
        start=[sys.executable, str(tmp_path / "probe.py"), "{prompt}"],
        turn=[sys.executable, str(tmp_path / "probe.py"), "{session_id}", "{prompt}"],
        session_key="thread_id",
        session_id="",
        retry=[30],
    )
    board = Path(plan["board"])
    runner = _run(tmp_path, plan)
    try:
        _until(lambda: load_record(board, "seat-1")["session_id"] == "learned-1")
        assert load_record(board, "seat-1")["started"] is True
        os.killpg(runner.pid, signal.SIGKILL)
        runner.wait(timeout=20)
        record = load_record(board, "seat-1")
        assert record["session_id"] == "learned-1" and record["started"] is True
    finally:
        if runner.poll() is None:
            os.killpg(runner.pid, signal.SIGKILL)
            runner.wait()


def test_a_timeout_before_the_session_starts_keeps_the_batch(tmp_path: Path) -> None:
    from foil.board import write_mail_at
    from foil.runner import empty_record, save_record

    plan = _plan(tmp_path, turn_timeout=1, retry=[30], first="start")
    board = Path(plan["board"])
    mailed = write_mail_at(board, "seat-1", "task", "lead")
    relative = mailed.relative_to(board).as_posix()
    (tmp_path / "probe.py").write_text("import time\ntime.sleep(600)\n", encoding="utf-8")
    seeded = empty_record()
    seeded["session_id"] = "s-1"
    seeded["inflight"] = [relative]
    save_record(board, "seat-1", seeded)
    runner = _run(tmp_path, plan)
    try:
        _until(lambda: load_record(board, "seat-1")["last_exit"] == -1)
        record = load_record(board, "seat-1")
        assert record["inflight"] == [relative]
        assert record["delivered"] == []
        assert record["started"] is False
        assert record["failures"] == 1
        assert record["paused"] is False
        assert record["turn_started"] is None
        assert record["session_id"] != "s-1"  # fresh generated id for the retry
        notice = list((board / "mail" / "lead").glob("*-foil-*.md"))
        assert notice and "turn_timeout" in notice[0].read_text()
        time.sleep(0.4)
        still = load_record(board, "seat-1")
        assert still["failures"] == 1 and still["turn_started"] is None and still["paused"] is False
    finally:
        os.killpg(runner.pid, signal.SIGKILL)
        runner.wait()


def test_timeouts_before_a_session_pause_after_the_retry_waits(tmp_path: Path) -> None:
    """A timeout before the session exists uses the retry waits, then pauses (F43)."""

    from foil.board import write_mail_at
    from foil.runner import empty_record, save_record

    log = tmp_path / "starts.log"
    (tmp_path / "probe.py").write_text(
        "import sys, time\n"
        f"open({str(log)!r}, 'a').write(sys.argv[2] + '\\n')\n"
        "time.sleep(600)\n",
        encoding="utf-8",
    )
    plan = _plan(tmp_path, turn_timeout=1, retry=[0.2, 0.2, 0.2], first="start")
    probe = str(tmp_path / "probe.py")
    plan["start"] = [sys.executable, probe, "start", "{session_id}", "{prompt}"]
    board = Path(plan["board"])
    mailed = write_mail_at(board, "seat-1", "task", "lead")
    relative = mailed.relative_to(board).as_posix()
    seeded = empty_record()
    seeded["session_id"] = "s-1"
    seeded["inflight"] = [relative]
    save_record(board, "seat-1", seeded)
    runner = _run(tmp_path, plan)
    try:
        _until(lambda: load_record(board, "seat-1")["paused"])
        record = load_record(board, "seat-1")
        assert record["failures"] == 4
        assert record["last_exit"] == -1
        assert record["started"] is False
        assert record["delivered"] == []
        assert record["inflight"] == [relative]
        starts = log.read_text().split()
        assert starts[0] == "s-1"
        assert len(starts) == 4 and len(set(starts)) == 4
        notices = [
            path.read_text(encoding="utf-8")
            for path in (board / "mail" / "lead").glob("*-foil-*.md")
        ]
        assert any("turn_timeout" in text for text in notices)
        assert any("paused after 4 failed turns (exit -1)" in text for text in notices), notices
    finally:
        os.killpg(runner.pid, signal.SIGKILL)
        runner.wait()


def test_a_timeout_after_the_session_exists_delivers_and_waits(tmp_path: Path) -> None:
    """Once a session exists, a timed-out turn is delivered and another does not start."""

    from foil.board import write_mail_at

    runs = tmp_path / "runs"
    (tmp_path / "probe.py").write_text(
        "import pathlib, sys, time\n"
        f"log = pathlib.Path({str(runs)!r})\n"
        "n = int(log.read_text()) if log.exists() else 0\n"
        "log.write_text(str(n + 1))\n"
        "if n == 0:\n"
        "    sys.exit(0)\n"
        "time.sleep(600)\n",
        encoding="utf-8",
    )
    plan = _plan(tmp_path, turn_timeout=1, retry=[30])
    board = Path(plan["board"])
    runner = _run(tmp_path, plan)
    try:
        _until(lambda: load_record(board, "seat-1")["last_exit"] == 0)
        mailed = write_mail_at(board, "seat-1", "later", "lead")
        relative = mailed.relative_to(board).as_posix()
        _until(lambda: load_record(board, "seat-1")["last_exit"] == -1)
        record = load_record(board, "seat-1")
        assert record["started"] is True
        assert relative in record["delivered"]
        assert record["inflight"] == []
        assert record["failures"] == 0 and record["paused"] is False
        time.sleep(0.4)
        assert runs.read_text() == "2"
        assert load_record(board, "seat-1")["turn_started"] is None
    finally:
        os.killpg(runner.pid, signal.SIGKILL)
        runner.wait()


def test_a_large_board_file_is_not_fully_read_when_scanning(tmp_path: Path) -> None:
    from foil.board import items_for
    from foil.board_ops import FRONT_SCAN, body_for_inline, front_fields

    plan = _plan(tmp_path)
    board = Path(plan["board"])
    mail = board / "mail" / "seat-1" / "20260101T000000Z-lead-deadbeef.md"
    header = (
        "---\ncontract: mail/v1\nfrom: lead\nto: seat-1\ntime: 2026-01-01T00:00:00Z\n---\n\n"
    )
    mail.write_bytes(header.encode() + b"x" * (FRONT_SCAN * 2))
    assert front_fields(mail) is not None
    assert body_for_inline(mail, INLINE) is None
    found = items_for(board, "seat-1", set())
    assert len(found) == 1
    prompt = wake_prompt(plan, found, restarted=False)
    assert f"--- {mail}" not in prompt


def test_delivered_paths_are_compacted_before_the_record_limit(tmp_path: Path) -> None:
    """A full board cannot push the runner record past its 1 MiB cap (N7)."""
    from foil.runner import empty_record, prune_delivered
    from foil.store import MAX_BYTES

    board = tmp_path / "board"
    mailbox = board / "mail" / "seat-1"
    mailbox.mkdir(parents=True)
    record = empty_record()
    # Many short existing paths: absent-prune keeps them; size-prune must drop the oldest.
    # Long paths so a few thousand exceed the 1 MiB record cap.
    pad = "n" * 120
    for number in range(12000):
        name = f"{number:05}-{pad}.md"
        relative = f"mail/seat-1/{name}"
        (mailbox / name).write_text("x\n", encoding="utf-8")
        record["delivered"].append(relative)
    before = len(record["delivered"])
    prune_delivered(board, record)
    encoded = (
        __import__("json").dumps(record, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
        + "\n"
    ).encode()
    assert len(encoded) <= MAX_BYTES - 64 * 1024
    assert 0 < len(record["delivered"]) < before
    assert not record["delivered"][0].startswith("mail/seat-1/00000-")


def test_a_continued_session_restart_includes_the_role(tmp_path: Path) -> None:
    """A restart on an existing session still delivers the role. An ordinary wake names it."""

    plan = _plan(tmp_path, first="turn", restarted=True)
    prompt = opening_prompt(plan, [], kind="turn", restarted=True, opening="turn", turns=2)
    assert prompt.startswith("Do the task.\n")
    assert RESTARTED in prompt
    assert "turn 2 of this session" in prompt
    assert "Re-read" not in prompt
    ordinary = opening_prompt(plan, [], kind="turn", restarted=False, opening="turn")
    assert ordinary == f"Nothing new for seat-1.\n{reminder(plan['instruction'])}\n"
    assert "Do the task." not in ordinary


def test_the_next_wake_skips_a_path_the_watermark_covers(tmp_path: Path) -> None:
    """A record pruned until no delivered path remains does not wake that mail.

    The next wake and `foil mail list --new` share one rule: a path whose send
    time is at or before `delivered_through` was delivered.
    """

    from foil.runner import empty_record, save_record

    plan = _plan(tmp_path)
    board = Path(plan["board"])
    mail = board / "mail" / "seat-1" / "20260930T120000Z-lead-0123abcd.md"
    mail.write_text(
        "---\ncontract: mail/v1\nfrom: lead\nto: seat-1\n"
        "time: 2026-09-30T12:00:00Z\n---\n\nalready delivered\n",
        encoding="utf-8",
    )
    record = empty_record()
    record["delivered"] = ["mail/seat-1/20260930T120000Z-lead-0123abcd.md"]
    record["sessions"] = [
        {
            "id": f"session-{number:05d}",
            "harness": "claude",
            "model": "m" * 190,
            "started": "2026-09-30T12:00:00Z",
        }
        for number in range(3700)
    ]
    save_record(board, "seat-1", record)
    stored = load_record(board, "seat-1")
    assert stored["delivered"] == []
    assert stored["delivered_through"] == "20260930T120000Z"

    found = Runner(_write(tmp_path, plan))._new()
    assert [item["relative"] for item in found] == []


def test_the_wake_prompt_names_the_turn_of_this_session(tmp_path: Path) -> None:
    """The count is one added line. A prompt with no count stays as it was."""

    plan = _plan(tmp_path)
    prompt = wake_prompt(plan, [], restarted=False, turns=3)
    assert prompt.splitlines()[0] == "turn 3 of this session"
    assert "Nothing new for seat-1." in prompt
    assert wake_prompt(plan, [], restarted=False) == "Nothing new for seat-1.\n"


def test_turn_25_mails_the_lead_once(tmp_path: Path) -> None:
    """Past the threshold the lead gets one mail, and the next turn adds none."""

    from foil.runner import TURN_LIMIT, empty_record, save_record

    plan = _plan(tmp_path, worker=True)
    board = Path(plan["board"])
    (board / "results").mkdir()
    record = empty_record()
    record["turns"] = TURN_LIMIT - 1
    save_record(board, "seat-1", record)
    (tmp_path / "probe.py").write_text(
        "import pathlib, sys\n"
        f"pathlib.Path({str(board / 'results' / 't.md')!r}).write_text('done\\n')\n"
        "sys.exit(0)\n",
        encoding="utf-8",
    )
    runner = _run(tmp_path, plan)
    try:
        mailbox = board / "mail" / "lead"

        def mailed() -> bool:
            return mailbox.is_dir() and any(mailbox.glob("*.md"))

        _until(mailed)
        # The runner writes the mail, then the record that says it was sent.
        _until(lambda: load_record(board, "seat-1")["turns_reminded"] is True)
        notes = [path.read_text(encoding="utf-8") for path in mailbox.glob("*.md")]
        assert len(notes) == 1
        assert "seat-1 is on turn 25 of this session" in notes[0]
        assert "foil seat renew seat-1" in notes[0]
        # The runner saves the marker just after the mail file exists.
        _until(lambda: load_record(board, "seat-1")["turns_reminded"] is True, timeout=5)
        stored = load_record(board, "seat-1")
        assert stored["turns"] == TURN_LIMIT and stored["turns_reminded"] is True
        # A later turn of the same session does not mail again.
        (board / "mail" / "seat-1" / "20260101T000000Z-lead-abcd1234.md").write_text(
            "---\ncontract: mail/v1\nfrom: lead\nto: seat-1\n"
            "time: 2026-01-01T00:00:00Z\n---\n\nagain\n",
            encoding="utf-8",
        )
        _until(lambda: load_record(board, "seat-1")["turns"] == TURN_LIMIT + 1)
        assert len(list(mailbox.glob("*.md"))) == 1
    finally:
        os.killpg(runner.pid, signal.SIGKILL)
        runner.wait()


def test_a_failed_reminder_write_is_sent_on_a_later_turn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The reminder is not recorded until the mail file exists (F43)."""

    from foil.runner import TURN_LIMIT, save_record

    plan = _plan(tmp_path, worker=True, first="turn")
    board = Path(plan["board"])
    (board / "results").mkdir()
    (board / "mail" / "seat-1" / "20260101T000000Z-lead-aaaa1111.md").write_text(
        "---\ncontract: mail/v1\nfrom: lead\nto: seat-1\n"
        "time: 2026-01-01T00:00:00Z\n---\n\ngo\n",
        encoding="utf-8",
    )
    record = load_record(board, "seat-1")
    record["turns"] = TURN_LIMIT - 1
    save_record(board, "seat-1", record)
    (tmp_path / "probe.py").write_text(
        "import pathlib, sys\n"
        f"pathlib.Path({str(board / 'results' / 't.md')!r}).write_text('done\\n')\n"
        "sys.exit(0)\n",
        encoding="utf-8",
    )

    real = write_mail_at

    def refuse(board_path: Path, to: str, text: str, sender: str) -> Path:
        if "of this session" in text:
            raise FoilError("foil: reminder write failed")
        return real(board_path, to, text, sender)

    monkeypatch.setattr("foil.runner.write_mail_at", refuse)
    real_remind = Runner._remind_turns

    def remind_then_stop(self: Runner) -> None:
        real_remind(self)
        raise SystemExit(0)

    monkeypatch.setattr(Runner, "_remind_turns", remind_then_stop)
    runner = Runner(_write(tmp_path, plan))
    with pytest.raises(SystemExit):
        runner.loop()
    stored = load_record(board, "seat-1")
    assert stored["turns"] == TURN_LIMIT
    assert stored["last_exit"] == 0
    assert stored["turns_reminded"] is False
    mailbox = board / "mail" / "lead"
    assert not mailbox.exists() or not any(
        "of this session" in path.read_text(encoding="utf-8") for path in mailbox.glob("*.md")
    )

    monkeypatch.undo()
    monkeypatch.setattr("foil.runner.write_mail_at", real)
    monkeypatch.setattr(Runner, "_remind_turns", remind_then_stop)
    (board / "mail" / "seat-1" / "20260101T000100Z-lead-bbbb2222.md").write_text(
        "---\ncontract: mail/v1\nfrom: lead\nto: seat-1\n"
        "time: 2026-01-01T00:01:00Z\n---\n\nagain\n",
        encoding="utf-8",
    )
    runner = Runner(_write(tmp_path, plan))
    with pytest.raises(SystemExit):
        runner.loop()
    stored = load_record(board, "seat-1")
    notes = [
        path.read_text(encoding="utf-8")
        for path in mailbox.glob("*.md")
        if "of this session" in path.read_text(encoding="utf-8")
    ]
    assert stored["turns"] == TURN_LIMIT + 1
    assert stored["turns_reminded"] is True
    assert len(notes) == 1
    # The failed write on turn 25 left the reminder unrecorded, so this turn sends it.
    assert f"seat-1 is on turn {TURN_LIMIT + 1} of this session" in notes[0]
    assert "foil seat renew seat-1" in notes[0]


def test_a_journal_failure_after_the_reminder_does_not_send_a_second(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The lead gets one reminder when the mail is written and the journal append fails."""

    from foil.journal import sent as real_sent
    from foil.runner import TURN_LIMIT, save_record

    plan = _plan(tmp_path, worker=True, first="turn")
    board = Path(plan["board"])
    (board / "results").mkdir()
    (board / "mail" / "seat-1" / "20260101T000000Z-lead-aaaa1111.md").write_text(
        "---\ncontract: mail/v1\nfrom: lead\nto: seat-1\n"
        "time: 2026-01-01T00:00:00Z\n---\n\ngo\n",
        encoding="utf-8",
    )
    record = load_record(board, "seat-1")
    record["turns"] = TURN_LIMIT - 1
    record["session_id"] = "s-1"
    save_record(board, "seat-1", record)
    (tmp_path / "probe.py").write_text(
        "import pathlib, sys\n"
        f"pathlib.Path({str(board / 'results' / 't.md')!r}).write_text('done\\n')\n"
        "sys.exit(0)\n",
        encoding="utf-8",
    )

    def refuse_journal(fleet: Path, board_path: Path, sender: str, to: str, path: Path) -> None:
        if "of this session" in path.read_text(encoding="utf-8"):
            raise FoilError("foil: journal append failed")
        real_sent(fleet, board_path, sender, to, path)

    monkeypatch.setattr("foil.runner.sent", refuse_journal)
    real_remind = Runner._remind_turns

    def remind_then_stop(self: Runner) -> None:
        real_remind(self)
        raise SystemExit(0)

    monkeypatch.setattr(Runner, "_remind_turns", remind_then_stop)
    runner = Runner(_write(tmp_path, plan))
    with pytest.raises(SystemExit):
        runner.loop()
    mailbox = board / "mail" / "lead"
    first = [
        path.read_text(encoding="utf-8")
        for path in mailbox.glob("*.md")
        if "of this session" in path.read_text(encoding="utf-8")
    ]
    assert len(first) == 1
    assert "turn-reminder seat-1 s-1" in first[0]
    # The journal failure is the window under test. Drop the flag the runner
    # set after seeing its own mail, so the next turn has only the file.
    stored = load_record(board, "seat-1")
    stored["turns_reminded"] = False
    save_record(board, "seat-1", stored)

    monkeypatch.undo()
    monkeypatch.setattr(Runner, "_remind_turns", remind_then_stop)
    (board / "mail" / "seat-1" / "20260101T000100Z-lead-bbbb2222.md").write_text(
        "---\ncontract: mail/v1\nfrom: lead\nto: seat-1\n"
        "time: 2026-01-01T00:01:00Z\n---\n\nagain\n",
        encoding="utf-8",
    )
    runner = Runner(_write(tmp_path, plan))
    with pytest.raises(SystemExit):
        runner.loop()
    notes = [
        path.read_text(encoding="utf-8")
        for path in mailbox.glob("*.md")
        if "of this session" in path.read_text(encoding="utf-8")
    ]
    assert len(notes) == 1
    assert load_record(board, "seat-1")["turns"] == TURN_LIMIT + 1
    assert load_record(board, "seat-1")["turns_reminded"] is True


def test_a_reminder_for_s_10_does_not_suppress_the_next_session_s_1(tmp_path: Path) -> None:
    """A whole-line marker, so session s-10 does not count as session s-1 (F43)."""

    from foil.runner import TURN_LIMIT, empty_record, save_record

    plan = _plan(tmp_path, worker=True, first="turn", session_id="s-10")
    board = Path(plan["board"])
    (board / "results").mkdir()
    (board / "mail" / "seat-1" / "20260101T000000Z-lead-aaaa1111.md").write_text(
        "---\ncontract: mail/v1\nfrom: lead\nto: seat-1\n"
        "time: 2026-01-01T00:00:00Z\n---\n\ngo\n",
        encoding="utf-8",
    )
    record = empty_record()
    record["turns"] = TURN_LIMIT - 1
    record["session_id"] = "s-10"
    save_record(board, "seat-1", record)
    (tmp_path / "probe.py").write_text(
        "import pathlib, sys\n"
        f"pathlib.Path({str(board / 'results' / 't.md')!r}).write_text('done\\n')\n"
        "sys.exit(0)\n",
        encoding="utf-8",
    )
    real_remind = Runner._remind_turns

    def remind_then_stop(self: Runner) -> None:
        real_remind(self)
        raise SystemExit(0)

    monkey = pytest.MonkeyPatch()
    monkey.setattr(Runner, "_remind_turns", remind_then_stop)
    try:
        runner = Runner(_write(tmp_path, plan))
        with pytest.raises(SystemExit):
            runner.loop()
        mailbox = board / "mail" / "lead"
        first = [
            path.read_text(encoding="utf-8")
            for path in mailbox.glob("*.md")
            if "turn-reminder seat-1 s-10" in path.read_text(encoding="utf-8").splitlines()
        ]
        assert len(first) == 1

        # Renew replaces the record and starts the next session at s-1.
        renewed = empty_record()
        renewed["session_id"] = "s-1"
        renewed["turns"] = TURN_LIMIT - 1
        save_record(board, "seat-1", renewed)
        plan["session_id"] = "s-1"
        (board / "mail" / "seat-1" / "20260101T000100Z-lead-bbbb2222.md").write_text(
            "---\ncontract: mail/v1\nfrom: lead\nto: seat-1\n"
            "time: 2026-01-01T00:01:00Z\n---\n\nagain\n",
            encoding="utf-8",
        )
        runner = Runner(_write(tmp_path, plan))
        with pytest.raises(SystemExit):
            runner.loop()
        notes = [
            path.read_text(encoding="utf-8")
            for path in mailbox.glob("*.md")
            if "of this session" in path.read_text(encoding="utf-8")
        ]
        assert len(notes) == 2
        assert any("turn-reminder seat-1 s-1" in text.splitlines() for text in notes)
        assert load_record(board, "seat-1")["session_id"] == "s-1"
        assert load_record(board, "seat-1")["turns_reminded"] is True
    finally:
        monkey.undo()


def test_an_exit_1_that_pauses_at_the_threshold_reminds_the_lead(tmp_path: Path) -> None:
    """A nonzero exit that pauses still mails the count reminder (F43)."""

    from foil.runner import TURN_LIMIT, save_record

    plan = _plan(tmp_path, start=[str(tmp_path / "missing"), "{prompt}"], retry=[])
    board = Path(plan["board"])
    record = load_record(board, "seat-1")
    record["turns"] = TURN_LIMIT - 1
    save_record(board, "seat-1", record)
    runner = _run(tmp_path, plan)
    try:
        mailbox = board / "mail" / "lead"

        def reminded() -> bool:
            if not mailbox.is_dir():
                return False
            return any(
                "of this session" in path.read_text(encoding="utf-8")
                for path in mailbox.glob("*.md")
            )

        _until(reminded)
        _until(lambda: load_record(board, "seat-1")["paused"] is True)
        # paused is saved before the reminder mail and the turns_reminded flag.
        _until(lambda: load_record(board, "seat-1")["turns_reminded"] is True)
        notes = [path.read_text(encoding="utf-8") for path in mailbox.glob("*.md")]
        reminders = [text for text in notes if "of this session" in text]
        assert len(reminders) == 1
        assert "seat-1 is on turn 25 of this session" in reminders[0]
        assert "foil seat renew seat-1" in reminders[0]
        assert any("paused after" in text for text in notes)
        stored = load_record(board, "seat-1")
        assert stored["turns"] == TURN_LIMIT
        assert stored["turns_reminded"] is True
        assert stored["last_exit"] == 127
    finally:
        os.killpg(runner.pid, signal.SIGKILL)
        runner.wait()


def test_a_system_seat_gets_a_short_first_prompt_and_no_reread_line(tmp_path: Path) -> None:
    plan = _plan(tmp_path, system=True)
    assert first_prompt(plan) == "Your role instructions are in your system instructions. Begin.\n"
    assert wake_prompt(plan, [], restarted=False) == "Nothing new for seat-1.\n"
    assert "Re-read" not in wake_prompt(plan, [], restarted=True)
    ordinary = opening_prompt(plan, [], kind="turn", restarted=False, opening="turn")
    assert ordinary == "Nothing new for seat-1.\n"


def test_a_wake_without_a_system_slot_ends_naming_the_instruction_file(tmp_path: Path) -> None:
    """The first prompt that carried the role may be compacted away, so each wake names it."""

    plan = _plan(tmp_path)
    mail = Path(plan["board"]) / "mail" / "seat-1" / "20261109T000000Z-lead-0123abcd.md"
    mail.write_text("---\nfrom: lead\n---\n\nhi\n", encoding="utf-8")
    items = [{"time": "t", "from": "lead", "path": str(mail), "relative": "mail/seat-1/x.md"}]
    prompt = opening_prompt(plan, items, kind="turn", restarted=False, opening="turn", turns=3)
    lines = prompt.splitlines()
    assert lines[-1] == reminder(plan["instruction"])
    assert plan["instruction"] in lines[-1] and "compacted" in lines[-1]
    assert prompt.count(plan["instruction"]) == 1
    # A start already carries the whole file, so it does not name it again.
    start = opening_prompt(plan, items, kind="start", restarted=False, opening="start")
    assert reminder(plan["instruction"]) not in start


def test_the_instruction_text_is_filled_in_on_every_turn(tmp_path: Path) -> None:
    probe = tmp_path / "probe.py"
    probe.write_text(
        "import json, sys\n"
        "open(sys.argv[1], 'a').write(json.dumps(sys.argv[2:]) + '\\n')\n",
        encoding="utf-8",
    )
    seen = tmp_path / "seen.jsonl"
    flag = "developer_instructions={instruction_toml}"
    argv = [sys.executable, str(probe), str(seen), "-c", flag, "{prompt}"]
    plan = _plan(tmp_path, start=argv, turn=argv, system=True)
    (tmp_path / "fleet" / "run" / "instructions" / "seat-1.md").write_text(
        'Say "hi"\n{prompt}\n', encoding="utf-8"
    )
    runner = Runner(_write(tmp_path, plan))
    assert runner.turn("start", "first") == 0
    assert runner.turn("turn", "again") == 0
    first, second = [json.loads(line) for line in seen.read_text().splitlines()]
    assert first == ["-c", 'developer_instructions="Say \\"hi\\"\\n{prompt}\\n"', "first"]
    assert second[:2] == first[:2] and second[2] == "again"


def test_the_plain_instruction_text_is_filled_in_on_every_turn(tmp_path: Path) -> None:
    probe = tmp_path / "probe.py"
    probe.write_text(
        "import json, sys\n"
        "open(sys.argv[1], 'a').write(json.dumps(sys.argv[2:]) + '\\n')\n",
        encoding="utf-8",
    )
    seen = tmp_path / "seen.jsonl"
    argv = [sys.executable, str(probe), str(seen), "--rules", "{instruction_text}", "{prompt}"]
    plan = _plan(tmp_path, start=argv, turn=argv, system=True)
    file = tmp_path / "fleet" / "run" / "instructions" / "seat-1.md"
    file.write_text('Say "hi"\n{instruction_toml} {prompt}\n', encoding="utf-8")
    runner = Runner(_write(tmp_path, plan))
    assert runner.turn("start", "first") == 0
    # A lesson rewrites the file between turns; the next turn carries the new text.
    file.write_text("Rewritten.\n", encoding="utf-8")
    assert runner.turn("turn", "again") == 0
    first, second = [json.loads(line) for line in seen.read_text().splitlines()]
    assert first == ["--rules", 'Say "hi"\n{instruction_toml} {prompt}\n', "first"]
    assert second == ["--rules", "Rewritten.\n", "again"]


def test_the_plain_instruction_text_names_a_file_argv_cannot_carry(tmp_path: Path) -> None:
    from foil.runner import SYSTEM_INLINE

    plan = _plan(tmp_path, system=True)
    file = Path(plan["instruction"])
    named = f"Read {file} before anything else. It is your instruction file."
    runner = Runner(_write(tmp_path, plan))
    file.write_text("a\x7fb\n", encoding="utf-8")
    assert runner._instruction_text() == "a\x7fb\n"
    file.write_text("x" * SYSTEM_INLINE, encoding="utf-8")
    assert runner._instruction_text() == "x" * SYSTEM_INLINE
    file.write_text("x" * (SYSTEM_INLINE + 1), encoding="utf-8")
    assert runner._instruction_text() == named
    file.write_text("a\x00b\n", encoding="utf-8")
    assert runner._instruction_text() == named
    file.unlink()
    assert runner._instruction_text() == named


def test_the_instruction_text_is_a_toml_string_or_names_a_file_too_big_for_argv(
    tmp_path: Path,
) -> None:
    from foil.runner import SYSTEM_INLINE

    plan = _plan(tmp_path, system=True)
    file = Path(plan["instruction"])
    runner = Runner(_write(tmp_path, plan))
    file.write_text("a\x7fb\n", encoding="utf-8")
    assert runner._instruction_toml() == '"a\\u007fb\\n"'
    file.write_text("x" * SYSTEM_INLINE, encoding="utf-8")
    assert runner._instruction_toml() == json.dumps(
        f"Read {file} before anything else. It is your instruction file."
    )


def test_a_model_swap_runs_the_next_turn_on_the_same_session(tmp_path: Path) -> None:
    """The runner reads the rewritten plan, keeps its session, and starts no turn of its own."""

    log = tmp_path / "argv.log"
    (tmp_path / "probe.py").write_text(
        f"import json, sys\nopen({str(log)!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n",
        encoding="utf-8",
    )
    probe = str(tmp_path / "probe.py")

    def argv(kind: str, model: str) -> list[str]:
        return [sys.executable, probe, kind, "--model", model, "{session_id}", "{prompt}"]

    plan = _plan(tmp_path, start=argv("start", "old-model"), turn=argv("turn", "old-model"))
    board = Path(plan["board"])
    runner = _run(tmp_path, plan)

    def calls() -> list[list[str]]:
        if not log.is_file():
            return []
        return [json.loads(line) for line in log.read_text().splitlines()]

    try:
        _until(lambda: len(calls()) == 1 and load_record(board, "seat-1")["started"])
        record = load_record(board, "seat-1")
        assert record["sessions"][-1]["id"] == "s-1"
        _write(
            tmp_path,
            _plan(tmp_path, start=argv("start", "new-model"), turn=argv("turn", "new-model")),
        )
        marker = record_path(board, "seat-1", ".model")
        marker.write_text("new-model", encoding="utf-8")
        _until(lambda: not marker.exists())
        _until(lambda: load_record(board, "seat-1")["sessions"][-1]["model"] == "new-model")
        time.sleep(1.5)
        assert len(calls()) == 1
        write_mail_at(board, "seat-1", "next", "lead")
        _until(lambda: len(calls()) == 2)
        kind, flag, model, session = calls()[1][:4]
        assert (kind, flag, model, session) == ("turn", "--model", "new-model", "s-1")
        record = load_record(board, "seat-1")
        assert record["turns"] == 2
        assert [item["id"] for item in record["sessions"]] == ["s-1"]
    finally:
        os.killpg(runner.pid, signal.SIGKILL)
        runner.wait()


def _models(tmp_path: Path, fail: dict[str, int]) -> tuple[Path, Path]:
    """A probe that logs its model and fails the first N calls on each model in ``fail``.

    A count below 0 fails every call on that model.
    """

    log = tmp_path / "argv.log"
    counts = tmp_path / "counts.json"
    (tmp_path / "probe.py").write_text(
        "import json, os, sys\n"
        f"log, counts, fail = {str(log)!r}, {str(counts)!r}, {fail!r}\n"
        "model = sys.argv[3]\n"
        "open(log, 'a').write(json.dumps(sys.argv[1:4]) + '\\n')\n"
        "seen = json.load(open(counts)) if os.path.exists(counts) else {}\n"
        "seen[model] = seen.get(model, 0) + 1\n"
        "json.dump(seen, open(counts, 'w'))\n"
        "limit = fail.get(model, 0)\n"
        "sys.exit(1 if limit < 0 or seen[model] <= limit else 0)\n",
        encoding="utf-8",
    )
    return log, counts


def _fallback_plan(tmp_path: Path, models: list[str], **changes: object) -> dict:
    probe = str(tmp_path / "probe.py")

    def argv(kind: str, model: str) -> list[str]:
        return [sys.executable, probe, kind, "--model", model, "{session_id}", "{prompt}"]

    return _plan(
        tmp_path,
        start=argv("start", models[0]),
        turn=argv("turn", models[0]),
        model=models[0],
        fallback=[
            {"model": model, "start": argv("start", model), "turn": argv("turn", model)}
            for model in models[1:]
        ],
        **changes,
    )


def _calls(log: Path) -> list[list[str]]:
    if not log.is_file():
        return []
    return [json.loads(line) for line in log.read_text().splitlines()]


def test_a_plan_with_a_bad_fallback_entry_is_refused(tmp_path: Path) -> None:
    with pytest.raises(RunnerError):
        load_plan(_write(tmp_path, _plan(tmp_path, fallback=[{"model": "b", "start": []}])))
    with pytest.raises(RunnerError):
        load_plan(_write(tmp_path, _plan(tmp_path, model=None)))


def test_one_failure_retries_on_the_same_model(tmp_path: Path) -> None:
    log, _ = _models(tmp_path, {"a": 1})
    plan = _fallback_plan(tmp_path, ["a", "b"])
    board = Path(plan["board"])
    runner = _run(tmp_path, plan)
    try:
        _until(lambda: load_record(board, "seat-1")["started"])
    finally:
        os.killpg(runner.pid, signal.SIGKILL)
        runner.wait()
    assert [call[2] for call in _calls(log)] == ["a", "a"]
    assert not any(item["event"] == "fallback" for item in _facts(board))


def test_two_failures_move_the_turn_to_the_next_model_on_the_same_session(
    tmp_path: Path,
) -> None:
    log, _ = _models(tmp_path, {"a": -1})
    plan = _fallback_plan(tmp_path, ["a", "b"])
    board = Path(plan["board"])
    runner = _run(tmp_path, plan)
    try:
        _until(lambda: load_record(board, "seat-1")["started"])
        write_mail_at(board, "seat-1", "next", "lead")
        _until(lambda: len(_calls(log)) == 4)
        time.sleep(0.5)
    finally:
        os.killpg(runner.pid, signal.SIGKILL)
        runner.wait()
    calls = _calls(log)
    # Start fails twice on a, then runs on b. The next turn stays on b.
    assert [call[2] for call in calls] == ["a", "a", "b", "b"]
    assert [call[0] for call in calls] == ["start", "start", "start", "turn"]
    record = load_record(board, "seat-1")
    assert record["failures"] == 0 and not record["paused"]
    # seat list reads this to show the model the seat runs on now.
    assert record["fallback"] == "b"
    facts = [item for item in _facts(board) if item["event"] == "fallback"]
    assert [(item["model"], item["exit"]) for item in facts] == [("b", 1)]
    output = runner.stdout.read().decode() if runner.stdout else ""
    assert "foil: a failed 2 turns in a row (exit 1); retrying on b" in output


def test_a_later_turn_falls_back_and_keeps_the_session(tmp_path: Path) -> None:
    log, counts = _models(tmp_path, {})
    plan = _fallback_plan(tmp_path, ["a", "b"])
    board = Path(plan["board"])
    runner = _run(tmp_path, plan)
    try:
        _until(lambda: load_record(board, "seat-1")["started"])
        # From now on a fails every call.
        _models(tmp_path, {"a": -1})
        write_mail_at(board, "seat-1", "next", "lead")
        _until(lambda: len(_calls(log)) == 4)
        _until(lambda: not load_record(board, "seat-1")["inflight"])
    finally:
        os.killpg(runner.pid, signal.SIGKILL)
        runner.wait()
    calls = _calls(log)
    assert [(call[0], call[2]) for call in calls] == [
        ("start", "a"), ("turn", "a"), ("turn", "a"), ("turn", "b"),
    ]
    assert json.loads(counts.read_text())["b"] == 1


def test_a_seat_goes_back_to_its_own_model_after_the_hold(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """After FALLBACK_HOLD the next turn tries the seat's own model, and one failure there
    moves it straight back."""

    log, _ = _models(tmp_path, {"a": -1})
    plan = _fallback_plan(tmp_path, ["a", "b"])
    board = Path(plan["board"])
    runner = Runner(_write(tmp_path, plan))
    monkeypatch.setattr("foil.runner.FALLBACK_HOLD", 0.5)
    monkeypatch.setattr("foil.runner.POLL", 0.05)
    monkeypatch.setattr("foil.runner.COALESCE", 0.05)
    turns = {"n": 0}
    real_turn = runner.turn

    def counted(*args: object, **kwargs: object) -> int:
        code = real_turn(*args, **kwargs)
        turns["n"] += 1
        if turns["n"] == 3:
            time.sleep(0.6)
            write_mail_at(board, "seat-1", "later", "lead")
        if turns["n"] == 5:
            raise KeyboardInterrupt
        return code

    runner.turn = counted  # type: ignore[method-assign]
    with pytest.raises(KeyboardInterrupt):
        runner.loop()
    # a, a, b (start); then a probe on a fails once and b runs the turn.
    assert [call[2] for call in _calls(log)] == ["a", "a", "b", "a", "b"]


def test_a_success_on_the_own_model_after_the_hold_stays_there(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log, counts = _models(tmp_path, {"a": 2})
    plan = _fallback_plan(tmp_path, ["a", "b"])
    board = Path(plan["board"])
    runner = Runner(_write(tmp_path, plan))
    monkeypatch.setattr("foil.runner.FALLBACK_HOLD", 0.5)
    monkeypatch.setattr("foil.runner.POLL", 0.05)
    monkeypatch.setattr("foil.runner.COALESCE", 0.05)
    turns = {"n": 0}
    real_turn = runner.turn

    def counted(*args: object, **kwargs: object) -> int:
        code = real_turn(*args, **kwargs)
        turns["n"] += 1
        if turns["n"] == 3:
            time.sleep(0.6)
            write_mail_at(board, "seat-1", "later", "lead")
        if turns["n"] == 4:
            write_mail_at(board, "seat-1", "again", "lead")
        if turns["n"] == 5:
            raise KeyboardInterrupt
        return code

    runner.turn = counted  # type: ignore[method-assign]
    with pytest.raises(KeyboardInterrupt):
        runner.loop()
    assert [call[2] for call in _calls(log)] == ["a", "a", "b", "a", "a"]


def test_every_model_failing_pauses_once_and_names_how_many_were_tried(
    tmp_path: Path,
) -> None:
    log, _ = _models(tmp_path, {"a": -1, "b": -1, "c": -1})
    plan = _fallback_plan(tmp_path, ["a", "b", "c"])
    board = Path(plan["board"])
    runner = _run(tmp_path, plan)
    try:
        _until(lambda: load_record(board, "seat-1")["paused"])
        time.sleep(0.5)
    finally:
        os.killpg(runner.pid, signal.SIGKILL)
        runner.wait()
    # Two tries on each model before the last; the last keeps the whole retry schedule.
    assert [call[2] for call in _calls(log)] == ["a", "a", "b", "b", "c", "c", "c", "c"]
    mail = [path.read_text() for path in (board / "mail" / "lead").glob("*.md")]
    paused = [text for text in mail if "paused after" in text]
    assert len(paused) == 1
    assert "seat-1 paused after 8 failed turns on 3 models (exit 1)" in paused[0]


def test_one_model_keeps_the_retry_schedule_and_pause_mail(tmp_path: Path) -> None:
    log, _ = _models(tmp_path, {"a": -1})
    plan = _fallback_plan(tmp_path, ["a"])
    board = Path(plan["board"])
    runner = _run(tmp_path, plan)
    try:
        _until(lambda: load_record(board, "seat-1")["paused"])
    finally:
        os.killpg(runner.pid, signal.SIGKILL)
        runner.wait()
    assert [call[2] for call in _calls(log)] == ["a"] * 4
    mail = "".join(path.read_text() for path in (board / "mail" / "lead").glob("*.md"))
    assert "seat-1 paused after 4 failed turns (exit 1)" in mail


def test_a_resume_after_a_pause_starts_on_the_own_model(tmp_path: Path) -> None:
    log, _ = _models(tmp_path, {"a": 2, "b": -1})
    plan = _fallback_plan(tmp_path, ["a", "b"])
    board = Path(plan["board"])
    runner = _run(tmp_path, plan)
    try:
        _until(lambda: load_record(board, "seat-1")["paused"])
        record_path(board, "seat-1", ".resume").write_text("", encoding="utf-8")
        _until(lambda: load_record(board, "seat-1")["started"])
    finally:
        os.killpg(runner.pid, signal.SIGKILL)
        runner.wait()
    assert [call[2] for call in _calls(log)] == ["a", "a", "b", "b", "b", "b", "a"]


def test_a_failed_try_of_the_own_model_goes_back_to_the_fallback_that_worked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log, _ = _models(tmp_path, {"a": -1, "b": -1})
    plan = _fallback_plan(tmp_path, ["a", "b", "c"])
    board = Path(plan["board"])
    runner = Runner(_write(tmp_path, plan))
    monkeypatch.setattr("foil.runner.FALLBACK_HOLD", 0.5)
    monkeypatch.setattr("foil.runner.POLL", 0.05)
    monkeypatch.setattr("foil.runner.COALESCE", 0.05)
    turns = {"n": 0}
    real_turn = runner.turn

    def counted(*args: object, **kwargs: object) -> int:
        code = real_turn(*args, **kwargs)
        turns["n"] += 1
        if turns["n"] == 5:
            time.sleep(0.6)
            write_mail_at(board, "seat-1", "later", "lead")
        if turns["n"] == 7:
            raise KeyboardInterrupt
        return code

    runner.turn = counted  # type: ignore[method-assign]
    with pytest.raises(KeyboardInterrupt):
        runner.loop()
    # a, a, b, b, c; then the try of a fails once and the turn runs on c, not b.
    assert [call[2] for call in _calls(log)] == ["a", "a", "b", "b", "c", "a", "c"]
