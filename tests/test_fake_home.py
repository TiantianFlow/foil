"""The stand-in keeps the store it was launched with."""

from __future__ import annotations

import io
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.harness.foil_fake import main

_ROOT = Path(__file__).resolve().parents[1]


def _launch(launch: Path, later: Path, body: str) -> subprocess.CompletedProcess[str]:
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": os.environ.get("HOME", str(launch)),
        "FOIL_HOME": "relative-store",
        "FOIL_PROJECT": "project-key",
        "FOIL_FLEET": "main",
        "LAUNCH": str(launch),
        "LATER": str(later),
        "PYTHONPATH": os.pathsep.join((str(_ROOT / "src"), str(_ROOT))),
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    return subprocess.run(
        [sys.executable, "-c", body],
        cwd=launch,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_a_relative_home_stays_the_launch_store_after_cwd_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    launch = tmp_path / "launch"
    later = tmp_path / "later"
    launch.mkdir()
    later.mkdir()
    done = _launch(
        launch,
        later,
        """
import os
from pathlib import Path

os.chdir(os.environ["LAUNCH"])
import tests.harness.script as script

os.chdir(os.environ["LATER"])
found = script.fleet_root("New for lead (1):\\n")
expected = (
    Path(os.environ["LAUNCH"]).resolve()
    / "relative-store"
    / "projects"
    / "project-key"
    / "fleets"
    / "main"
)
assert found == expected, found
""",
    )
    assert done.returncode == 0, done.stderr


def test_a_cold_fallback_uses_the_launch_store_the_product_already_resolved(
    tmp_path: Path,
) -> None:
    launch = tmp_path / "launch"
    later = tmp_path / "later"
    launch.mkdir()
    later.mkdir()
    done = _launch(
        launch,
        later,
        """
import os
from pathlib import Path

os.chdir(os.environ["LAUNCH"])
import tests.harness.script as script
from foil.project import store_root

expected = (
    Path(os.environ["LAUNCH"]).resolve()
    / "relative-store"
    / "projects"
    / "project-key"
    / "fleets"
    / "main"
)
product = store_root() / "projects" / "project-key" / "fleets" / "main"
os.chdir(os.environ["LATER"])
harness = script.fleet_root("New for lead (1):\\n")
assert product == expected, product
assert harness == expected, harness
""",
    )
    assert done.returncode == 0, done.stderr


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
