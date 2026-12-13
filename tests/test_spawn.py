"""Slice D: spawn names, worktrees, runner plans, and identity."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from foil.cli import main
from foil.errors import FoilError
from foil.lifecycle import _git, _refused_worktree
from foil.presets import BUILTIN_IDS, load_preset, system_slot
from foil.project import foil_root, store_root
from foil.store import load_registry, save_registry
from foil.tmux import TmuxController, TmuxError, TmuxTarget
from tests.test_init import _identity_environ, _init_git_repository


def _repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    repo = tmp_path / "project"
    repo.mkdir()
    _init_git_repository(repo)
    monkeypatch.chdir(repo)
    assert main(["init"]) == 0
    return repo


def _commit(repo: Path) -> None:
    subprocess.run(
        ["git", "-C", str(repo), "commit", "--allow-empty", "-m", "base"],
        check=True,
        capture_output=True,
        text=True,
        env=_identity_environ(),
    )


def _launch(monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    calls: list[dict] = []
    counter = {"n": 20}

    def launch(self: TmuxController, **kwargs: object) -> TmuxTarget:
        del self
        calls.append(kwargs)
        counter["n"] += 1
        return TmuxTarget(
            session_name=str(kwargs["session_name"]),
            window_name=str(kwargs["window_name"]),
            session_id="$1",
            window_id=f"@{counter['n']}",
        )

    monkeypatch.setattr("foil.lifecycle.TmuxController.launch", launch)
    return calls


def _mail(repo: Path, seat: str) -> list[Path]:
    directory = foil_root(repo) / "fleets" / "main" / "board" / "mail" / seat
    return sorted(directory.glob("*.md")) if directory.is_dir() else []


def _set_entries(repo: Path, role: str, entries: list[tuple[str, str]]) -> None:
    from foil.presets import read_maps, save_maps

    maps = [item for item in read_maps(repo) if item["role"] != role]
    for harness, model in entries:
        maps.append({"role": role, "id": harness, "model": model})
    save_maps(repo, maps)


def _set_persona(repo: Path, role: str, persona: str) -> None:
    from foil.presets import read_roles, save_roles

    roles = read_roles(repo) or []
    for item in roles:
        if item["id"] == role:
            item["persona"] = persona
    save_roles(repo, roles)


def _set_worktree(repo: Path, role: str, value: bool) -> None:
    from foil.presets import read_roles, save_roles

    roles = read_roles(repo) or []
    for item in roles:
        if item["id"] == role:
            item["worktree"] = value
    save_roles(repo, roles)


def _add_role(
    repo: Path,
    role: str,
    harness: str,
    *,
    model: str = "",
    worktree: bool = False,
    persona: str = "personas/implementer.md",
) -> None:
    from foil.presets import read_maps, read_roles, save_maps, save_roles

    roles = list(read_roles(repo) or [])
    roles.append(
        {
            "id": role,
            "description": "",
            "persona": persona,
            "worktree": worktree,
            "permission": "auto",
        }
    )
    save_roles(repo, roles)
    maps = list(read_maps(repo))
    maps.append({"role": role, "id": harness, "model": model})
    save_maps(repo, maps)


def test_spawn_rejects_a_missing_persona_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _set_persona(repo, "lead", "personas/verfier.md")
    capsys.readouterr()
    assert main(["seat", "spawn", "lead"]) == 1
    captured = capsys.readouterr()
    assert captured.err == "foil: persona file not found: personas/verfier.md\n"
    assert captured.out == ""


def _branch_exists(repo: Path, name: str) -> bool:
    shown = subprocess.run(
        ["git", "-C", str(repo), "show-ref", "--verify", "--quiet", f"refs/heads/{name}"],
        check=False,
        capture_output=True,
        text=True,
    )
    return shown.returncode == 0


def test_misspelled_persona_leaves_no_implementer_branch_or_worktree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _commit(repo)
    _launch(monkeypatch)
    assert main(["seat", "spawn", "lead"]) == 0
    _set_persona(repo, "implementer", "personas/implementr.md")
    monkeypatch.setenv("FOIL_SEAT_ID", "lead")
    capsys.readouterr()
    assert main(["seat", "spawn", "implementer"]) == 1
    assert not _branch_exists(repo, "foil/implementer-1")
    assert not (foil_root(repo) / "worktrees" / "implementer-1").exists()
    assert "implementer-1" not in load_registry(repo)["seats"]
    captured = capsys.readouterr()
    assert captured.err == "foil: persona file not found: personas/implementr.md\n"
    assert captured.out == ""


def test_persona_path_outside_templates_leaves_no_implementer_branch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _commit(repo)
    _launch(monkeypatch)
    assert main(["seat", "spawn", "lead"]) == 0
    outside = foil_root(repo) / "verifier.md"
    outside.write_text("should not be read\n", encoding="utf-8")
    _set_persona(repo, "implementer", "../verifier.md")
    monkeypatch.setenv("FOIL_SEAT_ID", "lead")
    capsys.readouterr()
    assert main(["seat", "spawn", "implementer"]) == 1
    assert not _branch_exists(repo, "foil/implementer-1")
    assert not (foil_root(repo) / "worktrees" / "implementer-1").exists()
    assert "implementer-1" not in load_registry(repo)["seats"]
    captured = capsys.readouterr()
    assert (
        captured.err
        == "foil: persona path must stay inside personas: ../verifier.md\n"
    )
    assert captured.out == ""
    assert "should not be read" not in captured.err


def test_spawn_still_fails_when_the_template_names_a_broken_preset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    broken = foil_root(repo) / "harnesses" / "zz.toml"
    broken.parent.mkdir(parents=True, exist_ok=True)
    broken.write_text('id = "zz"\n', encoding="utf-8")
    _set_entries(repo, "lead", [("zz", "")])
    assert main(["seat", "spawn", "lead"]) == 1
    assert capsys.readouterr().err == "foil: invalid preset\n"


def test_unknown_template_and_worker_spawn_are_one_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _repo(tmp_path, monkeypatch)
    assert main(["seat", "spawn", "nope"]) == 1
    assert capsys.readouterr().err == "foil: unknown template 'nope'\n"
    monkeypatch.setenv("FOIL_SEAT_ID", "implementer")
    assert main(["seat", "spawn", "lead"]) == 1
    assert capsys.readouterr().err == "foil: not allowed\n"


def test_lead_rules(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    assert main(["seat", "spawn", "implementer"]) == 1
    assert capsys.readouterr().err == "foil: the first seat must be the lead\n"
    assert "implementer" not in load_registry(repo)["seats"]

    assert main(["seat", "spawn", "lead", "--name", "other"]) == 1
    assert capsys.readouterr().err == "foil: lead seat must be named lead\n"

    assert main(["seat", "spawn", "lead", "--name", "lead", "--task", "ship it"]) == 0
    assert capsys.readouterr().err == ""
    assert main(["seat", "spawn", "lead"]) == 1
    assert capsys.readouterr().err == "foil: lead already exists\n"
    mail = _mail(repo, "lead")
    assert len(mail) == 1
    text = mail[0].read_text(encoding="utf-8")
    assert "from: user\n" in text
    assert text.endswith("ship it\n")


def test_spawn_writes_plan_identity_and_window_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    calls = _launch(monkeypatch)
    assert main(["seat", "spawn", "lead"]) == 0
    registry = load_registry(repo)
    seat = registry["seats"]["lead"]
    assert seat["window_id"] == "@21"
    assert seat["template"] == "lead"
    assert seat["harness"] == "claude"
    goal = foil_root(repo) / "worktrees" / "goal-main"
    assert seat["worktree"] == str(goal)
    assert seat["branch"] == "foil/goal-main"
    assert seat["state"] != "killed"
    assert seat["session_id"]
    assert registry["lead"] == "lead"
    assert registry["tmux_session"].startswith("foil-")
    assert calls[0]["session_name"] == registry["tmux_session"]
    assert calls[0]["working_directory"] == goal.resolve()
    assert calls[0]["runner_argv"][:4] == [
        calls[0]["runner_argv"][0],
        "-P",
        "-m",
        "foil.runner",
    ]
    plan = json.loads(Path(calls[0]["runner_argv"][-1]).read_text(encoding="utf-8"))
    assert plan["env"]["FOIL_SEAT_ID"] == "lead"
    assert plan["env"]["FOIL_PROJECT"]
    assert "FOIL_HOME" in plan["env"]
    assert "HOME" not in plan["env"]
    assert plan["cwd"] == str(goal.resolve())
    assert "PATH" in plan["env_forward"]
    assert "HOME" in plan["env_forward"]
    assert "HOME" not in plan["env"]
    assert plan["start"][0] == "claude"
    instruction = foil_root(repo) / "fleets" / "main" / "run" / "instructions" / "lead.md"
    text = instruction.read_text(encoding="utf-8")
    assert plan["instruction"] == str(instruction)
    assert "{prompt}" in plan["start"] and "{prompt}" in plan["turn"]
    assert "You are seat `lead`." in text
    assert "bootstrap.json" not in text


def test_launch_plan_forwards_home_for_a_user_preset_with_empty_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    calls = _launch(monkeypatch)
    harnesses = foil_root(repo) / "harnesses"
    harnesses.mkdir(parents=True, exist_ok=True)
    (harnesses / "local.toml").write_text(
        'id = "local"\nstart = ["grok", "{prompt}"]\nturn = ["grok", "{session_id}", "{prompt}"]\n'
        'session_id = "generated"\nenv = []\n',
        encoding="utf-8",
    )
    _set_entries(repo, "lead", [("local", "")])
    assert main(["seat", "spawn", "lead"]) == 0
    plan = json.loads(Path(calls[0]["runner_argv"][-1]).read_text(encoding="utf-8"))
    assert plan["start"][0] == "grok"
    assert plan["env"]["FOIL_SEAT_ID"] == "lead"
    assert plan["env"]["FOIL_PROJECT"]
    assert "FOIL_HOME" in plan["env"]
    assert "HOME" not in plan["env"]
    assert "HOME" in plan["env_forward"]
    assert "PATH" in plan["env_forward"]
    assert plan["env_forward"].count("HOME") == 1


def test_worktree_names_stay_inside_the_foil_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _commit(repo)
    calls = _launch(monkeypatch)
    git_args: list[list[str]] = []
    real = _git

    def record(toplevel: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
        git_args.append(args)
        return real(toplevel, args)

    monkeypatch.setattr("foil.lifecycle._git", record)
    assert main(["seat", "spawn", "lead"]) == 0
    monkeypatch.setenv("FOIL_SEAT_ID", "lead")
    assert main(["seat", "spawn", "implementer", "--task", "build it"]) == 0
    assert main(["seat", "spawn", "implementer"]) == 0
    assert main(["seat", "spawn", "reviewer", "--name", "helper"]) == 0
    assert capsys.readouterr().err == ""

    registry = load_registry(repo)
    first = foil_root(repo) / "worktrees" / "implementer-1"
    second = foil_root(repo) / "worktrees" / "implementer-2"
    assert Path(registry["seats"]["implementer-1"]["worktree"]) == first.resolve()
    assert registry["seats"]["implementer-1"]["branch"] == "foil/implementer-1"
    assert registry["seats"]["implementer-2"]["branch"] == "foil/implementer-2"
    assert registry["seats"]["helper"]["worktree"] == ""
    assert first.is_dir() and second.is_dir()
    assert foil_root(repo).resolve() in first.resolve().parents
    assert not (repo / "worktrees").exists()
    assert not (repo.parent / "project.foil").exists()
    assert calls[1]["working_directory"] == first.resolve()
    assert calls[2]["session_name"] == calls[0]["session_name"]
    assert all("-B" not in command for command in git_args)
    assert ["worktree", "remove"] not in [command[:2] for command in git_args]

    status = subprocess.run(
        ["git", "-C", str(repo), "status", "--porcelain"],
        check=True,
        capture_output=True,
        text=True,
    )
    assert status.stdout == ""
    mail = _mail(repo, "implementer-1")[0].read_text(encoding="utf-8")
    assert "from: lead\n" in mail
    assert mail.endswith("build it\n")

    registry["seats"]["implementer-1"]["state"] = "killed"
    registry["seats"]["lead"]["state"] = "killed"
    save_registry(repo, registry)
    monkeypatch.delenv("FOIL_SEAT_ID", raising=False)
    assert main(["seat", "spawn", "implementer", "--name", "implementer-1"]) == 1
    assert capsys.readouterr().err == "foil: seat 'implementer-1' already exists\n"
    assert main(["seat", "spawn", "implementer"]) == 0
    assert "implementer-3" in load_registry(repo)["seats"]
    assert main(["seat", "spawn", "lead"]) == 0
    assert load_registry(repo)["seats"]["lead"]["window_id"] == "@26"
    assert load_registry(repo)["seats"]["lead"]["state"] != "killed"


def _rev(repo: Path, name: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", name],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def test_leftover_branch_uses_the_next_free_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _commit(repo)
    _launch(monkeypatch)
    assert main(["seat", "spawn", "lead"]) == 0
    head = _rev(repo, "HEAD")
    for name in ("foil/implementer-1", "foil/implementer-1-2"):
        subprocess.run(
            ["git", "-C", str(repo), "branch", name],
            check=True,
            capture_output=True,
            text=True,
        )
    assert main(["seat", "spawn", "implementer"]) == 0
    assert capsys.readouterr().err == ""
    seat = load_registry(repo)["seats"]["implementer-1"]
    assert seat["branch"] == "foil/implementer-1-3"
    assert Path(seat["worktree"]).name == "implementer-1-3"
    assert _rev(repo, "foil/implementer-1") == head
    assert _rev(repo, "foil/implementer-1-2") == head


def test_existing_worktree_directory_uses_the_same_suffix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _commit(repo)
    _launch(monkeypatch)
    assert main(["seat", "spawn", "lead"]) == 0
    natural = foil_root(repo) / "worktrees" / "implementer-1"
    natural.mkdir(parents=True)
    assert main(["seat", "spawn", "implementer"]) == 0
    assert capsys.readouterr().err == ""
    seat = load_registry(repo)["seats"]["implementer-1"]
    assert seat["branch"] == "foil/implementer-1-2"
    worktree = foil_root(repo) / "worktrees" / "implementer-1-2"
    assert Path(seat["worktree"]) == worktree.resolve()
    assert natural.is_dir()
    assert not (repo.parent / "project.foil").exists()


def test_launch_failure_is_one_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _commit(repo)
    _launch(monkeypatch)
    assert main(["seat", "spawn", "lead"]) == 0

    def boom(self: TmuxController, **kwargs: object) -> TmuxTarget:
        del self, kwargs
        raise TmuxError("hidden")

    monkeypatch.setattr("foil.lifecycle.TmuxController.launch", boom)
    assert main(["seat", "spawn", "implementer"]) == 1
    captured = capsys.readouterr()
    assert captured.err == "foil: could not launch seat\n"
    assert "Traceback" not in captured.err
    assert "hidden" not in captured.err
    assert "implementer-1" not in load_registry(repo)["seats"]
    assert not (foil_root(repo) / "worktrees" / "implementer-1").exists()
    assert not _branch_exists(repo, "foil/implementer-1")
    lead = load_registry(repo)["seats"]["lead"]
    assert Path(lead["worktree"]).is_dir()
    assert _branch_exists(repo, lead["branch"])
    assert not (repo.parent / "project.foil").exists()


def test_failed_launch_removes_the_task_mail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)

    def boom(self: TmuxController, **kwargs: object) -> TmuxTarget:
        del self, kwargs
        raise TmuxError("hidden")

    monkeypatch.setattr("foil.lifecycle.TmuxController.launch", boom)
    assert main(["seat", "spawn", "lead", "--task", "ship it"]) == 1
    assert capsys.readouterr().err == "foil: could not launch seat\n"
    assert _mail(repo, "lead") == []
    assert "lead" not in load_registry(repo)["seats"]
    assert not (foil_root(repo) / "worktrees" / "goal-main").exists()
    assert not _branch_exists(repo, "foil/goal-main")


def test_a_failed_launch_removes_only_the_worktree_it_created(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The next spawn reuses the name, and a sibling seat's worktree stays."""

    repo = _repo(tmp_path, monkeypatch)
    _commit(repo)
    _launch(monkeypatch)
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["seat", "spawn", "implementer"]) == 0
    kept = load_registry(repo)["seats"]["implementer-1"]
    note = Path(kept["worktree"]) / "note.txt"
    note.write_text("keep\n", encoding="utf-8")

    def boom(self: TmuxController, **kwargs: object) -> TmuxTarget:
        del self, kwargs
        created = foil_root(repo) / "worktrees" / "implementer-2"
        (created / "during.txt").write_text("attempt\n", encoding="utf-8")
        raise TmuxError("hidden")

    monkeypatch.setattr("foil.lifecycle.TmuxController.launch", boom)
    assert main(["seat", "spawn", "implementer", "--task", "again"]) == 1
    assert capsys.readouterr().err == "foil: could not launch seat\n"
    assert not (foil_root(repo) / "worktrees" / "implementer-2").exists()
    assert not _branch_exists(repo, "foil/implementer-2")
    assert note.read_text(encoding="utf-8") == "keep\n"
    assert _branch_exists(repo, kept["branch"])
    assert _mail(repo, "implementer-2") == []
    assert "implementer-2" not in load_registry(repo)["seats"]

    _launch(monkeypatch)
    assert main(["seat", "spawn", "implementer"]) == 0
    retried = load_registry(repo)["seats"]["implementer-2"]
    assert retried["branch"] == "foil/implementer-2"
    assert Path(retried["worktree"]).is_dir()


def test_a_failed_registry_write_removes_only_the_new_worktree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _commit(repo)
    _launch(monkeypatch)
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["seat", "spawn", "implementer"]) == 0
    kept = Path(load_registry(repo)["seats"]["implementer-1"]["worktree"])
    abandoned: list[str] = []

    def abandon(self: TmuxController, target: TmuxTarget) -> None:
        del self
        abandoned.append(target.window_id or "")

    def fail_update(root: Path, mutate: object) -> dict:
        del root, mutate
        raise FoilError("foil: seat 'implementer-2' already exists")

    monkeypatch.setattr("foil.lifecycle.TmuxController.abandon_window", abandon)
    monkeypatch.setattr("foil.lifecycle.update_registry", fail_update)
    assert main(["seat", "spawn", "implementer", "--task", "next"]) == 1
    assert capsys.readouterr().err == "foil: seat 'implementer-2' already exists\n"
    assert not (foil_root(repo) / "worktrees" / "implementer-2").exists()
    assert not _branch_exists(repo, "foil/implementer-2")
    assert kept.is_dir()
    assert _branch_exists(repo, "foil/implementer-1")
    assert _mail(repo, "implementer-2") == []
    assert "implementer-2" not in load_registry(repo)["seats"]
    assert len(abandoned) == 1 and abandoned[0].startswith("@")


def test_a_failed_spawn_without_a_worktree_leaves_an_unrelated_branch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _commit(repo)
    _launch(monkeypatch)
    assert main(["seat", "spawn", "lead"]) == 0
    subprocess.run(
        ["git", "-C", str(repo), "branch", "foil/reviewer-1"],
        check=True,
        capture_output=True,
        text=True,
    )

    def boom(self: TmuxController, **kwargs: object) -> TmuxTarget:
        del self, kwargs
        raise TmuxError("hidden")

    monkeypatch.setattr("foil.lifecycle.TmuxController.launch", boom)
    assert main(["seat", "spawn", "reviewer", "--task", "look"]) == 1
    assert capsys.readouterr().err == "foil: could not launch seat\n"
    assert _branch_exists(repo, "foil/reviewer-1")
    assert _mail(repo, "reviewer-1") == []
    assert "reviewer-1" not in load_registry(repo)["seats"]


def test_a_failed_worktree_add_removes_the_checkout_it_left(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A post-checkout hook can fail after git has registered the new checkout."""

    repo = _repo(tmp_path, monkeypatch)
    _commit(repo)
    _launch(monkeypatch)
    assert main(["seat", "spawn", "lead"]) == 0
    subprocess.run(
        ["git", "-C", str(repo), "branch", "foil/kept"],
        check=True,
        capture_output=True,
        text=True,
    )
    hooks = repo / ".git" / "hooks"
    hooks.mkdir(exist_ok=True)
    hook = hooks / "post-checkout"
    hook.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    hook.chmod(0o755)
    assert main(["seat", "spawn", "implementer"]) == 1
    assert capsys.readouterr().err == "foil: could not create worktree\n"
    assert not (foil_root(repo) / "worktrees" / "implementer-1").exists()
    assert not _branch_exists(repo, "foil/implementer-1")
    assert _branch_exists(repo, "foil/kept")
    lead = load_registry(repo)["seats"]["lead"]
    assert Path(lead["worktree"]).is_dir()
    assert _branch_exists(repo, lead["branch"])
    assert "implementer-1" not in load_registry(repo)["seats"]


def test_cleanup_leaves_a_branch_that_is_not_checked_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from foil.lifecycle import _drop_spawn_worktree

    repo = _repo(tmp_path, monkeypatch)
    _commit(repo)
    subprocess.run(
        ["git", "-C", str(repo), "branch", "foil/implementer-1"],
        check=True,
        capture_output=True,
        text=True,
    )
    missing = foil_root(repo) / "worktrees" / "implementer-1"
    _drop_spawn_worktree(repo, str(missing), "foil/implementer-1")
    assert _branch_exists(repo, "foil/implementer-1")
    assert not missing.exists()


def test_a_task_mail_that_fails_after_it_is_linked_is_removed_with_the_worktree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from foil.store import create_exclusive

    repo = _repo(tmp_path, monkeypatch)
    _commit(repo)
    _launch(monkeypatch)
    assert main(["seat", "spawn", "lead"]) == 0

    def fail_after_link(path: Path, payload: bytes) -> None:
        create_exclusive(path, payload)
        if path.suffix == ".md":
            raise OSError("directory fsync failed")

    monkeypatch.setattr("foil.board.create_exclusive", fail_after_link)
    assert main(["seat", "spawn", "implementer", "--task", "again"]) == 1
    assert capsys.readouterr().err == "foil: unexpected error\n"
    assert _mail(repo, "implementer-1") == []
    assert not (foil_root(repo) / "worktrees" / "implementer-1").exists()
    assert not _branch_exists(repo, "foil/implementer-1")
    lead = load_registry(repo)["seats"]["lead"]
    assert Path(lead["worktree"]).is_dir()
    assert _branch_exists(repo, lead["branch"])


def test_spawn_records_the_model_and_an_older_registry_still_loads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    _set_entries(repo, "lead", [("claude", "demo-model")])
    assert main(["seat", "spawn", "lead"]) == 0
    assert load_registry(repo)["seats"]["lead"]["model"] == "demo-model"
    path = foil_root(repo) / "fleets" / "main" / "run" / "registry.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    del payload["seats"]["lead"]["model"]
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert load_registry(repo)["seats"]["lead"]["model"] == ""
    assert main(["seat", "list"]) == 0
    assert "demo-model" not in capsys.readouterr().out


def test_worktree_paths_outside_the_foil_folder_are_refused(tmp_path: Path) -> None:
    project = tmp_path / "project"
    allowed = project / ".foil" / "worktrees" / "implementer-1"
    assert not _refused_worktree(project, allowed)
    assert _refused_worktree(project, project / "worktrees" / "implementer-1")
    assert _refused_worktree(project, project / "src" / "implementer-1")


def test_overlong_auto_name_leaves_the_registry_loadable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _commit(repo)
    calls = _launch(monkeypatch)
    assert main(["seat", "spawn", "lead"]) == 0
    name = "a" * 128
    _add_role(repo, name, "grok", worktree=True)

    assert main(["seat", "spawn", name]) == 1
    captured = capsys.readouterr()
    assert captured.err == "foil: could not name seat\n"
    assert "Traceback" not in captured.err

    reloaded = load_registry(repo)
    assert set(reloaded["seats"]) == {"lead"}
    assert name not in reloaded["seats"]
    assert len(calls) == 1
    assert not (repo.parent / "project.foil").exists()
    plans = foil_root(repo) / "fleets" / "main" / "run" / "plans"
    instructions = foil_root(repo) / "fleets" / "main" / "run" / "instructions"
    assert all(name not in path.name for path in plans.glob("*"))
    assert all(name not in path.name for path in instructions.glob("*"))


def test_instruction_points_at_the_role_skill(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    assert main(["seat", "spawn", "lead"]) == 0
    monkeypatch.setenv("FOIL_SEAT_ID", "lead")
    assert main(["seat", "spawn", "reviewer", "--name", "reader"]) == 0
    root = foil_root(repo)
    lead = (root / "fleets" / "main" / "run" / "instructions" / "lead.md").read_text(
        encoding="utf-8"
    )
    reader = (root / "fleets" / "main" / "run" / "instructions" / "reader.md").read_text(
        encoding="utf-8"
    )
    assert ".foil/skills/" not in lead
    assert ".foil/skills/" not in reader
    assert "You are the decider for one goal" in lead
    assert "You do the assigned task, stay in your own worktree" in reader
    # Claude carries its instructions as system instructions, so the file does not
    # tell the seat to re-read it.
    for text in (lead, reader):
        assert "whenever you are woken." not in text
        assert "These instructions are also kept in `" in text


def test_launch_prompt_inlines_the_skill_and_only_system_presets_gain_a_flag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    calls = _launch(monkeypatch)
    assert main(["seat", "spawn", "lead"]) == 0
    monkeypatch.setenv("FOIL_SEAT_ID", "lead")
    for harness in BUILTIN_IDS:
        if harness == "claude":
            continue
        _add_role(repo, f"via-{harness}", harness)
        task = ["--task", "only the goal"] if harness == "fake" else []
        assert main(["seat", "spawn", f"via-{harness}", "--name", f"seat-{harness}", *task]) == 0
    assert capsys.readouterr().err == ""

    seats = {"lead": "claude"}
    seats.update({f"seat-{name}": name for name in BUILTIN_IDS if name != "claude"})
    assert len(calls) == len(seats)
    for seat, harness in seats.items():
        plan = json.loads(
            (foil_root(repo) / "fleets" / "main" / "run" / "plans" / f"{seat}.json").read_text(
                encoding="utf-8"
            )
        )
        text = (
            foil_root(repo) / "fleets" / "main" / "run" / "instructions" / f"{seat}.md"
        ).read_text(encoding="utf-8")
        assert Path(plan["instruction"]).read_text(encoding="utf-8") == text
        assert plan["start"].count("{prompt}") == 1
        from foil.lifecycle import _skill_parts

        skill_text, sections = _skill_parts(repo, seat, seat == "lead", False)
        assert skill_text in text
        for section, section_text in sections.items():
            assert f"read `{section}`" in text
            assert section.read_text(encoding="utf-8") == section_text
        reread = (
            foil_root(repo) / "fleets" / "main" / "run" / "instructions" / f"{seat}.md"
        ).resolve()
        preset = load_preset(repo, harness)
        if not system_slot(preset):
            assert plan["system"] is False
            assert (
                f"Re-read `{reread}` after your harness compacts this conversation, "
                "or when unsure."
            ) in text
            assert "whenever you are woken." not in text
        else:
            assert plan["system"] is True
            assert f"These instructions are also kept in `{reread}`." in text
            assert "whenever you are woken." not in text
        if harness == "opencode":
            # The CLI's own config names the file, added after its own prompt (F23).
            config = json.loads(plan["env"]["OPENCODE_CONFIG_CONTENT"])
            assert config["instructions"] == [str(reread)]
            assert config["permission"] == {"question": "deny"}
        allowed = {
            token
            for token in (
                *preset["start"],
                *preset["turn"],
                *preset["permission"]["ask"],
                *preset["permission"]["auto"],
                *(preset["instructions"] or []),
            )
            if token.startswith("-")
        }
        for argv in (plan["start"], plan["turn"]):
            assert {token for token in argv if token.startswith("-")} <= allowed
            assert "{instructions}" not in argv
            if preset["instructions"] is None:
                assert not any("system-prompt" in token for token in argv)
    mail = _mail(repo, "seat-fake")
    assert len(mail) == 1
    assert mail[0].read_text(encoding="utf-8").endswith("only the goal\n")
    fake = (
        foil_root(repo) / "fleets" / "main" / "run" / "instructions" / "seat-fake.md"
    ).read_text(encoding="utf-8")
    assert "only the goal" not in fake
    fake_plan = json.loads(
        (foil_root(repo) / "fleets" / "main" / "run" / "plans" / "seat-fake.json").read_text(
            encoding="utf-8"
        )
    )
    session = load_registry(repo)["seats"]["seat-fake"]["session_id"]
    assert fake_plan["session_id"] == session
    assert fake_plan["start"] == ["foil-fake", "--session", "{session_id}", "{prompt}"]
    assert fake_plan["turn"] == ["foil-fake", "--resume", "{session_id}", "{prompt}"]
    assert "only the goal" not in json.dumps(fake_plan)


def _registry_file(repo: Path) -> dict:
    return json.loads(
        (foil_root(repo) / "fleets" / "main" / "run" / "registry.json").read_text(encoding="utf-8")
    )


_REGISTRY_KEYS = {"schema_version", "fleet_id", "tmux_session", "lead", "seats", "rotation"}


def _two_entries(role: str) -> str:
    return (
        f'persona = "personas/{role}.md"\n'
        "worktree = false\n"
        'permission = "auto"\n'
        "\n"
        "[[harness]]\n"
        'id = "claude"\n'
        'model = "opus"\n'
        "\n"
        "[[harness]]\n"
        'id = "codex"\n'
        'model = "gpt-5.5"\n'
    )


def _killable(monkeypatch: pytest.MonkeyPatch) -> None:
    def matches_window(
        self: TmuxController,
        fleet_id: str,
        seat_id: str,
        session_name: str,
        window_id: str,
    ) -> bool:
        del self, fleet_id, seat_id, session_name, window_id
        return True

    def stop(self: TmuxController, fleet_id: str, seat_id: str, target: TmuxTarget) -> bool:
        del self, fleet_id, seat_id, target
        return True

    monkeypatch.setattr("foil.lifecycle.TmuxController.matches_window", matches_window)
    monkeypatch.setattr("foil.lifecycle.TmuxController.remove_verified", stop)


def _plan(calls: list[dict], index: int = -1) -> dict:
    return json.loads(Path(calls[index]["runner_argv"][-1]).read_text(encoding="utf-8"))


def test_legacy_string_harness_spawns_that_pair(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    calls = _launch(monkeypatch)
    _set_entries(repo, "lead", [("claude", "opus")])
    assert main(["seat", "spawn", "lead"]) == 0
    seat = load_registry(repo)["seats"]["lead"]
    assert seat["harness"] == "claude"
    assert seat["model"] == "opus"
    plan = _plan(calls)
    assert plan["start"][0] == "claude"
    assert "opus" in plan["start"]
    assert set(_registry_file(repo)) == _REGISTRY_KEYS


def test_one_entry_list_spawns_that_entry_every_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    _set_worktree(repo, "implementer", False)
    _set_entries(repo, "implementer", [("codex", "gpt-5.5")])
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["seat", "spawn", "implementer"]) == 0
    assert main(["seat", "spawn", "implementer"]) == 0
    seats = load_registry(repo)["seats"]
    assert seats["implementer-1"]["harness"] == "codex"
    assert seats["implementer-1"]["model"] == "gpt-5.5"
    assert seats["implementer-2"]["harness"] == "codex"
    assert seats["implementer-2"]["model"] == "gpt-5.5"
    assert set(_registry_file(repo)) == _REGISTRY_KEYS


def test_spawns_alternate_and_a_failed_launch_does_not_advance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    calls = _launch(monkeypatch)
    _set_worktree(repo, "implementer", False)
    _set_entries(repo, "implementer", [("claude", "opus"), ("codex", "gpt-5.5")])
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["seat", "spawn", "implementer"]) == 0
    first = load_registry(repo)["seats"]["implementer-1"]
    assert first["harness"] == "claude"
    assert first["model"] == "opus"
    assert "opus" in _plan(calls)["start"]
    assert set(_registry_file(repo)) == _REGISTRY_KEYS

    def boom(self: TmuxController, **kwargs: object) -> TmuxTarget:
        del self, kwargs
        raise TmuxError("hidden")

    monkeypatch.setattr("foil.lifecycle.TmuxController.launch", boom)
    assert main(["seat", "spawn", "implementer"]) == 1
    # gpt-5.5 is not in the packaged codex list, so a warning comes first.
    assert capsys.readouterr().err.splitlines() == [
        "foil: warning: model 'gpt-5.5' is not in the models of harness 'codex': "
        "gpt-6.1-sol, gpt-6-luna, gpt-6-astra",
        "foil: could not launch seat",
    ]
    saved = _registry_file(repo)
    assert set(saved) == _REGISTRY_KEYS
    assert "implementer-2" not in saved["seats"]

    calls = _launch(monkeypatch)
    assert main(["seat", "spawn", "implementer"]) == 0
    second = load_registry(repo)["seats"]["implementer-2"]
    assert second["harness"] == "codex"
    assert second["model"] == "gpt-5.5"
    plan = _plan(calls)
    assert plan["start"][0] == "codex"
    assert "gpt-5.5" in plan["start"]

    assert main(["seat", "spawn", "implementer"]) == 0
    assert load_registry(repo)["seats"]["implementer-3"]["harness"] == "claude"
    assert set(_registry_file(repo)) == _REGISTRY_KEYS


def test_a_killed_seat_still_counts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    _killable(monkeypatch)
    _set_worktree(repo, "implementer", False)
    _set_entries(repo, "implementer", [("claude", "opus"), ("codex", "gpt-5.5")])
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["seat", "spawn", "implementer"]) == 0
    assert load_registry(repo)["seats"]["implementer-1"]["harness"] == "claude"
    assert main(["seat", "kill", "implementer-1"]) == 0
    assert load_registry(repo)["seats"]["implementer-1"]["state"] == "killed"
    assert main(["seat", "spawn", "implementer"]) == 0
    second = load_registry(repo)["seats"]["implementer-2"]
    assert second["harness"] == "codex"
    assert second["model"] == "gpt-5.5"
    assert load_registry(repo)["seats"]["implementer-1"]["state"] == "killed"


def test_every_lead_respawn_takes_the_next_entry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    _killable(monkeypatch)
    _set_entries(repo, "lead", [("claude", "opus"), ("codex", "gpt-5.5")])
    assert main(["seat", "spawn", "lead"]) == 0
    assert load_registry(repo)["seats"]["lead"]["harness"] == "claude"
    assert main(["seat", "kill", "lead"]) == 0
    assert main(["seat", "spawn", "lead"]) == 0
    assert list(load_registry(repo)["seats"]) == ["lead"]
    assert load_registry(repo)["seats"]["lead"]["harness"] == "codex"
    assert main(["seat", "kill", "lead"]) == 0
    assert main(["seat", "spawn", "lead"]) == 0
    assert load_registry(repo)["seats"]["lead"]["harness"] == "claude"
    assert load_registry(repo)["seats"]["lead"]["model"] == "opus"
    assert load_registry(repo)["rotation"]["lead"]["next"] == 3


def test_a_seat_runs_git_with_foil_hooks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _repo(tmp_path, monkeypatch)
    calls = _launch(monkeypatch)
    assert main(["seat", "spawn", "lead"]) == 0
    env = _plan(calls)["env"]
    assert env["GIT_CONFIG_COUNT"] == "1"
    assert env["GIT_CONFIG_KEY_0"] == "core.hooksPath"
    assert env["GIT_CONFIG_VALUE_0"] == str((foil_root(repo) / "hooks").resolve())
    assert env["FOIL_GIT_COMMON"] == str((repo / ".git").resolve())
    assert env["FOIL_WORKTREE"] == load_registry(repo)["seats"]["lead"]["worktree"]


def test_an_edited_list_starts_again_at_its_first_entry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    _set_worktree(repo, "implementer", False)
    _set_entries(repo, "implementer", [("claude", "opus"), ("codex", "gpt-5.5")])
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["seat", "spawn", "implementer"]) == 0
    assert load_registry(repo)["seats"]["implementer-1"]["harness"] == "claude"
    _set_entries(repo, "implementer", [("codex", "gpt-5.5"), ("claude", "opus")])
    assert main(["seat", "spawn", "implementer"]) == 0
    assert load_registry(repo)["seats"]["implementer-2"]["harness"] == "codex"
    assert main(["seat", "spawn", "implementer"]) == 0
    assert load_registry(repo)["seats"]["implementer-3"]["harness"] == "claude"


def test_a_model_the_harness_does_not_list_warns_and_still_launches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    calls = _launch(monkeypatch)
    _set_entries(repo, "lead", [("claude", "not-a-claude-model")])
    capsys.readouterr()
    assert main(["seat", "spawn", "lead"]) == 0
    assert "not-a-claude-model" in _plan(calls)["start"]
    err = capsys.readouterr().err
    assert err.startswith(
        "foil: warning: model 'not-a-claude-model' is not in the models of harness 'claude': "
    )
    assert err.count("\n") == 1


def test_fleet_memory_overrides_the_model_on_the_next_spawn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _commit(repo)
    calls = _launch(monkeypatch)
    monkeypatch.setenv("FOIL_SEAT_ID", "lead")
    assert main(["roster", "update", "implementer", "model=opus"]) == 0
    assert "fleet memory: implementer model = opus" in capsys.readouterr().out
    monkeypatch.delenv("FOIL_SEAT_ID", raising=False)
    root = foil_root(repo)
    assert "opus" not in (store_root() / "mapping.toml").read_text(encoding="utf-8")
    assert 'model = "opus"' in (root / "fleets" / "main" / "overrides.toml").read_text(
        encoding="utf-8"
    )
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["seat", "spawn", "implementer"]) == 0
    lead = Path(_plan(calls, 0)["instruction"]).read_text(encoding="utf-8")
    worker = _plan(calls, 1)
    assert "Workspace:" in lead
    assert "Posts:" in lead
    assert "implementer: claude/opus" in lead
    assert worker["start"][worker["start"].index("--model") + 1] == "opus"
    assert load_registry(repo)["seats"]["implementer-1"]["model"] == "opus"
    assert load_registry(repo)["seats"]["implementer-1"]["harness"] == "claude"


def test_a_fleet_list_replaces_the_mapping_list_in_that_fleet_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _commit(repo)
    _launch(monkeypatch)
    _set_entries(repo, "implementer", [("claude", "opus"), ("codex", "gpt-5.5")])
    mapping = (store_root() / "mapping.toml").read_bytes()
    monkeypatch.setenv("FOIL_SEAT_ID", "lead")
    assert main(["roster", "update", "implementer", "model=x"]) == 1
    assert "harness=ID/MODEL" in capsys.readouterr().err
    assert main(["roster", "update", "implementer", "harness=codex/gpt-5.5,claude/sonnet"]) == 0
    assert "implementer harness = codex/gpt-5.5,claude/sonnet" in capsys.readouterr().out
    assert main(["roster", "update", "implementer", "harness=nope"]) == 1
    monkeypatch.delenv("FOIL_SEAT_ID", raising=False)
    assert (store_root() / "mapping.toml").read_bytes() == mapping
    for role in ("lead", "implementer", "implementer", "implementer"):
        assert main(["seat", "spawn", role]) == 0
    monkeypatch.setenv("FOIL_FLEET", "other")
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["seat", "spawn", "implementer"]) == 0
    seats = load_registry(repo, "main")["seats"].values()
    pairs = [(seat["harness"], seat["model"]) for seat in seats if seat["template"] != "lead"]
    assert pairs == [("codex", "gpt-5.5"), ("claude", "sonnet"), ("codex", "gpt-5.5")]
    other = load_registry(repo, "other")["seats"]["implementer-1"]
    assert (other["harness"], other["model"]) == ("claude", "opus")


def test_an_in_fleet_model_edits_the_fleet_list_and_names_its_harness(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from foil.presets import fleet_overrides

    repo = _repo(tmp_path, monkeypatch)
    _set_entries(repo, "implementer", [("claude", "opus")])
    overrides = foil_root(repo) / "fleets" / "main" / "overrides.toml"
    overrides.parent.mkdir(parents=True, exist_ok=True)
    overrides.write_text('[[override]]\nrole = "implementer"\nmodel = "old"\n', encoding="utf-8")
    monkeypatch.setenv("FOIL_SEAT_ID", "lead")
    # An older model-only row becomes a row that names the mapping's harness.
    assert main(["roster", "update", "implementer", "model=big"]) == 0
    assert fleet_overrides(repo) == [
        {"role": "implementer", "id": "claude", "model": "big", "effort": "", "note": ""}
    ]
    assert main(["roster", "update", "implementer", "harness=codex/gpt-5.5"]) == 0
    assert main(["roster", "update", "implementer", "model=gpt-6"]) == 0
    assert [(row["id"], row["model"]) for row in fleet_overrides(repo)] == [("codex", "gpt-6")]
    assert main(["roster", "update", "implementer", "harness=codex,claude"]) == 0
    before = overrides.read_bytes()
    assert main(["roster", "update", "implementer", "model=x"]) == 1
    assert overrides.read_bytes() == before
    overrides.write_text(
        before.decode() + '\n[[override]]\nrole = "ghost"\nharness = "claude"\n',
        encoding="utf-8",
    )
    before = overrides.read_bytes()
    assert main(["roster", "update", "ghost", "harness=codex"]) == 1
    assert overrides.read_bytes() == before


def test_seat_list_shows_the_turn_count_and_renew_resets_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The turns column is the session count, and a renew starts it at 0."""

    from foil.runner import load_record, save_record

    repo = _repo(tmp_path, monkeypatch)
    _commit(repo)
    _launch(monkeypatch)
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["seat", "spawn", "implementer", "--name", "worker"]) == 0
    capsys.readouterr()
    board = foil_root(repo) / "fleets" / "main" / "board"
    record = load_record(board, "worker")
    record["turns"] = 7
    record["turns_reminded"] = True
    save_record(board, "worker", record)

    assert main(["seat", "list"]) == 0
    listed = capsys.readouterr().out
    worker = next(line for line in listed.splitlines() if line.startswith("worker\t"))
    fields = worker.split("\t")
    assert fields[6] == "7"
    assert main(["seat", "list", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    found = next(row for row in rows if row["name"] == "worker")
    assert found["turns"] == 7

    (board / "handoffs").mkdir(parents=True, exist_ok=True)
    (board / "handoffs" / "worker.md").write_text("half done\n", encoding="utf-8")
    monkeypatch.setattr(
        "foil.lifecycle.TmuxController.matches_window", lambda *args, **kwargs: False
    )
    assert main(["seat", "renew", "worker"]) == 0
    capsys.readouterr()
    reset = load_record(board, "worker")
    assert reset["turns"] == 0 and reset["turns_reminded"] is False
    assert main(["seat", "list", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    found = next(row for row in rows if row["name"] == "worker")
    assert found["turns"] == 0


def test_seat_list_shows_the_fallback_a_seat_runs_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """F48: an alive seat on a fallback shows that model, marked, not its own."""

    from foil.runner import load_record, save_record

    repo = _repo(tmp_path, monkeypatch)
    _commit(repo)
    _launch(monkeypatch)
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["seat", "spawn", "implementer", "--name", "worker"]) == 0
    capsys.readouterr()
    board = foil_root(repo) / "fleets" / "main" / "board"
    record = load_record(board, "worker")
    record["fallback"] = "backup-model"
    save_record(board, "worker", record)
    monkeypatch.setattr(
        "foil.lifecycle.TmuxController.matches_window", lambda *args, **kwargs: True
    )

    assert main(["seat", "list", "--json"]) == 0
    found = next(row for row in json.loads(capsys.readouterr().out) if row["name"] == "worker")
    assert found["fallback"] == "backup-model"
    assert main(["seat", "list"]) == 0
    worker = next(
        line for line in capsys.readouterr().out.splitlines() if line.startswith("worker\t")
    )
    assert worker.split("\t")[4].endswith("/backup-model (fallback)")


def test_spawn_refuses_a_model_only_row_on_a_longer_pair_list(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A model-only row on a pair list of more than one entry is refused and writes no seat."""

    repo = _repo(tmp_path, monkeypatch)
    _commit(repo)
    _launch(monkeypatch)
    _set_entries(repo, "implementer", [("claude", "opus"), ("codex", "gpt-5.5")])
    (foil_root(repo) / "fleets" / "main").mkdir(parents=True, exist_ok=True)
    overrides = foil_root(repo) / "fleets" / "main" / "overrides.toml"
    overrides.write_text(
        '[[override]]\nrole = "implementer"\nmodel = "big"\n', encoding="utf-8"
    )
    before = overrides.read_bytes()
    assert main(["seat", "spawn", "lead"]) == 0
    capsys.readouterr()
    assert main(["seat", "spawn", "implementer"]) == 1
    captured = capsys.readouterr()
    assert captured.err.count("\n") == 1
    assert "foil roster update implementer harness=ID/MODEL,ID/MODEL" in captured.err
    assert "implementer-1" not in load_registry(repo)["seats"]
    assert overrides.read_bytes() == before

    # A model-only row on a one-entry pair list stays valid.
    one = foil_root(repo) / "fleets" / "side"
    one.mkdir(parents=True)
    (one / "overrides.toml").write_text(
        '[[override]]\nrole = "implementer"\nmodel = "big"\n', encoding="utf-8"
    )
    _set_entries(repo, "implementer", [("claude", "opus")])
    monkeypatch.setenv("FOIL_FLEET", "side")
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["seat", "spawn", "implementer"]) == 0
    seat = load_registry(repo, "side")["seats"]["implementer-1"]
    assert (seat["harness"], seat["model"]) == ("claude", "big")


def test_an_older_model_only_row_keeps_the_mapping_harness(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _commit(repo)
    _launch(monkeypatch)
    _set_entries(repo, "implementer", [("claude", "opus")])
    (foil_root(repo) / "fleets" / "main").mkdir(parents=True, exist_ok=True)
    (foil_root(repo) / "fleets" / "main" / "overrides.toml").write_text(
        '[[override]]\nrole = "implementer"\nmodel = "big"\n', encoding="utf-8"
    )
    for role in ("lead", "implementer", "implementer"):
        assert main(["seat", "spawn", role]) == 0
    seats = load_registry(repo)["seats"].values()
    pairs = [(seat["harness"], seat["model"]) for seat in seats if seat["template"] != "lead"]
    assert pairs == [("claude", "big"), ("claude", "big")]


def test_the_first_spawn_in_a_new_fleet_stores_the_fleet_id_it_launched_with(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    calls = _launch(monkeypatch)
    monkeypatch.setenv("FOIL_FLEET", "other")
    assert not (foil_root(repo) / "fleets" / "other" / "run" / "registry.json").exists()
    assert main(["seat", "spawn", "lead"]) == 0
    assert calls[0]["fleet_id"] == load_registry(repo, "other")["fleet_id"]


def test_spawn_sets_a_preset_set_env_value_in_the_plan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _repo(tmp_path, monkeypatch)
    calls = _launch(monkeypatch)
    harnesses = store_root() / "harnesses"
    harnesses.mkdir(parents=True, exist_ok=True)
    (harnesses / "claude.toml").write_text(
        'id = "claude"\nstart = ["claude", "{prompt}"]\n'
        'turn = ["claude", "{session_id}", "{prompt}"]\n'
        'session_id = "generated"\n'
        'env = []\nset_env = { HARNESS_CONFIG = "quiet" }\nmodels = []\n\n'
        "[permission]\nask = []\nauto = []\n",
        encoding="utf-8",
    )
    assert main(["seat", "spawn", "lead"]) == 0
    plan = json.loads(Path(calls[0]["runner_argv"][-1]).read_text(encoding="utf-8"))
    assert plan["env"]["HARNESS_CONFIG"] == "quiet"
    assert plan["env"]["FOIL_SEAT_ID"] == "lead"
    assert "HARNESS_CONFIG" not in plan["env_forward"]


def test_a_system_preset_carries_its_instruction_file_on_start_and_turn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    assert main(["seat", "spawn", "lead"]) == 0
    monkeypatch.setenv("FOIL_SEAT_ID", "lead")
    _add_role(repo, "via-codex", "codex")
    assert main(["seat", "spawn", "via-codex", "--name", "coder"]) == 0
    plans = foil_root(repo) / "fleets" / "main" / "run" / "plans"
    lead = json.loads((plans / "lead.json").read_text(encoding="utf-8"))
    file = lead["instruction"]
    for kind in ("start", "turn"):
        argv = lead[kind]
        assert argv[argv.index("--append-system-prompt-file") + 1] == file
        assert argv.count("--append-system-prompt-file") == 1
    coder = json.loads((plans / "coder.json").read_text(encoding="utf-8"))
    for kind in ("start", "turn"):
        argv = coder[kind]
        assert argv[argv.index("-c") + 1] == "developer_instructions={instruction_toml}"
        # Codex takes -c before resume and the prompt.
        assert argv.index("-c") < argv.index("{prompt}")
        if kind == "turn":
            assert argv.index("-c") < argv.index("resume")
