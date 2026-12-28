"""Append-only record of status.md changes. Readers never write this file."""

from __future__ import annotations

import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from foil.errors import FoilError
from foil.front import parse_front
from foil.inbox import STATUS_CAP, _line, _questions, _stamp
from foil.store import (
    exclusive_lock,
    read_is_file,
    read_is_symlink,
    read_lstat,
    remembered_bytes,
    scan,
)

LIMIT = 64 * 1024
ASK_CAP = 200
QUESTION_CAP = 20
_TIME = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _paths(fleet: Path) -> tuple[Path, Path]:
    run = fleet / "run"
    return run / "status.log.1", run / "status.log"


def clean_text(value: object) -> str:
    if not isinstance(value, str):
        return ""
    text = _line(value)
    if not text:
        return ""
    if len(text) > 200:
        return text[:199] + "…"
    return text


def clean_check_at(value: object) -> str:
    return value if isinstance(value, str) and _TIME.fullmatch(value) else ""


def clean_result(value: object) -> str:
    return clean_text(value) if isinstance(value, str) else ""


def _safe(value: str) -> str:
    if not value:
        return ""
    try:
        scan(value)
    except FoilError:
        return ""
    return value


def snapshot(fleet: Path) -> dict[str, Any] | None:
    """The cleaned status line, or None when status.md is missing."""

    board = fleet / "board"
    path = board / "status.md"
    try:
        if board.is_symlink() or path.is_symlink() or not path.is_file():
            return None
        if path.stat().st_size > STATUS_CAP:
            disposition = "oversized"
            fields, raw = None, None
        else:
            text = path.read_text(encoding="utf-8")
            front = parse_front(text)
            fields, raw = front.fields, front.raw
            disposition = "refused" if raw is not None else "ok"
    except (OSError, UnicodeDecodeError):
        return {
            "updated": "",
            "file": "unreadable",
            "state": "",
            "title": "",
            "now": "",
            "next": "",
            "wait_on": "",
            "check_at": "",
            "result": "",
            "questions": [],
        }
    salvaged: dict[str, str] = {}
    if raw is not None:
        salvaged = salvage(raw)
        source: dict[str, Any] = salvaged
    else:
        source = fields or {}
    questions = []
    if raw is None:
        parsed = _questions(fields, raw) or []
        for item in parsed[:QUESTION_CAP]:
            ask = _safe(clean_text(item.get("title") or ""))
            questions.append({"id": str(item.get("id") or ""), "ask": ask[:ASK_CAP]})
    state = source.get("state") if isinstance(source.get("state"), str) else ""
    if state not in {"working", "blocked", "done"}:
        state = ""
    updated = _stamp(source.get("updated"))
    payload = {
        "updated": updated,
        "file": disposition,
        "state": state,
        "title": _safe(clean_text(source.get("title"))),
        "now": _safe(clean_text(source.get("now"))),
        "next": _safe(clean_text(source.get("next"))),
        "wait_on": _safe(clean_text(source.get("wait_on"))),
        "check_at": clean_check_at(source.get("check_at")),
        "result": _safe(clean_result(source.get("result"))),
        "questions": questions,
    }
    if isinstance(source.get("title"), (list, dict)):
        payload["title"] = ""
    return payload


_SALVAGE = ("state", "updated", "title", "now", "next", "wait_on", "check_at", "result")


def salvage(raw: str) -> dict[str, str]:
    """Top-level scalars from a refused block. Questions are never salvaged."""

    found: dict[str, str] = {}
    lines = raw.split("\n")
    if lines and lines[0] == "---":
        lines = lines[1:]
    if lines and lines[-1] == "---":
        lines = lines[:-1]
    for line in lines:
        if not line or line[0] in " \t" or ":" not in line:
            continue
        name, _, rest = line.partition(":")
        if name not in _SALVAGE or name in found:
            continue
        value = rest.strip()
        if value[:1] in {"|", ">", "[", "{"}:
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        found[name] = value
    return found


def _read_lines(path: Path) -> list[dict[str, Any]]:
    try:
        if read_is_symlink(path) or read_is_symlink(path.parent):
            raise FoilError("foil: refusing symlink")
        if not read_is_file(path):
            return []
        if read_lstat(path).st_size > LIMIT:
            raise FoilError("foil: status log cannot be read")
        raw_lines = remembered_bytes(path).splitlines()
    except OSError as exc:
        raise FoilError("foil: refusing symlink") from exc
    found: list[dict[str, Any]] = []
    for raw in raw_lines:
        if not raw:
            continue
        try:
            item = json.loads(raw)
        except (ValueError, UnicodeDecodeError):
            continue
        if isinstance(item, dict) and isinstance(item.get("time"), str):
            found.append(item)
    return found


def read_lines(fleet: Path) -> list[dict[str, Any]]:
    previous, active = _paths(fleet)
    try:
        return _read_lines(previous) + _read_lines(active)
    except (FoilError, OSError):
        return []


def _comparable(item: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in item.items() if key != "time"}


def _append(fleet: Path, payload: bytes) -> None:
    previous, active = _paths(fleet)
    if previous.is_symlink() or active.is_symlink() or active.parent.is_symlink():
        raise FoilError("foil: refusing symlink")
    active.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    size = active.stat().st_size if active.is_file() else 0
    if size and size + len(payload) > LIMIT:
        os.replace(active, previous)
    descriptor = os.open(active, os.O_CREAT | os.O_WRONLY | os.O_APPEND, 0o600)
    try:
        os.fchmod(descriptor, 0o600)
        os.write(descriptor, payload)
    finally:
        os.close(descriptor)


def record(fleet: Path) -> None:
    """Append one line when status.md changed. A missing file writes nothing."""

    current = snapshot(fleet)
    if current is None:
        return
    lock = fleet / "run" / "status.lock"
    with exclusive_lock(lock):
        previous = read_lines(fleet)
        if previous and _comparable(previous[-1]) == current:
            return
        line = {"time": _now(), **current}
        payload = (json.dumps(line, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
        _append(fleet, payload)


def _logged_ask(
    lines: list[dict[str, Any]], question_id: str, ask: str
) -> dict[str, Any] | None:
    wanted = clean_text(ask)
    for item in lines:
        questions = item.get("questions")
        if not isinstance(questions, list):
            continue
        for question in questions:
            if not isinstance(question, dict):
                continue
            if question.get("id") != question_id:
                continue
            if clean_text(str(question.get("ask") or "")) != wanted:
                continue
            return item
    return None


def question_recorded(
    fleet: Path, question_id: str, ask: str, lines: list[dict[str, Any]] | None = None
) -> bool:
    """True when the log already has this id and ask, or when there is no log."""

    lines = read_lines(fleet) if lines is None else lines
    if not lines:
        return True
    return _logged_ask(lines, question_id, ask) is not None


def asked_since(
    fleet: Path, question_id: str, ask: str, lines: list[dict[str, Any]] | None = None
) -> str | None:
    """The earlier of time and updated on the first line with this id and ask."""

    lines = read_lines(fleet) if lines is None else lines
    item = _logged_ask(lines, question_id, ask)
    if item is not None:
        stamps = [
            stamp
            for stamp in (_stamp(item.get("time")), _stamp(item.get("updated")))
            if stamp
        ]
        return min(stamps) if stamps else None
    if not lines:
        return None
    # The question is on the board and not yet in the log. The asked time
    # cannot be later than the last recorded line: a later status.md write
    # must not hide an answer that already arrived.
    last = lines[-1]
    return _stamp(last.get("time")) or _stamp(last.get("updated")) or None


def first_seen(
    fleet: Path, key: str, value: str, lines: list[dict[str, Any]] | None = None
) -> str:
    """When ``key`` last took ``value`` and kept it, walking back from the newest line."""

    lines = read_lines(fleet) if lines is None else lines
    found = ""
    for item in reversed(lines):
        current = item.get(key)
        text = current if isinstance(current, str) else ""
        if text != value:
            break
        stamp = _stamp(item.get("time")) or _stamp(item.get("updated"))
        if stamp:
            found = stamp
    return found
