#!/usr/bin/env python3
"""Count how a fleet's work went, from its board files alone.

Usage: python3 scripts/board_audit.py BOARD [BOARD ...] [--json]

BOARD is a fleet's board folder, the one that holds ``status.md``,
``tasks/`` and ``results/``. The script reads only the ``task/v1``,
``result/v1`` and ``status/v1`` front matter Foil's skills define. It never
reads a pane or a transcript.

For each board it reports:

- results by outcome, and the pass rate of each role (a seat name with its
  trailing ``-N`` removed);
- failed rounds per subject: the ``subject`` of a result, else of its task;
  a subject at 3 or more is listed, because the lead persona asks for a
  different approach after the second;
- the longest run of consecutive failed results on one subject, and on one
  role, ordered by file modification time, which shows a recurring job that
  keeps failing the same way;
- results with no subject, since those cannot be counted per subject;
- the status ``state`` and the number of questions with no ``answer`` key.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

_SEAT_NUMBER = re.compile(r"-[A-Za-z]{0,2}\d+$")
_MAX_BYTES = 1024 * 1024


def front(path: Path) -> dict[str, str]:
    """Top-level ``key: value`` pairs of a file's front matter."""

    try:
        with path.open("rb") as handle:
            text = handle.read(_MAX_BYTES).decode("utf-8", errors="replace")
    except OSError:
        return {}
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    fields: dict[str, str] = {}
    for line in lines[1:]:
        if line.strip() == "---":
            return fields
        if line[:1] in (" ", "\t", "-") or ":" not in line:
            continue
        key, value = line.split(":", 1)
        fields[key.strip()] = value.strip().strip("\"'")
    return {}


def open_questions(path: Path) -> int:
    """Questions in ``status.md`` that carry no ``answer``."""

    if path.is_symlink() or not path.is_file():
        return 0
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return 0
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return 0
    items: list[bool] = []
    inside = False
    indent = -1
    for line in lines[1:]:
        if line.strip() == "---":
            break
        item = re.match(r"^(\s*)- ", line)
        if inside and item and (indent < 0 or len(item.group(1)) == indent):
            indent = len(item.group(1))
            items.append(False)
        elif re.match(r"^\S", line):
            inside = line.startswith("questions:")
            indent = -1
        elif inside and items and re.match(r"^\s+answer:", line):
            items[-1] = True
    return items.count(False)


def role(author: str) -> str:
    return _SEAT_NUMBER.sub("", author) or "?"


def audit(board: Path) -> dict:
    tasks: dict[str, dict[str, str]] = {}
    for path in sorted((board / "tasks").glob("*.md")):
        if path.is_symlink() or not path.is_file():
            continue
        fields = front(path)
        tasks[fields.get("id") or path.stem] = fields
    results = []
    for path in (board / "results").rglob("*.md"):
        if path.is_symlink() or not path.is_file():
            continue
        fields = front(path)
        if fields.get("contract", "result/v1") != "result/v1" or "outcome" not in fields:
            continue
        task = tasks.get(fields.get("task", ""), {})
        subject = fields.get("subject") or task.get("subject") or ""
        results.append((path.stat().st_mtime, path.name, fields, subject))
    results.sort(key=lambda row: (row[0], row[1]))

    outcomes: Counter[str] = Counter()
    roles: dict[str, Counter[str]] = {}
    failed: Counter[str] = Counter()
    streak: Counter[str] = Counter()
    longest: dict[str, int] = {}
    role_streak: Counter[str] = Counter()
    role_longest: dict[str, int] = {}
    unsubjected = 0
    for _, _, fields, subject in results:
        outcome = fields.get("outcome", "?")
        outcomes[outcome] += 1
        name = role(fields.get("author", ""))
        roles.setdefault(name, Counter())[outcome] += 1
        if outcome == "fail":
            role_streak[name] += 1
            role_longest[name] = max(role_longest.get(name, 0), role_streak[name])
        elif outcome == "pass":
            role_streak[name] = 0
        if not subject:
            unsubjected += 1
            continue
        if outcome == "fail":
            failed[subject] += 1
            streak[subject] += 1
            longest[subject] = max(longest.get(subject, 0), streak[subject])
        elif outcome == "pass":
            streak[subject] = 0

    status_path = board / "status.md"
    status = {} if status_path.is_symlink() or not status_path.is_file() else front(status_path)
    return {
        "board": str(board),
        "tasks": len(tasks),
        "results": len(results),
        "outcomes": dict(outcomes.most_common()),
        "pass_rate_by_role": {
            name: round(count["pass"] / sum(count.values()), 2)
            for name, count in sorted(roles.items())
        },
        "subjects_failed_3_or_more": {
            name: count for name, count in failed.most_common() if count >= 3
        },
        "longest_fail_streak": max(longest.items(), key=lambda item: item[1], default=None),
        "longest_fail_streak_by_role": max(
            role_longest.items(), key=lambda item: item[1], default=None
        ),
        "results_without_subject": unsubjected,
        "state": status.get("state", ""),
        "open_questions": open_questions(board / "status.md"),
    }


def show(report: dict) -> str:
    lines = [
        report["board"],
        f"  tasks {report['tasks']}, results {report['results']}, state {report['state'] or '-'}, "
        f"open questions {report['open_questions']}",
        "  outcomes: " + ", ".join(f"{k} {v}" for k, v in report["outcomes"].items()),
        "  pass rate by role: "
        + ", ".join(f"{k} {v}" for k, v in report["pass_rate_by_role"].items()),
    ]
    repeated = report["subjects_failed_3_or_more"]
    lines.append(
        "  subjects failed 3+ times: "
        + (", ".join(f"{k} {v}" for k, v in repeated.items()) if repeated else "none")
    )
    streak = report["longest_fail_streak"]
    lines.append(f"  longest fail streak: {f'{streak[0]} {streak[1]}' if streak else 'none'}")
    by_role = report["longest_fail_streak_by_role"]
    lines.append(
        f"  longest fail streak by role: {f'{by_role[0]} {by_role[1]}' if by_role else 'none'}"
    )
    lines.append(f"  results without subject: {report['results_without_subject']}")
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Count how a fleet's work went.")
    parser.add_argument("boards", nargs="+", type=Path)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    reports = []
    for board in args.boards:
        if not (board / "tasks").is_dir() and not (board / "results").is_dir():
            print(f"board_audit: not a board: {board}", file=sys.stderr)
            return 1
        reports.append(audit(board))
    if args.json:
        print(json.dumps(reports, indent=2))
    else:
        print("\n\n".join(show(report) for report in reports))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
