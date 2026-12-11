"""The phone summary's words. A display over facts the read already collected.

No model, no phase, no progress. Each row is the base word and the headline
from the Rulings, plus a short reason and the seat rows the summary shows.
"""

from __future__ import annotations

import re
from typing import Any

from foil_bridge.transcript import mask

MARKS = {
    "Working": "▶",
    "Waiting for you": "?",
    "Stuck": "!",
    "Done": "✓",
    "Paused": "‖",
    "State unavailable": "○",
}
WORDS = tuple(MARKS)
_STOPPED = {"dead", "paused", "killed"}
_SEAT_WORD = {"dead": "stopped", "paused": "paused", "killed": "killed"}
_ASK = re.compile(r"[^.!?]*[.!?]")


def short_ask(text: str, limit: int = 64) -> str:
    """The first sentence of an ask, cut at a word boundary at ``limit``."""

    line = " ".join(str(text).split())
    match = _ASK.match(line)
    if match and match.group(0).strip():
        line = match.group(0).strip()
    return _cut(line, limit)


def _cut(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    head = text[: limit - 1].rsplit(" ", 1)[0]
    return (head or text[: limit - 1]) + "…"


def _first(package: dict[str, Any] | None, kinds: tuple[str, ...]) -> str:
    if not package:
        return ""
    first = package.get("first") or {}
    for kind in kinds:
        value = first.get(kind)
        if isinstance(value, str) and value:
            return value
    return ""


def _summarized(seats: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The seats the summary shows: a killed seat stays in Evidence only."""

    return [seat for seat in seats if str(seat.get("state") or "") != "killed"]


def _stopped(seats: list[dict[str, Any]]) -> str:
    for row in _summarized(seats):
        state = str(row.get("state") or "")
        if state in _STOPPED:
            return "Seat " + _SEAT_WORD[state]
    return ""


def _base(package: dict[str, Any] | None) -> str:
    if not package:
        return "State unavailable"
    if package.get("paused") is True:
        return "Paused"
    disposition = package.get("disposition")
    if disposition != "ok":
        return "State unavailable"
    state = package.get("state")
    if state == "blocked":
        return "Stuck"
    if _first(package, ("seat", "undelivered", "lifecycle", "merge", "conflict")):
        return "Stuck"
    if state == "done":
        return "Done"
    if state == "working" or package.get("fresh"):
        return "Working"
    return "State unavailable"


def _reason(package: dict[str, Any] | None, base: str, waiting: bool) -> str:
    if not package:
        return ""
    stopped = _stopped(package.get("seats") or [])
    if stopped:
        return stopped
    stuck = _first(package, ("undelivered",))
    if stuck:
        return "Delivery stuck"
    lifecycle = _first(package, ("lifecycle",))
    if lifecycle:
        return _cut(mask(lifecycle), 80)
    refused = _first(package, ("merge",))
    if refused:
        return "Merge refused"
    conflict = _first(package, ("conflict",))
    if conflict:
        return _cut(mask(conflict), 80)
    if waiting:
        return ""
    if base == "State unavailable" and package.get("disposition") == "ok":
        return "No inbox item."
    return ""


def row(
    fleet: str,
    project: str,
    rank: int | None,
    package: dict[str, Any] | None,
    open_questions: int = 0,
    merge: bool = False,
    ask: str = "",
) -> dict[str, Any]:
    """One fleet's summary row.

    ``package`` is the collector's fact for it. ``ask`` is the first open
    question's text, so the row can carry the short ask; the home needs line
    links to that question. ``state`` is always the file state, and
    ``headline`` is ``Waiting for you`` when the fleet waits, else the state.
    """

    base = _base(package)
    waiting = open_questions > 0 or merge
    headline = "Waiting for you" if waiting else base
    if merge and not open_questions:
        reason = "Merge to approve"
    elif open_questions:
        reason = (
            short_ask(ask)
            if ask
            else ("1 question" if open_questions == 1 else f"{open_questions} questions")
        )
    else:
        reason = _reason(package, base, waiting)
    if package and package.get("unread") and not reason:
        reason = "Mail for you"
    seats: list[dict[str, str]] = []
    for seat in _summarized((package or {}).get("seats") or []):
        seats.append(
            {
                "name": str(seat.get("name") or ""),
                "template": str(seat.get("template") or ""),
                "state": str(seat.get("state") or ""),
            }
        )
    return {
        "fleet": fleet,
        "project": project,
        "rank": rank,
        "state": base,
        "headline": headline,
        "mark": MARKS[headline],
        "reason": reason,
        "waiting": waiting,
        "seats": seats,
    }
