"""What a goal's flow records say, read from board files and the journal (F16).

A goal names its stage, required advisors, squads, handbacks, and closed tasks in
files. This module reads those files and nothing else: never a pane, a turn, or a
body. `foil seat spawn`, `foil post`, `foil fleet merge`, the fleet-done record,
`foil inbox`, and scripts/board_audit.py ask it the same questions, so a refusal
and an audit finding cannot disagree.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

from foil.board_ops import mail_name, split_front_matter
from foil.errors import FoilError
from foil.front import parse_front
from foil.journal import read_log
from foil.store import SAFE_ID

STAGES = ("explore", "decide", "implement", "challenge", "done")
ADVISOR_ROLES = ("architect", "researcher", "requirements-analyst", "ux-designer")
ENTERED_STAGES = ("implement", "challenge", "done")
ROUND_ROLES = ("implementer", "reviewer")
OPEN_STATES = ("open", "doing")
UNCLASSIFIED = "unclassified"
FAILED_ROUNDS = 2
FILE_CAP = 1024 * 1024
FINDINGS = (
    "stage_findings",
    "missing_advisors",
    "rounds_without_handback",
    "same_family_reviewers",
    "handoffs_without_renew",
    "pass_open_drift",
)
_REGRESSIONS = {
    "challenge": ("implement", "decide", "explore"),
    "implement": ("decide", "explore"),
    "decide": ("explore",),
}
_TASK_POINTER = re.compile(r"(?:^|/)tasks/([A-Za-z0-9][A-Za-z0-9._-]*)[.]md\b")
_SEAT_NUMBER = re.compile(r"-[A-Za-z]{0,2}\d+$")
_TIME = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
_VENDORS = (
    ("anthropic", "claude"),
    ("claude", "claude"),
    ("openai", "gpt"),
    ("gpt", "gpt"),
    ("codex", "gpt"),
    ("google", "gemini"),
    ("gemini", "gemini"),
    ("xai", "grok"),
    ("grok", "grok"),
)
_O_SERIES = re.compile(r"(?:^|[/:_-])o[1-9]")
_HARNESS_FAMILIES = {"agy": "gemini", "claude": "claude", "codex": "gpt", "grok": "grok"}


def family_of(harness: str, model: str, declared: str = "", command: str = "") -> str:
    """The model family a seat runs on, for the cross-family reviewer rule (F3).

    A preset's own `family` wins. Otherwise a vendor named in the model, then the
    built-in harness, then the preset's command or id. `fake` has no family.
    """

    if harness == "fake":
        return ""
    if declared:
        return declared.lower()
    named = model.lower()
    for token, family in _VENDORS:
        if token in named:
            return family
    if _O_SERIES.search(named):
        return "gpt"
    if harness in _HARNESS_FAMILIES:
        return _HARNESS_FAMILIES[harness]
    return (Path(command).name or harness).lower()


def preset_family(preset: dict[str, Any], model: str) -> str:
    start = preset.get("start") or [""]
    return family_of(str(preset["id"]), model, str(preset.get("family") or ""), str(start[0]))


def seat_family(seat: dict[str, Any]) -> str:
    """A seat's recorded family, else what its harness and model say, else that pair."""

    recorded = seat.get("family")
    if isinstance(recorded, str) and recorded:
        return recorded.lower()
    harness, model = str(seat.get("harness") or ""), str(seat.get("model") or "")
    named = family_of(harness, model)
    if named or not model:
        return named
    return f"{harness}/{model}".lower()


def read_fields(path: Path) -> dict[str, Any] | None:
    """A file's front matter fields, or None when it is missing, a symlink, or refused whole."""

    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > FILE_CAP:
            return None
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    front = parse_front(text)
    return front.fields if front.raw is None else None


def text_of(fields: dict[str, Any] | None, key: str) -> str:
    value = (fields or {}).get(key)
    return value if isinstance(value, str) else ""


def read_status(board: Path) -> dict[str, Any]:
    return read_fields(board / "status.md") or {}


def read_tasks(board: Path) -> dict[str, dict[str, Any]]:
    folder = board / "tasks"
    if folder.is_symlink() or not folder.is_dir():
        return {}
    found: dict[str, dict[str, Any]] = {}
    for path in sorted(folder.glob("*.md")):
        fields = read_fields(path)
        if fields is not None:
            found[text_of(fields, "id") or path.stem] = fields
    return found


def task_role(task: dict[str, Any]) -> str:
    return text_of(task, "role") or text_of(task, "owner")


def read_results(board: Path, tasks: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Each `result/v1` with an outcome, oldest first by modification time and name."""

    folder = board / "results"
    if folder.is_symlink() or not folder.is_dir():
        return []
    rows = []
    for path in folder.rglob("*.md"):
        fields = read_fields(path)
        if fields is None or text_of(fields, "contract") not in ("", "result/v1"):
            continue
        outcome = text_of(fields, "outcome")
        if not outcome:
            continue
        task_id = text_of(fields, "task") or path.stem
        task = tasks.get(task_id, {})
        rows.append(
            {
                "key": (path.stat().st_mtime_ns, path.name),
                "task": task_id,
                "outcome": outcome,
                "subject": text_of(fields, "subject") or text_of(task, "subject"),
                "finding_class": text_of(fields, "finding_class") or UNCLASSIFIED,
                "author": text_of(fields, "author"),
                "role": task_role(task) or _SEAT_NUMBER.sub("", text_of(fields, "author")),
            }
        )
    rows.sort(key=lambda row: row["key"])
    return rows


def read_events(fleet: Path) -> list[dict[str, Any]]:
    try:
        return read_log(fleet)
    except FoilError:
        return []


def _stamp(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _nanoseconds(stamp: str) -> int:
    moment = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    return int(moment.timestamp()) * 1_000_000_000


def _questions(status: dict[str, Any]) -> list[dict[str, Any]]:
    value = status.get("questions")
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def first_answer(board: Path, question_id: str) -> tuple[str, str] | None:
    """The time and text of the first mail from `user` whose first line quotes the id.

    None means no such mail. An empty text is a quote with no further text. A later
    mail for the same id is not the answer.
    """

    mail_dir = board / "mail"
    directory = mail_dir / "lead"
    if (
        mail_dir.is_symlink()
        or directory.is_symlink()
        or not directory.is_dir()
        or not directory.resolve().is_relative_to(mail_dir.resolve())
    ):
        return None
    mail_root = mail_dir.resolve()
    first_name = ""
    first: tuple[str, str] | None = None
    prefix = f"question: {question_id}"
    for path in directory.glob("*.md"):
        named = mail_name(path.name)
        if named is None or named[1] != "user" or path.is_symlink() or not path.is_file():
            continue
        if not path.resolve().is_relative_to(mail_root):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        fields, mail_body = split_front_matter(text)
        if fields is None or fields.get("contract") != "mail/v1":
            continue
        content = mail_body.splitlines()
        filled = [line for line in content if line.strip()]
        if not filled or filled[0] != prefix:
            continue
        if first_name and path.name >= first_name:
            continue
        first_name = path.name
        rest = content[content.index(prefix) + 1 :]
        first = (named[0], "\n".join(rest).strip())
    return first


def quoted_answer(board: Path, question_id: str) -> str | None:
    found = first_answer(board, question_id)
    return None if found is None else found[1]


def human_answered(board: Path, status: dict[str, Any], question_id: str) -> bool:
    """A question the human owns, written in status.md, that mail from the human answers."""

    if not SAFE_ID.fullmatch(question_id):
        return False
    owned = any(
        text_of(question, "id") == question_id and text_of(question, "owner") == "human"
        for question in _questions(status)
    )
    return owned and first_answer(board, question_id) is not None


def goal_stage(status: dict[str, Any]) -> str:
    return text_of(status, "stage")


def claims_done(status: dict[str, Any]) -> bool:
    return text_of(status, "state") == "done" or goal_stage(status) == "done"


def last_stage(events: list[dict[str, Any]]) -> str:
    """Where the journal last saw the goal, empty before the first stage event."""

    stage = ""
    for event in events:
        if event.get("event") == "stage" and isinstance(event.get("to"), str):
            stage = event["to"]
    return stage


def implementation_subjects(tasks: dict[str, dict[str, Any]]) -> int:
    return len(
        {
            text_of(task, "subject")
            for task in tasks.values()
            if task_role(task) == "implementer" and text_of(task, "subject")
        }
    )


def legal_stage_move(old: str, new: str, *, advisors: bool, subjects: int) -> bool:
    """Forward one stage, or back to an earlier one from challenge, implement, or decide.

    A goal with one implementation subject and no required advisor may go from
    explore straight to implement. The first stage seen can be any stage.
    """

    if not old or old == new:
        return True
    if new not in STAGES or old not in STAGES:
        return False
    if STAGES.index(new) == STAGES.index(old) + 1:
        return True
    if old == "explore" and new == "implement":
        return not advisors and subjects <= 1
    return new in _REGRESSIONS.get(old, ())


def stage_findings(
    status: dict[str, Any], tasks: dict[str, dict[str, Any]], events: list[dict[str, Any]]
) -> list[str]:
    found = []
    stage = goal_stage(status)
    if stage and stage not in STAGES:
        found.append(f"stage {stage[:40]} is not one of {', '.join(STAGES)}")
    advisors = bool(advisor_briefs(status))
    subjects = implementation_subjects(tasks)
    for event in events:
        if event.get("event") != "stage":
            continue
        old, new = str(event.get("from") or ""), str(event.get("to") or "")
        if not legal_stage_move(old, new, advisors=advisors, subjects=subjects):
            found.append(f"{old[:40] or 'start'} -> {new[:40]}")
    last = last_stage(events)
    unjournaled = bool(last) and stage in STAGES and stage != last
    if unjournaled and not legal_stage_move(last, stage, advisors=advisors, subjects=subjects):
        found.append(f"{last[:40]} -> {stage}")
    if stage in STAGES and text_of(status, "state") == "done" and stage != "done":
        found.append(f"state is done and stage is {stage}")
    return found


def advisor_briefs(status: dict[str, Any]) -> list[dict[str, Any]]:
    """The goal's advisor briefs. An entry that is not a mapping is a brief with no state."""

    value = status.get("advisor_briefs")
    if value is None or value == "" or value == []:
        return []
    items = value if isinstance(value, list) else [value]
    return [item if isinstance(item, dict) else {"role": str(item)[:40]} for item in items]


def passing_result(board: Path, relative: str) -> bool:
    """A board-relative path under `results/` to a `result/v1` whose outcome is pass."""

    path = PurePosixPath(relative)
    if not relative or path.is_absolute() or ".." in path.parts or path.parts[:1] != ("results",):
        return False
    fields = read_fields(board / path)
    return (
        fields is not None
        and text_of(fields, "contract") in ("", "result/v1")
        and text_of(fields, "outcome") == "pass"
    )


def unbriefed_advisors(board: Path, status: dict[str, Any]) -> list[str]:
    """Roles of the goal's advisor briefs that have no passing result and no human waiver."""

    missing = []
    for brief in advisor_briefs(status):
        state = text_of(brief, "state")
        if state == "done" and passing_result(board, text_of(brief, "result")):
            continue
        if state == "waived" and human_answered(board, status, text_of(brief, "waiver")):
            continue
        missing.append(text_of(brief, "role") or "unnamed")
    return missing


def reviewer_waived(
    board: Path, status: dict[str, Any], tasks: dict[str, dict[str, Any]], task_id: str = ""
) -> bool:
    """The reviewer's own task, else an open reviewer task, names a question the human answered."""

    if task_id:
        return human_answered(board, status, text_of(tasks.get(task_id), "waiver"))
    return any(
        task_role(task) == "reviewer"
        and text_of(task, "state") in OPEN_STATES
        and human_answered(board, status, text_of(task, "waiver"))
        for task in tasks.values()
    )


def held_failures(
    board: Path,
    status: dict[str, Any],
    tasks: dict[str, dict[str, Any]],
    results: list[dict[str, Any]],
) -> dict[tuple[str, str], list[int]]:
    """Modification times of the failed rounds per (subject, finding class) that nothing settled.

    A failed review without a class counts as `unclassified`. Two failures of one class
    on one subject hold it. A passing advisor result on the subject, or a human answer to
    a question that names the subject, settles every failure before it.
    """

    marks: list[tuple[int, str, str, str]] = []
    for row in results:
        if row["subject"] and row["outcome"] == "fail":
            marks.append((row["key"][0], "fail", row["subject"], row["finding_class"]))
        elif row["subject"] and row["outcome"] == "pass" and row["role"] in ADVISOR_ROLES:
            marks.append((row["key"][0], "settle", row["subject"], ""))
    for question in _questions(status):
        answered = first_answer(board, text_of(question, "id"))
        subject = text_of(question, "subject")
        if subject and answered is not None and _TIME.fullmatch(answered[0]):
            marks.append((_nanoseconds(answered[0]), "settle", subject, ""))
    failures: dict[tuple[str, str], list[int]] = {}
    for when, kind, subject, finding_class in sorted(marks):
        if kind == "fail":
            failures.setdefault((subject, finding_class), []).append(when)
        else:
            failures = {key: times for key, times in failures.items() if key[0] != subject}
    return {key: times for key, times in failures.items() if len(times) >= FAILED_ROUNDS}


def held_rounds(
    board: Path,
    status: dict[str, Any],
    tasks: dict[str, dict[str, Any]],
    results: list[dict[str, Any]],
) -> dict[tuple[str, str], int]:
    held = held_failures(board, status, tasks, results)
    return {key: len(times) for key, times in held.items()}


def has_handback(events: list[dict[str, Any]], subject: str, finding_class: str) -> bool:
    return any(
        event.get("event") == "handback"
        and event.get("subject") == subject
        and event.get("finding_class") == finding_class
        for event in events
    )


def open_round(tasks: dict[str, dict[str, Any]], subject: str, *, roles: tuple[str, ...]) -> bool:
    """An open or doing task on the subject for one of the roles."""

    return any(
        text_of(task, "subject") == subject
        and text_of(task, "state") in OPEN_STATES
        and task_role(task) in roles
        for task in tasks.values()
    )


def rounds_without_handback(
    board: Path,
    status: dict[str, Any],
    tasks: dict[str, dict[str, Any]],
    results: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Held rounds with a third round open, or run after the hold, and nothing to settle it.

    Closing the open round and recording the handback, a passing advisor result, or the
    human's answer takes a subject off this list.
    """

    found = []
    held = held_failures(board, status, tasks, results)
    for (subject, finding_class), times in sorted(held.items()):
        ran_after = any(
            row["subject"] == subject and row["key"][0] > times[FAILED_ROUNDS - 1]
            for row in results
        )
        if ran_after or open_round(tasks, subject, roles=ROUND_ROLES):
            found.append(
                {"subject": subject, "finding_class": finding_class, "failed": len(times)}
            )
    return found


def _first_mail_text(board: Path, seat: str) -> str:
    """The first mail file to the seat, up to 4 KiB. A symlink or an unreadable file is empty."""

    folder = board / "mail" / seat
    try:
        if folder.is_symlink() or not folder.is_dir():
            return ""
        names = sorted(path for path in folder.glob("*.md") if mail_name(path.name) is not None)
        if not names or names[0].is_symlink():
            return ""
        with names[0].open("rb") as handle:
            return handle.read(4096).decode("utf-8", errors="replace")
    except OSError:
        return ""


def pointed_task(text: str, tasks: dict[str, dict[str, Any]]) -> str:
    """The id of the first task file this text names by its board path, else empty."""

    for match in _TASK_POINTER.finditer(text):
        if match.group(1) in tasks:
            return match.group(1)
    return ""


def seat_subject(board: Path, seat: str, tasks: dict[str, dict[str, Any]]) -> str:
    """The subject of the task file the seat's first mail names, else empty."""

    return text_of(tasks.get(pointed_task(_first_mail_text(board, seat), tasks)), "subject")


def room_members(board: Path, room: str) -> list[str]:
    """The newest `members` list of a squad room, else empty."""

    folder = board / "room" / room
    if folder.is_symlink() or not folder.is_dir():
        return []
    posts = []
    for path in folder.glob("*.md"):
        fields = read_fields(path)
        if fields is not None and isinstance(fields.get("members"), list):
            posts.append((text_of(fields, "time"), path.name != f"{room}.md", path.name, fields))
    posts.sort(key=lambda post: post[:3])
    return [str(name) for name in posts[-1][3]["members"]] if posts else []


def room_subjects(
    board: Path,
    room: str,
    tasks: dict[str, dict[str, Any]],
    results: list[dict[str, Any]],
) -> set[str]:
    """Subjects a squad room works on: its tasks, and what its members were briefed on or wrote."""

    members = room_members(board, room)
    found = {text_of(task, "subject") for task in tasks.values() if text_of(task, "room") == room}
    found |= {seat_subject(board, member, tasks) for member in members}
    found |= {row["subject"] for row in results if row["author"] in members}
    return found - {""}


def read_seats(fleet: Path) -> dict[str, dict[str, Any]]:
    path = fleet / "run" / "registry.json"
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > FILE_CAP:
            return {}
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return {}
    seats = data.get("seats") if isinstance(data, dict) else None
    if not isinstance(seats, dict):
        return {}
    return {name: seat for name, seat in seats.items() if isinstance(seat, dict)}


def non_fake_ran(fleet: Path) -> bool:
    """A launched seat, live or archived, ran on a harness other than `fake`.

    A joined lead is its own agent and does not count.
    """

    seats = read_seats(fleet).values()
    if any(
        seat.get("state") != "joined" and seat.get("harness") not in ("", "fake", None)
        for seat in seats
    ):
        return True
    archive = fleet / "run" / "archive"
    if archive.is_symlink() or not archive.is_dir():
        return False
    for path in archive.glob("*.txt"):
        try:
            if path.is_symlink() or path.stat().st_size > FILE_CAP:
                continue
            lines = path.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError):
            continue
        harnesses = [line.partition(": ")[2] for line in lines if line.startswith("harness: ")]
        if any(name not in ("", "fake") for name in harnesses):
            return True
    return False


def same_family_reviewers(
    board: Path,
    status: dict[str, Any],
    tasks: dict[str, dict[str, Any]],
    seats: dict[str, dict[str, Any]],
) -> list[str]:
    """Reviewers that share a family with an implementer briefed on the same subject.

    A seat's subject is the one its first mail's task file names. Seats with no known
    subject pair with each other. A killed seat still counts. A human waiver on a reviewer
    task of that subject, open or closed, waives the pair. Harnesses with no family, `fake`
    included, are compared by harness and model.
    """

    ran = {name: seat for name, seat in seats.items() if seat.get("state") != "joined"}
    subjects = {name: seat_subject(board, name, tasks) for name in ran}
    found = []
    for reviewer, seat in sorted(ran.items()):
        family = seat_family(seat)
        if seat.get("template") != "reviewer" or not family:
            continue
        for implementer, other in sorted(ran.items()):
            paired = subjects[implementer] == subjects[reviewer]
            if other.get("template") != "implementer" or not paired or family != seat_family(other):
                continue
            subject = subjects[reviewer]
            waived = any(
                task_role(task) == "reviewer"
                and (not subject or text_of(task, "subject") == subject)
                and human_answered(board, status, text_of(task, "waiver"))
                for task in tasks.values()
            )
            if not waived:
                found.append(f"{reviewer} and {implementer} run the same family")
    return found


def pass_open_drift(
    status: dict[str, Any], tasks: dict[str, dict[str, Any]], results: list[dict[str, Any]]
) -> list[str]:
    """Tasks still open or doing that have a passing result, on a goal that says it is done."""

    if not claims_done(status):
        return []
    passed = {row["task"] for row in results if row["outcome"] == "pass"}
    return sorted(
        name
        for name, task in tasks.items()
        if text_of(task, "state") in OPEN_STATES and name in passed
    )


def unrenewed_handoffs(board: Path, events: list[dict[str, Any]]) -> list[str]:
    """`lead` when its handoff has no later renew and no later renew-skipped decision (F44)."""

    path = board / "handoffs" / "lead.md"
    try:
        if path.is_symlink() or not path.is_file():
            return []
        written = _stamp(path.stat().st_mtime)
    except OSError:
        return []
    for event in events:
        if str(event.get("time") or "") < written:
            continue
        if event.get("event") == "renew" and event.get("seat") == "lead":
            return []
        if (
            event.get("event") == "decision"
            and event.get("by") in ("lead", "user")
            and event.get("text") == "renew-skipped: lead"
            and str(event.get("why") or "").strip()
        ):
            return []
    return ["lead"]


def completion_blockers(board: Path, fleet: Path) -> list[str]:
    """One line each for what keeps a goal from being done."""

    status = read_status(board)
    tasks = read_tasks(board)
    blockers = []
    drift = pass_open_drift(status, tasks, read_results(board, tasks))
    if drift:
        blockers.append(f"tasks with a passing result are still open or doing: {', '.join(drift)}")
    if unrenewed_handoffs(board, read_events(fleet)):
        blockers.append("the lead handoff has no renew or renew-skipped record")
    stage = goal_stage(status)
    missing = unbriefed_advisors(board, status) if stage in ENTERED_STAGES else []
    if missing:
        blockers.append(f"no passing result or human waiver for advisor {', '.join(missing)}")
    if stage in STAGES and text_of(status, "state") == "done" and stage != "done":
        blockers.append(f"stage is {stage}, not done")
    return blockers


def audit_findings(board: Path, fleet: Path) -> dict[str, Any]:
    """The flow findings scripts/board_audit.py reports, from the reads the refusals use."""

    status = read_status(board)
    tasks = read_tasks(board)
    results = read_results(board, tasks)
    events = read_events(fleet)
    entered = goal_stage(status) in ENTERED_STAGES
    return {
        "stage_findings": stage_findings(status, tasks, events),
        "missing_advisors": unbriefed_advisors(board, status) if entered else [],
        "rounds_without_handback": rounds_without_handback(board, status, tasks, results),
        "same_family_reviewers": same_family_reviewers(board, status, tasks, read_seats(fleet)),
        "handoffs_without_renew": unrenewed_handoffs(board, events),
        "pass_open_drift": pass_open_drift(status, tasks, results),
    }
