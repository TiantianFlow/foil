"""Render every seat kind and list the sentences of its always-loaded core (F24).

tests/fixtures/core-obligations.txt holds one line per obligation, `scope|sentence`. The scope
names the seat kinds whose core carries the sentence. A sentence that leaves a core, or moves to
an on-demand section, is an edit to that file, so a reviewer sees it.
"""

from __future__ import annotations

import re
from pathlib import Path

from foil import __version__
from tests.sections import placement_for

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "core-obligations.txt"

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
LEADS = frozenset({"launched-lead", "joined-lead"})
WORKERS = frozenset((*DEFAULT_WORKERS, *RARE_WORKERS))
ALL_KINDS = LEADS | WORKERS

_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z`\"<(*])")
_BULLET = re.compile(r"^(?:[-*]|\d+\.)\s+")


def scope_name(kinds: frozenset[str]) -> str:
    if kinds == ALL_KINDS:
        return "all"
    if kinds == WORKERS:
        return "worker"
    if kinds == LEADS:
        return "lead"
    missing = ALL_KINDS - kinds
    if len(missing) <= 2:
        return "all-but:" + ",".join(sorted(missing))
    return ",".join(sorted(kinds))


def scope_kinds(name: str) -> frozenset[str]:
    named = {"all": ALL_KINDS, "worker": WORKERS, "lead": LEADS}
    if name.startswith("all-but:"):
        return ALL_KINDS - frozenset(name.removeprefix("all-but:").split(","))
    return named.get(name) or frozenset(name.split(","))


def units(text: str, *, fenced: bool = True) -> list[str]:
    """The sentences of a text, one per element, bullets and headings removed.

    A line inside a code fence is one element, as written. Command syntax may repeat in an
    on-demand section, so a caller comparing sections leaves the fenced lines out.
    """
    found: list[str] = []
    in_fence = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            continue
        if not stripped:
            continue
        if in_fence:
            if fenced:
                found.append(" ".join(stripped.split()))
            continue
        if stripped.startswith(("#", "<!--")):
            continue
        flat = " ".join(_BULLET.sub("", stripped).split())
        found.extend(_SENTENCE_END.split(flat))
    return found


def _normalized(repo: Path, seat: str, text: str) -> str:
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
    text = re.sub(r"lessons-json-[0-9a-f]{16}", "lessons-json-<TOKEN>", text)
    return text if seat == "lead" else text.replace(seat, "<SEAT>")


def render_all(repo: Path) -> dict[str, tuple[list[str], list[str]]]:
    """For each seat kind, the units of its core and the units of its on-demand sections."""
    from foil.lifecycle import _write_instruction
    from foil.presets import load_template
    from foil.roster_ops import add_template
    from foil.store import fleet_dir

    for role in RARE_WORKERS:
        add_template(repo, role)
    board = (fleet_dir(repo) / "board").resolve()
    rendered = {}
    for kind in sorted(ALL_KINDS, key=lambda name: (name not in LEADS, name)):
        joined = kind == "joined-lead"
        role = "lead" if kind in LEADS else kind
        seat = "lead" if kind in LEADS else f"{kind}-1"
        if joined:
            placement, extra = placement_for(repo, seat, "joined"), {}
        else:
            placement = placement_for(repo, seat, "own")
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
        core = _normalized(repo, seat, path.read_text(encoding="utf-8"))
        folder = path.parent.parent / "sections" / seat
        sections = [
            _normalized(repo, seat, section.read_text(encoding="utf-8"))
            for section in sorted(folder.glob("*.md"))
        ]
        rendered[kind] = (
            units(core),
            [unit for text in sections for unit in units(text, fenced=False)],
        )
    return rendered


def sections_text(repo: Path, kind: str) -> dict[str, str]:
    """The on-demand files of one seat kind, by file name."""
    from foil.store import fleet_dir

    seat = "lead" if kind in LEADS else f"{kind}-1"
    folder = fleet_dir(repo) / "run" / "sections" / seat
    return {path.name: path.read_text(encoding="utf-8") for path in sorted(folder.glob("*.md"))}


def listed_obligations(rendered: dict[str, tuple[list[str], list[str]]]) -> list[tuple[str, str]]:
    """Every core sentence with the set of seat kinds whose core holds it, in first-seen order."""
    holders: dict[str, set[str]] = {}
    for kind, (core, _) in rendered.items():
        for unit in core:
            holders.setdefault(unit, set()).add(kind)
    return [(scope_name(frozenset(kinds)), unit) for unit, kinds in holders.items()]


def read_fixture() -> list[tuple[str, str]]:
    entries = []
    for line in FIXTURE.read_text(encoding="utf-8").splitlines():
        scope, _, unit = line.partition("|")
        entries.append((scope, unit))
    return entries
