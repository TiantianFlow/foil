"""Capture the flow baseline's board_audit output again, in one command.

Run it from the repository root after scripts/board_audit.py changes:

    python3 tests/flow_baseline_capture.py foil=BOARD makefun=BOARD opendesign=BOARD \
        seedance=BOARD hermes=BOARD

Each BOARD is the board folder of the audited fleet. The five boards are live
and keep changing, so a historical record is what board_audit said on that board
at its "captured_at" time and cannot be reproduced later. The six fixture boards
are frozen and reproduce exactly. The command rewrites

- boards/<name>/audit.json for the six fixture boards,
- the "audit" of each fixture in manifest.json, and
- the "captured_at", "audit" and "grown_since_audit_document" of historical/<label>.json,

all under tests/fixtures/flow-baseline/. Only labels go into the saved files.
The board paths are read and never written. tests/test_flow_baseline.py imports
audit_fixture to check the saved fixture output against a fresh run.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "tests" / "fixtures" / "flow-baseline"
AUDIT_SCRIPT = ROOT / "scripts" / "board_audit.py"
LABELS = ("foil", "makefun", "opendesign", "seedance", "hermes")
FIXED_MTIME = 1_000_000


def _run_board_audit(board: Path, *, cwd: Path | None = None) -> dict:
    result = subprocess.run(
        [sys.executable, str(AUDIT_SCRIPT), str(board), "--json"],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    (report,) = json.loads(result.stdout)
    return report


def audit_fixture(fixture: Path, scratch: Path) -> dict:
    """board_audit output for a fixture, copied with one modification time.

    The script orders results by modification time and then by file name. A
    checkout gives every file its own time, so the copy gets one and the order
    comes from the names. The script runs inside the copy, so its "board" field
    is the relative name "board".
    """

    shutil.copytree(fixture / "board", scratch / "board")
    if (fixture / "run").is_dir():
        shutil.copytree(fixture / "run", scratch / "run")
    for path in scratch.rglob("*"):
        os.utime(path, (FIXED_MTIME, FIXED_MTIME))
    return _run_board_audit(Path("board"), cwd=scratch)


def grown_since_audit_document(audit: dict, document: dict) -> dict:
    """The factory-flow audit's figures that the board's audit no longer shows."""

    grown = {}
    for key, value in document.items():
        if key == "pass_rate_by_role":
            changed = {
                role: audit[key][role] for role, rate in value.items() if audit[key][role] != rate
            }
            if changed:
                grown[key] = changed
        elif audit[key] != value:
            grown[key] = audit[key]
    return grown


def _write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def capture_fixtures() -> None:
    manifest_path = BASELINE / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as scratch:
        for entry in manifest["fixtures"]:
            fixture = ROOT / entry["path"]
            entry["audit"] = audit_fixture(fixture, Path(scratch) / entry["name"])
            _write_json(fixture / "audit.json", entry["audit"])
    _write_json(manifest_path, manifest)


def capture_historical(boards: dict[str, Path]) -> None:
    aliases = json.loads((BASELINE / "baseline.json").read_text(encoding="utf-8"))["aliases"]
    for label, board in boards.items():
        path = BASELINE / "historical" / f"{label}.json"
        record = json.loads(path.read_text(encoding="utf-8"))
        audit = {**_run_board_audit(board), "board": label}
        unmapped = sorted(set(audit["pass_rate_by_role"]) - set(aliases))
        if unmapped:
            raise SystemExit(f"{label}: roles with no entry in baseline.json aliases: {unmapped}")
        record["audit"] = audit
        record["captured_at"] = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        record["grown_since_audit_document"] = grown_since_audit_document(
            audit, record["factory_flow_audit"]
        )
        ordered = {"board": record.pop("board"), "captured_at": record.pop("captured_at"), **record}
        _write_json(path, ordered)


def main(arguments: list[str]) -> int:
    boards = {}
    for argument in arguments:
        label, _, folder = argument.partition("=")
        boards[label] = Path(folder)
    if sorted(boards) != sorted(LABELS) or not all(path.is_dir() for path in boards.values()):
        print("usage: flow_baseline_capture.py " + " ".join(f"{name}=BOARD" for name in LABELS))
        return 2
    capture_fixtures()
    capture_historical(boards)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
