"""Slice 3: the proof contracts live once in the role cards, and the handbacks ask for the proof."""

from __future__ import annotations

import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, replace
from importlib.resources import files
from pathlib import Path

import pytest

from tests.sections import placement_for, with_sections

FENCE = chr(96) * 3

# Each rule from the proof-contract change is identified by one phrase. The phrase must
# appear exactly once among the seat's generated core and its on-demand sections, and
# exactly once in the packaged role card.
RULES = (
    ("architect", "removes that bound"),
    ("architect", "not only one that tunes around it"),
    ("implementer", "break the core logic on purpose"),
    ("implementer", "numbers from before and after"),
    ("implementer", "or drop behavior"),
    ("implementer", "read and update them in the same change"),
    ("implementer", "in your own words"),
    ("reviewer", "a pass with the change reverted"),
    ("reviewer", "dropping behavior, a feature, or a test"),
    ("reviewer", "does not prove a side effect"),
    ("verifier", "not only an exit code"),
    ("verifier", "character for character"),
    ("verifier", "random sequences"),
    ("ux-designer", "state chart in the person's words"),
    ("ux-designer", "type, color, spacing, and motion"),
    ("ux-designer", "established term"),
    ("requirements-analyst", "idempotent, linearizable, or deadlock-free"),
    ("memory-curator", "correction the human has had to give more than once"),
    ("lead", "in-your-own-words"),
    ("lead", "statechart"),
    ("lead", "create-verification-skill"),
)

# Wording the change replaced. None of it may remain beside the new wording.
REPLACED = (
    ("implementer", "Never weaken, skip, or delete a test."),
    ("implementer", "Never weaken, skip, or delete a test to make a check pass."),
    ("implementer", "Restate the outcome in one sentence."),
)


@pytest.fixture
def generated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """Each role's generated core with its on-demand sections, on a fresh project."""
    from foil.lifecycle import _write_instruction, init_project
    from foil.presets import load_template
    from foil.roster_ops import add_template
    from foil.store import fleet_dir

    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "-C", str(repo), "init", "--quiet"], check=True, capture_output=True)
    monkeypatch.chdir(repo)
    init_project(str(repo))
    add_template(repo, "memory-curator")
    board = (fleet_dir(repo) / "board").resolve()
    texts = {}
    for role in {role for role, _ in RULES}:
        seat = f"{role}-1"
        extra: dict[str, object] = {
            "first_launch": True,
            "task": board / "mail" / seat / "20261221T000000Z-lead-01234567.md",
        }
        path = _write_instruction(
            repo,
            seat,
            load_template(repo, role),
            restarted=False,
            placement=placement_for(repo, seat, "own"),
            system=False,
            **extra,
        )
        texts[role] = with_sections(path)
    return texts


def _card(role: str) -> str:
    return files("foil").joinpath("defaults", "personas", f"{role}.md").read_text(encoding="utf-8")


def _skill(name: str) -> str:
    return files("foil").joinpath("defaults", "skills", f"{name}.md").read_text(encoding="utf-8")


def test_each_proof_rule_appears_once_in_what_a_seat_reads(generated: dict[str, str]) -> None:
    problems = []
    for role, phrase in RULES:
        source = _skill("lead") if role == "lead" else _card(role)
        for label, text in (("generated", generated[role]), ("packaged", source)):
            count = text.count(phrase)
            if count != 1:
                problems.append(f"{role}: {phrase!r} appears {count} times in the {label} text")
    assert problems == []


def test_replaced_wording_is_gone(generated: dict[str, str]) -> None:
    found = [(role, old) for role, old in REPLACED if old in generated[role] or old in _card(role)]
    assert found == []


# --- The handback templates ask for the proof, and a validator checks a report against them ---

TEMPLATE_PROOF_LABELS = {
    "implementer": ("Broke on purpose", "Numbers"),
    "reviewer": ("Read back",),
    "verifier": ("Read back",),
    "ux-designer": ("State chart",),
}
# A handback may leave these out when the task does not need them.
OPTIONAL_LABELS = {"ux-designer": ("State chart",)}
FEW_STEPS = 3
LABEL = re.compile(r"^([A-Z][A-Za-z -]*[a-z]):[ \t]*(.*)$")
INLINE_LABEL = re.compile(r"\s{2,}([A-Z][a-z]+):[ \t]*")
GAIN_WORDS = re.compile(r"\b(faster|slower|speed|smaller|larger|size|bytes|cost|latency)\b", re.I)
READ_BACK_NOUNS = re.compile(r"\b(file|record|state|row|page|log|report|table|database)\b", re.I)


def hand_back_labels(role: str) -> list[str]:
    """The labels of the role card's handback, in order, read from the always-loaded core."""
    core = _card(role).split("## Craft", 1)[0]
    section = core.split("## What you hand back", 1)[1]
    if FENCE in section:
        return _labels_of_block(section.split(FENCE + "text\n", 1)[1].split(FENCE, 1)[0])
    order = section.split("Hand back, in this order:", 1)[1].split(". ")[0].strip().rstrip(".")
    entries = [re.split(r"[(,]", entry)[0].strip() for entry in order.split(";")]
    return [entry for entry in entries if not entry.startswith("a table")]


def _labels_of_block(block: str) -> list[str]:
    labels = []
    for line in block.splitlines():
        if line.startswith(("|", "-")) or line[:1].isdigit():
            continue
        match = LABEL.match(line)
        if match:
            labels.append(match.group(1))
            labels += INLINE_LABEL.findall(line)
    return labels


@dataclass(frozen=True)
class Report:
    fields: dict[str, str]
    steps: int

    def value(self, label: str) -> str:
        return self.fields.get(label, "").strip()

    def claims_a_gain(self) -> bool:
        text = " ".join(value for label, value in self.fields.items() if label != "Numbers")
        return GAIN_WORDS.search(text) is not None


def parse_report(text: str) -> Report:
    fields: dict[str, str] = {}
    current = ""
    steps = 0
    for line in text.splitlines():
        steps += bool(re.match(r"\d+\. ", line))
        match = LABEL.match(line)
        if match:
            current = match.group(1)
            fields[current] = match.group(2)
            inline = INLINE_LABEL.split(match.group(2))
            for label, value in zip(inline[1::2], inline[2::2], strict=False):
                fields[label] = value
        elif current:
            fields[current] += "\n" + line
    return Report(fields, steps)


def _none_with_a_reason(value: str) -> bool:
    return len(re.sub(r"^none\W*", "", value, flags=re.I).split()) >= 2


def _names_a_failure_and_a_restore(report: Report) -> bool:
    value = report.value("Broke on purpose")
    if value.lower().startswith("none"):
        return _none_with_a_reason(value)
    return "failed" in value and "restored" in value


def _has_before_and_after_numbers(report: Report) -> bool:
    value = report.value("Numbers")
    if value.lower().startswith("none"):
        return not report.claims_a_gain() and _none_with_a_reason(value)
    return "before" in value and "after" in value and len(re.findall(r"\d+", value)) >= 2


def _read_back_names_something_read(report: Report) -> bool:
    value = report.value("Read back")
    if value.lower().startswith("none"):
        return _none_with_a_reason(value)
    return READ_BACK_NOUNS.search(value) is not None


def _chart_covers_the_flow(report: Report) -> bool:
    if report.steps <= FEW_STEPS:
        return True
    chart = report.value("State chart").lower()
    needed = ("cancel", "timeout", "retry", "twice", "never")
    return all(word in chart for word in needed)


@dataclass(frozen=True)
class ProofCheck:
    role: str
    problem: str
    holds: Callable[[Report], bool]


PROOF_CHECKS = (
    ProofCheck(
        "implementer",
        "Broke on purpose names no failing test and restore",
        _names_a_failure_and_a_restore,
    ),
    ProofCheck(
        "implementer",
        "Numbers lacks before and after, or a gain has none",
        _has_before_and_after_numbers,
    ),
    ProofCheck("reviewer", "Read back names nothing read", _read_back_names_something_read),
    ProofCheck("verifier", "Read back names nothing read", _read_back_names_something_read),
    ProofCheck(
        "ux-designer",
        "State chart is missing or lacks a state a long flow needs",
        _chart_covers_the_flow,
    ),
)


def report_problems(
    role: str, text: str, checks: tuple[ProofCheck, ...] = PROOF_CHECKS
) -> list[str]:
    report = parse_report(text)
    optional = OPTIONAL_LABELS.get(role, ())
    problems = [
        f"missing {label}"
        for label in hand_back_labels(role)
        if label not in report.fields and label not in optional
    ]
    problems += [
        check.problem for check in checks if check.role == role and not check.holds(report)
    ]
    return problems


IMPLEMENTER = """Changed: src/parser.py, one line each on why
Verified: pytest tests/test_parser.py, exit 0, on abc1234
Broke on purpose: flipped the length check in parse(), test_rejects_long_input failed, restored
Numbers: before 412 ms, after 188 ms, same 10k-line input and machine
Not verified: the live tier, no network
Open choices: none
Follow-ups: none
"""
REVIEWER = """Outcome: pass, every acceptance line holds
Checked: abc1234, pytest -n 0, exit 0
Read back: opened the file out/report.json after the run and compared its three keys
Blocking:
- none
Not blocking:
- none
Not checked: the live tier
"""
VERIFIER = """Commit: abc1234   Tools: python 3.12, pytest 8.2
| Check | Command | Exit | Result |
| suite | pytest -n 0 | 0 | pass |
Read back: reread the config file after the restart and found the new key
First failure: none
Also fails on base: none
Earlier findings still present: none
Left behind: none
"""
UX_LONG_FLOW = """Person and task: a shopper paying for an order
Requirements served: R3
State chart: Cart to Paying to Paid. Cancel at Paying returns to Cart. A timeout shows
  "still working" and offers retry. A second click on Pay does nothing, so an order is
  never charged twice.
Flow:
1. Open the cart | sees: items | can: pay
2. Enter a card | sees: form | can: submit, cancel
3. Confirm | sees: summary | can: pay
4. Done | sees: receipt | can: print
States: empty cart, paying, paid, failed
Words: "Pay 24.00"
Options: one page, two pages, recommended one page
Checks: pay twice quickly and see one charge
Gaps: none
"""
UX_SHORT_FLOW = """Person and task: a reader changing the theme
Requirements served: R1
Flow:
1. Open settings | sees: list | can: pick a theme
2. Pick | sees: preview | can: save
States: default, saved
Words: "Save theme"
Options: toggle, menu, recommended toggle
Checks: pick a theme and reload
Gaps: none
"""


def _without(text: str, *starts: str) -> str:
    return "".join(line for line in text.splitlines(keepends=True) if not line.startswith(starts))


def _with(text: str, old: str, new: str) -> str:
    assert old in text
    return text.replace(old, new)


COMPLETE = (
    ("implementer", IMPLEMENTER),
    (
        "implementer",
        _with(
            _with(IMPLEMENTER, "src/parser.py, one", "docs, one"),
            "before 412 ms, after 188 ms, same 10k-line input and machine",
            "none, the change claims no speed, size, or cost gain",
        ),
    ),
    ("reviewer", REVIEWER),
    ("verifier", VERIFIER),
    ("ux-designer", UX_LONG_FLOW),
    ("ux-designer", UX_SHORT_FLOW),
)
INCOMPLETE = (
    ("implementer", _without(IMPLEMENTER, "Broke on purpose")),
    (
        "implementer",
        _with(IMPLEMENTER, "test_rejects_long_input failed, restored", "ran the suite twice"),
    ),
    ("implementer", _without(IMPLEMENTER, "Numbers")),
    ("implementer", _with(IMPLEMENTER, "before 412 ms, after 188 ms", "faster now")),
    (
        "implementer",
        _with(
            _with(IMPLEMENTER, "src/parser.py, one", "src/parser.py, a faster parse loop, one"),
            "before 412 ms, after 188 ms, same 10k-line input and machine",
            "none, the change claims no gain",
        ),
    ),
    ("reviewer", _without(REVIEWER, "Read back")),
    (
        "reviewer",
        _with(
            REVIEWER,
            "opened the file out/report.json after the run and compared its three keys",
            "exit 0",
        ),
    ),
    (
        "reviewer",
        _with(
            REVIEWER,
            "opened the file out/report.json after the run and compared its three keys",
            "none",
        ),
    ),
    ("verifier", _without(VERIFIER, "Read back")),
    (
        "verifier",
        _with(VERIFIER, "reread the config file after the restart and found the new key", "done"),
    ),
    ("ux-designer", _without(UX_LONG_FLOW, "State chart", "  ")),
    ("ux-designer", _with(UX_LONG_FLOW, "Cancel at Paying returns to Cart. ", "")),
    ("ux-designer", _with(UX_LONG_FLOW, "so an order is\n  never charged twice.", "")),
    ("ux-designer", _without(UX_LONG_FLOW, "Person and task")),
)


def test_each_proof_label_is_in_the_role_cards_handback_block() -> None:
    for role, labels in TEMPLATE_PROOF_LABELS.items():
        for label in labels:
            assert label in hand_back_labels(role), (role, label)


@pytest.mark.parametrize(("role", "report"), COMPLETE)
def test_a_complete_report_has_no_problems(role: str, report: str) -> None:
    assert report_problems(role, report) == []


@pytest.mark.parametrize(("role", "report"), INCOMPLETE)
def test_a_report_without_its_proof_has_a_problem(role: str, report: str) -> None:
    assert report_problems(role, report) != []


def _verdicts(checks: tuple[ProofCheck, ...]) -> list[bool]:
    return [bool(report_problems(role, text, checks)) for role, text in (*COMPLETE, *INCOMPLETE)]


def test_flipping_any_validator_comparison_changes_a_verdict() -> None:
    baseline = _verdicts(PROOF_CHECKS)
    assert baseline == [False] * len(COMPLETE) + [True] * len(INCOMPLETE)
    for index, check in enumerate(PROOF_CHECKS):
        flipped = replace(check, holds=lambda report, held=check.holds: not held(report))
        mutant = (*PROOF_CHECKS[:index], flipped, *PROOF_CHECKS[index + 1 :])
        assert _verdicts(mutant) != baseline, check.problem


def test_a_report_missing_a_template_label_is_named() -> None:
    assert report_problems("implementer", _without(IMPLEMENTER, "Follow-ups")) == [
        "missing Follow-ups"
    ]
