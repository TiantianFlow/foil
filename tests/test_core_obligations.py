"""Slice 3: every obligation of a seat has one home, its always-loaded core (F24).

tests/fixtures/core-obligations.txt lists each sentence a core carries, with the seat kinds that
carry it. A sentence that leaves a core, or moves to an on-demand section, is an edit to that
file, so a reviewer sees the move.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.obligations import (
    ALL_KINDS,
    Rendered,
    read_fixture,
    render_all,
    scope_kinds,
)
from tests.conftest import _HARNESSES, _which_without_real_agy
from tests.test_proof_contracts import hand_back_labels

OBLIGATION_HEADING = re.compile(
    r"^#{1,6}\s+(What you own|What you do not own|Rules|What you hand back)\b", re.M
)
# What each handback check fails a field for, as words the core must carry.
PROOF_WORDS = {
    "implementer": ("a test fails", "restore", "before and after"),
    "reviewer": ("read back",),
    "verifier": ("read back",),
    "ux-designer": ("cancel", "timeout", "retry", "twice", "never"),
}
PROOF_LABELS = {
    "implementer": ("Broke on purpose", "Numbers"),
    "reviewer": ("Read back",),
    "verifier": ("Read back",),
    "ux-designer": ("State chart", "Flow"),
}
EMPTY_FORM = 'A field with nothing to report says "none" and why.'


@pytest.fixture(scope="module")
def project(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[Path, dict[str, Rendered]]]:
    from foil.lifecycle import init_project

    patch = pytest.MonkeyPatch()
    base = tmp_path_factory.mktemp("obligations")
    # A module fixture is set up before the per-test fixture in conftest.py, so it stubs the
    # harness binaries itself. A machine with no harness installed then renders every seat kind.
    bindir = base / "harnesses"
    bindir.mkdir()
    for name in _HARNESSES:
        binary = bindir / name
        binary.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        binary.chmod(0o755)
    patch.setenv("PATH", os.pathsep.join((str(bindir), os.environ.get("PATH", ""))))
    patch.setattr(shutil, "which", _which_without_real_agy)
    patch.setenv("FOIL_HOME", str(base / "home"))
    patch.delenv("FOIL_FLEET", raising=False)
    repo = base / "repo"
    repo.mkdir()
    subprocess.run(["git", "-C", str(repo), "init", "--quiet"], check=True, capture_output=True)
    patch.chdir(repo)
    init_project(str(repo))
    yield repo, render_all(repo)
    patch.undo()


def sentences_missing_from_their_core(rendered: dict[str, Rendered]) -> list[str]:
    problems = []
    for scope, sentence in read_fixture():
        for kind in sorted(scope_kinds(scope)):
            count = rendered[kind][0].count(sentence)
            if count != 1:
                problems.append(f"{kind}: {count} times in the core: {sentence[:80]}")
    return problems


def sentences_found_in_a_section(rendered: dict[str, Rendered]) -> list[str]:
    problems = []
    for scope, sentence in read_fixture():
        for kind in sorted(scope_kinds(scope)):
            if sentence in rendered[kind][1]:
                problems.append(f"{kind}: in an on-demand section: {sentence[:80]}")
    return problems


def test_the_list_names_every_seat_kind_and_the_fixture_is_not_empty() -> None:
    entries = read_fixture()
    assert len(entries) > 300
    named = set().union(*(scope_kinds(scope) for scope, _ in entries))
    assert named == set(ALL_KINDS)


def test_each_listed_sentence_is_in_its_core_exactly_once(
    project: tuple[Path, dict[str, Rendered]],
) -> None:
    assert sentences_missing_from_their_core(project[1]) == []


def test_no_listed_sentence_is_in_an_on_demand_section(
    project: tuple[Path, dict[str, Rendered]],
) -> None:
    assert sentences_found_in_a_section(project[1]) == []


def test_no_on_demand_section_repeats_an_obligation_heading(
    project: tuple[Path, dict[str, Rendered]],
) -> None:
    rendered = project[1]
    assert all(rendered[kind][2] for kind in ALL_KINDS), "a kind has no on-demand section"
    found = [
        f"{kind}: {name}"
        for kind in sorted(ALL_KINDS)
        for name, text in rendered[kind][2].items()
        if OBLIGATION_HEADING.search(text)
    ]
    assert found == []


def test_a_handback_core_carries_the_labels_the_checks_need(
    project: tuple[Path, dict[str, Rendered]],
) -> None:
    problems = []
    for role, labels in PROOF_LABELS.items():
        carried = hand_back_labels(role)
        problems += [f"{role}: no {label} label" for label in labels if label not in carried]
        core = " ".join(project[1][role][0]).lower()
        problems += [
            f"{role}: core lacks {word!r}" for word in PROOF_WORDS[role] if word not in core
        ]
        if EMPTY_FORM not in project[1][role][0]:
            problems.append(f"{role}: core lacks the empty form")
    assert problems == []


def test_a_listed_sentence_moved_to_a_section_is_caught(
    project: tuple[Path, dict[str, Rendered]],
) -> None:
    rendered = project[1]
    scope, sentence = next(
        (scope, sentence) for scope, sentence in read_fixture() if scope == "verifier"
    )
    moved = {
        kind: (list(core), list(sections), files)
        for kind, (core, sections, files) in rendered.items()
    }
    moved["verifier"][0].remove(sentence)
    moved["verifier"][1].append(sentence)
    assert sentences_missing_from_their_core(moved) != []
    assert sentences_found_in_a_section(moved) != []
