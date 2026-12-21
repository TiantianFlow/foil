"""Lifecycle records for a completion, failure, decision, or fleet-done (F46).

The record is written before any send. A fleet with no valid target keeps
``attempted`` false and opens no connection. One command other than
``foil seat leave`` posts at most one record.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import http.client
import json
import os
import re
import secrets
import time
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from foil.errors import FoilError
from foil.flow import completion_blockers
from foil.front import parse_front
from foil.journal import TEXT_LIMIT, check_line
from foil.store import exclusive_lock, private_dir, scan, write_bytes

WAIT = 5
READ_LIMIT = 1024
STATUS_CAP = 1024 * 1024
KEYS = ("event_id", "fleet_id", "task_id", "event_type", "time", "summary", "status")
DEFAULT_HEADER = "Foil-Signature"
SECRET_NAME = "lifecycle.secret"
_TIME = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
_ID = re.compile(r"^[0-9a-f]{32}$")
_HEADER = re.compile(r"^[!#$%&'*+\-.^_`|~0-9A-Za-z]+$")
_RECORD = ("schema", "payload", "accepted", "attempted", "error")
_SIGN: ContextVar[tuple[str, bytes] | None] = ContextVar("foil_lifecycle_sign", default=None)


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def event_id(fleet: str, event_type: str, binding: str) -> str:
    """First 32 hex characters of SHA-256 over fleet, type, and the binding key."""

    text = "\x1f".join((fleet, event_type, binding))
    return hashlib.sha256(text.encode()).hexdigest()[:32]


def _directory(fleet: Path) -> Path:
    return fleet / "run" / "lifecycle"


def _done_key(updated: object) -> str:
    if isinstance(updated, str) and _TIME.fullmatch(updated):
        return updated
    return "done"


def _summary(text: str, event_type: str) -> str:
    try:
        if len(text) > TEXT_LIMIT:
            raise FoilError("foil: summary is too long")
        return check_line(text, "summary")
    except FoilError:
        return event_type


def _task_id(relative: str) -> str:
    under = relative[len("results/") :] if relative.startswith("results/") else relative
    if under.endswith(".md"):
        return under[:-3]
    return under


def _status(board: Path) -> tuple[str, str]:
    """``state`` and a timestamp ``updated``, as ``foil inbox`` reads them."""

    path = board / "status.md"
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > STATUS_CAP:
            return "", ""
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return "", ""
    front = parse_front(text)
    if front.raw is not None or not isinstance(front.fields, dict):
        return "", ""
    state = front.fields.get("state")
    updated = front.fields.get("updated")
    state = state if isinstance(state, str) else ""
    updated = updated if isinstance(updated, str) and _TIME.fullmatch(updated) else ""
    return state, updated


def _result_files(board: Path) -> list[tuple[str, float]]:
    root = board / "results"
    if root.is_symlink() or not root.is_dir():
        return []
    found: list[tuple[str, float]] = []
    for directory, dirnames, filenames in os.walk(root, followlinks=False):
        parent = Path(directory)
        dirnames[:] = [name for name in dirnames if not (parent / name).is_symlink()]
        for name in filenames:
            path = parent / name
            if path.is_symlink() or not path.is_file():
                continue
            try:
                modified = path.stat().st_mtime
            except OSError:
                continue
            found.append((path.relative_to(board).as_posix(), modified))
    return found


def _valid_url(url: str) -> bool:
    if not url or any(char.isspace() for char in url):
        return False
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        return False
    return parts.username is None and parts.password is None and "@" not in parts.netloc


def _target_path(fleet: Path) -> Path:
    return fleet / "run" / "lifecycle.json"


def _secret_path(fleet: Path) -> Path:
    return fleet / "run" / SECRET_NAME


def configured_target(fleet: Path) -> dict[str, str] | None:
    """The configured URL, plus ``header`` when that key is stored.

    A file with no valid URL, an extra key, or a header that is not one
    field name is not a target. The signature value is not in the file.
    """

    path = _target_path(fleet)
    try:
        if path.is_symlink() or not path.is_file():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("url"), str):
        return None
    if not set(data) <= {"url", "header"}:
        return None
    url = data["url"]
    if not _valid_url(url):
        return None
    try:
        scan(url)
    except FoilError:
        return None
    target = {"url": url}
    if "header" not in data:
        return target
    header = data["header"]
    if not isinstance(header, str) or not _HEADER.fullmatch(header):
        return None
    try:
        scan(header)
    except FoilError:
        return None
    target["header"] = header
    return target


def target_url(fleet: Path) -> str | None:
    """The one configured URL, or None when the fleet has no target."""

    target = configured_target(fleet)
    return None if target is None else target["url"]


def header_name(target: dict[str, str]) -> str:
    """The header a signed POST uses. Absent means the documented default."""

    return target.get("header") or DEFAULT_HEADER


def signing_secret(fleet: Path) -> bytes | None:
    """The secret bytes, or None when signing is off."""

    path = _secret_path(fleet)
    if path.is_symlink() or not path.is_file():
        return None
    try:
        return path.read_bytes()
    except OSError:
        return None


def set_target(fleet: Path, url: str, header: str | None) -> None:
    """Write ``lifecycle.json``. A refused header or URL leaves the file as it was."""

    if not _valid_url(url):
        raise FoilError("foil: invalid target URL")
    scan(url)
    body: dict[str, str] = {"url": url}
    if header is not None:
        if not _HEADER.fullmatch(header):
            raise FoilError("foil: invalid header name")
        scan(header)
        body["header"] = header
    path = _target_path(fleet)
    if path.is_symlink():
        raise FoilError("foil: refusing symlink")
    private_dir(path.parent)
    _write_json(path, body)


def clear_target(fleet: Path) -> None:
    """Remove the target file. The next send is the no-target path."""

    path = _target_path(fleet)
    if path.is_symlink() or path.is_file():
        path.unlink()
        return
    if path.exists():
        raise FoilError("foil: target cannot be cleared")


def secret_path(fleet: Path) -> Path:
    """Create the secret file when it is absent. A second call keeps the bytes."""

    path = _secret_path(fleet)
    if path.is_symlink():
        raise FoilError("foil: refusing symlink")
    if path.is_file():
        return path
    if path.exists():
        raise FoilError("foil: refusing symlink")
    private_dir(path.parent)
    write_bytes(path, secrets.token_bytes(32))
    return path


def _sign_material(fleet: Path) -> tuple[str, bytes] | None:
    secret = signing_secret(fleet)
    target = configured_target(fleet)
    if secret is None or target is None:
        return None
    return header_name(target), secret


def _write_json(path: Path, body: dict[str, Any]) -> None:
    encoded = (json.dumps(body, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
    write_bytes(path, encoded)


def _store(path: Path, record: dict[str, Any]) -> None:
    _write_json(path, {key: record[key] for key in _RECORD})


def _load(path: Path) -> dict[str, Any] | None:
    if path.is_symlink() or not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("payload"), dict):
        return None
    payload = data["payload"]
    if set(payload) != set(KEYS) or any(not isinstance(payload[key], str) for key in KEYS):
        return None
    data["_path"] = path
    return data


def _records(directory: Path) -> list[dict[str, Any]]:
    if directory.is_symlink() or not directory.is_dir():
        return []
    found = []
    for path in directory.iterdir():
        if path.name == "baseline.json" or not _ID.fullmatch(path.stem):
            continue
        record = _load(path)
        if record is not None:
            found.append(record)
    return found


def _read_baseline(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return {"results": [], "state": "", "updated": ""}
    if not isinstance(data, dict):
        return {"results": [], "state": "", "updated": ""}
    results = data.get("results")
    paths = [item for item in results if isinstance(item, str)] if isinstance(results, list) else []
    state = data.get("state") if isinstance(data.get("state"), str) else ""
    updated = data.get("updated") if isinstance(data.get("updated"), str) else ""
    return {"results": paths, "state": state, "updated": updated}


def _ensure_baseline(fleet: Path, board: Path, since: float | None) -> dict[str, Any]:
    path = _directory(fleet) / "baseline.json"
    if path.is_symlink():
        raise FoilError("foil: refusing symlink")
    if path.is_file():
        return _read_baseline(path)
    state, updated = _status(board)
    if completion_blockers(board, fleet):
        # A goal that says done but is not done has not reported done yet.
        state = ""
    results = [
        relative
        for relative, modified in _result_files(board)
        if since is None or modified < since
    ]
    record = {"schema": 1, "results": sorted(results), "state": state, "updated": updated}
    _write_json(path, record)
    return record


def _write_new(
    directory: Path,
    fleet_name: str,
    event_type: str,
    binding: str,
    task_id: str,
    summary: str,
    status: str,
) -> str | None:
    identifier = event_id(fleet_name, event_type, binding)
    path = directory / f"{identifier}.json"
    if path.is_symlink() or path.exists():
        return None
    payload = {
        "event_id": identifier,
        "fleet_id": fleet_name,
        "task_id": task_id,
        "event_type": event_type,
        "time": _now(),
        "summary": _summary(summary, event_type),
        "status": status,
    }
    scan(payload)
    _store(
        path,
        {
            "schema": 1,
            "payload": payload,
            "accepted": False,
            "attempted": False,
            "error": "",
        },
    )
    return identifier


def _write_records(
    fleet: Path,
    *,
    completions: bool,
    failure: tuple[str, int, str] | None,
    decision: tuple[str, str, str] | None,
    fleet_done: bool,
    since: float | None,
) -> set[str]:
    board = fleet / "board"
    baseline = _ensure_baseline(fleet, board, since)
    directory = _directory(fleet)
    fresh: set[str] = set()
    if failure is not None:
        seat, code, when = failure
        written = _write_new(
            directory,
            fleet.name,
            "failure",
            "\x1f".join((seat, when)),
            "",
            f"{seat} paused (exit {code})",
            "status.md",
        )
        if written:
            fresh.add(written)
    if decision is not None:
        when, text, why = decision
        written = _write_new(
            directory,
            fleet.name,
            "decision",
            "\x1f".join((when, text, why)),
            "",
            text,
            "status.md#decisions",
        )
        if written:
            fresh.add(written)
    if completions:
        present = set(baseline["results"])
        for relative, _modified in _result_files(board):
            if relative in present:
                continue
            written = _write_new(
                directory,
                fleet.name,
                "completion",
                relative,
                _task_id(relative),
                relative,
                "status.md",
            )
            if written:
                fresh.add(written)
    if fleet_done:
        state, updated = _status(board)
        key = _done_key(updated)
        suppressed = (
            baseline.get("state") == "done" and _done_key(baseline.get("updated")) == key
        )
        if state == "done" and not suppressed and not completion_blockers(board, fleet):
            written = _write_new(
                directory, fleet.name, "fleet-done", key, "goal", "done", "status.md"
            )
            if written:
                fresh.add(written)
    return fresh


def _by_time(record: dict[str, Any]) -> tuple[str, str]:
    payload = record["payload"]
    return (payload["time"], payload["event_id"])


def _pick(records: list[dict[str, Any]], fresh: set[str]) -> dict[str, Any] | None:
    """The record this sender posts: the one just written, otherwise the oldest.

    A fleet-done record is chosen before a completion.
    """

    pending = [record for record in records if record.get("attempted") is False]
    if not pending:
        return None
    written = [record for record in pending if record["payload"]["event_id"] in fresh]
    if written:
        def rank(record: dict[str, Any]) -> tuple[int, str, str]:
            kind = record["payload"]["event_type"]
            group = 0 if kind == "fleet-done" else 2 if kind == "completion" else 1
            return (group, *_by_time(record))

        return min(written, key=rank)
    oldest = min(pending, key=_by_time)
    if oldest["payload"]["event_type"] == "completion":
        dones = [record for record in pending if record["payload"]["event_type"] == "fleet-done"]
        if dones:
            return min(dones, key=_by_time)
    return oldest


def _signature(secret: bytes, body: bytes) -> str:
    """``t=<unix seconds>,v1=<64 lowercase hex>`` over those seconds, a dot, and the body."""

    stamp = str(int(time.time()))
    mac = hmac.new(secret, stamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    return f"t={stamp},v1={mac}"


def _deliver(url: str, payload: dict[str, str]) -> tuple[bool, str]:
    """POST the payload. Redirects are not followed. The body is not kept.

    A secret adds one signature header. No secret leaves the F46 POST unchanged.
    """

    parts = urlsplit(url)
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
    path = parts.path or "/"
    if parts.query:
        path = f"{path}?{parts.query}"
    headers = {"Content-Type": "application/json"}
    material = _SIGN.get()
    if material is not None:
        name, secret = material
        headers[name] = _signature(secret, body)
    connection_cls = (
        http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
    )
    connection = connection_cls(parts.hostname, parts.port, timeout=WAIT)
    try:
        connection.request("POST", path, body=body, headers=headers)
        response = connection.getresponse()
        status = response.status
        response.read(READ_LIMIT)
    except TimeoutError:
        return False, "timeout"
    except (OSError, http.client.HTTPException):
        return False, "refused"
    finally:
        connection.close()
    if 200 <= status <= 299:
        return True, ""
    return False, f"status {status}"


def _transmit(record: dict[str, Any], url: str) -> None:
    path: Path = record["_path"]
    record["attempted"] = True
    record["accepted"] = False
    record["error"] = ""
    _store(path, record)
    payload = {key: record["payload"][key] for key in KEYS}
    token = _SIGN.set(_sign_material(path.parent.parent.parent))
    try:
        accepted, error = _deliver(url, payload)
    finally:
        _SIGN.reset(token)
    record["accepted"] = accepted
    record["error"] = error
    _store(path, record)


def _sync(
    fleet: Path,
    *,
    completions: bool = False,
    failure: tuple[str, int, str] | None = None,
    decision: tuple[str, str, str] | None = None,
    fleet_done: bool = False,
    since: float | None = None,
    posts: int | None = 1,
) -> None:
    with exclusive_lock(fleet / "run" / "lifecycle.lock"):
        fresh = _write_records(
            fleet,
            completions=completions,
            failure=failure,
            decision=decision,
            fleet_done=fleet_done,
            since=since,
        )
        url = target_url(fleet)
        if url is None:
            return
        records = _records(_directory(fleet))
        if posts is None:
            chosen = [record for record in records if record.get("attempted") is False]
            chosen.sort(key=_by_time)
        else:
            one = _pick(records, fresh)
            chosen = [one] if one is not None else []
        for record in chosen:
            try:
                _transmit(record, url)
            except (FoilError, OSError, ValueError):
                record["attempted"] = True
                record["accepted"] = False
                if not record.get("error"):
                    record["error"] = "refused"
                with contextlib.suppress(FoilError, OSError):
                    _store(record["_path"], record)


def _quiet(fleet: Path, **kwargs: Any) -> None:
    try:
        _sync(fleet, **kwargs)
    except (FoilError, OSError, ValueError, TypeError):
        return


def runner_flush(fleet: Path, kind: str, **fields: Any) -> None:
    """One runner check: a turn's new results, a pause, or fleet-done between turns."""

    if kind == "turn":
        _quiet(fleet, completions=True, since=float(fields["started"]), posts=1)
    elif kind == "pause":
        _quiet(
            fleet,
            failure=(str(fields["seat"]), int(fields["code"]), str(fields["when"])),
            posts=1,
        )
    elif kind == "between":
        _quiet(fleet, fleet_done=True, posts=1)


def decide_flush(fleet: Path, when: str, text: str, why: str) -> None:
    _quiet(fleet, decision=(when, text, why), posts=1)


def leave_flush(fleet: Path) -> None:
    """Write a new completion or fleet-done, then post every unsent record."""

    _quiet(fleet, completions=True, fleet_done=True, posts=None)


def notice_flush(fleet: Path) -> None:
    _quiet(fleet, completions=True, fleet_done=True, posts=1)


def unaccepted(fleet: Path) -> list[dict[str, Any]]:
    """Records a person can still see. Reads only; ``foil inbox`` writes nothing."""

    try:
        records = _records(_directory(fleet))
    except OSError:
        return []
    visible = [record for record in records if record.get("accepted") is not True]
    visible.sort(key=_by_time)
    items = []
    for record in visible:
        payload = {key: record["payload"][key] for key in KEYS}
        items.append(
            {
                "event_id": payload["event_id"],
                "summary": payload["summary"][:200],
                "status": payload["status"],
                "time": payload["time"],
            }
        )
    return items
