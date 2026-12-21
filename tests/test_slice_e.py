"""Slice E: kill, resume, peek, and instruction files."""

from __future__ import annotations

import contextlib
import json
import subprocess
from pathlib import Path

import pytest

from foil import __version__
from foil.cli import main
from foil.lifecycle import _git
from foil.project import foil_root
from foil.store import load_registry
from foil.tmux import ProbeResult, ProbeState, TmuxController, TmuxTarget
from tests.sections import with_sections
from tests.test_spawn import _commit, _launch, _repo


def _has_lesson(text: str, lesson_id: str, body: str) -> bool:
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        stripped = line.lstrip(" ")
        if stripped.startswith("lessons-json-"):
            payload = json.loads(stripped.split(":", 1)[1])
            return [lesson_id, body] in payload["lessons"]
    return False


def _alive(monkeypatch: pytest.MonkeyPatch, windows: set[str]) -> None:
    def matches_window(
        self: TmuxController,
        fleet_id: str,
        seat_id: str,
        session_name: str,
        window_id: str,
    ) -> bool:
        del self, fleet_id, seat_id, session_name
        return window_id in windows

    monkeypatch.setattr("foil.lifecycle.TmuxController.matches_window", matches_window)


def _stop(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    stopped: list[str] = []
    # These tests stub the stop and do not create a window. Kill now asks
    # whether the seat is alive first, and a spawned seat counts as alive.

    def matches_window(
        self: TmuxController,
        fleet_id: str,
        seat_id: str,
        session_name: str,
        window_id: str,
    ) -> bool:
        del self, fleet_id, seat_id, session_name, window_id
        return True

    monkeypatch.setattr("foil.lifecycle.TmuxController.matches_window", matches_window)

    def stop(self: TmuxController, fleet_id: str, seat_id: str, target: TmuxTarget) -> bool:
        del self, fleet_id, seat_id
        stopped.append(target.window_id or "")
        return True

    monkeypatch.setattr("foil.lifecycle.TmuxController.remove_verified", stop)
    return stopped


def _pane(
    monkeypatch: pytest.MonkeyPatch, present: set[str] | None = None
) -> tuple[list[tuple[str, int]], set[str]]:
    seen: list[tuple[str, int]] = []
    windows = set() if present is None else present

    def capture(self: TmuxController, window_id: str, lines: int) -> str:
        del self
        seen.append((window_id, lines))
        return "pane-text\n"

    def probe(self: TmuxController, fleet_id: str, seat_id: str, target: TmuxTarget) -> ProbeResult:
        del self, fleet_id, seat_id
        if present is None or target.window_id in windows:
            return ProbeResult(ProbeState.ALIVE, True, target)
        return ProbeResult(ProbeState.DEAD, False)

    monkeypatch.setattr("foil.lifecycle.TmuxController.capture_pane", capture)
    monkeypatch.setattr("foil.lifecycle.TmuxController.probe", probe)
    return seen, windows


def _lesson(capsys: pytest.CaptureFixture[str], text: str) -> str:
    assert main(["memory", "add", text]) == 0
    lesson_id = capsys.readouterr().out.strip().splitlines()[-1]
    assert main(["memory", "accept", lesson_id]) == 0
    capsys.readouterr()
    return lesson_id


def test_spawn_instruction_lists_commands_templates_and_lessons(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    first = _lesson(capsys, "prefer small diffs")
    assert main(["memory", "add", "still proposed"]) == 0
    proposed = capsys.readouterr().out.strip()
    assert main(["seat", "spawn", "lead"]) == 0
    text = with_sections(foil_root(repo) / "fleets" / "main" / "run" / "instructions" / "lead.md")
    board = foil_root(repo) / "fleets" / "main" / "board"
    assert f"Written by foil {__version__}." in text
    assert "You are seat `lead`. Lead is `lead`." in text
    assert f"Board: `{board.resolve()}`." in text
    assert "FOIL_SEAT_ID" in text
    assert "foil seat spawn TEMPLATE" in text
    assert "foil mail read PATH [--json]" in text
    assert "foil mail list [--json]" in text
    assert "foil board read PATH [--json]" in text
    assert "foil board list PATTERN [--json]" in text
    assert "foil board list --open --mine [--json]" in text
    assert "foil memory accept ID" in text
    assert "foil roster list [--json]" in text
    assert "foil roster show ROLE [--json]" in text
    assert "foil roster add ROLE [--from FILE]" not in text
    assert "foil roster update ROLE FIELD=VALUE" in text
    assert "foil roster remove ROLE" not in text
    assert "There is no roster command." not in text
    assert "There is no ack command." in text
    assert "from path" in text
    assert "status/v1" in text and "task/v1" in text and "result/v1" in text
    assert "bootstrap.json" not in text
    assert "ack-message" not in text
    assert "one worktree per fleet" not in text
    assert _has_lesson(text, first, "prefer small diffs")
    assert proposed not in text
    assert "Templates:" in text
    assert "- implementer: harness claude, worktree yes" in text
    assert "- reviewer: harness codex, worktree no" in text
    assert "You oversee the fleet:" in text
    assert "Run `foil mail list` and read your mail before you act." in text
    assert "foil seat archive NAME" in text
    assert text.count("may be from an earlier goal") == 1
    assert "none yet" not in text

    second = _lesson(capsys, "re-read the diff")
    assert second not in (
        foil_root(repo) / "fleets" / "main" / "run" / "instructions" / "lead.md"
    ).read_text(encoding="utf-8")


def test_worker_instruction_and_resume_refreshes_lessons(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _commit(repo)
    calls = _launch(monkeypatch)
    _alive(monkeypatch, set())
    first = _lesson(capsys, "prefer small diffs")
    assert main(["seat", "spawn", "lead"]) == 0
    monkeypatch.setenv("FOIL_SEAT_ID", "lead")
    assert main(["seat", "spawn", "implementer"]) == 0
    monkeypatch.delenv("FOIL_SEAT_ID")
    text = (
        foil_root(repo) / "fleets" / "main" / "run" / "instructions" / "implementer-1.md"
    ).read_text(encoding="utf-8")
    assert "Worktree: your own, on branch `foil/" in text
    assert "Templates:" not in text
    assert "foil seat kill NAME" not in text
    assert "foil seat archive" not in text
    assert "earlier goal" not in text
    assert "foil mail read PATH [--json]" in text
    assert "foil mail list [--json]" in text
    assert "foil board read PATH [--json]" in text
    assert "foil board list PATTERN [--json]" in text
    assert "foil board list --open --mine [--json]" in text
    assert "foil memory accept ID" not in text
    assert "foil roster" not in text
    assert _has_lesson(text, first, "prefer small diffs")
    second = _lesson(capsys, "re-read the diff")
    assert main(["seat", "resume", "implementer-1"]) == 0
    refreshed = (
        foil_root(repo) / "fleets" / "main" / "run" / "instructions" / "implementer-1.md"
    ).read_text(encoding="utf-8")
    assert _has_lesson(refreshed, second, "re-read the diff")
    plan = json.loads(Path(calls[-1]["runner_argv"][-1]).read_text(encoding="utf-8"))
    seat = load_registry(repo)["seats"]["implementer-1"]
    assert plan["cwd"] == seat["worktree"]
    assert plan["env"]["FOIL_SEAT_ID"] == "implementer-1"
    assert plan["env"]["FOIL_PROJECT"]
    assert "FOIL_HOME" in plan["env"]
    assert plan["restarted"] is True
    assert "--resume" in plan["turn"]
    assert plan["session_id"] == seat["session_id"]
    assert "You were restarted." in refreshed


def _turn_ended(repo: Path, seat: str, session: str = "") -> None:
    from foil.runner import load_record, save_record

    board = foil_root(repo) / "fleets" / "main" / "board"
    record = load_record(board, seat)
    record["last_exit"] = 0
    record["started"] = True
    if session:
        record["session_id"] = session
    save_record(board, seat, record)


def _plan_of(repo: Path, seat: str) -> dict:
    path = foil_root(repo) / "fleets" / "main" / "run" / "plans" / f"{seat}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def test_resume_continues_a_session_only_after_a_turn_ended(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """F9: turn on the recorded session once it started, otherwise start a fresh one."""

    repo = _repo(tmp_path, monkeypatch)
    _commit(repo)
    calls = _launch(monkeypatch)
    _alive(monkeypatch, set())
    from tests.test_spawn import _add_role

    _add_role(repo, "codex-role", "codex", worktree=True)
    _add_role(repo, "fresh", "grok")
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["seat", "spawn", "codex-role", "--name", "coder"]) == 0
    assert main(["seat", "spawn", "fresh", "--name", "reader"]) == 0
    reader_id = load_registry(repo)["seats"]["reader"]["session_id"]
    assert reader_id
    _turn_ended(repo, "coder", "thread-7")
    assert main(["seat", "resume"]) == 0
    assert capsys.readouterr().err == ""

    coder = _plan_of(repo, "coder")
    reader = _plan_of(repo, "reader")
    assert coder["first"] == "turn"
    assert coder["session_id"] == "thread-7"
    assert load_registry(repo)["seats"]["coder"]["session_id"] == "thread-7"
    assert coder["turn"][:2] == ["codex", "exec"]
    assert "{session_id}" in coder["turn"]
    assert reader["first"] == "start"
    assert reader["start"][0] == "grok"
    assert reader["session_id"] not in ("", reader_id)
    assert "--always-approve" in reader["start"]
    reader_text = (
        foil_root(repo) / "fleets" / "main" / "run" / "instructions" / "reader.md"
    ).read_text(encoding="utf-8")
    assert "You were restarted." in reader_text
    assert "Read only undelivered mail with `foil mail list --new`" in reader_text
    assert "`foil mail read` on each path it lists" in reader_text
    lead_worktree = load_registry(repo)["seats"]["lead"]["worktree"]
    assert Path(reader["cwd"]) == Path(lead_worktree).resolve()
    assert len(calls) == 6
    assert Path(coder["cwd"]) == Path(load_registry(repo)["seats"]["coder"]["worktree"])


def test_resume_of_an_output_preset_with_no_turn_starts_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    _alive(monkeypatch, set())
    from tests.test_spawn import _add_role, _set_entries

    _set_entries(repo, "lead", [("codex", "")])
    _add_role(repo, "plain", "opencode")
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["seat", "spawn", "plain", "--name", "clerk"]) == 0
    assert main(["seat", "resume"]) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    assert "Traceback" not in captured.out
    for name in ("lead", "clerk"):
        plan = _plan_of(repo, name)
        text = (
            foil_root(repo) / "fleets" / "main" / "run" / "instructions" / f"{name}.md"
        ).read_text(encoding="utf-8")
        assert plan["first"] == "start"
        assert plan["session_id"] == ""
        assert "{session_id}" not in plan["start"]
        assert "You were restarted." in text


def test_alive_resume_does_not_relaunch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    calls = _launch(monkeypatch)
    assert main(["seat", "spawn", "lead"]) == 0
    window = load_registry(repo)["seats"]["lead"]["window_id"]
    _alive(monkeypatch, {window})
    before = (foil_root(repo) / "fleets" / "main" / "run" / "instructions" / "lead.md").read_text(
        encoding="utf-8"
    )
    assert main(["seat", "resume", "lead"]) == 0
    captured = capsys.readouterr()
    assert captured.out.endswith("foil: seat 'lead' is idle\n")
    assert captured.err == ""
    assert len(calls) == 1
    after = (foil_root(repo) / "fleets" / "main" / "run" / "instructions" / "lead.md").read_text(
        encoding="utf-8"
    )
    assert after == before


def test_kill_keeps_worktree_and_blocks_resume(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _commit(repo)
    _launch(monkeypatch)
    stopped = _stop(monkeypatch)
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["seat", "spawn", "implementer"]) == 0
    seat = load_registry(repo)["seats"]["implementer-1"]
    note = Path(seat["worktree"]) / "note.txt"
    note.write_text("keep\n", encoding="utf-8")
    assert main(["seat", "kill", "implementer-1"]) == 0
    assert stopped == [seat["window_id"]]
    assert note.read_text(encoding="utf-8") == "keep\n"
    branch = ["show-ref", "--verify", "--quiet", "refs/heads/foil/implementer-1"]
    assert _git(repo, branch).returncode == 0
    assert Path(seat["worktree"]).is_dir()
    assert load_registry(repo)["seats"]["implementer-1"]["state"] == "killed"
    assert main(["seat", "spawn", "implementer", "--name", "implementer-1"]) == 1
    assert capsys.readouterr().err == "foil: seat 'implementer-1' already exists\n"
    assert main(["seat", "resume", "implementer-1"]) == 1
    assert capsys.readouterr().err == "foil: seat 'implementer-1' is killed\n"
    status = subprocess.run(
        ["git", "-C", str(repo), "status", "--porcelain"],
        check=True,
        capture_output=True,
        text=True,
    )
    assert status.stdout == ""


def test_kill_authority_and_kill_all(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    _stop(monkeypatch)
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["seat", "spawn", "reviewer", "--name", "helper"]) == 0
    monkeypatch.setenv("FOIL_SEAT_ID", "helper")
    assert main(["seat", "kill", "lead"]) == 1
    assert capsys.readouterr().err == "foil: not allowed\n"
    assert main(["seat", "resume", "lead"]) == 1
    assert capsys.readouterr().err == "foil: not allowed\n"
    monkeypatch.setenv("FOIL_SEAT_ID", "lead")
    assert main(["seat", "kill", "lead"]) == 1
    assert capsys.readouterr().err == "foil: cannot kill the lead\n"
    assert main(["seat", "kill", "--all"]) == 1
    assert capsys.readouterr().err == "foil: not allowed\n"
    assert main(["seat", "kill", "helper"]) == 0
    assert load_registry(repo)["seats"]["helper"]["state"] == "killed"
    assert load_registry(repo)["seats"]["lead"]["state"] != "killed"
    monkeypatch.delenv("FOIL_SEAT_ID")
    assert main(["seat", "kill", "--all"]) == 0
    seats = load_registry(repo)["seats"]
    assert seats["lead"]["state"] == "killed"
    assert seats["helper"]["state"] == "killed"
    assert main(["seat", "kill", "missing"]) == 1
    assert capsys.readouterr().err == "foil: unknown seat 'missing'\n"


def test_respawned_lead_is_pointed_at_the_new_task_mail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    _stop(monkeypatch)
    mailbox = foil_root(repo) / "fleets" / "main" / "board" / "mail" / "lead"
    instruction = foil_root(repo) / "fleets" / "main" / "run" / "instructions" / "lead.md"
    assert main(["seat", "spawn", "lead", "--task", "first goal"]) == 0
    assert main(["seat", "kill", "--all"]) == 0
    assert main(["seat", "spawn", "lead", "--task", "second goal"]) == 0
    assert load_registry(repo)["seats"]["lead"]["state"] != "killed"
    mails = sorted(mailbox.glob("*.md"))
    assert len(mails) == 2
    bodies = {path.read_text(encoding="utf-8").rstrip(): path for path in mails}
    old = next(path for body, path in bodies.items() if body.endswith("first goal"))
    new = next(path for body, path in bodies.items() if body.endswith("second goal"))
    text = instruction.read_text(encoding="utf-8")
    assert f"Your task is `{new.resolve()}`. Read it first" in text
    assert str(old.resolve()) not in text
    assert "may be from an earlier goal" in text
    assert "Run `foil mail list` and read your mail before you act." not in text


def test_list_and_peek_report_owned_facts_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _commit(repo)
    _launch(monkeypatch)
    _stop(monkeypatch)
    seen, windows = _pane(monkeypatch, present=set())
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["seat", "spawn", "implementer"]) == 0
    lead = load_registry(repo)["seats"]["lead"]["window_id"]
    windows.add(lead)
    worker = load_registry(repo)["seats"]["implementer-1"]
    _alive(monkeypatch, {lead})
    assert main(["seat", "list"]) == 0
    listed = capsys.readouterr().out
    lead_row = load_registry(repo)["seats"]["lead"]
    assert (
        f"lead\tlead\tidle\t{lead_row['worktree']}\t{lead_row['harness']}\t"
        f"{lead_row['session_id']}\t0\t" in listed
    )
    assert (
        f"implementer-1\timplementer\tdead\t{worker['worktree']}\t{worker['harness']}\t"
        f"{worker['session_id']}\t0\t" in listed
    )
    assert "busy" not in listed and "window" not in listed
    assert main(["seat", "list", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    fields = {
        "description",
        "effort",
        "fallback",
        "harness",
        "last_exit",
        "model",
        "name",
        "session_id",
        "state",
        "template",
        "turn_started",
        "turns",
        "worktree",
    }
    assert [set(row) for row in rows] == [fields, fields]
    assert main(["seat", "peek", "lead"]) == 0
    assert capsys.readouterr().out == "pane-text\n"
    assert seen == [(lead, 40)]
    assert main(["seat", "peek", "lead", "--lines", "7"]) == 0
    assert seen[-1] == (lead, 7)
    assert main(["seat", "peek", "implementer-1"]) == 1
    assert capsys.readouterr().err == "foil: seat 'implementer-1' is dead\n"
    assert main(["seat", "kill", "lead"]) == 0
    assert main(["seat", "peek", "lead"]) == 1
    assert capsys.readouterr().err == "foil: seat 'lead' is killed\n"
    assert main(["seat", "peek", "lead", "--lines", "0"]) == 1
    assert capsys.readouterr().err == "foil: invalid lines\n"


def test_resume_keeps_the_recorded_harness_after_the_template_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    from tests.test_spawn import _add_role, _set_entries

    _add_role(repo, "worker", "claude", model="sonnet")
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["seat", "spawn", "worker", "--name", "worker"]) == 0
    launched = load_registry(repo)["seats"]["worker"]
    previous = launched["session_id"]
    window = launched["window_id"]
    assert previous
    assert launched["harness"] == "claude"
    assert launched["model"] == "sonnet"
    _set_entries(repo, "worker", [("grok", "other"), ("codex", "gpt-5.5")])
    _alive(monkeypatch, {window})
    capsys.readouterr()
    assert main(["seat", "list"]) == 0
    listed = capsys.readouterr().out
    worktree = load_registry(repo)["seats"]["lead"]["worktree"]
    assert f"worker\tworker\tidle\t\tclaude/sonnet\t{previous}\t" in listed
    assert worktree
    assert "grok" not in listed
    _alive(monkeypatch, set())
    assert main(["seat", "resume", "worker"]) == 0
    assert capsys.readouterr().err == ""
    seat = load_registry(repo)["seats"]["worker"]
    plan = json.loads(
        (foil_root(repo) / "fleets" / "main" / "run" / "plans" / "worker.json").read_text(
            encoding="utf-8"
        )
    )
    assert seat["harness"] == "claude"
    assert seat["model"] == "sonnet"
    # No turn on the first session ended, so it may be half made: start a fresh one.
    assert seat["session_id"] != previous
    assert plan["session_id"] == seat["session_id"]
    assert plan["start"][0] == "claude"
    assert plan["first"] == "start"
    assert "{session_id}" in plan["start"] and "{session_id}" in plan["turn"]
    assert "--resume" in plan["turn"]
    assert "grok" not in plan["start"] + plan["turn"]


def test_resume_names_a_broken_seat_and_continues(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _commit(repo)
    _launch(monkeypatch)
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["seat", "spawn", "implementer"]) == 0
    assert main(["seat", "spawn", "reviewer"]) == 0
    dead = {record["window_id"] for record in load_registry(repo)["seats"].values()}

    def matches_window(
        self: TmuxController,
        fleet_id: str,
        seat_id: str,
        session_name: str,
        window_id: str,
    ) -> bool:
        del self, fleet_id, seat_id, session_name
        return window_id not in dead

    monkeypatch.setattr("foil.lifecycle.TmuxController.matches_window", matches_window)
    from tests.test_spawn import _set_persona

    _set_persona(repo, "implementer", "personas/missing.md")
    capsys.readouterr()
    assert main(["seat", "resume"]) == 1
    captured = capsys.readouterr()
    assert main(["seat", "list", "--json"]) == 0
    rows = {row["name"]: row["state"] for row in json.loads(capsys.readouterr().out)}
    assert rows == {"implementer-1": "dead", "lead": "idle", "reviewer-1": "idle"}
    assert captured.out == ""
    assert captured.err == (
        "foil: seat 'implementer-1' not resumed: persona file not found: personas/missing.md\n"
    )
    assert main(["seat", "resume", "implementer-1"]) == 1
    assert capsys.readouterr().err == "foil: persona file not found: personas/missing.md\n"


def test_renew_refuses_a_seat_killed_during_the_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F44: renew re-checks killed under the registry lock."""
    import foil.lifecycle as life
    from foil.errors import FoilError
    from foil.lifecycle import renew_seat

    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["seat", "spawn", "reviewer", "--name", "worker"]) == 0
    board = foil_root(repo) / "fleets" / "main" / "board"
    (board / "handoffs").mkdir(parents=True, exist_ok=True)
    (board / "handoffs" / "worker.md").write_text("done so far\n", encoding="utf-8")
    before = load_registry(repo)["seats"]["worker"]["session_id"]
    original = life.update_registry

    def race(root, mutate):
        def killing(fresh):
            fresh["seats"]["worker"]["state"] = "killed"
            mutate(fresh)

        return original(root, killing)

    monkeypatch.setattr(life, "update_registry", race)
    try:
        renew_seat(repo, "worker")
        raise AssertionError("renew should refuse")
    except FoilError as exc:
        assert "killed" in str(exc)
    assert load_registry(repo)["seats"]["worker"]["session_id"] == before


def test_two_renews_take_distinct_harness_entries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F3/F44: each renew consumes one rotation step under the registry lock."""
    from tests.test_spawn import _add_role, _set_entries

    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    _add_role(repo, "worker", "claude")
    _set_entries(repo, "worker", [("claude", "a"), ("claude", "b"), ("claude", "c")])
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["seat", "spawn", "worker", "--name", "w1"]) == 0
    assert main(["seat", "spawn", "worker", "--name", "w2"]) == 0
    board = foil_root(repo) / "fleets" / "main" / "board"
    (board / "handoffs").mkdir(parents=True, exist_ok=True)
    (board / "handoffs" / "w1.md").write_text("one\n", encoding="utf-8")
    (board / "handoffs" / "w2.md").write_text("two\n", encoding="utf-8")
    assert main(["seat", "renew", "w1"]) == 0
    assert main(["seat", "renew", "w2"]) == 0
    seats = load_registry(repo)["seats"]
    assert seats["w1"]["model"] != seats["w2"]["model"]
    assert {seats["w1"]["model"], seats["w2"]["model"]} <= {"a", "b", "c"}


def test_resume_after_a_partial_renew_starts_the_new_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F44/F9: a crash after renew's registry write cannot resume the old session."""
    import foil.lifecycle as life
    from foil.lifecycle import renew_seat
    from foil.runner import empty_record, load_record, save_record
    from tests.test_spawn import _add_role, _set_entries

    repo = _repo(tmp_path, monkeypatch)
    calls = _launch(monkeypatch)
    _add_role(repo, "worker", "claude")
    _set_entries(repo, "worker", [("claude", "old"), ("grok", "new")])
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["seat", "spawn", "worker", "--name", "worker"]) == 0
    board = foil_root(repo) / "fleets" / "main" / "board"
    (board / "handoffs").mkdir(parents=True, exist_ok=True)
    (board / "handoffs" / "worker.md").write_text("hand off\n", encoding="utf-8")
    before = dict(load_registry(repo)["seats"]["worker"])
    old = empty_record()
    old["session_id"] = before["session_id"]
    old["started"] = True
    old["last_exit"] = 0
    save_record(board, "worker", old)

    real_write = life._write_instruction

    def crash(*args: object, **kwargs: object) -> None:
        monkeypatch.setattr(life, "_write_instruction", real_write)
        raise RuntimeError("crash after turns reset")

    # Alive or dead renew both reset turns before plan/instruction; crash either path.
    monkeypatch.setattr(life, "_write_instruction", crash)
    with contextlib.suppress(RuntimeError):
        renew_seat(repo, "worker")
    seat = load_registry(repo)["seats"]["worker"]
    turns = load_record(board, "worker")
    assert (seat["harness"], seat["model"]) == ("grok", "new")
    assert seat["session_id"] and seat["session_id"] != before["session_id"]
    assert turns["session_id"] == seat["session_id"] and turns["started"] is False

    _alive(monkeypatch, set())
    calls.clear()
    assert main(["seat", "resume", "worker"]) == 0
    plan = _plan_of(repo, "worker")
    assert plan["first"] == "start"
    assert plan["session_id"] == load_registry(repo)["seats"]["worker"]["session_id"]
    assert plan["start"][0] == "grok"


def test_resume_after_a_partial_output_renew_starts_fresh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F44/F9: an output renew cannot resume the old learned session on the new harness."""
    import foil.lifecycle as life
    from foil.lifecycle import renew_seat
    from foil.runner import empty_record, load_record, save_record
    from tests.test_spawn import _add_role, _set_entries

    repo = _repo(tmp_path, monkeypatch)
    calls = _launch(monkeypatch)
    _add_role(repo, "worker", "claude")
    _set_entries(repo, "worker", [("claude", "old"), ("codex", "new")])
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["seat", "spawn", "worker", "--name", "worker"]) == 0
    board = foil_root(repo) / "fleets" / "main" / "board"
    (board / "handoffs").mkdir(parents=True, exist_ok=True)
    (board / "handoffs" / "worker.md").write_text("hand off\n", encoding="utf-8")
    old = empty_record()
    old["session_id"] = "thread-before"
    old["started"] = True
    old["last_exit"] = 0
    save_record(board, "worker", old)

    real_write = life._write_instruction

    def crash(*args: object, **kwargs: object) -> None:
        monkeypatch.setattr(life, "_write_instruction", real_write)
        raise RuntimeError("crash after turns reset")

    monkeypatch.setattr(life, "_write_instruction", crash)
    with contextlib.suppress(RuntimeError):
        renew_seat(repo, "worker")
    seat = load_registry(repo)["seats"]["worker"]
    assert (seat["harness"], seat["model"]) == ("codex", "new")
    assert seat["session_id"] == ""
    # Simulate an alive runner clobbering the reset turns file after renew.
    save_record(board, "worker", old)
    assert (foil_root(repo) / "fleets" / "main" / "run" / "turns" / "worker.fresh").is_file()

    _alive(monkeypatch, set())
    calls.clear()
    assert main(["seat", "resume", "worker"]) == 0
    plan = _plan_of(repo, "worker")
    assert plan["first"] == "start"
    assert plan["session_id"] == ""
    assert plan["start"][0] == "codex"
    assert load_record(board, "worker")["session_id"] == ""
    assert not (foil_root(repo) / "fleets" / "main" / "run" / "turns" / "worker.fresh").exists()


def test_spawn_after_archive_does_not_inherit_a_stale_renew_mark(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F44: kill/archive/spawn drop .fresh so a reused name can resume a real session."""
    import foil.lifecycle as life
    from foil.lifecycle import renew_seat
    from foil.runner import empty_record, load_record, save_record
    from tests.test_spawn import _add_role, _set_entries

    repo = _repo(tmp_path, monkeypatch)
    calls = _launch(monkeypatch)
    _add_role(repo, "worker", "claude")
    _set_entries(repo, "worker", [("claude", "old"), ("codex", "new")])
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["seat", "spawn", "worker", "--name", "worker"]) == 0
    board = foil_root(repo) / "fleets" / "main" / "board"
    (board / "handoffs").mkdir(parents=True, exist_ok=True)
    (board / "handoffs" / "worker.md").write_text("hand off\n", encoding="utf-8")

    real_write = life._write_instruction

    def crash(*args: object, **kwargs: object) -> None:
        monkeypatch.setattr(life, "_write_instruction", real_write)
        raise RuntimeError("crash after turns reset")

    monkeypatch.setattr(life, "_write_instruction", crash)
    with contextlib.suppress(RuntimeError):
        renew_seat(repo, "worker")
    assert (foil_root(repo) / "fleets" / "main" / "run" / "turns" / "worker.fresh").is_file()
    _alive(monkeypatch, set())
    assert main(["seat", "kill", "worker"]) == 0
    assert not (foil_root(repo) / "fleets" / "main" / "run" / "turns" / "worker.fresh").exists()
    assert main(["seat", "archive", "worker"]) == 0
    calls.clear()
    assert main(["seat", "spawn", "worker", "--name", "worker"]) == 0
    seat = load_registry(repo)["seats"]["worker"]
    started = empty_record()
    started["session_id"] = seat["session_id"]
    started["started"] = True
    started["last_exit"] = 0
    save_record(board, "worker", started)
    _alive(monkeypatch, set())
    calls.clear()
    assert main(["seat", "resume", "worker"]) == 0
    plan = _plan_of(repo, "worker")
    assert plan["first"] == "turn"
    assert plan["session_id"] == seat["session_id"]
    assert load_record(board, "worker")["session_id"] == seat["session_id"]
