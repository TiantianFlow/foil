"""Flow records: stage, advisors, reviewer family, handback, handoff, and closure (F3, F16, F44)."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

from foil import flow
from foil.cli import main
from foil.events import runner_flush
from foil.front import parse_front
from foil.inbox import collect
from foil.journal import note, read_log
from foil.project import foil_root
from foil.store import load_registry
from tests.test_spawn import _commit, _launch, _repo, _set_entries, _set_worktree

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "flow-baseline" / "boards"
AUDIT = Path(__file__).resolve().parents[1] / "scripts" / "board_audit.py"


def _fleet(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, list[dict]]:
    repo = _repo(tmp_path, monkeypatch)
    _commit(repo)
    calls = _launch(monkeypatch)
    for role in ("implementer", "reviewer", "researcher", "architect"):
        _set_worktree(repo, role, False)
    assert main(["seat", "spawn", "lead"]) == 0
    return repo, calls


def _fleet_dir(repo: Path) -> Path:
    return foil_root(repo) / "fleets" / "main"


def _board(repo: Path) -> Path:
    return _fleet_dir(repo) / "board"


def _put(path: Path, text: str, when: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    if when is not None:
        os.utime(path, (when, when))


def _status(repo: Path, *lines: str, state: str = "working") -> None:
    body = "\n".join(["---", "contract: status/v1", f"state: {state}", *lines, "---", ""])
    _put(_board(repo) / "status.md", body)


def _task(repo: Path, name: str, role: str, state: str, subject: str = "", **extra: str) -> None:
    lines = ["---", "contract: task/v1", f"id: {name}", f"owner: {role}", f"state: {state}"]
    lines += [f"{key}: {value}" for key, value in {"subject": subject, **extra}.items() if value]
    _put(_board(repo) / "tasks" / f"{name}.md", "\n".join([*lines, "acceptance: x", "---", ""]))


def _result(
    repo: Path,
    name: str,
    outcome: str,
    subject: str = "",
    finding_class: str = "",
    when: int = 1000,
) -> None:
    lines = [
        "---",
        "contract: result/v1",
        f"task: {name}",
        f"author: {name}-1",
        f"outcome: {outcome}",
    ]
    lines += [
        f"{key}: {value}"
        for key, value in {"subject": subject, "finding_class": finding_class}.items()
        if value
    ]
    _put(_board(repo) / "results" / f"{name}.md", "\n".join([*lines, "---", ""]), when)


def _answer(repo: Path, question: str, stamp: str = "20261201T000000Z") -> None:
    text = (
        "---\ncontract: mail/v1\nfrom: user\nto: lead\ntime: 2026-12-01T00:00:00Z\n---\n"
        f"question: {question}\n\nyes\n"
    )
    _put(_board(repo) / "mail" / "lead" / f"{stamp}-user-0a1b2c3d.md", text)


def _events(repo: Path, kind: str) -> list[dict]:
    return [event for event in read_log(_fleet_dir(repo)) if event["event"] == kind]


def _refused(capsys: pytest.CaptureFixture[str], *args: str) -> str:
    """Run a command that must exit 1 and return its one stderr line."""

    capsys.readouterr()
    assert main(list(args)) == 1
    err = capsys.readouterr().err
    assert err.startswith("foil: ") and err.count("\n") == 1
    return err


def _unchanged(repo: Path, calls: list[dict], before: tuple[dict, int]) -> None:
    """A refused spawn leaves no seat record, no window, and the rotation index as it was."""

    assert load_registry(repo) == before[0]
    assert len(calls) == before[1]


def _snapshot(repo: Path, calls: list[dict]) -> tuple[dict, int]:
    return load_registry(repo), len(calls)


# Stage (R-S2.1)


def test_stage_moves_are_journaled_and_an_unknown_or_skipped_stage_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, calls = _fleet(tmp_path, monkeypatch)
    _status(repo, "stage: explore")
    assert main(["seat", "spawn", "researcher"]) == 0
    _status(repo, "stage: decide")
    assert main(["seat", "spawn", "researcher"]) == 0
    moves = [(event["from"], event["to"]) for event in _events(repo, "stage")]
    assert moves == [("", "explore"), ("explore", "decide")]
    capsys.readouterr()
    assert main(["journal", "--json"]) == 0
    assert '"event": "stage"' in capsys.readouterr().out

    before = _snapshot(repo, calls)
    _status(repo, "stage: build")
    assert "not one of" in _refused(capsys, "seat", "spawn", "researcher")
    _status(repo, "stage: challenge")
    assert "cannot move from decide to challenge" in _refused(capsys, "seat", "spawn", "researcher")
    _unchanged(repo, calls, before)
    assert len(_events(repo, "stage")) == 2

    _status(repo, "stage: explore")
    assert main(["seat", "spawn", "researcher"]) == 0
    assert _events(repo, "stage")[-1]["to"] == "explore"


def test_stage_may_skip_decide_only_for_one_subject_and_no_advisor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, calls = _fleet(tmp_path, monkeypatch)
    _status(repo, "stage: explore")
    assert main(["seat", "spawn", "researcher"]) == 0
    _task(repo, "t1", "implementer", "open", "widget")
    _status(repo, "stage: implement")
    assert main(["seat", "spawn", "implementer"]) == 0

    _task(repo, "t2", "implementer", "open", "gadget")
    assert flow.legal_stage_move("explore", "implement", advisors=False, subjects=2) is False
    assert flow.legal_stage_move("explore", "implement", advisors=True, subjects=1) is False
    assert flow.legal_stage_move("explore", "implement", advisors=False, subjects=1) is True


# Advisors (R-S2.2)


def test_advisor_without_a_passing_result_or_human_waiver_stops_implement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, calls = _fleet(tmp_path, monkeypatch)
    briefs = [
        "advisor_briefs:",
        "  - role: researcher",
        "    task: r1",
        "    state: done",
        "    result: results/r1.md",
        "  - role: architect",
        "    task: a1",
        "    state: open",
    ]
    _status(repo, "stage: decide", *briefs)
    _result(repo, "r1", "pass")
    before = _snapshot(repo, calls)

    assert "advisor architect" in _refused(capsys, "seat", "spawn", "implementer")
    _unchanged(repo, calls, before)
    # The unbriefed advisor itself can still be spawned.
    assert main(["seat", "spawn", "architect"]) == 0

    _status(repo, "stage: implement", *briefs)
    assert "advisor architect" in _refused(capsys, "seat", "spawn", "implementer")

    _result(repo, "a1", "pass")
    _status(
        repo,
        "stage: implement",
        *[line.replace("state: open", "state: done\n    result: results/a1.md") for line in briefs],
    )
    assert main(["seat", "spawn", "implementer"]) == 0


def test_advisor_human_waiver_needs_the_human_s_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, calls = _fleet(tmp_path, monkeypatch)
    waived = [
        "questions:",
        "  - id: skip-architect",
        "    ask: Skip the architect?",
        "    owner: human",
        "advisor_briefs:",
        "  - role: architect",
        "    task: a1",
        "    state: waived",
        "    waiver: skip-architect",
    ]
    _status(repo, "stage: decide", *waived)
    assert "advisor architect" in _refused(capsys, "seat", "spawn", "implementer")
    _answer(repo, "skip-architect")
    assert main(["seat", "spawn", "implementer"]) == 0


def test_advisor_result_that_did_not_pass_does_not_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, calls = _fleet(tmp_path, monkeypatch)
    _status(
        repo,
        "stage: decide",
        "advisor_briefs:",
        "  - role: architect",
        "    task: a1",
        "    state: done",
        "    result: results/a1.md",
    )
    _result(repo, "a1", "fail")
    assert "advisor architect" in _refused(capsys, "seat", "spawn", "implementer")


# Reviewer family (R-S2.3)


def test_same_family_reviewer_is_refused_without_a_trace_and_passes_with_another_family(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, calls = _fleet(tmp_path, monkeypatch)
    _set_entries(repo, "implementer", [("claude", "opus")])
    _set_entries(repo, "reviewer", [("claude", "sonnet")])
    assert main(["seat", "spawn", "implementer"]) == 0
    assert load_registry(repo)["seats"]["implementer-1"]["family"] == "claude"
    before = _snapshot(repo, calls)

    assert "family 'claude'" in _refused(capsys, "seat", "spawn", "reviewer")
    _unchanged(repo, calls, before)

    _set_entries(repo, "reviewer", [("codex", "gpt-6.1-sol")])
    assert main(["seat", "spawn", "reviewer"]) == 0
    seats = load_registry(repo)["seats"]
    assert seats["reviewer-1"]["family"] == "gpt"
    assert seats["implementer-1"]["family"] == "claude"


def test_same_family_reviewer_waiver_and_the_fake_harness(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, calls = _fleet(tmp_path, monkeypatch)
    _set_entries(repo, "implementer", [("claude", "opus")])
    _set_entries(repo, "reviewer", [("claude", "sonnet")])
    assert main(["seat", "spawn", "implementer"]) == 0
    assert "family 'claude'" in _refused(capsys, "seat", "spawn", "reviewer")

    _status(repo, "questions:", "  - id: same-family", "    ask: Same family?", "    owner: human")
    _task(repo, "rv1", "reviewer", "open", "widget", waiver="same-family")
    assert "family 'claude'" in _refused(capsys, "seat", "spawn", "reviewer")
    _answer(repo, "same-family")
    assert main(["seat", "spawn", "reviewer"]) == 0

    _set_entries(repo, "implementer", [("fake", "")])
    _set_entries(repo, "reviewer", [("fake", "")])
    assert main(["seat", "spawn", "implementer"]) == 0
    assert main(["seat", "spawn", "reviewer"]) == 0


def test_same_family_reviewer_family_key_and_inference() -> None:
    assert flow.family_of("codex", "gpt-6.1-sol") == "gpt"
    assert flow.family_of("opencode", "anthropic/claude-sonnet-4-5") == "claude"
    assert flow.family_of("opencode", "openai/gpt-5.5") == "gpt"
    assert flow.family_of("agy", "gemini-4-neon-xhigh") == "gemini"
    assert flow.family_of("router", "group/architect", command="/bin/router") == "router"
    assert flow.family_of("router", "group/architect", declared="Gemini") == "gemini"
    assert flow.family_of("fake", "x") == ""


# Handback (R-S2.4)


def _two_failures(repo: Path, finding_class: str = "scope-drift") -> None:
    for number, name in enumerate(("f1", "f2")):
        _task(repo, name, "reviewer", "done", "widget")
        _result(repo, name, "fail", "widget", finding_class, 1000 + number)


def test_handback_refuses_a_third_round_and_records_it_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, calls = _fleet(tmp_path, monkeypatch)
    _two_failures(repo)
    _task(repo, "t3", "implementer", "open", "widget")
    before = _snapshot(repo, calls)

    assert "2 rounds on 'widget'" in _refused(capsys, "seat", "spawn", "implementer")
    assert "2 rounds on 'widget'" in _refused(capsys, "seat", "spawn", "implementer")
    _unchanged(repo, calls, before)
    assert [(e["subject"], e["finding_class"]) for e in _events(repo, "handback")] == [
        ("widget", "scope-drift")
    ]


def test_handback_counts_each_class_alone_and_an_unclassified_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, _calls = _fleet(tmp_path, monkeypatch)
    _task(repo, "f1", "reviewer", "done", "widget")
    _result(repo, "f1", "fail", "widget", "scope-drift", 1000)
    _task(repo, "f2", "reviewer", "done", "widget")
    _result(repo, "f2", "fail", "widget", "other-class", 1001)
    _task(repo, "t3", "implementer", "open", "widget")
    assert main(["seat", "spawn", "implementer"]) == 0

    _task(repo, "f3", "reviewer", "done", "gadget")
    _result(repo, "f3", "fail", "gadget", "", 1002)
    _task(repo, "f4", "reviewer", "done", "gadget")
    _result(repo, "f4", "fail", "gadget", "", 1003)
    board = _board(repo)
    tasks = flow.read_tasks(board)
    held = flow.held_rounds(board, {}, tasks, flow.read_results(board, tasks))
    assert held == {("gadget", "unclassified"): 2}


def test_handback_advisor_result_or_human_answer_settles_the_subject(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, calls = _fleet(tmp_path, monkeypatch)
    _two_failures(repo)
    _task(repo, "t3", "implementer", "open", "widget")
    assert "2 rounds" in _refused(capsys, "seat", "spawn", "implementer")

    _task(repo, "a1", "architect", "done", "widget")
    _result(repo, "a1", "pass", "widget", "", 2000)
    assert main(["seat", "spawn", "implementer"]) == 0

    _result(repo, "f3", "fail", "widget", "scope-drift", 3000)
    _result(repo, "f4", "fail", "widget", "scope-drift", 3001)
    assert "2 rounds" in _refused(capsys, "seat", "spawn", "implementer")
    _status(
        repo,
        "questions:",
        "  - id: widget-way",
        "    ask: Which way?",
        "    owner: human",
        "    subject: widget",
    )
    _answer(repo, "widget-way", "20261201T000000Z")
    # The answer is dated after the failures that came with it, so the subject is settled.
    os.utime(_board(repo) / "results" / "f3.md", (1, 1))
    os.utime(_board(repo) / "results" / "f4.md", (2, 2))
    assert main(["seat", "spawn", "implementer"]) == 0


def test_handback_refuses_a_reply_in_the_room_of_a_held_round(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, calls = _fleet(tmp_path, monkeypatch)
    assert main(["seat", "spawn", "implementer"]) == 0
    assert main(["seat", "spawn", "reviewer"]) == 0
    capsys.readouterr()
    assert main(["post", "squad", "--members", "implementer-1,reviewer-1"]) == 0
    first = next((_board(repo) / "room").glob("*/*.md"))
    reply = (
        str(first.relative_to(_board(repo).parent.parent.parent.parent)) if False else str(first)
    )
    _two_failures(repo)
    _task(repo, "t3", "implementer", "open", "widget", room=first.parent.name)
    monkeypatch.setenv("FOIL_SEAT_ID", "implementer-1")
    err = _refused(capsys, "post", "--re", reply, "round three")
    assert "2 rounds on 'widget'" in err
    assert main(["post", "--re", reply, "--decline"]) == 0
    monkeypatch.setenv("FOIL_SEAT_ID", "lead")
    assert main(["post", "--re", reply, "--close", "stop"]) == 0


# Handoff (R-S2.5)


def test_handoff_renew_needs_a_renew_or_a_reasoned_renew_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, _calls = _fleet(tmp_path, monkeypatch)
    board, fleet = _board(repo), _fleet_dir(repo)
    _put(board / "handoffs" / "lead.md", "# Lead handoff\n", 1000)
    assert flow.unrenewed_handoffs(board, flow.read_events(fleet)) == ["lead"]
    assert "no renew or renew-skipped" in " ".join(flow.completion_blockers(board, fleet))

    note(fleet, "decision", by="lead", text="renew-skipped: lead", why=" ")
    assert flow.unrenewed_handoffs(board, flow.read_events(fleet)) == ["lead"]
    note(fleet, "decision", by="worker", text="renew-skipped: lead", why="not mine")
    assert flow.unrenewed_handoffs(board, flow.read_events(fleet)) == ["lead"]
    note(fleet, "decision", by="lead", text="renew-skipped: lead", why="the work is done")
    assert flow.unrenewed_handoffs(board, flow.read_events(fleet)) == []


def test_handoff_renew_event_after_the_handoff_clears_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, _calls = _fleet(tmp_path, monkeypatch)
    board, fleet = _board(repo), _fleet_dir(repo)
    _put(board / "handoffs" / "lead.md", "# Lead handoff\n", 1000)
    note(fleet, "renew", seat="implementer-1")
    assert flow.unrenewed_handoffs(board, flow.read_events(fleet)) == ["lead"]
    note(fleet, "renew", seat="lead")
    assert flow.unrenewed_handoffs(board, flow.read_events(fleet)) == []
    _put(board / "handoffs" / "lead.md", "# Lead handoff\n", 4_000_000_000)
    assert flow.unrenewed_handoffs(board, flow.read_events(fleet)) == ["lead"]


def test_handoff_renew_blocks_a_merge_until_it_is_recorded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, _calls = _fleet(tmp_path, monkeypatch)
    _put(_board(repo) / "handoffs" / "lead.md", "# Lead handoff\n", 1000)
    assert "lead handoff has no renew" in _refused(capsys, "fleet", "merge")
    note(_fleet_dir(repo), "decision", by="lead", text="renew-skipped: lead", why="done")
    capsys.readouterr()
    main(["fleet", "merge"])
    assert "handoff" not in capsys.readouterr().err


# Task closure (R-S2.6)


def _drifting_goal(repo: Path) -> None:
    _status(repo, "stage: done", state="done")
    _task(repo, "t1", "implementer", "open", "widget")
    _task(
        repo,
        "t2",
        "implementer",
        "done",
        "gadget",
        result="results/t2.md",
        accepted_at="2026-12-01T00:00:00Z",
    )
    _result(repo, "t1", "pass", "widget")
    _result(repo, "t2", "pass", "gadget")


def _fleet_done_records(repo: Path) -> list[dict]:
    folder = _fleet_dir(repo) / "run" / "lifecycle"
    payloads = [
        json.loads(path.read_text())["payload"]
        for path in folder.glob("*.json")
        if path.name != "baseline.json"
    ]
    return [item for item in payloads if item["event_type"] == "fleet-done"]


def test_task_closure_drift_is_reported_withheld_surfaced_and_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, _calls = _fleet(tmp_path, monkeypatch)
    fleet = _fleet_dir(repo)
    _status(repo, "stage: implement")
    runner_flush(fleet, "between")
    _drifting_goal(repo)

    board = _board(repo)
    assert flow.audit_findings(board, fleet)["pass_open_drift"] == ["t1"]
    runner_flush(fleet, "between")
    assert _fleet_done_records(repo) == []
    items = collect(repo, ["main"], foil_root(repo).name)
    assert [item["kind"] for item in items if item["fleet"] == "main"].count("done") == 0
    assert any("t1" in item["title"] for item in items)
    assert "t1" in _refused(capsys, "fleet", "merge")

    _task(
        repo,
        "t1",
        "implementer",
        "done",
        "widget",
        result="results/t1.md",
        accepted_at="2026-12-01T00:00:00Z",
    )
    assert flow.audit_findings(board, fleet)["pass_open_drift"] == []
    runner_flush(fleet, "between")
    assert len(_fleet_done_records(repo)) == 1
    items = collect(repo, ["main"], foil_root(repo).name)
    assert [item["kind"] for item in items].count("done") == 1
    capsys.readouterr()
    main(["fleet", "merge"])
    assert "t1" not in capsys.readouterr().err


def test_task_closure_a_live_goal_merges_only_at_stage_done(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, _calls = _fleet(tmp_path, monkeypatch)
    _set_entries(repo, "implementer", [("claude", "opus")])
    assert main(["seat", "spawn", "implementer"]) == 0
    assert "stage is not set" in _refused(capsys, "fleet", "merge")
    _status(repo, "stage: implement")
    assert "stage is implement" in _refused(capsys, "fleet", "merge")
    _status(repo, "stage: challenge")
    assert "stage is challenge" in _refused(capsys, "fleet", "merge")
    _status(repo, "stage: done", state="done")
    capsys.readouterr()
    main(["fleet", "merge"])
    assert "stage" not in capsys.readouterr().err


# Aliases (R-S2.7)


def test_alias_names_are_reported_and_a_historical_name_is_no_template(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location("board_audit", AUDIT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    repo, _calls = _fleet(tmp_path, monkeypatch)
    for name, author, outcome in (
        ("t1", "builder-1", "pass"),
        ("t2", "implementer-2", "fail"),
        ("t3", "judge", "pass"),
    ):
        _put(
            _board(repo) / "results" / f"{name}.md",
            f"---\ncontract: result/v1\ntask: {name}\nauthor: {author}\noutcome: {outcome}\n---\n",
        )
    report = module.audit(_board(repo))
    assert report["aliases"] == {"builder": "implementer"}
    assert report["pass_rate_by_template"] == {"implementer": 0.5}
    assert set(report["pass_rate_by_role"]) == {"builder", "implementer", "judge"}
    assert (
        _refused(capsys, "seat", "spawn", "challenger") == "foil: unknown template 'challenger'\n"
    )


# Front matter (R-S2.8)


def test_front_new_fields_fit_the_one_level_grammar_and_a_nested_status_is_refused_whole() -> None:
    text = (
        "---\nstate: working\nstage: implement\nadvisor_briefs:\n"
        "  - role: architect\n    task: a1\n    question: Which?\n    acceptance: a note\n"
        "    result: results/a1.md\n    state: waived\n    waiver: skip\n"
        "questions:\n  - id: skip\n    owner: human\n    subject: widget\n---\n"
    )
    fields = parse_front(text).fields
    assert fields is not None and fields["advisor_briefs"][0]["waiver"] == "skip"
    nested = "---\nstate:\n  stage: implement\n  advisor_briefs:\n    - role: architect\n---\n"
    refused = parse_front(nested)
    assert refused.fields is None and refused.raw is not None


def test_a_refused_status_leaves_the_flow_gates_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, _calls = _fleet(tmp_path, monkeypatch)
    _put(_board(repo) / "status.md", "---\nstate:\n  stage: build\n---\n")
    assert main(["seat", "spawn", "implementer"]) == 0


# Slice 0 fixture boards


EXPECTED = {
    "skipped-stage": "stage_findings",
    "missing-advisor": "missing_advisors",
    "two-failed-rounds": "rounds_without_handback",
    "same-family-reviewer": "same_family_reviewers",
    "handoff-without-renew": "handoffs_without_renew",
    "pass-open-drift": "pass_open_drift",
}


def _replace(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8")


def _append(path: Path, line: str) -> None:
    with path.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def _fix(name: str, board: Path, run: Path) -> None:
    if name == "skipped-stage":
        steps = (("explore", "decide"), ("decide", "implement"), ("implement", "challenge"))
        (run / "journal.log").write_text(
            "".join(
                json.dumps(
                    {
                        "event": "stage",
                        "from": old,
                        "n": number,
                        "time": f"2026-01-02T03:0{number}:00Z",
                        "to": new,
                    }
                )
                + "\n"
                for number, (old, new) in enumerate(steps, start=1)
            ),
            encoding="utf-8",
        )
    elif name == "missing-advisor":
        _put(
            board / "results" / "a1.md",
            "---\ncontract: result/v1\ntask: a1\nauthor: arch-1\noutcome: pass\n---\n",
        )
        _replace(board / "status.md", "state: open", "state: done\n    result: results/a1.md")
    elif name == "two-failed-rounds":
        _append(
            run / "journal.log",
            json.dumps(
                {
                    "event": "handback",
                    "finding_class": "scope-drift",
                    "n": 2,
                    "subject": "widget",
                    "time": "2026-01-02T03:06:00Z",
                }
            ),
        )
    elif name == "same-family-reviewer":
        text = (run / "registry.json").read_text(encoding="utf-8")
        marker = text.rindex("same-model")
        (run / "registry.json").write_text(
            text[:marker] + "other-model" + text[marker + 10 :], encoding="utf-8"
        )
    elif name == "handoff-without-renew":
        _append(
            run / "journal.log",
            json.dumps({"event": "renew", "n": 3, "seat": "lead", "time": "2099-01-01T00:00:00Z"}),
        )
    else:
        for task in ("t1", "t2"):
            _replace(
                board / "tasks" / f"{task}.md",
                "state: open" if task == "t1" else "state: doing",
                "state: done",
            )


@pytest.mark.parametrize("name", list(EXPECTED))
def test_fixture_boards_flag_their_finding_and_a_fix_clears_only_that_finding(
    name: str, tmp_path: Path
) -> None:
    fleet = tmp_path / "fleet"
    shutil.copytree(FIXTURES / name, fleet)
    board, run = fleet / "board", fleet / "run"
    run.mkdir(exist_ok=True)

    def found() -> set[str]:
        return {key for key, value in flow.audit_findings(board, fleet).items() if value}

    assert found() == {EXPECTED[name]}
    _fix(name, board, run)
    assert found() == set()


# A whole goal (R-S2.8)


def test_a_goal_with_a_squad_a_failed_round_a_renew_and_a_closed_task_ends_clean(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, _calls = _fleet(tmp_path, monkeypatch)
    fleet, board = _fleet_dir(repo), _board(repo)
    _set_entries(repo, "implementer", [("codex", "gpt-6.1-sol")])
    _set_entries(repo, "reviewer", [("claude", "opus")])
    _status(repo, "stage: explore")
    runner_flush(fleet, "between")
    for stage, template in (
        ("explore", "researcher"),
        ("decide", "researcher"),
        ("implement", "implementer"),
    ):
        _status(repo, f"stage: {stage}")
        assert main(["seat", "spawn", template]) == 0
    assert main(["seat", "spawn", "reviewer"]) == 0

    _task(repo, "i1", "implementer", "doing", "widget")
    _task(repo, "rv1", "reviewer", "doing", "widget")
    _result(repo, "rv1", "fail", "widget", "missing-test", 1000)
    _result(repo, "i1", "pass", "widget", "", 1001)

    session = load_registry(repo)["seats"]["lead"]["session_id"]
    _put(board / "handoffs" / "lead.md", "# Lead handoff\n")
    assert main(["seat", "renew", "lead"]) == 0
    assert load_registry(repo)["seats"]["lead"]["session_id"] != session

    _status(repo, "stage: challenge")
    assert main(["seat", "spawn", "researcher"]) == 0
    for name, role in (("i1", "implementer"), ("rv1", "reviewer")):
        accepted = {"result": f"results/{name}.md", "accepted_at": "2026-12-01T00:00:00Z"}
        _task(repo, name, role, "done", "widget", **accepted)
    _result(repo, "rv1", "pass", "widget", "", 1002)
    _status(repo, "stage: done", state="done")
    runner_flush(fleet, "between")

    moves = [(event["from"], event["to"]) for event in _events(repo, "stage")]
    assert moves == [
        ("", "explore"),
        ("explore", "decide"),
        ("decide", "implement"),
        ("implement", "challenge"),
    ]
    assert [event["seat"] for event in _events(repo, "renew")] == ["lead"]
    assert not any(flow.audit_findings(board, fleet).values())
    assert flow.completion_blockers(board, fleet) == []
    assert len(_fleet_done_records(repo)) == 1
