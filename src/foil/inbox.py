"""What needs the human, computed on read, and one fleet's status line.

Neither command calls a model or writes a file. A mail body is never a field (N5).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from foil.board import items_for
from foil.delivery import fleet_paused
from foil.errors import FoilError
from foil.events import unaccepted
from foil.front import parse_front
from foil.journal import read_log
from foil.journal import render as render_event
from foil.mail_ops import undelivered
from foil.merge import overlaps, recorded_refusal
from foil.project import foil_root, project_record, store_root
from foil.store import (
    SAFE_ID,
    SCHEMA_VERSION,
    fleet_dir,
    fleet_ids,
    load_registry,
    read_is_dir,
    read_is_file,
    read_is_symlink,
    read_lstat,
    remembered_text,
)

JOURNAL_TAIL = 5
STATUS_CAP = 1024 * 1024
_TIME = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
_RANKS = {
    "question": 0,
    "mail": 0,
    "seat": 1,
    "undelivered": 2,
    "lifecycle": 2,
    "blocked": 3,
    "paused": 4,
    "done": 4,
    "merge": 4,
    "conflict": 4,
}
_STUCK = {"seat", "undelivered", "blocked"}
_FIELDS = (
    "id",
    "project",
    "fleet",
    "subject",
    "kind",
    "rank",
    "since",
    "title",
    "options",
    "recommended",
    "from",
    "evidence",
)


def _line(value: str) -> str:
    return " ".join(value.split())


def _stamp(value: object) -> str:
    return value if isinstance(value, str) and _TIME.fullmatch(value) else ""


def _item(kind: str, **fields: Any) -> dict[str, Any]:
    item = {
        "id": "",
        "project": "",
        "fleet": "",
        "subject": "",
        "kind": kind,
        "rank": _RANKS[kind],
        "since": "",
        "title": "",
        "options": [],
        "recommended": "",
        "from": "",
        "evidence": "",
    }
    item.update(fields)
    return item


def _questions(fields: dict[str, Any] | None, raw: str | None) -> list[dict[str, Any]] | None:
    """Question records, or None when the front matter was refused whole."""

    if raw is not None:
        return None
    if fields is None:
        return []
    value = fields.get("questions")
    if value is None or value == "" or value == []:
        return []
    entries: list[tuple[str, Any]] = []
    if isinstance(value, str):
        entries.append(("str", value))
    elif isinstance(value, list):
        for entry in value:
            if isinstance(entry, str):
                if entry.strip():
                    entries.append(("str", entry.strip()))
            elif isinstance(entry, dict):
                entries.append(("map", entry))
    else:
        return None
    used: set[str] = set()
    found = []
    for number, (kind, entry) in enumerate(entries, start=1):
        fallback = f"q{number}"
        while fallback in used:
            number += 1
            fallback = f"q{number}"
        if kind == "str":
            chosen = fallback
            found.append(
                {"id": chosen, "title": entry, "options": [], "recommended": "", "why": "",
                 "from": "", "evidence": ""}
            )
            used.add(chosen)
            continue
        name = entry.get("id")
        safe = isinstance(name, str) and SAFE_ID.fullmatch(name) and name not in used
        chosen = name if safe else fallback
        options = entry.get("options")
        owner = entry.get("owner")
        evidence = entry.get("evidence")
        ask = entry.get("ask")
        recommended = entry.get("recommended")
        why = entry.get("why")
        found.append(
            {
                "id": chosen,
                "title": ask if isinstance(ask, str) else "",
                "options": [item for item in options if isinstance(item, str)]
                if isinstance(options, list)
                else [],
                "recommended": recommended if isinstance(recommended, str) else "",
                "why": why if isinstance(why, str) else "",
                "from": owner if owner in {"human", "master"} else "",
                "evidence": evidence if isinstance(evidence, str) else "",
            }
        )
        used.add(chosen)
    return found


def _refused_title(line: int | None) -> str:
    if isinstance(line, int) and line > 0:
        return f"status.md front matter could not be read at line {line}"
    return "status.md front matter could not be read"


def shown_questions(text: str) -> list[str]:
    """Question titles for a page. A refused file is one line that names the refusal."""

    front = parse_front(text)
    found = _questions(front.fields, front.raw)
    if found is None:
        return [_refused_title(front.line)]
    titles = []
    for item in found:
        title = item["title"] or item["id"]
        if title:
            titles.append(title)
    return titles


def _status(board: Path) -> tuple[dict[str, Any] | None, str, str | None]:
    return _read_status(board)


def _read_status(board: Path, read: dict[str, Any] | None = None) -> tuple[Any, str, Any]:
    """Front matter, body, and the fenced text when it was refused whole.

    ``read``, when given, records the disposition of this one read: ``ok``,
    ``refused``, ``absent``, ``linked``, ``oversized``, or ``unreadable``.
    """

    path = board / "status.md"
    try:
        if read_is_symlink(path):
            _note(read, "linked")
            return None, "", None
        if not read_is_file(path):
            _note(read, "absent")
            return None, "", None
        if read_lstat(path).st_size > STATUS_CAP:
            _note(read, "oversized")
            return None, "", None
        text = remembered_text(path)
    except (OSError, UnicodeDecodeError):
        _note(read, "unreadable")
        return None, "", None
    front = parse_front(text)
    _note(read, "refused" if front.raw is not None else "ok")
    if read is not None:
        read["line"] = front.line
    return front.fields, front.body, front.raw


def _note(read: dict[str, Any] | None, disposition: str) -> None:
    if read is not None:
        read["disposition"] = disposition


def _section(lines: list[str], heading: str) -> list[str] | None:
    start = next((index + 1 for index, line in enumerate(lines) if line.strip() == heading), None)
    if start is None:
        return None
    chunk = lines[start:]
    for index, line in enumerate(chunk):
        if line.startswith("## "):
            return chunk[:index]
    return chunk


def _plain_goal(line: str) -> str:
    """Strip Markdown heading marks and bold markers from one goal line."""

    text = line.strip()
    while text.startswith("#"):
        text = text[1:].lstrip()
    return _line(text.replace("**", ""))


def _content_line(lines: list[str]) -> str:
    """First line with content. Heading lines are skipped when later text exists."""

    heading = ""
    for line in lines:
        if not line.strip():
            continue
        if line.strip().startswith("#"):
            if not heading:
                heading = _plain_goal(line)
            continue
        plain = _plain_goal(line)
        if plain:
            return plain
    return heading


def _goal(body: str) -> str:
    """The mandate's `Done when:`, else that section's first line with content, else the body's."""

    lines = body.splitlines()
    mandate = _section(lines, "## Mandate")
    if mandate is not None:
        for line in mandate:
            stripped = line.strip()
            if stripped.lower().startswith("done when:"):
                rest = stripped.split(":", 1)[1].strip()
                if rest:
                    return _plain_goal(rest)
        found = _content_line(mandate)
        if found:
            return found
    return _content_line(lines)


def _seen(fleet: Path) -> set[str]:
    seats = fleet / "run" / "seats"
    path = seats / "user.json"
    try:
        if read_is_symlink(seats) or read_is_symlink(path) or not read_is_file(path):
            return set()
    except OSError:
        return set()
    try:
        data = json.loads(remembered_text(path))
    except (OSError, UnicodeDecodeError, ValueError):
        return set()
    seen = data.get("seen") if isinstance(data, dict) else None
    if not isinstance(seen, list):
        return set()
    return {item for item in seen if isinstance(item, str)}


def _pause_time(fleet: Path, seat: str) -> str:
    found = ""
    try:
        events = read_log(fleet)
    except (FoilError, OSError):
        return ""
    for event in events:
        if event.get("event") == "pause" and event.get("seat") == seat:
            found = _stamp(event.get("time")) or found
    return found


def _fresh_registry(registry: dict[str, Any]) -> bool:
    """An initialized registry no seat has joined yet.

    Its seats and lead are empty, its rotation empty, and its fleet id and
    schema valid. A fleet with no status file that looks like this has just
    started, which is the positive evidence `Working` needs.
    """

    if registry.get("schema_version") != SCHEMA_VERSION:
        return False
    if not isinstance(registry.get("fleet_id"), str) or not registry["fleet_id"]:
        return False
    return not (registry.get("lead") or registry.get("seats") or registry.get("rotation"))


def _fit(parts: list[str], limit: int) -> str:
    chosen: list[str] = []
    for part in parts:
        trial = ", ".join([*chosen, part])
        if len(trial) > limit:
            break
        chosen.append(part)
    if chosen:
        return ", ".join(chosen)
    return parts[0][:limit] if parts else ""


def fleet_items(
    root: Path,
    fleet: str,
    project: str,
    shared: dict[str, tuple[list[str], list[str]]] | None = None,
    facts: dict[tuple[str, str], dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """One fleet's items, in source order. The caller sorts across fleets.

    ``facts``, when given, receives what this walk already read about the
    fleet under ``(project, fleet)``. Nothing is written and no new probe runs.
    """

    directory = fleet_dir(root, fleet)
    board = directory / "board"
    read: dict[str, Any] = {}
    fields, _body, raw = _read_status(board, read)
    updated = _stamp((fields or {}).get("updated"))
    state = (fields or {}).get("state") if raw is None else None
    parsed = _questions(fields, raw)
    items: list[dict[str, Any]] = []
    if parsed is None:
        items.append(
            _item(
                "question",
                id="raw",
                subject="question:raw",
                title=_refused_title(
                    read.get("line") if isinstance(read.get("line"), int) else None
                ),
                evidence="status.md",
                since=updated,
                project=project,
                fleet=fleet,
            )
        )
    else:
        for question in parsed:
            items.append(
                _item(
                    "question",
                    id=question["id"],
                    subject=f"question:{question['id']}",
                    title=question["title"],
                    options=question["options"],
                    recommended=question["recommended"],
                    **{"from": question["from"]},
                    evidence=question["evidence"],
                    since=updated,
                    project=project,
                    fleet=fleet,
                )
            )
    seen = _seen(directory)
    unread = [
        item for item in items_for(board, "user", seen) if item["relative"].startswith("mail/")
    ]
    try:
        stuck = undelivered(board)
    except FoilError:
        stuck = []
    unread_paths = {mail["relative"] for mail in unread}
    for mail in unread:
        relative = mail["relative"]
        items.append(
            _item(
                "mail",
                id=f"mail:{relative}",
                subject=f"mail:{relative}",
                title=relative,
                **{"from": mail["from"]},
                evidence=relative,
                since=_stamp(mail["time"]),
                project=project,
                fleet=fleet,
            )
        )
    fresh = False
    try:
        registry = load_registry(root, fleet)
        from foil.overview import seats_for_read

        rows = seats_for_read(root, registry, directory)
        fresh = _fresh_registry(registry)
    except FoilError:
        rows = []
    hot = [row for row in rows if row["state"] in {"dead", "paused"}]
    hot.sort(key=lambda row: (row["state"] != "dead", row["name"]))
    folded: dict[str, list[str]] = {row["name"]: [] for row in hot}
    standalone = []
    for item in stuck:
        # Unread human mail stays one mail item, even when its delivery is stuck.
        if item["to"] == "user" and item["path"] in unread_paths:
            continue
        if item["to"] in folded:
            folded[item["to"]].append(item["path"])
        else:
            standalone.append(item)
    for row in hot:
        name = row["name"]
        paths = folded[name]
        items.append(
            _item(
                "seat",
                id=f"seat:{name}",
                subject=f"seat:{name}",
                title=f"{name} is {row['state']}",
                evidence=", ".join(paths),
                since=_pause_time(directory, name) if row["state"] == "paused" else "",
                project=project,
                fleet=fleet,
            )
        )
    for item in standalone:
        relative = item["path"]
        items.append(
            _item(
                "undelivered",
                id=f"mail:{relative}",
                subject=f"mail:{relative}",
                title=relative,
                **{"from": item["from"]},
                evidence=relative,
                since=_stamp(item["time"]),
                project=project,
                fleet=fleet,
            )
        )
    for record in unaccepted(directory):
        items.append(
            _item(
                "lifecycle",
                id=f"lifecycle:{record['event_id']}",
                subject=f"lifecycle:{record['event_id']}",
                title=record["summary"],
                evidence=record["status"],
                since=_stamp(record["time"]),
                project=project,
                fleet=fleet,
            )
        )
    if state == "blocked" and not any(item["kind"] == "question" for item in items):
        items.append(
            _item(
                "blocked",
                id="status",
                subject="status",
                title="blocked",
                since=updated,
                project=project,
                fleet=fleet,
            )
        )
    try:
        paused = fleet_paused(directory)
    except FoilError:
        paused = False
    if paused:
        items.append(
            _item(
                "paused",
                id="fleet",
                subject="fleet",
                title="fleet paused",
                project=project,
                fleet=fleet,
            )
        )
    if state == "done":
        items.append(
            _item(
                "done",
                id="goal",
                subject="goal",
                title="done",
                since=updated,
                project=project,
                fleet=fleet,
            )
        )
    refused = recorded_refusal(directory)
    if refused is not None:
        line, stamp = refused
        items.append(
            _item(
                "merge",
                id="merge",
                subject="merge",
                title=line,
                since=_stamp(stamp),
                project=project,
                fleet=fleet,
            )
        )
    if shared is None:
        try:
            shared = overlaps(root)
        except (FoilError, OSError):
            shared = {}
    touch = shared.get(fleet)
    if touch:
        others, paths = touch
        items.append(
            _item(
                "conflict",
                id="conflict",
                subject="conflict",
                title=_fit([f"same files as {', '.join(others)}"], 200),
                evidence=_fit(paths, 400),
                project=project,
                fleet=fleet,
            )
        )
    if facts is not None:
        first: dict[str, str] = {}
        for item in items:
            first.setdefault(item["kind"], item["title"])
        facts[(project, fleet)] = {
            "disposition": read.get("disposition", "absent"),
            "state": state if isinstance(state, str) else None,
            "paused": paused,
            "seats": [
                {"name": row["name"], "template": row["template"], "state": row["state"]}
                for row in rows
            ],
            "unread": bool(unread),
            "first": first,
            "fresh": fresh,
        }
    return items


def _ordered(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ranked = sorted(
        enumerate(items),
        key=lambda pair: (pair[1]["rank"], pair[1]["project"], pair[1]["fleet"], pair[0]),
    )
    return [{key: item[key] for key in _FIELDS} for _index, item in ranked]


def collect(root: Path, fleets: list[str], project: str) -> list[dict[str, Any]]:
    from foil.overview import reading

    with reading():
        return _collect_facts(root, fleets, project, None)


def _collect_facts(
    root: Path,
    fleets: list[str],
    project: str,
    facts: dict[tuple[str, str], dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    try:
        shared = overlaps(root)
    except (FoilError, OSError):
        shared = {}
    found = []
    for fleet in fleets:
        found.extend(fleet_items(root, fleet, project, shared, facts))
    return _ordered(found)


def projects() -> list[tuple[str, Path]]:
    """Store projects whose checkout still resolves to that folder, in key order."""

    directory = store_root() / "projects"
    if read_is_symlink(directory) or not read_is_dir(directory):
        return []
    found = []
    for folder in sorted(directory.iterdir(), key=lambda path: path.name):
        record = folder / "project.json"
        if (
            read_is_symlink(folder)
            or not read_is_dir(folder)
            or read_is_symlink(record)
            or not read_is_file(record)
        ):
            continue
        checkout = project_record(folder).get("path") or ""
        if not checkout or not Path(checkout).exists():
            continue
        try:
            if foil_root(Path(checkout)).resolve() != folder.resolve():
                continue
        except FoilError:
            continue
        found.append((folder.name, Path(checkout)))
    return found


def fleet_groups(
    facts: dict[tuple[str, str], dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Every fleet, grouped by project.

    A group is ordered by its first fleet's top inbox rank, then the project
    key. A fleet is ordered by that rank, then its id. No inbox item sorts
    after a fleet that has one. A symlinked ``board`` or ``run`` has no item.

    ``facts``, when given, receives, per ``(project, fleet)``, what the read
    already read: the status read disposition, the reported ``state``, whether
    the fleet is paused, its seats' name, template, and reported state,
    whether human mail is unread, the first title per item kind, and whether
    the registry is a fresh one. The return value is the same either way.
    """

    # One Home read remembers each checkout's common dir. A later read
    # reuses that answer while the checkout and its .git are unchanged.
    from foil.overview import reading

    with reading():
        return _fleet_group_rows(facts)


def _fleet_group_rows(
    facts: dict[tuple[str, str], dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    groups = []
    for key, root in projects():
        blocked = []
        usable = []
        for fleet in fleet_ids(root):
            directory = fleet_dir(root, fleet)
            if read_is_symlink(directory / "board") or read_is_symlink(directory / "run"):
                blocked.append(fleet)
                if facts is not None:
                    facts[(key, fleet)] = {
                        "disposition": "linked",
                        "state": None,
                        "paused": None,
                        "seats": [],
                        "unread": False,
                        "first": {},
                    }
            else:
                usable.append(fleet)
        try:
            items = _collect_facts(root, usable, key, facts) if usable else []
        except (FoilError, OSError):
            items = []
        top = {}
        for item in items:
            top.setdefault(item["fleet"], item)
        rows = []
        for fleet in [*usable, *blocked]:
            item = top.get(fleet)
            rows.append(
                {
                    "fleet": fleet,
                    "rank": None if item is None else item["rank"],
                    "kind": "" if item is None else item["kind"],
                    "title": "" if item is None else item["title"],
                }
            )
        rows.sort(
            key=lambda row: (
                row["rank"] is None,
                0 if row["rank"] is None else row["rank"],
                row["fleet"],
            )
        )
        if rows:
            groups.append({"project": key, "fleets": rows})
    groups.sort(
        key=lambda group: (
            group["fleets"][0]["rank"] is None,
            0 if group["fleets"][0]["rank"] is None else group["fleets"][0]["rank"],
            group["project"],
        )
    )
    return groups


def collect_projects() -> list[dict[str, Any]]:
    from foil.overview import reading

    found = []
    with reading():
        for key, root in projects():
            found.extend(_collect_facts(root, fleet_ids(root), key, None))
    return _ordered(found)


def format_items(items: list[dict[str, Any]], *, scope: str) -> str:
    lines = []
    for item in items:
        since = item["since"] or "-"
        title = _line(item["title"])
        if scope == "projects":
            prefix = f"{item['project']}\t{item['fleet']}\t"
        elif scope == "fleets":
            prefix = f"{item['fleet']}\t"
        else:
            prefix = ""
        lines.append(f"{prefix}{item['kind']}\t{since}\t{item['id']}\t{title}")
    return "\n".join(lines)


def show_items(items: list[dict[str, Any]], *, scope: str, as_json: bool) -> None:
    if as_json:
        print(json.dumps(items, ensure_ascii=False, sort_keys=True))
        return
    text = format_items(items, scope=scope)
    if text:
        print(text)


def _record(root: Path, fleet: str, project: str) -> dict[str, Any]:
    directory = fleet_dir(root, fleet)
    fields, body, raw = _status(directory / "board")
    state = ""
    value = (fields or {}).get("state")
    if raw is None and isinstance(value, str) and value in {"working", "blocked", "done"}:
        state = value
    items = fleet_items(root, fleet, project)
    try:
        paused = fleet_paused(directory)
    except FoilError:
        paused = False
    from foil.overview import goal as overview_goal
    from foil.overview import public_record

    overview = public_record(overview_goal(root, fleet, project))
    return {
        "project": project,
        "fleet": fleet,
        "goal": _goal(body),
        "state": state,
        "paused": paused,
        "journal": _journal(directory),
        "questions": [item for item in items if item["kind"] == "question"],
        "stuck": [item for item in items if item["kind"] in _STUCK],
        "overview": overview,
    }


def _journal(directory: Path) -> list[dict[str, Any]]:
    try:
        return read_log(directory)[-JOURNAL_TAIL:]
    except (FoilError, OSError):
        return []


def collect_brief(root: Path, fleets: list[str], project: str) -> list[dict[str, Any]]:
    from foil.overview import reading

    with reading():
        return [_record(root, fleet, project) for fleet in fleets]


def collect_brief_projects() -> list[dict[str, Any]]:
    from foil.overview import reading

    found = []
    with reading():
        for key, root in projects():
            found.extend(collect_brief(root, fleet_ids(root), key))
    return found


def format_brief(records: list[dict[str, Any]], *, projects_named: bool) -> str:
    blocks = []
    for record in records:
        lines = []
        if projects_named:
            lines.append(f"project {record['project']}")
        lines.append(f"fleet {record['fleet']}")
        lines.append(f"goal: {record['goal'] or '-'}")
        lines.append(f"state: {record['state'] or '-'}")
        overview = record.get("overview") if isinstance(record.get("overview"), dict) else {}
        title = overview.get("title") or ""
        if title:
            lines.append(f"title: {title}")
        if overview.get("state"):
            from foil.overview import reason_words

            reason = overview.get("reason") or ""
            lines.append(f"overview: {overview['state']} ({reason_words(reason)})")
        now = overview.get("now") if isinstance(overview.get("now"), dict) else {}
        now_text = now.get("text") or ""
        if now_text:
            lines.append(f"now: {now_text}")
        next_text = overview.get("next") or ""
        if next_text:
            lines.append(f"next: {next_text}")
        lines.append(f"paused: {'yes' if record['paused'] else 'no'}")
        lines.append("journal:")
        if record["journal"]:
            lines.extend(f"  {render_event(event)}" for event in record["journal"])
        else:
            lines.append("  -")
        lines.append("questions:")
        if record["questions"]:
            lines.extend(
                f"  {item['id']}\t{_line(item['title'])}" for item in record["questions"]
            )
        else:
            lines.append("  -")
        lines.append("stuck:")
        if record["stuck"]:
            lines.extend(
                f"  {item['kind']}\t{item['id']}\t{_line(item['title'])}"
                for item in record["stuck"]
            )
        else:
            lines.append("  -")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def show_brief(records: list[dict[str, Any]], *, projects_named: bool, as_json: bool) -> None:
    if as_json:
        print(json.dumps(records, ensure_ascii=False, sort_keys=True))
        return
    text = format_brief(records, projects_named=projects_named)
    if text:
        print(text)
