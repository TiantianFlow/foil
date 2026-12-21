"""Slice C: builtin presets, expansion, and init templates."""

from __future__ import annotations

import json
import os
import shutil
import tomllib
from importlib.resources import files
from pathlib import Path

import pytest

from foil.cli import main
from foil.errors import FoilError
from foil.presets import (
    BUILTIN_IDS,
    expand_argv,
    installed_harness,
    installed_presets,
    launch_command,
    load_preset,
    load_template,
    persona_text,
    select_harness,
)
from foil.project import foil_root, store_root
from tests.test_init import _init_git_repository

_AGENT_CLIS = {"grok", "claude", "codex", "opencode", "agy", "fake"}


def _hide_agent_clis(monkeypatch: pytest.MonkeyPatch) -> None:
    real = shutil.which

    def which(name: str) -> str | None:
        if name in _AGENT_CLIS:
            return None
        return real(name)

    monkeypatch.setattr(shutil, "which", which)


def test_builtins_cover_the_six_harnesses(tmp_path: Path) -> None:
    assert BUILTIN_IDS == ("agy", "claude", "codex", "opencode", "grok", "fake")
    for harness_id in BUILTIN_IDS:
        preset = load_preset(tmp_path, harness_id)
        assert preset["id"] == harness_id
        assert preset["session_id"] in {"generated", "output"}
        assert "{prompt}" in preset["start"] and "{prompt}" in preset["turn"]
        assert "{session_id}" in preset["turn"]
        assert harness_id == "fake" or "start" in preset["unverified"]
    package = Path(__file__).resolve().parents[1] / "src" / "foil"
    assert not list(package.rglob("foil-fake*"))
    assert not list(package.rglob("foil_fake.py"))


_P = "{prompt}"


@pytest.mark.parametrize(
    ("harness", "permission", "start", "turn"),
    [
        (
            "claude", "auto",
            ["claude", "-p", _P, "--disallowedTools", "AskUserQuestion", "--session-id", "s",
             "--model", "m", "--append-system-prompt-file", "/i.md", "--permission-mode", "auto"],
            ["claude", "-p", _P, "--disallowedTools", "AskUserQuestion", "--resume", "s",
             "--model", "m", "--append-system-prompt-file", "/i.md", "--permission-mode", "auto"],
        ),
        (
            "codex", "auto",
            ["codex", "exec", "--dangerously-bypass-approvals-and-sandbox", "-c",
             "developer_instructions={instruction_toml}", "--json", "--model", "m", _P],
            ["codex", "exec", "--dangerously-bypass-approvals-and-sandbox", "-c",
             "developer_instructions={instruction_toml}", "--json", "--model", "m", "resume",
             "s", _P],
        ),
        (
            "agy", "auto",
            ["agy", "-p", _P, "--output-format", "stream-json", "--model", "m",
             "--dangerously-skip-permissions"],
            ["agy", "-p", _P, "--output-format", "stream-json", "--conversation", "s",
             "--model", "m", "--dangerously-skip-permissions"],
        ),
        (
            "opencode", "auto",
            ["opencode", "run", "--auto", "--format", "json", "--model", "m", _P],
            ["opencode", "run", "--auto", "--format", "json", "--session", "s", "--model", "m",
             _P],
        ),
        (
            "grok", "ask",
            ["grok", "-p", _P, "--session-id", "s", "--model", "m", "--rules",
             "{instruction_text}"],
            ["grok", "-p", _P, "--resume", "s", "--model", "m", "--rules", "{instruction_text}"],
        ),
        (
            "fake", "auto",
            ["foil-fake", "--session", "s", _P],
            ["foil-fake", "--resume", "s", _P],
        ),
    ],
)
def test_each_preset_expands_its_start_and_turn_argv(
    tmp_path: Path, harness: str, permission: str, start: list[str], turn: list[str]
) -> None:
    preset = load_preset(tmp_path, harness)
    model = "m" if preset["models"] else None
    if model is None:
        start = [token for token in start if token not in ("--model", "m")]
        turn = [token for token in turn if token not in ("--model", "m")]
    args = {"model": model, "session_id": "s", "permission": permission, "instruction": "/i.md"}
    assert expand_argv(preset, **args) == start
    assert expand_argv(preset, **args, turn=True) == turn


def test_an_output_preset_leaves_the_session_for_the_runner(tmp_path: Path) -> None:
    for harness, key in (
        ("agy", "conversation_id"), ("codex", "thread_id"), ("opencode", "sessionID")
    ):
        preset = load_preset(tmp_path, harness)
        assert preset["session_id"] == "output" and preset["session_key"] == key
        assert "{session_id}" not in expand_argv(preset)
        assert "{session_id}" in expand_argv(preset, turn=True)


def test_a_missing_model_drops_its_flag(tmp_path: Path) -> None:
    grok = load_preset(tmp_path, "grok")
    assert expand_argv(grok, session_id="s", permission="auto") == [
        "grok", "-p", _P, "--session-id", "s", "--always-approve"
    ]


def test_project_list_beats_a_global_harness_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F23: project file, project list, global file, global list, then the package.

    A global harness file does not beat a project list entry.
    """
    from foil.project import store_root

    repo = tmp_path / "project"
    repo.mkdir()
    _init_git_repository(repo)
    monkeypatch.chdir(repo)
    home = store_root()
    (home / "harnesses").mkdir(parents=True)
    (home / "harnesses" / "grok.toml").write_text(
        'id = "grok"\nstart = ["global-file", "{prompt}"]\n'
        'turn = ["global-file", "{session_id}", "{prompt}"]\nsession_id = "generated"\n',
        encoding="utf-8",
    )
    def catalog(command: str) -> str:
        return (
            '[[harness]]\nid = "grok"\n'
            f'start = [\"{command}\", \"{{prompt}}\"]\n'
            f'turn = [\"{command}\", \"{{session_id}}\", \"{{prompt}}\"]\n'
            'session_id = "generated"\nenv = []\nmodels = []\n\n'
            "[harness.permission]\nask = []\nauto = []\n"
        )

    (home / "harnesses.toml").write_text(catalog("global-list"), encoding="utf-8")
    root = foil_root(repo)
    root.mkdir(parents=True, exist_ok=True)
    (root / "harnesses.toml").write_text(catalog("project-list"), encoding="utf-8")
    assert load_preset(repo, "grok")["start"][0] == "project-list"
    (root / "harnesses").mkdir()
    (root / "harnesses" / "grok.toml").write_text(
        'id = "grok"\nstart = ["project-file", "{prompt}"]\n'
        'turn = ["project-file", "{session_id}", "{prompt}"]\nsession_id = "generated"\n',
        encoding="utf-8",
    )
    assert load_preset(repo, "grok")["start"][0] == "project-file"
    (root / "harnesses" / "grok.toml").unlink()
    (root / "harnesses.toml").unlink()
    assert load_preset(repo, "grok")["start"][0] == "global-file"
    (home / "harnesses" / "grok.toml").unlink()
    assert load_preset(repo, "grok")["start"][0] == "global-list"


def test_user_harness_overrides_builtin(tmp_path: Path) -> None:
    path = tmp_path / ".foil" / "harnesses" / "grok.toml"
    path.parent.mkdir(parents=True)
    path.write_text(
        'id = "grok"\nstart = ["custom-grok", "{prompt}"]\n'
        'turn = ["custom-grok", "{session_id}", "{prompt}"]\nsession_id = "generated"\n',
        encoding="utf-8",
    )
    preset = load_preset(tmp_path, "grok")
    assert preset["start"] == ["custom-grok", "{prompt}"]
    assert expand_argv(preset, session_id="s", turn=True) == ["custom-grok", "s", "{prompt}"]


def test_a_preset_may_declare_its_model_family(tmp_path: Path) -> None:
    path = tmp_path / ".foil" / "harnesses" / "router.toml"
    path.parent.mkdir(parents=True)
    body = (
        'id = "router"\nstart = ["router", "{prompt}"]\n'
        'turn = ["router", "{session_id}", "{prompt}"]\nsession_id = "generated"\n'
    )
    path.write_text(body, encoding="utf-8")
    assert load_preset(tmp_path, "router")["family"] == ""
    path.write_text(body + 'family = "gemini"\n', encoding="utf-8")
    assert load_preset(tmp_path, "router")["family"] == "gemini"
    path.write_text(body + 'family = "two words"\n', encoding="utf-8")
    with pytest.raises(FoilError, match="invalid preset"):
        load_preset(tmp_path, "router")


def test_expand_argv_does_not_place_a_leading_dash_model(tmp_path: Path) -> None:
    codex = load_preset(tmp_path, "codex")
    with pytest.raises(FoilError, match="must not start with '-'"):
        expand_argv(codex, model="--yolo", permission="ask")
    placed = expand_argv(codex, model="gpt", permission="ask")
    assert "--yolo" not in placed
    assert placed[placed.index("--model") + 1] == "gpt"


def test_load_template_rejects_a_leading_dash_model(tmp_path: Path) -> None:
    from foil.presets import parse_template_text

    rejected = [
        'harness = "claude"\nmodel = "--yolo"\nworktree = false\npermission = "ask"\n',
        'harness = "claude"\npersona = "--yolo"\nworktree = false\npermission = "ask"\n',
        'harness = "--yolo"\nworktree = false\npermission = "ask"\n',
    ]
    for body in rejected:
        with pytest.raises(FoilError, match="invalid template"):
            parse_template_text(body)
    with pytest.raises(FoilError, match="unknown template"):
        launch_command(tmp_path, "lead")


def test_unknown_placeholder_and_template_key_are_rejected(tmp_path: Path) -> None:
    builtin = tmp_path / ".foil" / "harnesses"
    builtin.mkdir(parents=True)
    (builtin / "grok.toml").write_text(
        'id = "grok"\nstart = ["grok", "{cwd}", "{prompt}"]\n'
        'turn = ["grok", "{session_id}", "{prompt}"]\nsession_id = "generated"\n',
        encoding="utf-8",
    )
    with pytest.raises(FoilError, match="invalid preset"):
        load_preset(tmp_path, "grok")
    turn = 'turn = ["grok", "{session_id}", "{prompt}"]'
    for line in (
        f'start = ["grok", "{{text}}", "{{prompt}}"]\n{turn}',
        'start = ["grok"]\n' + turn,
        'start = ["grok", "{prompt}"]\nturn = ["grok", "{prompt}"]',
        f'start = ["grok", "{{prompt}}", "{{permission}}"]\n{turn}',
        f'start = ["grok", "{{prompt}}"]\n{turn}\nwake = ["w", "{{prompt}}"]',
        f'start = ["grok", "{{prompt}}"]\n{turn}\nwake = "w {{text}}"',
    ):
        (builtin / "grok.toml").write_text(
            f'id = "grok"\n{line}\nsession_id = "generated"\n', encoding="utf-8"
        )
        with pytest.raises(FoilError, match="invalid preset"):
            load_preset(tmp_path, "grok")
    (builtin / "grok.toml").write_text(
        'id = "grok"\nstart = ["grok", "{prompt}"]\n'
        'turn = ["grok", "{session_id}", "{prompt}"]\nsession_id = "generated"\n'
        'wake = ["w", "{session_id}", "{text}"]\n',
        encoding="utf-8",
    )
    assert load_preset(tmp_path, "grok")["wake"] == ["w", "{session_id}", "{text}"]
    assert load_preset(tmp_path, "grok", global_only=True)["wake"] is None

    templates = tmp_path / ".foil" / "templates"
    templates.mkdir(parents=True)
    from foil.presets import parse_template_text

    with pytest.raises(FoilError, match="invalid template"):
        parse_template_text('harness = "grok"\ncolor = "red"\n')


def test_init_writes_real_personas_and_resolves_a_launch_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "project"
    repo.mkdir()
    _init_git_repository(repo)
    monkeypatch.chdir(repo)
    assert main(["init"]) == 0

    root = foil_root(repo)
    for role, worktree in (("lead", False), ("implementer", True), ("reviewer", False)):
        template = load_template(repo, role)
        assert template["harness"][0]["id"] == ("codex" if role == "reviewer" else "claude")
        assert template["harness"][0]["model"] == ""
        assert template["worktree"] is worktree
        assert template["permission"] == "auto"
        packaged = (
            files("foil").joinpath("defaults", "personas", f"{role}.md").read_text(encoding="utf-8")
        )
        assert persona_text(template) == packaged
        assert len(packaged) > 50
        argv = launch_command(repo, role, session_id="abc")
        assert argv[0] == template["harness"][0]["id"]
        assert "{prompt}" in argv
        roles = tomllib.loads((store_root() / "roles.toml").read_text(encoding="utf-8"))
        stored = next(item for item in roles["role"] if item["id"] == role)
        assert stored["persona"] == f"personas/{role}.md"

    roles_path = store_root() / "roles.toml"
    persona = store_root() / "personas" / "lead.md"
    persona.parent.mkdir(parents=True, exist_ok=True)
    original_roles = roles_path.read_text(encoding="utf-8")
    roles_path.write_text(
        original_roles.replace(
            'persona = "personas/lead.md"',
            'persona = "keep me"',
            1,
        ),
        encoding="utf-8",
    )
    persona.write_text("custom persona\n", encoding="utf-8")
    kept = roles_path.read_text(encoding="utf-8")
    assert main(["init"]) == 0
    assert roles_path.read_text(encoding="utf-8") == kept
    assert persona.read_text(encoding="utf-8") == "custom persona\n"
    assert load_template(repo, "lead")["harness"][0]["id"] == "claude"
    assert persona_text(load_template(repo, "lead")) == "keep me"
    assert (
        persona_text({"path": root / "templates" / "lead.toml", "persona": "/keep me"})
        == "/keep me"
    )
    assert not (root / "templates").exists()
    assert load_template(repo, "reviewer")["harness"][0]["id"] == "codex"


def test_persona_text_rejects_a_leading_slash_without_reading(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    template_path = tmp_path / "lead.toml"
    template_path.write_text("x\n", encoding="utf-8")

    def denied(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("filesystem access")

    monkeypatch.setattr(Path, "is_symlink", denied)
    monkeypatch.setattr(Path, "is_file", denied)
    monkeypatch.setattr(Path, "read_text", denied)
    with pytest.raises(FoilError) as caught:
        persona_text({"path": template_path, "persona": "/missing/verifier.md"})
    assert str(caught.value) == (
        "foil: persona path must stay inside personas: /missing/verifier.md"
    )
    with pytest.raises(FoilError) as climbed:
        persona_text({"path": template_path, "persona": "../verifier.md"})
    assert str(climbed.value) == (
        "foil: persona path must stay inside personas: ../verifier.md"
    )
    assert persona_text({"path": template_path, "persona": "/keep me"}) == "/keep me"


def _stub_program(directory: Path, name: str) -> None:
    binary = directory / name
    binary.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    binary.chmod(0o755)


def test_scan_sees_user_presets_once_and_excludes_fake(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for name in ("my-agent", "custom-grok", "foil-fake"):
        _stub_program(bindir, name)
    monkeypatch.setenv(
        "PATH",
        f"{bindir}{os.pathsep}{os.environ.get('PATH', '')}",
    )
    harnesses = tmp_path / ".foil" / "harnesses"
    harnesses.mkdir(parents=True)
    (harnesses / "my-agent.toml").write_text(
        'id = "my-agent"\nstart = ["my-agent", "{prompt}"]\n'
        'turn = ["my-agent", "{session_id}", "{prompt}"]\nsession_id = "generated"\n',
        encoding="utf-8",
    )
    (harnesses / "grok.toml").write_text(
        'id = "grok"\nstart = ["custom-grok", "{prompt}"]\n'
        'turn = ["custom-grok", "{session_id}", "{prompt}"]\nsession_id = "generated"\n',
        encoding="utf-8",
    )
    (harnesses / "fake.toml").write_text(
        'id = "fake"\nstart = ["foil-fake", "{prompt}"]\n'
        'turn = ["foil-fake", "{session_id}", "{prompt}"]\nsession_id = "generated"\n',
        encoding="utf-8",
    )

    found, _skipped = installed_presets(tmp_path)
    ids = [preset["id"] for preset in found]
    assert "my-agent" in ids
    assert ids.count("grok") == 1
    assert "fake" not in ids
    grok = next(preset for preset in found if preset["id"] == "grok")
    assert grok["start"][0] == "custom-grok"


def _limit_harnesses(monkeypatch: pytest.MonkeyPatch, allowed: set[str]) -> None:
    real = shutil.which

    def which(name: str, *args: object, **kwargs: object) -> str | None:
        if name not in allowed and (name in _AGENT_CLIS or name == "foil-fake"):
            return None
        return real(name, *args, **kwargs)

    monkeypatch.setattr(shutil, "which", which)


def _write_preset(directory: Path, harness_id: str, program: str) -> None:
    (directory / f"{harness_id}.toml").write_text(
        f'id = "{harness_id}"\nstart = ["{program}", "{{prompt}}"]\n'
        f'turn = ["{program}", "{{session_id}}", "{{prompt}}"]\nsession_id = "generated"\n',
        encoding="utf-8",
    )


def test_scan_sorts_ids_by_code_point(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    bindir = tmp_path / "bin"
    bindir.mkdir()
    names = ["a-b", "a.b", "a_b", "mid"]
    harnesses = tmp_path / ".foil" / "harnesses"
    harnesses.mkdir(parents=True)
    (harnesses / "Alpha.toml").write_text("A\n", encoding="utf-8")
    (harnesses / "alpha.toml").write_text("a\n", encoding="utf-8")
    case_distinct = (harnesses / "Alpha.toml").read_text(encoding="utf-8") == "A\n"
    for path in (harnesses / "Alpha.toml", harnesses / "alpha.toml"):
        path.unlink(missing_ok=True)
    if case_distinct:
        names.extend(("Alpha", "alpha"))
    for name in names:
        _stub_program(bindir, name)
        _write_preset(harnesses, name, name)
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ.get('PATH', '')}")

    ids = [preset["id"] for preset in installed_presets(tmp_path)[0]]
    assert ids.index("grok") < ids.index("opencode")
    assert ids.index("grok") < ids.index("mid") < ids.index("opencode")
    assert ids.index("a-b") < ids.index("a.b") < ids.index("a_b")
    if case_distinct:
        assert ids.index("Alpha") < ids.index("alpha")
    else:
        # A case-insensitive volume cannot store both files. The scan uses
        # Python's default string order, which places Alpha before alpha.
        assert sorted(["alpha", "Alpha"]) == ["Alpha", "alpha"]
    assert ids == sorted(ids)


def test_scan_errors_when_nothing_is_installed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _hide_agent_clis(monkeypatch)
    assert installed_presets(tmp_path)[0] == []
    with pytest.raises(FoilError, match="no harness installed"):
        installed_harness(tmp_path)


def test_scan_skips_one_invalid_user_preset_and_returns_the_valid_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bindir = tmp_path / "bin"
    bindir.mkdir()
    _stub_program(bindir, "ok-agent")
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ.get('PATH', '')}")
    harnesses = tmp_path / ".foil" / "harnesses"
    harnesses.mkdir(parents=True)
    _write_preset(harnesses, "ok-agent", "ok-agent")
    (harnesses / "zz.toml").write_text('id = "zz"\n', encoding="utf-8")

    found, skipped = installed_presets(tmp_path)
    ids = [preset["id"] for preset in found]
    assert "ok-agent" in ids
    assert "zz" not in ids
    assert ("harnesses/zz.toml", "invalid preset") in skipped


def _fresh_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    repo = tmp_path / "project"
    repo.mkdir()
    _init_git_repository(repo)
    monkeypatch.chdir(repo)
    return repo


def test_user_id_sorts_between_builtins_and_fake_is_ignored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _fresh_repo(tmp_path, monkeypatch)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for name in ("delta", "foil-fake"):
        _stub_program(bindir, name)
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ.get('PATH', '')}")
    _limit_harnesses(monkeypatch, {"claude", "opencode", "delta", "foil-fake"})
    harnesses = store_root() / "harnesses"
    harnesses.mkdir(parents=True)
    _write_preset(harnesses, "delta", "delta")
    _write_preset(harnesses, "fake", "foil-fake")
    assert main(["init"]) == 0
    assert load_template(repo, "lead")["harness"][0]["id"] == "claude"
    assert load_template(repo, "implementer")["harness"][0]["id"] == "claude"
    assert load_template(repo, "reviewer")["harness"][0]["id"] == "delta"
    ids = [preset["id"] for preset in installed_presets(repo)[0]]
    assert ids == ["claude", "delta", "opencode"]


def test_same_program_counts_as_two_ids_and_one_id_fills_every_template(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _fresh_repo(tmp_path, monkeypatch)
    _limit_harnesses(monkeypatch, {"claude"})
    harnesses = store_root() / "harnesses"
    harnesses.mkdir(parents=True)
    _write_preset(harnesses, "extra", "claude")
    assert main(["init"]) == 0
    assert load_template(repo, "lead")["harness"][0]["id"] == "claude"
    assert load_template(repo, "reviewer")["harness"][0]["id"] == "extra"
    assert [preset["start"][0] for preset in installed_presets(repo)[0]] == ["claude", "claude"]

    (store_root() / "roles.toml").unlink()
    (store_root() / "mapping.toml").unlink()
    (harnesses / "extra.toml").unlink()
    assert main(["init"]) == 0
    for role in ("lead", "implementer", "reviewer"):
        assert load_template(repo, role)["harness"][0]["id"] == "claude"


def test_init_copies_every_persona_and_keeps_an_edit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _fresh_repo(tmp_path, monkeypatch)
    assert main(["init"]) == 0
    packaged = files("foil").joinpath("defaults", "personas")
    names = sorted(path.name for path in packaged.iterdir() if path.name.endswith(".md"))
    assert names == [
        "architect.md",
        "documentation-writer.md",
        "domain-designer.md",
        "implementer.md",
        "lead.md",
        "memory-curator.md",
        "requirements-analyst.md",
        "researcher.md",
        "reviewer.md",
        "role-designer.md",
        "ux-designer.md",
        "verifier.md",
    ]
    assert not (foil_root(repo) / "templates").exists()
    role_ids = [
        item["id"]
        for item in tomllib.loads((store_root() / "roles.toml").read_text(encoding="utf-8"))[
            "role"
        ]
    ]
    assert role_ids == [
        "lead",
        "implementer",
        "reviewer",
        "researcher",
        "requirements-analyst",
        "architect",
        "ux-designer",
        "verifier",
        "role-designer",
    ]
    for role in role_ids:
        template = load_template(repo, role)
        assert persona_text(template) == packaged.joinpath(f"{role}.md").read_text(encoding="utf-8")
    edited = store_root() / "personas" / "researcher.md"
    edited.parent.mkdir(parents=True, exist_ok=True)
    edited.write_text("custom researcher\n", encoding="utf-8")
    assert main(["init"]) == 0
    assert edited.read_text(encoding="utf-8") == "custom researcher\n"
    assert (
        persona_text(
            {
                "path": foil_root(repo) / "templates" / "researcher.toml",
                "persona": "personas/researcher.md",
            }
        )
        == "custom researcher\n"
    )


def test_init_without_a_harness_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = tmp_path / "project"
    repo.mkdir()
    _init_git_repository(repo)
    monkeypatch.chdir(repo)
    _hide_agent_clis(monkeypatch)
    assert main(["init"]) == 1
    assert capsys.readouterr().err == "foil: no harness installed\n"
    assert not foil_root(repo).exists()


def test_init_rerun_with_no_harness_keeps_templates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "project"
    repo.mkdir()
    _init_git_repository(repo)
    monkeypatch.chdir(repo)
    assert main(["init"]) == 0
    roles = store_root() / "roles.toml"
    maps = store_root() / "mapping.toml"
    before = (roles.read_bytes(), maps.read_bytes())
    _hide_agent_clis(monkeypatch)
    assert main(["init"]) == 0
    assert (roles.read_bytes(), maps.read_bytes()) == before


def test_init_refreshes_skills_and_leaves_templates_and_personas(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = tmp_path / "project"
    repo.mkdir()
    _init_git_repository(repo)
    monkeypatch.chdir(repo)
    assert main(["init"]) == 0
    first = capsys.readouterr().out
    packaged = files("foil").joinpath("defaults", "skills", "joined.md").read_bytes()
    header = packaged.decode().split("---", 2)[1]
    assert "name: joined" in header
    assert "description:" in header
    assert "Skill:" not in first
    root = foil_root(repo)
    assert not (root / "skills" / "joined.md").exists()
    assert not (root / "skills" / "lead.md").exists()
    assert not (root / "skills" / "worker.md").exists()
    stale_operator = root / "skills" / "operator.md"
    stale_operator.parent.mkdir(parents=True, exist_ok=True)
    stale_operator.write_text("old operator\n", encoding="utf-8")
    stale = root / "skills" / "lead.md"
    stale.parent.mkdir(parents=True, exist_ok=True)
    stale.write_text("old lead\n", encoding="utf-8")
    persona = store_root() / "personas" / "lead.md"
    persona.parent.mkdir(parents=True, exist_ok=True)
    persona.write_text("edited persona\n", encoding="utf-8")
    template = store_root() / "roles.toml"
    template_bytes = template.read_bytes()
    assert main(["init"]) == 0
    report = capsys.readouterr().out
    assert "Skill:" not in report
    assert not stale_operator.exists()
    assert not stale.exists()
    assert not (root / "skills" / "worker.md").exists()
    assert persona.read_text(encoding="utf-8") == "edited persona\n"
    assert template.read_bytes() == template_bytes


def test_init_refuses_a_skill_symlink(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = tmp_path / "project"
    repo.mkdir()
    _init_git_repository(repo)
    monkeypatch.chdir(repo)
    assert main(["init"]) == 0
    capsys.readouterr()
    outside = tmp_path / "outside.md"
    outside.write_text("keep\n", encoding="utf-8")
    skill = foil_root(repo) / "skills" / "operator.md"
    skill.parent.mkdir(parents=True, exist_ok=True)
    skill.symlink_to(outside)
    assert main(["init"]) == 0
    assert capsys.readouterr().err == ""
    assert not skill.exists() and not skill.is_symlink()
    assert outside.read_text(encoding="utf-8") == "keep\n"


def test_init_unlinks_a_skills_directory_symlink_without_following(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """F20: a symlink is unlinked and not followed. A skills directory link stays unread."""
    repo = tmp_path / "project"
    repo.mkdir()
    _init_git_repository(repo)
    monkeypatch.chdir(repo)
    assert main(["init"]) == 0
    capsys.readouterr()
    target = tmp_path / "real-skills"
    target.mkdir()
    (target / "operator.md").write_text("keep the target\n", encoding="utf-8")
    mode = target.stat().st_mode
    root = foil_root(repo)
    skills = root / "skills"
    if skills.is_symlink():
        skills.unlink()
    elif skills.exists():
        import shutil

        shutil.rmtree(skills)
    skills.symlink_to(target)
    assert main(["init"]) == 0
    assert capsys.readouterr().err == ""
    assert not skills.exists() and not skills.is_symlink()
    assert (target / "operator.md").read_text(encoding="utf-8") == "keep the target\n"
    assert target.is_dir() and not target.is_symlink()
    assert target.stat().st_mode == mode


def test_a_higher_persona_file_replaces_an_inline_body(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F22: a persona file at a higher layer replaces an inline body from a lower row.

    A line that is not a path stays inline when no higher file exists. A global
    file does not replace an inline body on a project row.
    """
    repo = tmp_path / "project"
    repo.mkdir()
    _init_git_repository(repo)
    monkeypatch.chdir(repo)
    assert main(["init"]) == 0
    root = foil_root(repo)
    roles = store_root() / "roles.toml"
    text = roles.read_text(encoding="utf-8")
    roles.write_text(
        text.replace('persona = "personas/lead.md"', 'persona = "inline lead body"', 1),
        encoding="utf-8",
    )
    assert persona_text(load_template(repo, "lead")) == "inline lead body"
    project_file = root / "personas" / "lead.md"
    project_file.parent.mkdir(parents=True)
    project_file.write_text("project file wins\n", encoding="utf-8")
    assert persona_text(load_template(repo, "lead")) == "project file wins\n"
    (root / "roles.toml").write_text(
        '[[role]]\nid = "lead"\npersona = "inline on the project"\n'
        "worktree = false\npermission = \"auto\"\n",
        encoding="utf-8",
    )
    global_file = store_root() / "personas" / "lead.md"
    global_file.parent.mkdir(parents=True, exist_ok=True)
    global_file.write_text("global file stays below\n", encoding="utf-8")
    assert persona_text(load_template(repo, "lead")) == "inline on the project"
    assert project_file.read_text(encoding="utf-8") == "project file wins\n"


def test_persona_text_resolves_a_template_that_has_no_path() -> None:
    """A template with no path still returns its inline body. No project is implied."""
    template = {"name": "implementer", "worktree": True, "persona": "none"}
    assert persona_text(template) == "none"


def test_init_reports_an_overridden_builtin_and_leaves_the_preset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = tmp_path / "project"
    repo.mkdir()
    _init_git_repository(repo)
    monkeypatch.chdir(repo)
    assert main(["init"]) == 0
    capsys.readouterr()
    harnesses = store_root() / "harnesses"
    harnesses.mkdir(parents=True)
    preset = (
        'id = "claude"\n'
        'start = ["claude", "{prompt}"]\nturn = ["claude", "{session_id}", "{prompt}"]\n'
        'session_id = "generated"\n'
        "env = []\n\n"
        "[permission]\n"
        "ask = []\n"
        "auto = []\n"
    )
    (harnesses / "claude.toml").write_text(preset, encoding="utf-8")
    (harnesses / "grok.toml").write_text(
        'id = "grok"\n'
        'start = ["grok", "{prompt}"]\nturn = ["grok", "{session_id}", "{prompt}"]\n'
        'session_id = "generated"\n'
        "env = []\n\n"
        "[permission]\n"
        "ask = []\n"
        "auto = []\n",
        encoding="utf-8",
    )
    (harnesses / "fake.toml").write_text('id = "fake"\n', encoding="utf-8")
    assert main(["init"]) == 0
    report = capsys.readouterr().out
    assert "Built-in presets overridden by harnesses: claude, grok\n" in report
    assert "fake" not in report.split("Built-in presets overridden", 1)[1].split("\n", 1)[0]
    assert (harnesses / "claude.toml").read_text(encoding="utf-8") == preset


def test_lead_persona_does_not_take_the_operator_role() -> None:
    root = Path(__file__).resolve().parents[1]
    personas = root / "src" / "foil" / "defaults" / "personas"
    texts = [path.read_text(encoding="utf-8") for path in sorted(personas.glob("*.md"))]
    texts.append((root / "skills" / "lead.md").read_text(encoding="utf-8"))
    texts.append((root / "skills" / "worker.md").read_text(encoding="utf-8"))
    for text in texts:
        assert "operator" not in text.lower()
    lead = (personas / "lead.md").read_text(encoding="utf-8").lower()
    assert "foil init" not in lead
    assert "kill --all" not in lead
    for word in ("spawn", "status", "roster", "memory", "board", "foil"):
        assert word not in lead
    for name in ("implementer.md", "reviewer.md"):
        text = (personas / name).read_text(encoding="utf-8").lower()
        for word in ("foil send", "foil seat", "foil memory", "board/mail", "board/notes"):
            assert word not in text
    for path in sorted(personas.glob("*.md")):
        text = path.read_text(encoding="utf-8").lower()
        assert "foil " not in text
        assert "board/" not in text


def _write_template(tmp_path: Path, body: str) -> None:
    directory = tmp_path / ".foil" / "templates"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "lead.toml").write_text(body, encoding="utf-8")


def test_legacy_string_harness_loads_as_one_entry() -> None:
    from foil.presets import parse_template_text

    loaded = parse_template_text(
        'harness = "claude"\nmodel = "opus"\nworktree = false\npermission = "ask"\n'
    )
    assert loaded["harness"] == [{"id": "claude", "model": "opus", "effort": ""}]


def test_one_entry_list_always_selects_that_entry() -> None:
    entry = {"id": "claude", "model": ""}
    for count in (0, 1, 5):
        assert select_harness([entry], count) is entry


def test_select_harness_walks_the_list() -> None:
    entries = [
        {"id": "claude", "model": "opus"},
        {"id": "codex", "model": "gpt-5.5"},
    ]
    chosen = [select_harness(entries, count)["id"] for count in range(3)]
    assert chosen == ["claude", "codex", "claude"]


def test_harness_list_rejects_ambiguous_empty_and_bad_entries(tmp_path: Path) -> None:
    rejected = [
        'model = "opus"\n\n[[harness]]\nid = "claude"\n',
        '[[harness]]\nid = "claude"\n\npersona = "x"\n',
        "harness = []\n",
        '[[harness]]\nmodel = "opus"\n',
        '[[harness]]\nid = ""\n',
        'harness = ["claude"]\n',
        '[[harness]]\nid = "claude"\ncolor = "red"\n',
    ]
    from foil.presets import parse_template_text

    for body in rejected:
        with pytest.raises(FoilError, match="invalid template"):
            parse_template_text(body)


def test_reviewer_persona_does_not_edit_files() -> None:
    root = Path(__file__).resolve().parents[1]
    text = (root / "src" / "foil" / "defaults" / "personas" / "reviewer.md").read_text(
        encoding="utf-8"
    )
    assert "do not edit files" in text.lower()


def test_harness_check_uses_a_global_preset_and_not_a_project_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The check passes on a global user preset alone, and fails if init opens a project file."""

    repo = _fresh_repo(tmp_path, monkeypatch)
    _hide_agent_clis(monkeypatch)
    home = Path(os.environ["FOIL_HOME"])
    bindir = tmp_path / "bin"
    bindir.mkdir()
    _stub_program(bindir, "only-global")
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ.get('PATH', '')}")
    (home / "harnesses").mkdir()
    _write_preset(home / "harnesses", "only-global", "only-global")
    assert not (foil_root(repo)).exists()

    opened: list[Path] = []
    real_read_text = Path.read_text

    def record_open(self: Path, *args: object, **kwargs: object) -> object:
        opened.append(self)
        return real_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", record_open)
    project_file = foil_root(repo) / "harnesses.toml"
    assert main(["init"]) == 0
    report = capsys.readouterr().out
    assert "only-global" in report
    assert project_file not in opened
    assert not project_file.exists()
    assert not (foil_root(repo) / "harnesses").exists()

    for path in (
        home / "roles.toml",
        home / "mapping.toml",
        foil_root(repo) / "roles.toml",
        foil_root(repo) / "mapping.toml",
    ):
        path.unlink(missing_ok=True)
    (foil_root(repo) / "harnesses").mkdir()
    project_file.write_text('id = "only-global"\n', encoding="utf-8")
    opened.clear()
    assert main(["init"]) == 0
    assert "only-global" in capsys.readouterr().out
    assert project_file not in opened


def test_packaged_model_list_is_the_installed_package(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The model list is the installed package, not a copy written beside the project."""

    repo = _fresh_repo(tmp_path, monkeypatch)
    assert main(["init"]) == 0
    root = foil_root(repo)
    assert not (root / "harnesses.toml").exists()
    packaged = files("foil").joinpath("defaults", "harnesses.toml")
    loaded = load_preset(repo, "claude")
    packaged_models = next(
        item["models"]
        for item in tomllib.loads(packaged.read_text(encoding="utf-8"))["harness"]
        if item["id"] == "claude"
    )
    assert loaded["models"] == packaged_models
    assert "sonnet" in loaded["models"]
    assert load_preset(repo, "fake")["models"] == []


def test_init_writes_three_lists_and_a_fleet_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _fresh_repo(tmp_path, monkeypatch)
    assert main(["init"]) == 0
    root = foil_root(repo)
    catalog = tomllib.loads(
        files("foil").joinpath("defaults", "harnesses.toml").read_text(encoding="utf-8")
    )
    claude = next(item for item in catalog["harness"] if item["id"] == "claude")
    assert "sonnet" in claude["models"]
    assert "opus" in claude["models"]
    assert not (root / "harnesses.toml").exists()
    roles = tomllib.loads((store_root() / "roles.toml").read_text(encoding="utf-8"))
    by_id = {item["id"]: item for item in roles["role"]}
    assert by_id["lead"]["description"].startswith("You oversee the fleet")
    assert by_id["implementer"]["worktree"] is True
    maps = tomllib.loads((store_root() / "mapping.toml").read_text(encoding="utf-8"))
    assigned = {item["role"]: item["harness"] for item in maps["map"]}
    assert assigned["lead"] == "claude"
    assert assigned["reviewer"] == "codex"
    assert not (root / "fleet.json").exists()
    assert (root / "fleets" / "main" / "board" / "room").is_dir()
    assert main(["init"]) == 0
    assert not (root / "fleet.json").exists()


def test_builtin_presets_turn_off_the_question_tool() -> None:
    from foil.presets import _packaged_catalog

    catalog = _packaged_catalog()
    claude = catalog["claude"]
    for argv in (claude["start"], claude["turn"]):
        index = argv.index("--disallowedTools")
        assert argv[index + 1] == "AskUserQuestion"
        # The tool list is variadic: the next token must be a flag, never the prompt.
        assert argv[index + 2].startswith("--")
        assert argv.index("{prompt}") < index
    content = catalog["opencode"]["set_env"]["OPENCODE_CONFIG_CONTENT"]
    assert json.loads(content)["permission"] == {"question": "deny"}


@pytest.mark.parametrize(
    "table",
    [
        'set_env = { FOIL_SEAT_ID = "x" }',
        'set_env = { GIT_DIR = "x" }',
        'set_env = { PATH = "x" }',
        'set_env = { HOME = "x" }',
        'set_env = { FORWARDED = "x" }',
        'set_env = { "1BAD" = "x" }',
        "set_env = { NUMBER = 1 }",
        'set_env = ["A=b"]',
        'set_env = { NUL = "a\\u0000b" }',
    ],
)
def test_set_env_refuses_reserved_forwarded_and_malformed_rows(table: str) -> None:
    from foil.presets import _parse_preset

    text = (
        'id = "custom"\nstart = ["custom", "{prompt}"]\n'
        'turn = ["custom", "{session_id}", "{prompt}"]\nsession_id = "generated"\n'
        f'env = ["FORWARDED"]\n{table}\nmodels = []\n\n'
        "[permission]\nask = []\nauto = []\n"
    )
    with pytest.raises(FoilError):
        _parse_preset(text, "custom")


def test_skills_route_questions_away_from_the_pane() -> None:
    skills = files("foil").joinpath("defaults", "skills")
    lead = skills.joinpath("lead.md").read_text(encoding="utf-8")
    worker = skills.joinpath("worker.md").read_text(encoding="utf-8")
    joined = skills.joinpath("joined.md").read_text(encoding="utf-8")
    for text in (lead, worker):
        assert "Nobody reads your pane." in text
        assert "Do not use your harness's own prompt" in text
    assert "## Questions for the human" in lead
    assert "Set `state: blocked` when the goal cannot go on without the answer." in lead
    assert "The human reads your chat. Ask there" in lead
    assert "You ask the human in your own chat" in joined
    assert "Escape" not in joined


def test_instructions_need_one_slot_in_start_and_in_turn(tmp_path: Path) -> None:
    folder = tmp_path / ".foil" / "harnesses"
    folder.mkdir(parents=True)
    start = 'start = ["grok", "{prompt}", "{instructions}"]'
    turn = 'turn = ["grok", "{session_id}", "{prompt}", "{instructions}"]'
    slot = 'instructions = ["--role", "{instruction}"]'
    bad = (
        f"{start}\n{turn}",
        f"{start}\n{turn}\ninstructions = []",
        f'{start}\n{turn}\ninstructions = ["--role", "x"]',
        f'{start}\n{turn}\ninstructions = ["--role", "{{prompt}}"]',
        f'{start}\nturn = ["grok", "{{session_id}}", "{{prompt}}"]\n{slot}',
        f'start = ["grok", "{{prompt}}"]\n{turn}\n{slot}',
        f'start = ["grok", "{{prompt}}", "{{instructions}}", "{{instructions}}"]\n{turn}\n{slot}',
        f'start = ["grok", "{{instructions}}", "{{permission}}", "{{prompt}}"]\n{turn}\n{slot}',
    )
    for body in bad:
        (folder / "grok.toml").write_text(
            f'id = "grok"\n{body}\nsession_id = "generated"\n', encoding="utf-8"
        )
        with pytest.raises(FoilError, match="invalid preset"):
            load_preset(tmp_path, "grok")
    (folder / "grok.toml").write_text(
        f'id = "grok"\n{start}\n{turn}\n{slot}\nsession_id = "generated"\n', encoding="utf-8"
    )
    preset = load_preset(tmp_path, "grok")
    assert expand_argv(preset, session_id="s", instruction="/x.md") == [
        "grok", "{prompt}", "--role", "/x.md"
    ]
    assert expand_argv(preset, session_id="s", turn=True, instruction="/x.md") == [
        "grok", "s", "{prompt}", "--role", "/x.md"
    ]


def test_a_preset_may_hand_over_the_plain_text_or_name_the_file_in_set_env(
    tmp_path: Path,
) -> None:
    from foil.presets import fill_set_env, system_slot

    folder = tmp_path / ".foil" / "harnesses"
    folder.mkdir(parents=True)
    head = 'id = "grok"\nsession_id = "generated"\n'
    start = 'start = ["grok", "{prompt}", "{instructions}"]\n'
    turn = 'turn = ["grok", "{session_id}", "{prompt}", "{instructions}"]\n'
    (folder / "grok.toml").write_text(
        f'{head}{start}{turn}instructions = ["--rules", "{{instruction_text}}"]\n',
        encoding="utf-8",
    )
    preset = load_preset(tmp_path, "grok")
    assert system_slot(preset)
    assert expand_argv(preset, session_id="s", turn=True, instruction="/x.md") == [
        "grok", "s", "{prompt}", "--rules", "{instruction_text}"
    ]
    config = '{"instructions":["{instruction}"]}'
    (folder / "grok.toml").write_text(
        f'{head}start = ["grok", "{{prompt}}"]\nturn = ["grok", "{{session_id}}", "{{prompt}}"]\n'
        f"set_env = {{ CONFIG = '{config}' }}\n",
        encoding="utf-8",
    )
    preset = load_preset(tmp_path, "grok")
    assert preset["instructions"] is None and system_slot(preset)
    filled = fill_set_env(preset, '/a "b"\\c.md')
    assert json.loads(filled["CONFIG"]) == {"instructions": ['/a "b"\\c.md']}
    assert preset["set_env"]["CONFIG"] == config
    # The master has no instruction file: the list item goes, the rest stays.
    assert json.loads(fill_set_env(preset, None)["CONFIG"]) == {"instructions": []}
    opencode = load_preset(tmp_path, "opencode")
    assert json.loads(fill_set_env(opencode, None)["OPENCODE_CONFIG_CONTENT"]) == {
        "permission": {"question": "deny"}, "instructions": []
    }
    (folder / "grok.toml").write_text(
        f'{head}start = ["grok", "{{prompt}}"]\nturn = ["grok", "{{session_id}}", "{{prompt}}"]\n'
        "set_env = { RULES = '{instruction}', KEEP = 'x' }\n",
        encoding="utf-8",
    )
    assert fill_set_env(load_preset(tmp_path, "grok"), None) == {"KEEP": "x"}
    (folder / "grok.toml").write_text(
        f'{head}start = ["grok", "{{prompt}}"]\nturn = ["grok", "{{session_id}}", "{{prompt}}"]\n'
        "set_env = { CONFIG = '{}' }\n",
        encoding="utf-8",
    )
    assert not system_slot(load_preset(tmp_path, "grok"))


def test_a_preset_without_instructions_has_no_slot(tmp_path: Path) -> None:
    from foil.presets import system_slot

    for harness in ("agy", "opencode", "fake"):
        preset = load_preset(tmp_path, harness)
        assert preset["instructions"] is None
        assert "{instructions}" not in expand_argv(preset, instruction="/i.md")
    for harness in ("claude", "codex", "grok"):
        assert load_preset(tmp_path, harness)["instructions"] is not None
    # Every packaged preset but agy and the fake hands the file over each turn (F23).
    slotted = {name for name in BUILTIN_IDS if system_slot(load_preset(tmp_path, name))}
    assert slotted == {"claude", "codex", "grok", "opencode"}
