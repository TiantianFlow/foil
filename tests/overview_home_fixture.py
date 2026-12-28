"""Invented home fixture: 20 goals and 13 unanswered questions.

The same boards feed the first-screen test and the 390x844 screenshots.
Names are made up. Nothing here is a real project.
"""

from __future__ import annotations

from pathlib import Path

from foil.project import foil_root
from tests.test_bridge_evidence import _registry, _seat

GOALS = 20
QUESTIONS = 13
FIRST_TITLE = "Harbor lights"


def plant_busy_home(repo: Path) -> None:
    """Write 20 fleets. The first 13 each carry one open human question."""

    root = foil_root(repo)
    for index in range(GOALS):
        fleet = "main" if index == 0 else f"goal-{index:02d}"
        title = FIRST_TITLE if index == 0 else f"Invented goal {index:02d}"
        # Older since sorts first among needs_you, so Harbor lights is the first row.
        updated = "2026-12-27T12:00:00Z" if index == 0 else "2026-12-28T12:00:00Z"
        _registry(repo, fleet, {"lead": _seat("lead", f"foil/{fleet}")})
        questions = ""
        if index < QUESTIONS:
            questions = (
                "questions:\n"
                f"  - id: ask-{index:02d}\n"
                f"    ask: Decide item {index:02d}?\n"
                "    options: [keep, drop]\n"
                "    owner: human\n"
            )
        board = root / "fleets" / fleet / "board"
        board.mkdir(parents=True, exist_ok=True)
        (board / "status.md").write_text(
            "---\ncontract: status/v1\nstate: working\n"
            f"title: {title}\n"
            f"updated: {updated}\n"
            f"{questions}"
            "---\n\n## Mandate\n\n"
            f"Done when: {title} is settled.\n",
            encoding="utf-8",
        )
        (board / "mail" / "lead").mkdir(parents=True, exist_ok=True)
