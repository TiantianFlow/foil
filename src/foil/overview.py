"""Goal overview records, derived from files. Writes nothing. No Bridge import."""

from __future__ import annotations

import os
import re
import stat
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from foil.answer import quoted_answer, quoted_stamp
from foil.board import _ROOM_CHILD, _ROOM_ID, _TIME, ROOM_CONTRACTS, items_for, mail_from
from foil.delivery import fleet_paused
from foil.errors import FoilError
from foil.front import parse_front
from foil.inbox import (
    STATUS_CAP,
    _goal,
    _line,
    _questions,
    _read_status,
    _section,
    _seen,
    _stamp,
    projects,
)
from foil.journal import read_log as read_journal
from foil.mail_ops import undelivered
from foil.merge import merged_mark, recorded_refusal
from foil.presets import load_template, read_description
from foil.project import foil_root, home_read
from foil.runner import load_record
from foil.statuslog import (
    asked_since,
    clean_check_at,
    clean_result,
    clean_text,
    first_seen,
    question_recorded,
    read_lines,
    salvage,
)
from foil.store import (
    SAFE_ID,
    fleet_dir,
    fleet_ids,
    load_registry,
    read_is_dir,
    read_is_symlink,
    read_lstat,
    remembered_reads,
    remembered_text,
)
from foil.tmux import TmuxController, TmuxError

QUIET = 30 * 60
FOLLOWUP = 7 * 24 * 60 * 60
TASK = re.compile(r"(?:^|[^\w-])tasks/([A-Za-z0-9][A-Za-z0-9._-]*?)\.md\b")
RESULT = re.compile(
    r"(?:^|[^\w-])results/((?:[A-Za-z0-9._-]+/)*[A-Za-z0-9][A-Za-z0-9._-]*?)\.md\b"
)
TRAIL_NUM = re.compile(r"-\d+$")
HEADING = re.compile(r"^# (.+)$", re.M)
CHECK = re.compile(r"^- \[([ xX])\]")
SKIP = {"user", "master", "foil"}
STATE_ORDER = {
    "needs_you": 0,
    "stalled": 1,
    "unclear": 2,
    "moving": 3,
    "waiting": 4,
    "finished": 5,
}
REASON_EN = {
    "question": "Asked",
    "followup": "Finished, with a question left",
    "answered": "Answered, waiting for the lead",
    "answer_unread": "The lead has not picked up your answer",
    "running": "A seat is working",
    "lead": "The lead is working",
    "wait": "Waiting on others",
    "master": "Waiting on the master",
    "check_overdue": "Check time has passed",
    "no_check_time": "Waits, with no check time",
    "blocked": "Blocked, no reason given",
    "quiet": "Quiet",
    "master_quiet": "The master has not answered",
    "seat_down": "A seat stopped",
    "paused": "Paused",
    "done": "Finished",
    "refused": "status.md can't be read",
    "oversized": "status.md is too large",
    "unreadable": "status.md can't be read",
    "no_status": "No status.md yet",
    "linked": "A board path is a symlink",
    "error": "This fleet could not be read",
}
_read: threading.local = threading.local()


@contextmanager
def _reading() -> Iterator[None]:
    """One overview call: git common dirs, file text, templates, and tmux windows."""

    outer = getattr(_read, "on", False)
    with home_read(), remembered_reads():
        if outer:
            yield
            return
        _read.on = True
        _read.templates = {}
        _read.windows = None
        _read.logs = {}
        _read.parsed = {}
        _read.boards = {}
        _read.tmux_failed = False
        try:
            yield
        finally:
            _read.on = False
            _read.templates = {}
            _read.windows = None
            _read.logs = {}
            _read.parsed = {}
            _read.boards = {}
            _read.tmux_failed = False


def _log_lines(directory: Path) -> list[dict[str, Any]]:
    logs = getattr(_read, "logs", None)
    if logs is None:
        return read_lines(directory)
    key = str(directory)
    if key not in logs:
        logs[key] = read_lines(directory)
    return logs[key]


_front_lock = threading.Lock()
_fronts: dict[tuple, Any] = {}
_front_latest: dict[str, tuple] = {}
_FRONT_CAP = 100_000
_RECENT_NS = 2_000_000_000


def _front_info(path: Path) -> tuple[tuple, bool] | None:
    try:
        info = read_lstat(path)
    except OSError:
        return None
    key = (str(path), info.st_mtime_ns, info.st_size, info.st_ino, info.st_ctime_ns)
    recent = time.time_ns() - max(info.st_mtime_ns, info.st_ctime_ns) < _RECENT_NS
    return key, recent


def _parsed(path: Path, text: str) -> Any:
    cache = getattr(_read, "parsed", None)
    key = str(path)
    if cache is not None and key in cache:
        stored = cache[key]
        if stored[0] == text:
            return stored[1]
    found = _front_info(path)
    front = None
    if found is not None and not found[1]:
        with _front_lock:
            stored = _fronts.get(found[0])
        if stored is not None:
            front = stored
    if front is None:
        front = parse_front(text)
        again = _front_info(path)
        if found is not None and again is not None and not again[1] and again[0] == found[0]:
            with _front_lock:
                if len(_fronts) >= _FRONT_CAP:
                    _fronts.clear()
                    _front_latest.clear()
                path_key = found[0][0]
                previous = _front_latest.get(path_key)
                if previous is not None and previous != found[0]:
                    _fronts.pop(previous, None)
                _front_latest[path_key] = found[0]
                _fronts[found[0]] = front
    if cache is not None:
        cache[key] = (text, front)
    return front


def _windows() -> dict[str, tuple[str, str, str]] | None:
    if getattr(_read, "windows", None) is not None:
        return _read.windows
    try:
        facts = TmuxController().window_facts()
    except TmuxError:
        facts = None
    if getattr(_read, "on", False):
        _read.windows = facts if facts is not None else {}
        if facts is None:
            _read.tmux_failed = True
        return _read.windows
    return facts


def _description(root: Path, name: str) -> str:
    cache = getattr(_read, "templates", None)
    key = (str(root), name)
    if cache is not None and key in cache:
        return cache[key]
    try:
        text = read_description(load_template(root, name))
    except (FoilError, OSError, UnicodeDecodeError):
        text = ""
    if cache is not None:
        cache[key] = text
    return text


def reading() -> Iterator[None]:
    """One inbox or overview read: git common dirs, file text, and tmux windows."""

    return _reading()


def seats_for_read(root: Path, registry: dict, directory: Path) -> list[dict]:
    """Seat name, template, and state. One tmux list. No template load."""

    return _overview_seats(root, registry, directory, descriptions=False)


def _overview_seats(
    root: Path, registry: dict, directory: Path, *, descriptions: bool = True
) -> list[dict]:
    """Seat rows for overview. Templates once per project; tmux once per server."""

    windows = _windows()
    failed = bool(getattr(_read, "tmux_failed", False))
    rows = []
    board = directory / "board"
    fleet_id = str(registry["fleet_id"])
    for seat_name, record in sorted(registry["seats"].items()):
        description = _description(root, record["template"]) if descriptions else ""
        if record.get("state") in ("killed", "joined"):
            state = record["state"]
        elif failed or windows is None:
            state = "dead"
        else:
            window = record.get("window_id") or ""
            fact = windows.get(window) if window.startswith("@") else None
            alive = (
                fact is not None
                and fact[2] != "1"
                and fact[0] == fleet_id
                and fact[1] == seat_name
            )
            state = "alive" if alive else "dead"
        turns = load_record(board, seat_name)
        shown_state = state
        if state == "alive":
            shown_state = "paused" if turns["paused"] else "idle"
            if not turns["paused"] and turns["turn_started"] is not None:
                shown_state = "working"
        rows.append(
            {
                "name": seat_name,
                "template": record["template"],
                "state": shown_state,
                "description": description,
            }
        )
    return rows


def _now(at: datetime | None) -> datetime:
    if at is None:
        return datetime.now(UTC)
    if at.tzinfo is None:
        return at.replace(tzinfo=UTC)
    return at.astimezone(UTC)


def _stamp_of(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_stamp(value: str) -> datetime | None:
    if not value or not _TIME.fullmatch(value):
        return None
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


def _age(stamp: str, at: datetime) -> float | None:
    moment = _parse_stamp(stamp)
    if moment is None:
        return None
    return (at - moment).total_seconds()


def _file_stamp(path: Path) -> str:
    try:
        return _stamp_of(datetime.fromtimestamp(read_lstat(path).st_mtime, UTC))
    except OSError:
        return ""


def _read_file(path: Path) -> str | None:
    try:
        info = read_lstat(path)
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
            return None
        if info.st_size > STATUS_CAP:
            return None
        return remembered_text(path)
    except (OSError, UnicodeDecodeError):
        return None


def _sentence_end(line: str) -> int | None:
    """Index of the first sentence end, or None.

    ``.!?`` ends a sentence only when a space or the end follows.
    ``。！？`` always ends a sentence.
    """

    for index, char in enumerate(line):
        if char in "。！？":
            return index
        if char in ".!?":
            nxt = index + 1
            if nxt == len(line) or line[nxt].isspace():
                return index
    return None


def short_ask(text: str, limit: int = 80) -> str:
    line = " ".join(str(text).split())
    end = _sentence_end(line)
    if end is not None:
        piece = line[: end + 1].strip()
        if piece:
            line = piece
    if len(line) <= limit:
        return line
    head = line[: limit - 1].rsplit(" ", 1)[0]
    return (head or line[: limit - 1]) + "…"


def _is_lead(name: str) -> bool:
    return name == "lead" or name.startswith("lead-")


def _owner_matches(owner: str, recipient: str) -> bool:
    if not owner or not recipient:
        return False
    if owner == recipient:
        return True
    return TRAIL_NUM.sub("", owner) == TRAIL_NUM.sub("", recipient)


def _stage(name: str, template: str) -> str:
    token = (template or name).lower()
    if token.startswith("review") or token.startswith("challeng"):
        return "review"
    if token.startswith("verif") or token.startswith("valid"):
        return "verify"
    if token.startswith(("research", "archi", "requir", "design", "ux", "strat")):
        return "explore"
    return "build"


def _blank(project: str, fleet: str) -> dict[str, Any]:
    return {
        "project": project,
        "fleet": fleet,
        "title": fleet,
        "title_source": "fleet",
        "state": "unclear",
        "reason": "error",
        "since": "",
        "paused": False,
        "now": {"text": "", "source": "none", "time": ""},
        "next": "",
        "wait": None,
        "result": None,
        "running": [],
        "running_more": 0,
        "progress": None,
        "questions": [],
        "last": {"time": "", "kind": ""},
        "alerts": [],
        "status_file": "absent",
    }


def _alert(kind: str, text: str) -> dict[str, str]:
    return {"kind": kind, "text": text}


def _list_md(directory: Path) -> list[Path]:
    try:
        if read_is_symlink(directory) or not read_is_dir(directory):
            return []
        return sorted(path for path in directory.iterdir() if path.suffix == ".md")
    except OSError:
        return []


def _walk_md(directory: Path) -> list[Path]:
    found: list[Path] = []
    try:
        if read_is_symlink(directory) or not read_is_dir(directory):
            return []
        for top, dirs, names in os.walk(directory, followlinks=False):
            base = Path(top)
            kept = []
            for name in dirs:
                child = base / name
                if read_is_symlink(child):
                    continue
                kept.append(name)
            dirs[:] = kept
            for name in names:
                if name.endswith(".md"):
                    found.append(base / name)
    except OSError:
        return []
    return found


def _board_cache() -> dict[str, Any] | None:
    return getattr(_read, "boards", None)


def _tasks(board: Path) -> tuple[dict[str, dict[str, str]], dict[str, str]]:
    cache = _board_cache()
    key = str(board)
    if cache is not None and ("tasks", key) in cache:
        return cache[("tasks", key)]
    tasks: dict[str, dict[str, str]] = {}
    aliases: dict[str, str] = {}
    for path in _list_md(board / "tasks"):
        text = _read_file(path)
        if text is None:
            continue
        front = _parsed(path, text)
        fields = front.fields if front.raw is None and isinstance(front.fields, dict) else {}
        stem = path.stem
        owner = fields.get("owner") if isinstance(fields.get("owner"), str) else ""
        alias = fields.get("id") if isinstance(fields.get("id"), str) else ""
        heading = ""
        found = HEADING.search(front.body if front.raw is None else text)
        if found:
            heading = _line(found.group(1))
        acceptance = fields.get("acceptance") if isinstance(fields.get("acceptance"), str) else ""
        title = heading or (acceptance[:80] if acceptance else "") or stem
        tasks[stem] = {"owner": owner or "", "title": title, "id": alias or ""}
        aliases[stem] = stem
        if alias:
            aliases[alias] = stem
    found = (tasks, aliases)
    if cache is not None:
        cache[("tasks", key)] = found
    return found


def _resolve_task(name: str, aliases: dict[str, str]) -> str | None:
    key = name[:-3] if name.endswith(".md") else name
    if "/" in key:
        key = key.rsplit("/", 1)[-1]
    return aliases.get(key)


def _results(board: Path, aliases: dict[str, str]) -> dict[str, dict[str, str]]:
    cache = _board_cache()
    board_key = str(board)
    if cache is not None and ("results", board_key) in cache:
        return cache[("results", board_key)]
    found: dict[str, dict[str, str]] = {}
    root = board / "results"
    root_text = str(root)
    prefix = root_text + "/"
    for path in _walk_md(root):
        text = _read_file(path)
        if text is None:
            continue
        front = _parsed(path, text)
        fields = front.fields if front.raw is None and isinstance(front.fields, dict) else {}
        path_text = str(path)
        rel = (
            path_text[len(prefix) :]
            if path_text.startswith(prefix)
            else path.relative_to(root).as_posix()
        )
        key = rel[:-3] if rel.endswith(".md") else rel
        task_name = fields.get("task") if isinstance(fields.get("task"), str) else ""
        author = fields.get("author") if isinstance(fields.get("author"), str) else ""
        outcome = fields.get("outcome") if isinstance(fields.get("outcome"), str) else ""
        belongs = _resolve_task(task_name, aliases) if task_name else None
        if belongs is None:
            belongs = _resolve_task(path.stem, aliases)
        record = {
            "task": belongs or "",
            "author": author or "",
            "outcome": outcome or "",
            "mtime": _file_stamp(path),
            "title": "",
        }
        record["path"] = f"results/{rel}"
        found[key] = record
        found[path.stem] = record
    if cache is not None:
        cache[("results", board_key)] = found
    return found


def _messages(board: Path) -> list[dict[str, Any]]:
    cache = _board_cache()
    board_key = str(board)
    if cache is not None and ("messages", board_key) in cache:
        return cache[("messages", board_key)]
    messages: list[dict[str, Any]] = []
    mail_root = board / "mail"
    try:
        boxes = (
            []
            if read_is_symlink(mail_root) or not read_is_dir(mail_root)
            else list(mail_root.iterdir())
        )
    except OSError:
        boxes = []
    for mailbox in boxes:
        if (
            read_is_symlink(mailbox)
            or not read_is_dir(mailbox)
            or not SAFE_ID.fullmatch(mailbox.name)
        ):
            continue
        for path in _list_md(mailbox):
            named = mail_from(board, mailbox.name, path.name)
            if named is None:
                continue
            text = _read_file(path)
            if text is None:
                continue
            front = _parsed(path, text)
            if front.raw is not None or not isinstance(front.fields, dict):
                continue
            if front.fields.get("contract") != "mail/v1":
                continue
            when, sender = named
            messages.append(
                {
                    "time": when,
                    "sender": sender,
                    "recipients": [mailbox.name],
                    "body": front.body,
                    "kind": "mail",
                }
            )
    room_root = board / "room"
    try:
        rooms = (
            []
            if read_is_symlink(room_root) or not read_is_dir(room_root)
            else list(room_root.iterdir())
        )
    except OSError:
        rooms = []
    for directory in rooms:
        if (
            read_is_symlink(directory)
            or not read_is_dir(directory)
            or not _ROOM_ID.match(directory.name)
        ):
            continue
        for path in _list_md(directory):
            if path.name != f"{directory.name}.md" and not _ROOM_CHILD.match(path.name):
                continue
            text = _read_file(path)
            if text is None:
                continue
            front = _parsed(path, text)
            if front.raw is not None or not isinstance(front.fields, dict):
                continue
            fields = front.fields
            if fields.get("contract") not in ROOM_CONTRACTS:
                continue
            sender = str(fields.get("from", ""))
            when = str(fields.get("time", ""))
            if sender == "foil" or not SAFE_ID.fullmatch(sender) or not _TIME.fullmatch(when):
                continue
            wakes = fields.get("wakes")
            if fields.get("contract") == "room/v2":
                if not isinstance(wakes, list):
                    continue
                recipients = [item for item in wakes if isinstance(item, str)]
            elif isinstance(wakes, list):
                recipients = [item for item in wakes if isinstance(item, str)]
            else:
                members = fields.get("members")
                recipients = (
                    [item for item in members if isinstance(item, str)]
                    if isinstance(members, list)
                    else []
                )
            if front.body.strip() == "decline":
                continue
            messages.append(
                {
                    "time": when,
                    "sender": sender,
                    "recipients": recipients,
                    "body": front.body,
                    "kind": "room",
                }
            )
    messages.sort(key=lambda item: (item["time"], item["kind"], item["sender"]))
    if cache is not None:
        cache[("messages", board_key)] = messages
    return messages


def _named_tasks(body: str, aliases: dict[str, str]) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for match in TASK.finditer(body):
        key = _resolve_task(match.group(1), aliases)
        if key and key not in seen:
            seen.add(key)
            found.append(key)
    return found


def _named_results(body: str) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for match in RESULT.finditer(body):
        key = match.group(1)
        if key not in seen:
            seen.add(key)
            found.append(key)
    return found


def _result_of(name: str, results: dict[str, dict[str, str]]) -> dict[str, str] | None:
    if name in results:
        return results[name]
    return results.get(name.rsplit("/", 1)[-1])


def _progress(body: str) -> dict[str, int] | None:
    lines = body.splitlines()
    start = next((i + 1 for i, line in enumerate(lines) if line.strip() == "## Checklist"), None)
    if start is None:
        return None
    done = total = 0
    for line in lines[start:]:
        if line.startswith("## "):
            break
        found = CHECK.match(line.strip())
        if not found:
            continue
        total += 1
        if found.group(1).lower() == "x":
            done += 1
    if total == 0:
        return None
    return {"done": done, "total": total}


def _field_alerts(fields: dict[str, Any] | None) -> list[dict[str, str]]:
    alerts: list[dict[str, str]] = []
    if not fields:
        return alerts
    for key in ("title", "now", "next", "wait_on", "check_at", "result"):
        value = fields.get(key)
        bad_check = (
            key == "check_at"
            and isinstance(value, str)
            and value
            and not clean_check_at(value)
        )
        if isinstance(value, (list, dict)) or bad_check:
            alerts.append(_alert("field", key))
    return alerts


def _status_view(board: Path, fleet: Path, at: datetime) -> dict[str, Any]:
    read: dict[str, Any] = {}
    fields, body, raw = _read_status(board, read)
    disposition = str(read.get("disposition") or "absent")
    salvaged = salvage(raw) if raw is not None else {}
    source: dict[str, Any] = salvaged if raw is not None else (fields or {})
    alerts = _field_alerts(fields if raw is None else None)
    if raw is not None:
        alerts.append(_alert("status_refused", "status.md"))
    if disposition == "absent":
        alerts.append(_alert("no_status", "status.md"))
    state = source.get("state") if isinstance(source.get("state"), str) else ""
    if state not in {"working", "blocked", "done"}:
        state = ""
    updated = _stamp(source.get("updated"))
    path = board / "status.md"
    file_time = _file_stamp(path) if disposition in {"ok", "refused"} else ""
    if updated:
        parsed = _parse_stamp(updated)
        if parsed is None or parsed > at + timedelta(minutes=5):
            updated = ""
    if not updated:
        updated = file_time
    title = _scalar_text(source.get("title"))
    now_text = _scalar_text(source.get("now"))
    next_text = _scalar_text(source.get("next"))
    wait_on = _scalar_text(source.get("wait_on"))
    check_at = ""
    if not isinstance(source.get("check_at"), (list, dict)):
        raw_check = source.get("check_at") if isinstance(source.get("check_at"), str) else ""
        check_at = clean_check_at(raw_check)
        if raw is not None and raw_check and not check_at:
            alerts.append(_alert("field", "check_at"))
    result_raw = ""
    if not isinstance(source.get("result"), (list, dict)):
        raw_result = source.get("result") if isinstance(source.get("result"), str) else ""
        result_raw = clean_result(raw_result)
    questions = []
    if raw is None:
        parsed = _questions(fields, raw) or []
        questions = parsed
    return {
        "disposition": disposition,
        "fields": fields,
        "body": body,
        "raw": raw,
        "line": read.get("line"),
        "state": state,
        "updated": updated,
        "file_time": file_time,
        "title": title,
        "now": now_text,
        "next": next_text,
        "wait_on": wait_on,
        "check_at": check_at,
        "result": result_raw,
        "questions": questions,
        "alerts": alerts,
        "mtime": file_time,
    }


def _scalar_text(value: object) -> str:
    if isinstance(value, (list, dict)):
        return ""
    return clean_text(value)


def _title(status: dict[str, Any], fleet: str) -> tuple[str, str]:
    if status["title"]:
        return status["title"], "title"
    body = status["body"] or ""
    goal = _goal(body)
    if not goal:
        return fleet, "fleet"
    mandate = _section(body.splitlines(), "## Mandate")
    if mandate is not None:
        for line in mandate:
            stripped = line.strip()
            if stripped.lower().startswith("done when:") and stripped.split(":", 1)[1].strip():
                return short_ask(goal, 80), "done_when"
        return short_ask(goal, 80), "mandate"
    return short_ask(goal, 80), "body"


def _result_obj(status: dict[str, Any]) -> dict[str, str] | None:
    if status["state"] != "done" or not status["result"]:
        return None
    text = status["result"]
    word, _, rest = text.partition(":")
    word = word.strip()
    if word in {"pass", "fail", "dropped"}:
        return {"outcome": word, "text": rest.strip()}
    return {"outcome": "", "text": text}


def decide(facts: dict[str, Any]) -> tuple[str, str]:
    """First match wins. ``facts`` holds the terms from the spec."""

    done = facts["state"] == "done"
    if facts["linked"]:
        return "unclear", "linked"
    if facts["open_human"] and not done:
        return "needs_you", "question"
    if facts["open_human"] and facts["finished_age"] < FOLLOWUP:
        return "needs_you", "followup"
    if done:
        return "finished", "done"
    if facts["status_file"] in ("refused", "oversized", "unreadable"):
        return "unclear", facts["status_file"]
    if facts["paused"]:
        return "stalled", "paused"
    answered = facts["answered_age"] is not None
    if answered and facts["answered_age"] < QUIET:
        return "moving", "answered"
    blocked = facts["state"] == "blocked"
    if not blocked and (facts["busy_worker"] or (facts["open_tasks"] and not facts["quiet"])):
        return "moving", "running"
    if facts["wait_on"] or blocked:
        if facts["wait_on"] and facts["check_future"]:
            return "waiting", "wait"
        if facts["wait_on"]:
            return "stalled", "check_overdue" if facts["check_at"] else "no_check_time"
        if not facts["open_master"]:
            return "stalled", "answer_unread" if answered else "blocked"
    if facts["open_master"]:
        return ("stalled", "master_quiet") if facts["quiet"] else ("waiting", "master")
    if facts["busy_lead"] or not facts["quiet"]:
        return "moving", "lead"
    if facts["status_file"] == "absent":
        return "unclear", "no_status"
    if facts["seat_down"]:
        return "stalled", "seat_down"
    return "stalled", "answer_unread" if answered else "quiet"


def _empty_goal(
    status: dict[str, Any],
    tasks: dict,
    messages: list,
    rows: list,
) -> bool:
    if status["disposition"] != "absent":
        return False
    if tasks or messages:
        return False
    alive = [row for row in rows if row.get("state") in {"working", "idle", "joined"}]
    return not alive


def goal(
    root: Path,
    fleet: str,
    project: str,
    *,
    at: datetime | None = None,
    directory: Path | None = None,
) -> dict[str, Any]:
    """One overview record. Never raises for a broken board."""

    try:
        with _reading():
            return _goal_record(root, fleet, project, at=at, directory=directory)
    except (FoilError, OSError):
        record = _blank(project, fleet)
        record["reason"] = "error"
        return record


def _goal_record(
    root: Path,
    fleet: str,
    project: str,
    *,
    at: datetime | None,
    directory: Path | None = None,
) -> dict[str, Any]:
    moment = _now(at)
    stamp = _stamp_of(moment)
    directory = fleet_dir(root, fleet) if directory is None else directory
    board = directory / "board"
    record = _blank(project, fleet)
    if read_is_symlink(board) or read_is_symlink(directory / "run"):
        record["state"], record["reason"] = "unclear", "linked"
        record["status_file"] = "linked"
        return record
    status = _status_view(board, directory, moment)
    record["status_file"] = status["disposition"]
    tasks, aliases = _tasks(board)
    results = _results(board, aliases)
    messages = _messages(board)
    try:
        registry = load_registry(root, fleet)
        rows = _overview_seats(root, registry, directory)
    except (FoilError, OSError):
        registry, rows = {"seats": {}}, []
    seats = {row["name"]: row for row in rows}
    dispatched, returned, closed_by_file = _rounds(messages, tasks, aliases, results)
    last_activity = ""
    last_kind = ""

    def touch(when: str, kind: str) -> None:
        nonlocal last_activity, last_kind
        if when and when >= last_activity:
            last_activity = when
            last_kind = kind

    for message in messages:
        sender = message["sender"]
        if sender not in {"user", "foil"}:
            touch(message["time"], "mail" if message["kind"] == "mail" else "room")
    for stamp in closed_by_file.values():
        touch(stamp, "result")

    if status["updated"]:
        touch(status["updated"], "status")

    try:
        events = read_journal(directory)
    except (FoilError, OSError):
        events = []
    for event in events:
        if event.get("event") in {"spawn", "turn_start", "turn_end", "decision"}:
            touch(_stamp(event.get("time")), "journal")

    try:
        paused = fleet_paused(directory)
    except FoilError:
        paused = False
    record["paused"] = paused

    running_all: list[dict[str, Any]] = []
    lost = 0
    open_live = False
    seat_down = False
    lead_row = seats.get("lead")
    if lead_row and lead_row.get("state") in {"dead", "paused"}:
        seat_down = True
    busy_worker = False
    busy_lead = bool(lead_row and lead_row.get("state") == "working")
    for row in rows:
        if row.get("state") == "working" and row.get("name") != "lead":
            busy_worker = True
        if row.get("state") in {"dead", "paused"}:
            record["alerts"].append(_alert("seat", row["name"]))

    for key, task in tasks.items():
        if not dispatched[key]:
            continue
        last_dispatch = max(dispatched[key], key=lambda item: item[0])
        last_return = max((item[0] for item in returned[key]), default="")
        closed_file = closed_by_file.get(key, "")
        if not last_return and closed_file:
            last_return = closed_file
        is_open = last_dispatch[0] > last_return
        if not is_open:
            continue
        holder = last_dispatch[1]
        holder_row = seats.get(holder)
        gone = holder_row is None or holder_row.get("state") == "killed"
        if gone:
            lost += 1
            continue
        holder_state = holder_row.get("state") if holder_row else ""
        if holder_state in {"dead", "paused"}:
            seat_down = True
        if holder_state == "paused":
            continue
        if holder_row and holder_state in {"working", "idle", "joined"}:
            open_live = True
        template = str(holder_row.get("template") or "") if holder_row else ""
        running_all.append(
            {
                "task": key,
                "title": task["title"],
                "seat": holder,
                "stage": _stage(holder, template),
                "since": last_dispatch[0],
                "seat_state": holder_state,
            }
        )
    running_all.sort(key=lambda item: item["since"])
    record["running"] = running_all[:5]
    record["running_more"] = max(0, len(running_all) - 5)
    if lost:
        record["alerts"].append(_alert("lost_task", str(lost)))

    questions_out = []
    open_human = False
    open_master = False
    answered_age = None
    oldest_open = ""
    for question in status["questions"][:20]:
        qid = question["id"]
        ask = question["title"]
        lines = _log_lines(directory)
        since = asked_since(directory, qid, ask, lines)
        recorded = question_recorded(directory, qid, ask, lines)
        answer = quoted_answer(board, qid, since, ask, recorded=recorded)
        owner = question.get("from") or "human"
        state = "answered" if answer is not None else "open"
        asked = since or status["updated"]
        answered = ""
        if answer is not None:
            # mail time is recovered from quoted_answer only as text; use asked as fallback
            answered = stamp
            age = None
            # find mail stamp
            answered_stamp = _answer_stamp(board, qid, since, ask, recorded)
            if answered_stamp:
                answered = answered_stamp
                age = _age(answered_stamp, moment)
            if age is not None and (answered_age is None or age < answered_age):
                answered_age = age
        if state == "open":
            if owner == "master":
                open_master = True
            else:
                open_human = True
            if asked and (not oldest_open or asked < oldest_open):
                oldest_open = asked
        questions_out.append(
            {
                "id": qid,
                "ask": ask,
                "options": question.get("options") or [],
                "recommended": question.get("recommended") or "",
                "why": question.get("why") or "",
                "evidence": question.get("evidence") or "",
                "owner": owner if owner in {"human", "master"} else "human",
                "state": state,
                "asked": asked or "",
                "answered": answered,
            }
        )
    record["questions"] = questions_out

    try:
        unread = [
            item
            for item in items_for(board, "user", _seen(directory))
            if item["relative"].startswith("mail/")
        ]
    except (FoilError, OSError):
        unread = []
    if unread:
        record["alerts"].append(_alert("mail", str(len(unread))))
    try:
        stuck = undelivered(board)
    except (FoilError, OSError):
        stuck = []
    if stuck:
        record["alerts"].append(_alert("undelivered", str(len(stuck))))
    if recorded_refusal(directory) is not None:
        record["alerts"].append(_alert("merge", "refused"))
    if merged_mark(directory) is not None:
        pass

    title, title_source = _title(status, fleet)
    record["title"] = title
    record["title_source"] = title_source
    record["next"] = status["next"]
    record["progress"] = _progress(status["body"] or "")
    record["result"] = _result_obj(status)
    if status["wait_on"]:
        record["wait"] = {"on": status["wait_on"], "check_at": status["check_at"]}

    now_source = "none"
    now_text = ""
    now_time = ""
    if status["now"]:
        appeared = (
            first_seen(directory, "now", status["now"], _log_lines(directory))
            or status["updated"]
        )
        stale = False
        for key in tasks:
            for when, _approx in returned[key]:
                if appeared and when > appeared:
                    stale = True
            closed = closed_by_file.get(key)
            if closed and appeared and closed > appeared:
                stale = True
        if not stale:
            now_source = "status"
            now_text = status["now"]
            now_time = appeared
    if now_source != "status":
        if running_all:
            now_source = "tasks"
            now_text = running_all[0]["title"]
            now_time = running_all[0]["since"]
        else:
            now_source = "none"
            now_text = ""
    record["now"] = {"text": now_text, "source": now_source, "time": now_time}

    quiet_age = _age(last_activity, moment) if last_activity else None
    quiet = quiet_age is None or quiet_age >= QUIET
    check_future = False
    if status["check_at"]:
        check_moment = _parse_stamp(status["check_at"])
        check_future = bool(check_moment and check_moment > moment)
    finished_at = first_seen(directory, "state", "done", _log_lines(directory)) or status["updated"]
    finished_age = _age(finished_at, moment) if finished_at else 0.0
    if finished_age is None:
        finished_age = 0.0

    facts = {
        "state": status["state"],
        "linked": False,
        "open_human": open_human,
        "open_master": open_master,
        "finished_age": finished_age if status["state"] == "done" else FOLLOWUP,
        "status_file": status["disposition"],
        "paused": paused,
        "answered_age": answered_age,
        "busy_worker": busy_worker,
        "open_tasks": open_live,
        "quiet": quiet,
        "wait_on": bool(status["wait_on"]),
        "check_future": check_future,
        "check_at": status["check_at"],
        "busy_lead": busy_lead,
        "seat_down": seat_down,
    }
    if status["disposition"] == "absent" and not status["state"]:
        facts["status_file"] = "absent"
    state, reason = decide(facts)
    record["state"] = state
    record["reason"] = reason
    record["last"] = {"time": last_activity, "kind": last_kind}

    if state == "needs_you":
        record["since"] = oldest_open or status["mtime"]
    elif state == "moving":
        started = running_all[0]["since"] if running_all else last_activity
        record["since"] = started or status["mtime"]
    elif state == "waiting":
        appeared = first_seen(directory, "wait_on", status["wait_on"], _log_lines(directory))
        record["since"] = appeared or last_activity or status["mtime"]
    elif state == "stalled":
        if reason == "check_overdue":
            record["since"] = status["check_at"]
        else:
            record["since"] = last_activity or status["mtime"]
    elif state == "finished":
        record["since"] = finished_at or status["mtime"]
    else:
        record["since"] = status["mtime"]

    alerts = status["alerts"] + record["alerts"]
    record["alerts"] = alerts[:5]
    record["_empty"] = _empty_goal(status, tasks, messages, rows)
    return record


def _rounds(
    messages: list[dict[str, Any]],
    tasks: dict[str, dict[str, str]],
    aliases: dict[str, str],
    results: dict[str, dict[str, str]],
) -> tuple[
    dict[str, list[tuple[str, str]]],
    dict[str, list[tuple[str, bool]]],
    dict[str, str],
]:
    """Dispatches, message returns, and result-file closes, by the rules in 6.2 and 6.3."""

    dispatched: dict[str, list[tuple[str, str]]] = {key: [] for key in tasks}
    returned: dict[str, list[tuple[str, bool]]] = {key: [] for key in tasks}
    sent_to: dict[str, set[str]] = {key: set() for key in tasks}
    for message in messages:
        sender = message["sender"]
        if sender in SKIP:
            continue
        names = _named_tasks(message["body"], aliases)
        if _is_lead(sender):
            for recipient in message["recipients"]:
                if _is_lead(recipient) or recipient == "user":
                    continue
                if not names:
                    continue
                owned = [
                    key
                    for key in names
                    if _owner_matches(tasks.get(key, {}).get("owner", ""), recipient)
                ]
                chosen = owned if owned else names[:1]
                for key in chosen:
                    dispatched[key].append((message["time"], recipient))
                    sent_to[key].add(recipient)
        for result_name in _named_results(message["body"]):
            rec = _result_of(result_name, results)
            if rec is None or not rec["task"] or rec["task"] not in tasks:
                continue
            key = rec["task"]
            if _is_lead(sender):
                continue
            qualifies = sender == rec["author"] or sender in sent_to[key]
            if qualifies or not returned[key]:
                returned[key].append((message["time"], False))
    closed_by_file: dict[str, str] = {}
    seen: set[str] = set()
    for rec in results.values():
        key = rec["task"]
        if not key or key in seen:
            continue
        seen.add(key)
        if key in tasks and dispatched[key] and not returned[key]:
            closed_by_file[key] = rec["mtime"]
    return dispatched, returned, closed_by_file


def _event(
    when: str,
    kind: str,
    *,
    task: str = "",
    title: str = "",
    seat: str = "",
    outcome: str = "",
    text: str = "",
    approx: bool = False,
    target: str = "",
) -> dict[str, Any]:
    return {
        "time": when,
        "kind": kind,
        "task": task,
        "title": title,
        "seat": seat,
        "outcome": outcome,
        "text": text,
        "approx": approx,
        "target": target,
    }


def timeline(root: Path, fleet: str) -> list[dict[str, Any]]:
    """Every timed event for one fleet. Writes nothing. No live seat state."""

    try:
        with _reading():
            return _timeline(root, fleet)
    except (FoilError, OSError):
        return []


def _timeline(root: Path, fleet: str) -> list[dict[str, Any]]:
    directory = fleet_dir(root, fleet)
    board = directory / "board"
    if read_is_symlink(board) or read_is_symlink(directory / "run"):
        return []
    status = _status_view(board, directory, datetime.now(UTC))
    tasks, aliases = _tasks(board)
    results = _results(board, aliases)
    messages = _messages(board)
    dispatched, returned, closed_by_file = _rounds(messages, tasks, aliases, results)
    found: list[dict[str, Any]] = []

    lines = _log_lines(directory)
    if lines:
        for line in lines:
            when = _stamp(line.get("time")) or _stamp(line.get("updated"))
            if not when:
                continue
            state = line.get("state") if isinstance(line.get("state"), str) else ""
            now_text = line.get("now") if isinstance(line.get("now"), str) else ""
            found.append(
                _event(
                    when,
                    "status",
                    text=now_text or state,
                    target="status.md",
                )
            )
    elif status["disposition"] in {"ok", "refused"} and status["updated"]:
        found.append(
            _event(
                status["updated"],
                "status",
                text=status["now"] or status["state"],
                target="status.md",
            )
        )

    asked_seen: set[tuple[str, str]] = set()
    for line in lines:
        questions = line.get("questions")
        if not isinstance(questions, list):
            continue
        for question in questions:
            if not isinstance(question, dict):
                continue
            qid = str(question.get("id") or "")
            ask = clean_text(str(question.get("ask") or ""))
            key = (qid, ask)
            if not qid or key in asked_seen:
                continue
            asked_seen.add(key)
            stamps = [
                stamp
                for stamp in (_stamp(line.get("time")), _stamp(line.get("updated")))
                if stamp
            ]
            when = min(stamps) if stamps else ""
            if not when:
                continue
            found.append(
                _event(when, "asked", title=ask, text=ask, target="status.md")
            )
            answered = _answer_stamp(board, qid, when, ask, True)
            if answered:
                found.append(
                    _event(
                        answered,
                        "answered",
                        title=ask,
                        text=ask,
                        seat="user",
                        target="status.md",
                    )
                )
    for question in status["questions"]:
        qid = str(question.get("id") or "")
        ask = question.get("title") or ""
        key = (qid, clean_text(ask))
        if not qid or key in asked_seen:
            continue
        asked_seen.add(key)
        when = asked_since(directory, qid, ask, lines) or status["updated"]
        if not when:
            continue
        found.append(_event(when, "asked", title=ask, text=ask, target="status.md"))
        recorded = question_recorded(directory, qid, ask, lines)
        answered = _answer_stamp(board, qid, when, ask, recorded)
        if answered:
            found.append(
                _event(
                    answered,
                    "answered",
                    title=ask,
                    text=ask,
                    seat="user",
                    target="status.md",
                )
            )

    for key, rows in dispatched.items():
        title = tasks.get(key, {}).get("title") or key
        target = f"tasks/{key}.md"
        for when, seat in rows:
            if when:
                found.append(
                    _event(
                        when,
                        "dispatched",
                        task=key,
                        title=title,
                        seat=seat,
                        text=title,
                        target=target,
                    )
                )
    result_for = {}
    for rec in results.values():
        key = rec.get("task") or ""
        if key and key not in result_for:
            result_for[key] = rec
    for key, rows in returned.items():
        title = tasks.get(key, {}).get("title") or key
        rec = result_for.get(key) or {}
        target = rec.get("path") or f"tasks/{key}.md"
        outcome = rec.get("outcome") or ""
        seat = rec.get("author") or ""
        for when, approx in rows:
            if when:
                found.append(
                    _event(
                        when,
                        "returned",
                        task=key,
                        title=title,
                        seat=seat,
                        outcome=outcome,
                        text=title,
                        approx=approx,
                        target=target,
                    )
                )
    for key, when in closed_by_file.items():
        title = tasks.get(key, {}).get("title") or key
        rec = result_for.get(key) or {}
        found.append(
            _event(
                when,
                "returned",
                task=key,
                title=title,
                seat=rec.get("author") or "",
                outcome=rec.get("outcome") or "",
                text=title,
                approx=True,
                target=rec.get("path") or f"tasks/{key}.md",
            )
        )

    try:
        events = read_journal(directory)
    except (FoilError, OSError):
        events = []
    for event in events:
        when = _stamp(event.get("time"))
        if not when:
            continue
        kind = event.get("event")
        if kind == "decision":
            found.append(
                _event(
                    when,
                    "decided",
                    text=str(event.get("text") or ""),
                    seat=str(event.get("by") or ""),
                )
            )
        elif kind in {"pause", "renew", "kill"}:
            found.append(
                _event(
                    when,
                    "seat",
                    seat=str(event.get("seat") or ""),
                    text=kind,
                )
            )

    mark = merged_mark(directory)
    if mark is not None:
        found.append(
            _event(
                mark["at"],
                "merged",
                text=mark.get("into") or "",
                target=mark.get("branch") or "",
            )
        )

    found.sort(key=lambda item: (item["time"], item["kind"], item["task"]), reverse=True)
    return found


def _answer_stamp(
    board: Path,
    question_id: str,
    since: str | None,
    ask: str,
    recorded: bool,
) -> str:
    return quoted_stamp(board, question_id, since, ask, recorded=recorded)


def collect(*, at: datetime | None = None) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    with _reading():
        for key, root in projects():
            folder = foil_root(root)
            for fleet in fleet_ids(root):
                directory = folder / "fleets" / fleet
                record = goal(root, fleet, key, at=at, directory=directory)
                if record.pop("_empty", False):
                    continue
                found.append(record)
    found.sort(key=_sort_key)
    return found


def _sort_key(record: dict[str, Any]) -> tuple:
    state = record.get("state") or "unclear"
    group = STATE_ORDER.get(state, 9)
    since = record.get("since") or ""
    last = (record.get("last") or {}).get("time") or ""
    check = ""
    wait = record.get("wait")
    if isinstance(wait, dict):
        check = wait.get("check_at") or ""
    reason = record.get("reason") or ""
    if state in {"needs_you", "stalled"}:
        primary = since
        extra = 0 if reason == "question" else 1
        return (group, extra, primary, record.get("project") or "", record.get("fleet") or "")
    if state == "moving":
        return (group, 0, _invert(last), record.get("project") or "", record.get("fleet") or "")
    if state == "waiting":
        return (group, 0, check or "9999", record.get("project") or "", record.get("fleet") or "")
    if state == "finished":
        return (group, 0, _invert(since), record.get("project") or "", record.get("fleet") or "")
    return (group, 0, since, record.get("project") or "", record.get("fleet") or "")


def _invert(stamp: str) -> str:
    if not stamp:
        return ""
    return "".join(chr(255 - ord(char)) for char in stamp)


def _news(
    when: str,
    project: str,
    fleet: str,
    title: str,
    kind: str,
    text: str,
) -> dict[str, str]:
    return {
        "time": when,
        "project": project,
        "fleet": fleet,
        "title": title,
        "kind": kind,
        "text": text,
    }


def changes(records: list[dict[str, Any]], since: str) -> list[dict[str, Any]]:
    """News since ``since``, newest first. Used by the Bridge in the next PR."""

    items: list[dict[str, Any]] = []
    with _reading():
        roots = dict(projects())
        folder_of = {key: foil_root(root) for key, root in roots.items()}
        for record in records:
            project = record.get("project") or ""
            fleet = record.get("fleet") or ""
            title = record.get("title") or fleet
            if record.get("state") == "finished":
                when = record.get("since") or ""
                if when >= since:
                    items.append(_news(when, project, fleet, title, "finished", title))
            for question in record.get("questions") or []:
                asked = question.get("asked") or ""
                if asked >= since:
                    items.append(
                        _news(asked, project, fleet, title, "asked", question.get("ask") or "")
                    )
            if record.get("reason") == "blocked":
                last = record.get("last") or {}
                when = last.get("time") or record.get("since") or ""
                if when >= since:
                    items.append(_news(when, project, fleet, title, "blocked", title))
            folder = folder_of.get(project)
            if folder is None:
                continue
            try:
                directory = folder / "fleets" / fleet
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
                    items.append(_news(stamp, project, fleet, title, "returned", text))
                for event in read_journal(directory):
                    when = _stamp(event.get("time"))
                    if not when or when < since:
                        continue
                    kind = event.get("event")
                    if kind == "decision":
                        items.append(
                            _news(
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
                            _news(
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
                        _news(mark["at"], project, fleet, title, "merged", mark.get("into") or "")
                    )
            except (FoilError, OSError):
                continue
    items.sort(key=lambda item: item["time"], reverse=True)
    return items[:30]


def public_record(record: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in record.items() if not key.startswith("_")}


def reason_words(reason: str) -> str:
    return REASON_EN.get(reason, reason)
