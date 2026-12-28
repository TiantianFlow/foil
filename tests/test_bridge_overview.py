"""Bridge overview page: language, since-you-left, refresh, and widths."""

from __future__ import annotations

import subprocess
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from foil_bridge.overview import snapshot
from foil_bridge.words import reason_line
from playwright.sync_api import Browser, expect, sync_playwright

from foil.inbox import projects
from foil.store import fleet_dir
from tests.playwright_launch import chromium_launch_options
from tests.test_answer import _question
from tests.test_bridge_phone import VIEW, _home, _served, _store, _three


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        launched = playwright.chromium.launch(**chromium_launch_options())
        yield launched
        launched.close()


def test_home_has_no_side_scroll_at_the_four_widths_and_both_schemes(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    with _store(monkeypatch) as repo:
        _three(monkeypatch, repo)
        with _served(monkeypatch) as (_server, origin, token):
            for width in (320, 360, 390, 430):
                for scheme in ("light", "dark"):
                    context = browser.new_context(
                        viewport={"width": width, "height": 740},
                        color_scheme=scheme,
                    )
                    page = context.new_page()
                    page.goto(f"{origin}/?token={token}")
                    page.wait_for_function("() => typeof window.loadHome === 'function'")
                    expect(page.locator("#goals-heading")).to_have_text("Goals")
                    assert page.evaluate("() => document.scrollingElement.scrollWidth") <= width
                    context.close()


def test_home_words_follow_the_browser_language(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    with _store(monkeypatch) as repo:
        _three(monkeypatch, repo)
        with _served(monkeypatch) as (_server, origin, token):
            english = browser.new_context(viewport=VIEW, locale="en-US")
            page = english.new_page()
            page.goto(f"{origin}/?token={token}")
            expect(page.locator("#goals-heading")).to_have_text("Goals")
            expect(page.locator("html")).to_have_attribute("lang", "en")
            english.close()
            chinese = browser.new_context(viewport=VIEW, locale="zh-CN")
            page = chinese.new_page()
            page.goto(f"{origin}/?token={token}")
            expect(page.locator("#goals-heading")).to_have_text("目标")
            expect(page.locator("html")).to_have_attribute("lang", "zh")
            expect(page.locator("ul.fleets .state-mark").first).to_contain_text("等你")
            chinese.close()


def test_since_you_left_survives_a_refresh_and_starts_after_ten_minutes(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    with _store(monkeypatch) as repo:
        _question(repo)
        with _served(monkeypatch) as (_server, origin, token):
            page = _home(browser, origin, token)
            page.evaluate(
                """() => {
                  const iso = (ms) => new Date(ms).toISOString().replace(/\\.\\d{3}Z$/, "Z");
                  const now = Date.now();
                  localStorage.setItem("foil.last", iso(now - 60 * 1000));
                  localStorage.setItem("foil.seen", iso(now - 2 * 3600 * 1000));
                }"""
            )
            board = fleet_dir(repo, "main") / "board" / "status.md"
            text = board.read_text(encoding="utf-8")
            board.write_text(text.replace("state: working", "state: blocked"), encoding="utf-8")
            page.reload()
            expect(page.locator("#since-you-left")).to_be_visible()
            listed = page.locator("#since-items").inner_text()
            page.reload()
            expect(page.locator("#since-you-left")).to_be_visible()
            expect(page.locator("#since-items")).to_contain_text(listed.split("\n")[0])
            page.locator("#since-got-it").click()
            expect(page.locator("#since-you-left")).to_be_hidden()
            page.evaluate(
                """() => {
                  const at = localStorage.getItem("foil.last");
                  const then = new Date(Date.parse(at) - 11 * 60 * 1000)
                    .toISOString().replace(/\\.\\d{3}Z$/, "Z");
                  localStorage.setItem("foil.last", then);
                }"""
            )
            board.write_text(text.replace("state: working", "state: done"), encoding="utf-8")
            page.evaluate("() => document.dispatchEvent(new Event('visibilitychange'))")
            page.reload()
            expect(page.locator("#since-you-left")).to_be_visible()


def test_fifty_events_load_the_home_once(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    with _store(monkeypatch) as repo:
        _question(repo)
        with _served(monkeypatch) as (_server, origin, token):
            context = browser.new_context(viewport=VIEW)
            context.add_init_script(
                """
                window.__sources = [];
                const Orig = window.EventSource;
                window.EventSource = function (url) {
                  const source = new Orig(url);
                  window.__sources.push(source);
                  return source;
                };
                window.EventSource.prototype = Orig.prototype;
                """
            )
            page = context.new_page()
            page.goto(f"{origin}/?token={token}")
            page.wait_for_function("() => typeof window.loadHome === 'function'")
            page.wait_for_function("() => !document.querySelector('#fleets .loading')")
            expect(page.locator("#goals-heading")).to_have_text("Goals")
            loads = {"n": 0}

            def _count(route) -> None:
                loads["n"] += 1
                route.continue_()

            page.route("**/v1/overview**", _count)
            page.evaluate(
                """() => {
                  const source = window.__sources[0];
                  for (let i = 0; i < 50; i += 1) {
                    source.onmessage({ data: "{}" });
                  }
                }"""
            )
            page.wait_for_timeout(1200)
            assert loads["n"] == 1
            context.close()


def test_a_draft_survives_refresh_and_stale_and_401(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    with _store(monkeypatch) as repo:
        _question(repo)
        with _served(monkeypatch) as (_server, origin, token):
            page = _home(browser, origin, token)
            field = page.locator("#questions textarea").first
            field.fill("keep this draft")
            field.focus()
            page.evaluate("() => window.loadHome()")
            expect(field).to_have_value("keep this draft")
            page.route("**/v1/overview**", lambda route: route.abort("failed"))
            page.evaluate("() => window.loadHome()")
            expect(page.locator("#fleets [data-stale]")).to_be_visible()
            expect(field).to_have_value("keep this draft")
            page.unroute("**/v1/overview**")
            page.route("**/v1/overview**", lambda route: route.fulfill(status=401, body=b""))
            page.evaluate("() => window.loadHome()")
            expect(page.locator("#lede")).to_contain_text("This machine refused the page.")
            expect(field).to_have_value("keep this draft")


def test_a_long_ask_stays_short_until_the_card_is_opened(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    ask = (
        "Please decide whether the opening paragraph should stay, and then say why "
        "the reader needs that sentence, with the harm named in the first line. "
        "Keep the existing names. Do not add a second question in the same card, "
        "and do not paste the rest of the note into the ask. The person answering "
        "should see this whole text only after they open the card on the home. "
        "Until then the list stays short enough to scan on a phone screen. "
        "This invented ask is longer than seven hundred characters so the home "
        "cannot fill the list with the raw question. Count the letters if needed: "
        "the record keeps every character, and the card shows the first sentence. "
        "The extra clause is only here so the invented ask is at least 707 characters."
    )
    assert len(ask) >= 707
    with _store(monkeypatch) as repo:
        _question(repo)
        board = fleet_dir(repo, "main") / "board" / "status.md"
        text = board.read_text(encoding="utf-8")
        board.write_text(text.replace("Which reading?", ask), encoding="utf-8")
        with _served(monkeypatch) as (_server, origin, token):
            page = _home(browser, origin, token)
            payload = page.evaluate(
                """async (token) => {
                  const response = await fetch("/v1/overview", {
                    headers: { Authorization: "Bearer " + token },
                  });
                  return response.json();
                }""",
                token,
            )
            asks = [
                question["ask"]
                for goal in payload["goals"]
                for question in goal["questions"]
                if question["id"] == "reading"
            ]
            assert asks == [ask]
            card = page.locator("#questions article.card").first
            expect(card.locator("a.ask")).not_to_have_text(ask)
            assert ask[-40:] not in card.inner_text()
            expect(card.get_by_role("button", name="keep")).to_be_hidden()
            card.get_by_role("button", name="Show full question").click()
            expect(card).to_contain_text(ask)
            expect(card.get_by_role("button", name="keep")).to_be_visible()


def test_goal_page_shows_the_timeline(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    with _store(monkeypatch) as repo:
        key, _other = _three(monkeypatch, repo)
        with _served(monkeypatch) as (_server, origin, token):
            page = _home(browser, origin, token)
            page.locator("ul.fleets a.row").first.click()
            expect(page.locator("#timeline")).to_be_visible()
            expect(page.locator("#timeline h2")).to_have_text("Timeline")
            chinese = browser.new_context(viewport=VIEW, locale="zh-CN")
            other = chinese.new_page()
            other.goto(
                f"{origin}/evidence?target=projects/{key}/fleets/main&token={token}"
            )
            expect(other.locator("html")).to_have_attribute("lang", "zh")
            expect(other.locator("#timeline h2")).to_have_text("经过")
            stamp = page.locator("#timeline time").first
            expect(stamp).to_be_visible()
            box = stamp.bounding_box()
            assert box is not None and box["height"] < 28
            assert box["width"] > 120
            chinese.close()


def test_a_refused_status_names_the_line_and_hides_salvaged_now(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    with _store(monkeypatch) as repo:
        _question(repo)
        board = fleet_dir(repo, "main") / "board" / "status.md"
        board.write_text(
            "---\ncontract: status/v1\nstate: working\n"
            "now: fix #12\n"
            "updated: 2026-11-22T12:00:00Z\n"
            "---\n\n## Mandate\n\nDone when: the reading is chosen.\n",
            encoding="utf-8",
        )
        with _served(monkeypatch) as (_server, origin, token):
            page = _home(browser, origin, token)
            row = page.locator("ul.fleets a.row").first
            expect(row).to_contain_text("Can't tell")
            expect(row).to_contain_text("status.md can't be read at line")
            assert "fix #12" not in row.inner_text()
            payload = page.evaluate(
                """async (token) => {
                  const response = await fetch("/v1/overview", {
                    headers: { Authorization: "Bearer " + token },
                  });
                  return response.json();
                }""",
                token,
            )
            goal = payload["goals"][0]
            assert goal["status_file"] == "refused"
            assert goal["now"]["text"] == ""
            assert "fix #12" not in str(goal.get("now"))
            page.locator("ul.fleets a.row").first.click()
            expect(page.locator("#timeline")).to_be_visible()
            assert "fix #12" not in page.locator("#timeline").inner_text()


def test_a_future_check_time_is_not_shown_as_just_now(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    with _store(monkeypatch) as repo:
        _question(repo)
        board = fleet_dir(repo, "main") / "board" / "status.md"
        stamp = (datetime.now(UTC) + timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
        board.write_text(
            "---\ncontract: status/v1\nstate: working\n"
            "updated: 2026-11-22T12:00:00Z\n"
            "wait_on: the outside review\n"
            f"check_at: {stamp}\n"
            "---\n\n## Mandate\n\nDone when: the review lands.\n",
            encoding="utf-8",
        )
        with _served(monkeypatch) as (_server, origin, token):
            page = _home(browser, origin, token)
            row = page.locator("ul.fleets a.row").first
            expect(row).to_contain_text("Waiting on others")
            text = row.inner_text()
            assert "just now" not in text
            assert "in " in text
            assert "ago" not in text


def test_a_words_reply_shows_the_answer_and_drops_the_controls(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    with _store(monkeypatch) as repo:
        _question(repo)
        with _served(monkeypatch) as (_server, origin, token):
            page = _home(browser, origin, token)
            card = page.locator("#questions article.card").first
            field = card.locator("textarea")
            field.fill("keep this reply")
            field.evaluate("node => node.focus()")
            card.get_by_role("button", name="Send this reply").evaluate("node => node.click()")
            expect(card).to_contain_text("Answered, waiting for the lead")
            expect(card).to_contain_text("keep this reply")
            expect(card.locator("textarea")).to_have_count(0)
            expect(card.get_by_role("button", name="Send this reply")).to_have_count(0)


def test_the_first_home_paint_does_not_wait_for_a_second_overview(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    with _store(monkeypatch) as repo:
        _three(monkeypatch, repo)
        with _served(monkeypatch) as (_server, origin, token):
            seen = {"n": 0}
            held: list = []

            def hold_later(route):
                seen["n"] += 1
                if seen["n"] == 1:
                    route.continue_()
                    return
                held.append(route)

            context = browser.new_context(viewport=VIEW)
            page = context.new_page()
            page.route("**/v1/overview**", hold_later)
            page.goto(f"{origin}/?token={token}")
            expect(page.locator("#fleets a.row").first).to_be_visible()
            expect(page.locator("#fleets")).not_to_contain_text("Loading.")
            for route in held:
                route.continue_()
            context.close()


def test_goal_page_words_follow_accept_language(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    with _store(monkeypatch) as repo:
        key, _other = _three(monkeypatch, repo)
        with _served(monkeypatch) as (_server, origin, token):
            chinese = browser.new_context(viewport=VIEW, locale="zh-CN")
            page = chinese.new_page()
            page.goto(
                f"{origin}/evidence?target=projects/{key}/fleets/main&token={token}"
            )
            expect(page.locator("html")).to_have_attribute("lang", "zh")
            expect(page.locator(".crumbs")).to_contain_text("首页")
            expect(page.locator(".fleet-head h2")).to_have_text("目标")
            expect(page.locator("#show-goal")).to_have_text("显示完整目标")
            chinese.close()


def test_a_quiet_reason_names_the_duration() -> None:
    line = reason_line(
        {"reason": "quiet", "since": "2026-11-22T12:00:00Z"},
        "en",
    )
    assert line.startswith("Quiet for ")
    assert line != "Quiet for "
    asked = reason_line(
        {"reason": "question", "since": "2026-11-22T12:00:00Z"},
        "en",
    )
    assert "2026-11-22T12:00:00Z" not in asked
    assert asked.startswith("Asked ")


def test_overview_snapshot_asks_git_once_per_project(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with _store(monkeypatch) as repo:
        _three(monkeypatch, repo)
        calls = {"git": 0}
        original = subprocess.run

        def counted(*args, **kwargs):
            command = args[0] if args else kwargs.get("args")
            if (
                isinstance(command, (list, tuple))
                and command
                and "git" in str(command[0])
                and "rev-parse" in command
            ):
                calls["git"] += 1
            return original(*args, **kwargs)

        monkeypatch.setattr(subprocess, "run", counted)
        snapshot()
        # projects() asks once per checkout. One overview read keeps that
        # answer, so enrich and news do not ask again for each fleet.
        assert calls["git"] <= max(2, len(projects()) + 1)
