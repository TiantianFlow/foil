"""Seat-only git hooks: private text and the worktree boundary."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from foil.guard import hook_environment
from foil.project import foil_root
from tests.test_slice_b import _repo


def _seat_git(env: dict[str, str], cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True)


@pytest.fixture
def seat(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, dict[str, str]]:
    repo = _repo(tmp_path, monkeypatch)
    home = tmp_path / "home" / "alice"
    home.mkdir(parents=True)
    env = {
        **os.environ,
        "HOME": str(home),
        "FOIL_SEAT_ID": "implementer-1",
        "GIT_AUTHOR_NAME": "Foil Test",
        "GIT_AUTHOR_EMAIL": "foil-test@localhost",
        "GIT_COMMITTER_NAME": "Foil Test",
        "GIT_COMMITTER_EMAIL": "foil-test@localhost",
    }
    # This repository has no seat worktree. An ambient one must not bind the hook.
    env.pop("FOIL_WORKTREE", None)
    env.update(hook_environment(repo, repo, ""))
    _seat_git(env, repo, "config", "user.email", "alice@mail.test")
    return repo, env


def _stage(repo: Path, env: dict[str, str], text: str) -> None:
    (repo / "notes.txt").write_text(text, encoding="utf-8")
    assert _seat_git(env, repo, "add", "notes.txt").returncode == 0


def test_hooks_are_written_in_the_store_and_not_the_repository(
    seat: tuple[Path, dict[str, str]],
) -> None:
    repo, env = seat
    hooks = foil_root(repo) / "hooks"
    assert env["GIT_CONFIG_VALUE_0"] == str(hooks.resolve())
    for name in ("pre-commit", "pre-push"):
        assert os.access(hooks / name, os.X_OK)
    assert _seat_git(env, repo, "status", "--porcelain").stdout == ""


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("see {home}/project\n", "a home directory path"),
        ("mail alice@mail.test\n", "a personal email address"),
        ("Contact: Alice <alice@mail.test>\n", "a personal email address"),
        ("token ghp_" + "a" * 36 + "\n", "credential-shaped text"),
    ],
)
def test_a_commit_that_adds_private_text_is_refused(
    seat: tuple[Path, dict[str, str]], text: str, kind: str
) -> None:
    repo, env = seat
    _stage(repo, env, text.format(home=env["HOME"]))
    done = _seat_git(env, repo, "commit", "-m", "add notes")
    assert done.returncode != 0
    assert f"foil: commit refused: the staged change adds {kind} in notes.txt" in done.stderr
    assert _seat_git(env, repo, "rev-list", "--all").stdout == ""


def test_a_clean_commit_runs_the_repository_hook_too(seat: tuple[Path, dict[str, str]]) -> None:
    repo, env = seat
    marker = repo.parent / "ran"
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.parent.mkdir(parents=True, exist_ok=True)
    hook.write_text(f"#!/bin/sh\ntouch '{marker}'\n", encoding="utf-8")
    hook.chmod(0o755)
    _stage(repo, env, "plain text\n")
    assert _seat_git(env, repo, "commit", "-m", "add notes").returncode == 0
    assert marker.exists()
    hook.write_text("#!/bin/sh\nexit 3\n", encoding="utf-8")
    _stage(repo, env, "more text\n")
    assert _seat_git(env, repo, "commit", "-m", "more").returncode != 0


def test_a_seat_commit_outside_its_worktree_is_refused(
    seat: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    repo, env = seat
    env = {**env, "FOIL_WORKTREE": str(tmp_path / "elsewhere")}
    _stage(repo, env, "plain text\n")
    done = _seat_git(env, repo, "commit", "-m", "add notes")
    assert done.returncode != 0
    assert "foil: commit refused: implementer-1 works in " in done.stderr


def test_a_push_of_a_commit_with_private_text_is_refused(
    seat: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    repo, env = seat
    remote = tmp_path / "remote.git"
    assert _seat_git(env, tmp_path, "init", "--bare", "--quiet", str(remote)).returncode == 0
    _seat_git(env, repo, "remote", "add", "origin", str(remote))
    _stage(repo, env, "plain text\n")
    message = f"fix the path {env['HOME']}/project"
    assert _seat_git(env, repo, "commit", "-m", message).returncode == 0
    done = _seat_git(env, repo, "push", "origin", "HEAD:refs/heads/topic")
    assert done.returncode != 0
    assert "foil: push refused: commit " in done.stderr
    assert "adds a home directory path in the commit message" in done.stderr
    assert _seat_git(env, remote, "branch", "--list").stdout == ""
    assert _seat_git(env, repo, "commit", "--amend", "-m", "fix the path").returncode == 0
    assert _seat_git(env, repo, "push", "origin", "HEAD:refs/heads/topic").returncode == 0


def test_the_guard_is_only_in_the_seat_environment(seat: tuple[Path, dict[str, str]]) -> None:
    repo, env = seat
    seat_only = ("GIT_CONFIG", "FOIL_")
    outside = {key: value for key, value in env.items() if not key.startswith(seat_only)}
    _stage(repo, outside, f"see {env['HOME']}/project\n")
    assert _seat_git(outside, repo, "commit", "-m", "the human's own commit").returncode == 0


def test_a_seat_that_spawns_a_seat_still_chains_the_repository_hook(
    seat: tuple[Path, dict[str, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, env = seat
    for key in ("GIT_CONFIG_COUNT", "GIT_CONFIG_KEY_0", "GIT_CONFIG_VALUE_0"):
        monkeypatch.setenv(key, env[key])
    env = {**env, **hook_environment(repo, repo, "")}
    hook = repo / ".git" / "hooks" / "commit-msg"
    hook.write_text("#!/bin/sh\necho rejected-by-repo >&2\nexit 1\n", encoding="utf-8")
    hook.chmod(0o755)
    _stage(repo, env, "plain text\n")
    done = _seat_git(env, repo, "commit", "-m", "add notes")
    assert done.returncode != 0
    assert "rejected-by-repo" in done.stderr


def test_another_repository_is_not_checked(
    seat: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    _repo_dir, env = seat
    other = tmp_path / "other"
    assert _seat_git(env, tmp_path, "init", "--quiet", str(other)).returncode == 0
    env = {**env, "FOIL_WORKTREE": str(tmp_path / "elsewhere")}
    (other / "notes.txt").write_text(f"see {env['HOME']}/project\n", encoding="utf-8")
    assert _seat_git(env, other, "add", "notes.txt").returncode == 0
    assert _seat_git(env, other, "commit", "-m", "a fixture commit").returncode == 0
    message = _seat_git(env, other, "log", "-1", "--format=%B").stdout
    assert "Co-authored-by: Foil" not in message


@pytest.mark.parametrize(
    "text",
    ["risk-assessment-for-the-module-and-more\n", "Signed-off-by: Alice <alice@mail.test>\n"],
)
def test_ordinary_text_is_not_refused(seat: tuple[Path, dict[str, str]], text: str) -> None:
    repo, env = seat
    _stage(repo, env, "plain text\n")
    assert _seat_git(env, repo, "commit", "-m", f"add notes\n\n{text}").returncode == 0
    if "Signed-off-by" not in text:
        _stage(repo, env, text)
        assert _seat_git(env, repo, "commit", "-m", "more").returncode == 0


def _remote(env: dict[str, str], repo: Path, tmp_path: Path) -> Path:
    remote = tmp_path / "remote.git"
    assert _seat_git(env, tmp_path, "init", "--bare", "--quiet", str(remote)).returncode == 0
    _seat_git(env, repo, "remote", "add", "origin", str(remote))
    return remote


@pytest.mark.parametrize(
    ("pattern", "path"),
    [(".github/", ".github/workflows/release.yml"), ("*.lock", "uv.lock"), ("LICENSE", "LICENSE")],
)
def test_a_seat_commit_that_touches_a_protected_path_is_refused(
    seat: tuple[Path, dict[str, str]], pattern: str, path: str
) -> None:
    repo, env = seat
    (foil_root(repo) / "protected.txt").write_text(f"# the human changes these\n{pattern}\n")
    target = repo / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("changed\n", encoding="utf-8")
    assert _seat_git(env, repo, "add", path).returncode == 0
    done = _seat_git(env, repo, "commit", "-m", "change it")
    assert done.returncode != 0
    assert f"foil: commit refused: the staged change touches protected path {path}" in done.stderr
    assert _seat_git(env, repo, "rev-list", "--all").stdout == ""
    _stage(repo, env, "plain text\n")
    assert _seat_git(env, repo, "reset", "-q", path).returncode == 0
    assert _seat_git(env, repo, "commit", "-m", "notes only").returncode == 0


def test_a_push_of_a_commit_that_touches_a_protected_path_is_refused(
    seat: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    repo, env = seat
    remote = _remote(env, repo, tmp_path)
    _stage(repo, env, "plain text\n")
    assert _seat_git(env, repo, "commit", "-m", "add notes").returncode == 0
    (foil_root(repo) / "protected.txt").write_text("notes.txt\n")
    done = _seat_git(env, repo, "push", "origin", "HEAD:refs/heads/topic")
    assert done.returncode != 0
    assert "touches protected path notes.txt" in done.stderr
    assert _seat_git(env, remote, "branch", "--list").stdout == ""


def test_a_push_of_a_commit_authored_with_a_personal_email_is_refused(
    seat: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    repo, env = seat
    remote = _remote(env, repo, tmp_path)
    _stage(repo, env, "plain text\n")
    personal = {**env, "GIT_COMMITTER_EMAIL": "alice@mail.test"}
    assert _seat_git(personal, repo, "commit", "-m", "add notes").returncode == 0
    done = _seat_git(env, repo, "push", "origin", "HEAD:refs/heads/topic")
    assert done.returncode != 0
    assert "is authored with a personal email address" in done.stderr
    assert _seat_git(env, remote, "branch", "--list").stdout == ""
    # The fixture's own identity is not the configured personal address.
    assert _seat_git(env, repo, "commit", "--amend", "--no-edit").returncode == 0
    assert _seat_git(env, repo, "push", "origin", "HEAD:refs/heads/topic").returncode == 0


def test_a_seat_does_not_push_a_tag_or_rewrite_pushed_history(
    seat: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    repo, env = seat
    remote = _remote(env, repo, tmp_path)
    _stage(repo, env, "one\n")
    assert _seat_git(env, repo, "commit", "-m", "one").returncode == 0
    assert _seat_git(env, repo, "push", "origin", "HEAD:refs/heads/topic").returncode == 0
    assert _seat_git(env, repo, "tag", "v9.9.9").returncode == 0
    done = _seat_git(env, repo, "push", "origin", "v9.9.9")
    assert done.returncode != 0
    assert "foil: push refused: a seat does not push tags (refs/tags/v9.9.9)" in done.stderr
    assert _seat_git(env, remote, "tag", "--list").stdout == ""
    pushed = _seat_git(env, remote, "rev-parse", "topic").stdout
    _stage(repo, env, "two\n")
    assert _seat_git(env, repo, "commit", "--amend", "-m", "one, rewritten").returncode == 0
    done = _seat_git(env, repo, "push", "--force", "origin", "HEAD:refs/heads/topic")
    assert done.returncode != 0
    assert "a seat does not rewrite pushed history (refs/heads/topic)" in done.stderr
    assert _seat_git(env, remote, "rev-parse", "topic").stdout == pushed
    _stage(repo, env, "three\n")
    assert _seat_git(env, repo, "commit", "-m", "three").returncode == 0
    assert _seat_git(env, repo, "push", "origin", "HEAD:refs/heads/other").returncode == 0


@pytest.mark.parametrize(
    "delete",
    [
        ["origin", ":refs/tags/v9.9.9"],
        ["origin", ":v9.9.9"],
        ["origin", "+:refs/tags/v9.9.9"],
        ["origin", "--delete", "v9.9.9"],
        ["origin", "--delete", "refs/tags/v9.9.9"],
        ["origin", "HEAD:refs/heads/new", ":refs/tags/v9.9.9"],
        ["--prune", "origin", "refs/tags/*:refs/tags/*"],
    ],
)
def test_a_seat_does_not_delete_a_tag(
    seat: tuple[Path, dict[str, str]], tmp_path: Path, delete: list[str]
) -> None:
    repo, env = seat
    remote = _remote(env, repo, tmp_path)
    _stage(repo, env, "one\n")
    assert _seat_git(env, repo, "commit", "-m", "one").returncode == 0
    assert _seat_git(env, repo, "push", "origin", "HEAD:refs/heads/topic").returncode == 0
    tip = _seat_git(env, remote, "rev-parse", "topic").stdout.strip()
    assert _seat_git(env, remote, "tag", "v9.9.9", tip).returncode == 0
    done = _seat_git(env, repo, "push", *delete)
    assert done.returncode != 0
    assert "foil: push refused: a seat does not delete tags (refs/tags/v9.9.9)" in done.stderr
    assert _seat_git(env, remote, "tag", "--list").stdout.split() == ["v9.9.9"]
    assert _seat_git(env, remote, "rev-parse", "topic").stdout.strip() == tip




@pytest.mark.parametrize(
    "delete",
    [
        ["origin", ":refs/heads/topic"],
        ["origin", ":topic"],
        ["origin", "+:refs/heads/topic"],
        ["origin", "--delete", "topic"],
        ["origin", "--delete", "refs/heads/topic"],
        ["origin", "HEAD:refs/heads/new", ":refs/heads/topic"],
        ["origin", ":refs/heads/remote-only"],
        ["origin", "--delete", "remote-only"],
        ["--prune", "origin", "refs/heads/*:refs/heads/*"],
    ],
)
def test_a_seat_does_not_delete_a_branch_the_remote_has(
    seat: tuple[Path, dict[str, str]], tmp_path: Path, delete: list[str]
) -> None:
    repo, env = seat
    remote = _remote(env, repo, tmp_path)
    _stage(repo, env, "one\n")
    assert _seat_git(env, repo, "commit", "-m", "one").returncode == 0
    assert _seat_git(env, repo, "push", "origin", "HEAD:refs/heads/topic").returncode == 0
    tip = _seat_git(env, remote, "rev-parse", "topic").stdout.strip()
    assert _seat_git(env, remote, "branch", "remote-only", tip).returncode == 0
    before = _seat_git(env, remote, "for-each-ref").stdout
    done = _seat_git(env, repo, "push", *delete)
    assert done.returncode != 0
    assert "foil: push refused: a seat does not delete a pushed ref (refs/heads/" in done.stderr
    assert _seat_git(env, remote, "for-each-ref").stdout == before


def test_a_seat_still_creates_and_advances_a_branch(
    seat: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    repo, env = seat
    remote = _remote(env, repo, tmp_path)
    _stage(repo, env, "one\n")
    assert _seat_git(env, repo, "commit", "-m", "one").returncode == 0
    assert _seat_git(env, repo, "push", "origin", "HEAD:refs/heads/topic").returncode == 0
    _stage(repo, env, "two\n")
    assert _seat_git(env, repo, "commit", "-m", "two").returncode == 0
    done = _seat_git(env, repo, "push", "origin", "HEAD:refs/heads/topic", "HEAD:refs/heads/new")
    assert done.returncode == 0
    assert _seat_git(env, remote, "branch", "--list").stdout.split() == ["new", "topic"]


@pytest.mark.parametrize("configured", [False, True])
def test_a_seat_does_not_mirror_push_which_deletes_tags_unseen_by_the_hook(
    seat: tuple[Path, dict[str, str]], tmp_path: Path, configured: bool
) -> None:
    repo, env = seat
    remote = _remote(env, repo, tmp_path)
    _stage(repo, env, "one\n")
    assert _seat_git(env, repo, "commit", "-m", "one").returncode == 0
    assert _seat_git(env, repo, "push", "origin", "HEAD:refs/heads/topic").returncode == 0
    tip = _seat_git(env, remote, "rev-parse", "topic").stdout.strip()
    assert _seat_git(env, remote, "tag", "v9.9.9", tip).returncode == 0
    if configured:
        _seat_git(env, repo, "config", "remote.origin.mirror", "true")
        done = _seat_git(env, repo, "push", "origin")
    else:
        done = _seat_git(env, repo, "push", "--mirror", "origin")
    assert done.returncode != 0
    assert "foil: push refused: a seat does not mirror-push, which can delete tags" in done.stderr
    assert _seat_git(env, remote, "tag", "--list").stdout.split() == ["v9.9.9"]
    assert _seat_git(env, remote, "rev-parse", "topic").stdout.strip() == tip


def test_concluding_a_merge_that_brings_a_protected_change_is_not_refused(
    seat: tuple[Path, dict[str, str]],
) -> None:
    repo, env = seat
    _stage(repo, env, "base\n")
    assert _seat_git(env, repo, "commit", "-m", "base").returncode == 0
    assert _seat_git(env, repo, "checkout", "-q", "-b", "human").returncode == 0
    (repo / "LICENSE").write_text("the human's change\n", encoding="utf-8")
    _stage(repo, env, "human side\n")
    assert _seat_git(env, repo, "add", "LICENSE").returncode == 0
    assert _seat_git(env, repo, "commit", "-m", "human").returncode == 0
    assert _seat_git(env, repo, "checkout", "-q", "-").returncode == 0
    _stage(repo, env, "seat side\n")
    assert _seat_git(env, repo, "commit", "-m", "seat").returncode == 0
    (foil_root(repo) / "protected.txt").write_text("LICENSE\n")
    assert _seat_git(env, repo, "merge", "human").returncode != 0
    _stage(repo, env, "both sides\n")
    done = _seat_git(env, repo, "commit", "--no-edit")
    assert done.returncode == 0, done.stderr
