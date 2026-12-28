"""A launched seat's runner: its turns, one at a time, from a plan (F43)."""

from __future__ import annotations

import contextlib
import json
import os
import re
import signal
import stat
import subprocess
import sys
import threading
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from foil.board import items_for, send_stamp, write_mail_at
from foil.board_ops import body_for_inline, front_fields
from foil.delivery import append, fleet_paused, list_pointers, pending_pointers
from foil.delivery import skipped as log_skipped
from foil.errors import FoilError
from foil.events import runner_flush
from foil.journal import note, sent
from foil.store import MAX_BYTES, SAFE_ID, SCHEMA_VERSION, exclusive_lock, read_json, write_json

MAX_PLAN_BYTES = 256 * 1024
POLL = 1.0
COALESCE = 1.0
INLINE = 600
LISTED = 50
INLINE_TOTAL = 16 * 1024
CANNOT_RUN = 127
FIRST_INLINE = 64 * 1024
# One argv word may not pass 128 KiB, so a larger instruction file is named, not inlined.
SYSTEM_INLINE = 100 * 1024
LEFTOVER_GRACE = 2.0
RESTARTED = "You were restarted. Check before you repeat a merge, push, post or send."
# One session resends its whole history each turn. 25 is where that cost is
# worth a handoff, short of the 200-turn sessions the issue estimates.
TURN_LIMIT = 25
# A model that fails this many turns in a row is skipped for the retry (F48).
# One failure is often a dropped connection; two in a row is the model.
FALLBACK_AFTER = 2
# How long a seat stays on a fallback before its own model is tried again. A
# spent plan or an upstream outage usually lasts longer than a few turns, so a
# return on every turn would cost a failed turn each time.
FALLBACK_HOLD = 30 * 60
_ENVIRONMENT_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,127}")
_FIELDS = {
    "start",
    "turn",
    "model",
    "fallback",
    "session_key",
    "session_id",
    "cwd",
    "env",
    "env_forward",
    "instruction",
    "system",
    "board",
    "seat",
    "reader",
    "worker",
    "turn_timeout",
    "retry",
    "first",
    "restarted",
}


class RunnerError(ValueError):
    """A runner plan is malformed or unsafe."""


def _argv(value: Any) -> bool:
    return (
        isinstance(value, list)
        and bool(value)
        and all(isinstance(item, str) and item and "\x00" not in item for item in value)
        and "{prompt}" in value
    )


def load_plan(path: Path) -> dict[str, Any]:
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        raise RunnerError("runner plan must be a regular non-symlink file")
    if info.st_size > MAX_PLAN_BYTES:
        raise RunnerError("runner plan exceeds size limit")
    plan = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(plan, dict) or set(plan) != _FIELDS:
        raise RunnerError("runner plan has invalid fields; run foil seat kill and spawn again")
    environment = plan["env"]
    if (
        not _argv(plan["start"])
        or not _argv(plan["turn"])
        or not isinstance(plan["model"], str)
        or not isinstance(plan["fallback"], list)
        or not all(
            isinstance(item, dict)
            and set(item) == {"model", "start", "turn"}
            and isinstance(item["model"], str)
            and _argv(item["start"])
            and _argv(item["turn"])
            for item in plan["fallback"]
        )
        or not all(isinstance(plan[key], str) for key in ("session_key", "session_id"))
        or not all(
            isinstance(plan[key], str) and Path(plan[key]).is_absolute()
            for key in ("cwd", "instruction", "board")
        )
        or not all(SAFE_ID.fullmatch(str(plan[key])) for key in ("seat", "reader"))
        or plan["first"] not in {"start", "turn"}
        or type(plan["turn_timeout"]) is not int
        or plan["turn_timeout"] < 1
        or not isinstance(plan["retry"], list)
        or not all(type(wait) in (int, float) and wait >= 0 for wait in plan["retry"])
        or not isinstance(plan["worker"], bool)
        or not isinstance(plan["system"], bool)
        or not isinstance(plan["restarted"], bool)
        or not isinstance(environment, dict)
        or not all(
            isinstance(key, str) and isinstance(value, str) and "\x00" not in key + value
            for key, value in environment.items()
        )
        or not isinstance(plan["env_forward"], list)
        or not all(
            isinstance(name, str) and _ENVIRONMENT_NAME.fullmatch(name)
            for name in plan["env_forward"]
        )
    ):
        raise RunnerError("runner plan is invalid")
    return plan


def record_path(board: Path, seat: str, suffix: str = ".json") -> Path:
    return board.parent / "run" / "turns" / f"{seat}{suffix}"


def empty_record() -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "session_id": "",
        "delivered": [],
        "inflight": [],
        "turn_started": None,
        "last_exit": None,
        "failures": 0,
        "started": False,
        "paused": False,
        "pgid": 0,
        "sessions": [],
        # The latest send time prune has covered. Mail at or before it is delivered.
        "delivered_through": "",
        # Turns since the last launch or renew, and whether the lead was mailed.
        "turns": 0,
        "turns_reminded": False,
        "lesson_rev": 0,
        "lesson_told": 0,
        "lesson_token": "",
        # The fallback model the seat runs on now, or "" on its own model (F48).
        "fallback": "",
    }


def load_record(board: Path, seat: str) -> dict[str, Any]:
    """The runner's record. A missing or unreadable one is empty (F8).

    A symlink at ``run`` or ``turns`` is not followed.
    """

    record = empty_record()
    path = record_path(board, seat)
    try:
        if path.parent.is_symlink() or path.parent.parent.is_symlink():
            return record
        stored = read_json(path)
    except (FoilError, OSError):
        return record
    for key, default in record.items():
        value = stored.get(key, default)
        if key in ("delivered", "inflight"):
            value = value if isinstance(value, list) else []
            value = [item for item in value if isinstance(item, str)]
        elif key == "delivered_through":
            value = value if isinstance(value, str) else ""
        elif key == "sessions":
            value = _sessions(value)
        elif key in ("lesson_rev", "lesson_told"):
            value = value if type(value) is int and value >= 0 else 0
        elif key == "lesson_token":
            value = value if isinstance(value, str) and re.fullmatch(r"[0-9a-f]{16}", value) else ""
        elif key == "turn_started":
            value = value if isinstance(value, int | float) else None
        elif key == "last_exit":
            value = value if type(value) is int else None
        elif key == "turns":
            value = value if type(value) is int and value >= 0 else 0
        elif type(value) is not type(default):
            value = default
        record[key] = value
    return record


def _sessions(value: Any) -> list[dict[str, str]]:
    """Session rows already stored. A record written without the list loads empty."""

    if not isinstance(value, list):
        return []
    kept: list[dict[str, str]] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        session_id = item.get("id")
        harness = item.get("harness")
        model = item.get("model")
        started = item.get("started")
        if not all(isinstance(part, str) for part in (session_id, harness, model, started)):
            continue
        if not SAFE_ID.fullmatch(session_id):
            continue
        kept.append(
            {"id": session_id, "harness": harness, "model": model, "started": started}
        )
    return kept


def remember_session(
    record: dict[str, Any],
    *,
    session_id: str,
    harness: str,
    model: str,
    started: str | None = None,
) -> None:
    """Append one session id. The same id is not stored twice."""

    if not session_id or not SAFE_ID.fullmatch(session_id):
        return
    sessions = record.setdefault("sessions", [])
    if any(isinstance(item, dict) and item.get("id") == session_id for item in sessions):
        return
    when = started or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    sessions.append(
        {"id": session_id, "harness": harness, "model": model, "started": when}
    )


def swap_session_model(record: dict[str, Any], session: str, model: str) -> None:
    """Set the model on that session's row. A seat model swap keeps the session (F47)."""

    for item in record.get("sessions") or []:
        if isinstance(item, dict) and session and item.get("id") == session:
            item["model"] = model


def _merged_sessions(*records: dict[str, Any]) -> list[dict[str, str]]:
    """Session rows from each record, first occurrence of an id kept."""

    merged: list[dict[str, str]] = []
    seen: set[str] = set()
    for record in records:
        for item in record.get("sessions") or []:
            if not isinstance(item, dict):
                continue
            session_id = item.get("id")
            if not isinstance(session_id, str) or session_id in seen:
                continue
            seen.add(session_id)
            merged.append(item)
    return merged


def _send_stamp(relative: str) -> str:
    """The send time `board.send_stamp` parses, so prune and the wake share it."""

    return send_stamp(relative)


def already_delivered(record: dict[str, Any]) -> set[str]:
    """Paths the next wake and ``mail list --new`` both treat as delivered.

    The delivered and in-flight paths, plus every board path whose send time is
    at or before ``delivered_through``. The watermark is one stamp, so the set
    stands in for the paths prune dropped without storing each one.
    """

    known = {item for item in record.get("delivered") or [] if isinstance(item, str)}
    known |= {item for item in record.get("inflight") or [] if isinstance(item, str)}
    covered = str(record.get("delivered_through") or "")
    if covered:
        known.add(f"delivered-through:{covered}")
    return known


def covered_by_watermark(relative: str, record: dict[str, Any]) -> bool:
    """True when prune has dropped a path sent at or after this path's send time."""

    covered = str(record.get("delivered_through") or "")
    stamp = _send_stamp(relative)
    return bool(covered and stamp and stamp <= covered)


def prune_delivered(board: Path, record: dict[str, Any]) -> None:
    """Drop gone delivered paths, then the oldest if the record would exceed its size limit.

    A path this drops is covered by ``delivered_through``, the latest send time
    among the paths it dropped. Mail at or before that time counts as delivered.
    """

    gone: list[str] = []
    kept: list[str] = []
    for relative in record["delivered"]:
        path = board / relative
        try:
            present = not path.is_symlink() and path.is_file()
        except OSError:
            present = False
        if present:
            kept.append(relative)
        else:
            gone.append(relative)
    record["delivered"] = sorted(kept)
    covered = str(record.get("delivered_through") or "")
    for relative in gone:
        covered = max(covered, _send_stamp(relative))
    record["delivered_through"] = covered
    # Leave headroom for inflight and the other fields (N7's 1 MiB record cap).
    limit = MAX_BYTES - 64 * 1024
    while record["delivered"]:
        encoded = (
            json.dumps(record, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n"
        ).encode()
        if len(encoded) <= limit:
            return
        drop = max(1, len(record["delivered"]) // 8)
        for relative in record["delivered"][:drop]:
            covered = max(covered, _send_stamp(relative))
        record["delivered_through"] = covered
        record["delivered"] = record["delivered"][drop:]


# A writer that builds a fresh record owns these. Everything else on disk
# (the lessons token and counts, a pause, a running turn) is kept.
RENEW_FIELDS = frozenset(
    {
        "session_id",
        "delivered",
        "inflight",
        "started",
        "sessions",
        "delivered_through",
        "turns",
        "turns_reminded",
        # A renewed seat starts on its own model (F48).
        "fallback",
    }
)


def save_record(
    board: Path,
    seat: str,
    record: dict[str, Any],
    *,
    merge: frozenset[str] | None = None,
) -> None:
    """Write a runner record under the seat's lock.

    ``merge`` names the fields this caller owns. The rest are read again
    under the lock and kept, so a publish between this caller's earlier
    read and this write is not erased. None writes the record as given;
    the caller then already holds the lock and has merged what it must.
    """

    path = record_path(board, seat)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if merge is None:
        prune_delivered(board, record)
        write_json(path, record)
        return
    with exclusive_lock(path.with_suffix(".lock")):
        stored = load_record(board, seat)
        for key, value in stored.items():
            if key not in merge:
                record[key] = value
        if "lesson_rev" in merge:
            record["lesson_rev"] = max(int(record["lesson_rev"]), int(stored["lesson_rev"]))
        if "lesson_told" in merge:
            record["lesson_told"] = max(int(record["lesson_told"]), int(stored["lesson_told"]))
        if "lesson_token" in merge and stored["lesson_token"]:
            record["lesson_token"] = stored["lesson_token"]
        prune_delivered(board, record)
        write_json(path, record)


def mark_lessons(board: Path, seat: str) -> None:
    """Count one lesson change under the record lock.

    ``lesson_rev`` only moves forward. The runner's later save keeps the
    higher count, so it cannot write the flag away before the wake.
    """

    path = record_path(board, seat)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with exclusive_lock(path.with_suffix(".lock")):
        raise_lesson(board, seat)


def raise_lesson(board: Path, seat: str) -> None:
    """Bump ``lesson_rev``. The caller already holds the record lock."""

    record = load_record(board, seat)
    record["lesson_rev"] = int(record["lesson_rev"]) + 1
    save_record(board, seat, record)


LESSONS = "Accepted lessons changed. Read them in your instruction file."


def reminder(path: str) -> str:
    """The wake line for a seat whose harness has no system slot (F24)."""

    return (
        f"Your instructions are in {path}. "
        "Re-read it if your harness compacted this conversation."
    )


def wake_prompt(
    plan: dict[str, Any],
    items: list[dict[str, str]],
    *,
    restarted: bool,
    pointers: list[dict[str, str]] | None = None,
    turns: int = 0,
    lessons: bool = False,
) -> str:
    lines = [RESTARTED] if restarted else []
    if turns:
        lines.append(f"turn {turns} of this session")
    if lessons:
        lines.append(LESSONS)
    listed = items[:LISTED]
    if items:
        lines.append(f"New for {plan['seat']} ({len(items)}):")
        lines += [f"{item['time']} {item['from']} {item['path']}" for item in listed]
        if len(items) > len(listed):
            lines.append(
                f"...and {len(items) - len(listed)} more: run foil mail list, "
                "and foil board list --open --mine for posts."
            )
    else:
        lines.append(f"Nothing new for {plan['seat']}.")
    for item in pointers or []:
        lines.append(f"The human mailed {item['to']} directly: {item['time']} {item['path']}")
    inlined = set()
    budget = INLINE_TOTAL
    for item in listed:
        if not item["relative"].startswith("mail/"):
            continue
        limit = min(INLINE, budget)
        body = body_for_inline(Path(item["path"]), limit)
        if body is None:
            continue
        size = len(body.encode())
        budget -= size
        inlined.add(item["path"])
        lines += [f"--- {item['path']}", body.rstrip("\n")]
    unread = (
        "Read each item above that is not inlined: a path under board/mail/ with "
        "foil mail read, a path under board/room/ with foil board read."
        if len(inlined) < len(items)
        else ""
    )
    if unread:
        lines.append(unread)
    return "\n".join(lines) + "\n"


def first_prompt(plan: dict[str, Any]) -> str:
    if plan["system"]:
        return "Your role instructions are in your system instructions. Begin.\n"
    path = Path(plan["instruction"])
    try:
        if path.stat().st_size < FIRST_INLINE:
            return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        pass
    return f"Read {path} before anything else. It is your instruction file.\n"


def opening_prompt(
    plan: dict[str, Any],
    items: list[dict[str, str]],
    *,
    kind: str,
    restarted: bool,
    opening: str,
    pointers: list[dict[str, str]] | None = None,
    turns: int = 0,
    lessons: bool = False,
) -> str:
    """The prompt for one turn.

    A start inlines the role. A restart that continues a session does too.
    An ordinary wake is the new items.
    A session that has already started a turn names that count. A first start does not.
    A pending lesson adds its line on any of those prompts. Without a system slot, a
    wake ends with one line naming the instruction file.
    """

    if kind == "start" or restarted:
        prompt = first_prompt(plan)
        said = restarted and not (opening == "start" and kind == "start")
        # A first start names no turn count. A pending lesson still adds its line.
        if items or said or pointers or lessons:
            prompt += "\n" + wake_prompt(
                plan, items, restarted=said, pointers=pointers, turns=turns, lessons=lessons
            )
        return prompt
    prompt = wake_prompt(
        plan, items, restarted=False, pointers=pointers, turns=turns, lessons=lessons
    )
    return prompt if plan["system"] else prompt + reminder(plan["instruction"]) + "\n"


def _wrote(board: Path, seat: str, since: float) -> bool:
    """Whether the seat wrote mail, a room file, or a result since ``since``."""

    def fresh(path: Path) -> bool:
        try:
            return not path.is_symlink() and path.is_file() and path.stat().st_mtime >= since
        except OSError:
            return False

    for path in board.glob(f"mail/*/*-{seat}-*.md"):
        if fresh(path):
            return True
    for path in board.glob("room/*/*.md"):
        if fresh(path):
            fields = front_fields(path)
            if fields and fields.get("from") == seat:
                return True
    return any(fresh(path) for path in board.glob("results/**/*"))


class Runner:
    def __init__(self, plan_path: Path):
        self.plan_path = plan_path
        self.plan = load_plan(plan_path)
        self.board = Path(self.plan["board"])
        self.seat = self.plan["seat"]
        self.record = load_record(self.board, self.seat)
        self.environment = self._environment()
        self.child: subprocess.Popen | None = None
        self._lock = threading.Lock()
        # 0 is the plan's own model; N is fallback entry N - 1 (F48).
        self.active = 0
        self.on_model = 0
        # The fallback the seat held before it tried its own model again.
        self.held = 0
        self.since = 0.0
        self.probing = False
        # A restarted runner starts on its own model.
        self.record["fallback"] = ""

    def _environment(self) -> dict[str, str]:
        environment = dict(self.plan["env"])
        for name in self.plan["env_forward"]:
            value = os.environ.get(name)
            if value is not None and "\x00" not in value:
                environment[name] = value
        return environment

    def save(self) -> None:
        with self._lock:
            self._save_record()

    def _save_record(self) -> None:
        """Write the in-memory record without losing a newer lesson count.

        The caller holds ``self._lock`` when another thread can change the
        record. The disk lock is the one ``mark_lessons`` takes.
        """

        # The runner owns the turn. save_record keeps the newer lesson count
        # and a token a publish stored after this record was loaded.
        save_record(self.board, self.seat, self.record, merge=frozenset(empty_record()))

    def _pair(self) -> tuple[str, str]:
        """Harness and model for a session this runner creates."""

        sessions = self.record.get("sessions") or []
        if sessions and isinstance(sessions[-1], dict) and sessions[-1].get("harness"):
            return str(sessions[-1]["harness"]), str(sessions[-1].get("model") or "")
        try:
            stored = read_json(self.board.parent / "run" / "registry.json")
            seat = stored.get("seats", {}).get(self.seat, {})
        except (FoilError, OSError, AttributeError):
            return "", ""
        if not isinstance(seat, dict):
            return "", ""
        return str(seat.get("harness") or ""), str(seat.get("model") or "")

    def _remember_current(self) -> None:
        session = self.record["session_id"] or self.plan["session_id"]
        harness, model = self._pair()
        remember_session(self.record, session_id=session, harness=harness, model=model)

    def mail(self, to: str, text: str) -> bool:
        """Best-effort notice. A journal or mail failure leaves the turn loop running.

        Returns whether the mail file was written.
        """

        try:
            path = write_mail_at(self.board, to, text, "foil")
            sent(self.board.parent, self.board, "foil", to, path)
        except (FoilError, OSError):
            return False
        return True

    def stop(self, *_args: Any) -> None:
        """The window is closing: end the turn's process group, then exit."""

        if self.child is not None:
            self._end_group(self.child.pid)
        raise SystemExit(0)

    def _end_group(self, pgid: int) -> None:
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(pgid, sig)
            except OSError:
                return
            deadline = time.monotonic() + LEFTOVER_GRACE
            while time.monotonic() < deadline:
                try:
                    os.killpg(pgid, 0)
                except OSError:
                    return
                time.sleep(0.1)

    def turn(self, kind: str, prompt: str, on_child=None) -> int:
        """Run one turn. A signal is 128 plus its number, and -1 is a turn ended by turn_timeout."""

        session = self.record["session_id"] or self.plan["session_id"]
        values = {"{prompt}": prompt, "{session_id}": session}
        source = self.plan["fallback"][self.active - 1] if self.active else self.plan
        template = list(source[kind])
        fills = {
            name: fill()
            for name, fill in (
                ("{instruction_toml}", self._instruction_toml),
                ("{instruction_text}", self._instruction_text),
            )
            if any(name in token for token in template)
        }
        if fills:
            # One pass, so a placeholder written in the file's own text stays as written.
            pattern = re.compile("|".join(map(re.escape, fills)))
            template = [pattern.sub(lambda m: fills[m.group()], token) for token in template]
        argv = [values.get(token, token) for token in template]
        learn = bool(self.plan["session_key"]) and not session
        print(f"foil: turn started ({kind})", flush=True)
        note(self.board.parent, "turn_start", seat=self.seat, kind=kind)
        code = execute_turn(
            argv,
            cwd=self.plan["cwd"],
            env=self.environment,
            timeout=self.plan["turn_timeout"],
            learn=learn,
            relay=self._relay,
            on_child=on_child or self._child,
            end_group=self._end_group,
        )
        note(self.board.parent, "turn_end", seat=self.seat, exit=code)
        return code

    def _read(self) -> str:
        """The instruction file's text, or one line naming the file when it does not read."""

        try:
            return Path(self.plan["instruction"]).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return self._named()

    def _instruction_toml(self) -> str:
        """The instruction file's text as a TOML basic string, or one line naming the file."""

        quoted = json.dumps(self._read(), ensure_ascii=False).replace("\x7f", "\\u007f")
        if len(quoted.encode()) > SYSTEM_INLINE:
            quoted = json.dumps(self._named())
        return quoted

    def _instruction_text(self) -> str:
        """The instruction file's text as it is, or one line naming the file."""

        text = self._read()
        if "\x00" in text or len(text.encode()) > SYSTEM_INLINE:
            return self._named()
        return text

    def _named(self) -> str:
        return f"Read {self.plan['instruction']} before anything else. It is your instruction file."

    def _child(self, child: subprocess.Popen | None) -> None:
        self.child = child
        if child is None:
            self.record["pgid"] = 0
            return
        self.record["pgid"] = child.pid
        self.save()

    def _relay(self, child: subprocess.Popen) -> None:
        """Pass the output on as written; take the session id from its first line (F12)."""

        key = self.plan["session_key"]
        out = sys.stdout.buffer
        for raw in child.stdout:
            out.write(raw)
            out.flush()
            with contextlib.suppress(ValueError):
                line = json.loads(raw)
                value = line.get(key) if isinstance(line, dict) else None
                if not (isinstance(value, str) and SAFE_ID.fullmatch(value)):
                    continue
                with self._lock:
                    if self.record["session_id"]:
                        continue
                    self.record["session_id"] = value
                    self.record["started"] = True
                    harness, model = self._pair()
                    remember_session(
                        self.record, session_id=value, harness=harness, model=model
                    )
                    self._save_record()

    def _new(self) -> list[dict[str, str]]:
        return items_for(self.board, self.seat, already_delivered(self.record))

    def _renew(self) -> None:
        """A renew request: take its items as delivered, then start over on the new plan (F44)."""

        marker = record_path(self.board, self.seat, ".renew")
        if marker.is_symlink() or not marker.is_file():
            return
        try:
            present = json.loads(marker.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            present = []
        delivered = set(self.record["delivered"]) | set(self.record["inflight"])
        delivered |= {item for item in present if isinstance(item, str)}
        fresh = empty_record()
        fresh["sessions"] = _merged_sessions(self.record, load_record(self.board, self.seat))
        fresh["delivered"] = sorted(delivered)
        fresh["delivered_through"] = str(self.record.get("delivered_through") or "")
        fresh["session_id"] = ""
        fresh["started"] = False
        fresh["inflight"] = []
        # A renew starts the count again. empty_record leaves turns at 0.
        # Keep the token and the lesson counts a publish wrote.
        save_record(self.board, self.seat, fresh, merge=RENEW_FIELDS)
        added = [
            path
            for path in fresh["delivered"]
            if path not in self.record["delivered"]
        ]
        log_skipped(self.board.parent, self.seat, added)
        marker.unlink()
        pending = record_path(self.board, self.seat, ".fresh")
        if pending.is_file() and not pending.is_symlink():
            with contextlib.suppress(OSError):
                pending.unlink()
        os.execv(sys.executable, [sys.executable, "-P", "-m", "foil.runner", str(self.plan_path)])

    def _swap(self) -> None:
        """A model swap: read the rewritten plan, keep the session and the record (F47)."""

        marker = record_path(self.board, self.seat, ".model")
        if marker.is_symlink() or not marker.is_file():
            return
        # Take the marker before the plan, so a second swap's marker is not lost.
        try:
            model = marker.read_text(encoding="utf-8").strip()
            marker.unlink()
        except (OSError, UnicodeDecodeError):
            return
        try:
            plan = load_plan(self.plan_path)
        except (OSError, ValueError):
            return
        self.plan = plan
        self.environment = self._environment()
        self._own_model()
        with self._lock:
            session = self.record["session_id"] or self.plan["session_id"]
            swap_session_model(self.record, session, model)
            self._save_record()
        print(f"foil: model is now {model} on this session", flush=True)

    def _model(self) -> str:
        """The model this runner's next turn runs on."""

        source = self.plan["fallback"][self.active - 1] if self.active else self.plan
        return source["model"] or "the harness default"

    def _own_model(self) -> None:
        """Go back to the plan's own model, as a swap, a resume, or a renew does."""

        self.active = 0
        self.on_model = 0
        self.probing = False
        self.held = 0
        self.record["fallback"] = ""

    def _fall_back(self, code: int) -> bool:
        """Move a failing turn to the next model in the list, if any (F48)."""

        threshold = 1 if self.probing else FALLBACK_AFTER
        if self.on_model < threshold or self.active >= len(self.plan["fallback"]):
            return False
        failed = self._model()
        # A failed try of the own model goes back to the fallback that worked.
        self.active = self.held if self.probing and self.held else self.active + 1
        self.on_model = 0
        self.probing = False
        self.since = time.monotonic()
        print(
            f"foil: {failed} failed {threshold} turn{'s' if threshold > 1 else ''} in a row "
            f"(exit {code}); retrying on {self._model()}",
            flush=True,
        )
        model = self.plan["fallback"][self.active - 1]["model"]
        # A model-less entry runs the harness default; show that, not "".
        self.record["fallback"] = model or "default"
        note(self.board.parent, "fallback", seat=self.seat, model=model, exit=code)
        return True

    def _try_own(self) -> None:
        """Back to the plan's own model once a fallback has held long enough (F48)."""

        if not self.active or self.record["failures"]:
            return
        if time.monotonic() - self.since < FALLBACK_HOLD:
            return
        held = self.active
        self._own_model()
        self.held = held
        self.probing = True
        print(f"foil: trying {self._model()} again", flush=True)

    def _paused(self) -> bool:
        if not self.record["paused"]:
            return False
        marker = record_path(self.board, self.seat, ".resume")
        if marker.is_symlink() or not marker.exists():
            return True
        marker.unlink()
        self.record["paused"] = False
        self.record["failures"] = 0
        self._own_model()
        self.save()
        return False

    def _batch(self, items: list[dict[str, str]]) -> list[dict[str, str]]:
        """The in-flight items still on the board, then the new ones."""

        known = {item["relative"]: item for item in items_for(self.board, self.seat, set())}
        carried = [known[path] for path in self.record["inflight"] if path in known]
        fresh = [item for item in items if item["relative"] not in self.record["inflight"]]
        return carried + fresh

    def loop(self) -> None:
        first = self.plan["first"]
        restarted = self.plan["restarted"]
        while True:
            self._renew()
            self._swap()
            if self._paused():
                self._lifecycle("between")
                time.sleep(POLL)
                continue
            if fleet_paused(self.board.parent):
                self._lifecycle("between")
                time.sleep(POLL)
                continue
            items = self._new()
            stored = load_record(self.board, self.seat)
            self.record["lesson_rev"] = max(self.record["lesson_rev"], stored["lesson_rev"])
            pending_lessons = self.record["lesson_rev"] > self.record["lesson_told"]
            if first is None and not self.record["inflight"] and not items and not pending_lessons:
                self._lifecycle("between")
                time.sleep(POLL)
                continue
            if items and first is None and not self.record["failures"]:
                time.sleep(COALESCE)
                items = self._new()
            batch = self._batch(items)
            self._try_own()
            kind = first or "turn"
            if kind == "turn" and "{session_id}" in self.plan["turn"] and not (
                self.record["session_id"] or self.plan["session_id"]
            ):
                kind = "start"
            pointers = pending_pointers(self.board.parent) if self.seat == "lead" else []
            self.record["turns"] += 1
            lessons = self.record["lesson_rev"] > self.record["lesson_told"]
            prompt = opening_prompt(
                self.plan,
                batch,
                kind=kind,
                restarted=restarted,
                opening=first or "",
                pointers=pointers,
                turns=self.record["turns"],
                lessons=lessons,
            )
            if pointers:
                list_pointers(self.board.parent, [item["path"] for item in pointers])
            self.record["inflight"] = [item["relative"] for item in batch]
            self._remember_current()
            started = time.time()
            self.record["turn_started"] = started
            # The revision stays untold until the turn process exists. A
            # delivery-log failure before that still wakes the next start.
            self.save()
            append(
                self.board.parent,
                self.seat,
                [(item["relative"], "inflight") for item in batch],
            )
            pending = self.record["lesson_rev"] if lessons else None

            def launched(child: subprocess.Popen | None, told: int | None = pending) -> None:
                self._child(child)
                # The process exists. A crash after this still counts as told,
                # because the prompt already carried the line. A failure
                # before Popen leaves the revision pending.
                if child is not None and told is not None:
                    self.record["lesson_told"] = told
                    self.save()

            code = self.turn(kind, prompt, on_child=launched)
            self._lifecycle("turn", started=started)
            self._status_log()
            self.record["turn_started"] = None
            self.record["last_exit"] = code
            if code == 0:
                self.record["started"] = True
            if code == 0 or (code == -1 and self.record["started"]):
                already = set(self.record["delivered"])
                delivered = [
                    path
                    for path in self.record["inflight"]
                    if path.startswith("mail/") and path not in already
                ]
                self.record["delivered"] = sorted(already | set(self.record["inflight"]))
                append(
                    self.board.parent,
                    self.seat,
                    [(path, "delivered") for path in self.record["inflight"]],
                )
                self.record["inflight"] = []
                self.record["failures"] = 0
                self.on_model = 0
                self.probing = False
                first, restarted = None, False
                self.save()
                for path in delivered:
                    note(self.board.parent, "mail_delivered", seat=self.seat, path=path)
                self._after(code, started)
                continue
            if code == -1:
                # No session yet: keep the batch and count a failed turn (F43).
                self._after(code, started)
                first = "start"
            self.record["failures"] += 1
            self.on_model += 1
            if self.record["started"]:
                first = "turn"
            elif (
                not self.record["started"]
                and not self.plan["session_key"]
                and self.plan["session_id"]
            ):
                self.record["session_id"] = str(uuid.uuid4())
                self._remember_current()
                first = "start"
            waits = self.plan["retry"]
            moved = self._fall_back(code)
            if not moved and self.on_model > len(waits):
                tried = self.active + 1
                models = f" on {tried} models" if tried > 1 else ""
                # The notice is on disk before paused is visible.
                self.mail(
                    self.plan["reader"],
                    f"{self.seat} paused after {self.record['failures']} failed turns{models} "
                    f"(exit {code}). See foil seat peek {self.seat} --lines 200. "
                    f"foil seat resume {self.seat} retries.",
                )
                self.record["paused"] = True
                self.save()
                self._remind_turns()
                paused = note(self.board.parent, "pause", seat=self.seat, exit=code)
                self._lifecycle("pause", seat=self.seat, code=code, when=paused["time"])
                continue
            # A move waits the first retry wait; the new model has not failed yet.
            wait = (waits[0] if waits else 0) if moved else waits[self.on_model - 1]
            self.save()
            self._remind_turns()
            note(self.board.parent, "retry", seat=self.seat, exit=code, wait=wait)
            append(
                self.board.parent,
                self.seat,
                [(path, "retry") for path in self.record["inflight"]],
            )
            deadline = time.monotonic() + wait
            while time.monotonic() < deadline:
                self._renew()
                self._swap()
                time.sleep(min(POLL, max(0.0, deadline - time.monotonic())))

    def _lifecycle(self, kind: str, **fields: Any) -> None:
        """One lifecycle check. A send failure does not stop the runner."""

        try:
            runner_flush(self.board.parent, kind, **fields)
        except (FoilError, OSError, ValueError, TypeError):
            return

    def _status_log(self) -> None:
        """Record status.md after a turn. A log failure does not stop the runner."""

        try:
            from foil.statuslog import record

            record(self.board.parent)
        except (FoilError, OSError, ValueError, TypeError):
            return

    def _after(self, code: int, started: float) -> None:
        if code == -1:
            self.mail(
                self.plan["reader"],
                f"{self.seat}'s turn passed turn_timeout and was stopped. "
                f"See foil seat peek {self.seat} --lines 200.",
            )
        elif self.plan["worker"] and not _wrote(self.board, self.seat, started):
            self.mail(
                "lead",
                f"{self.seat} ended a turn without mail, a post, or a result. "
                f"See foil seat peek {self.seat} --lines 200.",
            )
        self._remind_turns()

    def _reminder_marker(self) -> str:
        session = self.record["session_id"] or self.plan["session_id"]
        return f"turn-reminder {self.seat} {session}"

    def _reminder_already_written(self) -> bool:
        """True when this session's reminder mail is already in the lead's mailbox.

        The marker is in the mail file, so it survives a journal or record save
        that fails after the write. A session id that is not safe to match is
        not treated as already sent.
        """

        marker = self._reminder_marker()
        if not SAFE_ID.fullmatch(self.record["session_id"] or self.plan["session_id"]):
            return False
        mailbox = self.board / "mail" / "lead"
        try:
            names = list(mailbox.iterdir())
        except OSError:
            return False
        for path in names:
            try:
                if path.is_symlink() or not path.is_file():
                    continue
                # A whole line, so session s-10 does not count as session s-1.
                lines = path.read_text(encoding="utf-8").splitlines()
                if marker in lines:
                    return True
            except (OSError, UnicodeError):
                continue
        return False

    def _remind_turns(self) -> None:
        """Mail the lead once when this session passes the turn count (F43).

        Foil does not renew the seat. The lead gets the handoff and renews it.
        The mail names this session. A later turn sends again only when that
        mail is not already in the lead's mailbox.
        """

        if self.record["turns"] < TURN_LIMIT:
            return
        if self.record["turns_reminded"] or self._reminder_already_written():
            self.record["turns_reminded"] = True
            self.save()
            return
        # A failed write leaves no marker, so a later turn of this session tries again.
        written = self.mail(
            "lead",
            f"{self.seat} is on turn {self.record['turns']} of this session. "
            f"Get its handoff and run foil seat renew {self.seat}.\n"
            f"{self._reminder_marker()}",
        )
        if not written and not self._reminder_already_written():
            return
        self.record["turns_reminded"] = True
        self.save()


def execute_turn(
    argv: list[str],
    *,
    cwd: str,
    env: dict[str, str],
    timeout: int,
    learn: bool,
    relay,
    on_child,
    end_group,
) -> int:
    """Run one turn process. A signal is 128 plus its number, and -1 is a timeout.

    ``learn`` reads stdout for an output preset's session id. ``on_child`` is
    called with the process, then with None when it has ended.
    """

    try:
        child = subprocess.Popen(
            argv,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE if learn else None,
            start_new_session=True,
        )
    except OSError as exc:
        print(f"foil: could not run {argv[0]}: {exc.strerror or exc}", flush=True)
        print(f"foil: turn ended (exit {CANNOT_RUN})", flush=True)
        return CANNOT_RUN
    on_child(child)
    reader = None
    if learn:
        reader = threading.Thread(target=relay, args=(child,), daemon=True)
        reader.start()
    try:
        code = child.wait(timeout=timeout)
        code = 128 - code if code < 0 else code
    except subprocess.TimeoutExpired:
        # Reap the turn first: its zombie would keep the group check waiting.
        with contextlib.suppress(OSError):
            os.killpg(child.pid, signal.SIGTERM)
        try:
            child.wait(timeout=LEFTOVER_GRACE)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(OSError):
                os.killpg(child.pid, signal.SIGKILL)
            child.wait()
        end_group(child.pid)
        code = -1
    end_group(child.pid)
    if reader is not None:
        reader.join(timeout=LEFTOVER_GRACE)
    on_child(None)
    print(f"foil: turn ended (exit {code})", flush=True)
    return code


def _master_plan(path: Path) -> bool:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return False
    return isinstance(raw, dict) and raw.get("kind") == "master"


def main(argv: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    if len(arguments) != 1:
        print("usage: python -m foil.runner PLAN.json", file=sys.stderr)
        return 2
    path = Path(arguments[0])
    try:
        if _master_plan(path):
            from foil.master import MasterRunner

            runner = MasterRunner(path)
        else:
            runner = Runner(path)
        signal.signal(signal.SIGTERM, runner.stop)
        signal.signal(signal.SIGHUP, runner.stop)
        runner.loop()
    except (OSError, ValueError, FoilError) as exc:
        print(f"foil runner failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
