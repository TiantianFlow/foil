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
from foil.overview import short_ask
from foil.store import fleet_dir
from tests.playwright_launch import chromium_launch_options
from tests.test_answer import _question
from tests.test_bridge_phone import LONG, VIEW, _home, _served, _store, _three


def _open_home_ask(page) -> None:
    page.locator("#questions button.ask").first.click()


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
            page.locator("#since-count").click()
            listed = page.locator("#since-items").inner_text()
            page.reload()
            expect(page.locator("#since-you-left")).to_be_visible()
            page.locator("#since-count").click()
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
            _open_home_ask(page)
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
            expect(card.locator("button.ask")).not_to_have_text(ask)
            assert ask[-40:] not in card.inner_text()
            expect(card.get_by_role("button", name="keep")).to_be_hidden()
            card.locator("button.ask").click()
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
            page.wait_for_function(
                """() => {
                  const node = document.querySelector("#timeline time");
                  return node && /^\\d{2}:\\d{2}$/.test(node.textContent || "");
                }"""
            )
            shown = stamp.inner_text()
            assert "T" not in shown and "Z" not in shown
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
            card.locator("button.ask").click()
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
        from foil.project import _common_kept

        _common_kept.clear()
        snapshot()
        first = calls["git"]
        # projects() asks once per checkout. One overview read keeps that
        # answer, so enrich and news do not ask again for each fleet.
        assert first <= max(2, len(projects()) + 1)
        snapshot()
        # A later request asks no git while each checkout and its .git stay put.
        assert calls["git"] == first


LONG_ASK = (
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


def test_timeline_shows_local_clock_not_a_utc_stamp(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    with _store(monkeypatch) as repo:
        key, _other = _three(monkeypatch, repo)
        with _served(monkeypatch) as (_server, origin, token):
            context = browser.new_context(
                viewport=VIEW, locale="en-US", timezone_id="America/Toronto"
            )
            page = context.new_page()
            page.goto(
                f"{origin}/evidence?target=projects/{key}/fleets/main&token={token}"
            )
            stamp = page.locator("#timeline time").first
            expect(stamp).to_be_visible()
            page.wait_for_function(
                """() => {
                  const node = document.querySelector("#timeline time");
                  return node && /^\\d{2}:\\d{2}$/.test(node.textContent || "");
                }"""
            )
            shown = stamp.inner_text()
            iso = stamp.get_attribute("datetime") or ""
            assert "T" not in shown and "Z" not in shown
            assert shown == page.evaluate(
                """(stamp) => {
                  const date = new Date(stamp);
                  const hh = String(date.getHours()).padStart(2, "0");
                  const mm = String(date.getMinutes()).padStart(2, "0");
                  return hh + ":" + mm;
                }""",
                iso,
            )
            context.close()


def test_timeline_shortens_a_long_ask(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    assert len(LONG_ASK) >= 707
    with _store(monkeypatch) as repo:
        _question(repo)
        board = fleet_dir(repo, "main") / "board" / "status.md"
        text = board.read_text(encoding="utf-8")
        board.write_text(text.replace("Which reading?", LONG_ASK), encoding="utf-8")
        with _served(monkeypatch) as (_server, origin, token):
            page = _home(browser, origin, token)
            page.locator("ul.fleets a.row").first.click()
            timeline = page.locator("#timeline")
            expect(timeline).to_be_visible()
            listed = timeline.inner_text()
            assert LONG_ASK not in listed
            assert LONG_ASK[-40:] not in listed
            expect(page.locator(".fleet-question .ask-head")).to_contain_text(LONG_ASK[:40])


def test_goal_page_heading_is_the_goal_title(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    with _store(monkeypatch) as repo:
        key, _other = _three(monkeypatch, repo)
        with _served(monkeypatch) as (_server, origin, token):
            page = _home(browser, origin, token)
            page.locator("ul.fleets a.row").first.click()
            title = short_ask(LONG, 80)
            expect(page.locator("h1")).to_have_text(title)
            expect(page.locator(".crumbs")).to_contain_text(key)
            expect(page.locator(".goal-place")).to_have_text("main")


def test_since_you_left_writes_the_count_in_words(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    with _store(monkeypatch) as repo:
        _three(monkeypatch, repo)
        board = fleet_dir(repo, "index") / "board" / "status.md"
        with _served(monkeypatch) as (_server, origin, token):
            page = _home(browser, origin, token)
            page.evaluate(
                """() => {
                  const iso = (ms) => new Date(ms).toISOString().replace(/\\.\\d{3}Z$/, "Z");
                  const then = iso(Date.now() - 11 * 60 * 1000);
                  localStorage.setItem("foil.last", then);
                  localStorage.setItem("foil.seen", then);
                }"""
            )
            now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
            board.write_text(
                "---\ncontract: status/v1\nstate: done\n"
                f"updated: {now}\n"
                "title: Glossary shipped\n"
                "result: The glossary is on the shelf.\n"
                "---\n\n## Mandate\n\nIndex the glossary.\n",
                encoding="utf-8",
            )
            page.reload()
            expect(page.locator("#since-you-left")).to_be_visible()
            count = page.locator("#since-count").inner_text()
            assert count != "1" and count != "2"
            assert "change" in count.lower() or "项" in count
            page.locator("#since-count").click()
            listed = page.locator("#since-items").inner_text()
            assert "Glossary shipped · Glossary shipped" not in listed
            chinese = browser.new_context(viewport=VIEW, locale="zh-CN")
            other = chinese.new_page()
            other.goto(f"{origin}/?token={token}")
            other.wait_for_function("() => typeof window.loadHome === 'function'")
            other.evaluate(
                """() => {
                  const iso = (ms) => new Date(ms).toISOString().replace(/\\.\\d{3}Z$/, "Z");
                  const then = iso(Date.now() - 11 * 60 * 1000);
                  localStorage.setItem("foil.last", then);
                  localStorage.setItem("foil.seen", then);
                }"""
            )
            other.reload()
            expect(other.locator("#since-you-left")).to_be_visible()
            zh_count = other.locator("#since-count").inner_text()
            assert zh_count not in {"1", "2"}
            assert "项" in zh_count or "变化" in zh_count
            chinese.close()


def test_home_and_goal_text_is_at_least_16px(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    with _store(monkeypatch) as repo:
        key, _other = _three(monkeypatch, repo)
        with _served(monkeypatch) as (_server, origin, token):
            page = _home(browser, origin, token)
            sizes = page.evaluate(
                """() => [".quiet", ".tabs .tab"].map((sel) => {
                  const node = document.querySelector(sel);
                  return [sel, node ? parseFloat(getComputedStyle(node).fontSize) : 0];
                })"""
            )
            assert all(size >= 16 for _sel, size in sizes), sizes
            page.goto(
                f"{origin}/evidence?target=projects/{key}/fleets/main&token={token}"
            )
            goal = page.evaluate(
                """() => [".quiet", ".crumbs", "li", ".mono"].map((sel) => {
                  const node = document.querySelector(sel);
                  return [sel, node ? parseFloat(getComputedStyle(node).fontSize) : 16];
                })"""
            )
            assert all(size >= 16 for _sel, size in goal), goal
            clipped = page.evaluate(
                """() => {
                  const heading = document.querySelector("h1");
                  return heading ? heading.scrollHeight > heading.clientHeight + 1 : false;
                }"""
            )
            assert clipped is False


def test_goal_page_evidence_and_controls_follow_chinese(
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
            expect(page.locator("#evidence summary")).to_have_text("依据")
            expect(page.locator("#controls summary")).to_have_text("控制")
            chinese.close()


TITLE_79 = "Revise the opening paragraph so the reader learns the problem and the harm"
NOW_LONG = (
    "The lead is rewriting the opening so the harm is named in the first line, "
    "then checking that the rest of the note still uses the same names."
)


def test_a_long_goal_row_stays_within_two_lines_at_390(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    """Titles of 69 to 79 characters were the tall rows. Clamp holds them."""

    assert 69 <= len(TITLE_79) <= 79
    with _store(monkeypatch) as repo:
        key, _other = _three(monkeypatch, repo)
        board = fleet_dir(repo, "main") / "board"
        (board / "status.md").write_text(
            "---\ncontract: status/v1\nstate: working\n"
            f"title: {TITLE_79}\n"
            f"now: {NOW_LONG}\n"
            "updated: 2026-11-22T12:00:00Z\n"
            "questions:\n  - id: wording\n"
            "    ask: Keep the opening?\n"
            "    options: [keep, cut]\n    recommended: keep\n"
            "    why: The paragraph already names the harm.\n"
            "    evidence: board/status.md\n    owner: human\n"
            "---\n\n## Mandate\n\nKeep the opening.\n",
            encoding="utf-8",
        )
        with _served(monkeypatch) as (_server, origin, token):
            context = browser.new_context(viewport={"width": 390, "height": 740})
            page = context.new_page()
            page.goto(f"{origin}/?token={token}")
            page.wait_for_function("() => typeof window.loadHome === 'function'")
            row = page.locator("#fleets a.row, #needs-you a.row").filter(
                has_text=TITLE_79[:24]
            ).first
            expect(row).to_be_visible()
            measured = row.evaluate(
                """node => {
                  const lines = (sel) => {
                    const el = node.querySelector(sel);
                    if (!el) return 0;
                    const style = getComputedStyle(el);
                    const line = parseFloat(style.lineHeight) || parseFloat(style.fontSize);
                    return el.getBoundingClientRect().height / line;
                  };
                  return {
                    height: node.getBoundingClientRect().height,
                    title: lines(".fleet-name"),
                    reason: lines(".fleet-reason"),
                    now: lines(".fleet-now"),
                    clamp: getComputedStyle(node.querySelector(".fleet-name")).webkitLineClamp
                      || getComputedStyle(node.querySelector(".fleet-name")).lineClamp,
                  };
                }"""
            )
            assert measured["title"] <= 2.15, measured
            assert measured["reason"] <= 2.15, measured
            if measured["now"]:
                assert measured["now"] <= 2.15, measured
            assert measured["height"] <= 160, measured
            context.close()


LONG_PROJECT = "invented-project-key-" + ("segment-" * 18) + "tail"
LONG_SEAT = (
    "Rewrite the opening so the harm is named, then keep every later sentence "
    "on the same names and the same citations as the first draft."
)


def test_a_long_project_and_running_line_stay_within_two_lines_at_390(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    """A wrapping project key or running-seat line made a 230 px row."""

    with _store(monkeypatch) as repo:
        _three(monkeypatch, repo)
        with _served(monkeypatch) as (_server, origin, token):
            context = browser.new_context(viewport={"width": 390, "height": 740})
            page = context.new_page()
            page.goto(f"{origin}/?token={token}")
            page.wait_for_function("() => typeof window.loadHome === 'function'")
            row = page.locator("#fleets a.row").first
            expect(row).to_be_visible()
            measured = row.evaluate(
                """(node, payload) => {
                  const project = node.querySelector(".fleet-project");
                  project.textContent = payload.project;
                  let running = node.querySelector(".fleet-running");
                  if (!running) {
                    running = document.createElement("span");
                    running.className = "fleet-running quiet";
                    node.append(running);
                  }
                  running.textContent = payload.running;
                  const lines = (el) => {
                    const style = getComputedStyle(el);
                    const line = parseFloat(style.lineHeight) || parseFloat(style.fontSize);
                    return el.getBoundingClientRect().height / line;
                  };
                  return {
                    height: node.getBoundingClientRect().height,
                    project: lines(project),
                    running: lines(running),
                    projectClamp: getComputedStyle(project).webkitLineClamp
                      || getComputedStyle(project).lineClamp,
                    runningClamp: getComputedStyle(running).webkitLineClamp
                      || getComputedStyle(running).lineClamp,
                  };
                }""",
                {
                    "project": LONG_PROJECT,
                    "running": ", ".join(
                        f"worker-{index} · {LONG_SEAT}" for index in range(5)
                    ),
                },
            )
            assert measured["project"] <= 2.15, measured
            assert measured["running"] <= 2.15, measured
            assert float(measured["projectClamp"]) == 2, measured
            assert float(measured["runningClamp"]) == 2, measured
            assert measured["height"] < 230, measured
            context.close()


def test_the_first_home_load_asks_overview_once_with_a_day(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    with _store(monkeypatch) as repo:
        _three(monkeypatch, repo)
        with _served(monkeypatch) as (_server, origin, token):
            seen: list[str] = []

            def count(route):
                seen.append(route.request.url)
                route.continue_()

            context = browser.new_context(viewport=VIEW)
            page = context.new_page()
            page.route("**/v1/overview**", count)
            page.goto(f"{origin}/?token={token}")
            page.wait_for_function("() => typeof window.loadHome === 'function'")
            expect(page.locator("#fleets a.row").first).to_be_visible()
            page.wait_for_timeout(800)
            assert len(seen) == 1, seen
            assert "since=" in seen[0]
            context.close()
