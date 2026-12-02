"""The desk page in a browser: show a code, pair once, revoke.

It needs Chromium for Playwright:
`uv run --frozen --extra dev playwright install --only-shell chromium`.
"""

from __future__ import annotations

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
from tests.test_answer import _lead_mail, _question
from tests.test_bridge_evidence import _registry, _seat
from tests.test_bridge_home import _goal_ahead, _key, _master_mail, _short_repo
from tests.test_bridge_settings import _harness, _list, _update


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        launched = playwright.chromium.launch()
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
            expect(page.locator("#questions")).to_contain_text("The result could not be loaded.")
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
            expect(page.locator("#questions")).not_to_contain_text("None.")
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
            expect(page.get_by_text("Which reading?", exact=True)).to_be_visible()
            expect(page.get_by_role("button", name="Apply this setting")).to_be_visible()
            assert api.roster_show(repo, "main", "user", "lead")["permission"] == "auto"
            page.get_by_role("button", name="keep", exact=True).click()
            expect(page.get_by_text("answered, waiting for lead")).to_be_visible()
            mail = _lead_mail(repo)[0].read_text(encoding="utf-8")
            assert mail.split("---", 2)[2].lstrip("\n").startswith("question: reading\n")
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
            expect(page.get_by_text("Which reading?", exact=True)).to_be_visible()
            expect(page.get_by_role("button", name="Merge this fleet")).to_be_visible()
            message = page.locator("#message")
            message.fill("fix the calc")
            page.locator("#say").get_by_role("button", name="Send").click()
            expect(page.get_by_text("fix the calc", exact=True)).to_be_visible()
            assert _lead_mail(repo) == []
            page.get_by_role("button", name="keep", exact=True).click()
            expect(page.get_by_text("answered, waiting for lead")).to_be_visible()
            mail = _lead_mail(repo)[0].read_text(encoding="utf-8")
            assert mail.split("---", 2)[2].lstrip("\n").startswith("question: reading\n")
            page.get_by_role("button", name="Merge this fleet").click()
            expect(page.get_by_role("button", name="Done.", exact=True)).to_be_visible()
            assert (repo / "from-goal.txt").read_text(encoding="utf-8") == "from the goal\n"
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
            expect(page.get_by_text("Which reading?", exact=True)).to_be_visible()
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
        expect(page.get_by_role("button", name="Try again")).to_be_visible()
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
        expect(page.get_by_role("button", name="Try again")).to_be_visible()
        page.unroute("**/v1/devices")
        page.route(
            "**/v1/session",
            lambda route: route.fulfill(
                status=200, content_type="application/json", body=b"not-json"
            ),
        )
        page.reload()
        expect(page.locator("#lede")).to_contain_text("This machine refused the page.")
        expect(page.get_by_role("button", name="Try again")).to_be_visible()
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
    """An empty object or a null entry is not drawn, and a real row still is."""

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
        expect(page.locator("#devices")).to_have_text("")
        page.unroute("**/v1/devices")
        page.route("**/v1/devices", _devices(b"[null]"))
        page.reload()
        expect(page.locator("#lede")).to_contain_text("This machine refused the page.")
        expect(page.locator("#lede").get_by_role("button", name="Try again")).to_be_visible()
        expect(page.get_by_role("button", name="Revoke")).to_have_count(0)
        before = posts["n"]
        page.locator("#lede").get_by_role("button", name="Try again").click()
        expect(page).to_have_url(re.compile(r"again=1"))
        page.wait_for_timeout(300)
        assert posts["n"] == before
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
        expect(page.locator("#devices")).to_have_text("")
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
        expect(page.get_by_role("button", name="Try again")).to_be_visible()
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
            expect(page.get_by_text("Which reading?", exact=True)).to_be_visible()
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
            page.locator("#notify input[data-kind=question]").check()
            expect(page.locator("#lede")).to_contain_text(_RECOVERY)
            assert posts["n"] == 1
            page.locator("#lede").get_by_role("button", name="Try again").click()
            expect(page).to_have_url(re.compile(r"again=1"))
            expect(page.get_by_text("Which reading?", exact=True)).to_be_visible()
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
            expect(page.get_by_text("Which reading?", exact=True)).to_be_visible()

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
            expect(page.get_by_text("Which reading?", exact=True)).to_be_visible()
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
            page.reload()
            expect(page.get_by_text("Which reading?", exact=True)).to_be_visible()
            box = page.locator("#notify input[data-kind=question]")
            expect(box).not_to_be_checked()
            page.route(
                "**/v1/push/settings",
                lambda route: route.abort("failed")
                if route.request.method == "POST"
                else route.continue_(),
            )
            box.check()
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
            expect(page.get_by_text("Which reading?", exact=True)).to_be_visible()
            page.wait_for_timeout(300)
            assert posts["n"] == 0
            page.unroute("**/*")
            page.unroute("**/v1/push/settings")
            box = page.locator("#notify input[data-kind=question]")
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
            box.uncheck()
            expect(page.locator("#notify-note")).to_contain_text(_UNREACHABLE)
            expect(box).to_be_checked()
            page.unroute("**/v1/push/settings")
            page.route(
                "**/v1/answer",
                lambda route: route.fulfill(status=500, body=b'{"error":"no"}'),
            )
            before = len(_lead_mail(repo))
            page.get_by_role("button", name="keep", exact=True).click()
            expect(page.get_by_text("no", exact=True)).to_be_visible()
            expect(page.locator("#lede")).not_to_contain_text(_UNREACHABLE)
            assert len(_lead_mail(repo)) == before
            page.unroute("**/v1/answer")
            page.goto(f"{origin}/?token={token}&card=missing-card")
            expect(page.get_by_text("Which reading?", exact=True)).to_be_visible()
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
            expect(page.get_by_role("button", name="Try again")).to_be_visible()
            page.unroute("**/v1/devices")
            page.goto(f"{origin}/?token={token}")
            expect(page.get_by_text("Which reading?", exact=True)).to_be_visible()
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
