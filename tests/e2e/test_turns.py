"""Scenarios 8-16: the turn loop with real Foil, tmux, and git. Only the agent is foil-fake."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

from foil.board_ops import split_front_matter
from foil.cli import main
from foil.events import event_id
from foil.master import load_record as load_master
from foil.project import foil_root, store_root
from foil.runner import RESTARTED, load_record
from foil.store import load_registry
from tests.e2e.test_scenarios import _close, _git, _prepare, _scripts, _wait
from tests.harness.sessions import location
from tests.harness.streams import ASSISTANT

pytestmark = pytest.mark.e2e


def _fleet(repo: Path, fleet: str = "main") -> Path:
    return foil_root(repo) / "fleets" / fleet


def _board(repo: Path, fleet: str = "main") -> Path:
    return (_fleet(repo, fleet) / "board").resolve()


def _script(repo: Path, seat: str, script: dict, fleet: str = "main") -> None:
    fake = _fleet(repo, fleet) / "run" / "fake"
    fake.mkdir(parents=True, exist_ok=True)
    (fake / f"{seat}.json").write_text(json.dumps(script), encoding="utf-8")


def _turns(repo: Path, seat: str, fleet: str = "main") -> list[dict]:
    directory = _fleet(repo, fleet) / "run" / "fake" / f"{seat}.turns"
    if not directory.is_dir():
        return []
    return [json.loads(path.read_text()) for path in sorted(directory.glob("*.json"))]


def _completed(repo: Path, seat: str, count: int) -> bool:
    turns = _turns(repo, seat)
    if len(turns) != count or "end" not in turns[-1]:
        return False
    record = load_record(_board(repo), seat)
    return record["turn_started"] is None and record["last_exit"] == 0


def _transcript(seat: str) -> dict:
    result = subprocess.run(
        ["foil-bridge", "transcript", seat, "--level", "all", "--json"],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def _messages(transcript: dict, role: str) -> list[str]:
    return [item["text"] for item in transcript["events"]
            if item["kind"] == "message" and item["role"] == role]


def _out(capsys: pytest.CaptureFixture[str], *argv: str) -> str:
    capsys.readouterr()
    assert main(list(argv)) == 0, capsys.readouterr().err
    return capsys.readouterr().out


def _rows(capsys: pytest.CaptureFixture[str]) -> dict[str, dict]:
    return {row["name"]: row for row in json.loads(_out(capsys, "seat", "list", "--json"))}


def _settled(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """No launched seat working for three checks in a row, a second apart."""

    def quiet() -> bool:
        for _ in range(3):
            if any(row["state"] == "working" for row in _rows(capsys).values()):
                return False
            time.sleep(1)
        return True

    _wait(repo, quiet)


def _mails(repo: Path, mailbox: str, needle: str) -> list[Path]:
    directory = _board(repo) / "mail" / mailbox
    if not directory.is_dir():
        return []
    return [path for path in sorted(directory.glob("*.md")) if needle in path.read_text()]


def _short_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("foil.lifecycle.RETRY", (0.2, 0.2, 0.2))


def _turn_timeout(role: str, seconds: int) -> None:
    roles = store_root() / "roles.toml"
    text = roles.read_text(encoding="utf-8")
    text = text.replace(f'id = "{role}"\n', f'id = "{role}"\nturn_timeout = {seconds}\n', 1)
    roles.write_text(text, encoding="utf-8")


def _outside(*argv: str, fleet: str = "") -> subprocess.CompletedProcess[str]:
    environment = {k: v for k, v in os.environ.items() if k != "FOIL_SEAT_ID"}
    if fleet:
        environment["FOIL_FLEET"] = fleet
    return subprocess.run(
        ["foil", *argv], check=False, capture_output=True, text=True, env=environment
    )


def test_scenario_8_joined_lead_merges_real_code_from_background_waits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for variable in ("CODEX_THREAD_ID", "CLAUDE_CODE_SESSION_ID", "GROK_SESSION_ID"):
        monkeypatch.delenv(variable, raising=False)
    repo = _prepare(tmp_path, "scenario-1", monkeypatch)
    try:
        _scripts(
            repo,
            "scenario-1",
            {"implementer-1": "implementer.json", "reviewer-1": "reviewer.json"},
        )
        assert main(["seat", "join", "lead"]) == 0
        assert main(["seat", "spawn", "implementer", "--task", "fix the failing test"]) == 0
        wakes = 0
        merged = False
        deadline = time.monotonic() + 120
        while not merged and time.monotonic() < deadline:
            # The outside agent's background wait: it returns when something is new.
            waiting = subprocess.Popen(
                ["foil", "mail", "wait", "--timeout", "60"],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                env={k: v for k, v in os.environ.items() if k != "FOIL_SEAT_ID"},
            )
            woke, _ = waiting.communicate(timeout=90)
            assert waiting.returncode == 0
            if woke.strip() == "no new mail":
                continue
            wakes += 1
            read = _outside("mail", "wait", "--timeout", "0")
            assert read.returncode == 0 and read.stdout == woke
            for line in woke.splitlines():
                text = Path(line.split()[-1]).read_text(encoding="utf-8")
                if "fixed on foil/implementer-1" in text:
                    spawned = _outside("seat", "spawn", "reviewer", "--task", "review the fix")
                    assert spawned.returncode == 0, spawned.stderr
                elif "approved" in text:
                    result = _git(repo, "merge", "--no-edit", "-m", "merge", "foil/implementer-1")
                    assert result.returncode == 0, result.stderr
                    merged = True
        assert merged and wakes >= 2
        checked = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "--noconftest", "check_calc.py"],
            cwd=repo, check=False, capture_output=True, text=True,
        )
        assert checked.returncode == 0, checked.stdout + checked.stderr
        seats = load_registry(repo)["seats"]
        assert seats["lead"]["state"] == "joined" and not seats["lead"].get("window_id")
    finally:
        _close(repo)


def test_scenario_9_turns_batch_mail_and_inline_short_bodies(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _prepare(tmp_path, "scenario-2", monkeypatch)
    try:
        _script(repo, "lead", {"faults": [{}, {"think": 4}]})
        assert main(["seat", "spawn", "lead"]) == 0
        _wait(repo, lambda: len(_turns(repo, "lead")) == 1)
        _settled(repo, capsys)
        assert main(["send", "lead", "a" * 599]) == 0
        assert main(["send", "lead", "b" * 600]) == 0
        _wait(repo, lambda: len(_turns(repo, "lead")) == 2)
        assert main(["send", "lead", "third"]) == 0
        _wait(repo, lambda: len(_turns(repo, "lead")) == 3)
        _settled(repo, capsys)
        turns = _turns(repo, "lead")
        assert len(turns) == 3
        short, long, third = (
            _mails(repo, "lead", text)[0] for text in ("a" * 599, "b" * 600, "third")
        )
        sizes = [len(split_front_matter(path.read_text())[1].encode()) for path in (short, long)]
        assert sizes == [600, 601]
        second = turns[1]["prompt"]
        assert "New for lead (2):" in second
        assert str(short) in second and str(long) in second
        assert f"--- {short}" in second and f"--- {long}" not in second
        assert str(third) not in second
        assert "New for lead (1):" in turns[2]["prompt"] and str(third) in turns[2]["prompt"]
        assert str(short) not in turns[2]["prompt"]
        assert all(turn["stdin"] == "" for turn in turns)
        assert [turn["first"] for turn in turns] == [True, False, False]
        assert len({turn["session"] for turn in turns}) == 1
    finally:
        _close(repo)


def test_scenario_10_faults_retry_pause_timeout_leftovers_and_silence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _prepare(tmp_path, "scenario-2", monkeypatch)
    _short_retries(monkeypatch)
    _turn_timeout("implementer", 3)
    ok = {"send": "lead", "text": "ok"}
    report = {"steps": [{"when": {"mail_contains": "task"}, "do": [ok]}]}
    try:
        _script(repo, "implementer-1", {**report, "faults": [{"exit": 3}, {"exit": 3}]})
        _script(repo, "reviewer-1", {**report, "faults": [{"exit": 5}] * 4})
        _script(repo, "implementer-2", {**report, "faults": [{"hang": True}]})
        _script(repo, "implementer-3", {"faults": [{"leave_child": True}]})
        assert main(["seat", "spawn", "lead"]) == 0
        for role in ("implementer", "reviewer", "implementer", "implementer"):
            assert main(["seat", "spawn", role, "--task", f"task for {role}"]) == 0

        # Exits non-zero twice, then passes: the same batch each time, then delivered.
        _wait(repo, lambda: len(_mails(repo, "lead", "\nok\n")) >= 1, timeout=60)
        retried = _turns(repo, "implementer-1")
        task = next((_board(repo) / "mail" / "implementer-1").glob("*.md"))
        assert len(retried) == 3 and all(str(task) in turn["prompt"] for turn in retried)

        # Fails every turn: paused, one mail to the lead, and resume runs it again.
        _wait(repo, lambda: _rows(capsys)["reviewer-1"]["state"] == "paused", timeout=60)
        paused = _mails(repo, "lead", "reviewer-1 paused after 4 failed turns (exit 5).")
        assert len(paused) == 1 and "-foil-" in paused[0].name
        assert len(_turns(repo, "reviewer-1")) == 4
        assert main(["seat", "resume", "reviewer-1"]) == 0
        _wait(repo, lambda: len(_turns(repo, "reviewer-1")) == 5)
        _wait(repo, lambda: _rows(capsys)["reviewer-1"]["state"] == "idle")
        assert str(next((_board(repo) / "mail" / "reviewer-1").glob("*.md"))) in _turns(
            repo, "reviewer-1"
        )[4]["prompt"]

        # Hangs past turn_timeout before the session starts: mailed, batch kept, start again.
        timed = "implementer-2's turn passed turn_timeout and was stopped."
        _wait(repo, lambda: len(_mails(repo, "lead", timed)) >= 1, timeout=30)
        _wait(repo, lambda: len(_turns(repo, "implementer-2")) >= 2, timeout=30)
        first, second = _turns(repo, "implementer-2")[:2]
        assert first["first"] and second["first"]
        assert first["session"] != second["session"]
        task2 = next((_board(repo) / "mail" / "implementer-2").glob("*.md"))
        assert str(task2) in first["prompt"] and str(task2) in second["prompt"]

        # Leaves a child and reports nothing: the child is ended, and one mail says so.
        silent = "implementer-3 ended a turn without mail, a post, or a result."
        _wait(repo, lambda: len(_mails(repo, "lead", silent)) == 1)
        child = int((_fleet(repo) / "run" / "fake" / "implementer-3.child").read_text())

        def gone() -> bool:
            try:
                os.kill(child, 0)
            except ProcessLookupError:
                return True
            status = Path(f"/proc/{child}/status")
            return status.is_file() and "State:\tZ" in status.read_text()

        _wait(repo, gone, timeout=10)
        _settled(repo, capsys)
        assert len(_mails(repo, "lead", silent)) == 1
        assert len(_mails(repo, "lead", "paused after")) == 1
    finally:
        _close(repo)


def test_scenario_11_a_restart_delivers_the_in_flight_items_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _prepare(tmp_path, "scenario-2", monkeypatch)
    try:
        _script(repo, "lead", {"faults": [{}, {"think": 60}]})
        assert main(["seat", "spawn", "lead"]) == 0
        _wait(repo, lambda: len(_turns(repo, "lead")) == 1)
        _settled(repo, capsys)
        assert main(["send", "lead", "in flight"]) == 0
        mail = _mails(repo, "lead", "in flight")[0]
        _wait(repo, lambda: len(_turns(repo, "lead")) == 2)
        window = load_registry(repo)["seats"]["lead"]["window_id"]
        subprocess.run(["tmux", "kill-window", "-t", window], check=True)
        _wait(repo, lambda: _rows(capsys)["lead"]["state"] == "dead", deaths=True)
        assert main(["seat", "resume", "lead"]) == 0
        _wait(repo, lambda: len(_turns(repo, "lead")) == 3)
        first, _, again = _turns(repo, "lead")
        assert again["first"] is False and again["session"] == first["session"]
        assert str(mail) in again["prompt"] and RESTARTED in again["prompt"]
    finally:
        _close(repo)


def test_scenario_12_a_post_wakes_members_paused_seats_and_names_not_decliners(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _prepare(tmp_path, "scenario-2", monkeypatch)
    _short_retries(monkeypatch)
    decline = {
        "steps": [
            {
                "when": {"mail_contains": "room-marker"},
                "do": [{"sh": 'foil post --re "$FOIL_FAKE_ITEM" --decline'}],
            }
        ]
    }
    try:
        _script(repo, "implementer-1", decline)
        _script(repo, "implementer-2", {"faults": [{"exit": 1}] * 4})
        assert main(["seat", "spawn", "lead"]) == 0
        for role in ("implementer", "implementer", "reviewer"):
            assert main(["seat", "spawn", role]) == 0
        _wait(repo, lambda: _rows(capsys)["implementer-2"]["state"] == "paused", timeout=60)
        _settled(repo, capsys)
        counts = {name: len(_turns(repo, name)) for name in ("lead", "implementer-1", "reviewer-1")}
        assert main(["post", "--members", "lead,implementer-1,implementer-2",
                     "room-marker for @reviewer-1"]) == 0
        root = next((_board(repo) / "room").rglob("*.md"))
        fields, _ = split_front_matter(root.read_text())
        assert fields["wakes"] == ["implementer-1", "implementer-2", "lead", "reviewer-1"]
        for name, count in counts.items():
            _wait(repo, lambda name=name, count=count: len(_turns(repo, name)) > count)
            assert str(root) in _turns(repo, name)[count]["prompt"]
        assert main(["seat", "resume", "implementer-2"]) == 0
        _wait(repo, lambda: any(str(root) in t["prompt"] for t in _turns(repo, "implementer-2")))

        _wait(repo, lambda: len(list(root.parent.glob("*.md"))) == 2)
        declined = next(path for path in root.parent.glob("*.md") if path != root)
        assert split_front_matter(declined.read_text())[0]["wakes"] == []
        _settled(repo, capsys)
        before = len(_turns(repo, "implementer-1"))
        assert main(["post", "--re", str(root), "a reply"]) == 0
        reply = max(root.parent.glob("*.md"), key=lambda path: path.stat().st_mtime_ns)
        assert "implementer-1" not in split_front_matter(reply.read_text())[0]["wakes"]
        _wait(repo, lambda: any(str(reply) in t["prompt"] for t in _turns(repo, "lead")))
        _settled(repo, capsys)
        assert len(_turns(repo, "implementer-1")) == before
    finally:
        _close(repo)


def test_scenario_13_renew_starts_a_fresh_session_on_the_same_branch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _prepare(tmp_path, "scenario-2", monkeypatch)
    handoff = {
        "steps": [
            {
                "when": {"mail_contains": "hand off"},
                "do": [
                    {"write": "board/handoffs/implementer-1.md", "text": "t1 is half done.\n"},
                    {"send": "lead", "text": "handoff ready"},
                ],
            }
        ]
    }
    try:
        _script(repo, "implementer-1", handoff)
        assert main(["seat", "spawn", "lead"]) == 0
        assert main(["seat", "spawn", "implementer", "--task", "hand off"]) == 0
        _wait(repo, lambda: len(_mails(repo, "lead", "handoff ready")) == 1)
        _settled(repo, capsys)
        before = dict(load_registry(repo)["seats"]["implementer-1"])
        sessions = Path.home() / ".foil-fake" / "sessions"
        old_file = sessions / (before["session_id"] + ".jsonl")
        old_bytes = old_file.read_bytes()
        task = next((_board(repo) / "mail" / "implementer-1").glob("*.md"))
        assert main(["seat", "renew", "implementer-1"]) == 0
        _wait(repo, lambda: len(_turns(repo, "implementer-1")) == 2)
        old, new = _turns(repo, "implementer-1")
        assert new["first"] is True and new["session"] != old["session"]
        assert "board/handoffs/implementer-1.md" in new["prompt"]
        assert str(task) not in new["prompt"]
        assert new["cwd"] == old["cwd"] == before["worktree"]
        after = load_registry(repo)["seats"]["implementer-1"]
        assert after["branch"] == before["branch"] and after["worktree"] == before["worktree"]
        assert after["session_id"] == new["session"] == _rows(capsys)["implementer-1"]["session_id"]
        _settled(repo, capsys)
        assert len(_turns(repo, "implementer-1")) == 2
        assert old_file.read_bytes() == old_bytes
        first_line = (sessions / (new["session"] + ".jsonl")).read_text().splitlines()[0]
        assert json.loads(first_line)["text"] == new["prompt"]
    finally:
        _close(repo)


def test_scenario_14_two_fleets_integrate_on_their_own_goal_branches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _prepare(tmp_path, "scenario-2", monkeypatch)
    sessions = []
    try:
        for fleet in ("alpha", "beta"):
            worker = f"{fleet}-1"
            _script(
                repo,
                "lead",
                {
                    "steps": [
                        {
                            "when": {"mail_contains": f"{fleet} goal"},
                            "do": [
                                {
                                    "sh": (
                                        f"foil seat list | grep -q {worker} || "
                                        "foil seat spawn implementer "
                                        f"--name {worker} --task '{fleet} work'"
                                    )
                                }
                            ],
                        },
                        {
                            "when": {"mail_contains": f"{fleet} done"},
                            "do": [
                                {
                                    "sh": (
                                        f"git merge --no-edit -m 'merge {fleet} work' "
                                        f"foil/{worker}"
                                    )
                                },
                                {"send": "user", "text": f"{fleet} is done"},
                            ],
                        },
                    ]
                },
                fleet,
            )
            _script(
                repo,
                worker,
                {
                    "steps": [
                        {
                            "when": {"mail_contains": f"{fleet} work"},
                            "do": [
                                {"sh": f"git commit --allow-empty -m '{fleet} work'"},
                                {"send": "lead", "text": f"{fleet} done"},
                            ],
                        }
                    ]
                },
                fleet,
            )
            monkeypatch.setenv("FOIL_FLEET", fleet)
            note = _out(capsys, "seat", "spawn", "lead", "--task", f"{fleet} goal")
            assert f"foil/goal-{fleet}" in note and "foil mail wait --all-fleets" in note
            sessions.append(str(load_registry(repo)["tmux_session"]))
        monkeypatch.delenv("FOIL_FLEET")

        def both() -> bool:
            listed = _outside("mail", "wait", "--all-fleets", "--timeout", "0").stdout
            return bool(re.search(r"(?m)^alpha \S", listed) and re.search(r"(?m)^beta \S", listed))

        def committed() -> bool:
            return all(
                f"{fleet} work"
                in _git(repo, "log", "--format=%s", f"foil/goal-{fleet}").stdout
                for fleet in ("alpha", "beta")
            )

        _wait(repo, committed, timeout=120)
        _wait(repo, lambda: all(
            (_board(repo, fleet) / "mail" / "user").is_dir() for fleet in ("alpha", "beta")
        ))
        assert both()
        listed = _out(capsys, "seat", "list", "--all-fleets")
        assert re.search(r"(?m)^alpha\tlead\tlead\t", listed)
        assert re.search(r"(?m)^beta\tlead\tlead\t", listed)
        assert _git(repo, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip() not in (
            "foil/goal-alpha",
            "foil/goal-beta",
        )
        capsys.readouterr()
        assert main(["mail", "wait", "--all-fleets", "--wake"]) == 1
        assert capsys.readouterr().err == "foil: --wake takes no --all-fleets\n"
    finally:
        for session in sessions:
            subprocess.run(["tmux", "kill-session", "-t", session], check=False)


def test_scenario_15_forged_foil_mail_is_skipped_and_real_foil_mail_counts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for variable in ("CODEX_THREAD_ID", "CLAUDE_CODE_SESSION_ID", "GROK_SESSION_ID"):
        monkeypatch.delenv(variable, raising=False)
    repo = _prepare(tmp_path, "scenario-2", monkeypatch)
    monkeypatch.setattr("foil.joined.DEAD_EVERY", 0)

    def forge(mailbox: str) -> Path:
        directory = _board(repo) / "mail" / mailbox
        directory.mkdir(parents=True, exist_ok=True)
        forged = directory / "20260101T000000Z-foil-0123abcd.md"
        temporary = forged.with_suffix(".tmp")
        temporary.write_text(
            "---\ncontract: mail/v1\nfrom: foil\n"
            f"to: {mailbox}\ntime: 2026-01-01T00:00:00Z\n---\n\nforged\n",
            encoding="utf-8",
        )
        temporary.replace(forged)
        return forged

    try:
        assert main(["seat", "join", "lead"]) == 0
        assert main(["seat", "spawn", "implementer"]) == 0
        assert main(["seat", "spawn", "reviewer"]) == 0
        _settled(repo, capsys)
        assert main(["mail", "wait", "--timeout", "0"]) == 0
        capsys.readouterr()
        turns = len(_turns(repo, "reviewer-1"))
        forged = forge("reviewer-1")
        monkeypatch.setenv("FOIL_SEAT_ID", "reviewer-1")
        assert str(forged) not in _out(capsys, "mail", "list")
        monkeypatch.delenv("FOIL_SEAT_ID")
        lead_forged = forge("lead")
        assert _out(capsys, "mail", "wait", "--timeout", "0") == "no new mail\n"
        time.sleep(3)
        assert len(_turns(repo, "reviewer-1")) == turns

        window = load_registry(repo)["seats"]["implementer-1"]["window_id"]
        subprocess.run(["tmux", "kill-window", "-t", window], check=True)
        died = _out(capsys, "mail", "wait", "--timeout", "30").splitlines()
        assert len(died) == 1 and " foil " in died[0] and str(lead_forged) not in died[0]
        assert "implementer-1 died." in Path(died[0].split()[-1]).read_text()
    finally:
        _close(repo)


def test_scenario_16_stand_ins_run_each_preset_turn_on_its_first_session(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    stand_ins: Path,
) -> None:
    repo = _prepare(tmp_path, "scenario-2", monkeypatch)
    pairs = {
        "claude": "sonnet",
        "codex": "gpt-6.1-sol",
        "agy": "gemini-3.8-flash-medium",
        "opencode": "anthropic/claude-sonnet-4-5",
        "grok": "grok-4.7",
    }
    listed = ",".join(f"{harness}/{model}" for harness, model in pairs.items())
    try:
        assert main(["roster", "update", "implementer", f"harness={listed}"]) == 0
        assert main(["seat", "spawn", "lead"]) == 0
        seats = []
        for number, harness in enumerate(pairs, start=1):
            seat = f"implementer-{number}"
            # The harness compacts the conversation before the second turn (#236).
            _script(repo, seat, {"faults": [{}, {"compact": True}], "steps": [
                {"when": {"mail_contains": "turn"}, "do": [{"send": "lead", "text": "ok"}]}
            ]})
            assert main(["seat", "spawn", "implementer", "--task", "first turn"]) == 0
            assert load_registry(repo)["seats"][seat]["harness"] == harness
            seats.append((seat, harness))
        for seat, _harness in seats:
            _wait(repo, lambda seat=seat: _completed(repo, seat, 1))
            assert main(["send", seat, "second turn"]) == 0
        for seat, harness in seats:
            _wait(repo, lambda seat=seat: _completed(repo, seat, 2))
            first, second = _turns(repo, seat)
            assert first["first"] and not second["first"], harness
            assert second["session"] == first["session"], harness
            argv = second["argv"]
            assert argv[0] == harness
            assert "--model" in argv and argv[argv.index("--model") + 1] == pairs[harness]
            if harness == "codex":
                assert argv[argv.index("resume") + 1] == first["session"]
            elif harness == "opencode":
                assert argv[argv.index("--session") + 1] == first["session"]
            elif harness == "agy":
                assert argv[argv.index("--conversation") + 1] == first["session"]
            else:
                assert argv[argv.index("--resume") + 1] == first["session"]
            recorded = _rows(capsys)[seat]["session_id"]
            assert recorded == first["session"], harness
            instruction = _fleet(repo, "main") / "run" / "instructions" / f"{seat}.md"
            text = instruction.read_text(encoding="utf-8")
            # Each stand-in builds what its model sees from the CLI's documented
            # inputs. After the compaction, the role is still in view.
            if harness == "agy":
                assert (first["role"], second["role"]) == ("conversation", "named")
            else:
                assert first["role"] == second["role"] == "system", harness
            for turn in (first, second):
                flags = turn["argv"]
                if harness == "claude":
                    # The role is a system instruction on every turn, not first-prompt text.
                    assert flags[flags.index("--append-system-prompt-file") + 1] == str(
                        instruction
                    )
                elif harness == "codex":
                    assert flags.count("-c") == 1, harness
                    given = flags[flags.index("-c") + 1]
                    assert given == "developer_instructions=" + json.dumps(
                        text, ensure_ascii=False
                    )
                elif harness == "grok":
                    # The role is appended to the system prompt on every turn (#236).
                    assert flags[flags.index("--rules") + 1] == text
                elif harness == "opencode":
                    # The inline config lists the instruction file on every turn (#236).
                    config = json.loads(turn["config"])
                    assert config["instructions"] == [str(instruction)], harness
                else:
                    assert "-c" not in flags and "--append-system-prompt-file" not in flags
                # No entry here names an effort, so no turn passes one.
                assert turn["effort"] == "", harness
                assert not {"--effort", "--variant"} & set(flags), harness
                assert not any(
                    flag.startswith("model_reasoning_effort=") for flag in flags
                ), harness
            if harness != "agy":
                assert "Re-read" not in first["prompt"] + second["prompt"], harness
                assert text.split("\n", 1)[0] not in first["prompt"], harness
            else:
                # agy has no system slot: the file opens the first prompt, and every
                # later wake names it again for after a compaction (#236).
                assert first["prompt"].startswith(text.split("\n", 1)[0]), harness
                assert second["prompt"].endswith(
                    f"Your instructions are in {instruction}. "
                    "Re-read it if your harness compacted this conversation.\n"
                ), harness
            assert first["home"] == second["home"] == os.environ["HOME"]
            transcript = _transcript(seat)
            if harness == "agy":
                assert transcript["source"] == "pane"
                assert ASSISTANT in transcript["events"][0]["text"]
                assert not list(Path.home().rglob(f"*{recorded}*"))
                continue
            assert transcript["source"] == "file"
            prompts = _messages(transcript, "user")
            assert len(prompts) == 2
            assert "first turn" in prompts[0] and "second turn" in prompts[1]
            assert _messages(transcript, "assistant") == [ASSISTANT, ASSISTANT]
            tools = [event for event in transcript["events"] if event["kind"] == "tool"]
            assert [event["tool"] for event in tools] == ["send", "send"]
            assert all("lead" in event["text"] for event in tools)
            if harness == "grok":
                updates = location(harness, Path.home(), second["cwd"], recorded, "")
                assert updates is not None
                usage = [json.loads(line)["params"]["update"]
                         for line in updates.read_text().splitlines()]
                assert sum(row["sessionUpdate"] == "usage_update" for row in usage) == 2
                assert transcript["tokens"] == {"input": 0, "output": 0}
            else:
                assert transcript["tokens"] == {"input": 2, "output": 2}
    finally:
        _close(repo)


def test_scenario_16_with_effort_each_stand_in_runs_it_in_its_documented_form(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    stand_ins: Path,
) -> None:
    repo = _prepare(tmp_path, "scenario-2", monkeypatch)
    entries = {
        "claude": ("sonnet", "high"),
        "codex": ("gpt-6.1-sol", "xhigh"),
        "agy": ("gemini-3.8-flash-medium", "low"),
        "opencode": ("anthropic/claude-sonnet-4-5", "max"),
        "grok": ("grok-4.7", "medium"),
    }
    listed = ",".join(
        f"{harness}/{model}#{effort}" for harness, (model, effort) in entries.items()
    )
    try:
        assert main(["roster", "update", "implementer", f"harness={listed}"]) == 0
        assert main(["seat", "spawn", "lead"]) == 0
        seats = []
        for number, harness in enumerate(entries, start=1):
            seat = f"implementer-{number}"
            _script(repo, seat, {"steps": []})
            assert main(["seat", "spawn", "implementer", "--task", "first turn"]) == 0
            assert load_registry(repo)["seats"][seat]["effort"] == entries[harness][1]
            seats.append((seat, harness))
        for seat, _harness in seats:
            _wait(repo, lambda seat=seat: _completed(repo, seat, 1))
            assert main(["send", seat, "second turn"]) == 0
        for seat, harness in seats:
            _wait(repo, lambda seat=seat: _completed(repo, seat, 2))
            effort = entries[harness][1]
            for turn in _turns(repo, seat):
                # Each stand-in reads effort only from its CLI's documented flag.
                assert turn["effort"] == effort, harness
                flags = turn["argv"]
                if harness == "codex":
                    given = [flags[i + 1] for i, flag in enumerate(flags) if flag == "-c"]
                    assert given[0].startswith("developer_instructions="), harness
                    assert given[1:] == [f"model_reasoning_effort={effort}"], harness
                elif harness == "opencode":
                    assert flags[flags.index("--variant") + 1] == effort
                    assert "--effort" not in flags
                else:
                    assert flags[flags.index("--effort") + 1] == effort, harness
                    assert flags.count("--effort") == 1, harness
    finally:
        _close(repo)


def test_scenario_17_the_master_wakes_on_the_leads_closed_question(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    repo = _prepare(tmp_path, "scenario-2", monkeypatch)
    master = store_root() / "master"
    (master / "run").mkdir(parents=True)
    marker = master / "run" / "fake" / "question-ship"
    (master / "run" / "fake.json").write_text(json.dumps({"steps": [
        {"when": {"question": "ship"}, "do": [{"write": "run/fake/question-ship", "text": "noted"}]}
    ]}))
    status = (
        "---\nstate: working\nupdated: 2026-01-02T03:04:05Z\nquestions:\n"
        '  - id: ship\n    ask: Ship it?\n    options: ["yes", "no"]\n'
        '    recommended: "yes"\n    why: The tests passed.\n'
        "    evidence: The merged branch.\n    owner: human\ndecisions: []\n---\n"
        "## Mandate\nDone when: the question is asked.\n"
    )
    assert not any(item["kind"] == "question"
                   for item in json.loads(_out(capsys, "inbox", "--json")))
    assert main(["master", "start", "--harness", "fake"]) == 0
    try:
        _wait(repo, lambda: load_master(master)["baselined"], timeout=15)
        assert not marker.exists()
        _script(repo, "lead", {"steps": [
            {"when": {"mail_contains": "file the ship question"}, "do": [
                {"write": "board/status.md", "text": status},
            ]},
        ]})
        _script(repo, "implementer-1", {"steps": [
            {"when": {"mail_contains": "file the worker result"}, "do": [
                {"write": "board/results/work.md", "text": "work complete"},
            ]},
        ]})
        assert main(["seat", "spawn", "lead", "--task", "file the ship question"]) == 0
        assert main(["seat", "spawn", "implementer", "--task", "file the worker result"]) == 0
        _wait(repo, lambda: marker.is_file()
              and load_master(master)["turn_started"] is None, timeout=20)
        assert marker.read_text() == "noted"
        assert not list((master / "mail").glob("*.md"))
        _wait(repo, lambda: _completed(repo, "lead", 1) and _completed(repo, "implementer-1", 1),
              timeout=20)
        assert (_board(repo) / "results" / "work.md").read_text() == "work complete"
        project = foil_root(repo).name
        question = f"inbox: {project} main question:ship"
        lifecycle = (
            f"inbox: {project} main lifecycle:"
            + event_id("main", "completion", "results/work.md")
        )
        turns = master / "run" / "fake" / "master.turns"

        def wake_lines() -> list[str]:
            if load_master(master)["turn_started"] is not None or not turns.is_dir():
                return []
            lines: list[str] = []
            for path in turns.glob("*.json"):
                turn = json.loads(path.read_text())
                if "end" not in turn or turn["home"] != os.environ["HOME"]:
                    return []
                lines.extend(turn["prompt"].rsplit("# Wake\n", 1)[1].splitlines())
            return lines

        _wait(repo, lambda: {question, lifecycle} <= set(wake_lines()), timeout=20)
        assert set(wake_lines()) <= {question, lifecycle}
        for seat, excerpt in (("lead", "file the ship question"),
                              ("implementer-1", "file the worker result"), ("master", question)):
            transcript = _transcript(seat)
            assert transcript["source"] == "file"
            assert any(excerpt in text for text in _messages(transcript, "user"))
            replies = _messages(transcript, "assistant")
            if seat == "master":
                assert replies and set(replies) == {ASSISTANT}
            else:
                assert replies == [ASSISTANT]
    finally:
        assert main(["master", "stop"]) == 0
        _close(repo)


def test_scenario_18_pane_malformed_status_wrong_seat_skip_and_think(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    repo = _prepare(tmp_path, "scenario-2", monkeypatch)
    board = _board(repo)
    status = board / "status.md"

    def lead_mail() -> list[dict]:
        with monkeypatch.context() as context:
            context.setenv("FOIL_SEAT_ID", "lead")
            return json.loads(_out(capsys, "mail", "list", "--json"))

    def spawn(name: str, task: str | None = None) -> None:
        args = ["--task", task] if task else []
        assert main(["seat", "spawn", "implementer", "--name", name, *args]) == 0

    def reply(recipient: str, text: str) -> dict:
        return {"when": {"mail_contains": "reply"}, "do": [{"send": recipient, "text": text}]}

    try:
        assert main(["seat", "spawn", "lead"]) == 0
        before_status = status.read_bytes() if status.exists() else None
        before_mail = {mail["path"] for mail in lead_mail()}
        _script(repo, "pane", {"faults": [{"pane": "Ship it?"}]})
        _script(repo, "malformed", {"faults": [{"malformed_status": True}]})
        _script(repo, "think", {"faults": [{"think": 1}], "steps": [reply("lead", "thought")]})
        spawn("pane")
        spawn("think", "reply after thinking")
        spawn("substitute")
        spawn("skip")
        _script(repo, "wrong", {"faults": [{"wrong_seat": "substitute"}],
                                "steps": [reply("lead", "misdirected")]})
        spawn("wrong", "reply to the sender")
        _wait(repo, lambda: _completed(repo, "pane", 1), timeout=20)
        assert "Ship it?" in _out(capsys, "seat", "peek", "pane")
        assert (status.read_bytes() if status.exists() else None) == before_status
        spawn("malformed")
        _wait(repo, lambda: _completed(repo, "malformed", 1), timeout=20)
        assert status.read_bytes() == (
            b"---\nstate:\n  working: yes\n---\n## Mandate\n"
            b"Done when: the front matter is refused.\n"
        )
        assert "state: -" in _out(capsys, "brief").splitlines()
        questions = [row for row in json.loads(_out(capsys, "inbox", "--json"))
                     if row["kind"] == "question"]
        assert [(row["id"], row["subject"]) for row in questions] == [("raw", "question:raw")]

        observed: list[tuple[dict, str]] = []

        def both_notices() -> bool:
            observed[:] = [(row, Path(row["path"]).read_text()) for row in lead_mail()
                           if row["path"] not in before_mail]
            return all(any(f"{seat} ended a turn without mail, a post, or a result" in body
                           for _, body in observed) for seat in ("pane", "malformed"))

        _wait(repo, both_notices, timeout=10)
        for seat in ("pane", "malformed"):
            hits = [row for row, body in observed
                    if f"{seat} ended a turn without mail, a post, or a result" in body]
            assert [(row["from"], row["to"]) for row in hits] == [("foil", "lead")]
        assert not any(row["from"] in ("pane", "malformed") for row, _ in observed)
        _wait(repo, lambda: bool(_mails(repo, "substitute", "misdirected")), timeout=15)
        with monkeypatch.context() as context:
            context.setenv("FOIL_SEAT_ID", "substitute")
            incoming = json.loads(_out(capsys, "mail", "list", "--json"))
        assert any(row["from"] == "wrong" and row["to"] == "substitute"
                   and "misdirected" in Path(row["path"]).read_text() for row in incoming)
        assert not _mails(repo, "lead", "misdirected")
        _wait(repo, lambda: _completed(repo, "think", 1), timeout=15)
        assert len(_mails(repo, "lead", "\nthought\n")) == 1
        thinking = _turns(repo, "think")[0]
        assert thinking["end"] - thinking["start"] >= 1

        _wait(repo, lambda: _completed(repo, "skip", 1), timeout=15)
        assert main(["send", "skip", "reply to skipped mail"]) == 0
        skipped = _mails(repo, "skip", "reply to skipped mail")[0]
        _script(repo, "skip", {"faults": [{}, {"skip": skipped.name}],
                                "steps": [reply("lead", "handled by skip")]})
        assert main(["send", "skip", "reply to other mail"]) == 0
        other = _mails(repo, "skip", "reply to other mail")[0]
        _wait(repo, lambda: _completed(repo, "skip", 2), timeout=15)
        prompt = _turns(repo, "skip")[1]["prompt"]
        assert str(skipped) in prompt and str(other) in prompt
        assert len(_mails(repo, "lead", "handled by skip")) == 1
        handled = _fleet(repo) / "run" / "fake" / "skip.handled"
        assert handled.read_text().splitlines() == [str(other)]
        assert main(["send", "skip", "fresh trigger"]) == 0
        trigger = _mails(repo, "skip", "fresh trigger")[0]
        _wait(repo, lambda: _completed(repo, "skip", 3), timeout=15)
        later = _turns(repo, "skip")[2]["prompt"]
        assert str(trigger) in later and str(skipped) not in later
    finally:
        _close(repo)
