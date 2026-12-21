"""F24: a seat's file says where the seat runs, the way its plan runs it.

Each case drives a real spawn, renew, join, or lesson publish with a stand-in tmux. The
expected line comes from the plan's directory and the registry, not from the generator.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from foil.cli import main
from foil.store import fleet_dir, load_registry
from tests.sections import with_sections
from tests.test_room_post import _install_tmux
from tests.test_spawn import _commit, _launch, _repo, _set_worktree

LEAD_BRANCH = "{lead_branch}"
LINES = {
    "own lead": (
        "Worktree: your own, on your goal branch `{branch}`. Integrate there and do not "
        "modify the project checkout. The human merges that branch when status.md says "
        "done. Killing you keeps the branch and your uncommitted files."
    ),
    "own worker": (
        "Worktree: your own, on branch `{branch}`. Stay in it and do not modify the project "
        "checkout. Killing you keeps the branch and your uncommitted files."
    ),
    "lead-worktree": (
        "Worktree: none of your own. You run in the lead's worktree, on its goal branch "
        "`{lead_branch}`. Do not commit. Report what you find, and the lead or a seat with "
        "its own worktree makes the change. Do not take another seat's branch. Killing you "
        "deletes no files."
    ),
    "checkout": (
        "Worktree: none of your own. You run in the project checkout. Do not commit. Report "
        "what you find, and the lead or a seat with its own worktree makes the change. Do "
        "not take another seat's branch. Killing you deletes no files."
    ),
    "joined": (
        "Worktree: none. Foil did not launch you. You work in your own session's directory, "
        "and Foil's git hooks do not run for you."
    ),
}

# Sentences that name a worktree, checkout, or goal branch without saying where this seat is.
OTHER_SENTENCES = {
    "The lead renews your seat, and you go on in a fresh session with the same name, "
    "worktree, branch, and mailbox.",
    "Each worker's branch starts from your goal branch.",
    "That seat works on its own branch, and you integrate by merging it into the goal branch.",
}
CONDITIONAL = ("If ", "When ", "With a worktree")
CLAIM = re.compile(r"\byou(r)?\b.*\b(worktree|checkout|goal branch)\b", re.IGNORECASE)


def _plan(repo: Path, seat: str) -> dict:
    path = fleet_dir(repo) / "run" / "plans" / f"{seat}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _text(repo: Path, seat: str) -> tuple[str, str]:
    core = (fleet_dir(repo) / "run" / "instructions" / f"{seat}.md").read_text(encoding="utf-8")
    return core, with_sections(fleet_dir(repo) / "run" / "instructions" / f"{seat}.md")


def _expected(repo: Path, seat: str) -> tuple[str, bool, set[str]]:
    """The Worktree line, whether hooks bind the seat, and the branches its file may name."""

    seats = load_registry(repo)["seats"]
    record = seats[seat]
    lead = seats.get("lead") or {}
    if record.get("state") == "joined":
        return LINES["joined"], False, set()
    plan = _plan(repo, seat)
    hooks = "FOIL_WORKTREE" in plan["env"]
    values = {"branch": record["branch"], "lead_branch": lead.get("branch", "")}
    if record["worktree"]:
        assert Path(plan["cwd"]) == Path(record["worktree"]).resolve()
        key = "own lead" if seat == "lead" else "own worker"
    elif lead.get("worktree") and Path(plan["cwd"]) == Path(lead["worktree"]).resolve():
        key = "lead-worktree"
    else:
        assert Path(plan["cwd"]) == repo.resolve()
        key = "checkout"
    return LINES[key].format(**values), hooks, {record["branch"], lead.get("branch", "")} - {""}


def _check(repo: Path, seat: str) -> None:
    line, hooks, branches = _expected(repo, seat)
    core, whole = _text(repo, seat)
    assert [item for item in core.splitlines() if item.startswith("Worktree:")] == [line], seat
    assert set(re.findall(r"`(foil/[^`]+)`", core)) <= branches, seat
    rules = [item for item in core.splitlines() if item.startswith("Foil's git hooks")]
    joined = load_registry(repo)["seats"][seat].get("state") == "joined"
    assert len(rules) == (0 if joined else 1), seat
    if rules:
        assert ("outside your own worktree" in rules[0]) is hooks, seat
    # The generated lines are checked above. Every other sentence is static text.
    generated = ("Worktree:", "Foil's git hooks")
    for text in (core, whole):
        static = [item for item in text.splitlines() if not item.startswith(generated)]
        for sentence in re.split(r"(?<=[.!?])\s+|\n", "\n".join(static)):
            sentence = sentence.strip()
            if CLAIM.search(sentence) and not sentence.startswith(CONDITIONAL):
                assert sentence in OTHER_SENTENCES, (seat, sentence)


def _handoff(repo: Path, seat: str) -> None:
    path = fleet_dir(repo) / "board" / "handoffs" / f"{seat}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("continue\n", encoding="utf-8")


def test_placement_lines_match_the_seat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _commit(repo)
    _launch(monkeypatch)
    _install_tmux(monkeypatch)
    monkeypatch.setattr("foil.joined.COALESCE", 0)

    # A launched lead, an implementer with a worktree, and a reviewer under that lead.
    assert main(["seat", "spawn", "lead"]) == 0
    monkeypatch.setenv("FOIL_SEAT_ID", "lead")
    assert main(["seat", "spawn", "implementer", "--name", "builder"]) == 0
    assert main(["seat", "spawn", "reviewer", "--name", "checker"]) == 0
    for seat in ("lead", "builder", "checker"):
        _check(repo, seat)

    # A role edited after the spawn leaves the seat without a worktree, so a renew says so.
    _set_worktree(repo, "reviewer", True)
    _handoff(repo, "checker")
    assert main(["seat", "renew", "checker"]) == 0
    _check(repo, "checker")

    # The lead is killed after the reviewer launched. A re-render reads the reviewer's plan.
    monkeypatch.delenv("FOIL_SEAT_ID")
    assert main(["seat", "kill", "lead"]) == 0
    instruction = fleet_dir(repo) / "run" / "instructions" / "checker.md"
    instruction.unlink()
    assert main(["memory", "add", "prefer small diffs"]) == 0
    lesson = capsys.readouterr().out.strip().splitlines()[-1]
    monkeypatch.setenv("FOIL_SEAT_ID", "lead")
    assert main(["memory", "accept", lesson]) == 0
    monkeypatch.delenv("FOIL_SEAT_ID")
    assert instruction.is_file()
    _check(repo, "checker")

    # With no launched lead, a seat without a worktree runs in the checkout.
    assert main(["seat", "spawn", "researcher", "--name", "scout"]) == 0
    _check(repo, "scout")

    # A joined lead and a worker it spawns.
    assert main(["seat", "join", "lead"]) == 0
    assert main(["seat", "spawn", "researcher", "--name", "second"]) == 0
    for seat in ("lead", "second"):
        _check(repo, seat)
