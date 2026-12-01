"""The stand-in keeps the store it was launched with."""

from __future__ import annotations

import io
from pathlib import Path

import pytest

from tests.harness.foil_fake import main
from tests.harness.script import fleet_root


def test_a_relative_home_stays_the_launch_store_after_cwd_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    launch = tmp_path / "launch"
    later = tmp_path / "later"
    launch.mkdir()
    later.mkdir()
    expected = (
        (launch / "relative-store").resolve()
        / "projects"
        / "project-key"
        / "fleets"
        / "main"
    )
    monkeypatch.chdir(launch)
    monkeypatch.setenv("FOIL_HOME", "relative-store")
    monkeypatch.setenv("FOIL_PROJECT", "project-key")
    monkeypatch.setenv("FOIL_FLEET", "main")
    # The launch resolves the relative home. A later directory change must not move it.
    assert fleet_root("New for lead (1):\n") == expected
    monkeypatch.chdir(later)
    assert fleet_root("New for lead (1):\n") == expected


def test_an_empty_home_refuses_a_master_turn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("FOIL_HOME", "   ")
    monkeypatch.setenv("FOIL_MASTER", "1")
    monkeypatch.delenv("FOIL_SEAT_ID", raising=False)
    monkeypatch.setattr(
        "sys.argv",
        ["foil-fake", "--session", "session-1", "New for master (0):\n"],
    )
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    with pytest.raises(SystemExit, match="foil-fake: the prompt names no instruction file"):
        main()
    assert capsys.readouterr().out == ""
    assert not (tmp_path / "master").exists()
