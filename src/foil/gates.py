"""Refusals for the moves the factory-flow audit found fleets making (F3, F16, F44).

Each gate reads the flow records (foil.flow) and refuses in one line, before a
command changes anything. A gate applies only where its records exist: a stage
rule needs §stage§ in §status.md§, the advisor rule needs §advisor_briefs§, and the
round rule needs a task file. The cross-family reviewer rule applies to every
harness except §fake§.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from foil import flow
from foil.errors import FoilError, shown
from foil.journal import note


def observe_stage(fleet: Path, board: Path) -> None:
    """Journal the stage §status.md§ now names, or refuse a stage the goal cannot be in."""

    status = flow.read_status(board)
    stage = flow.goal_stage(status)
    if not stage:
        return
    if stage not in flow.STAGES:
        raise FoilError(
            f"foil: stage '{shown(stage)}' is not one of {', '.join(flow.STAGES)}"
        )
    events = flow.read_events(fleet)
    old = flow.last_stage(events)
    if stage == old:
        return
    legal = flow.legal_stage_move(
        old,
        stage,
        advisors=bool(flow.advisor_briefs(status)),
        subjects=flow.implementation_subjects(flow.read_tasks(board)),
    )
    if not legal:
        raise FoilError(f"foil: stage cannot move from {old} to {stage}")
    if stage == "implement":
        refuse_unbriefed(board, status)
    note(fleet, "stage", **{"from": old, "to": stage})


def refuse_unbriefed(board: Path, status: dict[str, Any]) -> None:
    missing = flow.unbriefed_advisors(board, status)
    if missing:
        names = ", ".join(shown(name) for name in missing)
        raise FoilError(f"foil: no passing result or human waiver for advisor {names}")


def refuse_held_round(
    fleet: Path, board: Path, roles: tuple[str, ...], *, room: str = ""
) -> None:
    """Refuse a round on a subject whose failures of one class no advisor or human settled."""

    status = flow.read_status(board)
    tasks = flow.read_tasks(board)
    held = flow.held_rounds(board, status, tasks, flow.read_results(board, tasks))
    for (subject, finding_class), failed in sorted(held.items()):
        if not flow.open_round(tasks, subject, roles=roles, room=room):
            continue
        if not flow.has_handback(flow.read_events(fleet), subject, finding_class):
            note(fleet, "handback", subject=subject, finding_class=finding_class)
        raise FoilError(
            f"foil: {failed} rounds on '{shown(subject)}' failed as '{shown(finding_class)}' "
            "and no advisor result or human answer followed. Hand it back instead of a third round."
        )


def refuse_same_family(
    fleet: Path, board: Path, family: str, seats: dict[str, dict[str, Any]]
) -> None:
    """The reviewer must not share a model family with the implementer it was spawned after."""

    implementers = [
        event["seat"]
        for event in flow.read_events(fleet)
        if event.get("event") == "spawn"
        and isinstance(event.get("seat"), str)
        and seats.get(event["seat"], {}).get("template") == "implementer"
    ]
    if not implementers or not family:
        return
    paired = implementers[-1]
    if flow.seat_family(seats[paired]) != family:
        return
    status = flow.read_status(board)
    if flow.reviewer_waived(board, status, flow.read_tasks(board)):
        return
    raise FoilError(
        f"foil: reviewer would run on family '{shown(family)}', the same as implementer "
        f"'{shown(paired)}'. Choose another harness or model, or record a human waiver."
    )


def check_spawn(
    fleet: Path, template: str, family: str, seats: dict[str, dict[str, Any]]
) -> None:
    """Refuse a spawn before it writes a seat record, a worktree, or a window.

    `family` is the family of the harness and model the spawn would use.
    """

    board = fleet / "board"
    observe_stage(fleet, board)
    if template == "implementer":
        refuse_unbriefed(board, flow.read_status(board))
    if template in flow.ROUND_ROLES:
        refuse_held_round(fleet, board, (template,))
    if template == "reviewer":
        refuse_same_family(fleet, board, family, seats)


def check_post(fleet: Path, room: str) -> None:
    """Refuse a reply in a squad room whose task is a held third round."""

    refuse_held_round(fleet, fleet / "board", flow.ROUND_ROLES, room=room)


def merge_blocker(fleet: Path) -> str | None:
    """The line that stops `foil fleet merge`, or None.

    Open accepted tasks and an unrenewed lead handoff stop it. So does a stage other
    than done when a seat ran on a harness other than `fake`.
    """

    board = fleet / "board"
    try:
        observe_stage(fleet, board)
    except FoilError as exc:
        return str(exc).removeprefix("foil: ")
    blockers = flow.completion_blockers(board, fleet)
    if blockers:
        return blockers[0]
    stage = flow.goal_stage(flow.read_status(board))
    if flow.non_fake_ran(flow.read_seats(fleet)) and stage != "done":
        return f"stage is {stage or 'not set'}, and a goal with live seats merges at stage done"
    return None
