"""Seat renew keeps the predecessor session and can name one harness."""

from __future__ import annotations

from pathlib import Path

import pytest

from foil.cli import main
from foil.presets import remember_entries
from foil.project import store_root
from foil.runner import load_record, save_record
from foil.store import fleet_dir, load_registry
from foil.tmux import TmuxController
from tests.test_spawn import _add_role, _launch, _repo, _set_entries

READ_RULE = (
    "Read that session itself. Do not replay its tool calls. "
    "When that read fails, continue from the board and the tree "
    "and report what is missing."
)


def _board(repo: Path) -> Path:
    return fleet_dir(repo) / "board"


def _handoff(repo: Path, name: str, text: str = "continue\n") -> None:
    directory = _board(repo) / "handoffs"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{name}.md").write_text(text, encoding="utf-8")


def _instruction(repo: Path, name: str) -> str:
    return (fleet_dir(repo) / "run" / "instructions" / f"{name}.md").read_text(encoding="utf-8")


def _worker(repo: Path) -> None:
    _add_role(repo, "worker", "fake")
    _set_entries(repo, "worker", [("fake", "a"), ("claude", "sonnet")])
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["seat", "spawn", "worker", "--name", "worker"]) == 0
    _handoff(repo, "worker", "continue\n")


def _alive(monkeypatch: pytest.MonkeyPatch) -> None:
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


def test_renew_without_harness_leaves_the_role_list(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A handoff with no session id still renews, and the mapping is not written."""

    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    _worker(repo)
    mapping = (store_root() / "mapping.toml").read_bytes()
    before = dict(load_registry(repo)["seats"]["worker"])
    assert "session" not in (_board(repo) / "handoffs" / "worker.md").read_text(encoding="utf-8")
    assert main(["seat", "renew", "worker"]) == 0
    seat = load_registry(repo)["seats"]["worker"]
    assert (store_root() / "mapping.toml").read_bytes() == mapping
    assert not (fleet_dir(repo) / "overrides.toml").exists()
    assert (seat["harness"], seat["model"]) == ("claude", "sonnet")
    assert seat["worktree"] == before["worktree"]
    assert seat["branch"] == before["branch"]
    assert load_registry(repo)["rotation"]["worker"]["next"] == 2


def test_renew_harness_is_that_renew_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--harness` selects that pair once and leaves the role list and the override."""

    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    _worker(repo)
    mapping = (store_root() / "mapping.toml").read_bytes()
    remember_entries(repo, "worker", [{"id": "claude", "model": "opus"}])
    override = (fleet_dir(repo) / "overrides.toml").read_bytes()
    nxt = load_registry(repo)["rotation"]["worker"]["next"]
    assert main(["seat", "renew", "worker", "--harness", "grok/grok-4.7"]) == 0
    seat = load_registry(repo)["seats"]["worker"]
    assert (seat["harness"], seat["model"]) == ("grok", "grok-4.7")
    assert (store_root() / "mapping.toml").read_bytes() == mapping
    assert (fleet_dir(repo) / "overrides.toml").read_bytes() == override
    assert load_registry(repo)["rotation"]["worker"]["next"] == nxt
    assert main(["seat", "renew", "worker"]) == 0
    seat = load_registry(repo)["seats"]["worker"]
    assert (seat["harness"], seat["model"]) == ("claude", "opus")
    assert (store_root() / "mapping.toml").read_bytes() == mapping
    assert (fleet_dir(repo) / "overrides.toml").read_bytes() == override


def test_renew_keeps_the_predecessor_session_and_names_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The old session stays on the list, and the instruction states the read rule."""

    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    _worker(repo)
    before = load_registry(repo)["seats"]["worker"]
    old = before["session_id"]
    assert old
    assert main(["seat", "renew", "worker"]) == 0
    seat = load_registry(repo)["seats"]["worker"]
    sessions = load_record(_board(repo), "worker")["sessions"]
    ids = [item["id"] for item in sessions]
    assert ids[0] == old
    assert seat["session_id"] == ids[-1]
    assert seat["session_id"] != old
    assert sessions[0]["harness"] == "fake"
    text = _instruction(repo, "worker")
    assert f"The predecessor harness is `fake` and its session id is `{old}`." in text
    assert READ_RULE in text


def test_renew_leaves_an_empty_predecessor_id_empty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An output seat's empty session id is not replaced with a generated one."""

    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    _add_role(repo, "worker", "codex")
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["seat", "spawn", "worker", "--name", "worker"]) == 0
    _handoff(repo, "worker")
    assert load_registry(repo)["seats"]["worker"]["session_id"] == ""
    assert main(["seat", "renew", "worker", "--harness", "grok/grok-4.7"]) == 0
    seat = load_registry(repo)["seats"]["worker"]
    ids = [item["id"] for item in load_record(_board(repo), "worker")["sessions"]]
    assert ids == [seat["session_id"]]
    assert "" not in ids
    text = _instruction(repo, "worker")
    assert "The predecessor harness is `codex` and its session id is `empty`." in text
    assert READ_RULE in text


def test_renew_of_a_working_seat_changes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A seat `seat list` shows as working keeps its session, harness, and instruction."""

    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    _worker(repo)
    _alive(monkeypatch)
    board = _board(repo)
    record = load_record(board, "worker")
    record["turn_started"] = 1
    save_record(board, "worker", record)
    before = dict(load_registry(repo)["seats"]["worker"])
    instruction = _instruction(repo, "worker")
    mapping = (store_root() / "mapping.toml").read_bytes()
    capsys.readouterr()
    assert main(["seat", "renew", "worker", "--harness", "grok/grok-4.7"]) == 1
    assert capsys.readouterr().err == "foil: seat 'worker' is working\n"
    seat = load_registry(repo)["seats"]["worker"]
    assert seat["session_id"] == before["session_id"]
    assert seat["harness"] == before["harness"]
    assert seat["model"] == before["model"]
    assert _instruction(repo, "worker") == instruction
    assert (store_root() / "mapping.toml").read_bytes() == mapping
    assert not (fleet_dir(repo) / "run" / "turns" / "worker.renew").exists()
    assert not (fleet_dir(repo) / "run" / "turns" / "worker.fresh").exists()


def test_unknown_harness_refuses_and_an_unlisted_model_warns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """An unknown harness leaves the seat, and a missing model only warns."""

    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    _worker(repo)
    before = dict(load_registry(repo)["seats"]["worker"])
    instruction = _instruction(repo, "worker")
    capsys.readouterr()
    assert main(["seat", "renew", "worker", "--harness", "nope"]) == 1
    assert capsys.readouterr().err == "foil: unknown harness 'nope'\n"
    seat = load_registry(repo)["seats"]["worker"]
    assert seat["session_id"] == before["session_id"]
    assert seat["harness"] == before["harness"]
    assert _instruction(repo, "worker") == instruction
    assert main(["seat", "renew", "worker", "--harness", "claude/not-a-model"]) == 0
    err = capsys.readouterr().err
    assert err.startswith(
        "foil: warning: model 'not-a-model' is not in the models of harness 'claude':"
    )
    assert load_registry(repo)["seats"]["worker"]["harness"] == "claude"
    assert load_registry(repo)["seats"]["worker"]["model"] == "not-a-model"
