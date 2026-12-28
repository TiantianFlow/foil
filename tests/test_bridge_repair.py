"""Repair checks for the Bridge home and the goal page."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from playwright.sync_api import Browser, Page, expect, sync_playwright

from foil.overview import short_ask
from foil.project import foil_root
from foil.store import fleet_dir
from tests.overview_home_fixture import FIRST_TITLE, plant_busy_home
from tests.playwright_launch import chromium_launch_options
from tests.test_answer import _question
from tests.test_bridge_evidence import _registry, _seat
from tests.test_bridge_home import _key
from tests.test_bridge_phone import _served, _store

PHONE = {"width": 390, "height": 844}


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        launched = playwright.chromium.launch(**chromium_launch_options())
        yield launched
        launched.close()


def _home(browser: Browser, origin: str, token: str, locale: str = "en-US") -> Page:
    context = browser.new_context(viewport=PHONE, locale=locale)
    page = context.new_page()
    page.goto(f"{origin}/?token={token}")
    page.wait_for_function("() => typeof window.loadHome === 'function'")
    page.wait_for_function(
        "() => !document.querySelector('#fleets .loading')"
        " && !document.querySelector('#questions .loading')"
    )
    return page


def _on_screen(page: Page, selector: str) -> None:
    box = page.locator(selector).first.bounding_box()
    assert box is not None
    assert box["y"] >= 0
    assert box["y"] + box["height"] <= PHONE["height"]
    assert page.evaluate("() => window.scrollY") == 0


def test_the_first_phone_screen_shows_totals_and_the_first_goal(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    with _store(monkeypatch) as repo:
        plant_busy_home(repo)
        with _served(monkeypatch) as (_server, origin, token):
            page = _home(browser, origin, token)
            expect(page.locator("#totals")).to_be_visible()
            expect(page.locator("#totals")).to_contain_text("Waiting for you")
            expect(page.locator("#questions button.ask")).to_have_count(3)
            expect(page.locator("#questions .ask-more")).to_have_text("10 more")
            expect(page.locator("#since-items")).to_be_hidden()
            first = page.locator("#fleets a.row").first
            expect(first).to_contain_text(FIRST_TITLE)
            _on_screen(page, "#totals")
            _on_screen(page, "#fleets a.row")
            card = page.locator("#questions .card.ask-line").first
            expect(card.locator("button.ask")).to_have_text("Decide item 00?")
            expect(card.locator("a.ask-goal")).to_be_hidden()
            card.locator("button.ask").click()
            named = card.locator("a.ask-goal")
            expect(named).to_be_visible()
            expect(named).to_have_text(FIRST_TITLE)
            href = named.get_attribute("href") or ""
            assert "/evidence?" in href
            assert "fleets%2Fmain" in href or "fleets/main" in href
            expect(card.get_by_role("button", name="keep")).to_be_visible()
            page.context.close()


def test_a_dotted_ask_stays_whole_on_the_home(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    ask = "Publish foil 0.7.6 to PyPI"
    assert short_ask(ask) == ask
    assert short_ask("Run release-plugin.sh now.") == "Run release-plugin.sh now."
    assert short_ask("先做完。然后停下。") == "先做完。"
    with _store(monkeypatch) as repo:
        _question(repo)
        board = fleet_dir(repo, "main") / "board" / "status.md"
        text = board.read_text(encoding="utf-8")
        board.write_text(text.replace("Which reading?", ask), encoding="utf-8")
        with _served(monkeypatch) as (_server, origin, token):
            page = _home(browser, origin, token)
            expect(page.locator("#questions button.ask").first).to_have_text(ask)
            page.context.close()
            board.write_text(
                text.replace("Which reading?", "先做完。然后停下。"), encoding="utf-8"
            )
            chinese = _home(browser, origin, token, locale="zh-CN")
            expect(chinese.locator("#questions button.ask").first).to_have_text("先做完。")
            chinese.context.close()


def test_an_untitled_goal_is_named_by_its_first_sentence(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    with _store(monkeypatch) as repo:
        _registry(repo, "main", {"lead": _seat("lead", "foil/goal-main")})
        board = fleet_dir(repo, "main") / "board"
        board.mkdir(parents=True, exist_ok=True)
        (board / "status.md").write_text(
            "---\ncontract: status/v1\nstate: working\n"
            "updated: 2026-12-28T12:00:00Z\n---\n\n"
            "# Goal\n\nShip the invented glossary.\n",
            encoding="utf-8",
        )
        with _served(monkeypatch) as (_server, origin, token):
            page = _home(browser, origin, token)
            expect(page.locator("#fleets .fleet-name").first).to_have_text(
                "Ship the invented glossary."
            )
            page.context.close()


def test_a_finished_goal_keeps_its_question_off_the_home(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    with _store(monkeypatch) as repo:
        _question(repo)
        fleet = foil_root(repo) / "fleets" / "main"
        board = fleet / "board"
        old = (datetime.now(UTC) - timedelta(days=8)).strftime("%Y-%m-%dT%H:%M:%SZ")
        (board / "status.md").write_text(
            "---\ncontract: status/v1\nstate: done\n"
            f"updated: {old}\n"
            "questions:\n"
            "  - id: leftover\n"
            "    ask: Still keep this?\n"
            "    options: [keep, drop]\n"
            "    owner: human\n"
            "---\n\n## Mandate\n\nDone when: the reading is chosen.\n",
            encoding="utf-8",
        )
        (fleet / "run").mkdir(parents=True, exist_ok=True)
        (fleet / "run" / "status.log").write_text(
            json.dumps(
                {
                    "time": old,
                    "updated": old,
                    "file": "ok",
                    "state": "done",
                    "title": "",
                    "now": "",
                    "next": "",
                    "wait_on": "",
                    "check_at": "",
                    "result": "",
                    "questions": [{"id": "leftover", "title": "Still keep this?"}],
                },
                separators=(",", ":"),
            )
            + "\n",
            encoding="utf-8",
        )
        key = _key(repo)
        with _served(monkeypatch) as (_server, origin, token):
            page = _home(browser, origin, token)
            expect(page.locator("#questions")).not_to_contain_text("Still keep this?")
            expect(page.locator("#finished-fold")).to_be_visible()
            page.goto(f"{origin}/evidence?target=projects/{key}/fleets/main&token={token}")
            expect(page.get_by_text("Still keep this?", exact=True).first).to_be_visible()
            page.context.close()


def test_undelivered_mail_shows_on_the_row_and_the_goal_page(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    with _store(monkeypatch) as repo:
        _question(repo)
        board = fleet_dir(repo, "main") / "board"
        mailbox = board / "mail" / "lead"
        mailbox.mkdir(parents=True, exist_ok=True)
        (mailbox / "20200101T000000Z-user-abcdabcd.md").write_text(
            "---\ncontract: mail/v1\nfrom: user\nto: lead\n"
            "time: 2020-01-01T00:00:00Z\n---\n\nPlease read this.\n",
            encoding="utf-8",
        )
        key = _key(repo)
        with _served(monkeypatch) as (_server, origin, token):
            page = _home(browser, origin, token)
            expect(page.locator("#fleets .fleet-alert").first).to_have_text(
                "1 not delivered"
            )
            page.goto(f"{origin}/evidence?target=projects/{key}/fleets/main&token={token}")
            expect(page.locator(".fleet-alert")).to_have_text("1 not delivered")
            page.context.close()


def test_a_returned_task_names_the_result_and_the_seat(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    with _store(monkeypatch) as repo:
        _registry(
            repo,
            "main",
            {
                "lead": _seat("lead", "foil/goal-main"),
                "builder-1": _seat("builder-1", "foil/builder"),
            },
        )
        board = fleet_dir(repo, "main") / "board"
        board.mkdir(parents=True, exist_ok=True)
        (board / "status.md").write_text(
            "---\ncontract: status/v1\nstate: working\n"
            "title: Harbor lights\n"
            "updated: 2026-12-28T12:00:00Z\n---\n\n"
            "## Mandate\n\nDone when: the lights work.\n",
            encoding="utf-8",
        )
        (board / "tasks").mkdir(parents=True, exist_ok=True)
        (board / "tasks" / "t1.md").write_text(
            "---\ncontract: task/v1\nid: t1\nowner: builder-1\nstate: open\n"
            "acceptance: ok\n---\n# Wire the lamp\n",
            encoding="utf-8",
        )
        (board / "mail" / "builder-1").mkdir(parents=True, exist_ok=True)
        (board / "mail" / "lead").mkdir(parents=True, exist_ok=True)
        (board / "mail" / "builder-1" / "20261228T120000Z-lead-aaaaaaaa.md").write_text(
            "---\ncontract: mail/v1\nfrom: lead\nto: builder-1\n"
            "time: 2026-12-28T12:00:00Z\n---\n\nPlease do tasks/t1.md\n",
            encoding="utf-8",
        )
        (board / "results").mkdir(parents=True, exist_ok=True)
        (board / "results" / "t1.md").write_text(
            "---\ncontract: result/v1\ntask: t1\nauthor: builder-1\n"
            "outcome: pass\n---\nDone.\n",
            encoding="utf-8",
        )
        (board / "mail" / "lead" / "20261228T130000Z-builder-1-bbbbbbbb.md").write_text(
            "---\ncontract: mail/v1\nfrom: builder-1\nto: lead\n"
            "time: 2026-12-28T13:00:00Z\n---\n\nSee results/t1.md\n",
            encoding="utf-8",
        )
        key = _key(repo)
        with _served(monkeypatch) as (_server, origin, token):
            page = browser.new_context(viewport=PHONE, locale="en-US").new_page()
            page.goto(
                f"{origin}/evidence?target=projects/{key}/fleets/main&token={token}"
            )
            row = page.locator("#timeline-list li[data-kind='returned']").first
            expect(row).to_contain_text("Returned")
            expect(row).to_contain_text("pass")
            expect(row).to_contain_text("builder-1")
            page.context.close()
            chinese = browser.new_context(viewport=PHONE, locale="zh-CN").new_page()
            chinese.goto(
                f"{origin}/evidence?target=projects/{key}/fleets/main&token={token}"
            )
            zh = chinese.locator("#timeline-list li[data-kind='returned']").first
            expect(zh).to_contain_text("交回")
            expect(zh).to_contain_text("通过")
            expect(zh).to_contain_text("builder-1")
            chinese.context.close()
