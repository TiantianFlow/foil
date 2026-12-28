"""run/status.log records status.md changes and never stops a runner."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from foil.errors import FoilError
from foil.project import foil_root
from foil.statuslog import read_lines, record
from tests.test_mail_board_ops import _repo
from tests.test_room_post import _fleet, _seat

_STATUS = """---
contract: status/v1
state: working
updated: 2026-12-01T12:00:00Z
title: "Ship the CSV export"
now: "Reviewing the export"
questions: []
---
## Mandate
Done when: the export ships.
"""


def _fleet_dir(repo: Path) -> Path:
    return foil_root(repo) / "fleets" / "main"


def test_record_writes_one_line_and_skips_a_duplicate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    fleet = _fleet_dir(repo)
    (fleet / "board" / "status.md").write_text(_STATUS, encoding="utf-8")
    record(fleet)
    record(fleet)
    lines = read_lines(fleet)
    assert len(lines) == 1
    assert lines[0]["title"] == "Ship the CSV export"
    assert lines[0]["state"] == "working"
    log = fleet / "run" / "status.log"
    assert log.is_file()
    assert oct(log.stat().st_mode & 0o777) == "0o600"


def test_two_processes_do_not_duplicate_a_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    fleet = _fleet_dir(repo)
    (fleet / "board" / "status.md").write_text(_STATUS, encoding="utf-8")
    pids = []
    for _ in range(2):
        pid = os.fork()
        if pid == 0:
            record(fleet)
            os._exit(0)
        pids.append(pid)
    for pid in pids:
        os.waitpid(pid, 0)
    assert len(read_lines(fleet)) == 1


def test_rotation_keeps_one_previous_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    fleet = _fleet_dir(repo)
    status = fleet / "board" / "status.md"
    for index in range(400):
        status.write_text(
            _STATUS.replace("Reviewing the export", f"Step {index} " + ("x" * 180)),
            encoding="utf-8",
        )
        record(fleet)
    run = fleet / "run"
    assert (run / "status.log").is_file()
    assert (run / "status.log").stat().st_size <= 64 * 1024
    if (run / "status.log.1").is_file():
        assert (run / "status.log.1").stat().st_size <= 64 * 1024 + 2048


def test_a_symlink_log_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _repo(tmp_path, monkeypatch)
    fleet = _fleet_dir(repo)
    (fleet / "board" / "status.md").write_text(_STATUS, encoding="utf-8")
    target = tmp_path / "outside.log"
    target.write_text("", encoding="utf-8")
    log = fleet / "run" / "status.log"
    log.symlink_to(target)
    with pytest.raises(FoilError):
        record(fleet)
    assert target.read_text(encoding="utf-8") == ""


def test_credential_text_is_blanked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _repo(tmp_path, monkeypatch)
    fleet = _fleet_dir(repo)
    (fleet / "board" / "status.md").write_text(
        _STATUS.replace("Ship the CSV export", "sk-abcdefghijklmnop"),
        encoding="utf-8",
    )
    record(fleet)
    lines = read_lines(fleet)
    assert lines[0]["title"] == ""
    raw = (fleet / "run" / "status.log").read_text(encoding="utf-8")
    assert "sk-abcdefghijklmnop" not in raw


def test_a_failing_write_does_not_stop_record_caller(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    fleet = _fleet_dir(repo)
    (fleet / "board" / "status.md").write_text(_STATUS, encoding="utf-8")
    from foil.runner import Runner

    runner = Runner.__new__(Runner)
    runner.board = fleet / "board"

    def boom(_fleet: Path) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("foil.statuslog.record", boom)
    runner._status_log()


def test_a_joined_lead_command_writes_a_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    seat = _seat("lead", window="")
    seat["state"] = "joined"
    _fleet(repo, seat)
    fleet = _fleet_dir(repo)
    (fleet / "board" / "status.md").write_text(_STATUS, encoding="utf-8")
    from foil.joined import notice

    notice(repo)
    assert len(read_lines(fleet)) == 1
    payload = json.loads((fleet / "run" / "status.log").read_text(encoding="utf-8").splitlines()[0])
    assert payload["now"] == "Reviewing the export"


def test_joined_brief_and_inbox_do_not_write_the_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    seat = _seat("lead", window="")
    seat["state"] = "joined"
    _fleet(repo, seat)
    fleet = _fleet_dir(repo)
    (fleet / "board" / "status.md").write_text(_STATUS, encoding="utf-8")
    from foil.cli import main
    from foil.joined import notice

    notice(repo, record_status=False)
    assert read_lines(fleet) == []
    capsys.readouterr()
    assert main(["brief"]) == 0
    assert main(["inbox"]) == 0
    assert not (fleet / "run" / "status.log").exists()
    assert not (fleet / "run" / "status.lock").exists()
