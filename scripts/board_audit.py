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
- the share of subjects whose first result passed, and the failed rounds
  each subject took before its first pass, the numbers a project needs
  before it lets more merge without the human;
- the messages the human sent to seats (mail files from ``user``), and
  that count per subject that passed;
- the status ``state`` and the number of questions with no ``answer`` key;
- the flow findings Foil refuses at run time, read from the same files and from
  the fleet's ``run/`` folder beside the board: ``stage_findings``,
  ``missing_advisors``, ``rounds_without_handback``, ``same_family_reviewers``,
  ``handoffs_without_renew``, and ``pass_open_drift``;
- ``same_family_reviewers`` pairs seats by the subject of the task their first mail names,
  and compares a harness with no family, ``fake`` included, by harness and model;
- ``aliases`` and ``pass_rate_by_template``: the seat names the audited fleets used
  before the packaged roles, each mapped one by one to a packaged role, and the
  pass rate of each packaged role name and of those aliases together. A name with
  no entry stays out of ``pass_rate_by_template``.

A revert or a rollback happens in git, not on the board, so it is not
counted here.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from importlib.resources import files
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from foil import flow  # noqa: E402

_SEAT_NUMBER = re.compile(r"-[A-Za-z]{0,2}\d+$")
_MAX_BYTES = 1024 * 1024
_HUMAN_MAIL = re.compile(r"^\d{8}T\d{6}Z-user-[0-9a-f]+\.md$")
# Seat names the five audited fleets used before the packaged roles, each mapped to a
# packaged role by tests/fixtures/flow-baseline/baseline.json. Foil adds none of them as a
# template, and a name that is not listed (platform, judge, and the rest with no persona)
# is never folded into a role.
HISTORICAL_ALIASES = {
    "a-impl": "implementer",
    "a-rev": "reviewer",
    "arch": "architect",
    "arch1": "architect",
    "b-impl": "implementer",
    "b-rev": "reviewer",
    "baseline": "researcher",
    "builder": "implementer",
    "c1-res": "researcher",
    "c2-fix": "implementer",
    "c2-impl": "implementer",
    "c2-rev": "reviewer",
    "chal-design": "reviewer",
    "challenger": "reviewer",
    "critic": "reviewer",
    "designer": "ux-designer",
    "final-rev": "reviewer",
    "fix-impl": "implementer",
    "fix2-impl": "implementer",
    "fixer": "implementer",
    "flowarch": "architect",
    "gate": "verifier",
    "hkbar233": "requirements-analyst",
    "hkbridge075": "implementer",
    "hkbridgerev075": "reviewer",
    "hkgate233": "verifier",
    "hkguard075": "implementer",
    "hkguardrev075": "reviewer",
    "hkphone233": "verifier",
    "hkscope233": "reviewer",
    "impl-plugin": "implementer",
    "impl-toonflow": "implementer",
    "media-researcher": "researcher",
    "r2-adapter-impl": "implementer",
    "r2-adapter-rev": "reviewer",
    "r2-final-rev": "reviewer",
    "r2-fix-impl": "implementer",
    "r2-inbox-impl": "implementer",
    "r2-inbox-rev": "reviewer",
    "r2-replay-impl": "implementer",
    "r2-replay-rev": "reviewer",
    "r2-skills-impl": "implementer",
    "r2-skills-rev": "reviewer",
    "r2-sources-res": "researcher",
    "r2-sources-rev": "reviewer",
    "r3-replay-impl": "implementer",
    "r3-replay-rev": "reviewer",
    "r3-skills-impl": "implementer",
    "r4-sources-res": "researcher",
    "r4-sources-rev": "reviewer",
    "r5-import-rev": "reviewer",
    "r5-tune-rev": "reviewer",
    "r5b-community-rev": "reviewer",
    "r5c-community-res": "researcher",
    "r6-align-impl": "implementer",
    "r6-align-rev": "reviewer",
    "r6-linuxdo-res": "researcher",
    "r6-linuxdo-rev": "reviewer",
    "r6-release-impl": "implementer",
    "r6-release-rev": "reviewer",
    "r6-verify-rev": "reviewer",
    "repo-researcher": "researcher",
    "reqs": "requirements-analyst",
    "res1": "researcher",
    "res2": "researcher",
    "rev-design": "reviewer",
    "rev-plugin": "reviewer",
    "rev-toonflow2": "reviewer",
    "rev-whole": "reviewer",
    "review075": "reviewer",
    "review237": "reviewer",
    "review238": "reviewer",
    "review240": "reviewer",
    "review241": "reviewer",
    "tidy-impl": "implementer",
    "ver1": "verifier",
    "verify075": "verifier",
    "walker": "verifier",
}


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


def human_messages(board: Path) -> int:
    """Mail the human sent to a seat. ``mail/user/`` is mail to the human."""

    mail = board / "mail"
    if mail.is_symlink() or not mail.is_dir():
        return 0
    return sum(
        1
        for path in mail.rglob("*.md")
        if _HUMAN_MAIL.match(path.name)
        and path.relative_to(mail).parts[0] != "user"
        and not path.is_symlink()
    )


def role(author: str) -> str:
    return _SEAT_NUMBER.sub("", author) or "?"


def packaged_roles() -> set[str]:
    personas = files("foil").joinpath("defaults", "personas")
    names = (item.name for item in personas.iterdir())
    return {name.removesuffix(".md") for name in names if name.endswith(".md")}


def template_rates(roles: dict[str, Counter[str]]) -> tuple[dict[str, str], dict[str, float]]:
    """The aliases found on the board, and pass rates for packaged roles and those aliases."""

    aliases = {
        name: HISTORICAL_ALIASES[name] for name in sorted(roles) if name in HISTORICAL_ALIASES
    }
    packaged = packaged_roles()
    folded: dict[str, Counter[str]] = {}
    for name, count in roles.items():
        template = aliases.get(name, name)
        if template in packaged:
            folded.setdefault(template, Counter()).update(count)
    rates = {
        template: round(count["pass"] / sum(count.values()), 2)
        for template, count in sorted(folded.items())
    }
    return aliases, rates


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
    first: dict[str, str] = {}
    rework: dict[str, int] = {}
    passed: set[str] = set()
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
        first.setdefault(subject, outcome)
        if subject not in passed and outcome == "pass":
            passed.add(subject)
            rework[subject] = failed[subject]
        if outcome == "fail":
            failed[subject] += 1
            streak[subject] += 1
            longest[subject] = max(longest.get(subject, 0), streak[subject])
        elif outcome == "pass":
            streak[subject] = 0

    rounds = sorted(rework.values())
    messages = human_messages(board)
    status_path = board / "status.md"
    status = {} if status_path.is_symlink() or not status_path.is_file() else front(status_path)
    aliases, template_pass_rates = template_rates(roles)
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
        "first_round_pass_rate": (
            round(sum(1 for value in first.values() if value == "pass") / len(first), 2)
            if first
            else None
        ),
        "rework_rounds_before_pass": {
            "average": round(sum(rounds) / len(rounds), 2) if rounds else None,
            "max": rounds[-1] if rounds else None,
        },
        "subjects_never_passed": len(first) - len(passed),
        "human_messages": messages,
        "human_messages_per_passed_subject": (
            round(messages / len(passed), 2) if passed else None
        ),
        "state": status.get("state", ""),
        "open_questions": open_questions(board / "status.md"),
        "aliases": aliases,
        "pass_rate_by_template": template_pass_rates,
        **flow.audit_findings(board, board.parent),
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
    rate = report["first_round_pass_rate"]
    rework = report["rework_rounds_before_pass"]
    average, most = (
        "-" if value is None else value for value in (rework["average"], rework["max"])
    )
    lines.append(
        f"  first-round pass rate: {'-' if rate is None else rate}, "
        f"rework rounds before pass: average {average}, max {most}, "
        f"subjects never passed {report['subjects_never_passed']}"
    )
    per = report["human_messages_per_passed_subject"]
    lines.append(
        f"  messages from the human: {report['human_messages']}, "
        f"per passed subject {'-' if per is None else per}"
    )
    if report["aliases"]:
        lines.append("  aliases: " + ", ".join(f"{k} as {v}" for k, v in report["aliases"].items()))
    lines.append(
        "  pass rate by template: "
        + (", ".join(f"{k} {v}" for k, v in report["pass_rate_by_template"].items()) or "none")
    )
    findings = {key: report[key] for key in flow.FINDINGS if report[key]}
    lines.append(
        "  flow findings: "
        + (", ".join(f"{key} {len(value)}" for key, value in findings.items()) or "none")
    )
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
