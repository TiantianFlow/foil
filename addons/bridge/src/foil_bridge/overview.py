"""GET /v1/overview: goal rows, approvals, and news since a stamp.

Nothing here is kept. Core builds the records; this module masks text,
counts empty fleets, and clamps ``since``.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from foil.answer import quoted_answer
from foil.errors import FoilError
from foil.front import parse_front
from foil.inbox import _stamp as _event_stamp
from foil.inbox import projects
from foil.journal import read_log as read_journal
from foil.merge import merged_mark
from foil.overview import _news as _item
from foil.overview import _reading, _results, _sort_key, _tasks, goal, public_record, timeline
from foil.project import checkout_for_key, foil_root
from foil.statuslog import asked_since
from foil.store import fleet_dir, fleet_ids, read_is_symlink
from foil_bridge.home import _current, _proposals, links_in, merge_directory
from foil_bridge.transcript import mask

_STAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
_FINISHED = 20
_NEWS = 30
_WEEK = timedelta(days=7)
_UNREADABLE = {"refused", "oversized", "unreadable", "linked"}


def _now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def _stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse(value: str) -> datetime | None:
    if not _STAMP.fullmatch(value):
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    except ValueError:
        return None


def clamp_since(raw: str, at: datetime) -> str:
    """``since`` for news. Wrong format raises. Missing or old is 7 days."""

    if raw and _parse(raw) is None:
        raise FoilError("foil: since is YYYY-MM-DDTHH:MM:SSZ")
    week = at - _WEEK
    if not raw:
        return _stamp(week)
    moment = _parse(raw)
    assert moment is not None
    if moment > at:
        return _stamp(at)
    if moment < week:
        return _stamp(week)
    return raw


def _mask(value: Any) -> Any:
    if isinstance(value, str):
        return mask(value)
    if isinstance(value, list):
        return [_mask(item) for item in value]
    if isinstance(value, dict):
        return {key: _mask(item) for key, item in value.items()}
    return value


def _walk(
    at: datetime, found_projects: list[tuple[str, Path]] | None = None
) -> tuple[list[dict[str, Any]], int]:
    """Goal records in collect's order, plus the empty-fleet count.

    ``collect`` pops ``_empty``, so this walk keeps that count without a
    second pass over every fleet.
    """

    found: list[dict[str, Any]] = []
    empty = 0
    for key, root in found_projects if found_projects is not None else projects():
        folder = foil_root(root)
        for fleet in fleet_ids(root):
            directory = folder / "fleets" / fleet
            record = goal(root, fleet, key, at=at, directory=directory)
            if record.get("_empty"):
                empty += 1
                continue
            found.append(_enrich(public_record(record), root))
    found.sort(key=_sort_key)
    return found, empty


def _hide_unread(record: dict[str, Any], board: Path | None) -> None:
    """A refused file must not put salvaged board text on a list."""

    if str(record.get("status_file") or "") not in _UNREADABLE:
        return
    now = record.get("now")
    if isinstance(now, dict):
        now["text"] = ""
        now["source"] = "none"
    record["next"] = ""
    if board is None or str(record.get("status_file") or "") != "refused":
        return
    try:
        raw = (board / "status.md").read_text(encoding="utf-8")
        line = parse_front(raw).line
    except (OSError, UnicodeDecodeError):
        return
    if not line:
        return
    alerts = record.get("alerts")
    if not isinstance(alerts, list):
        return
    for alert in alerts:
        if isinstance(alert, dict) and alert.get("kind") == "status_refused":
            alert["text"] = f"status.md:{line}"


def _enrich(record: dict[str, Any], checkout: Path | None = None) -> dict[str, Any]:
    """Add the answer text and evidence links the question cards already show."""

    project = str(record.get("project") or "")
    fleet = str(record.get("fleet") or "")
    record["target"] = f"projects/{project}/fleets/{fleet}"
    try:
        root = checkout if checkout is not None else checkout_for_key(project)
        board = fleet_dir(root, fleet) / "board"
        directory = board.parent
    except (FoilError, OSError):
        board = None
        directory = None
    _hide_unread(record, board)
    questions = record.get("questions")
    if not isinstance(questions, list):
        return record
    shown = []
    for question in questions:
        if not isinstance(question, dict):
            continue
        row = dict(question)
        evidence = str(row.get("evidence") or "")
        row["links"] = []
        if evidence and "\n" not in evidence and len(evidence) <= 240:
            row["links"] = links_in(evidence, project=project, fleet=fleet)
            if not row["links"]:
                row["links"] = links_in(evidence)
        answer = ""
        if row.get("state") == "answered" and board is not None and directory is not None:
            since = asked_since(directory, str(row.get("id") or ""), str(row.get("ask") or ""))
            quoted = quoted_answer(
                board,
                str(row.get("id") or ""),
                since,
                str(row.get("ask") or ""),
            )
            if quoted:
                answer = quoted
        row["answer"] = answer
        shown.append(row)
    record["questions"] = shown
    return record


def _approvals(root) -> list[dict[str, str]]:
    found = []
    seen: set[tuple[str, str]] = set()
    proposals = _proposals(root)
    for item in proposals:
        key = (item["project"], item["fleet"])
        if key in seen:
            continue
        seen.add(key)
        current = _current(
            merge_directory(root, item["project"], item["fleet"]).parent,
            [row for row in proposals if (row["project"], row["fleet"]) == key],
        )
        for row in current:
            found.append(
                {
                    "project": row["project"],
                    "fleet": row["fleet"],
                    "id": row["id"],
                    "into": row["into"],
                    "time": row["time"],
                }
            )
    return found


def _news(
    records: list[dict[str, Any]],
    since: str,
    found_projects: list[tuple[str, Path]] | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """News since ``since``, newest first. Core's ``changes`` stops at 30.

    The walk matches ``foil.overview.changes`` and keeps the rest as ``more``.
    """

    items: list[dict[str, Any]] = []
    roots = dict(found_projects if found_projects is not None else projects())
    for record in records:
        project = record.get("project") or ""
        fleet = record.get("fleet") or ""
        title = record.get("title") or fleet
        if record.get("state") == "finished":
            when = record.get("since") or ""
            if when >= since:
                items.append(_item(when, project, fleet, title, "finished", title))
        for question in record.get("questions") or []:
            asked = question.get("asked") or ""
            if asked >= since:
                items.append(
                    _item(asked, project, fleet, title, "asked", question.get("ask") or "")
                )
        if record.get("reason") == "blocked":
            last = record.get("last") or {}
            when = last.get("time") or record.get("since") or ""
            if when >= since:
                items.append(_item(when, project, fleet, title, "blocked", title))
        root = roots.get(project)
        if root is None:
            continue
        try:
            directory = foil_root(root) / "fleets" / fleet
            board = directory / "board"
            if read_is_symlink(board) or read_is_symlink(directory / "run"):
                continue
            tasks, aliases = _tasks(board)
            results = _results(board, aliases)
            seen_results: set[str] = set()
            for rec in results.values():
                key = rec.get("task") or ""
                stamp = rec.get("mtime") or ""
                if not key or key in seen_results or stamp < since:
                    continue
                seen_results.add(key)
                task_title = tasks.get(key, {}).get("title") or key
                outcome = rec.get("outcome") or ""
                text = f"{outcome} {task_title}".strip()
                items.append(_item(stamp, project, fleet, title, "returned", text))
            for event in read_journal(directory):
                when = _event_stamp(event.get("time"))
                if not when or when < since:
                    continue
                kind = event.get("event")
                if kind == "decision":
                    items.append(
                        _item(
                            when,
                            project,
                            fleet,
                            title,
                            "decided",
                            str(event.get("text") or ""),
                        )
                    )
                elif kind == "pause":
                    items.append(
                        _item(
                            when,
                            project,
                            fleet,
                            title,
                            "seat",
                            str(event.get("seat") or ""),
                        )
                    )
            mark = merged_mark(directory)
            if mark is not None and mark.get("at", "") >= since:
                items.append(
                    _item(mark["at"], project, fleet, title, "merged", mark.get("into") or "")
                )
        except (FoilError, OSError):
            continue
    items.sort(key=lambda item: item["time"], reverse=True)
    return items[:_NEWS], max(0, len(items) - _NEWS)


def snapshot(since: str = "") -> dict[str, Any]:
    """The overview payload. This stores nothing."""

    from foil.master import directory

    at = _now()
    stamp = _stamp(at)
    since_at = clamp_since(since, at)
    with _reading():
        found_projects = projects()
        records, empty = _walk(at, found_projects)
        finished = [row for row in records if row.get("state") == "finished"]
        live = [row for row in records if row.get("state") != "finished"]
        shown = live + finished[:_FINISHED]
        news, more = _news(records, since_at, found_projects)
        payload = {
            "at": stamp,
            "goals": shown,
            "finished_more": max(0, len(finished) - _FINISHED),
            "empty": empty,
            "approvals": _approvals(directory()),
            "changes": {"since": since_at, "items": news, "more": more},
        }
        return _mask(payload)


def records() -> list[dict[str, Any]]:
    """Every goal record, masked, with ``target``. Empty fleets are left out."""

    with _reading():
        found, _empty = _walk(_now())
        return _mask(found)


def one(
    project: str, fleet: str, checkout: Path | None = None
) -> dict[str, Any] | None:
    """One goal record for the fleet page, or None when the fleet is missing."""

    try:
        root = checkout if checkout is not None else checkout_for_key(project)
        record = goal(root, fleet, project)
    except (FoilError, OSError):
        return None
    if record.get("_empty"):
        public = public_record(record)
        public["state"] = public.get("state") or "unclear"
        public["reason"] = public.get("reason") or "no_status"
    else:
        public = public_record(record)
    return _mask(_enrich(public, root))


def fleet_timeline(
    project: str, fleet: str, checkout: Path | None = None
) -> list[dict[str, Any]]:
    """Timeline rows for one fleet, masked. Writes nothing."""

    try:
        root = checkout if checkout is not None else checkout_for_key(project)
        rows = timeline(root, fleet)
        record = goal(root, fleet, project)
    except (FoilError, OSError):
        return []
    if str(record.get("status_file") or "") in _UNREADABLE:
        cleaned = []
        for row in rows:
            item = dict(row)
            if item.get("kind") == "status":
                item["text"] = ""
                item["title"] = ""
            cleaned.append(item)
        rows = cleaned
    return _mask(rows)
