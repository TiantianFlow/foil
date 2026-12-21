"""S4: skill files use only the section 6 command surface."""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from foil import __version__
from tests.sections import placement_for

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "skills"

_SHARED = {"--as", "--project"}

FLAGS = {
    ("init",): set(_SHARED),
    ("--version",): set(),
    ("seat", "spawn"): {"--name", "--task", *_SHARED},
    ("seat", "kill"): {"--all", *_SHARED},
    ("seat", "resume"): set(_SHARED),
    ("seat", "renew"): {"--harness", *_SHARED},
    ("seat", "model"): set(_SHARED),
    ("seat", "list"): {"--json", "--archived", "--all-fleets", *_SHARED},
    ("seat", "archive"): set(_SHARED),
    ("seat", "peek"): {"--lines", "--json", *_SHARED},
    ("seat", "join"): {"--harness", "--session", "--take", *_SHARED},
    ("seat", "leave"): set(_SHARED),
    ("send",): set(_SHARED),
    ("post",): {"--re", "--decline", "--members", "--close", *_SHARED},
    ("mail", "read"): {"--json", *_SHARED},
    ("mail", "list"): {"--json", "--sent", "--new", *_SHARED},
    ("mail", "wait"): {"--timeout", "--wake", "--all-fleets", "--json", *_SHARED},
    ("board", "read"): {"--json", *_SHARED},
    ("board", "list"): {"--json", "--open", "--mine", *_SHARED},
    ("memory", "add"): {"--replaces", *_SHARED},
    ("memory", "accept"): set(_SHARED),
    ("memory", "reject"): set(_SHARED),
    ("memory", "list"): {"--all", "--json", *_SHARED},
    ("roster", "list"): {"--json", *_SHARED},
    ("roster", "show"): {"--json", *_SHARED},
    # Section 6 lists the valueless `--project` on roster add, update, and remove.
    # `--as` is allowed there too. The store key is `foil --project KEY` before
    # the subcommand, so a skill line does not put KEY on that `--project`.
    ("roster", "add"): {"--from", "--project", "--base", "--as"},
    ("roster", "update"): {"--project", "--base", "--as"},
    ("roster", "remove"): {"--project", "--base", "--as"},
    ("bridge",): set(_SHARED),
    ("journal",): {"--follow", "--since", "--json", *_SHARED},
    ("decide",): {"--why", *_SHARED},
    ("inbox",): {"--all-fleets", "--all-projects", "--json", *_SHARED},
    ("brief",): {"--all-projects", "--json", *_SHARED},
    ("master", "start"): {"--harness", *_SHARED},
    ("master", "stop"): set(_SHARED),
    ("master", "renew"): {"--harness", *_SHARED},
    ("master", "mode"): set(_SHARED),
    ("fleet", "pause"): set(_SHARED),
    ("fleet", "resume"): set(_SHARED),
    ("fleet", "merge"): {"--into", *_SHARED},
    ("fleet", "target"): set(_SHARED),
}

ROLE_COMMANDS = {
    "operator.md": {
        ("--version",),
        ("init",),
        ("seat", "spawn"),
        ("seat", "join"),
        ("seat", "list"),
        ("seat", "kill"),
        ("seat", "archive"),
        ("send",),
        ("mail", "wait"),
        ("roster", "list"),
        ("roster", "add"),
        ("roster", "update"),
        ("roster", "remove"),
        ("fleet", "merge"),
        ("fleet", "target"),
        ("inbox",),
    },
    # The long procedures the operator skill points at (F25).
    "operator-reference.md": {
        ("bridge",),
        ("fleet", "target"),
        ("inbox",),
        ("init",),
    },
    "joined.md": {
        ("decide",),
        ("seat", "join"),
        ("seat", "leave"),
        ("seat", "spawn"),
        ("seat", "kill"),
        ("seat", "renew"),
        ("send",),
        ("mail", "wait"),
    },
    "lead.md": {
        # The roster-before-init sentence names `foil init`.
        ("init",),
        ("seat", "spawn"),
        ("seat", "kill"),
        ("seat", "archive"),
        ("seat", "resume"),
        ("seat", "renew"),
        ("seat", "model"),
        ("seat", "list"),
        ("seat", "peek"),
        ("send",),
        ("post",),
        ("mail", "read"),
        ("mail", "list"),
        ("board", "read"),
        ("board", "list"),
        ("memory", "add"),
        ("memory", "list"),
        ("memory", "accept"),
        ("memory", "reject"),
        ("roster", "list"),
        ("roster", "show"),
        ("roster", "update"),
        ("decide",),
    },
    # `foil board list --open --mine` is in the shared contract of every instruction file.
    "worker.md": {
        ("send",),
        ("post",),
        ("mail", "read"),
        ("mail", "list"),
        ("board", "read"),
        ("seat", "list"),
        ("seat", "peek"),
        ("memory", "add"),
        ("memory", "list"),
        ("decide",),
    },
    "master.md": {
        ("init",),
        ("seat", "list"),
        ("seat", "renew"),
        ("seat", "model"),
        ("send",),
        ("mail", "read"),
        ("board", "read"),
        ("brief",),
        ("inbox",),
        ("fleet", "pause"),
        ("fleet", "resume"),
        ("seat", "peek"),
        ("master", "mode"),
        ("roster", "list"),
        ("roster", "show"),
    },
}

FORBIDDEN = (
    "--state-dir",
    "--fleet",
    "--actor",
    "message-status",
    "ack-message",
    "notepad",
    "foil seats",
)

# A backtick name is a command when it is `foil <words>`. `foil:` is an error string.
_INVOCATION = re.compile(r"`(foil [^`]*)`")
_FENCE = re.compile(r"```text\n(.*?)```", re.DOTALL)


def _invocations(text: str) -> list[str]:
    found = _INVOCATION.findall(text)
    for block in _FENCE.findall(text):
        for line in block.splitlines():
            stripped = line.strip()
            if stripped.startswith("foil "):
                found.append(stripped)
    return found


def _command(tokens: list[str]) -> tuple[str, ...]:
    if tokens[:2] == ["foil", "seat"]:
        return ("seat", tokens[2])
    if tokens[1:2] in (["memory"], ["mail"], ["board"], ["roster"], ["master"], ["fleet"]):
        return (tokens[1], tokens[2])
    return (tokens[1],)


def _flags(tokens: list[str], command: tuple[str, ...]) -> list[str]:
    start = 1 + len(command)
    return [token for token in tokens[start:] if token.startswith("-") and token != "-"]


_LOOKUP = ("packaged", "global", "project", "fleet")

_LAYER_THEN = re.compile(
    r"\b(packaged|global|project|fleet)\b"
    r"(?:\s*,?\s+then\s+\b(packaged|global|project|fleet)\b)+",
    re.IGNORECASE,
)

# Phrases that state a layering other than packaged, then global, then project, then fleet.
_OTHER_LAYERING = (
    "three lists in the project folder",
    "The roster is `roles.toml` and `mapping.toml` in the project folder.",
    "Personas live in `templates/personas/`",
    "Personas live in the project folder's `templates/personas/`",
    "`init` copies every packaged persona",
    "nowhere to add a preset",
    "overridden by the project folder's `harnesses/`",
    "replaces the operator skill",
    "`Updated skills:",
    "`Skills: current`",
    "`<project folder>/harnesses/",
    "`templates/personas/",
    "It writes `harnesses.toml`, `roles.toml`, and `mapping.toml` when they are missing.",
)


def _layer_orders(text: str) -> list[tuple[str, ...]]:
    found: list[tuple[str, ...]] = []
    for match in _LAYER_THEN.finditer(text):
        names = tuple(
            part.lower()
            for part in re.findall(
                r"packaged|global|project|fleet", match.group(0), re.IGNORECASE
            )
        )
        found.append(names)
    return found


def _follows_lookup(order: tuple[str, ...]) -> bool:
    index = 0
    for name in order:
        while index < len(_LOOKUP) and _LOOKUP[index] != name:
            index += 1
        if index == len(_LOOKUP):
            return False
        index += 1
    return True


def _layering_problems(label: str, text: str) -> list[str]:
    problems: list[str] = []
    orders = _layer_orders(text)
    # A text that never touches the roster (the joined skill) need not restate it.
    if _LOOKUP not in orders and "roster" in text:
        problems.append(
            f"{label}: does not describe the lookup "
            "packaged, then global, then project, then fleet"
        )
    for order in orders:
        if not _follows_lookup(order):
            shown = ", then ".join(order)
            problems.append(f"{label}: describes a different layering ({shown})")
    for phrase in _OTHER_LAYERING:
        if phrase in text:
            problems.append(f"{label}: describes a different layering ({phrase})")
    return problems


def _foil_invocations(text: str) -> list[str]:
    found = _invocations(text)
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("foil "):
            found.append(stripped)
    return list(dict.fromkeys(found))


def _command_problems(label: str, text: str) -> list[str]:
    problems: list[str] = []
    for invocation in _foil_invocations(text):
        cleaned = invocation.replace("[", " ").replace("]", " ")
        try:
            tokens = shlex.split(cleaned)
        except ValueError as exc:
            problems.append(f"{label}: cannot parse {invocation!r} ({exc})")
            continue
        if len(tokens) < 2 or tokens[0] != "foil":
            problems.append(f"{label}: unknown command {invocation}")
            continue
        try:
            command = _command(tokens)
        except IndexError:
            problems.append(f"{label}: unknown command {invocation}")
            continue
        if command not in FLAGS:
            problems.append(f"{label}: unknown command {invocation}")
            continue
        unknown = set(_flags(tokens, command)) - FLAGS[command]
        if unknown:
            problems.append(f"{label}: flags {sorted(unknown)} in {invocation}")
    return problems


def _settings_texts(root: Path) -> list[tuple[str, str]]:
    from foil.lifecycle import _instruction

    packaged = ROOT / "src" / "foil" / "defaults" / "skills"
    texts: list[tuple[str, str]] = []
    for name in ("operator.md", "joined.md", "lead.md", "worker.md", "master.md"):
        texts.append(
            (
                f"src/foil/defaults/skills/{name}",
                (packaged / name).read_text(encoding="utf-8"),
            )
        )
        texts.append((f"skills/{name}", (SKILLS / name).read_text(encoding="utf-8")))
    instruction = _instruction(
        root,
        "implementer-1",
        {"name": "implementer", "worktree": True, "persona": "none"},
        restarted=False,
        placement=placement_for(root, "implementer-1", "own"),
    )
    texts.append(("worker instruction", instruction))
    return texts


def _joined_instruction(repo: Path) -> str:
    from foil.lifecycle import _instruction

    return _instruction(
        repo,
        "lead",
        {"name": "lead", "worktree": False, "persona": "none"},
        restarted=False,
        placement=placement_for(repo, "lead", "joined"),
    )


def settings_surface_problems(root: Path) -> list[str]:
    problems: list[str] = []
    for label, text in _settings_texts(root):
        problems.extend(_command_problems(label, text))
        problems.extend(_layering_problems(label, text))
    return problems


def test_only_the_five_skills_and_the_operator_reference_remain() -> None:
    assert SKILLS.is_dir()
    assert sorted(path.name for path in SKILLS.glob("*.md")) == [
        "joined.md",
        "lead.md",
        "master.md",
        "operator-reference.md",
        "operator.md",
        "worker.md",
    ]


def test_skill_links_point_at_the_packaged_files() -> None:
    packaged = ROOT / "src" / "foil" / "defaults" / "skills"
    for name in (
        "joined.md",
        "lead.md",
        "master.md",
        "operator-reference.md",
        "operator.md",
        "worker.md",
    ):
        link = SKILLS / name
        assert link.is_symlink()
        assert link.resolve() == (packaged / name).resolve()


def test_joined_skill_spawns_a_lead_only_from_the_handoff() -> None:
    text = (SKILLS / "joined.md").read_text(encoding="utf-8")
    spawns = []
    for invocation in _invocations(text):
        tokens = shlex.split(invocation)
        if tokens[:3] == ["foil", "seat", "spawn"] and "lead" in tokens:
            spawns.append(invocation)
    assert spawns == [
        'foil seat spawn lead --task "Read board/handoffs/lead.md, then continue the goal."',
    ]
    assert "foil seat join lead" in text
    assert "`foil send user`" in text.split("## What differs", 1)[1].split("\n## ", 1)[0]
    assert "three quiet timeouts in a row" in text


def test_operator_starts_a_fleet_with_the_humans_goal() -> None:
    text = (SKILLS / "operator.md").read_text(encoding="utf-8")
    assert 'foil seat spawn lead --task "the human\'s goal"' in text
    assert "FOIL_FLEET=docs foil seat spawn lead --task" in text
    assert "foil seat join lead" in text
    join = text.split("## Join as lead, when the human asks", 1)[1].split("\n## ", 1)[0]
    assert "tokens" in join and "only when the human asks" in join
    assert "You do not plan the goal" in text


def test_onboarding_sentence_names_the_install_source() -> None:
    sentence = (
        "Install Foil from https://github.com/TiantianFlow/foil, "
        "onboard this repository with it, and start a fleet. My goal: <goal>."
    )
    assert "github.com/TiantianFlow/foil" in sentence
    for name in ("README.md", "README.zh-CN.md"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert sentence in text


def test_permission_is_per_template_in_the_onboarding_docs() -> None:
    for relative in ("README.md", "README.zh-CN.md", "skills/operator.md"):
        text = (ROOT / relative).read_text(encoding="utf-8")
        assert "roles.toml" in text, relative
    for relative in ("README.md", "README.zh-CN.md"):
        text = (ROOT / relative).read_text(encoding="utf-8")
        assert "mapping.toml" in text, relative
    for relative in ("README.md", "skills/operator.md"):
        text = (ROOT / relative).read_text(encoding="utf-8")
        for name in ("lead", "implementer", "reviewer"):
            assert name in text, relative
    for relative in ("README.md", "skills/operator.md"):
        text = (ROOT / relative).read_text(encoding="utf-8")
        assert "on the lead alone does not" in text
    chinese = (ROOT / "README.zh-CN.md").read_text(encoding="utf-8")
    assert "不会让工人席位无人值守" in chinese


def test_skill_commands_exist_in_section_6() -> None:
    for name, allowed in ROLE_COMMANDS.items():
        text = (SKILLS / name).read_text(encoding="utf-8")
        for token in FORBIDDEN:
            assert token not in text, f"{name} mentions {token}"
        seen: set[tuple[str, ...]] = set()
        for invocation in _invocations(text):
            tokens = shlex.split(invocation)
            assert tokens and tokens[0] == "foil", invocation
            command = _command(tokens)
            assert command in FLAGS, f"{name}: unknown command {invocation}"
            assert command in allowed, f"{name}: command not for this role {invocation}"
            unknown = set(_flags(tokens, command)) - FLAGS[command]
            assert not unknown, f"{name}: flags {sorted(unknown)} in {invocation}"
            seen.add(command)
        assert seen == allowed, f"{name}: commands {seen} != {allowed}"


def test_skills_match_section_6_and_the_settings_lookup(tmp_path: Path) -> None:
    """Fail when skill text leaves section 6 or states another settings lookup."""

    problems = settings_surface_problems(tmp_path)
    assert problems == [], (
        "skill text names a command or flag section 6 does not list, "
        "or describes a different layering:\n" + "\n".join(problems)
    )


def test_lead_skill_keeps_a_checklist() -> None:
    text = (SKILLS / "lead.md").read_text(encoding="utf-8")
    assert "## Checklist" in text
    assert "- [ ]" in text
    assert "- [x]" in text
    assert "every item is ticked" in text


def test_onboarding_says_who_answers_a_dialog() -> None:
    """Issue 24: the pages a new user follows agree on the dialog rule."""

    for relative in ("README.md", "skills/operator.md", "docs/demo.md"):
        text = (ROOT / relative).read_text(encoding="utf-8")
        assert "folder-trust" not in text, relative
        assert "approval dialog" not in text, relative
        assert "opt-in" in text, relative
        assert "reports any prompt it sees rather than answering it" not in text
    skill = (SKILLS / "operator.md").read_text(encoding="utf-8")
    assert "Write board/status.md with state: done" not in skill
    assert "no installed eligible harness" in skill
    assert "foil: no harness installed" in skill
    readme_order = (ROOT / "README.md").read_text(encoding="utf-8")
    assert readme_order.index("onboard this repository") < readme_order.index("foil roster list")
    by_hand = readme_order.split("### By hand", 1)[1].split("### If nothing happens", 1)[0]
    assert by_hand.index("note its `updated`") < by_hand.index("foil seat spawn")
    zh = (ROOT / "README.zh-CN.md").read_text(encoding="utf-8")
    assert zh.index("onboard this repository") < zh.index("foil roster list")
    zh_hand = zh.split("### 手动操作", 1)[1].split("### 如果什么都没发生", 1)[0]
    assert zh_hand.index("先记下它的 `updated`") < zh_hand.index("foil seat spawn")
    assert "Read the whole report before you staff" in skill
    assert "1. Which harnesses are installed" not in skill
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    started = readme.split("## Get started", 1)[1].split("### By hand", 1)[0]
    assert "Limits" in started
    chinese = (ROOT / "README.zh-CN.md").read_text(encoding="utf-8")
    assert "而不是替你回答" not in chinese
    zh_started = chinese.split("## 开始使用", 1)[1].split("### 手动操作", 1)[0]
    assert "限制" in zh_started
    assert "文件夹信任" not in zh_started
    assert "leaves those for you" in started
    assert "留给你" in zh_started
    assert "审批对话框" not in zh_started
    requirements = (ROOT / "docs" / "requirements.md").read_text(encoding="utf-8")
    onboarding = requirements.split("### Onboarding", 1)[1].split("## 4.", 1)[0]
    assert "Onboarding adds no command or flag" in onboarding
    assert "an approval prompt, or an error" not in onboarding


def test_skills_state_the_channel_choice() -> None:
    joined = (SKILLS / "joined.md").read_text(encoding="utf-8")
    lead = (SKILLS / "lead.md").read_text(encoding="utf-8")
    worker = (SKILLS / "worker.md").read_text(encoding="utf-8")
    requirements = (ROOT / "docs" / "requirements.md").read_text(encoding="utf-8")
    section_8 = requirements.split("## 8. Skills", 1)[1].split("## 9.", 1)[0]
    rows = {
        line.split("|", 2)[1].strip(): line
        for line in section_8.splitlines()
        if line.startswith("| `")
    }
    step_5 = requirements.split("5. Seats send short messages", 1)[1].split("\n6. ", 1)[0]
    shared = (
        "Send is one seat. Post is a room's members.",
        "A worker replies in a room and does not open one.",
        "A decline writes a file and wakes nobody.",
        "Status still comes from `status.md`.",
        "`foil send` one seat when the point is for that seat alone: a question or a correction.",
        "`foil post` when more than one other seat needs the same point.",
        "`foil post` when other seats need the point, not the lead alone.",
        "The task file is the brief, and the mail is the pointer to it.",
        "The result file is the report. The mail is the pointer.",
        "A note wakes nobody.",
        "A note under `board/notes/` is scratch that wakes nobody.",
        "Do not put the result or a decision there.",
        "Do not continue a thread by mailing another seat.",
    )
    for sentence in shared:
        assert sentence in step_5
    joined_rules = (
        "asks the human in its own chat, not with `foil send user`",
        "commits or sets aside its own work in progress before it spawns",
        "does not implement the fleet's goal or grade its own coordination",
        "three quiet timeouts in a row",
    )
    lead_rules = (
        "Write the plan into `board/status.md`, including the checklist.",
        "Write each piece of work as `board/tasks/<id>.md`. That file is the brief.",
        "`foil seat spawn --task` writes a mail file whose text is the task string.",
        "It does not write the task file.",
        "The task file is the brief, and the mail is the pointer to it.",
        "The seat follows the task file, not a second copy of the brief in the mail body.",
        "`--task` is the text of the first mail.",
        "Pass the task file's path.",
        "Foil does not write the task file.",
        "The role instructions arrive in the first prompt.",
        "`foil send` one seat when the point is for that seat alone: a question or a correction.",
        "`foil post` when more than one other seat needs the same point.",
        "Do not continue a thread by mailing another seat.",
        "A note under `board/notes/` is scratch that wakes nobody.",
        "Decisions, briefs, and results go in the task, result, and status files.",
        "A path under `board/room/` is `foil board read`.",
        "Implementation belongs in a seat whose template sets `worktree` to true.",
    )
    worker_rules = (
        "Read the task file your mail points at, then the rest of your mail, before you act.",
        "Write the result at `board/results/<id>.md`.",
        "`foil send lead` that the result is ready.",
        "The result file is the report.",
        "The mail is the pointer.",
        "A question or a result for the lead alone is `foil send lead`.",
        "`foil post` when other seats need the point, not the lead alone.",
        "A worker asks the lead to open a room or to bring in a seat.",
        "Do not continue a thread by mailing another seat.",
        "A note under `board/notes/` is scratch that wakes nobody.",
        "Do not put the result or a decision there.",
        "A path under `board/room/` is `foil board read`.",
    )
    for phrase in joined_rules:
        assert phrase in rows["`joined`"], phrase
    for phrase in ("in your own chat, not with `foil send user`", "Commit or set aside",
                   "You do not implement the fleet's goal", "three quiet timeouts in a row"):
        assert phrase in joined, phrase
    for sentence in lead_rules:
        assert sentence in lead, sentence
        if sentence != "Implementation belongs in a seat whose template sets `worktree` to true.":
            assert sentence in rows["`lead`"], sentence
    assert "`--task` carries only the goal" not in lead
    assert "`--task` carries only the goal" not in rows["`lead`"]
    from foil.lifecycle import _SHARED_RULES

    # The shared contract in every seat's file carries the rules both skills repeated.
    shared = " ".join(_SHARED_RULES)
    for sentence in worker_rules:
        assert sentence in worker or sentence in shared, sentence
        assert sentence in rows["`worker`"], sentence
    assert "is a room file" not in lead


def test_no_skill_types_into_a_pane() -> None:
    """Turns are headless: no skill clears a dialog, and Foil has no key-sending code."""

    for name in ("joined.md", "lead.md", "master.md", "operator-reference.md", "worker.md"):
        text = (SKILLS / name).read_text(encoding="utf-8")
        assert "folder-trust" not in text, name
        assert "send-keys" not in text, name
        # The observe kind is named nudge. A leftover "nudge" would be a pane poke.
        remaining = text.lower()
        for phrase in ("`nudge`", "would nudge", "- nudge"):
            remaining = remaining.replace(phrase, "")
        assert "nudge" not in remaining, name
    source = ROOT / "src" / "foil"
    for path in source.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "send-keys" not in text, path
    requirements = (ROOT / "docs" / "requirements.md").read_text(encoding="utf-8")
    f12 = next(line for line in requirements.splitlines() if line.startswith("| F12 |"))
    assert "Nothing types into a seat's pane: Foil sends no keys" in f12


def test_joined_lead_stops_waiting_after_quiet_timeouts() -> None:
    """Issue 92: a wait that backs off ends, and says so."""

    text = (SKILLS / "joined.md").read_text(encoding="utf-8")
    section = text.split("## Hearing from the fleet", 1)[1].split("\n## ", 1)[0]
    assert "three quiet timeouts in a row" in section
    assert "foil mail wait --timeout 0" in section
    requirements = (ROOT / "docs" / "requirements.md").read_text(encoding="utf-8")
    f41 = next(line for line in requirements.splitlines() if line.startswith("| F41 |"))
    assert "quiet waits in a row" in f41


def test_bridge_skill_install_and_transcript_fallback() -> None:
    operator = (SKILLS / "operator.md").read_text(encoding="utf-8")
    assert "`foil-bridge` is on `PATH` and the human agrees" in operator
    reference = (SKILLS / "operator-reference.md").read_text(encoding="utf-8")
    viewer = reference.split("## The viewer", 1)[1].split("\n## ", 1)[0]
    assert "`foil-bridge` is on `PATH` and the human agrees" in viewer
    assert "do not push it" in viewer

    master = (SKILLS / "master.md").read_text(encoding="utf-8")
    assert "`foil-bridge transcript" in master
    assert "convenience" in master
    assert "when the addon is absent, use `foil seat peek`" in master


SCHEDULE_RULES = (
    "pick the interval from the work's phase",
    "Every five to ten minutes only while a seat is mid-task on a change you are driving",
    "and for a few hours at most.",
    "hourly, then every few hours or daily",
    "Never leave a five- or ten-minute schedule running for more than a day.",
    "schedule one check for then instead of a repeating one",
    "Give every schedule an end condition",
    "delete the schedule once it holds",
    "Tell the human the interval, the end condition, and the log file",
    "your next session reads that log before anything else",
)


def test_the_operator_reads_the_scheduled_check_rule(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Issue 157: the rule is in the scheduling agent's own skill, not only in the README.

    The operator schedules checks; a joined lead is short-lived and points at that rule.
    """
    from foil.lifecycle import _skill_parts, init_project

    text = (SKILLS / "operator.md").read_text(encoding="utf-8")
    section = text.split("## Hearing from the fleets", 1)[1].split("\n## ", 1)[0]
    for phrase in SCHEDULE_RULES:
        assert phrase in section, phrase
    assert "foil mail wait --all-fleets --timeout 0" in section
    assert "README recipe" not in text
    repo = tmp_path.resolve()
    subprocess.run(["git", "-C", str(repo), "init", "--quiet"], check=True, capture_output=True)
    monkeypatch.chdir(repo)
    init_project(str(repo))
    sections = "\n".join(_skill_parts(repo, "lead", True, True)[1].values())
    joined = _joined_instruction(repo) + sections
    assert "operator skill's Hearing from the fleets" in joined
    lead = (SKILLS / "lead.md").read_text(encoding="utf-8")
    assert "end your turn instead of polling" in lead
    assert "double the wait" in lead


def test_readme_scheduled_check_is_hourly_with_an_end_condition() -> None:
    """Issue 157: the published recipe is not a fixed half-hour poll with no end."""

    for name, phrases in (
        ("README.md", ("Pick the interval from the work's phase", "more than a day",
                       "end condition", "delete it once that holds")),
        ("README.zh-CN.md",
         ("间隔按工作所处的阶段来定", "不要连续跑超过一天", "结束条件", "删掉它")),
    ):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "*/30 * * * *" not in text, name
        assert "0 * * * * cd REPO && PATH=YOUR_PATH foil mail wait --all-fleets --timeout 0" in text
        for phrase in phrases:
            assert phrase in text, (name, phrase)


def test_the_lead_checks_a_method_that_comes_with_the_goal() -> None:
    """A method in the goal is a proposal; the lead verifies results and chooses."""

    lead = (SKILLS / "lead.md").read_text(encoding="utf-8")
    persona = (ROOT / "src" / "foil" / "defaults" / "personas" / "lead.md").read_text(
        encoding="utf-8"
    )
    decisions = lead.split("## Decisions you ask, not make", 1)[1].split("\n## ", 1)[0]
    assert "follow it." not in decisions
    assert "accept it or send it back" in lead
    for text in (lead, persona):
        assert "A method, a cause, or a fix" in text
        assert "Do not follow it unchecked, and do not drop it quietly." in text
    assert "a seat proposes it" in persona
    assert "The human's answer to a question you asked is the decision" in persona
    assert "The human's answer to a question in `status.md` `questions` is the decision" in lead


def test_lead_section_8_uses_roster_commands() -> None:
    text = (ROOT / "docs" / "requirements.md").read_text(encoding="utf-8")
    section_8 = text.split("## 8. Skills", 1)[1].split("## 9.", 1)[0]
    lead = next(line for line in section_8.splitlines() if line.startswith("| `lead`"))
    assert "foil roster list" in lead
    assert "foil roster add" in lead
    assert "editing template files" not in lead
    assert "write `.foil/templates/<role>.toml`" not in lead


def test_requirements_define_the_checklist() -> None:
    text = (ROOT / "docs" / "requirements.md").read_text(encoding="utf-8")
    section_74 = text.split("### 7.4 Board files", 1)[1].split("### 7.5", 1)[0]
    assert "## Checklist" in section_74
    section_8 = text.split("## 8. Skills", 1)[1].split("## 9.", 1)[0]
    rows = {
        line.split("|", 2)[1].strip(): line
        for line in section_8.splitlines()
        if line.startswith("| `")
    }
    assert "checklist" in rows["`lead`"]


def test_demos_show_the_current_init_pointer_and_fleet_board() -> None:
    """The illustrated run matches this version's init pointer and fleet board."""

    for relative in ("docs/demo.md", "docs/demo.zh-CN.md"):
        text = (ROOT / relative).read_text(encoding="utf-8")
        assert f"foil {__version__}" in text
        assert "foil 0.4.0" not in text
        assert "foil 0.3.1" not in text
        assert "fleets/main/board/mail/" in text
        assert "your-repo-1a2b3c/skills/operator.md" not in text


def test_scenario_1_status_checklist_matches_the_demos() -> None:
    fixture = json.loads(
        (ROOT / "tests" / "fixtures" / "scenario-1" / "scripts" / "lead.json").read_text(
            encoding="utf-8"
        )
    )
    written = next(
        action["text"]
        for step in fixture["steps"]
        for action in step["do"]
        if action.get("write") == "board/status.md"
    )
    body = written[written.index("## Checklist") :]
    for relative in ("docs/demo.md", "docs/demo.zh-CN.md"):
        assert body in (ROOT / relative).read_text(encoding="utf-8")


_ROSTER_BEFORE_INIT = (
    "An unflagged roster command, outside a fleet, reads or writes the global layer "
    "and works in a git checkout before `foil init`. "
    "It does not print `foil: not initialized`."
)


def test_operator_and_lead_skills_state_roster_before_init() -> None:
    """Section 8: operator and lead say an unflagged roster command works before init."""
    packaged = ROOT / "src" / "foil" / "defaults" / "skills"
    for name in ("operator.md", "lead.md"):
        assert _ROSTER_BEFORE_INIT in (packaged / name).read_text(encoding="utf-8")
    assert _ROSTER_BEFORE_INIT not in (packaged / "worker.md").read_text(encoding="utf-8")


def test_lead_instruction_names_global_lists_and_existing_overrides(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F24: the lead instruction names the global lists and only project paths that exist."""
    from foil.lifecycle import _instruction, init_project
    from foil.project import foil_root, store_root

    repo = tmp_path.resolve()
    subprocess.run(
        ["git", "-C", str(repo), "init", "--quiet"],
        check=True,
        capture_output=True,
    )
    monkeypatch.chdir(repo)
    init_project(str(repo))
    project = foil_root(repo)
    (project / "mapping.toml").write_text(
        '[[map]]\nrole = "lead"\nharness = "codex"\n',
        encoding="utf-8",
    )
    (project / "harnesses").mkdir()
    text = _instruction(
        repo,
        "lead",
        {"name": "lead", "worktree": False, "persona": "none"},
        restarted=False,
        placement=placement_for(repo, "lead", "own"),
    )
    root = store_root()
    for name in ("harnesses.toml", "roles.toml", "mapping.toml"):
        assert f"`{root / name}`" in text
    assert f"`{project / 'mapping.toml'}`" in text
    assert f"`{project / 'harnesses'}`" in text
    for name in ("roles.toml", "harnesses.toml", "personas"):
        assert f"`{project / name}`" not in text
    assert "defaults/harnesses.toml" not in text


def _lead_row() -> str:
    text = (ROOT / "docs" / "requirements.md").read_text(encoding="utf-8")
    section_8 = text.split("## 8. Skills", 1)[1].split("## 9.", 1)[0]
    return next(line for line in section_8.splitlines() if line.startswith("| `lead`"))


_WITHDRAWN = (
    "0.5.3",
    "0.5.2",
    "0.5.1",
    "0.5.0",
    "0.4.4",
    "0.4.3",
    "0.4.2",
    "0.3.2",
    "0.3.1",
    "0.2.1",
)


def test_normative_docs_do_not_name_a_withdrawn_release() -> None:
    """A normative doc names no withdrawn release.

    History stays out: the changelog records the withdrawn headings, and a plan
    or an issue note may name the version it was written against.
    """

    normative = [
        ROOT / "docs" / "requirements.md",
        ROOT / "README.md",
        ROOT / "README.zh-CN.md",
        ROOT / "CONTRIBUTING.md",
    ]
    normative += sorted((ROOT / "src" / "foil" / "defaults" / "skills").glob("*.md"))
    normative += sorted((ROOT / "skills").glob("*.md"))
    # docs/README.md is the index of the plan files, and its rows name the
    # version each plan was written for. That is the same history as the plans.
    normative += sorted(
        path
        for path in (ROOT / "docs").glob("*.md")
        if path.name != "README.md" and not path.name.startswith(("plan-", "issue-"))
    )
    for path in normative:
        text = path.read_text(encoding="utf-8")
        for version in _WITHDRAWN:
            assert version not in text, f"{path.relative_to(ROOT)} names {version}"


def test_breaking_leads_with_the_init_deletion() -> None:
    """The first Breaking bullet of 0.6.0 is the unread init deletion."""

    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    current = text.split("## [0.6.0]", 1)[1].split("\n## ", 1)[0]
    breaking = current.split("### Breaking", 1)[1].split("### ", 1)[0]
    bullets = [line for line in breaking.splitlines() if line.startswith("- ")]
    assert bullets, "the 0.6.0 Breaking list is empty"
    assert bullets[0].startswith(
        "- **`foil init` deletes your old project settings files without reading them.**"
    ), bullets[0]
    assert (
        "`roles.toml`, `mapping.toml`, `harnesses.toml`, `harnesses/`, `templates/`, "
        "`skills/operator.md`, `skills/lead.md`, and `skills/worker.md`"
    ) in bullets[0]
    assert (
        "Re-create a customized roster with an unflagged `foil roster` before `init`"
        in bullets[0]
    )


def test_a_withdrawn_heading_drops_the_version_print_line() -> None:
    """A withdrawn heading keeps its ship-in note and drops the version print line."""

    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    for version in _WITHDRAWN:
        heading = f"## {version} - "
        section = text.split(heading, 1)[1].split("\n## ", 1)[0]
        assert "This release was withdrawn." in section
        assert f"`foil --version` prints {version}." not in section


def test_a_withdrawn_release_does_not_name_a_withdrawn_destination() -> None:
    """A withdrawn changelog line ships into a kept release, never another withdrawn one."""

    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    lines = [line for line in text.splitlines() if line.startswith("This release was withdrawn.")]
    assert len(lines) == len(_WITHDRAWN)
    for line in lines:
        destination = line.removeprefix(
            "This release was withdrawn. Its changes ship in "
        ).rstrip(".")
        assert destination not in _WITHDRAWN, line


def test_lead_skill_does_not_run_a_refused_roster_command() -> None:
    """F21: inside a fleet the lead sets harness and model, and runs nothing else."""

    from foil.lifecycle import _for_lead

    path = ROOT / "src" / "foil" / "defaults" / "skills" / "lead.md"
    text = _for_lead(path.read_text(encoding="utf-8"), joined=False)
    absent = (
        "foil roster add",
        "foil roster remove",
        "persona=",
        "worktree=",
        "permission=",
        "A role you add arrives as `auto`",
        "A role that commits needs `worktree = true`",
    )
    # Named once, as a command the lead does not run. Not offered as a step.
    assert text.count("--project") == 1
    assert "and `--project` are for a caller outside the fleet" in text
    for phrase in absent:
        assert phrase not in text, phrase
    assert "foil roster update ROLE harness=ID/MODEL,ID/MODEL" in text
    assert "foil roster update ROLE model=VALUE" in text
    assert "harness` and `model` only" in text or "set `harness` and `model` only" in text


def test_lead_row_agrees_with_in_fleet_roster_limits() -> None:
    """Section 8's lead row matches F21: add, remove, and role fields stay outside."""

    lead = _lead_row()
    for phrase in (
        "foil roster remove",
        "To add a role whose persona file exists, use `foil roster add`",
        "A role that commits needs `worktree = true`",
        "A role the lead adds arrives as `auto`",
        "`foil roster add ROLE` creates a template",
    ):
        assert phrase not in lead, phrase
    assert "set `harness` and `model` only" in lead
    assert "a caller outside the fleet" in lead
    assert "The lead does not run `foil roster add`" in lead


def test_lead_instruction_names_no_refused_roster_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F24: the generated lead instruction lists no roster command the CLI refuses."""

    from foil.lifecycle import _instruction, init_project

    repo = tmp_path.resolve()
    subprocess.run(
        ["git", "-C", str(repo), "init", "--quiet"],
        check=True,
        capture_output=True,
    )
    monkeypatch.chdir(repo)
    init_project(str(repo))
    text = _instruction(
        repo,
        "lead",
        {"name": "lead", "worktree": False, "persona": "none"},
        restarted=False,
        placement=placement_for(repo, "lead", "own"),
    )
    for phrase in (
        "foil roster add",
        "foil roster remove",
        "persona=",
        "worktree=",
        "permission=",
    ):
        assert phrase not in text, phrase
    commands = text.split("Commands you may run:", 1)[1].split("Send is one seat.", 1)[0]
    assert "--project" not in commands
    assert "foil roster list [--json]" in text
    assert "foil roster show ROLE [--json]" in text
    assert "foil roster update ROLE FIELD=VALUE" in text


_EXAMPLE_MODEL = re.compile(
    r"""(?:\bmodel\s*=\s*["']([^"'\s,]+)["']|\bmodel=([A-Za-z0-9][^,\s`]*))"""
)
# The whole harness= list, including every ID/MODEL pair after a comma.
_EXAMPLE_HARNESS = re.compile(
    r"\bharness=([A-Za-z0-9][^,\s`]*(?:,[A-Za-z0-9][^,\s`]*)*)"
)
_TOML_HARNESS = re.compile(r"""\bharness\s*=\s*["']([A-Za-z0-9][^"'\s]*)["']""")
_PLACEHOLDER_MODEL = {"", "MODEL", "VALUE", "model", "<model>"}


def _packaged_models() -> dict[str, set[str]]:
    import tomllib

    catalog = tomllib.loads(
        (ROOT / "src" / "foil" / "defaults" / "harnesses.toml").read_text(encoding="utf-8")
    )
    return {row["id"]: set(row["models"]) for row in catalog["harness"]}


def _example_model_problems(label: str, text: str, models: dict[str, set[str]]) -> list[str]:
    problems: list[str] = []
    for match in _EXAMPLE_MODEL.finditer(text):
        quoted, bare = match.group(1), match.group(2)
        model = quoted or bare
        model = model.rpartition("#")[0] or model
        if model in _PLACEHOLDER_MODEL or model.startswith("<"):
            continue
        # A quoted model belongs to the harness the example just named.
        # A bare model= on a roster line names no harness, so any list may hold it.
        if quoted:
            window = text[max(0, match.start() - 500) : match.start()]
            named = _TOML_HARNESS.findall(window)
            if named:
                harness = named[-1]
                listed = models.get(harness)
                if listed is None or model not in listed:
                    problems.append(
                        f"{label}: {harness}/{model} is not in the packaged lists"
                    )
                continue
        owners = [harness for harness, listed in models.items() if model in listed]
        if not owners:
            problems.append(f"{label}: model {model} is not in the packaged lists")
    for match in _EXAMPLE_HARNESS.finditer(text):
        for pair in match.group(1).split(","):
            if "/" not in pair:
                continue
            harness, model = pair.split("/", 1)
            # An entry's #EFFORT is not part of its model (F49).
            model = model.rpartition("#")[0] or model
            if model in _PLACEHOLDER_MODEL or harness == "ID":
                continue
            listed = models.get(harness)
            if listed is None or model not in listed:
                problems.append(f"{label}: {harness}/{model} is not in the packaged lists")
    return problems


def test_example_model_ids_are_in_the_packaged_lists() -> None:
    """An example model id is one the packaged harnesses.toml lists for that harness."""

    models = _packaged_models()
    problems: list[str] = []
    skills = ROOT / "src" / "foil" / "defaults" / "skills"
    for path in sorted(skills.glob("*.md")):
        problems.extend(
            _example_model_problems(path.name, path.read_text(encoding="utf-8"), models)
        )
    requirements = ROOT / "docs" / "requirements.md"
    problems.extend(
        _example_model_problems(
            "docs/requirements.md",
            requirements.read_text(encoding="utf-8"),
            models,
        )
    )
    assert problems == [], "\n".join(problems)


def test_a_harness_list_example_checks_every_pair() -> None:
    """A later pair in harness=ID/MODEL,ID/MODEL is checked, not only the first."""

    problems = _example_model_problems(
        "sample",
        "harness=codex/gpt-6.1-sol,claude/claude-opus-4-1",
        _packaged_models(),
    )
    assert any("claude/claude-opus-4-1" in item for item in problems), problems
    assert not any("gpt-6.1-sol" in item for item in problems), problems


def test_a_toml_model_is_checked_against_the_harness_it_names() -> None:
    """model = "..." is checked against the harness = "id" that precedes it."""

    problems = _example_model_problems(
        "sample",
        'harness = "claude"\nmodel = "gpt-6.1-sol"\n',
        _packaged_models(),
    )
    assert any("claude/gpt-6.1-sol" in item for item in problems), problems


def test_skills_keep_seat_context_small() -> None:
    """Issue 88: milestone handoffs, delta re-checks, waits that back off, and long output."""

    lead = (SKILLS / "lead.md").read_text(encoding="utf-8")
    worker = (SKILLS / "worker.md").read_text(encoding="utf-8")
    requirements = (ROOT / "docs" / "requirements.md").read_text(encoding="utf-8")
    section_8 = requirements.split("## 8. Skills", 1)[1].split("## 9.", 1)[0]
    output = (
        "Write long command output to a file and read its tail. Write a long document once "
        "with your file tool, not inline in a shell command. A post or a mail points at the "
        "board file instead of repeating its body."
    )
    from foil.lifecycle import _SHARED_RULES

    assert output in " ".join(_SHARED_RULES)
    assert output in section_8
    for sentence in (
        "Hand off at milestones too, and when `foil seat list` shows 25 turns",
        "Foil only reminds you. It does not renew the seat.",
        "When your own wake says turn 25 of this session, check your context",
        "Do not mail a checkpoint into a seat that keeps running.",
        "The reviewer runs the full suite on the commit once per round",
        "New mail or a post starts your next turn, so end your turn instead of polling.",
        "double the wait",
        "`--members` on a reply sets the whole list",
        "A closed room refuses every later post",
    ):
        assert sentence in lead, sentence
    assert "When the lead asks for a handoff, or your context is nearly full" in worker
    assert "read it instead of running the suite again" in worker
    reviewer = (ROOT / "src" / "foil" / "defaults" / "personas" / "reviewer.md").read_text(
        encoding="utf-8"
    )
    assert "A re-check after a fix checks the fix and every finding that failed before" in reviewer
    assert "You do not open a room." in worker


def test_joined_instruction_adds_the_joined_skill_and_outside_commands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F24: a joined lead's file adds the joined skill and the outside commands, no task line."""
    from foil.lifecycle import init_project

    repo = tmp_path.resolve()
    subprocess.run(["git", "-C", str(repo), "init", "--quiet"], check=True, capture_output=True)
    monkeypatch.chdir(repo)
    init_project(str(repo))
    text = _joined_instruction(repo)
    assert text.index("# Lead") < text.index("# Joined lead")
    commands = text.split("Commands you may run:", 1)[1].split("Send is one seat.", 1)[0]
    for command in ("foil seat kill --all", "foil seat leave", "foil roster remove ROLE"):
        assert command in commands, command
    assert "foil mail wait [--timeout SECONDS] [--wake]" in commands
    assert "listed in the brief" in text
    assert "Your task is" not in text
    assert "Older mail in your mailbox" not in text
    kill = "You may kill another seat by name. `foil seat kill --all` stops every other seat."
    assert kill in text
    assert _command_problems("joined instruction", text) == []


def test_each_lead_reads_only_its_own_paragraphs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F24: the joined file drops the launched-only lines; the launched file drops the joined."""
    from foil.lifecycle import _instruction, init_project

    repo = tmp_path.resolve()
    subprocess.run(["git", "-C", str(repo), "init", "--quiet"], check=True, capture_output=True)
    monkeypatch.chdir(repo)
    init_project(str(repo))
    joined = _joined_instruction(repo)
    launched = _instruction(
        repo,
        "lead",
        {"name": "lead", "worktree": False, "persona": "none"},
        restarted=False,
        placement=placement_for(repo, "lead", "own"),
    )
    from foil.lifecycle import _skill_parts

    # The launched and joined paragraphs of on-demand sections are filtered too (F24).
    joined_core = joined
    joined += "\n".join(_skill_parts(repo, "lead", True, True)[1].values())
    launched += "\n".join(_skill_parts(repo, "lead", True, False)[1].values())
    for text in (joined, launched):
        assert "<!--" not in text
    for line in (
        "New mail or a post starts your next turn",
        "you may not run `foil seat kill --all`",
        "Record them with `foil roster update",
        "## Setup",
        "## The viewer",
        "## Teardown and upgrading",
    ):
        assert line not in joined, line
    for line in (
        "Nothing starts a turn for you",
        "The human reads your chat",
        "## Leaving",
        "You do not type into a pane",
    ):
        assert line in joined, line
    assert "## Dialogs" not in joined
    assert joined_core.count("foil send user") == 1
    assert "not with `foil send user`" in joined
    assert joined_core.count("## Seats, roster, and rooms") == 1
    for line in (
        "New mail or a post starts your next turn",
        "foil send user",
        "You do not type into a pane",
    ):
        assert line in launched, line
    for line in ("Nothing starts a turn for you", "The human reads your chat", "# Joined lead"):
        assert line not in launched, line


def test_each_seat_core_stays_under_n10(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """N10: a seat's always-loaded file, persona included, stays under 40 KiB."""
    from foil.lifecycle import _instruction, init_project
    from foil.presets import load_template

    repo = tmp_path.resolve()
    subprocess.run(["git", "-C", str(repo), "init", "--quiet"], check=True, capture_output=True)
    monkeypatch.chdir(repo)
    init_project(str(repo))
    seats = [("lead", "lead", False), ("lead", "lead", True)]
    seats += [(f"{role}-1", role, False) for role in ("implementer", "reviewer", "verifier")]
    for seat, role, joined in seats:
        text = _instruction(
            repo,
            seat,
            load_template(repo, role),
            restarted=False,
            placement=placement_for(repo, seat, "joined" if joined else "own"),
        )
        assert len(text.encode()) < 40 * 1024, (seat, joined, len(text.encode()))
        assert "<!-- on demand" not in text


def test_on_demand_sections_split_cleanly(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """F24: a heading inside a code fence is not a section, and each section has its own file."""
    from foil.lifecycle import _skill_parts, init_project

    repo = tmp_path.resolve()
    subprocess.run(["git", "-C", str(repo), "init", "--quiet"], check=True, capture_output=True)
    monkeypatch.chdir(repo)
    init_project(str(repo))
    for seat, lead, joined in (("lead", True, False), ("lead", True, True), ("w.x", False, False)):
        core, sections = _skill_parts(repo, seat, lead, joined)
        assert sections, seat
        for text in (core, *sections.values()):
            assert text.count("```") % 2 == 0, seat
        assert len({path.name for path in sections}) == len(sections)
        for path in sections:
            assert path.parent.name == seat
            assert f"read `{path}`." in core
    skill = (SKILLS / "lead.md").read_text(encoding="utf-8")
    marked = re.findall(r"^## (.+)\n<!-- on demand: ", skill, flags=re.MULTILINE)
    assert len(marked) == len(set(marked))


def test_a_linked_sections_folder_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F24: section files are never written through a symlink outside the store."""
    from foil.errors import FoilError
    from foil.lifecycle import _write_instruction, init_project
    from foil.presets import load_template
    from foil.store import fleet_dir

    repo = (tmp_path / "repo").resolve()
    repo.mkdir()
    subprocess.run(["git", "-C", str(repo), "init", "--quiet"], check=True, capture_output=True)
    monkeypatch.chdir(repo)
    init_project(str(repo))
    outside = tmp_path / "outside"
    outside.mkdir()
    run = fleet_dir(repo) / "run"
    run.mkdir(parents=True, exist_ok=True)
    (run / "sections").symlink_to(outside)
    with pytest.raises(FoilError, match="refusing symlink"):
        _write_instruction(
            repo,
            "lead",
            load_template(repo, "lead"),
            restarted=False,
            placement=placement_for(repo, "lead", "own"),
        )
    assert list(outside.rglob("*")) == []


# --- N10: byte budgets, sections, and snapshots (slice 1) -------------------------------

N10_CEILING = 40 * 1024
BUDGETS = {
    "launched lead": 20_000,
    "joined lead": 16_000,
    "worker": 8_000,
    "advisor card": 4_000,
    "master": 12_000,
    "operator": 12_000,
}
DEFAULT_WORKERS = (
    "implementer",
    "reviewer",
    "verifier",
    "researcher",
    "architect",
    "requirements-analyst",
    "ux-designer",
    "role-designer",
)
RARE_WORKERS = ("documentation-writer", "domain-designer", "memory-curator")
SNAPSHOTS = ROOT / "tests" / "fixtures" / "instructions"
_POINTER = re.compile(r"read `([^`]+)`\.")


def over_budget(kind: str, text: str) -> bool:
    return len(text.encode("utf-8")) > BUDGETS[kind]


def over_the_n10_ceiling(text: str) -> bool:
    return len(text.encode("utf-8")) >= N10_CEILING


@pytest.fixture
def short_project(monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A fresh project, no lessons, with a short store path: the shape N10 measures."""
    from foil.lifecycle import init_project
    from foil.store import fleet_dir

    base = Path(tempfile.mkdtemp(prefix="fb", dir="/tmp")).resolve()
    monkeypatch.setenv("FOIL_HOME", str(base / "h"))
    monkeypatch.delenv("FOIL_FLEET", raising=False)
    repo = base / "r"
    repo.mkdir()
    subprocess.run(["git", "-C", str(repo), "init", "--quiet"], check=True, capture_output=True)
    monkeypatch.chdir(repo)
    init_project(str(repo))
    assert len(str(fleet_dir(repo))) <= 120
    yield repo
    shutil.rmtree(base, ignore_errors=True)


def _launched(
    repo: Path, seat: str, role: str, *, joined: bool = False, kind: str = "lead-worktree"
) -> str:
    """The seat's instruction file as a first launch with a task writes it.

    `kind` is the placement of a worker. A lead is on its goal branch, or joined.
    """
    from foil.lifecycle import _write_instruction
    from foil.presets import load_template
    from foil.store import fleet_dir

    board = (fleet_dir(repo) / "board").resolve()
    if joined:
        placement = placement_for(repo, seat, "joined")
        extra: dict[str, object] = {}
    else:
        placement = placement_for(repo, seat, "own" if role == "lead" else kind)
        extra = {
            "first_launch": True,
            "task": board / "mail" / seat / "20261221T000000Z-lead-01234567.md",
        }
    path = _write_instruction(
        repo,
        seat,
        load_template(repo, role),
        restarted=False,
        placement=placement,
        system=False,
        **extra,
    )
    return path.read_text(encoding="utf-8")


def _seats(repo: Path) -> list[tuple[str, str, str, bool]]:
    from foil.roster_ops import add_template

    for role in RARE_WORKERS:
        add_template(repo, role)
    seats = [("launched lead", "lead", "lead", False), ("joined lead", "lead", "lead", True)]
    seats += [("worker", f"{role}-1", role, False) for role in (*DEFAULT_WORKERS, *RARE_WORKERS)]
    return seats


def test_a_byte_over_the_core_budget_fails() -> None:
    for kind, budget in BUDGETS.items():
        assert not over_budget(kind, "x" * budget), kind
        assert over_budget(kind, "x" * (budget + 1)), kind


def _as_labels(repo: Path, text: str) -> str:
    """The text with each path it holds replaced by a label, so its length can be varied."""
    from foil.project import foil_root, store_root
    from foil.store import fleet_dir

    for real, label in (
        (fleet_dir(repo), "<FLEET>"),
        (foil_root(repo), "<PROJECT>"),
        (store_root(), "<STORE>"),
        (repo, "<REPO>"),
    ):
        text = text.replace(str(real.resolve()), label).replace(str(real), label)
    return text


def _bytes_with_paths(labeled: str, *, store: int, repo: int, fleet: int = 120) -> int:
    """UTF-8 bytes of the text when each path has the given length in bytes."""
    lengths = {
        "<FLEET>": fleet,
        "<PROJECT>": fleet - len("/fleets/main"),
        "<STORE>": store,
        "<REPO>": repo,
    }
    total = len(labeled.encode("utf-8"))
    for label, size in lengths.items():
        total += labeled.count(label) * (size - len(label))
    return total


# N10 holds for a fleet directory of 120 bytes and a checkout of 64. A short checkout leaves
# the longest store root: the project key is 7 bytes longer than the slug of the checkout's
# .git path, and the fleet directory is store root, "/projects/", the key, and "/fleets/main".
PATH_BOUNDS = (("deep checkout", 43, 64), ("shallow checkout", 84, 2))


def test_each_seat_core_budget_holds_for_every_seat_kind(short_project: Path) -> None:
    """N10: UTF-8 bytes of every generated core, with no lessons, at the path bound."""
    from foil.lifecycle import _persona_parts
    from foil.presets import load_template, persona_text
    from foil.project import store_root
    from foil.store import fleet_dir

    repo = short_project
    report = []
    problems = []
    for kind, seat, role, joined in _seats(repo):
        # A worker is measured wherever it can run, and its largest core must fit.
        placements = ("own", "lead-worktree", "checkout") if kind == "worker" else ("own",)
        for placement in placements:
            text = _launched(repo, seat, role, joined=joined, kind=placement)
            labeled = _as_labels(repo, text)
            actual = len(text.encode("utf-8"))
            # The model of path lengths agrees with the file Foil wrote.
            modeled = _bytes_with_paths(
                labeled,
                store=len(str(store_root())),
                repo=len(str(repo)),
                fleet=len(str(fleet_dir(repo))),
            )
            assert actual == modeled, (seat, placement)
            assert not over_the_n10_ceiling(text)
            assert "<!--" not in text
            for bound, store, checkout in PATH_BOUNDS:
                size = _bytes_with_paths(labeled, store=store, repo=checkout)
                label = f"{seat} {placement}"
                report.append(f"{kind:14s} {label:34s} {bound:17s} {size:6d} / {BUDGETS[kind]}")
                if size > BUDGETS[kind]:
                    problems.append(f"{kind} {label} {bound}: {size} > {BUDGETS[kind]}")
        if role != "lead":
            card, _ = _persona_parts(repo, seat, load_template(repo, role))
            assert not over_budget("advisor card", card), (role, len(card.encode("utf-8")))
            assert persona_text(load_template(repo, role)).strip().startswith("# ")
    skills = ROOT / "src" / "foil" / "defaults" / "skills"
    master = (skills / "master.md").read_text(encoding="utf-8")
    operator = (skills / "operator.md").read_text(encoding="utf-8")
    assert not over_budget("master", master)
    assert not over_budget("operator", operator)
    report.append(f"master {len(master.encode('utf-8'))} operator {len(operator.encode('utf-8'))}")
    print("\n".join(report))
    assert problems == []


def test_a_launched_render_drops_the_joined_lead_sections(short_project: Path) -> None:
    """F24: a section file the new render does not point at is removed, not left behind."""
    from foil.store import fleet_dir

    repo = short_project
    folder = fleet_dir(repo) / "run" / "sections" / "lead"
    _launched(repo, "lead", "lead", joined=True)
    assert (folder / "hearing-from-the-fleet-and-leaving.md").is_file()
    text = _launched(repo, "lead", "lead")
    assert not (folder / "hearing-from-the-fleet-and-leaving.md").exists()
    assert {path.name for path in folder.glob("*.md")} == {
        Path(path).name for path in _POINTER.findall(text)
    }


def test_n10_floor_catches_an_oversized_persona(short_project: Path) -> None:
    """The 40 KiB ceiling stays: a 39,000 byte inline persona pushes a core over it."""
    from foil.lifecycle import _instruction

    repo = short_project
    persona = "# Custom\n\n" + ("x" * 38_990) + "\n"
    template = {"name": "implementer", "worktree": True, "persona": persona}
    text = _instruction(
        repo,
        "implementer-1",
        template,
        restarted=False,
        placement=placement_for(repo, "implementer-1", "own"),
    )
    assert len(persona.encode("utf-8")) >= 39_000
    assert over_the_n10_ceiling(text)
    assert not over_the_n10_ceiling("x" * (N10_CEILING - 1))


def test_on_demand_sections_pointers_resolve_to_files(short_project: Path) -> None:
    """F24: each pointer in a core names a regular file under the seat's own sections folder."""
    from foil.store import fleet_dir

    repo = short_project
    for _kind, seat, role, joined in _seats(repo):
        text = _launched(repo, seat, role, joined=joined)
        folder = fleet_dir(repo) / "run" / "sections" / seat
        paths = [Path(path) for path in _POINTER.findall(text)]
        assert paths, seat
        assert len({path.name for path in paths}) == len(paths), seat
        for path in paths:
            assert path.parent == folder, (seat, path)
            assert path.is_file() and not path.is_symlink(), (seat, path)
            body = path.read_text(encoding="utf-8")
            assert body.count("```") % 2 == 0, path
            assert "<!--" not in body, path
        assert {path.name for path in folder.glob("*.md")} == {path.name for path in paths}, seat


def test_rare_persona_cards_are_generated_only_for_their_seats(short_project: Path) -> None:
    from foil.store import fleet_dir

    repo = short_project
    seats = _seats(repo)
    for _kind, seat, role, joined in seats:
        _launched(repo, seat, role, joined=joined)
    sections = fleet_dir(repo) / "run" / "sections"
    rare_titles = {
        "documentation-writer": "Documentation writer",
        "domain-designer": "Domain designer",
        "memory-curator": "Memory curator",
        "role-designer": "Role designer",
    }
    for _kind, seat, role, _joined in seats:
        everything = "\n".join(
            [(fleet_dir(repo) / "run" / "instructions" / f"{seat}.md").read_text(encoding="utf-8")]
            + [path.read_text(encoding="utf-8") for path in (sections / seat).glob("*.md")]
        )
        for rare, title in rare_titles.items():
            assert (f"# {title}\n" in everything) == (role == rare), (seat, rare)


def test_master_charter_has_no_worker_text() -> None:
    master = (ROOT / "src" / "foil" / "defaults" / "skills" / "master.md").read_text(
        encoding="utf-8"
    )
    for phrase in ("worktree", "implementer", "In a squad", "result/v1", "--no-verify"):
        assert phrase not in master, phrase


def test_a_credential_in_a_persona_or_a_section_is_refused(short_project: Path) -> None:
    from foil.errors import FoilError
    from foil.lifecycle import _write_instruction

    repo = short_project
    secret = "sk-refused"
    sectioned = f"# Custom\n\n## Craft\n<!-- on demand: Later -->\n\n{secret}\n"
    for persona in (f"# Custom\n\n{secret}\n", sectioned):
        template = {"name": "implementer", "worktree": True, "persona": persona}
        with pytest.raises(FoilError, match="credential-shaped text refused"):
            _write_instruction(
                repo,
                "implementer-1",
                template,
                restarted=False,
                placement=placement_for(repo, "implementer-1", "own"),
            )


def _normalized(repo: Path, text: str) -> str:
    from foil.project import foil_root, store_root
    from foil.store import fleet_dir

    for real, label in (
        (fleet_dir(repo), "<FLEET>"),
        (foil_root(repo), "<PROJECT>"),
        (store_root(), "<STORE>"),
        (repo, "<REPO>"),
    ):
        text = text.replace(str(real.resolve()), label).replace(str(real), label)
    text = text.replace(f"foil {__version__}", "foil <VERSION>")
    return re.sub(r"lessons-json-[0-9a-f]{16}", "lessons-json-<TOKEN>", text)


def test_generated_instruction_snapshots(short_project: Path) -> None:
    """The core of each lead kind and a worker of each placement matches its snapshot."""
    from foil.store import fleet_dir

    repo = short_project
    chosen = (
        ("launched-lead", "lead", "lead", False, "own"),
        ("joined-lead", "lead", "lead", True, "joined"),
        ("implementer", "implementer-1", "implementer", False, "own"),
        ("reviewer", "reviewer-1", "reviewer", False, "lead-worktree"),
        ("requirements-analyst", "analyst-1", "requirements-analyst", False, "checkout"),
    )
    update = os.environ.get("FOIL_UPDATE_SNAPSHOTS") == "1"
    for name, seat, role, joined, kind in chosen:
        text = _launched(repo, seat, role, joined=joined, kind=kind)
        folder = fleet_dir(repo) / "run" / "sections" / seat
        names = sorted(path.name for path in folder.glob("*.md"))
        snapshot = _normalized(repo, text) + "\n--- sections\n" + "\n".join(names) + "\n"
        expected = SNAPSHOTS / f"{name}.md"
        if update:
            SNAPSHOTS.mkdir(parents=True, exist_ok=True)
            expected.write_text(snapshot, encoding="utf-8")
        assert snapshot == expected.read_text(encoding="utf-8"), name

