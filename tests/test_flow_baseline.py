"""Slice 0 of the flow redesign: the baseline that later slices are measured against.

The files under tests/fixtures/flow-baseline/ record what Foil 0.7.5 generates
and what scripts/board_audit.py reports, so each later slice can show a before
and an after:

- baseline.json holds the byte count of every generated seat core, and the
  explicit map from the role names of five audited fleets to packaged personas.
- historical/ holds the sanitized board_audit output of those five fleets at the UTC time
  each record says it was captured. The boards are live, so the records are snapshots and
  nothing here claims to reproduce them from a board later.
- boards/ holds one synthetic board for each flow failure the audit found, with
  the board_audit output it gives today and the finding that slice 2 must raise.

Removing the fixtures while keeping this file makes every test here fail.
"""

from __future__ import annotations

import getpass
import importlib.util
import json
import os
import re
import socket
import subprocess
from datetime import datetime
from importlib.resources import files
from pathlib import Path

import pytest

from foil import __version__
from tests.flow_baseline_capture import audit_fixture
from tests.sections import placement_for

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "tests" / "fixtures" / "flow-baseline"
AUDIT_SCRIPT = ROOT / "scripts" / "board_audit.py"

PACKAGED_PERSONAS = (
    "architect",
    "documentation-writer",
    "domain-designer",
    "implementer",
    "lead",
    "memory-curator",
    "requirements-analyst",
    "researcher",
    "reviewer",
    "role-designer",
    "ux-designer",
    "verifier",
)
NON_LEAD_PERSONAS = tuple(name for name in PACKAGED_PERSONAS if name != "lead")
SEAT_KINDS = ("launched lead", "joined lead", *NON_LEAD_PERSONAS, "master", "operator")
LABELS = ("foil", "makefun", "opendesign", "seedance", "hermes")
FIXTURE_FINDINGS = {
    "skipped-stage": "stage_findings",
    "missing-advisor": "missing_advisors",
    "two-failed-rounds": "rounds_without_handback",
    "same-family-reviewer": "same_family_reviewers",
    "handoff-without-renew": "handoffs_without_renew",
    "pass-open-drift": "pass_open_drift",
}
ALIAS_BASES = ("packaged", "registry", "task-owner", "name", "none")


def _load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _board_audit_module():
    spec = importlib.util.spec_from_file_location("board_audit", AUDIT_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


# Sizes


def measure_seat_sizes(repo: Path) -> dict[str, dict[str, int]]:
    """UTF-8 byte counts of each generated seat core, without machine paths or the version.

    "core" is what N10 measures: the always-loaded instruction text. "launch"
    is the file a spawned seat reads, and "sections" is the total of its
    on-demand section files. The store, project, fleet and repository paths and
    the Foil version are replaced by fixed tokens first, so the counts do not
    change with where the test runs or with a version bump.
    """

    from foil.lifecycle import _instruction, _skill_parts, _write_instruction
    from foil.master import charter_text
    from foil.presets import DEFAULT_ROLES, load_template
    from foil.roster_ops import add_template
    from foil.store import fleet_dir

    fleet = fleet_dir(repo).resolve()
    replacements = [
        (str(fleet), "<fleet>"),
        (str(fleet.parent.parent), "<project>"),
        (str(Path(os.environ["FOIL_HOME"]).resolve()), "<home>"),
        (str(repo), "<repo>"),
        (__version__, "<version>"),
    ]

    def normalized(text: str) -> str:
        for old, new in replacements:
            text = text.replace(old, new)
        assert not re.search(r"/(?:private|tmp|var|Users|Volumes|home)/", text)
        return text

    board = fleet / "board"

    def seat_sizes(seat: str, role: str, *, joined: bool, task: Path) -> dict[str, int]:
        template = load_template(repo, role)
        kind = "joined" if joined else "own" if role == "lead" else "checkout"
        placement = placement_for(repo, seat, kind)
        core = _instruction(repo, seat, template, restarted=False, placement=placement)
        if joined:
            launched = _write_instruction(
                repo, seat, template, restarted=False, placement=placement
            )
        else:
            launched = _write_instruction(
                repo,
                seat,
                template,
                restarted=False,
                placement=placement,
                first_launch=True,
                task=task,
                system=True,
            )
        _, sections = _skill_parts(repo, seat, role == "lead", joined)
        return {
            "core": len(normalized(core).encode()),
            "launch": len(normalized(launched.read_text(encoding="utf-8")).encode()),
            "sections": sum(len(normalized(body).encode()) for body in sections.values()),
        }

    lead_task = board / "mail" / "lead" / "20260101T000000Z-user-01234567.md"
    sizes = {
        "launched lead": seat_sizes("lead", "lead", joined=False, task=lead_task),
        "joined lead": seat_sizes("lead", "lead", joined=True, task=lead_task),
    }
    for role in NON_LEAD_PERSONAS:
        if role not in DEFAULT_ROLES:
            add_template(repo, role)
        seat = f"{role}-1"
        task = board / "mail" / seat / "20260101T000000Z-lead-01234567.md"
        sizes[role] = seat_sizes(seat, role, joined=False, task=task)
    sizes["master"] = {"core": len(charter_text().encode())}
    operator = files("foil").joinpath("defaults", "skills", "operator.md")
    sizes["operator"] = {"core": len(operator.read_bytes())}
    return {kind: sizes[kind] for kind in SEAT_KINDS}


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    from foil.lifecycle import init_project

    toplevel = tmp_path.resolve()
    subprocess.run(["git", "-C", str(toplevel), "init", "--quiet"], check=True, capture_output=True)
    monkeypatch.chdir(toplevel)
    init_project(str(toplevel))
    return toplevel


def test_sizes_and_aliases_cover_every_seat_kind_in_the_075_record(repo: Path) -> None:
    """baseline.json is the Foil 0.7.5 record and is never rewritten.

    Slice 1 changed what the generator writes, so today's sizes are no longer
    that record's sizes. The test checks that the record still names every seat
    kind with the same measures, and that the generator still measures them all.
    """

    baseline = _load_json(BASELINE / "baseline.json")
    assert baseline["foil_version"] == "0.7.5"
    assert list(baseline["sizes"]) == list(SEAT_KINDS)

    measured = measure_seat_sizes(repo)
    assert list(measured) == list(SEAT_KINDS)
    for kind, sizes in measured.items():
        print(f"{kind:24s} " + " ".join(f"{name}={count:6d}" for name, count in sizes.items()))
        assert set(sizes) == set(baseline["sizes"][kind]), kind
        assert all(count > 0 for count in sizes.values()), kind


def test_sizes_and_aliases_map_every_audited_role_explicitly() -> None:
    baseline = _load_json(BASELINE / "baseline.json")
    aliases = baseline["aliases"]
    audited: dict[str, set[str]] = {}
    for label in LABELS:
        record = _load_json(BASELINE / "historical" / f"{label}.json")
        for role in record["audit"]["pass_rate_by_role"]:
            audited.setdefault(role, set()).add(label)

    assert set(aliases) == set(audited)
    for role, alias in aliases.items():
        assert set(alias) <= {"persona", "basis", "template", "boards"}, role
        assert alias["persona"] is None or alias["persona"] in PACKAGED_PERSONAS, role
        assert alias["basis"] in ALIAS_BASES, role
        assert (alias["persona"] is None) == (alias["basis"] == "none"), role
        assert set(alias["boards"]) == audited[role], role
        assert alias["boards"] == sorted(alias["boards"]), role
        if alias["basis"] == "packaged":
            assert alias["persona"] == role


# Failure-mode fixture boards


def _assert_records(fresh: dict, saved: dict) -> None:
    """Every field a historical baseline saved is unchanged. A later slice may add fields."""

    assert saved, "a saved audit is empty"
    for key, value in saved.items():
        assert fresh[key] == value, key


def _fixture_records(fixture: Path, folder: str) -> list[dict[str, str]]:
    front = _board_audit_module().front
    return [front(path) for path in sorted((fixture / "board" / folder).glob("*.md"))]


def _journal(fixture: Path) -> list[dict]:
    path = fixture / "run" / "journal.log"
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def _status(fixture: Path) -> dict[str, str]:
    return _board_audit_module().front(fixture / "board" / "status.md")


def _exhibits_skipped_stage(fixture: Path) -> None:
    transitions = [
        (event["from"], event["to"]) for event in _journal(fixture) if event["event"] == "stage"
    ]
    assert transitions == [("explore", "challenge")]
    assert _status(fixture)["stage"] == "challenge"


def _exhibits_missing_advisor(fixture: Path) -> None:
    status_text = (fixture / "board" / "status.md").read_text(encoding="utf-8")
    assert _status(fixture)["stage"] == "implement"
    assert re.search(r"- role: architect\n\s+task: a1\n\s+state: open\n", status_text)
    assert not (fixture / "board" / "results" / "a1.md").exists()
    owners = {record["owner"] for record in _fixture_records(fixture, "tasks")}
    assert "implementer" in owners


def _exhibits_two_failed_rounds(fixture: Path) -> None:
    failed_classes = [
        (record["subject"], record["finding_class"])
        for record in _fixture_records(fixture, "results")
        if record["outcome"] == "fail"
    ]
    assert len(failed_classes) == 2 and len(set(failed_classes)) == 1
    third_round = [
        record
        for record in _fixture_records(fixture, "tasks")
        if record["state"] == "open" and record["subject"] == failed_classes[0][0]
    ]
    assert third_round
    assert all(event["event"] != "handback" for event in _journal(fixture))
    assert list((fixture / "board" / "room").glob("*/*.md"))


def _exhibits_same_family_reviewer(fixture: Path) -> None:
    seats = _load_json(fixture / "run" / "registry.json")["seats"]
    by_template = {seat["template"]: seat for seat in seats.values()}
    implementer, reviewer = by_template["implementer"], by_template["reviewer"]
    assert implementer["model"]
    assert implementer["harness"] == reviewer["harness"]
    assert implementer["model"] == reviewer["model"]


def _exhibits_handoff_without_renew(fixture: Path) -> None:
    assert (fixture / "board" / "handoffs" / "lead.md").is_file()
    events = {event["event"] for event in _journal(fixture)}
    assert not events & {"renew", "renew_skipped"}


def _exhibits_pass_open_drift(fixture: Path) -> None:
    assert _status(fixture)["state"] == "done"
    passed = {
        record["task"]
        for record in _fixture_records(fixture, "results")
        if record["outcome"] == "pass"
    }
    stale = [
        record["id"]
        for record in _fixture_records(fixture, "tasks")
        if record["state"] in ("open", "doing") and record["id"] in passed
    ]
    assert stale == ["t1", "t2"]


EXHIBITS = {
    "skipped-stage": _exhibits_skipped_stage,
    "missing-advisor": _exhibits_missing_advisor,
    "two-failed-rounds": _exhibits_two_failed_rounds,
    "same-family-reviewer": _exhibits_same_family_reviewer,
    "handoff-without-renew": _exhibits_handoff_without_renew,
    "pass-open-drift": _exhibits_pass_open_drift,
}


def test_fixtures_manifest_declares_each_board_and_the_finding_slice_2_must_raise() -> None:
    manifest = _load_json(BASELINE / "manifest.json")
    assert manifest["foil_version"] == _load_json(BASELINE / "baseline.json")["foil_version"]
    entries = {entry["name"]: entry for entry in manifest["fixtures"]}
    assert list(entries) == list(FIXTURE_FINDINGS)
    for name, finding in FIXTURE_FINDINGS.items():
        entry = entries[name]
        assert set(entry) == {"name", "path", "failure_mode", "audit", "slice_2_finding"}, name
        assert entry["path"] == f"tests/fixtures/flow-baseline/boards/{name}"
        assert entry["slice_2_finding"] == finding
        assert entry["failure_mode"].strip()
        assert (ROOT / entry["path"] / "board").is_dir()


@pytest.mark.parametrize("name", list(FIXTURE_FINDINGS))
def test_fixtures_board_exhibits_its_failure_and_matches_its_saved_audit(
    name: str, tmp_path: Path
) -> None:
    fixture = BASELINE / "boards" / name
    EXHIBITS[name](fixture)

    fresh = audit_fixture(fixture, tmp_path / "copy")
    saved = _load_json(fixture / "audit.json")
    assert saved
    assert fresh == saved
    entries = {entry["name"]: entry for entry in _load_json(BASELINE / "manifest.json")["fixtures"]}
    assert entries[name]["audit"] == saved


# Five audited boards


def _expected_audit_fields(record: dict) -> dict:
    """The factory-flow audit's figures, moved to today's where a live board has grown since."""

    document = record["factory_flow_audit"]
    grown = record["grown_since_audit_document"]
    expected = {**document, **grown}
    expected["pass_rate_by_role"] = {
        **document.get("pass_rate_by_role", {}),
        **grown.get("pass_rate_by_role", {}),
    }
    return expected


@pytest.mark.parametrize("label", LABELS)
def test_historical_audit_keeps_the_counts_of_the_factory_flow_audit(
    label: str, tmp_path: Path
) -> None:
    record = _load_json(BASELINE / "historical" / f"{label}.json")
    audit = record["audit"]
    assert audit["board"] == label
    captured_at = datetime.strptime(record["captured_at"], "%Y-%m-%dT%H:%M:%SZ")
    assert captured_at.year >= 2026
    fresh = audit_fixture(BASELINE / "boards" / "pass-open-drift", tmp_path / "copy")
    # A saved record is a snapshot. A later slice may add keys after the ones it has.
    assert list(audit) == list(fresh)[: len(audit)], "capture again with the capture command"

    document = record["factory_flow_audit"]
    grown = record["grown_since_audit_document"]
    assert set(grown) <= set(document)
    expected = _expected_audit_fields(record)
    document_rates = expected.pop("pass_rate_by_role")
    _assert_records(audit, expected)
    for role, rate in document_rates.items():
        assert audit["pass_rate_by_role"][role] == rate, role
    # A question that was answered leaves the count, so open_questions can fall.
    for key in ("tasks", "results", "results_without_subject"):
        assert audit[key] >= document[key], key
    for outcome, count in document["outcomes"].items():
        assert audit["outcomes"][outcome] >= count, outcome
    assert sum(audit["outcomes"].values()) == audit["results"]


# Publish safety


def test_baseline_files_name_no_private_path_address_host_or_secret() -> None:
    baseline_files = [path for path in BASELINE.rglob("*") if path.is_file()]
    assert baseline_files
    private_words = {socket.gethostname().split(".")[0].lower(), getpass.getuser().lower()}
    private_words = {word for word in private_words if len(word) >= 4}
    patterns = [
        re.compile(r"/(?:Users|Volumes|home|private|tmp|var)/"),
        re.compile(r"[A-Za-z]:[\\/]"),
        re.compile(r"[\w.+-]+@[\w-]+\.[A-Za-z]{2,}"),
        re.compile(r"[a-z][a-z0-9+.-]*://"),
        re.compile(r"-----BEGIN"),
        re.compile(r"(?i)(?:api[-_]?key|secret|token|pass(?:word|wd))\s*[:=]"),
    ]
    offenders = []
    for path in baseline_files:
        text = path.read_text(encoding="utf-8")
        relative = path.relative_to(ROOT).as_posix()
        for pattern in patterns:
            if pattern.search(text):
                offenders.append(f"{relative}: {pattern.pattern}")
        for word in private_words:
            if word in text.lower():
                offenders.append(f"{relative}: {word}")
    assert offenders == []


def test_baseline_files_stay_out_of_docs() -> None:
    assert BASELINE.relative_to(ROOT).parts[0] == "tests"
    assert not [path for path in (ROOT / "docs").rglob("*") if "flow-baseline" in path.name]
