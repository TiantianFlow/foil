"""Commit attribution: the seat hook, the off flag, and the init line."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from foil.cli import main
from foil.guard import COAUTHOR, hook_environment
from foil.project import foil_root, store_root
from tests.test_slice_b import _repo
from tests.test_spawn import _launch


def _git(env: dict[str, str], cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True)


@pytest.fixture
def seat(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, dict[str, str]]:
    repo = _repo(tmp_path, monkeypatch)
    env = {
        **os.environ,
        "FOIL_SEAT_ID": "implementer-1",
        "GIT_AUTHOR_NAME": "Foil Test",
        "GIT_AUTHOR_EMAIL": "foil-test@localhost",
        "GIT_COMMITTER_NAME": "Foil Test",
        "GIT_COMMITTER_EMAIL": "foil-test@localhost",
    }
    env.pop("FOIL_WORKTREE", None)
    env.update(hook_environment(repo, repo, ""))
    return repo, env


def _commit(repo: Path, env: dict[str, str], message: str) -> None:
    (repo / "notes.txt").write_text(message + "\n", encoding="utf-8")
    assert _git(env, repo, "add", "notes.txt").returncode == 0
    done = _git(env, repo, "commit", "-m", message)
    assert done.returncode == 0, done.stderr


def _body(repo: Path, env: dict[str, str]) -> str:
    return _git(env, repo, "log", "-1", "--format=%B").stdout


def test_a_seat_commit_includes_the_foil_trailer(seat: tuple[Path, dict[str, str]]) -> None:
    repo, env = seat
    _commit(repo, env, "add notes")
    assert COAUTHOR in _body(repo, env).splitlines()


def test_a_caller_outside_the_fleet_does_not_get_the_trailer(
    seat: tuple[Path, dict[str, str]],
) -> None:
    repo, env = seat
    outside = {
        key: value
        for key, value in env.items()
        if not key.startswith(("GIT_CONFIG", "FOIL_"))
    }
    _commit(repo, outside, "the human's own commit")
    assert COAUTHOR not in _body(repo, outside)


def test_the_off_flag_omits_the_trailer(seat: tuple[Path, dict[str, str]]) -> None:
    repo, env = seat
    path = store_root() / "attribution.json"
    path.write_text(json.dumps({"stop": True}), encoding="utf-8")
    _commit(repo, env, "add notes")
    assert COAUTHOR not in _body(repo, env)


def test_the_off_flag_holds_for_a_relative_home_in_another_directory(
    seat: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    repo, env = seat
    path = store_root() / "attribution.json"
    path.write_text(json.dumps({"stop": True}), encoding="utf-8")
    _commit(repo, env, "base notes")
    other = tmp_path / "seat"
    subprocess.run(
        ["git", "worktree", "add", "--quiet", str(other), "HEAD"],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    env = {**env, "FOIL_HOME": "relative-store", **hook_environment(repo, other, str(other))}
    (other / "more.txt").write_text("from worktree\n", encoding="utf-8")
    assert _git(env, other, "add", "more.txt").returncode == 0
    done = _git(env, other, "commit", "-m", "from worktree")
    assert done.returncode == 0, done.stderr
    assert COAUTHOR not in _git(env, other, "log", "-1", "--format=%B").stdout


def test_the_trailer_is_not_added_twice(seat: tuple[Path, dict[str, str]]) -> None:
    repo, env = seat
    _commit(repo, env, f"add notes\n\n{COAUTHOR}")
    assert _body(repo, env).splitlines().count(COAUTHOR) == 1


def test_init_prints_how_to_turn_attribution_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = tmp_path / "project"
    repo.mkdir()
    subprocess.run(["git", "init", "--quiet", str(repo)], check=True, capture_output=True)
    monkeypatch.chdir(repo)
    assert main(["init"]) == 0
    lines = capsys.readouterr().out.splitlines()
    path = store_root() / "attribution.json"
    expected = (
        "For the human: launched seats add Co-authored-by: Foil "
        "<177855728+TiantianFlow@users.noreply.github.com> to their commits. "
        f'To turn this off, set "stop": true in {path}.'
    )
    assert expected in lines
    assert lines[-2] == expected
    assert lines[-1].startswith("Read ")
    assert any("GitHub star" in line for line in lines)
    path.write_text(json.dumps({"stop": True}), encoding="utf-8")
    assert main(["init"]) == 0
    again = capsys.readouterr().out.splitlines()
    assert expected not in again


def test_spawn_stores_an_absolute_foil_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "project"
    repo.mkdir()
    subprocess.run(["git", "init", "--quiet", str(repo)], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(repo), "commit", "--allow-empty", "-m", "base"],
        check=True,
        capture_output=True,
        env={
            **os.environ,
            "GIT_AUTHOR_NAME": "Foil Test",
            "GIT_AUTHOR_EMAIL": "foil-test@localhost",
            "GIT_COMMITTER_NAME": "Foil Test",
            "GIT_COMMITTER_EMAIL": "foil-test@localhost",
        },
    )
    monkeypatch.chdir(repo)
    monkeypatch.setenv("FOIL_HOME", "relative-store")
    assert main(["init"]) == 0
    resolved = (repo / "relative-store").resolve()
    calls = _launch(monkeypatch)
    assert main(["seat", "spawn", "lead"]) == 0
    plan = json.loads(
        (foil_root(repo) / "fleets" / "main" / "run" / "plans" / "lead.json").read_text(
            encoding="utf-8"
        )
    )
    assert calls
    assert plan["env"]["FOIL_HOME"] == str(resolved)
    assert Path(plan["env"]["FOIL_HOME"]).is_absolute()
