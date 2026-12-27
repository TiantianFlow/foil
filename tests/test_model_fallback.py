"""A seat's plan carries the models a failed turn falls back to (F48)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from foil.cli import main
from foil.presets import fallback_models
from foil.runner import load_plan
from foil.store import fleet_dir
from tests.test_seat_model import _started
from tests.test_seat_renew import _alive
from tests.test_spawn import _add_role, _launch, _repo, _set_entries


def _plan_path(repo: Path, name: str) -> Path:
    return fleet_dir(repo) / "run" / "plans" / f"{name}.json"


def _fallback(repo: Path, name: str) -> list[str]:
    plan = load_plan(_plan_path(repo, name))
    for item in plan["fallback"]:
        for kind in ("start", "turn"):
            assert item[kind][item[kind].index("--model") + 1] == item["model"]
    return [item["model"] for item in plan["fallback"]]


def test_the_fallback_follows_the_seat_s_entry_and_keeps_its_harness() -> None:
    entries = [
        {"id": "claude", "model": "opus"},
        {"id": "codex", "model": "gpt-6"},
        {"id": "claude", "model": "sonnet"},
        {"id": "claude", "model": "haiku"},
        {"id": "claude", "model": "opus"},
    ]
    root = Path("/nonexistent")

    def pick(harness: str, model: str) -> list[str]:
        found = fallback_models(root, "worker", entries, harness, model)
        return [item["model"] for item in found]

    assert pick("claude", "opus") == ["sonnet", "haiku"]
    assert pick("claude", "sonnet") == ["haiku", "opus"]
    assert pick("codex", "gpt-6") == []
    # A model the list does not hold, as after foil seat model, falls back in list order.
    assert pick("claude", "fable") == ["opus", "sonnet", "haiku"]


def test_spawn_writes_the_rest_of_the_list_on_the_seat_s_harness(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    _add_role(repo, "worker", "claude")
    _set_entries(
        repo, "worker", [("claude", "opus"), ("codex", "gpt-6"), ("claude", "sonnet")]
    )
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["seat", "spawn", "worker", "--name", "w1"]) == 0
    assert main(["seat", "spawn", "worker", "--name", "w2"]) == 0
    assert main(["seat", "spawn", "worker", "--name", "w3"]) == 0
    assert load_plan(_plan_path(repo, "w1"))["model"] == "opus"
    assert _fallback(repo, "w1") == ["sonnet"]
    assert _fallback(repo, "w2") == []
    assert _fallback(repo, "w3") == ["opus"]


def test_a_one_entry_role_has_no_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    _add_role(repo, "worker", "claude")
    _set_entries(repo, "worker", [("claude", "sonnet")])
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["seat", "spawn", "worker", "--name", "w1"]) == 0
    assert _fallback(repo, "w1") == []


def test_the_fleet_s_rows_replace_the_list_for_the_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    _add_role(repo, "worker", "claude")
    _set_entries(repo, "worker", [("claude", "sonnet")])
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["roster", "update", "worker", "harness=claude/opus,claude/haiku"]) == 0
    assert main(["seat", "spawn", "worker", "--name", "w1"]) == 0
    assert load_plan(_plan_path(repo, "w1"))["model"] == "opus"
    assert _fallback(repo, "w1") == ["haiku"]


def test_a_model_swap_makes_the_new_model_the_seat_s_own(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    _add_role(repo, "worker", "claude")
    _set_entries(repo, "worker", [("claude", "sonnet"), ("claude", "opus")])
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["seat", "spawn", "worker", "--name", "worker"]) == 0
    assert _fallback(repo, "worker") == ["opus"]
    _started(repo, "worker")
    _alive(monkeypatch)
    assert main(["seat", "model", "worker", "opus"]) == 0
    plan = json.loads(_plan_path(repo, "worker").read_text(encoding="utf-8"))
    assert plan["model"] == "opus"
    assert _fallback(repo, "worker") == ["sonnet"]
