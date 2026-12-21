"""A role's harness entry can set the reasoning effort its harness runs at (F49)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from foil.cli import main
from foil.errors import FoilError
from foil.presets import (
    _preset_from_table,
    expand_argv,
    fallback_models,
    load_preset,
    read_maps,
    save_maps,
)
from foil.project import foil_root, store_root
from foil.store import fleet_dir, load_registry
from tests.test_seat_model import _started
from tests.test_seat_renew import _alive, _handoff
from tests.test_spawn import _add_role, _launch, _repo


def _plan(repo: Path, name: str) -> dict:
    path = fleet_dir(repo) / "run" / "plans" / f"{name}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _after(argv: list[str], flag: str) -> str | None:
    return argv[argv.index(flag) + 1] if flag in argv else None


def _entries(repo: Path, role: str, entries: list[tuple[str, str, str]]) -> None:
    maps = [item for item in read_maps(repo) if item["role"] != role]
    for harness, model, effort in entries:
        maps.append({"role": role, "id": harness, "model": model, "effort": effort})
    save_maps(repo, maps)


def _worker(repo: Path, entries: list[tuple[str, str, str]]) -> None:
    _add_role(repo, "worker", entries[0][0])
    _entries(repo, "worker", entries)
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["seat", "spawn", "worker", "--name", "worker"]) == 0


@pytest.mark.parametrize(
    ("harness", "words"),
    [
        ("agy", ["--effort", "high"]),
        ("claude", ["--effort", "high"]),
        ("codex", ["-c", "model_reasoning_effort=high"]),
        ("grok", ["--effort", "high"]),
        ("opencode", ["--variant", "high"]),
    ],
)
def test_each_built_in_preset_passes_the_effort_on_every_turn(
    tmp_path: Path, harness: str, words: list[str]
) -> None:
    preset = load_preset(tmp_path, harness)
    for turn in (False, True):
        plain = expand_argv(preset, model="m", session_id="s", turn=turn)
        assert not any("effort" in token or token == "--variant" for token in plain)
        with_effort = expand_argv(preset, model="m", session_id="s", turn=turn, effort="high")
        start = with_effort.index(words[0])
        assert with_effort[start : start + len(words)] == words
        # The effort adds its words and changes nothing else.
        assert with_effort[:start] + with_effort[start + len(words) :] == plain
        assert expand_argv(preset, model="m", session_id="s", turn=turn, effort="") == plain


def _table(**changes: object) -> dict:
    raw: dict = {
        "id": "demo",
        "start": ["demo", "{effort}", "{prompt}"],
        "turn": ["demo", "{effort}", "--resume", "{session_id}", "{prompt}"],
        "permission": {"ask": [], "auto": []},
        "session_id": "generated",
        "effort": ["--effort", "{level}"],
    }
    raw.update(changes)
    return {key: value for key, value in raw.items() if value is not None}


def test_a_preset_s_effort_words_and_its_slot_go_together() -> None:
    assert _preset_from_table(_table())["effort"] == ["--effort", "{level}"]
    plain = _table(
        effort=None, start=["demo", "{prompt}"], turn=["demo", "{session_id}", "{prompt}"]
    )
    assert _preset_from_table(plain)["effort"] is None
    bad = [
        _table(effort=None),
        _table(start=["demo", "{prompt}"]),
        _table(effort=["--effort", "high"]),
        _table(effort=["--effort", "{level}", "{model}"]),
        _table(effort=["", "{level}"]),
        _table(effort="--effort {level}"),
    ]
    for raw in bad:
        with pytest.raises(FoilError):
            _preset_from_table(raw)


def test_a_mapping_row_keeps_its_effort_and_refuses_a_bad_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _add_role(repo, "worker", "claude")
    _entries(repo, "worker", [("claude", "opus", "high")])
    text = (store_root() / "mapping.toml").read_text(encoding="utf-8")
    assert 'effort = "high"' in text
    assert [m for m in read_maps(repo) if m["role"] == "worker"] == [
        {"role": "worker", "id": "claude", "model": "opus", "effort": "high"}
    ]
    (store_root() / "mapping.toml").write_text(
        text.replace('effort = "high"', 'effort = "-high"'), encoding="utf-8"
    )
    with pytest.raises(FoilError):
        read_maps(repo)


def test_roster_update_reads_and_keeps_an_effort(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _add_role(repo, "worker", "claude")

    def listed() -> list[tuple[str, str, str]]:
        rows = [m for m in read_maps(repo) if m["role"] == "worker"]
        return [(m["id"], m["model"], m["effort"]) for m in rows]

    assert main(["roster", "update", "worker", "harness=claude/opus#high,codex/gpt-6"]) == 0
    assert listed() == [("claude", "opus", "high"), ("codex", "gpt-6", "")]
    capsys.readouterr()
    assert main(["roster", "list"]) == 0
    assert "claude/opus#high,codex/gpt-6" in capsys.readouterr().out
    assert main(["roster", "update", "worker", "harness=claude#low"]) == 0
    assert listed() == [("claude", "", "low")]
    # A bare model, and a bare id, keep the entry's effort.
    assert main(["roster", "update", "worker", "model=sonnet"]) == 0
    assert listed() == [("claude", "sonnet", "low")]
    assert main(["roster", "update", "worker", "harness=grok"]) == 0
    assert listed() == [("grok", "sonnet", "low")]
    assert main(["roster", "update", "worker", "model=opus#max"]) == 0
    assert listed() == [("grok", "opus", "max")]
    before = (store_root() / "mapping.toml").read_bytes()
    capsys.readouterr()
    assert main(["roster", "update", "worker", "harness=claude/opus#hi!gh"]) == 1
    assert "foil: invalid effort 'hi!gh'" in capsys.readouterr().err
    assert (store_root() / "mapping.toml").read_bytes() == before


def test_an_effort_its_preset_cannot_pass_warns_and_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _add_role(repo, "worker", "fake")
    capsys.readouterr()
    assert main(["roster", "update", "worker", "harness=fake/a#high"]) == 0
    warning = "foil: warning: harness 'fake' takes no effort; 'high' is ignored\n"
    assert warning in capsys.readouterr().err
    _launch(monkeypatch)
    assert main(["seat", "spawn", "lead"]) == 0
    capsys.readouterr()
    assert main(["seat", "spawn", "worker", "--name", "worker"]) == 0
    assert warning in capsys.readouterr().err
    assert load_registry(repo)["seats"]["worker"]["effort"] == "high"


def test_spawn_records_the_entry_s_effort_and_resume_keeps_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    _worker(repo, [("claude", "sonnet", "high")])
    assert load_registry(repo)["seats"]["worker"]["effort"] == "high"
    plan = _plan(repo, "worker")
    for kind in ("start", "turn"):
        assert _after(plan[kind], "--effort") == "high"
    capsys.readouterr()
    assert main(["seat", "list"]) == 0
    line = [row for row in capsys.readouterr().out.splitlines() if row.startswith("worker\t")]
    assert line and "\tclaude/sonnet#high\t" in line[0]
    assert main(["seat", "list", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert [row["effort"] for row in rows if row["name"] == "worker"] == ["high"]
    # The role list changes. Resume launches on what the seat recorded.
    _entries(repo, "worker", [("claude", "sonnet", "")])
    _started(repo, "worker")
    assert main(["seat", "resume", "worker"]) == 0
    assert _after(_plan(repo, "worker")["turn"], "--effort") == "high"


def test_an_entry_with_no_effort_passes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    _worker(repo, [("claude", "sonnet", "")])
    plan = _plan(repo, "worker")
    assert "--effort" not in plan["start"] and "--effort" not in plan["turn"]
    assert load_registry(repo)["seats"]["worker"]["effort"] == ""


def test_a_fleet_override_row_carries_its_effort(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    _add_role(repo, "worker", "claude")
    overrides = foil_root(repo) / "fleets" / "main" / "overrides.toml"
    overrides.parent.mkdir(parents=True, exist_ok=True)
    overrides.write_text(
        '[[override]]\nrole = "worker"\nharness = "codex"\nmodel = "gpt-6"\neffort = "low"\n',
        encoding="utf-8",
    )
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["seat", "spawn", "worker", "--name", "worker"]) == 0
    seat = load_registry(repo)["seats"]["worker"]
    assert (seat["harness"], seat["model"], seat["effort"]) == ("codex", "gpt-6", "low")
    assert "model_reasoning_effort=low" in _plan(repo, "worker")["start"]
    # An older model-only row replaces only the model of the mapping's one entry.
    _entries(repo, "worker", [("claude", "sonnet", "high")])
    overrides.write_text('[[override]]\nrole = "worker"\nmodel = "opus"\n', encoding="utf-8")
    assert main(["seat", "spawn", "worker", "--name", "second"]) == 0
    seat = load_registry(repo)["seats"]["second"]
    assert (seat["harness"], seat["model"], seat["effort"]) == ("claude", "opus", "high")
    # A fallback reads those rows the same way: each keeps the entry's effort
    # unless it sets its own.
    overrides.write_text(
        '[[override]]\nrole = "worker"\nmodel = "opus"\n'
        '[[override]]\nrole = "worker"\nmodel = "haiku"\n'
        '[[override]]\nrole = "worker"\nmodel = "sonnet"\neffort = "low"\n',
        encoding="utf-8",
    )
    entries = [{"id": "claude", "model": "sonnet", "effort": "high"}]
    found = fallback_models(repo, "worker", entries, "claude", "opus", "main")
    assert found == [{"model": "haiku", "effort": "high"}, {"model": "sonnet", "effort": "low"}]


def test_seat_model_sets_or_keeps_the_effort(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    _worker(repo, [("claude", "sonnet", "high")])
    _started(repo, "worker")
    _alive(monkeypatch)
    capsys.readouterr()
    assert main(["seat", "model", "worker", "opus"]) == 0
    assert capsys.readouterr().out == "foil: seat 'worker' model claude/opus#high\n"
    assert load_registry(repo)["seats"]["worker"]["effort"] == "high"
    assert _after(_plan(repo, "worker")["turn"], "--effort") == "high"
    assert main(["seat", "model", "worker", "opus#low"]) == 0
    seat = load_registry(repo)["seats"]["worker"]
    assert (seat["model"], seat["effort"]) == ("opus", "low")
    plan = _plan(repo, "worker")
    assert _after(plan["turn"], "--effort") == "low" and _after(plan["turn"], "--model") == "opus"
    capsys.readouterr()
    assert main(["seat", "model", "worker", "opus#low"]) == 0
    assert capsys.readouterr().out == "foil: seat 'worker' is already on claude/opus#low\n"
    assert main(["seat", "model", "worker", "opus#lo w"]) == 1


def test_a_dead_seat_s_new_effort_is_what_resume_launches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    _worker(repo, [("claude", "sonnet", "high")])
    _started(repo, "worker")
    assert main(["seat", "model", "worker", "sonnet#low"]) == 0
    assert load_registry(repo)["seats"]["worker"]["effort"] == "low"
    assert main(["seat", "resume", "worker"]) == 0
    assert _after(_plan(repo, "worker")["turn"], "--effort") == "low"


def test_an_alive_seat_s_renew_plan_carries_the_effort(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    _worker(repo, [("claude", "sonnet", "high")])
    _handoff(repo, "worker")
    _alive(monkeypatch)
    assert main(["seat", "renew", "worker", "--harness", "claude/opus#max"]) == 0
    plan = _plan(repo, "worker")
    assert _after(plan["start"], "--effort") == "max" and _after(plan["start"], "--model") == "opus"
    assert (fleet_dir(repo) / "run" / "turns" / "worker.renew").is_file()


def test_renew_keeps_the_effort_on_its_own_harness_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    _worker(repo, [("claude", "sonnet", "high")])
    _handoff(repo, "worker")

    def seat() -> tuple[str, str, str]:
        record = load_registry(repo)["seats"]["worker"]
        return record["harness"], record["model"], record["effort"]

    assert main(["seat", "renew", "worker", "--harness", "claude/opus"]) == 0
    assert seat() == ("claude", "opus", "high")
    assert _after(_plan(repo, "worker")["start"], "--effort") == "high"
    assert main(["seat", "renew", "worker", "--harness", "codex/gpt-6"]) == 0
    assert seat() == ("codex", "gpt-6", "")
    assert not any("model_reasoning_effort" in t for t in _plan(repo, "worker")["start"])
    assert main(["seat", "renew", "worker", "--harness", "claude/opus#max"]) == 0
    assert seat() == ("claude", "opus", "max")
    # With no --harness, renew takes the role's next entry, effort included.
    assert main(["seat", "renew", "worker"]) == 0
    assert seat() == ("claude", "sonnet", "high")


def test_a_fallback_runs_at_its_own_entry_s_effort(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    entries = [
        {"id": "claude", "model": "sonnet", "effort": "high"},
        {"id": "claude", "model": "opus", "effort": ""},
        {"id": "claude", "model": "haiku", "effort": "low"},
    ]
    root = Path("/nonexistent")
    found = fallback_models(root, "worker", entries, "claude", "sonnet")
    # The levels depend on the model, so an entry with no effort passes none.
    assert found == [{"model": "opus", "effort": ""}, {"model": "haiku", "effort": "low"}]
    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    _worker(
        repo, [("claude", "sonnet", "high"), ("claude", "opus", ""), ("claude", "haiku", "low")]
    )
    fallback = _plan(repo, "worker")["fallback"]
    assert [(item["model"], _after(item["turn"], "--effort")) for item in fallback] == [
        ("opus", None),
        ("haiku", "low"),
    ]
    assert {key for item in fallback for key in item} == {"model", "start", "turn"}


def test_the_bridge_shows_and_keeps_an_entry_s_effort(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from foil_bridge.controls import next_roles
    from foil_bridge.pages import _fleet_controls
    from foil_bridge.settings import field_text

    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    _add_role(repo, "worker", "claude")
    _entries(repo, "worker", [("claude", "opus", "high")])
    assert main(["seat", "spawn", "lead"]) == 0
    rows = {row["role"]: row for row in next_roles(repo, "main")}
    assert (rows["worker"]["model"], rows["worker"]["effort"]) == ("opus", "high")
    model = {
        "crumbs": [{"label": "home"}, {"label": "project"}, {"label": "main"}],
        "paused": False,
        "pause_confirm": False,
        "roles": [rows["worker"]],
    }
    assert "claude / opus, high effort" in _fleet_controls(model, "token")
    # The settings form writes back the list it shows, so the effort stays.
    row = {"harness": [{"id": "claude", "model": "opus", "effort": "high"}]}
    assert field_text(row, "harness") == "claude/opus#high"
    assert field_text(row, "model") == "opus#high"
