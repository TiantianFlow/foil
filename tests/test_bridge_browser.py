"""The desk page in a browser: show a code, pair once, revoke.

It needs Chromium for Playwright:
`uv run --frozen --extra dev playwright install --only-shell chromium`.
`FOIL_PLAYWRIGHT_CHANNEL=chrome` uses an installed Chrome instead. Unset, the
launch has no channel and CI keeps the bundled shell.
"""

from __future__ import annotations

import contextlib
import json
import re
import threading
from collections.abc import Iterator
from urllib.parse import urlencode

import pytest
from foil_bridge.server import open_server
from playwright.sync_api import Browser, Page, expect, sync_playwright

from foil import api
from foil.bridge_cmd import read_desk_token
from foil.delivery import fleet_paused, pending_pointers
from foil.lifecycle import TmuxController
from foil.store import fleet_dir, foil_root
from tests.playwright_launch import chromium_launch_options
from tests.test_answer import _lead_mail, _question
from tests.test_bridge_evidence import _registry, _seat
from tests.test_bridge_home import _goal_ahead, _key, _master_mail, _short_repo
from tests.test_bridge_settings import _harness, _list, _update


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        launched = playwright.chromium.launch(**chromium_launch_options())
        yield launched
        launched.close()


def test_pair_once_and_revoke(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    monkeypatch.setattr("foil_bridge.tailnet.tailnet", lambda: None)
    server = open_server(0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    token = read_desk_token()
    assert token is not None
    origin = f"http://127.0.0.1:{port}"
    context = browser.new_context()
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    try:
        page.goto(f"{origin}/desk?token={token}")
        page.get_by_role("button", name="Show a code").click()
        code = page.locator("#code")
        expect(code).to_be_visible()
        expect(code).to_have_text(re.compile(r"^[2-9A-HJ-NP-Z]{8}$"))
        spent = code.inner_text()
        response = page.request.post(
            f"{origin}/v1/pair",
            data=json.dumps({"code": spent}),
            headers={"Origin": origin, "Content-Type": "application/json"},
        )
        assert response.ok
        device = response.json()["id"]
        page.reload()
        expect(page.locator("#devices")).to_contain_text(device)
        page.get_by_role("button", name="Revoke").click()
        expect(page.locator("#devices")).to_have_text("None yet.")
        offline = context.new_page()
        offline.goto(f"{origin}/offline?token={token}")
        expect(offline.locator("#offline")).to_have_text(
            "This machine can't be reached. Check Tailscale."
        )
        ready = page.evaluate(
            """() => Promise.race([
              navigator.serviceWorker.ready.then((reg) => Boolean(reg.active)),
              new Promise((resolve) => setTimeout(() => resolve(false), 5000)),
            ])"""
        )
        assert ready is True
        offline.close()
    finally:
        context.close()
        server.stopped.set()
        server.watch.stop()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
    assert errors == []


def test_home_says_loading_and_try_again_without_calling_it_offline(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    monkeypatch.setattr("foil_bridge.tailnet.tailnet", lambda: None)
    with _short_repo(monkeypatch):
        server = open_server(0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]
        token = read_desk_token()
        origin = f"http://127.0.0.1:{port}"
        context = browser.new_context()
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        try:
            page.route(
                "**/v1/home",
                lambda route: route.fulfill(status=500, body="no"),
            )
            page.goto(f"{origin}/?token={token}")
            # An HTTP refusal is not a malformed read: only a 200 whose body
            # fails the shape says "The result could not be loaded."
            expect(page.locator("#questions")).to_contain_text("This machine refused the page.")
            expect(page.locator("#questions")).not_to_contain_text(
                "The result could not be loaded."
            )
            expect(page.locator("#fleets")).to_contain_text("Try again")
            expect(page.locator("#lede")).to_have_text("This machine refused the page.")
            expect(page.locator("body")).not_to_contain_text("Check Tailscale")
            page.unroute("**/v1/home")
            held = {"go": False}

            def _hold(route) -> None:
                while not held["go"]:
                    page.wait_for_timeout(20)
                route.continue_()

            page.route("**/v1/home", _hold)
            page.locator("#questions").get_by_role("button", name="Try again").click()
            expect(page.locator("#fleets")).to_have_text("Loading.")
            expect(page.locator("#thread")).to_have_text("Loading.")
            held["go"] = True
            expect(page.locator("#fleets")).not_to_have_text("Loading.")
            expect(page.locator("#lede")).not_to_have_text("This machine refused the page.")
            page.unroute("**/v1/home")
            order = {"n": 0}

            def _stale(route) -> None:
                order["n"] += 1
                which = order["n"]
                if which == 1:
                    route.fulfill(
                        status=200,
                        content_type="application/json",
                        body='{"fleets":[],"messages":[],"questions":[],'
                        '"watches":[],"modes":[],"log":{"fleets":[]},'
                        '"working":{"running":false,"tail":""}}',
                    )
                    return
                route.fulfill(
                    status=200,
                    content_type="application/json",
                    body='{"fleets":[{"project":"kept","fleets":[{"fleet":"newer",'
                    '"rank":null,"kind":"","title":"","target":"projects/kept/fleets/newer"}]}],'
                    '"messages":[],"questions":[],"watches":[],"modes":[],'
                    '"log":{"fleets":[]},"working":{"running":false,"tail":""}}',
                )

            page.route("**/v1/home", _stale)
            page.evaluate(
                """async () => {
                  const older = window.loadHome();
                  const newer = window.loadHome();
                  await newer;
                  await older;
                }"""
            )
            expect(page.locator("#fleets")).to_contain_text("newer")
            expect(page.locator("#fleets")).to_contain_text("State unavailable")
            expect(page.locator("#fleets")).not_to_contain_text("No fleet.")
            page.unroute("**/v1/home")
            page.route(
                "**/v1/home",
                lambda route: route.fulfill(
                    status=200, content_type="application/json", body="null"
                ),
            )
            page.evaluate("() => window.loadHome()")
            expect(page.locator("#fleets")).to_contain_text("The result could not be loaded.")
            expect(page.locator("#fleets")).to_contain_text("Try again")
            # The drawn answer stands as historical, above the recovery, and is
            # not blanked; the section keeps saying why it is out of date.
            expect(page.locator("#questions")).to_contain_text("The result could not be loaded.")
            expect(page.locator("#questions [data-stale]")).to_be_visible()
            expect(page.locator("#fleets")).not_to_contain_text("Loading.")
            page.unroute("**/v1/home")
            page.route(
                "**/v1/home",
                lambda route: route.fulfill(
                    status=200,
                    content_type="application/json",
                    body='{"fleets":[],"messages":[],"questions":[],'
                    '"watches":[null],"modes":[],"log":{"fleets":[]},'
                    '"working":{"running":false,"tail":""}}',
                ),
            )
            page.evaluate("() => window.loadHome()")
            expect(page.locator("#watches")).to_contain_text("The result could not be loaded.")
            expect(page.locator("#watches")).to_contain_text("Try again")
            expect(page.locator("#fleets")).to_contain_text("The result could not be loaded.")
            expect(page.locator("#fleets")).not_to_have_text("No fleet.")
            page.unroute("**/v1/home")
            page.route(
                "**/v1/home",
                lambda route: route.fulfill(
                    status=200,
                    content_type="application/json",
                    body='{"fleets":[],"messages":[{"id":"m","from":"lead","time":"t",'
                    '"card":{"label":"Act","fields":[null]}}],'
                    '"questions":[{"project":"p","id":"q","links":[null]}],'
                    '"watches":[],"modes":[],"log":{"fleets":[]},'
                    '"working":{"running":false,"tail":""}}',
                ),
            )
            page.evaluate("() => window.loadHome()")
            assert errors == []
            for section in ("#fleets", "#plan", "#watches", "#modes", "#thread"):
                expect(page.locator(section)).to_contain_text("The result could not be loaded.")
                expect(page.locator(section)).to_contain_text("Try again")
            expect(page.locator("#questions")).to_contain_text("The result could not be loaded.")
            page.unroute("**/v1/home")
            page.route(
                "**/v1/home",
                lambda route: route.fulfill(
                    status=200,
                    content_type="application/json",
                    body='{"fleets":[],"messages":[],"questions":[{"project":"p","id":"q",'
                    '"links":[{"target":"t","path":{}}]}],'
                    '"watches":[],"modes":[],"log":{"fleets":[]},'
                    '"working":{"running":false,"tail":""}}',
                ),
            )
            page.evaluate("() => window.loadHome()")
            assert errors == []
            for section in ("#questions", "#fleets", "#plan", "#watches", "#modes", "#thread"):
                expect(page.locator(section)).to_contain_text("The result could not be loaded.")
                expect(page.locator(section)).to_contain_text("Try again")
            expect(page.locator("body")).not_to_contain_text("[object Object]")
            page.unroute("**/v1/home")
            page.route(
                "**/v1/home",
                lambda route: route.fulfill(
                    status=200,
                    content_type="application/json",
                    body='{"fleets":[{"project":"kept","fleets":[{"fleet":"main",'
                    '"rank":{},"kind":"task","title":"one","target":"projects/kept/fleets/main"}]}],'
                    '"messages":[],"questions":[],"watches":[],"modes":[],'
                    '"log":{"fleets":[]},"working":{"running":false,"tail":""}}',
                ),
            )
            page.evaluate("() => window.loadHome()")
            assert errors == []
            for section in ("#questions", "#fleets", "#plan", "#watches", "#modes", "#thread"):
                expect(page.locator(section)).to_contain_text("The result could not be loaded.")
                expect(page.locator(section)).to_contain_text("Try again")
            expect(page.locator("body")).not_to_contain_text("[object Object]")
            page.unroute("**/v1/home")
            page.route(
                "**/v1/home",
                lambda route: route.fulfill(
                    status=200,
                    content_type="application/json",
                    body='{"fleets":[],"messages":[],"questions":[{"project":"p","fleet":"main",'
                    '"id":"q1","ask":"Which?","state":"open","options":[],"links":[]}],'
                    '"watches":[],"modes":[],"log":{"fleets":[]},'
                    '"working":{"running":false,"tail":""}}',
                ),
            )
            page.evaluate("() => window.loadHome()")
            field = page.locator("#questions textarea")
            expect(field).to_be_visible()
            field.fill("keep this draft")
            field.focus()
            page.evaluate("() => window.loadHome()")
            expect(field).to_have_value("keep this draft")
            expect(field).to_be_focused()
        finally:
            context.close()
            server.stopped.set()
            server.watch.stop()
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
        assert errors == []


def test_home_answers_on_a_tap_and_leaves_a_card_until_then(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    monkeypatch.setattr("foil_bridge.tailnet.tailnet", lambda: None)
    with _short_repo(monkeypatch) as repo:
        _question(repo)
        _master_mail(
            "master",
            "card: settings\nrole: lead\nfield: permission\nvalue: ask\n\nThe lead should ask.\n",
        )
        assert api.roster_show(repo, "main", "user", "lead")["permission"] == "auto"
        server = open_server(0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]
        token = read_desk_token()
        origin = f"http://127.0.0.1:{port}"
        context = browser.new_context()
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        try:
            page.goto(f"{origin}/?token={token}")
            expect(
                page.locator("#questions").get_by_text("Which reading?", exact=True).first
            ).to_be_visible()
            _one_tap(page, "Conversation")
            expect(page.get_by_role("button", name="Apply this setting")).to_be_visible()
            assert api.roster_show(repo, "main", "user", "lead")["permission"] == "auto"
            _one_tap(page, "Home")
            page.get_by_role("button", name="keep", exact=True).click()
            expect(page.get_by_text("answered, waiting for lead")).to_be_visible()
            mail = _lead_mail(repo)[0].read_text(encoding="utf-8")
            assert mail.split("---", 2)[2].lstrip("\n").startswith("question: reading\n")
            _one_tap(page, "Conversation")
            page.get_by_role("button", name="Apply this setting").click()
            expect(page.get_by_role("button", name="Done.")).to_be_visible()
            assert api.roster_show(repo, "main", "user", "lead")["permission"] == "ask"
            ready = page.evaluate(
                """() => Promise.race([
                  navigator.serviceWorker.ready.then((reg) => Boolean(reg.active)),
                  new Promise((resolve) => setTimeout(() => resolve(false), 5000)),
                ])"""
            )
            assert ready is True
        finally:
            context.close()
            server.stopped.set()
            server.watch.stop()
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
        assert errors == []


def test_pause_is_one_tap_and_kill_asks(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    monkeypatch.setattr("foil_bridge.tailnet.tailnet", lambda: None)
    monkeypatch.setattr(TmuxController, "matches_window", lambda *args, **kwargs: False)
    killed: list = []

    def _kill(*args, **kwargs):
        killed.append((args, kwargs))
        return {"ok": True}

    monkeypatch.setattr("foil_bridge.controls.seat_kill", _kill)
    with _short_repo(monkeypatch) as repo:
        key = _key(repo)
        board = fleet_dir(repo, "main") / "board"
        board.mkdir(parents=True, exist_ok=True)
        (board / "status.md").write_text(
            "## Mandate\n\nMay decide: pause.\n", encoding="utf-8"
        )
        _registry(repo, "main", {"lead": _seat("lead", "")})
        server = open_server(0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]
        token = read_desk_token()
        origin = f"http://127.0.0.1:{port}"
        context = browser.new_context()
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        try:
            fleet = urlencode({"target": f"projects/{key}/fleets/main", "token": token})
            page.goto(f"{origin}/evidence?{fleet}")
            page.get_by_role("button", name="Pause").click()
            expect(page.get_by_role("button", name="Resume fleet")).to_be_visible()
            assert fleet_paused(fleet_dir(repo, "main")) is True
            seat = urlencode(
                {"target": f"projects/{key}/fleets/main/seats/lead", "token": token}
            )
            page.goto(f"{origin}/evidence?{seat}")
            asked: list[str] = []

            def _ask(dialog) -> None:
                asked.append(dialog.message)
                dialog.dismiss()

            page.on("dialog", _ask)
            page.get_by_role("button", name="Kill").click()
            assert asked == ["Kill?"]
            assert killed == []
            page.remove_listener("dialog", _ask)

            def _allow(dialog) -> None:
                asked.append(dialog.message)
                dialog.accept()

            page.on("dialog", _allow)
            with page.expect_response(f"{origin}/v1/control") as completed:
                page.get_by_role("button", name="Kill").click()
            assert completed.value.ok
            assert asked == ["Kill?", "Kill?"]
            assert killed and killed[0][0][2] == "user"
            assert killed[0][1]["name"] == "lead"
        finally:
            context.close()
            server.stopped.set()
            server.watch.stop()
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
        assert errors == []


def test_a_dragged_harness_order_applies_on_the_tap(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    monkeypatch.setattr("foil_bridge.tailnet.tailnet", lambda: None)
    with _short_repo(monkeypatch) as repo:
        _update(repo, "main", "user", "reviewer", "harness=claude,codex")
        key = _key(repo)
        server = open_server(0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]
        token = read_desk_token()
        origin = f"http://127.0.0.1:{port}"
        context = browser.new_context()
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        try:
            page.goto(f"{origin}/settings?project={key}&token={token}")
            items = page.locator("ol[data-role=reviewer] li")
            expect(items).to_have_count(2)
            expect(items.nth(0)).to_contain_text("claude")
            apply = page.get_by_role("button", name="Apply this order")
            items.nth(1).drag_to(items.nth(0))
            apply.click()
            expect(apply).to_be_hidden()
            assert _harness(_list(repo, "main", "user"), "reviewer") == "codex,claude"
            _update(repo, "main", "user", "reviewer", "harness=agy,claude")
            items.nth(1).drag_to(items.nth(0))
            apply.click()
            expect(page.get_by_text("now: agy,claude")).to_be_visible()
            assert _harness(_list(repo, "main", "user"), "reviewer") == "agy,claude"
        finally:
            context.close()
            server.stopped.set()
            server.watch.stop()
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
        assert errors == []


def test_a_tap_moves_a_harness_row_and_applies_like_a_drag(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    """Ruling 6: Up and Down move a row without a drag, then Apply writes it."""

    monkeypatch.setattr("foil_bridge.tailnet.tailnet", lambda: None)
    with _short_repo(monkeypatch) as repo:
        _update(repo, "main", "user", "reviewer", "harness=claude,codex")
        key = _key(repo)
        server = open_server(0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]
        token = read_desk_token()
        origin = f"http://127.0.0.1:{port}"
        context = browser.new_context()
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        try:
            page.goto(f"{origin}/settings?project={key}&token={token}")
            items = page.locator("ol[data-role=reviewer] li")
            expect(items).to_have_count(2)
            expect(items.nth(0)).to_contain_text("claude")
            apply = page.get_by_role("button", name="Apply this order")
            expect(apply).to_be_hidden()
            items.nth(1).get_by_role("button", name="Move codex up").click()
            expect(apply).to_be_visible()
            apply.click()
            expect(apply).to_be_hidden()
            assert _harness(_list(repo, "main", "user"), "reviewer") == "codex,claude"
            # The write redraws the card from the files, so the second move
            # starts from the order the first one saved.
            items = page.locator("ol[data-role=reviewer] li")
            expect(items.nth(0)).to_contain_text("codex")
            items.nth(1).get_by_role("button", name="Move claude up").click()
            apply.click()
            expect(apply).to_be_hidden()
            assert _harness(_list(repo, "main", "user"), "reviewer") == "claude,codex"
        finally:
            context.close()
            server.stopped.set()
            server.watch.stop()
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
        assert errors == []


def test_a_stale_settings_card_shows_the_diff_on_the_home(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    monkeypatch.setattr("foil_bridge.tailnet.tailnet", lambda: None)
    with _short_repo(monkeypatch) as repo:
        revision = _list(repo, "main", "user")["revision"]
        _update(repo, "main", "user", "lead", "permission=ask")
        _master_mail(
            "master",
            "card: settings\n"
            "role: lead\n"
            "field: permission\n"
            "value: auto\n"
            "before: ask\n"
            "after: auto\n"
            f"base: {revision}\n"
            "\n"
            "Too late.\n",
        )
        server = open_server(0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]
        token = read_desk_token()
        origin = f"http://127.0.0.1:{port}"
        context = browser.new_context()
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        try:
            page.goto(f"{origin}/?token={token}")
            _one_tap(page, "Conversation")
            page.get_by_role("button", name="Apply this setting").click()
            expect(page.get_by_text("now: ask")).to_be_visible()
            assert api.roster_show(repo, "main", "user", "lead")["permission"] == "ask"
        finally:
            context.close()
            server.stopped.set()
            server.watch.stop()
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
        assert errors == []


def test_selecting_lines_sends_them_to_the_owner(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    monkeypatch.setattr("foil_bridge.tailnet.tailnet", lambda: None)
    task = (
        "---\n"
        "contract: task/v1\n"
        "id: login\n"
        "owner: implementer-1\n"
        "state: open\n"
        "acceptance: the test passes\n"
        "---\n"
        "\n"
        "alpha\n"
        "beta\n"
        "gamma\n"
    )
    with _short_repo(monkeypatch) as repo:
        _registry(
            repo,
            "main",
            {"lead": _seat("lead", "main"), "implementer-1": _seat("implementer-1", "")},
        )
        board = fleet_dir(repo) / "board"
        (board / "tasks").mkdir(parents=True, exist_ok=True)
        (board / "tasks" / "login.md").write_text(task, encoding="utf-8")
        key = _key(repo)
        server = open_server(0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]
        token = read_desk_token()
        origin = f"http://127.0.0.1:{port}"
        context = browser.new_context()
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        try:
            query = urlencode(
                {"target": f"projects/{key}/fleets/main/board/tasks/login.md", "token": token}
            )
            page.goto(f"{origin}/evidence?{query}")
            lines = page.locator("ol.pick li")
            expect(lines).to_have_count(11)
            lines.nth(9).click()
            lines.nth(10).click(modifiers=["Shift"])
            page.locator("textarea").fill("Fix the check.")
            page.get_by_role("button", name="Send").click()
            expect(page.locator("[data-note]")).to_have_text("Sent to implementer-1")
            mailed = (board / "mail" / "implementer-1").glob("*.md")
            body = next(iter(mailed)).read_text(encoding="utf-8")
            assert "path: tasks/login.md" in body
            assert "lines: 10-11" in body
            assert "10|beta" in body
            assert [item["to"] for item in pending_pointers(fleet_dir(repo))] == ["implementer-1"]
        finally:
            context.close()
            server.stopped.set()
            server.watch.stop()
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
        assert errors == []


def test_home_shows_the_next_step_and_remove_clears_a_watch(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    from foil.master import directory

    monkeypatch.setattr("foil_bridge.tailnet.tailnet", lambda: None)
    with _short_repo(monkeypatch):
        root = directory()
        root.mkdir(parents=True)
        (root / "log.md").write_text(
            "## demo main\n### Next\n- record the choice\n", encoding="utf-8"
        )
        (root / "watches.md").write_text(
            "- ci 2026-11-23T12:00:00Z the review\n", encoding="utf-8"
        )
        server = open_server(0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]
        token = read_desk_token()
        origin = f"http://127.0.0.1:{port}"
        context = browser.new_context()
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        try:
            page.goto(f"{origin}/?token={token}")
            _one_tap(page, "More")
            expect(page.locator("#plan")).to_contain_text("record the choice")
            expect(page.locator("#watches")).to_contain_text("the review")
            page.get_by_role("button", name="Remove").click()
            expect(page.locator("#watches")).to_contain_text("None.")
            assert "ci" not in (root / "watches.md").read_text(encoding="utf-8")
            nudge = page.locator("#modes p").filter(has_text="nudge")
            expect(nudge).to_contain_text("observe")
            nudge.get_by_role("button", name="Act").click()
            expect(page.locator("#modes p").filter(has_text="nudge")).to_contain_text("act")
            assert "- nudge\n" in (root / "mandate.md").read_text(encoding="utf-8")
        finally:
            context.close()
            server.stopped.set()
            server.watch.stop()
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
        assert errors == []


def test_the_phone_posts_answers_and_merges_by_tapping(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    """Steps 1, 5, and 7 of the phone path, tapped on the page."""

    monkeypatch.setattr("foil_bridge.tailnet.tailnet", lambda: None)
    with _short_repo(monkeypatch) as repo:
        _question(repo)
        _goal_ahead(repo)
        key = _key(repo)
        _master_mail(
            "master",
            f"card: merge\nproject: {key}\nfleet: main\n\nMerge when it is done.\n",
            stamp="20261122T120001Z",
        )
        assert not (repo / "from-goal.txt").exists()
        server = open_server(0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]
        desk = read_desk_token()
        assert desk is not None
        origin = f"http://127.0.0.1:{port}"
        context = browser.new_context()
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        try:
            page.goto(f"{origin}/desk?{urlencode({'token': desk})}")
            page.get_by_role("button", name="Show a code").click()
            code = page.locator("#code")
            expect(code).to_be_visible()
            spent = code.inner_text()
            paired = page.request.post(
                f"{origin}/v1/pair",
                data=json.dumps({"code": spent}),
                headers={"Origin": origin, "Content-Type": "application/json"},
            )
            assert paired.ok
            token = paired.json()["token"]
            page.goto(f"{origin}/?{urlencode({'token': token})}")
            expect(
                page.locator("#questions").get_by_text("Which reading?", exact=True).first
            ).to_be_visible()
            page.get_by_role("link", name=f"{key} main Waiting for you").click()
            expect(page.get_by_role("button", name="Merge this fleet")).to_be_visible()
            page.get_by_role("button", name="Merge this fleet").click()
            expect(page.get_by_role("button", name="Merged.", exact=True)).to_be_visible()
            assert (repo / "from-goal.txt").read_text(encoding="utf-8") == "from the goal\n"
            page.get_by_role("link", name="‹ Home").click()
            expect(
                page.locator("#questions").get_by_text("Which reading?", exact=True).first
            ).to_be_visible()
            _one_tap(page, "Conversation")
            message = page.locator("#message")
            message.fill("fix the calc")
            page.locator("#say").get_by_role("button", name="Send").click()
            expect(page.get_by_text("fix the calc", exact=True)).to_be_visible()
            assert _lead_mail(repo) == []
            _one_tap(page, "Home")
            page.get_by_role("button", name="keep", exact=True).click()
            expect(page.get_by_text("answered, waiting for lead")).to_be_visible()
            mail = _lead_mail(repo)[0].read_text(encoding="utf-8")
            assert mail.split("---", 2)[2].lstrip("\n").startswith("question: reading\n")
        finally:
            context.close()
            server.stopped.set()
            server.watch.stop()
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
        assert errors == []


_RECOVERY = (
    "This machine refused the page. Open the Bridge desk on the computer running Foil "
    "and ask for a new code."
)
_HOME_BODY = (
    '{"fleets":[],"messages":[],"questions":[],"watches":[],"modes":[],'
    '"log":{"fleets":[]},"working":{"running":false,"tail":""}}'
)


def _one_tap(page: Page, name: str) -> None:
    """Open a destination tab the way a person does, by its bottom navigation name."""

    page.get_by_role("tab", name=name).click()


def _release_home_after_recovery(page: Page, status: int) -> None:
    """Start a Home read, show a 401 while it is held, then let that read settle."""

    body = json.dumps(_HOME_BODY if status == 200 else "")
    page.route("**/v1/send", lambda route: route.fulfill(status=401, body=b""))
    page.wait_for_function("() => typeof window.loadHome === 'function'")
    page.evaluate(
        f"""() => {{
          const read = window.fetch.bind(window);
          window.fetch = (url, options) => {{
            if (!String(url).includes("/v1/home")) return read(url, options);
            window.fetch = read;
            return new Promise((resolve) => {{
              window.__late = () => resolve(new Response({body}, {{
                status: {status},
                headers: {{ "Content-Type": "application/json" }},
              }}));
            }});
          }};
          const started = window.loadHome();
          window.__started = started;
        }}"""
    )
    page.wait_for_function("() => typeof window.__late === 'function'", timeout=5000)
    _one_tap(page, "Conversation")
    page.locator("#message").fill("late")
    page.locator("#say").get_by_role("button", name="Send").click()
    expect(page.locator("#lede")).to_contain_text(_RECOVERY)
    expect(page.locator("#lede").get_by_role("button", name="Try again")).to_be_visible()
    page.evaluate("() => { window.__late(); window.__late = null; }")
    page.wait_for_timeout(500)


def test_a_delayed_home_read_keeps_a_newer_401_recovery(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    """A Home response that started earlier does not erase a newer 401 recovery."""

    monkeypatch.setattr("foil_bridge.tailnet.tailnet", lambda: None)
    with _short_repo(monkeypatch):
        server = open_server(0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]
        token = read_desk_token()
        origin = f"http://127.0.0.1:{port}"
        context = browser.new_context()
        page = context.new_page()
        try:
            page.goto(f"{origin}/?token={token}")
            expect(page.locator("#lede")).not_to_contain_text(_RECOVERY)
            _release_home_after_recovery(page, 200)
            expect(page.locator("#lede")).to_contain_text(_RECOVERY)
            expect(page.locator("#lede").get_by_role("button", name="Try again")).to_be_visible()
            page.unroute("**/v1/send")
            page.reload()
            expect(page.locator("#lede")).not_to_contain_text(_RECOVERY)
            _release_home_after_recovery(page, 500)
            expect(page.locator("#lede")).to_contain_text(_RECOVERY)
            expect(page.locator("#lede").get_by_role("button", name="Try again")).to_be_visible()
            expect(page.locator("#lede")).not_to_have_text("This machine refused the page.")
        finally:
            context.close()
            server.stopped.set()
            server.watch.stop()
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)


def test_a_loaded_page_that_gets_401_offers_a_new_code_and_does_not_write_again(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    """A 401 after the page has loaded is guidance and a reload, not another write."""

    monkeypatch.setattr("foil_bridge.tailnet.tailnet", lambda: None)
    with _short_repo(monkeypatch) as repo:
        _question(repo)
        server = open_server(0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]
        token = read_desk_token()
        origin = f"http://127.0.0.1:{port}"
        context = browser.new_context()
        page = context.new_page()
        try:
            page.goto(f"{origin}/?token={token}")
            expect(
                page.locator("#questions").get_by_text("Which reading?", exact=True).first
            ).to_be_visible()
            before = len(_lead_mail(repo))
            page.route(
                "**/v1/answer",
                lambda route: route.fulfill(status=401, body=b""),
            )
            page.get_by_role("button", name="keep", exact=True).click()
            expect(page.locator("#lede")).to_contain_text(_RECOVERY)
            expect(page.get_by_role("button", name="Try again")).to_be_visible()
            page.wait_for_timeout(300)
            assert len(_lead_mail(repo)) == before
            direct = page.request.get(f"{origin}/")
            assert direct.status == 401 and direct.body() == b""
        finally:
            context.close()
            server.stopped.set()
            server.watch.stop()
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)


def test_show_a_code_does_not_wait_on_the_device_list(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    """The mint button follows the session, and a failed desk read can be retried."""

    monkeypatch.setattr("foil_bridge.tailnet.tailnet", lambda: None)
    server = open_server(0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    token = read_desk_token()
    origin = f"http://127.0.0.1:{port}"
    context = browser.new_context()
    page = context.new_page()
    try:
        held: dict[str, object] = {}

        def _hold_devices(route: object) -> None:
            held["route"] = route

        page.route("**/v1/devices", _hold_devices)
        page.goto(f"{origin}/desk?token={token}")
        mint = page.get_by_role("button", name="Show a code")
        expect(mint).to_be_enabled()
        mint.click()
        expect(page.locator("#code")).to_be_visible()
        posts = {"n": 0}

        def _count_posts(route: object) -> None:
            if route.request.method == "POST":  # type: ignore[attr-defined]
                posts["n"] += 1
            route.continue_()  # type: ignore[attr-defined]

        page.unroute("**/v1/devices")
        page.route("**/*", _count_posts)
        page.route("**/v1/session", lambda route: route.abort("failed"))
        page.reload()
        expect(page.locator("#lede")).to_contain_text(
            "This machine can't be reached. Check Tailscale."
        )
        expect(page.locator("#lede").get_by_role("button", name="Try again")).to_be_visible()
        page.locator("#lede").get_by_role("button", name="Try again").click()
        expect(page).to_have_url(re.compile(r"again=1"))
        page.wait_for_timeout(300)
        assert posts["n"] == 0
        page.unroute("**/*")
        page.unroute("**/v1/session")
        page.route("**/v1/devices", lambda route: route.fulfill(status=500, body=b""))
        page.reload()
        expect(page.locator("#lede")).to_contain_text("This machine refused the page.")
        expect(page.locator("#lede")).not_to_contain_text(
            "This machine can't be reached. Check Tailscale."
        )
        expect(page.locator("#lede").get_by_role("button", name="Try again")).to_be_visible()
        page.unroute("**/v1/devices")
        page.route(
            "**/v1/session",
            lambda route: route.fulfill(
                status=200, content_type="application/json", body=b"not-json"
            ),
        )
        page.reload()
        expect(page.locator("#lede")).to_contain_text("This machine refused the page.")
        expect(page.locator("#lede").get_by_role("button", name="Try again")).to_be_visible()
    finally:
        context.close()
        server.stopped.set()
        server.watch.stop()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_a_paired_session_keeps_a_device_list_retry(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    """A session success does not replace a device-list refusal and its retry."""

    monkeypatch.setattr("foil_bridge.tailnet.tailnet", lambda: None)
    server = open_server(0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    token = read_desk_token()
    origin = f"http://127.0.0.1:{port}"
    context = browser.new_context()
    page = context.new_page()
    try:
        held: dict[str, object] = {}

        def _hold_session(route: object) -> None:
            held["route"] = route

        page.route("**/v1/session", _hold_session)
        page.route("**/v1/devices", lambda route: route.fulfill(status=500, body=b""))
        page.goto(f"{origin}/desk?token={token}")
        expect(page.locator("#lede")).to_contain_text("This machine refused the page.")
        expect(page.locator("#lede").get_by_role("button", name="Try again")).to_be_visible()
        route = held["route"]
        route.fulfill(  # type: ignore[attr-defined]
            status=200,
            content_type="application/json",
            body=json.dumps({"kind": "device", "id": "phone"}).encode(),
        )
        expect(page.locator("#session")).to_have_text("Paired with this machine.")
        expect(page.locator("#mint")).to_be_hidden()
        expect(page.locator("#lede")).to_contain_text("This machine refused the page.")
        expect(page.locator("#lede").get_by_role("button", name="Try again")).to_be_visible()
    finally:
        context.close()
        server.stopped.set()
        server.watch.stop()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_a_malformed_device_row_offers_try_again_and_no_revoke(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    """A row missing a field is not drawn, and a real row still is."""

    monkeypatch.setattr("foil_bridge.tailnet.tailnet", lambda: None)
    server = open_server(0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    token = read_desk_token()
    origin = f"http://127.0.0.1:{port}"
    context = browser.new_context()
    page = context.new_page()
    try:
        posts = {"n": 0}

        def _count_posts(route: object) -> None:
            if route.request.method == "POST":  # type: ignore[attr-defined]
                posts["n"] += 1
            route.continue_()  # type: ignore[attr-defined]

        def _devices(body: bytes):
            def _fulfill(route: object) -> None:
                route.fulfill(  # type: ignore[attr-defined]
                    status=200, content_type="application/json", body=body
                )

            return _fulfill

        page.route("**/*", _count_posts)
        page.route("**/v1/devices", _devices(b"[{}]"))
        page.goto(f"{origin}/desk?token={token}")
        expect(page.locator("#lede")).to_contain_text("This machine refused the page.")
        expect(page.locator("#lede").get_by_role("button", name="Try again")).to_be_visible()
        expect(page.get_by_role("button", name="Revoke")).to_have_count(0)
        expect(page.locator("#devices li span:not(.refused)")).to_have_count(0)
        page.unroute("**/v1/devices")
        page.route("**/v1/devices", _devices(b"[null]"))
        page.reload()
        expect(page.locator("#lede")).to_contain_text("This machine refused the page.")
        expect(page.locator("#lede").get_by_role("button", name="Try again")).to_be_visible()
        expect(page.get_by_role("button", name="Revoke")).to_have_count(0)
        expect(page.locator("#devices li span:not(.refused)")).to_have_count(0)
        before = posts["n"]
        page.locator("#lede").get_by_role("button", name="Try again").click()
        expect(page).to_have_url(re.compile(r"again=1"))
        page.wait_for_timeout(300)
        assert posts["n"] == before
        page.unroute("**/v1/devices")
        page.route(
            "**/v1/devices",
            _devices(b'[{"id":"abcd1234abcd1234"}]'),
        )
        page.reload()
        expect(page.locator("#devices")).to_contain_text(
            "The result could not be verified."
        )
        expect(
            page.locator("#devices").get_by_role("button", name="Try again")
        ).to_be_visible()
        expect(page.locator("#devices li span:not(.refused)")).to_have_count(0)
        expect(page.get_by_role("button", name="Revoke")).to_have_count(0)
        page.unroute("**/v1/devices")
        page.route(
            "**/v1/devices",
            _devices(b'[{"id":"abcd1234abcd1234","created":"2026-12-01T00:00:00Z"}]'),
        )
        page.reload()
        expect(page.locator("#devices")).to_contain_text("abcd1234abcd1234")
        expect(page.get_by_role("button", name="Revoke")).to_have_count(1)
    finally:
        context.close()
        server.stopped.set()
        server.watch.stop()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_a_null_body_on_either_desk_read_offers_try_again(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    """A 200 whose JSON is null is a failed read, for the session and the list."""

    monkeypatch.setattr("foil_bridge.tailnet.tailnet", lambda: None)
    server = open_server(0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    token = read_desk_token()
    origin = f"http://127.0.0.1:{port}"
    context = browser.new_context()
    page = context.new_page()
    try:
        page.route(
            "**/v1/devices",
            lambda route: route.fulfill(
                status=200, content_type="application/json", body=b"null"
            ),
        )
        page.goto(f"{origin}/desk?token={token}")
        expect(page.locator("#lede")).to_contain_text("This machine refused the page.")
        expect(page.locator("#lede").get_by_role("button", name="Try again")).to_be_visible()
        expect(page.locator("#devices li span:not(.refused)")).to_have_count(0)
        page.unroute("**/v1/devices")
        page.route(
            "**/v1/session",
            lambda route: route.fulfill(
                status=200, content_type="application/json", body=b"null"
            ),
        )
        page.reload()
        expect(page.locator("#lede")).to_contain_text("This machine refused the page.")
        expect(page.locator("#lede").get_by_role("button", name="Try again")).to_be_visible()
        expect(page.locator("#session")).to_be_hidden()
    finally:
        context.close()
        server.stopped.set()
        server.watch.stop()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_show_a_code_offline_says_the_machine_cannot_be_reached(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    monkeypatch.setattr("foil_bridge.tailnet.tailnet", lambda: None)
    server = open_server(0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    token = read_desk_token()
    origin = f"http://127.0.0.1:{port}"
    context = browser.new_context()
    page = context.new_page()
    try:
        page.goto(f"{origin}/desk?token={token}")
        page.context.set_offline(True)
        page.get_by_role("button", name="Show a code").click()
        expect(page.locator("#lede")).to_contain_text(
            "This machine can't be reached. Check Tailscale."
        )
        expect(page.locator("#lede").get_by_role("button", name="Try again")).to_be_visible()
        assert page.locator("#code").is_hidden()
    finally:
        context.close()
        server.stopped.set()
        server.watch.stop()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_an_evidence_quote_and_a_desk_revoke_show_401_guidance(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    """A 401 on the evidence page and on Revoke both offer a new code."""

    monkeypatch.setattr("foil_bridge.tailnet.tailnet", lambda: None)
    with _short_repo(monkeypatch) as repo:
        key = _key(repo)
        board = fleet_dir(repo, "main") / "board"
        board.mkdir(parents=True, exist_ok=True)
        (board / "status.md").write_text("## Mandate\n\nOne line.\n", encoding="utf-8")
        server = open_server(0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]
        token = read_desk_token()
        origin = f"http://127.0.0.1:{port}"
        context = browser.new_context()
        page = context.new_page()
        try:
            target = f"projects/{key}/fleets/main/board/status.md"
            page.goto(f"{origin}/evidence?{urlencode({'target': target, 'token': token})}")
            page.route("**/v1/quote", lambda route: route.fulfill(status=401, body=b""))
            page.locator("[data-quote] ol.pick li").first.click()
            page.locator("[data-quote] textarea").fill("the line")
            page.locator("[data-quote]").get_by_role("button", name="Send").click()
            expect(page.locator("#lede")).to_contain_text(_RECOVERY)
            expect(page.locator("#lede").get_by_role("button", name="Try again")).to_be_visible()
            page.goto(f"{origin}/desk?token={token}")
            page.get_by_role("button", name="Show a code").click()
            code = page.locator("#code")
            expect(code).to_be_visible()
            spent = code.inner_text()
            paired = page.request.post(
                f"{origin}/v1/pair",
                data=json.dumps({"code": spent}),
                headers={"Origin": origin, "Content-Type": "application/json"},
            )
            assert paired.ok
            page.reload()
            page.route("**/v1/devices/*/revoke", lambda route: route.fulfill(status=401, body=b""))
            page.get_by_role("button", name="Revoke").click()
            expect(page.locator("#lede")).to_contain_text(_RECOVERY)
            expect(page.locator("#devices")).to_contain_text(paired.json()["id"])
            page.unroute("**/v1/devices/*/revoke")
            page.reload()
            device = paired.json()["id"]
            expect(page.get_by_role("button", name="Revoke")).to_be_visible()
            listed = {"n": 0}

            def _list_once(route: object) -> None:
                if route.request.url.rstrip("/").endswith("/v1/devices") is False:  # type: ignore[attr-defined]
                    route.continue_()  # type: ignore[attr-defined]
                    return
                listed["n"] += 1
                route.fulfill(status=401, body=b"")  # type: ignore[attr-defined]

            page.route("**/v1/devices**", _list_once)
            page.get_by_role("button", name="Revoke").click()
            expect(page.locator("#lede")).to_contain_text(_RECOVERY)
            expect(page.locator("#devices")).to_contain_text(device)
            expect(page.locator("#lede").get_by_role("button", name="Try again")).to_be_visible()
        finally:
            context.close()
            server.stopped.set()
            server.watch.stop()
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)


def test_a_card_403_is_not_gone_and_try_again_does_not_subscribe(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    """A refused card is not gone, and Try again does not post the subscription again."""

    monkeypatch.setattr("foil_bridge.tailnet.tailnet", lambda: None)
    with _short_repo(monkeypatch) as repo:
        _question(repo)
        server = open_server(0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]
        token = read_desk_token()
        origin = f"http://127.0.0.1:{port}"
        context = browser.new_context()
        context.grant_permissions(["notifications"])
        page = context.new_page()
        try:
            page.add_init_script(
                """
                window.Notification = window.Notification || {};
                Notification.permission = "granted";
                Notification.requestPermission = () => Promise.resolve("granted");
                const registration = {
                  pushManager: {
                    getSubscription: () => Promise.resolve(null),
                    subscribe: () => Promise.resolve({
                      toJSON: () => ({
                        endpoint: "https://push.example/one",
                        keys: { p256dh: "A".repeat(87), auth: "A".repeat(22) },
                      }),
                    }),
                  },
                };
                navigator.serviceWorker.register = () => Promise.resolve(registration);
                Object.defineProperty(navigator.serviceWorker, "ready", {
                  configurable: true,
                  get: () => Promise.resolve(registration),
                });
                """
            )
            page.goto(f"{origin}/?token={token}&card=missing-card")
            expect(
                page.locator("#questions").get_by_text("Which reading?", exact=True).first
            ).to_be_visible()
            page.route(
                "**/v1/push/card**",
                lambda route: route.fulfill(status=403, body=b""),
            )
            page.reload()
            expect(page.locator("#opened")).to_contain_text("This machine refused the page.")
            expect(page.locator("#opened")).not_to_contain_text("That card is gone.")
            page.unroute("**/v1/push/card**")
            page.route(
                "**/v1/push/card**",
                lambda route: route.fulfill(status=404, body=b""),
            )
            page.reload()
            expect(page.locator("#opened")).to_contain_text("That card is gone.")

            posts = {"n": 0}

            def _count_push(route: object) -> None:
                url = route.request.url  # type: ignore[attr-defined]
                if route.request.method == "POST" and url.rstrip("/").endswith("/v1/push"):  # type: ignore[attr-defined]
                    posts["n"] += 1
                    route.fulfill(status=401, body=b"")  # type: ignore[attr-defined]
                    return
                route.continue_()  # type: ignore[attr-defined]

            page.unroute("**/v1/push/card**")
            page.route("**/v1/push", _count_push)
            page.route(
                "**/v1/push/settings",
                lambda route: route.fulfill(status=200, body=b"{}")
                if route.request.method == "POST"
                else route.continue_(),
            )
            page.goto(f"{origin}/?token={token}")
            _one_tap(page, "More")
            page.locator("#notify input[data-kind=question]").check()
            expect(page.locator("#lede")).to_contain_text(_RECOVERY)
            assert posts["n"] == 1
            page.locator("#lede").get_by_role("button", name="Try again").click()
            expect(page).to_have_url(re.compile(r"again=1"))
            _one_tap(page, "Home")
            expect(
                page.locator("#questions").get_by_text("Which reading?", exact=True).first
            ).to_be_visible()
            page.wait_for_timeout(300)
            assert posts["n"] == 1
        finally:
            context.close()
            server.stopped.set()
            server.watch.stop()
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)


_UNREACHABLE = "This machine can't be reached. Check Tailscale."
_REFUSAL = "This machine refused the page."


def test_a_failed_fetch_says_unreachable_and_a_500_does_not(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    """A network failure is offline. An HTTP refusal is not, and it is not saved."""

    monkeypatch.setattr("foil_bridge.tailnet.tailnet", lambda: None)
    with _short_repo(monkeypatch) as repo:
        _question(repo)
        server = open_server(0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]
        token = read_desk_token()
        origin = f"http://127.0.0.1:{port}"
        context = browser.new_context()
        page = context.new_page()
        try:
            page.goto(f"{origin}/?token={token}")
            expect(
                page.locator("#questions").get_by_text("Which reading?", exact=True).first
            ).to_be_visible()

            def _drop_refresh(route: object) -> None:
                if route.request.resource_type == "eventsource":  # type: ignore[attr-defined]
                    route.abort("failed")  # type: ignore[attr-defined]
                    return
                route.continue_()  # type: ignore[attr-defined]

            page.route("**/v1/events**", _drop_refresh)
            page.route("**/v1/home", lambda route: route.abort("failed"))
            mail = foil_root(repo) / "fleets" / "main" / "board" / "mail" / "lead"
            mail.mkdir(parents=True, exist_ok=True)
            (mail / "20261202T030000Z-lead-aaaaaaaa.md").write_text(
                "---\ncontract: mail/v1\nfrom: lead\nto: implementer\n"
                "time: 2026-12-02T03:00:00Z\n---\n\nnote\n",
                encoding="utf-8",
            )
            expect(page.locator("#lede")).to_contain_text(_UNREACHABLE)
            expect(page.get_by_role("button", name="Try again")).to_be_visible()
            expect(page.locator("#questions [data-stale]")).to_contain_text("Stale")
            expect(
                page.locator("#questions").get_by_text("Which reading?", exact=True).first
            ).to_be_visible()
            page.unroute("**/v1/home")
            page.reload()
            expect(page.locator("#lede")).not_to_contain_text(_UNREACHABLE)
            expect(page.locator("#questions [data-stale]")).to_have_count(0)
            page.route("**/v1/home", lambda route: route.abort("failed"))
            page.route(
                "**/v1/home",
                lambda route: route.fulfill(status=500, body=b""),
            )
            page.reload()
            expect(page.locator("#lede")).to_have_text(_REFUSAL)
            expect(page.locator("#lede")).not_to_contain_text(_UNREACHABLE)
            expect(page.locator("#questions [data-stale]")).to_have_count(0)
            page.unroute("**/v1/home")
            page.unroute("**/v1/events**")
            page.goto(f"{origin}/?token={token}")
            expect(
                page.locator("#questions").get_by_text("Which reading?", exact=True).first
            ).to_be_visible()
            _one_tap(page, "More")
            box = page.locator("#notify input[data-kind=question]")
            expect(box).to_have_attribute("data-saved", "off")
            expect(box).not_to_be_checked()
            page.route(
                "**/v1/push/settings",
                lambda route: route.abort("failed")
                if route.request.method == "POST"
                else route.continue_(),
            )
            box.click()
            expect(page.locator("#notify-note")).to_contain_text(_UNREACHABLE)
            expect(
                page.locator("#notify-note").get_by_role("button", name="Try again")
            ).to_be_visible()
            expect(box).not_to_be_checked()
            posts = {"n": 0}

            def _count_posts(route: object) -> None:
                if route.request.method == "POST":  # type: ignore[attr-defined]
                    posts["n"] += 1
                route.continue_()  # type: ignore[attr-defined]

            page.route("**/*", _count_posts)
            page.locator("#notify-note").get_by_role("button", name="Try again").click()
            expect(page).to_have_url(re.compile(r"again=1"))
            _one_tap(page, "Home")
            expect(
                page.locator("#questions").get_by_text("Which reading?", exact=True).first
            ).to_be_visible()
            page.wait_for_timeout(300)
            assert posts["n"] == 0
            _one_tap(page, "More")
            page.unroute("**/*")
            page.unroute("**/v1/push/settings")
            box = page.locator("#notify input[data-kind=question]")
            expect(box).to_have_attribute("data-saved", "off")
            settings = {"n": 0}

            def _settings(route: object) -> None:
                if route.request.method != "POST":  # type: ignore[attr-defined]
                    route.continue_()  # type: ignore[attr-defined]
                    return
                settings["n"] += 1
                if settings["n"] == 1:
                    route.fulfill(status=200, body=b"{}")  # type: ignore[attr-defined]
                    return
                route.abort("failed")  # type: ignore[attr-defined]

            page.route("**/v1/push/settings", _settings)
            box.check()
            expect(box).to_be_checked()
            expect(box).to_have_attribute("data-saved", "on")
            box.click()
            expect(page.locator("#notify-note")).to_contain_text(_UNREACHABLE)
            expect(box).to_be_checked()
            page.unroute("**/v1/push/settings")
            page.route(
                "**/v1/answer",
                lambda route: route.fulfill(status=500, body=b'{"error":"no"}'),
            )
            before = len(_lead_mail(repo))
            _one_tap(page, "Home")
            page.get_by_role("button", name="keep", exact=True).click()
            expect(page.get_by_text("no", exact=True)).to_be_visible()
            expect(page.locator("#lede")).not_to_contain_text(_UNREACHABLE)
            assert len(_lead_mail(repo)) == before
            page.unroute("**/v1/answer")
            page.goto(f"{origin}/?token={token}&card=missing-card")
            expect(
                page.locator("#questions").get_by_text("Which reading?", exact=True).first
            ).to_be_visible()
            page.route("**/v1/push/card**", lambda route: route.abort("failed"))
            page.reload()
            expect(page.locator("#lede")).to_contain_text(_UNREACHABLE)
            expect(page.get_by_role("button", name="Try again")).to_be_visible()
            page.unroute("**/v1/push/card**")
            page.evaluate(
                """() => {
                  const registration = {
                    pushManager: {
                      getSubscription: () => Promise.resolve(null),
                      subscribe: () => Promise.resolve({
                        toJSON: () => ({
                          endpoint: "https://push.example/one",
                          keys: { p256dh: "A".repeat(87), auth: "A".repeat(22) },
                        }),
                      }),
                    },
                  };
                  navigator.serviceWorker.register = () => Promise.resolve(registration);
                  Object.defineProperty(navigator.serviceWorker, "ready", {
                    configurable: true,
                    get: () => Promise.resolve(registration),
                  });
                }"""
            )
            page.route(
                "**/v1/push",
                lambda route: route.abort("failed")
                if route.request.method == "POST"
                else route.continue_(),
            )
            page.route(
                "**/v1/push/settings",
                lambda route: route.fulfill(status=200, body=b"{}")
                if route.request.method == "POST"
                else route.continue_(),
            )
            _one_tap(page, "More")
            page.locator("#notify input[data-kind=seat]").check()
            expect(page.locator("#notify-note")).to_contain_text(_UNREACHABLE)
            expect(page.locator("#notify-note")).not_to_contain_text("did not subscribe")
            page.goto(f"{origin}/desk?token={token}")
            page.route("**/v1/session", lambda route: route.abort("failed"))
            page.reload()
            expect(page.locator("#lede")).to_contain_text(_UNREACHABLE)
            expect(page.get_by_role("button", name="Try again")).to_be_visible()
            page.unroute("**/v1/session")
            page.route(
                "**/v1/devices",
                lambda route: route.fulfill(status=500, body=b""),
            )
            page.reload()
            expect(page.locator("#lede")).to_contain_text(_REFUSAL)
            expect(page.locator("#lede")).not_to_contain_text(_UNREACHABLE)
            expect(page.locator("#lede").get_by_role("button", name="Try again")).to_be_visible()
            page.unroute("**/v1/devices")
            page.goto(f"{origin}/?token={token}")
            expect(
                page.locator("#questions").get_by_text("Which reading?", exact=True).first
            ).to_be_visible()
            page.evaluate(
                """() => {
                  const lede = document.querySelector("#lede");
                  lede.textContent = "This machine can't be reached. Check Tailscale.";
                  const again = document.createElement("button");
                  again.type = "button";
                  again.textContent = "Try again";
                  lede.append(document.createElement("br"), again);
                  delete lede.dataset.recover;
                }"""
            )
            draft = page.locator("#questions textarea").first
            draft.click()
            draft.fill("still writing")
            seen = page.evaluate(
                """() => {
                  window.__homes = window.__homes || 0;
                  const read = window.fetch;
                  window.fetch = function (url, options) {
                    const pending = read.call(this, url, options);
                    if (!String(url).includes("/v1/home")) return pending;
                    return pending.finally(() => {
                      window.__homes += 1;
                    });
                  };
                  return window.__homes;
                }"""
            )
            (mail / "20261202T030100Z-lead-bbbbbbbb.md").write_text(
                "---\ncontract: mail/v1\nfrom: lead\nto: implementer\n"
                "time: 2026-12-02T03:01:00Z\n---\n\nagain\n",
                encoding="utf-8",
            )
            page.wait_for_function(
                "(seen) => window.__homes > seen", arg=seen, timeout=5000
            )
            page.wait_for_timeout(300)
            expect(page.locator("#lede")).to_contain_text(_UNREACHABLE)
            expect(page.locator("#questions textarea").first).to_have_value("still writing")
            expect(page.locator("#questions [data-stale]")).to_have_count(0)
        finally:
            context.close()
            server.stopped.set()
            server.watch.stop()
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)


def test_an_expired_desk_code_retires_and_mints_only_on_request(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    import foil_bridge.auth as auth

    from foil.bridge_cmd import bridge_root

    real = auth.mint

    def short(node: tuple[str, str] | None, *, seconds: int = auth.TTL) -> dict[str, object]:
        return real(node, seconds=2)

    monkeypatch.setattr("foil_bridge.server.auth.mint", short)
    monkeypatch.setattr(
        "foil_bridge.tailnet.tailnet", lambda: ("box.tail1234.ts.net", "owner@github")
    )
    server = open_server(0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    token = read_desk_token()
    assert token is not None
    origin = f"http://127.0.0.1:{port}"
    codes = bridge_root() / "codes"
    context = browser.new_context()
    page = context.new_page()
    try:
        page.goto(f"{origin}/desk?token={token}")
        before = set(codes.iterdir()) if codes.is_dir() else set()
        page.get_by_role("button", name="Show a code").click()
        code = page.locator("#code")
        expect(code).to_be_visible()
        shown = code.inner_text()
        expect(page.locator("#qr")).to_be_visible()
        expect(page.locator("#pair-note")).to_contain_text("until")
        minted = set(codes.iterdir()) - before
        assert len(minted) == 1 and minted.pop().name == shown
        expect(page.locator("#code")).to_be_hidden(timeout=5000)
        expect(page.locator("#qr")).to_be_hidden()
        expect(page.locator("#pair-note")).to_contain_text("This code expired at")
        assert page.locator("#qr").get_attribute("src") in {None, ""}
        assert set(codes.iterdir()) == before | {codes / shown}
        page.get_by_role("button", name="Show a new code").click()
        expect(page.locator("#code")).to_be_visible()
        again = page.locator("#code").inner_text()
        assert again != shown
        assert {path.name for path in codes.iterdir()} >= {shown, again}
        assert len(set(codes.iterdir()) - before) == 2
    finally:
        context.close()
        server.stopped.set()
        server.watch.stop()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_a_double_tap_mints_one_code(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    from foil.bridge_cmd import bridge_root

    monkeypatch.setattr("foil_bridge.tailnet.tailnet", lambda: None)
    server = open_server(0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    token = read_desk_token()
    assert token is not None
    origin = f"http://127.0.0.1:{port}"
    codes = bridge_root() / "codes"
    context = browser.new_context()
    page = context.new_page()
    try:
        page.goto(f"{origin}/desk?token={token}")
        before = set(codes.iterdir()) if codes.is_dir() else set()
        page.get_by_role("button", name="Show a code").dblclick()
        code = page.locator("#code")
        expect(code).to_be_visible()
        page.wait_for_timeout(300)
        minted = set(codes.iterdir()) - before
        assert len(minted) == 1
        first = minted.pop().name
        assert first == code.inner_text()
        page.get_by_role("button", name="Show a code").click()
        expect(code).not_to_have_text(first, timeout=5000)
        shown = code.inner_text()
        names = {path.name for path in set(codes.iterdir()) - before}
        assert names == {first, shown}
    finally:
        context.close()
        server.stopped.set()
        server.watch.stop()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _skewed_browser(browser: Browser, skew_ms: int):
    context = browser.new_context()
    context.add_init_script(
        f"() => {{ const skew = {skew_ms}; const real = Date.now; "
        "Date.now = () => real() + skew; }}"
    )
    return context


def test_a_skewed_clock_follows_the_server_expiry(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    import foil_bridge.auth as auth

    from foil.bridge_cmd import bridge_root

    real = auth.mint

    def short(node: tuple[str, str] | None, *, seconds: int = auth.TTL) -> dict[str, object]:
        return real(node, seconds=2)

    monkeypatch.setattr("foil_bridge.server.auth.mint", short)
    monkeypatch.setattr("foil_bridge.tailnet.tailnet", lambda: None)
    server = open_server(0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    token = read_desk_token()
    assert token is not None
    origin = f"http://127.0.0.1:{port}"
    codes = bridge_root() / "codes"
    try:
        ahead = _skewed_browser(browser, 5 * 60 * 1000)
        page = ahead.new_page()
        page.goto(f"{origin}/desk?token={token}")
        page.get_by_role("button", name="Show a code").click()
        code = page.locator("#code")
        expect(code).to_be_visible()
        shown = code.inner_text()
        assert auth.code_state(shown) == "ok"
        expect(page.locator("#pair-note")).not_to_contain_text("This code expired")
        expect(code).to_be_hidden(timeout=5000)
        expect(page.locator("#pair-note")).to_contain_text("This code expired")
        expect(page.get_by_role("button", name="Show a new code")).to_be_visible()
        assert auth.code_state(shown) == "expired"
        ahead.close()

        behind = _skewed_browser(browser, -5 * 60 * 1000)
        late = behind.new_page()
        late.goto(f"{origin}/desk?token={token}")
        before = {path.name for path in codes.iterdir()} if codes.is_dir() else set()
        late.get_by_role("button", name="Show a code").click()
        late_code = late.locator("#code")
        expect(late_code).to_be_visible()
        other = late_code.inner_text()
        expect(late.locator("#code")).to_be_hidden(timeout=5000)
        expect(late.locator("#pair-note")).to_contain_text("This code expired")
        assert auth.code_state(other) == "expired"
        assert {path.name for path in codes.iterdir()} - before == {other}
        behind.close()
    finally:
        server.stopped.set()
        server.watch.stop()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_an_unverified_write_offers_a_read(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    monkeypatch.setattr("foil_bridge.tailnet.tailnet", lambda: None)
    server = open_server(0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    token = read_desk_token()
    assert token is not None
    origin = f"http://127.0.0.1:{port}"
    context = browser.new_context()
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    try:
        page.goto(f"{origin}/desk?token={token}")
        page.route(
            "**/v1/pairing",
            lambda route: route.abort() if route.request.method == "POST" else route.fallback(),
        )
        page.get_by_role("button", name="Show a code").click()
        expect(page.locator("#pair-note")).to_have_text("The result could not be verified.")
        expect(page.locator("#code")).to_be_hidden()
        expect(page.locator("#pair-retry")).to_be_visible()
        page.unroute("**/v1/pairing")
        page.route(
            "**/v1/pairing",
            lambda route: route.fulfill(status=500, body=b"")
            if route.request.method == "POST"
            else route.fallback(),
        )
        page.get_by_role("button", name="Show a code").click()
        expect(page.locator("#pair-note")).to_have_text("The result could not be verified.")
        expect(page.locator("#code")).to_be_hidden()
        page.unroute("**/v1/pairing")
        page.get_by_role("button", name="Show a code").click()
        spent = page.locator("#code")
        expect(spent).to_be_visible()
        response = page.request.post(
            f"{origin}/v1/pair",
            data=json.dumps({"code": spent.inner_text()}),
            headers={"Origin": origin, "Content-Type": "application/json"},
        )
        assert response.ok
        device = response.json()["id"]
        page.reload()
        expect(page.locator("#devices")).to_contain_text(device)

        def revoke_then_hide_the_list(route) -> None:
            if route.request.method == "POST" and route.request.url.endswith("/revoke"):
                route.fulfill(status=200, body=b"{}")
                return
            if route.request.method == "GET" and route.request.url.endswith("/v1/devices"):
                route.fulfill(status=401, body=b"")
                return
            route.fallback()

        page.route("**/v1/devices**", revoke_then_hide_the_list)
        page.get_by_role("button", name="Revoke").click()
        row = page.locator("#devices li")
        expect(row).to_contain_text("The result could not be verified.")
        expect(row).to_contain_text(device)
        expect(row.get_by_role("button", name="Try again")).to_be_visible()
        expect(row.get_by_role("button", name="Revoke")).to_be_visible()
        assert errors == []
    finally:
        context.close()
        server.stopped.set()
        server.watch.stop()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_an_aborted_revoke_keeps_the_row_recovery(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    monkeypatch.setattr("foil_bridge.tailnet.tailnet", lambda: None)
    server = open_server(0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    token = read_desk_token()
    assert token is not None
    origin = f"http://127.0.0.1:{port}"
    device = "0123456789abcdef"
    context = browser.new_context()
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))

    def list_device(route) -> None:
        if route.request.method == "GET" and route.request.url.endswith("/v1/devices"):
            route.fulfill(
                status=200,
                body=f'[{{"id":"{device}","created":"2026-12-01T00:00:00Z"}}]'.encode(),
                headers={"Content-Type": "application/json"},
            )
            return
        route.fallback()

    try:
        page.route("**/v1/devices", list_device)
        page.goto(f"{origin}/desk?token={token}")
        row = page.locator("#devices li")
        expect(row).to_contain_text(device)
        page.route("**/v1/devices/*/revoke", lambda route: route.abort())
        revoke = row.get_by_role("button", name="Revoke")
        revoke.click()
        expect(page.locator("#lede")).to_contain_text(_UNREACHABLE)
        expect(row).to_contain_text("The result could not be verified.")
        retry = row.get_by_role("button", name="Try again")
        expect(retry).to_be_visible()
        expect(revoke).to_be_enabled()
        page.unroute("**/v1/devices/*/revoke")
        retry.click()
        expect(page.locator("#devices .refused")).to_have_count(0)
        expect(row).to_contain_text(device)
        assert errors == []
    finally:
        context.close()
        server.stopped.set()
        server.watch.stop()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_a_missing_or_aged_date_does_not_misstate_expiry(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    import time

    import foil_bridge.auth as auth

    from foil.bridge_cmd import bridge_root

    real = auth.mint

    def short(node: tuple[str, str] | None, *, seconds: int = auth.TTL) -> dict[str, object]:
        return real(node, seconds=2)

    monkeypatch.setattr("foil_bridge.server.auth.mint", short)
    monkeypatch.setattr("foil_bridge.tailnet.tailnet", lambda: None)
    server = open_server(0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    token = read_desk_token()
    assert token is not None
    origin = f"http://127.0.0.1:{port}"
    codes = bridge_root() / "codes"
    posts: list[str] = []

    def skew(milliseconds: int):
        context = browser.new_context()
        context.add_init_script(
            f"() => {{ const skew = {milliseconds}; const real = Date.now; "
            "Date.now = () => real() + skew; }}"
        )
        return context

    def drop_date(route) -> None:
        if route.request.method != "POST":
            route.fallback()
            return
        posts.append(route.request.url)
        response = route.fetch()
        headers = dict(response.headers)
        headers.pop("date", None)
        route.fulfill(response=response, headers=headers)

    try:
        ahead = skew(5 * 60 * 1000)
        page = ahead.new_page()
        page.route("**/v1/pairing", drop_date)
        page.goto(f"{origin}/desk?token={token}")
        before = {path.name for path in codes.iterdir()} if codes.is_dir() else set()
        page.get_by_role("button", name="Show a code").click()
        code = page.locator("#code")
        expect(code).to_be_visible()
        shown = code.inner_text()
        expect(page.locator("#pair-note")).to_contain_text("until")
        expect(page.locator("#pair-note")).not_to_contain_text("This code expired")
        expect(code).to_be_hidden(timeout=5000)
        expect(page.locator("#pair-note")).to_contain_text("This code expired")
        assert auth.code_state(shown) == "expired"
        assert posts and {path.name for path in codes.iterdir()} - before == {shown}
        ahead.close()

        posts.clear()
        behind = skew(-5 * 60 * 1000)
        late = behind.new_page()
        late.route("**/v1/pairing", drop_date)
        late.goto(f"{origin}/desk?token={token}")
        before = {path.name for path in codes.iterdir()}
        late.get_by_role("button", name="Show a code").click()
        late_code = late.locator("#code")
        expect(late_code).to_be_visible()
        other = late_code.inner_text()
        expect(late.locator("#pair-note")).not_to_contain_text("This code expired")
        expect(late_code).to_be_hidden(timeout=5000)
        expect(late.locator("#pair-note")).to_contain_text("This code expired")
        assert auth.code_state(other) == "expired"
        assert {path.name for path in codes.iterdir()} - before == {other}
        behind.close()

        posts.clear()
        aged = browser.new_context()
        old = aged.new_page()

        def replay_aged(route) -> None:
            if route.request.method != "POST":
                route.fallback()
                return
            posts.append(route.request.url)
            response = route.fetch()
            body = response.json()
            body["expires"] = int(time.time()) - 60
            body["remaining"] = 0
            headers = dict(response.headers)
            headers["date"] = time.strftime(
                "%a, %d %b %Y %H:%M:%S GMT", time.gmtime(time.time() - 300)
            )
            route.fulfill(response=response, json=body, headers=headers)

        old.route("**/v1/pairing", replay_aged)
        old.goto(f"{origin}/desk?token={token}")
        before = {path.name for path in codes.iterdir()}
        old.get_by_role("button", name="Show a code").click()
        expect(old.locator("#code")).to_be_hidden(timeout=5000)
        expect(old.locator("#qr")).to_be_hidden()
        expect(old.locator("#pair-note")).to_contain_text("This code expired")
        expect(old.get_by_role("button", name="Show a new code")).to_be_visible()
        old.wait_for_timeout(300)
        minted = {path.name for path in codes.iterdir()} - before
        assert len(posts) == 1 and len(minted) == 1
        aged.close()
    finally:
        server.stopped.set()
        server.watch.stop()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_a_mint_without_remaining_does_not_claim_the_code_works(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    monkeypatch.setattr(
        "foil_bridge.tailnet.tailnet", lambda: ("box.tail1234.ts.net", "owner@github")
    )
    server = open_server(0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    token = read_desk_token()
    assert token is not None
    origin = f"http://127.0.0.1:{port}"
    context = browser.new_context()
    page = context.new_page()

    def drop_remaining(route) -> None:
        if route.request.method != "POST":
            route.fallback()
            return
        response = route.fetch()
        body = response.json()
        body.pop("remaining", None)
        route.fulfill(response=response, json=body)

    try:
        page.route("**/v1/pairing", drop_remaining)
        page.goto(f"{origin}/desk?token={token}")
        page.get_by_role("button", name="Show a code").click()
        expect(page.locator("#pair-note")).to_have_text("The result could not be verified.")
        expect(page.locator("#pair-note")).not_to_contain_text("expired")
        expect(page.locator("#pair-note")).not_to_contain_text("works once")
        expect(page.locator("#code")).to_be_hidden()
        expect(page.locator("#qr")).to_be_hidden()
        expect(page.get_by_role("button", name="Try again")).to_be_visible()
        expect(page.get_by_role("button", name="Show a code")).to_be_enabled()
    finally:
        context.close()
        server.stopped.set()
        server.watch.stop()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_a_null_device_and_a_null_expiry_stay_unverified(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    monkeypatch.setattr("foil_bridge.tailnet.tailnet", lambda: None)
    server = open_server(0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    token = read_desk_token()
    assert token is not None
    origin = f"http://127.0.0.1:{port}"
    context = browser.new_context()
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    try:
        page.goto(f"{origin}/desk?token={token}")
        page.route(
            "**/v1/pairing",
            lambda route: route.fulfill(
                status=200,
                body=b'{"code":"23456789","expires":null,"remaining":2,"url":""}',
                headers={"Content-Type": "application/json"},
            )
            if route.request.method == "POST"
            else route.fallback(),
        )
        page.get_by_role("button", name="Show a code").click()
        expect(page.locator("#pair-note")).to_have_text("The result could not be verified.")
        expect(page.locator("#code")).to_be_hidden()
        expect(page.get_by_role("button", name="Try again")).to_be_visible()
        expect(page.get_by_role("button", name="Show a code")).to_be_enabled()
        page.unroute("**/v1/pairing")
        page.get_by_role("button", name="Show a code").click()
        spent = page.locator("#code")
        expect(spent).to_be_visible()
        response = page.request.post(
            f"{origin}/v1/pair",
            data=json.dumps({"code": spent.inner_text()}),
            headers={"Origin": origin, "Content-Type": "application/json"},
        )
        assert response.ok
        device = response.json()["id"]
        page.reload()
        expect(page.locator("#devices")).to_contain_text(device)

        def null_entry(route) -> None:
            if route.request.method == "POST" and route.request.url.endswith("/revoke"):
                route.fallback()
                return
            if route.request.method == "GET" and route.request.url.endswith("/v1/devices"):
                route.fulfill(
                    status=200, body=b"[null]", headers={"Content-Type": "application/json"}
                )
                return
            route.fallback()

        page.route("**/v1/devices**", null_entry)
        page.get_by_role("button", name="Revoke").click()
        row = page.locator("#devices li")
        expect(row).to_contain_text(device)
        expect(row).to_contain_text("The result could not be verified.")
        expect(row.get_by_role("button", name="Try again")).to_be_visible()
        assert errors == []
    finally:
        context.close()
        server.stopped.set()
        server.watch.stop()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_a_negative_remaining_is_unverified_and_zero_retires(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    monkeypatch.setattr("foil_bridge.tailnet.tailnet", lambda: None)
    server = open_server(0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    token = read_desk_token()
    assert token is not None
    origin = f"http://127.0.0.1:{port}"
    context = browser.new_context()
    page = context.new_page()

    def remaining(value: int):
        def handle(route) -> None:
            if route.request.method != "POST":
                route.fallback()
                return
            response = route.fetch()
            body = response.json()
            body["remaining"] = value
            route.fulfill(response=response, json=body)

        return handle

    try:
        page.route("**/v1/pairing", remaining(-1))
        page.goto(f"{origin}/desk?token={token}")
        page.get_by_role("button", name="Show a code").click()
        expect(page.locator("#pair-note")).to_have_text("The result could not be verified.")
        expect(page.locator("#pair-note")).not_to_contain_text("expired")
        expect(page.locator("#code")).to_be_hidden()
        expect(page.get_by_role("button", name="Try again")).to_be_visible()
        expect(page.get_by_role("button", name="Show a code")).to_be_enabled()
        page.unroute("**/v1/pairing")
        page.route("**/v1/pairing", remaining(0))
        page.get_by_role("button", name="Show a code").click()
        expect(page.locator("#pair-note")).to_contain_text("This code expired")
        expect(page.get_by_role("button", name="Show a new code")).to_be_visible()
        expect(page.get_by_role("button", name="Try again")).to_be_hidden()
    finally:
        context.close()
        server.stopped.set()
        server.watch.stop()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_a_numeric_device_id_keeps_the_row(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    monkeypatch.setattr("foil_bridge.tailnet.tailnet", lambda: None)
    server = open_server(0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    token = read_desk_token()
    assert token is not None
    origin = f"http://127.0.0.1:{port}"
    context = browser.new_context()
    page = context.new_page()
    posts: list[str] = []
    page.on(
        "request",
        lambda request: posts.append(request.url) if request.method == "POST" else None,
    )
    try:
        page.goto(f"{origin}/desk?token={token}")
        page.get_by_role("button", name="Show a code").click()
        spent = page.locator("#code")
        expect(spent).to_be_visible()
        response = page.request.post(
            f"{origin}/v1/pair",
            data=json.dumps({"code": spent.inner_text()}),
            headers={"Origin": origin, "Content-Type": "application/json"},
        )
        assert response.ok
        device = response.json()["id"]
        page.reload()
        expect(page.locator("#devices")).to_contain_text(device)
        reads = {"n": 0}

        def numeric_id(route) -> None:
            if route.request.method == "GET" and route.request.url.endswith("/v1/devices"):
                reads["n"] += 1
                if reads["n"] == 1:
                    route.fulfill(
                        status=200,
                        body=b'[{"id":1}]',
                        headers={"Content-Type": "application/json"},
                    )
                    return
            route.fallback()

        page.route("**/v1/devices**", numeric_id)
        before = len(posts)
        page.get_by_role("button", name="Revoke").click()
        row = page.locator("#devices li")
        expect(row).to_contain_text(device)
        expect(row).not_to_have_text("1Revoke")
        expect(row).to_contain_text("The result could not be verified.")
        retry = row.get_by_role("button", name="Try again")
        expect(retry).to_be_visible()
        expect(row.get_by_role("button", name="Revoke")).to_be_visible()
        revoke_posts = [url for url in posts[before:] if url.endswith("/revoke")]
        assert len(revoke_posts) == 1
        retry.click()
        expect(page.locator("#devices")).to_have_text("None yet.")
        assert [url for url in posts[before:] if url.endswith("/revoke")] == revoke_posts
    finally:
        context.close()
        server.stopped.set()
        server.watch.stop()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_a_non_string_device_id_is_not_a_row(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    monkeypatch.setattr("foil_bridge.tailnet.tailnet", lambda: None)
    server = open_server(0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    token = read_desk_token()
    assert token is not None
    origin = f"http://127.0.0.1:{port}"
    context = browser.new_context()
    page = context.new_page()
    wrapped = '[{"id":["0123456789abcdef"]}]'
    numeric = '[{"id":1234567890123456}]'
    try:
        page.route(
            "**/v1/devices",
            lambda route: route.fulfill(
                status=200, body=numeric.encode(), headers={"Content-Type": "application/json"}
            ),
        )
        page.goto(f"{origin}/desk?token={token}")
        opening = page.locator("#devices li")
        expect(opening).to_contain_text("The result could not be verified.")
        expect(opening.get_by_role("button", name="Try again")).to_be_visible()
        expect(opening.get_by_role("button", name="Revoke")).to_have_count(0)
        page.unroute("**/v1/devices")
        page.get_by_role("button", name="Show a code").click()
        spent = page.locator("#code")
        expect(spent).to_be_visible()
        response = page.request.post(
            f"{origin}/v1/pair",
            data=json.dumps({"code": spent.inner_text()}),
            headers={"Origin": origin, "Content-Type": "application/json"},
        )
        assert response.ok
        device = response.json()["id"]
        page.reload()
        expect(page.locator("#devices")).to_contain_text(device)

        def wrapped_id(route) -> None:
            if route.request.method == "GET" and route.request.url.endswith("/v1/devices"):
                route.fulfill(
                    status=200, body=wrapped.encode(), headers={"Content-Type": "application/json"}
                )
                return
            route.fallback()

        page.route("**/v1/devices**", wrapped_id)
        page.get_by_role("button", name="Revoke").click()
        row = page.locator("#devices li")
        expect(row).to_contain_text(device)
        expect(row).to_contain_text("The result could not be verified.")
        expect(row.get_by_role("button", name="Try again")).to_be_visible()
        assert row.inner_text().count("Revoke") == 1
    finally:
        context.close()
        server.stopped.set()
        server.watch.stop()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_the_first_device_read_and_its_retry_share_one_note(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    monkeypatch.setattr("foil_bridge.tailnet.tailnet", lambda: None)
    server = open_server(0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    token = read_desk_token()
    assert token is not None
    origin = f"http://127.0.0.1:{port}"
    context = browser.new_context()
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))

    def devices(status: int, body: bytes):
        def handle(route) -> None:
            if route.request.method == "GET" and route.request.url.endswith("/v1/devices"):
                if status == 0:
                    route.abort()
                    return
                route.fulfill(
                    status=status, body=body, headers={"Content-Type": "application/json"}
                )
                return
            route.fallback()

        return handle

    try:
        page.route("**/v1/devices", devices(500, b""))
        page.goto(f"{origin}/desk?token={token}")
        row = page.locator("#devices li")
        expect(row).to_have_count(1)
        expect(row).to_contain_text("The result could not be verified.")
        expect(row.get_by_role("button", name="Try again")).to_have_count(1)
        page.unroute("**/v1/devices")

        page.route("**/v1/devices", devices(0, b""))
        page.reload()
        expect(row).to_have_count(1)
        expect(row.get_by_role("button", name="Try again")).to_be_visible()
        page.unroute("**/v1/devices")

        page.route("**/v1/devices", devices(200, b"{"))
        page.reload()
        expect(row).to_have_count(1)
        expect(row).to_contain_text("The result could not be verified.")
        page.unroute("**/v1/devices")

        page.route("**/v1/devices", devices(200, b"[null]"))
        page.reload()
        expect(row).to_have_count(1)
        page.route("**/v1/devices", devices(200, b'[{"id":1}]'))
        row.get_by_role("button", name="Try again").click()
        expect(page.locator("#devices li")).to_have_count(1)
        expect(page.locator("#devices")).to_contain_text("The result could not be verified.")
        expect(page.locator("#devices").get_by_role("button", name="Try again")).to_have_count(1)
        expect(page.get_by_role("button", name="Revoke")).to_have_count(0)
        assert errors == []
    finally:
        context.close()
        server.stopped.set()
        server.watch.stop()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_a_late_device_read_does_not_replace_a_newer_one(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    monkeypatch.setattr("foil_bridge.tailnet.tailnet", lambda: None)
    server = open_server(0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    token = read_desk_token()
    assert token is not None
    origin = f"http://127.0.0.1:{port}"
    context = browser.new_context()
    page = context.new_page()
    device = "0123456789abcdef"
    parked: list[object] = []
    mode = "fail"

    def devices(route) -> None:
        if route.request.method != "GET" or not route.request.url.endswith("/v1/devices"):
            route.fallback()
            return
        if mode == "fail":
            route.fulfill(status=500, body=b"", headers={"Content-Type": "application/json"})
            return
        parked.append(route)

    def settle(route, status: int, body: bytes) -> None:
        route.fulfill(status=status, body=body, headers={"Content-Type": "application/json"})

    def both() -> None:
        for _ in range(50):
            if len(parked) == 2:
                return
            page.wait_for_timeout(100)
        raise AssertionError(f"held {len(parked)} device reads")

    def order(slow_fails: bool) -> None:
        nonlocal mode
        mode = "fail"
        page.reload()
        expect(page.locator("#devices")).to_contain_text("The result could not be verified.")
        parked.clear()
        mode = "hold"
        again = page.locator("#devices").get_by_role("button", name="Try again")
        again.click()
        again.click()
        both()
        rows = f'[{{"id":"{device}","created":"2026-12-01T00:00:00Z"}}]'.encode()
        older, newer = parked
        if slow_fails:
            settle(newer, 200, rows)
            expect(page.locator("#devices")).to_contain_text(device)
            expect(page.get_by_role("button", name="Revoke")).to_have_count(1)
            settle(older, 500, b"")
            page.wait_for_timeout(100)
            expect(page.locator("#devices")).to_contain_text(device)
            expect(page.get_by_role("button", name="Revoke")).to_have_count(1)
            expect(page.locator("#devices .refused")).to_have_count(0)
            return
        settle(newer, 500, b"")
        expect(page.locator("#devices li")).to_have_count(1)
        expect(page.locator("#devices")).to_contain_text("The result could not be verified.")
        expect(page.locator("#devices").get_by_role("button", name="Try again")).to_have_count(1)
        settle(older, 200, rows)
        expect(page.locator("#devices")).to_contain_text(device)
        expect(page.get_by_role("button", name="Revoke")).to_have_count(1)
        expect(page.locator("#devices .refused")).to_have_count(0)
        expect(page.locator("#devices li")).to_have_count(1)

    def newest_401() -> None:
        nonlocal mode
        mode = "fail"
        page.reload()
        expect(page.locator("#devices")).to_contain_text("The result could not be verified.")
        parked.clear()
        mode = "hold"
        again = page.locator("#devices").get_by_role("button", name="Try again")
        again.click()
        again.click()
        both()
        rows = f'[{{"id":"{device}","created":"2026-12-01T00:00:00Z"}}]'.encode()
        older, newer = parked
        settle(newer, 401, b"")
        expect(page.locator("#lede")).to_contain_text(_RECOVERY)
        expect(page.locator("#devices")).to_contain_text("The result could not be verified.")
        settle(older, 200, rows)
        expect(page.locator("#devices")).to_contain_text(device)
        expect(page.locator("#devices .refused")).to_have_count(0)
        expect(page.get_by_role("button", name="Revoke")).to_have_count(1)

    try:
        page.route("**/v1/devices", devices)
        page.goto(f"{origin}/desk?token={token}")
        expect(page.locator("#devices li")).to_have_count(1)
        order(True)
        order(False)
        newest_401()
    finally:
        for route in parked:
            with contextlib.suppress(Exception):
                route.fulfill(status=500, body=b"")  # type: ignore[attr-defined]
        context.close()
        server.stopped.set()
        server.watch.stop()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_a_401_mint_clears_the_previous_code(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    monkeypatch.setattr(
        "foil_bridge.tailnet.tailnet", lambda: ("box.tail1234.ts.net", "owner@github")
    )
    server = open_server(0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    token = read_desk_token()
    assert token is not None
    origin = f"http://127.0.0.1:{port}"
    context = browser.new_context()
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    try:
        page.goto(f"{origin}/desk?token={token}")
        mint = page.get_by_role("button", name="Show a code")
        mint.click()
        expect(page.locator("#code")).to_be_visible()
        expect(page.locator("#qr")).to_be_visible()
        page.route(
            "**/v1/pairing",
            lambda route: route.fulfill(status=401, body=b"")
            if route.request.method == "POST"
            else route.fallback(),
        )
        mint.click()
        expect(page.locator("#lede")).to_contain_text(_RECOVERY)
        expect(page.locator("#code")).to_be_hidden()
        expect(page.locator("#code")).to_have_text("")
        expect(page.locator("#qr")).to_be_hidden()
        assert page.locator("#qr").get_attribute("src") in {None, ""}
        expect(mint).to_be_enabled()
        assert errors == []
    finally:
        context.close()
        server.stopped.set()
        server.watch.stop()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_a_malformed_code_string_is_unverified(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    monkeypatch.setattr("foil_bridge.tailnet.tailnet", lambda: None)
    server = open_server(0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    token = read_desk_token()
    assert token is not None
    origin = f"http://127.0.0.1:{port}"
    context = browser.new_context()
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    try:
        page.route(
            "**/v1/pairing",
            lambda route: route.fulfill(
                status=200,
                body=b'{"code":"not a code","expires":1,"remaining":2,"url":""}',
                headers={"Content-Type": "application/json"},
            )
            if route.request.method == "POST"
            else route.fallback(),
        )
        page.goto(f"{origin}/desk?token={token}")
        mint = page.get_by_role("button", name="Show a code")
        mint.click()
        expect(page.locator("#pair-note")).to_have_text("The result could not be verified.")
        expect(page.locator("#code")).to_be_hidden()
        expect(page.get_by_role("button", name="Try again")).to_have_count(1)
        expect(mint).to_be_enabled()
        assert errors == []
    finally:
        context.close()
        server.stopped.set()
        server.watch.stop()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_an_unverified_mint_retries_without_minting(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    from foil.bridge_cmd import bridge_root

    monkeypatch.setattr("foil_bridge.tailnet.tailnet", lambda: None)
    server = open_server(0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    token = read_desk_token()
    assert token is not None
    origin = f"http://127.0.0.1:{port}"
    codes = bridge_root() / "codes"
    context = browser.new_context()
    page = context.new_page()
    posts: list[str] = []
    page.on(
        "request",
        lambda request: posts.append(request.method) if request.method == "POST" else None,
    )
    try:
        page.goto(f"{origin}/desk?token={token}")
        page.route(
            "**/v1/pairing",
            lambda route: route.fulfill(status=500, body=b"")
            if route.request.method == "POST"
            else route.fallback(),
        )
        page.get_by_role("button", name="Show a code").click()
        expect(page.locator("#pair-note")).to_have_text("The result could not be verified.")
        retry = page.get_by_role("button", name="Try again")
        expect(retry).to_be_visible()
        before = len(posts)
        existing = set(codes.iterdir()) if codes.is_dir() else set()
        retry.click()
        expect(page.get_by_role("button", name="Show a code")).to_be_visible()
        assert posts[before:] == []
        assert (set(codes.iterdir()) if codes.is_dir() else set()) == existing
        page.unroute("**/v1/pairing")
        page.get_by_role("button", name="Show a code").click()
        expect(page.locator("#code")).to_be_visible()
        assert len(set(codes.iterdir()) - existing) == 1
    finally:
        context.close()
        server.stopped.set()
        server.watch.stop()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_a_parsed_null_releases_the_desk(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    monkeypatch.setattr("foil_bridge.tailnet.tailnet", lambda: None)
    server = open_server(0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    token = read_desk_token()
    assert token is not None
    origin = f"http://127.0.0.1:{port}"
    context = browser.new_context()
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    try:
        page.goto(f"{origin}/desk?token={token}")
        page.route(
            "**/v1/pairing",
            lambda route: route.fulfill(
                status=200, body=b"null", headers={"Content-Type": "application/json"}
            )
            if route.request.method == "POST"
            else route.fallback(),
        )
        mint = page.get_by_role("button", name="Show a code")
        mint.click()
        expect(page.locator("#pair-note")).to_have_text("The result could not be verified.")
        expect(page.locator("#code")).to_be_hidden()
        expect(mint).to_be_enabled()
        page.unroute("**/v1/pairing")
        mint.click()
        spent = page.locator("#code")
        expect(spent).to_be_visible()
        response = page.request.post(
            f"{origin}/v1/pair",
            data=json.dumps({"code": spent.inner_text()}),
            headers={"Origin": origin, "Content-Type": "application/json"},
        )
        assert response.ok
        device = response.json()["id"]
        page.reload()
        expect(page.locator("#devices")).to_contain_text(device)

        def null_list(route) -> None:
            if route.request.method == "GET" and route.request.url.endswith("/v1/devices"):
                route.fulfill(
                    status=200, body=b"null", headers={"Content-Type": "application/json"}
                )
                return
            route.fallback()

        page.route("**/v1/devices**", null_list)
        page.get_by_role("button", name="Revoke").click()
        row = page.locator("#devices li")
        expect(row).to_contain_text(device)
        expect(row).to_contain_text("The result could not be verified.")
        expect(row.get_by_role("button", name="Try again")).to_be_visible()
        assert errors == []
    finally:
        context.close()
        server.stopped.set()
        server.watch.stop()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_a_refused_mint_and_revoke_say_so(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    monkeypatch.setattr("foil_bridge.tailnet.tailnet", lambda: None)
    server = open_server(0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    token = read_desk_token()
    assert token is not None
    origin = f"http://127.0.0.1:{port}"
    context = browser.new_context()
    page = context.new_page()

    def refuse_writes(route) -> None:
        if route.request.method == "POST":
            route.fulfill(status=403, body=b"")
            return
        route.fallback()

    try:
        page.goto(f"{origin}/desk?token={token}")
        page.route("**/v1/pairing", refuse_writes)
        page.get_by_role("button", name="Show a code").click()
        expect(page.locator("#pair-note")).to_have_text("No new code was made. Try again")
        expect(page.locator("#code")).to_be_hidden()
        expect(page.locator("#qr")).to_be_hidden()
        page.unroute("**/v1/pairing")
        page.get_by_role("button", name="Show a code").click()
        spent = page.locator("#code")
        expect(spent).to_be_visible()
        response = page.request.post(
            f"{origin}/v1/pair",
            data=json.dumps({"code": spent.inner_text()}),
            headers={"Origin": origin, "Content-Type": "application/json"},
        )
        assert response.ok
        device = response.json()["id"]
        page.reload()
        expect(page.locator("#devices")).to_contain_text(device)
        page.route("**/v1/devices/**/revoke", refuse_writes)
        page.get_by_role("button", name="Revoke").click()
        row = page.locator("#devices li")
        expect(row).to_contain_text("The device wasn't revoked")
        expect(row).to_contain_text(device)
        expect(row.get_by_role("button", name="Revoke")).to_be_visible()
    finally:
        context.close()
        server.stopped.set()
        server.watch.stop()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_the_pairing_page_completes_pairing(
    monkeypatch: pytest.MonkeyPatch, browser: Browser
) -> None:
    from foil_bridge import auth

    from foil.bridge_cmd import bridge_root

    monkeypatch.setattr(
        "foil_bridge.tailnet.tailnet", lambda: ("box.tail1234.ts.net", "owner@github")
    )
    server = open_server(0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    token = read_desk_token()
    assert token is not None
    origin = f"http://127.0.0.1:{port}"
    context = browser.new_context()
    try:
        missing = context.new_page()
        missing.goto(f"{origin}/pair")
        expect(missing.locator("#status")).to_have_text(
            "This pairing code is missing or not a code. "
            "On the computer running Foil, open the Bridge desk and choose Show a code."
        )
        expired = auth.mint(None, seconds=60)
        (bridge_root() / "codes" / str(expired["code"])).write_text("1\n", encoding="utf-8")
        old = context.new_page()
        old.goto(f"{origin}/pair?code={expired['code']}")
        expect(old.locator("#status")).to_contain_text("This code expired.")
        expect(old.locator("#status")).to_contain_text("choose Show a code.")
        desk = context.new_page()
        desk.goto(f"{origin}/desk?token={token}")
        desk.get_by_role("button", name="Show a code").click()
        code = desk.locator("#code")
        expect(code).to_be_visible()
        expect(desk.locator("#qr")).to_be_visible()
        expect(desk.locator("#pair-note")).to_contain_text("until")
        phone = context.new_page()
        phone.goto(f"{origin}/pair?code={code.inner_text()}")
        expect(phone).to_have_url(re.compile(r"/\?token="), timeout=5000)
        expect(phone.locator("#lede")).to_contain_text("The conversation with the master")
        phone.goto(f"{origin}/pair?code={code.inner_text()}")
        expect(phone.locator("#status")).to_contain_text(
            "This code can't be used. It may have expired or already been used."
        )
        expect(phone.locator("#status")).to_contain_text("choose Show a code.")
        unknown = context.new_page()
        unknown.goto(f"{origin}/pair?code=ZZZZZZZZ")
        expect(unknown.locator("#status")).to_have_text(
            "This code can't be used. It may have expired or already been used. "
            "On the computer running Foil, open the Bridge desk and choose Show a code."
        )
        kept = phone.evaluate("localStorage.getItem('foil-bridge-token')")
        assert isinstance(kept, str) and "." in kept

        def _opened(page: object, body: bytes) -> None:
            fresh = auth.mint(None)
            page.route(  # type: ignore[attr-defined]
                "**/v1/pair",
                lambda route: route.fulfill(
                    status=200, content_type="application/json", body=body
                ),
            )
            page.goto(f"{origin}/pair?code={fresh['code']}")  # type: ignore[attr-defined]

        shaped = context.new_page()
        _opened(shaped, b'{"token":"not-a-token"}')
        expect(shaped.locator("#status")).to_have_text("This machine refused the page.")
        expect(shaped).to_have_url(re.compile(r"/pair\?code="))
        assert shaped.evaluate("localStorage.getItem('foil-bridge-token')") == kept
        broken = context.new_page()
        _opened(broken, b"not-json")
        expect(broken.locator("#status")).to_have_text("This machine refused the page.")
        expect(broken).to_have_url(re.compile(r"/pair\?code="))
        assert broken.evaluate("localStorage.getItem('foil-bridge-token')") == kept
        issued = "0123456789abcdef." + ("A" * 43)
        denied = context.new_page()
        denied.add_init_script(
            """
            const blocked = {
              getItem(key) { return localStorage.getItem(key); },
              setItem() { throw new Error("denied"); }
            };
            Object.defineProperty(window, "localStorage", { value: blocked });
            """
        )
        _opened(denied, json.dumps({"token": issued}).encode())
        expect(denied.locator("#status")).to_have_text("This browser did not keep the pairing.")
        expect(denied).to_have_url(re.compile(r"/pair\?code="))
        assert phone.evaluate("localStorage.getItem('foil-bridge-token')") == kept
    finally:
        context.close()
        server.stopped.set()
        server.watch.stop()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
