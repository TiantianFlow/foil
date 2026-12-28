"""The phone Bridge at 360 CSS px: the p2 R1-R28 acceptance lines.

One branch, one review. These tests drive the real server in headless
Chromium with a synthetic store, at a 360x640 viewport unless a check says
otherwise. They read files back to prove a tap wrote what the screen said.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shutil
import threading
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import urlencode

import pytest
from foil_bridge.server import open_server
from playwright.sync_api import Browser, Page, expect, sync_playwright

from foil.cli import main
from foil.delivery import fleet_paused
from foil.store import fleet_dir
from tests.playwright_launch import chromium_launch_options
from tests.test_answer import _question
from tests.test_bridge_evidence import _registry, _seat, _status
from tests.test_bridge_home import _goal_ahead, _key, _master_mail, _short_repo
from tests.test_mail_board_ops import _init_git_repository

LONG = (
    "Revise the opening paragraph so that the reader learns the problem, the person it "
    "hurts, and the smallest change that would help, without a single sentence that could "
    "be cut; keep the existing names, the existing citations, and the existing tone."
)
VIEW = {"width": 360, "height": 640}


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        launched = playwright.chromium.launch(**chromium_launch_options())
        yield launched
        launched.close()


@contextlib.contextmanager
def _store(monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    monkeypatch.setattr("foil_bridge.tailnet.tailnet", lambda: None)
    with _short_repo(monkeypatch) as repo:
        yield repo


@contextlib.contextmanager
def _served(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple]:
    from foil.bridge_cmd import read_desk_token

    server = open_server(0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    origin = f"http://127.0.0.1:{port}"
    try:
        yield server, origin, read_desk_token()
    finally:
        server.stopped.set()
        server.watch.stop()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _second_project(monkeypatch: pytest.MonkeyPatch) -> Path:
    root = Path(os.environ["FOIL_HOME"]).parent / "p6-second"
    shutil.rmtree(root, ignore_errors=True)
    repo = root / "handbook"
    repo.mkdir(parents=True)
    _init_git_repository(repo)
    monkeypatch.chdir(repo)
    with contextlib.redirect_stdout(io.StringIO()):
        assert main(["init"]) == 0
    return repo


def _page(browser: Browser, origin: str, token: str, path: str) -> tuple[Page, list[str]]:
    context = browser.new_context(viewport=VIEW)
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(f"{origin}{path}{'&' if '?' in path else '?'}token={token}")
    if path.startswith("/?"):
        page.wait_for_function("() => typeof window.loadHome === 'function'")
        page.wait_for_function(
            "() => !document.querySelector('#fleets .loading')"
            " && !document.querySelector('#questions .loading')"
        )
    else:
        page.wait_for_load_state("networkidle")
    return page, errors


def _home(browser: Browser, origin: str, token: str) -> Page:
    page, _errors = _page(browser, origin, token, "/?")
    page.wait_for_timeout(300)
    return page


def _three(monkeypatch: pytest.MonkeyPatch, repo: Path) -> tuple[str, Path]:
    """main (working, one question, merge, two seats, long goal), index, glossary."""

    key = _key(repo)
    _registry(
        repo,
        "main",
        {"lead": _seat("lead", "foil/goal-main"), "editor": _seat("editor", "foil/editor")},
    )
    _status(
        fleet_dir(repo, "main") / "board",
        "---\ncontract: status/v1\nstate: working\nupdated: 2026-11-22T12:00:00Z\n"
        "questions:\n  - id: wording\n"
        f"    ask: {LONG}\n"
        "    options: [keep, cut]\n    recommended: keep\n"
        "    why: The paragraph already names the harm.\n"
        "    evidence: board/status.md\n    owner: human\n"
        "---\n\n## Mandate\n\n" + LONG + "\n",
    )
    _master_mail(
        "master",
        f"card: merge\nproject: {key}\nfleet: main\ninto: foil/goal-main\n\n"
        "Merge when the review is done.\n",
        stamp="20261122T120001Z",
    )
    _registry(repo, "index", {"lead": _seat("lead", "foil/index")})
    _status(
        fleet_dir(repo, "index") / "board",
        "---\ncontract: status/v1\nstate: working\nupdated: 2026-11-22T12:00:00Z\n"
        "---\n\n## Mandate\n\nIndex the glossary.\n",
    )
    _registry(repo, "glossary", {})
    _status(
        fleet_dir(repo, "glossary") / "board",
        "---\ncontract: status/v1\nstate: done\nupdated: 2026-11-22T12:00:00Z\n"
        "---\n\n## Mandate\n\nDone when: the glossary ships.\n",
    )
    return key, _second_project(monkeypatch)


def _fleet_monkey(monkeypatch: pytest.MonkeyPatch, repo: Path) -> None:
    _registry(repo, "main", {"lead": _seat("lead", "")})
    board = fleet_dir(repo, "main") / "board"
    board.mkdir(parents=True, exist_ok=True)
    (board / "status.md").write_text(
        "---\ncontract: status/v1\nstate: working\nupdated: 2026-11-22T12:00:00Z\n"
        "questions:\n  - id: reading\n    ask: Which reading?\n    options: [keep, drop]\n"
        "    recommended: keep\n    why: The note says keep.\n"
        "    evidence: board/status.md\n    owner: human\n---\n"
        "## Mandate\n\nMay decide: pause.\nDone when: the reading is chosen.\n",
        encoding="utf-8",
    )


def test_r1_r2_home_summary_above_the_fold_and_long_text_behind_navigation(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    with _store(monkeypatch) as repo:
        _three(monkeypatch, repo)
        with _served(monkeypatch) as (_server, origin, token):
            page = _home(browser, origin, token)
            rows = page.locator("#fleets ul.fleets a.row")
            expect(rows).to_have_count(2)
            assert LONG not in page.locator("#questions").inner_text()
            for index in range(rows.count()):
                box = rows.nth(index).bounding_box()
                assert box["y"] + box["height"] <= 640
            words = page.locator("#fleets .state-mark")
            shown = [words.nth(i).inner_text() for i in range(words.count())]
            assert "Waiting for you" in " ".join(shown)
            page.locator("#finished-fold summary").click()
            finished = page.locator("#finished .state-mark")
            assert finished.count() >= 1
            assert "Finished" in finished.first.inner_text()
            allowed = {
                "Waiting for you", "Moving", "Waiting on others",
                "Stopped", "Finished", "Can't tell",
            }
            assert all(word.split(" ", 1)[1] in allowed for word in shown)
            for selector in ("#thread", "#plan", "#watches", "#modes", "#notify"):
                expect(page.locator(selector)).to_be_hidden()
            page.get_by_role("tab", name="Conversation").click()
            expect(page.locator("#thread")).to_be_visible()
            page.get_by_role("tab", name="More").click()
            expect(page.locator("#plan")).to_be_visible()
            expect(page.locator("#notify")).to_be_visible()
            assert "Conversation" not in page.url


def test_r3_r4_empty_and_nothing_needs_you_states_and_no_side_scroll(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    with _store(monkeypatch), _served(monkeypatch) as (_server, origin, token):
        page = _home(browser, origin, token)
        expect(page.locator("#needs-you")).to_contain_text("Nothing needs you.")
        expect(page.locator("#fleets")).to_contain_text("No goal.")
        expect(page.locator("#goals-heading")).to_have_text("Goals")
        assert page.evaluate("() => document.scrollingElement.scrollWidth") <= 360
        page.get_by_role("tab", name="Conversation").click()
        assert page.evaluate("() => document.scrollingElement.scrollWidth") <= 360
        page.get_by_role("tab", name="More").click()
        assert page.evaluate("() => document.scrollingElement.scrollWidth") <= 360


def test_r5_r6_fleet_summary_above_the_fold_and_detail_behind(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    with _store(monkeypatch) as repo:
        key, _other = _three(monkeypatch, repo)
        with _served(monkeypatch) as (_server, origin, token):
            page = _home(browser, origin, token)
            page.locator("ul.fleets a.row").first.click()
            expect(page.locator("h1")).not_to_have_text("main")
            expect(page.locator(".goal-place")).to_have_text("main")
            expect(page.locator("#fleet-goal")).to_contain_text(LONG[:20])
            expect(page.locator("#fleet-state")).to_be_visible()
            assert page.evaluate("() => document.scrollingElement.scrollTop") == 0
            dock = page.locator(".dock").bounding_box()
            assert dock["y"] + dock["height"] == 640
            seats = page.locator("ul.seats a.row")
            expect(seats).to_have_count(2)
            merge = page.locator(".merge-row")
            expect(merge).to_be_visible()
            summary = [page.locator(".fleet-ask"), seats.nth(0), seats.nth(1), merge]
            places = ("first ask", "seat 1", "seat 2", "merge")
            for place, locator in zip(places, summary, strict=True):
                box = locator.bounding_box()
                assert box["y"] >= 0, place
                assert box["y"] + box["height"] <= dock["y"], place
                covered = locator.evaluate(
                    """(node) => {
                      const box = node.getBoundingClientRect();
                      const at = document.elementFromPoint(
                        box.x + box.width / 2, box.y + box.height / 2);
                      return !(node === at || node.contains(at));
                    }"""
                )
                assert covered is False, place
            button = merge.get_by_role("button", name="Merge this fleet")
            expect(button).to_be_in_viewport()
            for selector in ("#evidence", "#controls"):
                expect(page.locator(selector)).not_to_have_attribute("open", "")
            assert page.evaluate("() => document.scrollingElement.scrollWidth") <= 360
            # The answered state is the one p8c measured: the summary keeps the
            # answer and still fits both seats and the merge row above the dock,
            # even when the answer is long.
            page.locator("#q-wording textarea").fill("Keep " + LONG)
            with page.expect_navigation():
                page.get_by_role("button", name="Send this reply").click()
            page.wait_for_load_state("networkidle")
            page.wait_for_selector("[data-answered=yes]")
            expect(page.locator("[data-answered=yes]").first).to_contain_text(
                "Answered, waiting for the lead"
            )
            expect(page.locator(".fleet-ask")).to_have_count(0)
            assert page.evaluate("() => document.scrollingElement.scrollTop") == 0
            dock = page.locator(".dock").bounding_box()
            assert dock["y"] + dock["height"] == 640
            seats = page.locator("ul.seats a.row")
            expect(seats).to_have_count(2)
            merge = page.locator(".merge-row")
            expect(merge).to_be_visible()
            summary = [seats.nth(0), seats.nth(1), merge]
            places = ("seat 1", "seat 2", "merge")
            for place, locator in zip(places, summary, strict=True):
                box = locator.bounding_box()
                assert box["y"] >= 0, place
                assert box["y"] + box["height"] <= dock["y"], (place, box, dock)
                covered = locator.evaluate(
                    """(node) => {
                      const box = node.getBoundingClientRect();
                      const at = document.elementFromPoint(
                        box.x + box.width / 2, box.y + box.height / 2);
                      return !(node === at || node.contains(at));
                    }"""
                )
                assert covered is False, place
            expect(merge.get_by_role("button", name="Merge this fleet")).to_be_in_viewport()
            assert page.evaluate("() => document.scrollingElement.scrollWidth") <= 360


def test_the_summary_says_what_needs_you_and_keeps_the_file_state(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    with _store(monkeypatch) as repo:
        key, _other = _three(monkeypatch, repo)
        # A spent merge: the fleet already recorded this proposal as merged.
        (fleet_dir(repo, "main") / "run" / "merged.json").write_text(
            '{"at": "2026-11-22T12:00:30Z", "branch": "foil/goal-main",'
            ' "into": "foil/goal-main"}\n',
            encoding="utf-8",
        )
        # A paused fleet that also has a question keeps Paused beside the cue.
        (fleet_dir(repo, "index") / "run" / "fleet.json").write_text(
            '{"paused": true, "told": false}\n', encoding="utf-8"
        )
        _status(
            fleet_dir(repo, "index") / "board",
            "---\ncontract: status/v1\nstate: working\nupdated: 2026-11-22T12:00:00Z\n"
            "questions:\n  - id: name\n    ask: Which name?\n    options: [a, b]\n"
            "    recommended: a\n    why: It is shorter.\n"
            "    evidence: board/status.md\n    owner: human\n"
            "---\n\n## Mandate\n\nIndex the glossary.\n",
        )
        from foil_bridge.overview import snapshot

        payload = snapshot()
        rows = {(row["project"], row["fleet"]): row for row in payload["goals"]}
        main = rows[(key, "main")]
        index = rows[(key, "index")]
        assert payload["approvals"] == []
        assert main["state"] == "needs_you" and main["reason"] == "question"
        assert main["questions"][0]["id"] == "wording"
        assert index["state"] == "needs_you" and index["reason"] == "question"

        with _served(monkeypatch) as (_server, origin, token):
            # Finding 1: the fleet state line shows the file state, with the
            # waiting cue beside it, not in place of it.
            paused, _errors = _page(
                browser,
                origin,
                token,
                "/evidence?" + urlencode({"target": f"projects/{key}/fleets/index"}),
            )
            expect(paused.locator("#fleet-state")).to_contain_text("Waiting for you")
            assert paused.locator("#fleet-state").get_attribute("data-state") == "needs_you"
            paused.context.close()
            main_page, _errors = _page(
                browser,
                origin,
                token,
                "/evidence?" + urlencode({"target": f"projects/{key}/fleets/main"}),
            )
            expect(main_page.locator("#fleet-state")).not_to_contain_text("Merge to approve")
            expect(main_page.locator("#fleet-state")).to_contain_text("Waiting for you")
            expect(main_page.get_by_role("button", name="Merge this fleet")).to_have_count(0)
            main_page.context.close()
            page = _home(browser, origin, token)
            row = page.locator("#fleets a.row[href*='fleets%2Fmain']")
            expect(row).to_be_visible()
            with page.expect_navigation():
                row.click()
            expect(page.locator("#q-wording")).to_be_visible()


def test_a_killed_seat_stays_off_the_summary_and_in_evidence(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    with _store(monkeypatch) as repo:
        key, _other = _three(monkeypatch, repo)
        registry_path = fleet_dir(repo, "main") / "run" / "registry.json"
        payload = json.loads(registry_path.read_text(encoding="utf-8"))
        payload["seats"]["editor"]["state"] = "killed"
        registry_path.write_text(json.dumps(payload) + "\n", encoding="utf-8")
        from foil_bridge.overview import one

        main = one(key, "main")
        assert main is not None
        assert "killed" not in (main.get("reason") or "").lower()
        with _served(monkeypatch) as (_server, origin, token):
            page, _errors = _page(
                browser,
                origin,
                token,
                "/evidence?" + urlencode({"target": f"projects/{key}/fleets/main"}),
            )
            expect(page.locator("ul.seats")).not_to_contain_text("editor")
            # The Evidence door still lists every seat, the killed one included.
            door = page.locator("#evidence")
            door.get_by_text("Evidence", exact=True).click()
            expect(door).to_contain_text("editor")


def test_r7_masking_and_unreadable_sources_on_the_fleet_page(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    with _store(monkeypatch) as repo:
        _question(repo)
        with _served(monkeypatch) as (_server, origin, token):
            page = _home(browser, origin, token)
            page.locator("ul.fleets a.row").first.click()
            expect(page.locator("main")).to_contain_text(
                "Secrets are masked as a best effort."
            )
            assert "hunter2" not in page.content()


def test_r8_answer_in_two_taps_and_no_second_write(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    with _store(monkeypatch) as repo:
        _fleet_monkey(monkeypatch, repo)
        with _served(monkeypatch) as (_server, origin, token):
            page = _home(browser, origin, token)
            page.locator("ul.fleets a.row").first.click()
            expect(page.locator(".fleet-ask")).to_be_visible()
            with page.expect_response("**/v1/answer") as replied:
                page.get_by_role("button", name="keep", exact=True).click()
            assert replied.value.ok
            expect(page.locator(".fleet-needs [data-answered=yes]")).to_be_visible()
            mail = list((fleet_dir(repo, "main") / "board" / "mail" / "lead").glob("*.md"))
            assert len(mail) == 1
            assert "question: reading" in mail[0].read_text(encoding="utf-8")
            expect(page.get_by_role("button", name="keep", exact=True)).to_have_count(0)


def test_r9_merge_is_one_tap_from_the_fleet_summary(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    with _store(monkeypatch) as repo:
        _three(monkeypatch, repo)
        _goal_ahead(repo)
        with _served(monkeypatch) as (_server, origin, token):
            page = _home(browser, origin, token)
            page.locator("ul.fleets a.row").first.click()
            button = page.get_by_role("button", name="Merge this fleet")
            expect(button).to_be_visible()
            box = button.bounding_box()
            assert box["x"] >= 0 and box["x"] + box["width"] <= 360
            with page.expect_response("**/v1/act") as done:
                button.click()
            assert done.value.ok, done.value.text()
            expect(page.get_by_role("button", name="Merged.", exact=True)).to_be_visible()
            assert (repo / "from-goal.txt").read_text(encoding="utf-8") == "from the goal\n"


def test_r10_pause_and_resume_in_at_most_two_taps(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    with _store(monkeypatch) as repo:
        _fleet_monkey(monkeypatch, repo)
        with _served(monkeypatch) as (_server, origin, token):
            page = _home(browser, origin, token)
            page.locator("ul.fleets a.row").first.click()
            with page.expect_response("**/v1/control") as paused:
                page.locator(".dock").get_by_role("button", name="Pause").click()
            assert paused.value.ok
            expect(page.locator(".dock").get_by_role("button", name="Resume fleet")).to_be_visible()
            assert fleet_paused(fleet_dir(repo, "main")) is True


def test_r11_confirmation_is_kept_on_the_seat_page(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    from foil.lifecycle import TmuxController

    monkeypatch.setattr(TmuxController, "matches_window", lambda *args, **kwargs: False)
    killed: list = []

    def _kill(*args, **kwargs):
        killed.append((args, kwargs))
        return {"ok": True}

    monkeypatch.setattr("foil_bridge.controls.seat_kill", _kill)
    with _store(monkeypatch) as repo:
        key = _key(repo)
        board = fleet_dir(repo, "main") / "board"
        board.mkdir(parents=True, exist_ok=True)
        (board / "status.md").write_text(
            "## Mandate\n\nMay decide: pause.\n", encoding="utf-8"
        )
        _registry(repo, "main", {"lead": _seat("lead", "")})
        with _served(monkeypatch) as (_server, origin, token):
            page, _errors = _page(
                browser,
                origin,
                token,
                "/evidence?"
                + urlencode({"target": f"projects/{key}/fleets/main/seats/lead"}),
            )
            expect(page.get_by_role("button", name="Kill")).to_be_visible()
            asked: list[str] = []

            def _ask(dialog) -> None:
                asked.append(dialog.message)
                dialog.dismiss()

            page.on("dialog", _ask)
            page.get_by_role("button", name="Kill").click()
            assert asked == ["Kill?"]
            assert killed == []


def test_r12_settings_and_pairing_remain_reachable(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    with _store(monkeypatch) as repo:
        _fleet_monkey(monkeypatch, repo)
        with _served(monkeypatch) as (_server, origin, token):
            page = _home(browser, origin, token)
            page.get_by_role("tab", name="More").click()
            settings = page.get_by_role("link", name="Settings")
            expect(settings).to_be_visible()
            href = settings.get_attribute("href")
            assert href.startswith("/settings?")
            pairing = page.get_by_role("link", name="Pair a phone")
            assert pairing.get_attribute("href").startswith("/desk?")
            page.goto(f"{origin}{href}")
            expect(page.locator("#roles")).to_be_visible()


def test_r12_a_master_card_action_is_still_reachable_and_posts_the_same_route(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    """A card in the conversation still runs through POST /v1/act with its id."""

    with _store(monkeypatch) as repo:
        key = _key(repo)
        _registry(repo, "main", {"lead": _seat("lead", "")})
        board = fleet_dir(repo, "main") / "board"
        board.mkdir(parents=True, exist_ok=True)
        (board / "status.md").write_text("## Mandate\n\nMay decide: resume.\n", encoding="utf-8")
        _master_mail(
            "master",
            f"card: resume\nproject: {key}\nfleet: main\nseat: lead\n\nResume it.\n",
            stamp="20261122T115900Z",
        )
        with _served(monkeypatch) as (_server, origin, token):
            page = _home(browser, origin, token)
            page.get_by_role("tab", name="Conversation").click()
            button = page.get_by_role("button", name="Resume this seat")
            expect(button).to_be_visible()
            posted: list[dict] = []

            def _capture(route) -> None:
                posted.append(json.loads(route.request.post_data or "{}"))
                route.fulfill(status=200, content_type="application/json", body='{"ok": true}')

            page.route("**/v1/act", _capture)
            button.click()
            expect(page.get_by_role("button", name="Done.")).to_be_visible()
            assert len(posted) == 1, posted
            assert set(posted[0]) == {"id"}, posted[0]
            assert posted[0]["id"].endswith(".md"), posted[0]


def test_r13_loading_and_latest_response_wins(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    with _store(monkeypatch), _served(monkeypatch) as (_server, origin, token):
        context = browser.new_context(viewport=VIEW)
        page = context.new_page()
        held = threading.Event()

        def _hold(route) -> None:
            held.wait(timeout=10)
            route.continue_()

        page.route("**/v1/overview**", _hold)
        page.goto(f"{origin}/?token={token}")
        expect(page.locator("#fleets")).to_have_text("Loading.")
        page.wait_for_function("() => typeof window.loadHome === 'function'")
        held.set()
        expect(page.locator("#goals-heading")).to_have_text("Goals")
        page.unroute("**/v1/overview**")
        order = {"n": 0}

        def _stale(route) -> None:
            order["n"] += 1
            which = order["n"]
            body = {
                "at": "2026-12-28T14:31:00Z",
                "goals": [],
                "finished_more": 0,
                "empty": 0,
                "approvals": [],
                "changes": {"since": "2026-12-21T14:31:00Z", "items": [], "more": 0},
            }
            if which > 1:
                body["goals"] = [
                    {
                        "project": "kept",
                        "fleet": "newer",
                        "title": "newer",
                        "state": "moving",
                        "reason": "lead",
                        "target": "projects/kept/fleets/newer",
                        "questions": [],
                        "running": [],
                        "alerts": [],
                    }
                ]
            route.fulfill(status=200, content_type="application/json", body=json.dumps(body))

        page.route("**/v1/overview**", _stale)
        page.evaluate(
            """async () => {
                  const older = window.loadHome();
                  const newer = window.loadHome();
                  await newer;
                  await older;
                }"""
        )
        expect(page.locator("#fleets")).to_contain_text("newer")
        context.close()


def test_r14_401_is_guidance_and_sends_no_second_write(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    with _store(monkeypatch) as repo:
        _fleet_monkey(monkeypatch, repo)
        with _served(monkeypatch) as (_server, origin, token):
            response = browser.new_context(viewport=VIEW)
            page = response.new_page()
            page.goto(f"{origin}/?token=unknown")
            assert page.locator("#lede").count() == 0
            page = _home(browser, origin, token)
            page.locator("#questions button.ask").first.click()
            expect(page.get_by_role("button", name="keep", exact=True)).to_be_visible()
            posts = {"n": 0}

            def _count(route) -> None:
                posts["n"] += 1
                route.fulfill(status=401, body=b"")

            page.route("**/v1/answer", _count)
            page.route("**/v1/overview**", lambda route: route.fulfill(status=401, body=b""))
            with page.expect_response("**/v1/overview**") as read:
                page.reload()
            assert read.value.status == 401
            expect(page.locator("#lede")).to_contain_text(
                "This machine refused the page. Open the Bridge desk"
            )
            # A 401 is the refusal sentence, never the malformed one. A page
            # that was just reloaded has nothing painted to keep.
            expect(page.locator("#fleets")).to_contain_text("This machine refused the page.")
            expect(page.locator("#fleets")).not_to_contain_text("The result could not be loaded.")
            # A 401 over an already painted page keeps the rows, marked stale.
            page.unroute("**/v1/overview**")
            page.evaluate("() => window.loadHome()")
            expect(page.locator("#fleets ul.fleets li").first).to_be_visible()
            page.route("**/v1/overview**", lambda route: route.fulfill(status=401, body=b""))
            page.evaluate("() => window.loadHome()")
            expect(page.locator("#fleets ul.fleets li").first).to_be_visible()
            expect(page.locator("#fleets [data-stale]")).to_be_visible()
            expect(page.locator("#fleets")).to_contain_text("This machine refused the page.")
            expect(page.locator("#fleets")).not_to_contain_text("The result could not be loaded.")
            page.locator("#lede").get_by_role("button", name="Try again").click()
            expect(page).to_have_url(re.compile(r"again=1"))
            page.wait_for_timeout(300)
            assert posts["n"] == 0


def test_r15_refusal_and_malformed_read(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    with _store(monkeypatch) as repo:
        _fleet_monkey(monkeypatch, repo)
        with _served(monkeypatch) as (_server, origin, token):
            page = _home(browser, origin, token)
            page.route("**/v1/overview**", lambda route: route.fulfill(status=500, body=b""))
            page.evaluate("() => window.loadHome()")
            expect(page.locator("#lede")).to_have_text("This machine refused the page.")
            # An HTTP refusal is the refusal sentence; only a malformed read is
            # "The result could not be loaded." A first read has nothing to keep.
            expect(page.locator("#fleets")).to_contain_text("This machine refused the page.")
            expect(page.locator("#fleets")).not_to_contain_text("The result could not be loaded.")
            expect(page.locator("#fleets")).to_contain_text("Try again")
            expect(page.locator("body")).not_to_contain_text("Check Tailscale")
            # A refusal over an already painted page keeps the rows, above the note.
            page.unroute("**/v1/overview**")
            page.wait_for_timeout(200)
            expect(page.locator("#fleets ul.fleets li").first).to_be_visible()
            page.route("**/v1/overview**", lambda route: route.fulfill(status=500, body=b""))
            page.evaluate("() => window.loadHome()")
            expect(page.locator("#fleets ul.fleets li").first).to_be_visible()
            expect(page.locator("#fleets")).to_contain_text("This machine refused the page.")
            expect(page.locator("#fleets [data-stale]")).to_be_visible()
            expect(page.locator("#fleets")).not_to_contain_text("The result could not be loaded.")
            page.unroute("**/v1/overview**")
            page.route(
                "**/v1/overview**",
                lambda route: route.fulfill(
                    status=200, content_type="application/json", body="null"
                ),
            )
            page.evaluate("() => window.loadHome()")
            expect(page.locator("#fleets")).to_contain_text("The result could not be loaded.")
            expect(page.locator("body")).not_to_contain_text("[object Object]")


def test_r16_unreachable_keeps_the_summary_and_marks_it_stale(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    with _store(monkeypatch) as repo:
        _fleet_monkey(monkeypatch, repo)
        with _served(monkeypatch) as (_server, origin, token):
            page = _home(browser, origin, token)
            page.route("**/v1/overview**", lambda route: route.abort("failed"))
            page.route("**/v1/events**", lambda route: route.abort("failed"))
            page.evaluate("() => window.loadHome()")
            expect(page.locator("#lede")).to_contain_text("This machine can't be reached")
            expect(page.locator("#fleets [data-stale]")).to_contain_text("From ")
            expect(page.locator("ul.fleets a.row")).to_have_count(1)
            page.unroute("**/v1/overview**")
            page.unroute("**/v1/events**")
            page.evaluate("() => window.loadHome()")
            expect(page.locator("#fleets [data-stale]")).to_have_count(0)


def test_r17_draft_survives_a_refresh(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    with _store(monkeypatch) as repo:
        _fleet_monkey(monkeypatch, repo)
        with _served(monkeypatch) as (_server, origin, token):
            page = _home(browser, origin, token)
            page.locator("#questions button.ask").first.click()
            field = page.locator("#questions textarea").first
            field.fill("keep this draft")
            field.focus()
            page.evaluate("() => window.loadHome()")
            expect(field).to_have_value("keep this draft")
            expect(field).to_be_focused()
            expect(page.locator("#questions [data-stale]")).to_have_count(0)


def test_r18_to_r22_phone_geometry_and_type(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    with _store(monkeypatch) as repo:
        key, _other = _three(monkeypatch, repo)
        with _served(monkeypatch) as (_server, origin, token):
            home = _home(browser, origin, token)
            for width in (360, 390):
                home.set_viewport_size({"width": width, "height": 640 if width == 360 else 844})
                for route in ("#more", "#conversation", "#fleets"):
                    home.goto(f"{origin}/?token={token}{route}")
                    home.wait_for_timeout(300)
                    assert home.evaluate("() => document.scrollingElement.scrollWidth") <= width
                    _targets(home, route, width)
            home.context.close()
            routes = [
                "/evidence?" + urlencode({"target": f"projects/{key}"}),
                "/evidence?" + urlencode({"target": f"projects/{key}/fleets/main"}),
                "/evidence?"
                + urlencode({"target": f"projects/{key}/fleets/main/board/status.md"}),
                "/evidence?"
                + urlencode({"target": f"projects/{key}/fleets/main/seats/lead"}),
                "/settings?",
                "/desk?",
            ]
            for route in routes:
                page, _errors = _page(browser, origin, token, route)
                page.wait_for_timeout(200)
                for width in (360, 390):
                    page.set_viewport_size({"width": width, "height": 640 if width == 360 else 844})
                    page.wait_for_timeout(100)
                    assert page.evaluate("() => document.scrollingElement.scrollWidth") <= width
                    _targets(page, route, width)
                page.context.close()


def _targets(page: Page, route: str, width: int) -> None:
    """Type, zoom and tap targets: both sides of every control at least 44 px.

    A link inside a sentence is text, not a control, and keeps the line height
    the prose gives it; a crumb, a label, a tab, a row, a pick line, and any
    other standalone link must reach 44 on both sides.
    """

    meta = page.locator("meta[name=viewport]").get_attribute("content")
    assert "width=device-width" in meta
    assert "user-scalable=no" not in meta and "maximum-scale" not in meta
    body = page.evaluate("() => parseFloat(getComputedStyle(document.body).fontSize)")
    assert body >= 16
    sizes = page.evaluate(
        """() => [...document.querySelectorAll("input, textarea, select")]
          .filter((n) => n.offsetParent !== null)
          .map((n) => parseFloat(getComputedStyle(n).fontSize))"""
    )
    assert all(size >= 16 for size in sizes)
    small = page.evaluate(
        """() => [...document.querySelectorAll("a, button, summary, label, [role=tab], ol.pick li")]
          .filter((n) => n.offsetParent !== null && !n.closest("[hidden]"))
          .filter((n) => !(n.tagName === "A" && n.closest("p") && !n.closest("p.crumbs")))
          .map((n) => {
            const b = n.getBoundingClientRect();
            const label_ = n.textContent.trim().slice(0, 24);
            return [label_, Math.round(b.width), Math.round(b.height)];
          })
          .filter((row) => row[1] < 44 || row[2] < 44)"""
    )
    assert small == [], f"{route} {width}: {small}"


_BRIDGE_WEB = (
    Path(__file__).resolve().parents[1] / "addons" / "bridge" / "src" / "foil_bridge" / "web"
)


def _top_level_awaits(text: str) -> list[int]:
    """Line numbers where ``await`` runs while the module itself is evaluating.

    A top-level await holds everything below it, listeners included, so a tap
    on a button that is already painted lands on nothing. Comments, strings
    and regular expressions are skipped so a mention in prose is not a hit.
    """

    def opens_regex(source: str, index: int) -> bool:
        back = index - 1
        while back >= 0 and source[back] in " \t\n":
            back -= 1
        return back < 0 or source[back] in "=([,:!&|?{;+*%-~^<>"

    found: list[int] = []
    depth = 0
    line = 1
    index = 0
    size = len(text)
    while index < size:
        char = text[index]
        if char == "\n":
            line += 1
            index += 1
        elif text.startswith("//", index) or text.startswith("/*", index):
            if text[index + 1] == "/":
                end = text.find("\n", index)
            else:
                end = text.find("*/", index + 2)
                end = size if end < 0 else end + 2
            line += text.count("\n", index, end)
            index = size if end < 0 else end
        elif char in "\"'`":
            index += 1
            while index < size:
                if text[index] == "\\":
                    index += 2
                    continue
                if text[index] == "\n":
                    line += 1
                if text[index] == char:
                    index += 1
                    break
                index += 1
        elif char == "/" and opens_regex(text, index):
            index += 1
            group = False
            while index < size and text[index] != "\n":
                if text[index] == "\\":
                    index += 2
                    continue
                if text[index] == "[":
                    group = True
                elif text[index] == "]":
                    group = False
                elif text[index] == "/" and not group:
                    index += 1
                    break
                index += 1
        elif char == "{":
            depth += 1
            index += 1
        elif char == "}":
            depth = max(0, depth - 1)
            index += 1
        elif depth == 0 and text.startswith("await", index):
            back = text[index - 1] if index else ""
            ahead = text[index + 5] if index + 5 < size else ""
            if not (back.isalnum() or back in "_$") and not (ahead.isalnum() or ahead in "_$"):
                found.append(line)
            index += 5
        else:
            index += 1
    return found


def test_p6f_no_bridge_script_awaits_before_it_binds_a_control() -> None:
    """The rule: a page that posts on first paint binds its control before any await.

    A top-level await holds the whole module, so a tap on a button already
    painted is dropped. These four paint a posting control in their HTML, so
    the listener has to attach before anything yields. settings.js, app.js and
    controls.js still open with a top-level await and are left alone: their
    posting buttons start disabled, hidden or unrendered, so nothing is
    tappable while it runs.
    """

    for name in ("fleet.js", "home.js", "seat.js", "quote.js"):
        text = (_BRIDGE_WEB / name).read_text(encoding="utf-8")
        assert _top_level_awaits(text) == [], name


def _painted(page: Page) -> None:
    """Wait one painted frame, the moment the control is on screen."""

    page.evaluate(
        "() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))"
    )


def test_p6f_keep_posts_before_recover_js_arrives(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    """A tap on the first painted frame posts, even while recover.js is late."""

    with _store(monkeypatch) as repo:
        _fleet_monkey(monkeypatch, repo)
        key = _key(repo)
        with _served(monkeypatch) as (_server, origin, token):
            context = browser.new_context(viewport=VIEW)
            page = context.new_page()
            try:
                page.route("**/recover.js*", lambda route: None)
                target = f"projects/{key}/fleets/main"
                page.goto(
                    f"{origin}/evidence?{urlencode({'target': target, 'token': token})}",
                    wait_until="commit",
                )
                page.wait_for_selector("[data-answer]", state="visible")
                _painted(page)
                with page.expect_response("**/v1/answer") as replied:
                    page.get_by_role("button", name="keep", exact=True).click()
                assert replied.value.ok
                mail = list((fleet_dir(repo, "main") / "board" / "mail" / "lead").glob("*.md"))
                assert len(mail) == 1
                assert "question: reading" in mail[0].read_text(encoding="utf-8")
            finally:
                context.close()


def test_a_merge_tap_before_fleet_js_still_posts(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    """A tap while fleet.js is still loading is kept and posted once it binds."""

    with _store(monkeypatch) as repo:
        key, _other = _three(monkeypatch, repo)
        with _served(monkeypatch) as (_server, origin, token):
            context = browser.new_context(viewport=VIEW)
            page = context.new_page()
            held: list = []
            try:
                page.route("**/fleet.js*", lambda route: held.append(route))
                target = f"projects/{key}/fleets/main"
                page.goto(
                    f"{origin}/evidence?{urlencode({'target': target, 'token': token})}",
                    wait_until="commit",
                )
                page.wait_for_selector("[data-act]", state="visible")
                posts = {"n": 0}

                def _refuse(route) -> None:
                    posts["n"] += 1
                    route.fulfill(
                        status=400,
                        content_type="application/json",
                        body=json.dumps({"error": "foil: checkout is dirty"}),
                    )

                page.route("**/v1/act", _refuse)
                page.locator("[data-act]").click()
                assert posts["n"] == 0
                assert held
                held[0].continue_()
                expect(page.locator(".merge-row")).to_contain_text("foil: checkout is dirty")
                assert posts["n"] == 1
            finally:
                context.close()


def test_p6f_a_home_message_posts_before_recover_js_arrives(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    """The Home page's Send binds before the module waits on anything."""

    with _store(monkeypatch) as repo:
        _fleet_monkey(monkeypatch, repo)
        with _served(monkeypatch) as (_server, origin, token):
            context = browser.new_context(viewport=VIEW)
            page = context.new_page()
            try:
                page.route("**/recover.js*", lambda route: None)
                page.goto(
                    f"{origin}/?{urlencode({'token': token})}#conversation", wait_until="commit"
                )
                page.wait_for_selector("#message", state="visible")
                _painted(page)
                page.locator("#message").fill("the first tap counts")
                with page.expect_response("**/v1/send") as sent:
                    page.locator("#say").get_by_role("button", name="Send").click()
                assert sent.value.ok
            finally:
                context.close()


def test_r19_no_hover_style_reveals_a_control() -> None:
    root = Path(__file__).resolve().parents[1] / "addons" / "bridge" / "src" / "foil_bridge" / "web"
    body = "\n".join(path.read_text(encoding="utf-8") for path in sorted(root.glob("*.css")))
    for match in re.finditer(r":hover\s*\{([^}]*)\}", body):
        rule = match.group(1)
        assert not re.search(r"(display|visibility|opacity|pointer-events)\s*:", rule), rule


def test_r23_r24_semantics_labels_and_visible_state(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    with _store(monkeypatch) as repo:
        key, _other = _three(monkeypatch, repo)
        with _served(monkeypatch) as (_server, origin, token):
            page = _home(browser, origin, token)
            tablist = page.get_by_role("tablist", name="Destinations")
            expect(tablist).to_be_visible()
            home = page.get_by_role("tab", name="Home")
            expect(home).to_have_attribute("aria-selected", "true")
            expect(home).to_have_attribute("aria-controls", "home-panel")
            page.locator("ul.fleets a.row").first.click()
            expect(page.locator("#fleet-state")).to_contain_text("Waiting for you")
            page.locator(".fleet-ask").click()
            expect(page.locator("#q-wording")).to_be_visible()
            expect(page.get_by_label("Or reply in words")).to_have_count(1)
            page.goto(f"{origin}/?token={token}")
            page.get_by_role("tab", name="Conversation").click()
            expect(page.get_by_label("Message")).to_be_visible()


def test_r26_token_origin_csp_and_no_inline_script(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    with _store(monkeypatch) as repo:
        key, _other = _three(monkeypatch, repo)
        with _served(monkeypatch) as (_server, origin, token):
            page = _home(browser, origin, token)
            page.locator("ul.fleets a.row").first.click()
            assert page.evaluate("() => document.querySelectorAll('script:not([src])').length") == 0
            assert page.evaluate("() => document.querySelectorAll('[style]').length") == 0
            bare = browser.new_context(viewport=VIEW).new_page()
            answer = bare.request.get(f"{origin}/v1/home")
            assert answer.status == 401
            assert answer.body() == b""


def test_r28_reads_write_no_fleet_copy(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    with _store(monkeypatch) as repo:
        key, _other = _three(monkeypatch, repo)
        with _served(monkeypatch) as (_server, origin, token):
            def files() -> list[str]:
                base = Path(os.environ["FOIL_HOME"]) / "projects"
                return sorted(p.as_posix() for p in base.rglob("*") if p.is_file())

            before = files()
            page = _home(browser, origin, token)
            page.locator("ul.fleets a.row").first.click()
            page.wait_for_timeout(300)
            assert files() == before


def test_p8b_an_answered_fleet_card_keeps_no_way_to_answer_again(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    """Finding 1: an answered card shows the answer and nothing to press."""

    with _store(monkeypatch) as repo:
        key, _other = _three(monkeypatch, repo)
        with _served(monkeypatch) as (_server, origin, token):
            page, _errors = _page(
                browser,
                origin,
                token,
                "/evidence?" + urlencode({"target": f"projects/{key}/fleets/main"}),
            )
            card = page.locator("#q-wording")
            expect(card.locator("[data-send]")).to_have_count(1)
            card.locator("textarea").fill("Keep the paragraph as it stands.")
            # A written answer redraws the page. Wait on the answered state
            # itself, so the test is the same whether the page redraws or the
            # card updates in place, and never on a fixed sleep.
            card.get_by_role("button", name="Send this reply").click()
            page.wait_for_load_state("networkidle")
            summary = page.locator(".fleet-needs")
            expect(summary.locator("[data-answered=yes]")).to_contain_text(
                "Answered, waiting for the lead"
            )
            expect(summary.locator(".fleet-ask")).to_have_count(0)
            # The card itself keeps the answer and drops every control. It is
            # behind All questions once answered, so open that first.
            page.locator("details.questions-door summary").click()
            page.wait_for_selector("#q-wording [data-answered=yes]", state="visible")
            card = page.locator("#q-wording")
            expect(card.locator("[data-answered=yes]")).to_contain_text(
                "Answered, waiting for the lead"
            )
            expect(card).to_contain_text("Keep the paragraph as it stands.")
            expect(card.locator("[data-answer]")).to_have_count(0)
            expect(card.locator("[data-send]")).to_have_count(0)
            expect(card.locator("textarea")).to_have_count(0)
            expect(card.get_by_role("button")).to_have_count(0)
            page.context.close()


def test_p8b_a_merge_refusal_shows_at_the_button_and_keeps_the_row(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    """Finding 2: the server's line shows beside the button that was tapped."""

    with _store(monkeypatch) as repo:
        key, _other = _three(monkeypatch, repo)
        with _served(monkeypatch) as (_server, origin, token):
            page, _errors = _page(
                browser,
                origin,
                token,
                "/evidence?" + urlencode({"target": f"projects/{key}/fleets/main"}),
            )
            row = page.locator(".merge-row")
            # CI Chromium has no Palatino, and a wider fallback wraps this
            # target. The refusal must keep that wrapped height.
            page.locator(".merge-row p").evaluate(
                """node => { node.style.fontFamily = '"Noto Serif", "DejaVu Serif", serif'; }"""
            )
            dock = page.locator(".dock").bounding_box()
            before = row.bounding_box()
            assert before["y"] + before["height"] <= dock["y"]
            posts = {"n": 0}

            def _refuse(route) -> None:
                posts["n"] += 1
                route.fulfill(
                    status=400,
                    content_type="application/json",
                    body=json.dumps({"error": "foil: checkout is dirty"}),
                )

            page.route("**/v1/act", _refuse)
            button = row.get_by_role("button", name="Merge this fleet")
            button.click()
            expect(row).to_contain_text("foil: checkout is dirty")
            # The refusal is on the summary, and the Controls door is still shut.
            expect(page.locator("#controls")).not_to_have_attribute("open", "")
            expect(page.locator("#control-error")).to_have_text("")
            expect(page.locator("#control-error")).not_to_contain_text("dirty")
            # The button stays for a retry, and the row keeps its height above
            # the dock: the refusal replaces the target line rather than adding one.
            expect(button).to_be_enabled()
            after = row.bounding_box()
            assert after["height"] == before["height"], (before, after)
            assert after["y"] + after["height"] <= dock["y"]
            button.click()
            page.wait_for_timeout(200)
            assert posts["n"] == 2
            page.context.close()


def test_p8b_every_quote_and_reply_field_has_a_label(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    """Finding 3: a label names each range input and the seat reply box."""

    with _store(monkeypatch) as repo:
        key, _other = _three(monkeypatch, repo)
        with _served(monkeypatch) as (_server, origin, token):
            file_page, _errors = _page(
                browser,
                origin,
                token,
                "/evidence?"
                + urlencode({"target": f"projects/{key}/fleets/main/board/status.md"}),
            )
            expect(file_page.get_by_label("Lines from")).to_have_count(1)
            expect(file_page.get_by_label("Lines to")).to_have_count(1)
            file_page.get_by_label("Lines from").fill("2")
            file_page.get_by_label("Lines to").fill("3")
            picked = file_page.locator("ol.pick li.picked")
            expect(picked).to_have_count(2)
            file_page.context.close()
            seat_page, _errors = _page(
                browser,
                origin,
                token,
                "/evidence?"
                + urlencode({"target": f"projects/{key}/fleets/main/seats/lead"}),
            )
            seat_box = seat_page.get_by_label("Or reply in words")
            expect(seat_box).to_have_count(1)
            seat_box.fill("The seat can be labelled.")
            expect(seat_box).to_have_value("The seat can be labelled.")
            seat_page.context.close()
