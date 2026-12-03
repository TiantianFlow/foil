"""Seat model swaps the model on the same harness and session (F47)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from foil.cli import main
from foil.journal import read_log
from foil.project import store_root
from foil.runner import load_record, save_record
from foil.store import fleet_dir, load_registry
from tests.test_seat_renew import _alive
from tests.test_spawn import _add_role, _launch, _repo, _set_entries


def _board(repo: Path) -> Path:
    return fleet_dir(repo) / "board"


def _plan(repo: Path, name: str) -> dict:
    path = fleet_dir(repo) / "run" / "plans" / f"{name}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _marker(repo: Path, name: str) -> Path:
    return fleet_dir(repo) / "run" / "turns" / f"{name}.model"


def _worker(repo: Path, harness: str = "claude", model: str = "sonnet") -> None:
    _add_role(repo, "worker", harness)
    _set_entries(repo, "worker", [(harness, model)])
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["seat", "spawn", "worker", "--name", "worker"]) == 0


def _started(repo: Path, name: str) -> str:
    """Mark the session started, as a runner does after its first turn."""

    board = _board(repo)
    record = load_record(board, name)
    session = load_registry(repo)["seats"][name]["session_id"]
    record["session_id"] = session
    record["started"] = True
    record["sessions"] = [
        {"id": session, "harness": "claude", "model": "sonnet", "started": "2026-12-01T00:00:00Z"}
    ]
    save_record(board, name, record)
    return session


def test_a_dead_seat_resumes_its_session_on_the_new_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The registry and the session row take the model, and resume continues that session."""

    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    _worker(repo)
    session = _started(repo, "worker")
    mapping = (store_root() / "mapping.toml").read_bytes()
    capsys.readouterr()
    assert main(["seat", "model", "worker", "opus"]) == 0
    assert capsys.readouterr().out == "foil: seat 'worker' model claude/opus\n"
    seat = load_registry(repo)["seats"]["worker"]
    assert (seat["harness"], seat["model"], seat["session_id"]) == ("claude", "opus", session)
    record = load_record(_board(repo), "worker")
    assert record["session_id"] == session and record["started"] is True
    assert record["sessions"][-1]["model"] == "opus"
    assert (store_root() / "mapping.toml").read_bytes() == mapping
    assert not (fleet_dir(repo) / "overrides.toml").exists()
    assert not _marker(repo, "worker").exists()
    assert read_log(fleet_dir(repo))[-1]["event"] == "model"
    assert read_log(fleet_dir(repo))[-1]["model"] == "opus"
    assert main(["seat", "resume", "worker"]) == 0
    plan = _plan(repo, "worker")
    assert plan["first"] == "turn"
    assert plan["session_id"] == session
    assert plan["turn"][plan["turn"].index("--model") + 1] == "opus"
    assert plan["turn"][plan["turn"].index("--resume") + 1] == "{session_id}"


def test_an_alive_seat_gets_a_new_plan_and_a_swap_marker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The plan keeps its session, opening, and instruction; only the model changes."""

    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    _worker(repo)
    _started(repo, "worker")
    _alive(monkeypatch)
    before = _plan(repo, "worker")
    record = load_record(_board(repo), "worker")
    record["turn_started"] = 1
    save_record(_board(repo), "worker", record)
    assert main(["seat", "model", "worker", "opus"]) == 0
    after = _plan(repo, "worker")
    for key in ("session_id", "first", "restarted", "instruction", "cwd", "env"):
        assert after[key] == before[key]
    for kind in ("start", "turn"):
        assert after[kind][after[kind].index("--model") + 1] == "opus"
        assert [t for t in after[kind] if t != "opus"] == [t for t in before[kind] if t != "sonnet"]
    assert _marker(repo, "worker").read_text(encoding="utf-8") == "opus"
    # The runner owns an alive seat's record. It swaps the row when it reads the marker.
    assert load_record(_board(repo), "worker")["sessions"][-1]["model"] == "sonnet"


def test_another_harness_is_refused_with_the_renew_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """ID/MODEL of another harness, or a model only another harness lists, changes nothing."""

    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    _worker(repo)
    before = dict(load_registry(repo)["seats"]["worker"])
    capsys.readouterr()
    assert main(["seat", "model", "worker", "codex/gpt-6-luna"]) == 1
    err = capsys.readouterr().err
    assert "a session cannot move to harness 'codex'" in err
    assert "foil seat renew worker --harness codex/gpt-6-luna" in err
    assert main(["seat", "model", "worker", "gpt-6-luna"]) == 1
    assert "foil seat renew worker --harness codex/gpt-6-luna" in capsys.readouterr().err
    assert load_registry(repo)["seats"]["worker"] == before
    assert not (fleet_dir(repo) / "run" / "journal.log").read_text().count('"model"')


def test_an_unlisted_model_warns_and_swaps(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A model no harness lists warns as spawn does, and the swap goes ahead."""

    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    _worker(repo)
    capsys.readouterr()
    assert main(["seat", "model", "worker", "claude-next"]) == 0
    assert capsys.readouterr().err.startswith(
        "foil: warning: model 'claude-next' is not in the models of harness 'claude':"
    )
    assert load_registry(repo)["seats"]["worker"]["model"] == "claude-next"


def test_a_provider_model_on_a_harness_without_a_list_is_kept_whole(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A slash that does not name a harness is part of the model."""

    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    _worker(repo, "fake", "a")
    assert main(["seat", "model", "worker", "provider/model-2"]) == 0
    assert load_registry(repo)["seats"]["worker"]["model"] == "provider/model-2"


@pytest.mark.parametrize("model", ["-x", "two\nlines"])
def test_a_bad_model_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, model: str
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    _worker(repo)
    assert main(["seat", "model", "worker", "--", model]) == 1
    assert load_registry(repo)["seats"]["worker"]["model"] == "sonnet"


def test_the_same_model_changes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    _worker(repo)
    capsys.readouterr()
    assert main(["seat", "model", "worker", "sonnet"]) == 0
    assert capsys.readouterr().out == "foil: seat 'worker' is already on claude/sonnet\n"
    assert not _marker(repo, "worker").exists()


def test_killed_and_unknown_seats_are_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    _worker(repo)
    assert main(["seat", "kill", "worker"]) == 0
    capsys.readouterr()
    assert main(["seat", "model", "worker", "opus"]) == 1
    assert capsys.readouterr().err == "foil: seat 'worker' is killed\n"
    assert main(["seat", "model", "nobody", "opus"]) == 1
    assert capsys.readouterr().err == "foil: unknown seat 'nobody'\n"


def test_a_joined_lead_is_its_own_harness(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    assert main(["seat", "join", "lead", "--harness", "claude", "--session", "s-1"]) == 0
    capsys.readouterr()
    assert main(["seat", "model", "lead", "opus"]) == 1
    assert capsys.readouterr().err == (
        "foil: lead is joined. Its model is your own harness's setting, not Foil's.\n"
    )
    assert load_registry(repo)["seats"]["lead"]["state"] == "joined"


def test_a_worker_may_not_swap_a_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    _worker(repo)
    monkeypatch.setenv("FOIL_SEAT_ID", "worker")
    capsys.readouterr()
    assert main(["seat", "model", "lead", "opus"]) == 1
    assert capsys.readouterr().err == "foil: not allowed\n"


def test_a_renew_drops_a_swap_its_runner_has_not_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The renew's plan replaces the swap, so the new session's row keeps the renew's model."""

    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    _worker(repo)
    _started(repo, "worker")
    _alive(monkeypatch)
    assert main(["seat", "model", "worker", "opus"]) == 0
    assert _marker(repo, "worker").exists()
    directory = _board(repo) / "handoffs"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "worker.md").write_text("continue\n", encoding="utf-8")
    assert main(["seat", "renew", "worker", "--harness", "claude/haiku"]) == 0
    assert not _marker(repo, "worker").exists()
    turn = _plan(repo, "worker")["turn"]
    assert turn[turn.index("--model") + 1] == "haiku"


def test_an_alive_seat_whose_plan_does_not_load_is_left_as_it_was(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    _worker(repo)
    _alive(monkeypatch)
    (fleet_dir(repo) / "run" / "plans" / "worker.json").write_text("{}", encoding="utf-8")
    capsys.readouterr()
    assert main(["seat", "model", "worker", "opus"]) == 1
    assert capsys.readouterr().err == "foil: could not change the model of seat 'worker'\n"
    assert load_registry(repo)["seats"]["worker"]["model"] == "sonnet"
    assert not _marker(repo, "worker").exists()


def test_the_seat_s_own_harness_prefix_is_dropped_for_a_listed_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    _worker(repo)
    assert main(["seat", "model", "worker", "claude/opus"]) == 0
    assert load_registry(repo)["seats"]["worker"]["model"] == "opus"


def test_a_role_that_does_not_load_leaves_an_alive_seat_as_it_was(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    _worker(repo)
    _alive(monkeypatch)
    before = _plan(repo, "worker")

    def broken(*_args: object, **_kwargs: object) -> dict:
        from foil.errors import FoilError

        raise FoilError("foil: unknown template 'worker'")

    monkeypatch.setattr("foil.lifecycle.load_template", broken)
    assert main(["seat", "model", "worker", "opus"]) == 1
    assert load_registry(repo)["seats"]["worker"]["model"] == "sonnet"
    assert _plan(repo, "worker") == before
    assert not _marker(repo, "worker").exists()
