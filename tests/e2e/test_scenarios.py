"""Scenarios 1–7: real Foil, tmux, and git. Only the agent is foil-fake."""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Iterator
from importlib.resources import files
from pathlib import Path

import pytest

from foil import __version__
from foil.board_ops import split_front_matter
from foil.cli import main
from foil.errors import FoilError
from foil.lifecycle import _state as seat_state
from foil.project import foil_root, store_root
from foil.store import load_registry

pytestmark = pytest.mark.e2e

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment.pop("FOIL_SEAT_ID", None)
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=False,
        capture_output=True,
        text=True,
        env=environment,
    )


def _prepare(
    tmp_path: Path,
    fixture: str,
    monkeypatch: pytest.MonkeyPatch,
    *,
    fake: bool = True,
    root: Path | None = None,
) -> Path:
    repo = tmp_path / "project" if root is None else root
    repo.mkdir()
    source = FIXTURES / fixture
    for path in source.rglob("*"):
        if not path.is_file() or "scripts" in path.relative_to(source).parts:
            continue
        target = repo / path.relative_to(source)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
    assert _git(repo, "init", "--quiet").returncode == 0
    assert _git(repo, "config", "user.name", "Foil Test").returncode == 0
    assert _git(repo, "config", "user.email", "foil-test@localhost").returncode == 0
    assert _git(repo, "add", "-A").returncode == 0
    assert _git(repo, "commit", "--allow-empty", "-m", "base").returncode == 0
    monkeypatch.chdir(repo)
    assert main(["init"]) == 0
    if not fake:
        chosen = os.environ.get("FOIL_E2E_HARNESS")
        if chosen:
            _set_harness(repo, chosen)
        return repo
    mapping = store_root() / "mapping.toml"
    text = re.sub(
        r'(?m)^harness = ".*"$',
        'harness = "fake"',
        mapping.read_text(encoding="utf-8"),
    )
    mapping.write_text(text, encoding="utf-8")
    return repo


def _scripts(repo: Path, fixture: str, seats: dict[str, str]) -> None:
    source = FIXTURES / fixture / "scripts"
    dest = foil_root(repo) / "fleets" / "main" / "run" / "fake"
    dest.mkdir(parents=True, exist_ok=True)
    for seat, name in seats.items():
        shutil.copy(source / name, dest / f"{seat}.json")


def _logs(repo: Path) -> str:
    directory = foil_root(repo) / "fleets" / "main" / "run" / "fake"
    if not directory.is_dir():
        return ""
    chunks = []
    for path in sorted(directory.glob("*.log")):
        chunks.append(f"----- {path.name}\n{path.read_text(encoding='utf-8')}")
    return "\n".join(chunks)


def _dead(repo: Path) -> set[str]:
    """Each seat of each fleet whose recorded window no longer runs it, with that window."""

    fleets = foil_root(repo) / "fleets"
    found: set[str] = set()
    for fleet in sorted(path.name for path in fleets.glob("*") if path.is_dir()):
        try:
            registry = load_registry(repo, fleet)
        except FoilError:
            continue
        for name, record in registry["seats"].items():
            if seat_state(registry, name, record) == "dead":
                found.add(f"{fleet}/{name} {record.get('window_id') or '-'}")
    return found


def _wait(repo: Path, predicate, timeout: float = 90, *, deaths: bool = False) -> None:
    """Wait for ``predicate``. A seat that dies ends the wait at once unless ``deaths``."""

    deadline = time.monotonic() + timeout
    checked = time.monotonic()
    dead: set[str] = set()
    while time.monotonic() < deadline:
        if predicate():
            return
        if not deaths and time.monotonic() - checked >= 1:
            # Dead on two checks a second apart, on the same window, is not a launch in progress.
            now = _dead(repo)
            if now & dead:
                raise AssertionError(f"died: {', '.join(sorted(now & dead))}\n{_logs(repo)}")
            dead, checked = now, time.monotonic()
        time.sleep(0.2)
    raise AssertionError(f"timed out\n{_logs(repo)}")


def _set_auto(repo: Path) -> None:
    """Live tier only: every default template runs unattended."""

    roles = store_root() / "roles.toml"
    text = re.sub(
        r'(?m)^permission = ".*"$',
        'permission = "auto"',
        roles.read_text(encoding="utf-8"),
    )
    roles.write_text(text, encoding="utf-8")


def _set_harness(repo: Path, harness: str) -> None:
    """Rewrite the harness id of the three default templates."""

    mapping = store_root() / "mapping.toml"
    text = re.sub(
        r'(?m)^harness = ".*"$',
        f'harness = "{harness}"',
        mapping.read_text(encoding="utf-8"),
    )
    mapping.write_text(text, encoding="utf-8")


def _peek_report(repo: Path) -> str:
    """Pane text for the lead and every other living seat."""

    previous = Path.cwd()
    os.chdir(repo)
    try:
        listed = io.StringIO()
        with contextlib.redirect_stdout(listed):
            main(["seat", "list"])
        names = ["lead"]
        for line in listed.getvalue().splitlines():
            parts = line.split("\t")
            if len(parts) >= 3 and parts[2] == "alive" and parts[0] not in names:
                names.append(parts[0])
        chunks = []
        for name in names:
            out = io.StringIO()
            err = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = main(["seat", "peek", name])
            pane = f"foil seat peek {name} ({code})\n{out.getvalue()}{err.getvalue()}"
            chunks.append(pane)
        return "\n".join(chunks)
    finally:
        os.chdir(previous)


@contextlib.contextmanager
def _live_failure_panes(repo: Path) -> Iterator[None]:
    try:
        yield
    except Exception as exc:
        raise AssertionError(f"{exc}\n{_peek_report(repo)}") from exc


def _close(repo: Path) -> None:
    session = load_registry(repo).get("tmux_session") or ""
    if session:
        subprocess.run(["tmux", "kill-session", "-t", session], check=False, capture_output=True)


def _status(repo: Path) -> str:
    path = foil_root(repo) / "fleets" / "main" / "board" / "status.md"
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8")


def _no_windows(session: str) -> None:
    listed = subprocess.run(
        ["tmux", "list-windows", "-t", session],
        check=False,
        capture_output=True,
        text=True,
    )
    assert listed.returncode != 0


def _finish_scenario_1(repo: Path, timeout: float = 90) -> None:
    _wait(repo, lambda: "state: done" in _status(repo), timeout)
    assert "done" in _status(repo)
    lead = load_registry(repo)["seats"]["lead"]
    assert lead["branch"] == "foil/goal-main"
    merged = _git(repo, "merge-base", "--is-ancestor", "foil/implementer-1", "foil/goal-main")
    assert merged.returncode == 0
    assert _git(repo, "merge-base", "--is-ancestor", "foil/goal-main", "HEAD").returncode != 0
    checked = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--noconftest", "check_calc.py"],
        cwd=lead["worktree"],
        check=False,
        capture_output=True,
        text=True,
    )
    assert checked.returncode == 0, checked.stdout + checked.stderr
    session = str(load_registry(repo)["tmux_session"])
    assert main(["seat", "kill", "--all"]) == 0
    _no_windows(session)


def test_scenario_1_merges_a_reviewed_fix(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _prepare(tmp_path, "scenario-1", monkeypatch)
    try:
        _scripts(
            repo,
            "scenario-1",
            {
                "lead": "lead.json",
                "implementer-1": "implementer.json",
                "reviewer-1": "reviewer.json",
            },
        )
        assert main(["seat", "spawn", "lead", "--task", "make the tests pass"]) == 0
        _finish_scenario_1(repo)
    finally:
        _close(repo)


def test_scenario_2_worker_cannot_change_the_fleet(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _prepare(tmp_path, "scenario-2", monkeypatch)
    try:
        assert main(["seat", "spawn", "lead"]) == 0
        assert main(["seat", "spawn", "implementer"]) == 0
        before = (foil_root(repo) / "fleets" / "main" / "run" / "registry.json").read_text(
            encoding="utf-8"
        )
        monkeypatch.setenv("FOIL_SEAT_ID", "implementer-1")
        assert main(["seat", "spawn", "reviewer"]) == 1
        assert capsys.readouterr().err == "foil: not allowed\n"
        assert main(["seat", "kill", "lead"]) == 1
        assert capsys.readouterr().err == "foil: not allowed\n"
        monkeypatch.delenv("FOIL_SEAT_ID")
        after = (foil_root(repo) / "fleets" / "main" / "run" / "registry.json").read_text(
            encoding="utf-8"
        )
        assert after == before
    finally:
        _close(repo)


def test_scenario_3_resumes_after_the_session_dies(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _prepare(tmp_path, "scenario-1", monkeypatch)
    try:
        _scripts(
            repo,
            "scenario-1",
            {
                "lead": "lead.json",
                "implementer-1": "implementer.json",
                "reviewer-1": "reviewer.json",
            },
        )
        assert main(["seat", "spawn", "lead", "--task", "make the tests pass"]) == 0
        _wait(repo, lambda: "implementer-1" in load_registry(repo)["seats"])
        session = str(load_registry(repo)["tmux_session"])
        killed = subprocess.run(
            ["tmux", "kill-session", "-t", session],
            check=False,
            capture_output=True,
            text=True,
        )
        assert killed.returncode == 0
        assert main(["seat", "resume"]) == 0
        _finish_scenario_1(repo)
    finally:
        _close(repo)


def test_restart_peek_and_mail_stay_on_the_same_seat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _prepare(tmp_path, "scenario-2", monkeypatch)

    def pane(name: str) -> str:
        if main(["seat", "peek", name]) != 0:
            capsys.readouterr()
            return ""
        return capsys.readouterr().out

    try:
        assert main(["seat", "spawn", "lead"]) == 0
        assert main(["seat", "spawn", "implementer"]) == 0
        session = str(load_registry(repo)["tmux_session"])
        killed = subprocess.run(
            ["tmux", "kill-session", "-t", session],
            check=False,
            capture_output=True,
            text=True,
        )
        assert killed.returncode == 0
        assert main(["seat", "resume"]) == 0
        # Widen before peeking. A narrow terminal wraps "implementer-1".
        for record in load_registry(repo)["seats"].values():
            subprocess.run(
                ["tmux", "resize-window", "-t", record["window_id"], "-x", "400"],
                check=False,
                capture_output=True,
            )
        _wait(
            repo,
            lambda: (
                "foil-fake lead turn" in pane("lead")
                and "foil-fake implementer-1 turn" in pane("implementer-1")
            ),
        )
        assert main(["send", "lead", "ping the lead"]) == 0
        mail = next((foil_root(repo) / "fleets" / "main" / "board" / "mail" / "lead").glob("*.md"))
        path = str(mail.resolve())
        _wait(repo, lambda: path in pane("lead"))
        lead = pane("lead")
        worker = pane("implementer-1")
        assert "foil-fake lead turn" in lead
        assert path in lead
        assert "foil-fake implementer-1" not in lead
        assert "foil-fake implementer-1 turn" in worker
        assert "foil-fake lead" not in worker
        assert path not in worker
    finally:
        _close(repo)


def test_scenario_4a_launched_lead_asks_the_human(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for variable in ("CODEX_THREAD_ID", "CLAUDE_CODE_SESSION_ID", "GROK_SESSION_ID"):
        monkeypatch.delenv(variable, raising=False)
    repo = _prepare(tmp_path, "scenario-4a", monkeypatch)
    board = foil_root(repo) / "fleets" / "main" / "board"
    try:
        _scripts(repo, "scenario-4a", {"lead": "lead.json"})
        assert main(["seat", "spawn", "lead", "--task", "ask the human"]) == 0
        capsys.readouterr()
        assert main(["mail", "wait", "--timeout", "90"]) == 0
        waited = capsys.readouterr().out
        assert " lead " in waited
        assert str((board / "mail" / "user").resolve()) in waited
        assert "Which color" in _status(repo)
        assert main(["send", "lead", "use blue"]) == 0
        _wait(repo, lambda: "The answer is blue." in _status(repo))
        window = load_registry(repo)["seats"]["lead"]["window_id"]

        def turn_finished() -> bool:
            result = subprocess.run(
                ["tmux", "capture-pane", "-p", "-t", window, "-S", "-40"],
                check=True,
                capture_output=True,
                text=True,
            )
            # Status is written before the runner prints the second end line.
            return result.stdout.count("foil: turn ended (exit 0)") >= 2

        _wait(repo, turn_finished)
        captured = subprocess.run(
            ["tmux", "capture-pane", "-p", "-t", window, "-S", "-40"],
            check=True,
            capture_output=True,
            text=True,
        )
        capsys.readouterr()
        assert main(["seat", "peek", "lead"]) == 0
        assert capsys.readouterr().out == captured.stdout
        assert "foil-fake lead turn 0" in captured.stdout
    finally:
        _close(repo)


def test_scenario_4b_joined_lead_waits_for_a_worker_and_hands_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for variable in ("CODEX_THREAD_ID", "CLAUDE_CODE_SESSION_ID", "GROK_SESSION_ID"):
        monkeypatch.delenv(variable, raising=False)
    repo = _prepare(tmp_path, "scenario-4b", monkeypatch)
    board = foil_root(repo) / "fleets" / "main" / "board"
    try:
        _scripts(repo, "scenario-4b", {"implementer-1": "implementer.json"})
        # Every wait checks seats, so a live worker reported dead fails the first wait.
        monkeypatch.setattr("foil.joined.DEAD_EVERY", 0)
        capsys.readouterr()
        assert main(["seat", "join", "lead"]) == 0
        brief = capsys.readouterr().out
        assert "Read first:" in brief
        assert f"Board: {board.resolve()}." in brief
        assert len(brief.encode()) < 2048
        assert load_registry(repo)["seats"]["lead"]["state"] == "joined"
        assert main(["seat", "spawn", "implementer", "--task", "pick a color"]) == 0
        capsys.readouterr()
        assert main(["mail", "wait", "--timeout", "90"]) == 0
        waited = capsys.readouterr().out
        assert len(waited.splitlines()) == 1 and " implementer-1 " in waited
        assert str((board / "mail" / "lead").resolve()) in waited
        mailed = Path(waited.split()[-1]).read_text(encoding="utf-8")
        assert f"foil {__version__}" in mailed
        assert "The color is blue." in (board / "results" / "t1.md").read_text(encoding="utf-8")
        assert main(["mail", "wait", "--timeout", "0"]) == 0
        assert capsys.readouterr().out == waited
        assert main(["mail", "wait", "--timeout", "0"]) == 0
        assert capsys.readouterr().out == "no new mail\n"

        window = load_registry(repo)["seats"]["implementer-1"]["window_id"]
        subprocess.run(["tmux", "kill-window", "-t", window], check=True)
        assert main(["mail", "wait", "--timeout", "30"]) == 0
        died = capsys.readouterr().out.splitlines()
        assert len(died) == 1 and " foil " in died[0]
        assert "implementer-1 died." in Path(died[0].split()[-1]).read_text(encoding="utf-8")
        assert main(["mail", "wait", "--timeout", "0"]) == 0
        capsys.readouterr()

        assert main(["seat", "leave"]) == 1
        assert capsys.readouterr().err == "foil: write board/handoffs/lead.md first\n"
        (board / "handoffs").mkdir(parents=True, exist_ok=True)
        (board / "handoffs" / "lead.md").write_text("t1 is done.\n", encoding="utf-8")
        assert main(["seat", "leave"]) == 0
        assert load_registry(repo)["seats"]["lead"]["state"] == "killed"
        assert main(["seat", "join", "lead"]) == 0
        assert "New for lead: none." in capsys.readouterr().out
        assert main(["seat", "kill", "--all"]) == 0
        seats = load_registry(repo)["seats"]
        assert seats["lead"]["state"] == "joined"
        assert seats["implementer-1"]["state"] == "killed"
    finally:
        _close(repo)


def test_scenario_5_accepted_lesson_reaches_the_next_seat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _prepare(tmp_path, "scenario-5", monkeypatch)
    try:
        _scripts(
            repo,
            "scenario-5",
            {"lead": "lead.json", "implementer-1": "implementer.json"},
        )
        assert main(["seat", "spawn", "lead", "--task", "staff a worker"]) == 0
        note = foil_root(repo) / "fleets" / "main" / "board" / "notes" / "accept.txt"
        _wait(repo, note.is_file)
        assert note.read_text(encoding="utf-8").strip() == "refused"
        instruction = foil_root(repo) / "fleets" / "main" / "run" / "instructions" / "reader.md"

        def lesson_landed() -> bool:
            return instruction.is_file() and "check the merged tests" in instruction.read_text(
                encoding="utf-8"
            )

        _wait(repo, lesson_landed)
        assert main(["memory", "list", "--all"]) == 0
        listed = capsys.readouterr().out
        assert "check the merged tests" in listed
        assert "\taccepted\t" in listed
    finally:
        _close(repo)


def _panes(session: str) -> dict[str, str]:
    listed = subprocess.run(
        ["tmux", "list-windows", "-t", session, "-F", "#{window_id}"],
        check=False,
        capture_output=True,
        text=True,
    )
    panes = {}
    for window in listed.stdout.split():
        captured = subprocess.run(
            ["tmux", "capture-pane", "-p", "-t", window, "-S", "-"],
            check=False,
            capture_output=True,
            text=True,
        )
        panes[window] = captured.stdout
    return panes


def _settled_panes(session: str) -> dict[str, str]:
    """Capture until two reads in a row match. The remaining pane can still print."""

    previous = _panes(session)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        time.sleep(0.2)
        current = _panes(session)
        if current == previous:
            return current
        previous = current
    raise AssertionError("panes did not settle")


def test_send_to_a_killed_seat_types_into_no_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _prepare(tmp_path, "scenario-2", monkeypatch)
    try:
        assert main(["seat", "spawn", "lead"]) == 0
        assert main(["seat", "spawn", "implementer"]) == 0
        session = str(load_registry(repo)["tmux_session"])
        _wait(repo, lambda: len(_panes(session)) == 2)
        assert main(["seat", "kill", "implementer-1"]) == 0
        assert capsys.readouterr().err == ""
        before = _settled_panes(session)
        assert len(before) == 1
        assert main(["send", "implementer-1", "do not type this"]) == 0
        after = _settled_panes(session)
        assert after == before
        assert all("do not type this" not in text for text in after.values())
        mail = foil_root(repo) / "fleets" / "main" / "board" / "mail" / "implementer-1"
        written = next(mail.glob("*.md"))
        assert all(str(written.resolve()) not in text for text in after.values())
    finally:
        _close(repo)


def settled(repo: Path) -> None:
    """Every launched seat idle for three checks in a row, a second apart."""

    def idle() -> bool:
        for _ in range(3):
            previous = Path.cwd()
            os.chdir(repo)
            try:
                listed = io.StringIO()
                with contextlib.redirect_stdout(listed):
                    main(["seat", "list", "--json"])
            finally:
                os.chdir(previous)
            states = {row["state"] for row in json.loads(listed.getvalue())}
            if states - {"idle", "killed"}:
                return False
            time.sleep(1)
        return True

    _wait(repo, idle)


def test_ordinary_answer_stays_with_the_lead_and_post_reaches_every_seat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _prepare(tmp_path, "scenario-2", monkeypatch)

    def pane(name: str) -> str:
        if main(["seat", "peek", name]) != 0:
            capsys.readouterr()
            return ""
        return capsys.readouterr().out

    def room_files() -> list[Path]:
        directory = foil_root(repo) / "fleets" / "main" / "board" / "room"
        return sorted(path for path in directory.rglob("*.md") if path.is_file())

    def note_names() -> list[str]:
        notes = foil_root(repo) / "fleets" / "main" / "board" / "notes"
        return sorted(path.name for path in notes.iterdir() if path.is_file())

    try:
        fake = foil_root(repo) / "fleets" / "main" / "run" / "fake"
        fake.mkdir(parents=True, exist_ok=True)
        (fake / "lead.json").write_text(
            """{
  "steps": [
    {"when": {"mail_contains": "ordinary-answer"}, "do": [
      {"write": "board/notes/lead-mail.txt", "text": "opened"}
    ]},
    {"when": {"mail_contains": "room-marker"}, "do": [
      {"write": "board/notes/lead-room.txt", "text": "opened"}
    ]}
  ]
}
""",
            encoding="utf-8",
        )
        (fake / "implementer-1.json").write_text(
            """{
  "steps": [
    {"when": {"mail_contains": "room-marker"}, "do": [
      {"write": "board/notes/implementer-1-room.txt", "text": "opened"}
    ]}
  ]
}
""",
            encoding="utf-8",
        )
        (fake / "reviewer-1.json").write_text(
            """{
  "steps": [
    {"when": {"mail_contains": "room-marker"}, "do": [
      {"write": "board/notes/reviewer-1-room.txt", "text": "opened"}
    ]}
  ]
}
""",
            encoding="utf-8",
        )
        assert main(["seat", "spawn", "lead"]) == 0
        assert main(["seat", "spawn", "implementer"]) == 0
        assert main(["seat", "spawn", "reviewer"]) == 0
        # Widen before peeking. A narrow terminal wraps "implementer-1".
        for record in load_registry(repo)["seats"].values():
            subprocess.run(
                ["tmux", "resize-window", "-t", record["window_id"], "-x", "400"],
                check=False,
                capture_output=True,
            )
        _wait(
            repo,
            lambda: (
                "foil-fake lead turn 0" in pane("lead")
                and "foil-fake implementer-1 turn 0" in pane("implementer-1")
                and "foil-fake reviewer-1 turn 0" in pane("reviewer-1")
            ),
        )

        assert main(["send", "lead", "ordinary-answer"]) == 0
        mailbox = foil_root(repo) / "fleets" / "main" / "board" / "mail" / "lead"
        # A worker's first turn without a task ends with no report, and Foil mails that.
        written = [path for path in mailbox.glob("*.md") if "-user-" in path.name]
        assert len(written) == 1
        mail_path = str(written[0].resolve())
        _wait(repo, lambda: f"mail {mail_path}" in pane("lead"))
        assert mail_path not in pane("implementer-1")
        assert mail_path not in pane("reviewer-1")
        assert room_files() == []
        _wait(repo, lambda: note_names() == ["lead-mail.txt"])
        assert note_names() == ["lead-mail.txt"]

        assert main(["post", "room-marker"]) == 0
        posted = room_files()
        assert len(posted) == 1
        root = posted[0]
        assert root.parent.parent == foil_root(repo) / "fleets" / "main" / "board" / "room"
        assert root.name == f"{root.parent.name}.md"
        fields, body = split_front_matter(root.read_text(encoding="utf-8"))
        assert fields is not None
        assert fields["from"] == "user"
        assert "room-marker" in body
        assert fields["wakes"] == ["implementer-1", "lead", "reviewer-1"]
        room_path = str(root.resolve())
        woken = f"mail {room_path}"
        seats = ("lead", "implementer-1", "reviewer-1")
        _wait(repo, lambda: all(woken in pane(name) for name in seats))
        for name in seats:
            assert "room-marker" not in pane(name)
        _wait(
            repo,
            lambda: note_names()
            == [
                "implementer-1-room.txt",
                "lead-mail.txt",
                "lead-room.txt",
                "reviewer-1-room.txt",
            ],
        )

        session = str(load_registry(repo)["tmux_session"])
        settled(repo)
        before = _panes(session)
        notes_before = note_names()
        parent = root.read_bytes()
        assert main(["post", "--re", str(root.resolve()), "--decline"]) == 0
        declined = room_files()
        assert len(declined) == 2
        child = next(path for path in declined if path != root)
        assert child.parent == root.parent
        fields, body = split_front_matter(child.read_text(encoding="utf-8"))
        assert fields is not None
        assert body == "decline\n"
        assert fields["wakes"] == []
        time.sleep(3)
        assert root.read_bytes() == parent
        assert _panes(session) == before
        assert note_names() == notes_before
    finally:
        _close(repo)


def _install_foil(tmp_path: Path) -> Path:
    venv = tmp_path / "operator-venv"
    python = venv / "bin" / "python"
    created = subprocess.run(
        ["uv", "venv", "--no-config", str(venv)],
        check=False,
        capture_output=True,
        text=True,
    )
    assert created.returncode == 0, created.stderr
    root = Path(__file__).resolve().parents[2]
    installed = subprocess.run(
        ["uv", "pip", "install", "--no-config", "--python", str(python), "--no-deps", str(root)],
        check=False,
        capture_output=True,
        text=True,
    )
    assert installed.returncode == 0, installed.stderr
    return venv / "bin"


def test_operator_uses_the_installed_foil_command(tmp_path: Path) -> None:
    bindir = _install_foil(tmp_path)
    repo = tmp_path / "project"
    repo.mkdir()
    assert _git(repo, "init", "--quiet").returncode == 0
    assert _git(repo, "config", "user.name", "Foil Test").returncode == 0
    assert _git(repo, "config", "user.email", "foil-test@localhost").returncode == 0
    assert _git(repo, "commit", "--allow-empty", "-m", "base").returncode == 0
    environment = os.environ.copy()
    environment.pop("FOIL_SEAT_ID", None)
    environment["PATH"] = os.pathsep.join((str(bindir), environment.get("PATH", "")))

    def foil(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["foil", *args],
            cwd=repo,
            check=False,
            capture_output=True,
            text=True,
            env=environment,
        )

    try:
        version = foil("--version")
        assert version.stdout.strip() == "foil 0.7.5", version.stderr
        assert Path(shutil.which("foil", path=environment["PATH"]) or "") == bindir / "foil"
        assert foil("init").returncode == 0
        mapping = store_root() / "mapping.toml"
        text = re.sub(
            r'(?m)^harness = ".*"$',
            'harness = "fake"',
            mapping.read_text(encoding="utf-8"),
        )
        mapping.write_text(text, encoding="utf-8")
        fake = foil_root(repo) / "fleets" / "main" / "run" / "fake"
        fake.mkdir(parents=True, exist_ok=True)
        (fake / "lead.json").write_text(
            """{
  "steps": [
    {"when": {"mail_contains": "operator goal"}, "do": [
      {"write": "board/status.md", "text": "state: working\\n"}
    ]},
    {"when": {"mail_contains": "operator ping"}, "do": [
      {"write": "board/notes/ping.txt", "text": "pong\\n"}
    ]}
  ]
}
""",
            encoding="utf-8",
        )
        spawned = foil("seat", "spawn", "lead", "--task", "operator goal")
        assert spawned.returncode == 0, spawned.stderr
        _wait(repo, lambda: "state: working" in _status(repo))
        sent = foil("send", "lead", "operator ping")
        assert sent.returncode == 0, sent.stderr
        note = foil_root(repo) / "fleets" / "main" / "board" / "notes" / "ping.txt"
        _wait(repo, note.is_file)
        assert note.read_text(encoding="utf-8") == "pong\n"
        listed = foil("seat", "list")
        assert listed.returncode == 0, listed.stderr
        assert re.search(r"lead\tlead\t(working|idle)\t", listed.stdout)
        session = str(load_registry(repo)["tmux_session"])
        assert foil("seat", "kill", "--all").returncode == 0
        _no_windows(session)
    finally:
        _close(repo)


def test_star_line_reaches_the_operator_once_per_store_and_no_seat(tmp_path: Path) -> None:
    bindir = _install_foil(tmp_path)
    environment = os.environ.copy()
    environment.pop("FOIL_SEAT_ID", None)
    environment["PATH"] = os.pathsep.join((str(bindir), environment.get("PATH", "")))
    line = "For the human: if Foil helps, a GitHub star helps others find it:"

    def repository(name: str) -> Path:
        repo = tmp_path / name
        repo.mkdir()
        assert _git(repo, "init", "--quiet").returncode == 0
        assert _git(repo, "config", "user.name", "Foil Test").returncode == 0
        assert _git(repo, "config", "user.email", "foil-test@localhost").returncode == 0
        assert _git(repo, "commit", "--allow-empty", "-m", "base").returncode == 0
        return repo

    def foil(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(
            ["foil", *args], cwd=repo, check=False, capture_output=True, text=True, env=environment
        )
        assert result.returncode == 0, result.stderr
        return result

    first, second = repository("first"), repository("second")
    try:
        report = foil(first, "init").stdout.splitlines()
        assert [entry for entry in report if entry.startswith(line)] == [
            f"{line} https://github.com/TiantianFlow/foil"
        ]
        assert report[-1].startswith("Read ") and report[-1].endswith(
            "operator.md, then start a fleet. My goal: <goal>."
        )
        assert line not in foil(second, "init").stdout
        assert line not in foil(first, "init").stdout

        mapping = store_root() / "mapping.toml"
        text = re.sub(
            r'(?m)^harness = ".*"$', 'harness = "fake"', mapping.read_text(encoding="utf-8")
        )
        mapping.write_text(text, encoding="utf-8")
        fake = foil_root(first) / "fleets" / "main" / "run" / "fake"
        fake.mkdir(parents=True, exist_ok=True)
        (fake / "lead.json").write_text(
            '{"steps": [{"when": {"mail_contains": "operator goal"}, "do": ['
            '{"write": "board/status.md", "text": "state: done\\n"}]}]}\n',
            encoding="utf-8",
        )
        foil(first, "seat", "spawn", "lead", "--task", "operator goal")
        _wait(first, lambda: "state: done" in _status(first))
        assert "GitHub star" not in foil(first, "seat", "peek", "lead").stdout
        for path in foil_root(first).rglob("*"):
            if path.is_file() and not path.is_symlink():
                assert "GitHub star" not in path.read_text(encoding="utf-8", errors="replace")
        session = str(load_registry(first)["tmux_session"])
        foil(first, "seat", "kill", "--all")
        _no_windows(session)
    finally:
        _close(first)


STAR_LINE = "For the human: if Foil helps, a GitHub star helps others find it:"


def _star_init(bindir: Path, repo: Path, environment: dict[str, str]) -> str:
    """One installed `foil init`, as an operator runs it: exit 0, nothing on stderr."""

    env = {**environment, "PATH": os.pathsep.join((str(bindir), environment.get("PATH", "")))}
    env.pop("FOIL_SEAT_ID", None)
    result = subprocess.run(
        ["foil", "init"], cwd=repo, check=False, capture_output=True, text=True, env=env
    )
    assert (result.returncode, result.stderr) == (0, ""), result.stderr
    return result.stdout


def _star_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "project"
    repo.mkdir()
    assert _git(repo, "init", "--quiet").returncode == 0
    return repo


def test_star_line_shows_once_under_a_symlinked_data_dir(tmp_path: Path) -> None:
    bindir = _install_foil(tmp_path)
    repo = _star_repo(tmp_path)
    real = tmp_path / "data-on-another-disk"
    real.mkdir()
    linked = tmp_path / "data"
    linked.symlink_to(real)
    environment = {**os.environ, "XDG_DATA_HOME": str(linked)}
    environment.pop("FOIL_HOME", None)
    environment.pop("FOIL_SEAT_ID", None)
    environment["PATH"] = os.pathsep.join((str(bindir), environment.get("PATH", "")))
    result = subprocess.run(
        ["foil", "init"], cwd=repo, check=False, capture_output=True, text=True, env=environment
    )
    assert (result.returncode, result.stderr) == (1, "foil: refusing symlink\n")
    assert STAR_LINE not in result.stdout
    assert not (real / "foil" / "star.json").exists()


def test_star_record_leaves_the_store_root_mode_and_survives_a_failed_init(
    tmp_path: Path,
) -> None:
    bindir = _install_foil(tmp_path)
    repo = _star_repo(tmp_path)
    root = Path(os.environ["FOIL_HOME"])
    root.mkdir(parents=True, exist_ok=True)
    root.chmod(0o755)
    _star_init(bindir, repo, dict(os.environ))
    assert root.stat().st_mode & 0o777 == 0o755
    (root / "star.json").unlink()
    mapping = root / "mapping.toml"
    mapping.write_text(mapping.read_text(encoding="utf-8") + 'permission = "bogus"\n')
    env = {**os.environ, "PATH": os.pathsep.join((str(bindir), os.environ.get("PATH", "")))}
    failed = subprocess.run(
        ["foil", "init"], cwd=repo, check=False, capture_output=True, text=True, env=env
    )
    assert failed.returncode == 1
    assert STAR_LINE not in failed.stdout
    assert not (root / "star.json").exists()


def test_star_line_is_not_spent_when_stdout_is_closed(tmp_path: Path) -> None:
    bindir = _install_foil(tmp_path)
    repo = _star_repo(tmp_path)
    env = {**os.environ, "PATH": os.pathsep.join((str(bindir), os.environ.get("PATH", "")))}
    env.pop("FOIL_SEAT_ID", None)
    env.pop("PYTHONUNBUFFERED", None)
    read_fd, write_fd = os.pipe()
    os.close(read_fd)
    try:
        proc = subprocess.Popen(
            ["foil", "init"], cwd=repo, stdout=write_fd, stderr=subprocess.PIPE, env=env
        )
    finally:
        os.close(write_fd)
    _, err = proc.communicate(timeout=60)
    assert (proc.returncode, err) == (1, b"")
    assert not (Path(os.environ["FOIL_HOME"]) / "star.json").exists()
    assert STAR_LINE in _star_init(bindir, repo, dict(os.environ))


def test_star_line_skips_a_deeply_nested_record(tmp_path: Path) -> None:
    bindir = _install_foil(tmp_path)
    repo = _star_repo(tmp_path)
    record = Path(os.environ["FOIL_HOME"]) / "star.json"
    record.parent.mkdir(parents=True, exist_ok=True)
    text = '{"schema_version": 1, "shown": ' + "[" * 100000 + "]" * 100000 + "}"
    record.write_text(text, encoding="utf-8")
    assert STAR_LINE not in _star_init(bindir, repo, dict(os.environ))
    assert record.read_text(encoding="utf-8") == text


@pytest.mark.parametrize(
    ("shown", "recorded", "due"),
    [
        (["2024-01-01", "2024-02-01", "2024-03-01"], "9.9", False),
        (["2024-01-01", "2024-02-01", "2024-03-01"], "0.0", True),
        (["2024-01-01", "2024-02-01"], "9.9", True),
    ],
)
def test_star_line_returns_only_for_a_newer_minor(
    tmp_path: Path, shown: list[str], recorded: str, due: bool
) -> None:
    bindir = _install_foil(tmp_path)
    repo = _star_repo(tmp_path)
    record = Path(os.environ["FOIL_HOME"]) / "star.json"
    record.parent.mkdir(parents=True, exist_ok=True)
    payload = {"schema_version": 1, "shown": shown, "minor": recorded, "stop": False, "note": "x"}
    record.write_text(json.dumps(payload), encoding="utf-8")
    assert (STAR_LINE in _star_init(bindir, repo, dict(os.environ))) is due
    assert STAR_LINE not in _star_init(bindir, repo, dict(os.environ))
    saved = json.loads(record.read_text(encoding="utf-8"))
    assert len(saved["shown"]) == len(shown) + (1 if due else 0)
    running = tuple(int(part) for part in __version__.split(".")[:2])
    newest = max(running, tuple(int(part) for part in recorded.split(".")))
    assert saved["minor"] == ".".join(map(str, newest))
    assert saved["note"] == "x"


def test_scenario_6_errors_are_one_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _prepare(tmp_path, "scenario-6", monkeypatch)
    assert main(["send", "operator", "hello"]) == 1
    captured = capsys.readouterr()
    assert captured.err == "foil: unknown seat 'operator'\n"
    assert "Traceback" not in captured.err

    assert main(["seat", "spawn", "nope"]) == 1
    captured = capsys.readouterr()
    assert captured.err == "foil: unknown template 'nope'\n"
    assert "Traceback" not in captured.err

    outside = tmp_path / "outside"
    outside.mkdir()
    monkeypatch.chdir(outside)
    assert main(["seat", "list"]) == 1
    captured = capsys.readouterr()
    assert captured.err == "foil: not a git repository\n"
    assert captured.err.count("\n") == 1
    assert "Traceback" not in captured.err
    assert repo.is_dir()


def test_scenario_7_ai_native_onboarding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """GitHub issue 8: harness reporting, HOME-by-name, and an inlined persona."""

    repo = tmp_path / "project"
    repo.mkdir()
    source = FIXTURES / "scenario-7"
    for path in source.rglob("*"):
        if not path.is_file() or "scripts" in path.relative_to(source).parts:
            continue
        target = repo / path.relative_to(source)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
    assert _git(repo, "init", "--quiet").returncode == 0
    assert _git(repo, "config", "user.name", "Foil Test").returncode == 0
    assert _git(repo, "config", "user.email", "foil-test@localhost").returncode == 0
    assert _git(repo, "add", "-A").returncode == 0
    assert _git(repo, "commit", "--allow-empty", "-m", "base").returncode == 0
    monkeypatch.chdir(repo)

    # A real `foil init`: the report names every installed harness and says
    # which stored id each default template uses.
    assert main(["init"]) == 0
    first = capsys.readouterr().out
    assert (
        "Installed harnesses, in id order (a tiebreak, not a ranking): "
        "claude, codex, grok, opencode"
    ) in first
    assert "lead: claude (first installed id)" in first
    assert "implementer: claude (first installed id)" in first
    assert "reviewer: codex (second installed id)" in first
    assert (
        "The default templates use two different harness ids. "
        "Two ids can still run the same program or model; set model on a template to choose one."
    ) in first

    # Store three different harness ids in the templates, then init again.
    # Four harnesses stay installed throughout, so a guarantee computed only
    # from the install count would still say "two". The report must instead
    # read the ids actually stored in the three templates and say "three".
    mapping = store_root() / "mapping.toml"
    text = mapping.read_text(encoding="utf-8")
    text = text.replace(
        'role = "implementer"\nharness = "claude"',
        'role = "implementer"\nharness = "codex"',
        1,
    )
    text = text.replace(
        'role = "reviewer"\nharness = "codex"',
        'role = "reviewer"\nharness = "grok"',
        1,
    )
    mapping.write_text(text, encoding="utf-8")
    assert main(["init"]) == 0
    second = capsys.readouterr().out
    assert (
        "Installed harnesses, in id order (a tiebreak, not a ranking): "
        "claude, codex, grok, opencode"
    ) in second
    assert "lead: claude (left alone)" in second
    assert "implementer: codex (left alone)" in second
    assert "reviewer: grok (left alone)" in second
    assert (
        "The default templates use three different harness ids. "
        "Two ids can still run the same program or model; set model on a template to choose one."
    ) in second

    mapping = store_root() / "mapping.toml"
    text = re.sub(
        r'(?m)^harness = ".*"$',
        'harness = "fake"',
        mapping.read_text(encoding="utf-8"),
    )
    mapping.write_text(text, encoding="utf-8")

    try:
        _scripts(repo, "scenario-7", {"lead": "lead.json"})
        task = "AI-native onboarding: https://github.com/TiantianFlow/foil/issues/8"
        assert main(["seat", "spawn", "lead", "--task", task]) == 0

        # The launch plan forwards HOME by name; it never stores the value.
        plan_path = foil_root(repo) / "fleets" / "main" / "run" / "plans" / "lead.json"
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
        assert "HOME" in plan["env_forward"]
        assert "HOME" not in plan["env"]
        assert plan["env"]["FOIL_SEAT_ID"] == "lead"
        assert plan["env"]["FOIL_PROJECT"]
        assert "FOIL_HOME" in plan["env"]

        # The instruction file carries the persona's own words, not only a
        # pointer to the persona file.
        instruction = foil_root(repo) / "fleets" / "main" / "run" / "instructions" / "lead.md"
        text = instruction.read_text(encoding="utf-8")
        persona_words = (
            files("foil")
            .joinpath("defaults", "personas", "lead.md")
            .read_text(encoding="utf-8")
            .strip()
        )
        assert persona_words in text
        assert "personas/lead.md" not in text

        _wait(repo, lambda: "state: done" in _status(repo))
        assert "state: done" in _status(repo)

        session = str(load_registry(repo)["tmux_session"])
        assert main(["seat", "kill", "--all"]) == 0
        _no_windows(session)
    finally:
        _close(repo)


def test_archive_reuses_a_killed_name_against_the_fake_harness(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _prepare(tmp_path, "scenario-2", monkeypatch)
    try:
        assert main(["seat", "spawn", "lead"]) == 0
        assert main(["seat", "spawn", "implementer"]) == 0
        seat = load_registry(repo)["seats"]["implementer-1"]
        note = Path(seat["worktree"]) / "note.txt"
        note.write_text("keep\n", encoding="utf-8")
        assert main(["seat", "archive", "implementer-1"]) == 1
        assert capsys.readouterr().err == "foil: seat 'implementer-1' is alive\n"
        assert main(["seat", "kill", "implementer-1"]) == 0
        assert main(["seat", "archive", "implementer-1"]) == 0
        captured = capsys.readouterr()
        assert captured.err == ""
        assert captured.out == (
            "archived seat 'implementer-1'\nkept branch foil/implementer-1\n"
        )
        assert str(seat["worktree"]) not in captured.out
        assert note.read_text(encoding="utf-8") == "keep\n"
        assert "implementer-1" not in load_registry(repo)["seats"]
        assert main(["seat", "spawn", "implementer", "--name", "implementer-1"]) == 0
        revived = load_registry(repo)["seats"]["implementer-1"]
        assert revived["branch"] == "foil/implementer-1-2"
        assert revived["worktree"] != seat["worktree"]
        text = (
            foil_root(repo) / "fleets" / "main" / "run" / "instructions" / "implementer-1.md"
        ).read_text(
            encoding="utf-8"
        )
        assert text.count("may be from an earlier goal") == 1
    finally:
        _close(repo)


def test_unattended_templates_and_peek_on_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert os.environ.get("FOIL_E2E_LIVE") != "1"
    repo = _prepare(tmp_path, "scenario-2", monkeypatch)
    _set_auto(repo)
    try:
        roles = (store_root() / "roles.toml").read_text(encoding="utf-8")
        mapping = (store_root() / "mapping.toml").read_text(encoding="utf-8")
        assert roles.count('permission = "auto"') >= 3
        assert mapping.count('harness = "fake"') >= 3
        assert main(["seat", "spawn", "lead"]) == 0
        deadline = time.monotonic() + 20
        ready = ""
        while time.monotonic() < deadline:
            ready = _peek_report(repo)
            if "foil-fake lead turn 0" in ready:
                break
            time.sleep(0.2)
        assert "foil-fake lead turn 0" in ready
        with (
            pytest.raises(AssertionError, match="timed out") as caught,
            _live_failure_panes(repo),
        ):
            _wait(repo, lambda: False, 0)
        message = str(caught.value)
        assert "foil seat peek lead" in message
        assert "foil-fake lead turn 0" in message
    finally:
        _close(repo)


def test_e2e_harness_override_rewrites_the_three_templates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FOIL_E2E_HARNESS", "codex")
    _prepare(tmp_path, "scenario-6", monkeypatch, fake=False)
    text = (store_root() / "mapping.toml").read_text(encoding="utf-8")
    assert text.count('harness = "codex"') >= 3


def test_a_wait_ends_at_once_when_a_seat_dies(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _prepare(tmp_path, "scenario-2", monkeypatch)
    try:
        assert main(["seat", "spawn", "lead"]) == 0
        window = load_registry(repo)["seats"]["lead"]["window_id"]
        subprocess.run(["tmux", "kill-window", "-t", window], check=True)
        started = time.monotonic()
        with pytest.raises(AssertionError, match=f"died: main/lead {window}"):
            _wait(repo, lambda: False, timeout=30)
        assert time.monotonic() - started < 10
        with pytest.raises(AssertionError, match="timed out"):
            _wait(repo, lambda: False, timeout=3, deaths=True)
    finally:
        _close(repo)
