"""Loopback auth, pairing, and the id-only change stream."""

from __future__ import annotations

import http.client
import json
import os
import socket
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import quote

import pytest
from foil_bridge import auth
from foil_bridge.qr import svg
from foil_bridge.server import open_server
from foil_bridge.watch import diff, scan

from foil.bridge_cmd import read_desk_token
from foil.cli import main
from foil.project import store_root

NODE = ("box.tail1234.ts.net", "owner@github")
SENTINEL = "SENTINEL-BRIDGE-BYTES"
OUTSIDE = "SENTINEL-OUTSIDE-BYTES"


@contextmanager
def _serving(
    monkeypatch: pytest.MonkeyPatch, node: tuple[str, str] | None = None
) -> Iterator[object]:
    monkeypatch.setattr("foil_bridge.tailnet.tailnet", lambda: node)
    server = open_server(0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.stopped.set()
        server.watch.stop()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _request(
    port: int,
    method: str,
    path: str,
    *,
    token: str | None = None,
    headers: dict[str, str] | None = None,
    body: object | None = None,
) -> tuple[int, bytes]:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    header = dict(headers or {})
    payload = None
    if token:
        header["Authorization"] = f"Bearer {token}"
    if body is not None:
        payload = json.dumps(body).encode()
        header.setdefault("Content-Type", "application/json")
    connection.request(method, path, body=payload, headers=header)
    response = connection.getresponse()
    data = response.read()
    status = response.status
    connection.close()
    return status, data


def _origin(port: int) -> dict[str, str]:
    return {"Origin": f"http://127.0.0.1:{port}"}


def test_no_token_is_refused_including_forged_tailnet_headers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with _serving(monkeypatch) as server:
        port = server.server_address[1]
        assert server.server_address[0] == "127.0.0.1"
        forged = {
            "Tailscale-User-Login": NODE[1],
            "X-Forwarded-For": "203.0.113.8",
            "X-Forwarded-Host": NODE[0],
            "Tailscale-Funnel-Request": "true",
        }
        status, body = _request(port, "GET", "/", headers=forged)
        assert status == 401 and body == b""
        status, body = _request(port, "GET", "/", token=read_desk_token(), headers=forged)
        assert status == 403 and body == b""
        status, body = _request(port, "GET", "/", token=read_desk_token())
        assert status == 200 and b"The conversation with the master" in body
        status, body = _request(port, "GET", "/desk", token=read_desk_token())
        assert status == 200 and b"Show a code" in body
        status, body = _request(port, "GET", "/v1/terminal")
        assert status == 401 and body == b""
        status, body = _request(port, "GET", "/v1/terminal", token=read_desk_token())
        assert status == 404 and body == b""


def test_tailnet_owner_is_extra_and_still_needs_the_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with _serving(monkeypatch, NODE) as server:
        port = server.server_address[1]
        host = {"Host": NODE[0]}
        owner = {
            **host,
            "Tailscale-User-Login": NODE[1],
            "X-Forwarded-Host": NODE[0],
        }
        status, body = _request(port, "GET", "/", headers=owner)
        assert status == 401 and body == b""
        status, body = _request(port, "GET", "/v1/home", headers=owner)
        assert status == 401 and body == b""
        status, body = _request(port, "GET", "/", token=read_desk_token(), headers=owner)
        assert status == 200
        wrong = {**owner, "Tailscale-User-Login": "someone-else"}
        status, _body = _request(port, "GET", "/", token=read_desk_token(), headers=wrong)
        assert status == 403


def test_pairing_code_works_once(monkeypatch: pytest.MonkeyPatch) -> None:
    with _serving(monkeypatch) as server:
        port = server.server_address[1]
        desk = read_desk_token()
        assert desk is not None
        status, _body = _request(port, "POST", "/v1/pairing", token=desk)
        assert status == 403
        status, _body = _request(
            port, "POST", "/v1/pairing", token=desk, headers={"Origin": "http://127.0.0.1:1"}
        )
        assert status == 403
        status, body = _request(port, "POST", "/v1/pairing", token=desk, headers=_origin(port))
        assert status == 200
        minted = json.loads(body)
        code = minted["code"]
        assert minted["url"] == ""
        status, page = _request(port, "GET", f"/pair?code={code}")
        assert status == 200 and code.encode() in page
        assert auth.code_pending(code)
        status, _body = _request(
            port,
            "POST",
            "/v1/pair",
            body={"code": code},
            headers={**_origin(port), "X-Forwarded-For": "203.0.113.9"},
        )
        assert status == 403
        assert auth.code_pending(code)
        status, body = _request(
            port, "POST", "/v1/pair", body={"code": code}, headers=_origin(port)
        )
        assert status == 200
        device = json.loads(body)
        assert auth.code_pending(code) is False
        status, _body = _request(
            port, "POST", "/v1/pair", body={"code": code}, headers=_origin(port)
        )
        assert status == 401
        status, _body = _request(
            port, "POST", "/v1/pairing", token=device["token"], headers=_origin(port)
        )
        assert status == 403
        status, listed = _request(port, "GET", "/v1/devices", token=desk)
        assert status == 200 and device["id"].encode() in listed
        status, _body = _request(
            port,
            "POST",
            f"/v1/devices/{device['id']}/revoke",
            token=desk,
            headers=_origin(port),
        )
        assert status == 200
        status, listed = _request(port, "GET", "/v1/devices", token=desk)
        assert device["id"].encode() not in listed


def _pair_page(port: int, code: str | None) -> tuple[int, bytes, str]:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    path = "/pair" if code is None else "/pair?code=" + quote(code, safe="")
    connection.request("GET", path)
    response = connection.getresponse()
    body = response.read()
    status = response.status
    policy = response.getheader("Content-Security-Policy") or ""
    connection.close()
    return status, body, policy


def test_a_bad_pairing_code_explains_itself(monkeypatch: pytest.MonkeyPatch) -> None:
    from foil_bridge import auth

    from foil.bridge_cmd import bridge_root

    before = time.time()
    minted = auth.mint(None)
    assert int(before) + 15 * 60 <= int(minted["expires"]) <= int(before) + 15 * 60 + 2
    short = auth.mint(None, seconds=60)
    assert int(before) + 60 <= int(short["expires"]) <= int(before) + 62
    with _serving(monkeypatch) as server:
        port = server.server_address[1]
        status, page, policy = _pair_page(port, str(minted["code"]))
        assert status == 200 and b"connect-src 'self'" in policy.encode()
        assert b"fetch(\"/v1/pair\"" in page
        assert b"response.status === 401" in page
        assert b"response.status === 403" in page
        assert b"This address is not allowed." in page
        assert b"This machine refused the page." in page
        assert b"This browser did not keep the pairing." in page
        marker = b"Check Tailscale."
        split = page.index(marker)
        assert b"fetch(\"/v1/pair\"" in page[:split]
        assert b"response.json()" in page[:split]
        expired = str(short["code"])
        (bridge_root() / "codes" / expired).write_text("1\n", encoding="utf-8")
        status, page, _policy = _pair_page(port, expired)
        assert status == 200 and b"This code expired." in page
        assert b"choose Show a code." in page and page.strip() != b""
        assert b"ask for a new code" not in page
        desk = read_desk_token()
        assert desk is not None
        status, body = _request(
            port, "POST", "/v1/pairing", token=desk, headers=_origin(port)
        )
        minted_body = json.loads(body)
        used = minted_body["code"]
        assert isinstance(minted_body["remaining"], int)
        assert 0 <= minted_body["remaining"] <= 15 * 60
        assert status == 200
        status, _body = _request(
            port, "POST", "/v1/pair", body={"code": used}, headers=_origin(port)
        )
        assert status == 200
        status, page, _policy = _pair_page(port, used)
        assert status == 200 and b"This code can't be used." in page
        assert b"already been used." in page and b"choose Show a code" in page
        status, page, _policy = _pair_page(port, None)
        assert status == 200 and b"This pairing code is missing or not a code." in page
        assert b"choose Show a code" in page
        status, page, _policy = _pair_page(port, "not-a-code")
        assert status == 200 and b"This pairing code is missing or not a code." in page
        status, page, _policy = _pair_page(port, "ZZZZZZZZ")
        assert status == 200 and b"This code can't be used." in page
        assert b"This code expired." not in page


def test_manifest_worker_and_offline_page(monkeypatch: pytest.MonkeyPatch) -> None:
    with _serving(monkeypatch) as server:
        port = server.server_address[1]
        token = read_desk_token()
        assert token is not None
        status, body = _request(port, "GET", "/manifest.webmanifest", token=token)
        assert status == 200
        manifest = json.loads(body)
        assert manifest["name"] == "Foil Bridge"
        assert manifest["short_name"] == "Bridge"
        assert manifest["display"] == "standalone"
        assert manifest["start_url"] == f"/?token={quote(token, safe='')}"
        sizes = {icon["sizes"]: icon["src"] for icon in manifest["icons"]}
        assert set(sizes) == {"192x192", "512x512"}
        assert all(f"token={quote(token, safe='')}" in src for src in sizes.values())
        status, icon = _request(port, "GET", "/icon-192.png", token=token)
        assert status == 200 and icon.startswith(b"\x89PNG")
        status, worker = _request(port, "GET", "/sw.js", token=token)
        assert status == 200 and b"fetch" in worker and b"/offline" in worker
        status, page = _request(port, "GET", "/offline", token=token)
        assert status == 200
        assert b"This machine can't be reached. Check Tailscale." in page
        drawn = svg(f"https://{NODE[0]}/pair?code=23456789")
        assert drawn.startswith("<svg") and 'fill="#241c14"' in drawn


def test_events_name_the_path_and_not_the_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FOIL_BRIDGE_INTERVAL", "0.05")
    with _serving(monkeypatch) as server:
        assert server.watch.baseline.wait(3)
        port = server.server_address[1]
        token = read_desk_token()
        assert token is not None
        root = store_root()
        outside = tmp_path / "outside.txt"
        outside.write_text(OUTSIDE, encoding="utf-8")
        (root / "linked.txt").symlink_to(outside)
        sock = socket.create_connection(("127.0.0.1", port), timeout=3)
        try:
            target = "/v1/events?token=" + quote(token, safe="")
            sock.sendall(
                f"GET {target} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode()
            )
            folder = root / "projects" / "demo" / "fleets" / "main" / "board" / "mail"
            folder.mkdir(parents=True)
            (folder / "note.txt").write_text(SENTINEL, encoding="utf-8")
            (root / "bridge" / "desk").touch()
            sock.settimeout(0.3)
            buf = b""
            deadline = time.time() + 3
            wanted = b"projects/demo/fleets/main/board/mail/note.txt"
            while time.time() < deadline and wanted not in buf:
                try:
                    chunk = sock.recv(4096)
                except TimeoutError:
                    continue
                if not chunk:
                    break
                buf += chunk
        finally:
            sock.close()
        assert b'data: {"id":"projects/demo/fleets/main/board/mail/note.txt"}' in buf
        assert SENTINEL.encode() not in buf
        assert b"bridge/desk" not in buf
        assert OUTSIDE.encode() not in buf
        status, body = _request(port, "GET", "/v1/items", token=token)
        assert status == 200
        assert b"projects/demo/fleets/main/board/mail/note.txt" in body
        assert b"linked.txt" not in body
        assert SENTINEL.encode() not in body
        assert OUTSIDE.encode() not in body
        status, body = _request(
            port, "GET", "/v1/items/projects/demo/fleets/main/board/mail/note.txt", token=token
        )
        row = json.loads(body)
        assert status == 200 and set(row) == {"id", "mtime"}
        assert row["id"] == "projects/demo/fleets/main/board/mail/note.txt"
        status, body = _request(port, "GET", "/v1/items/linked.txt", token=token)
        assert status == 404 and OUTSIDE.encode() not in body


def test_startup_succeeds_on_a_large_store_and_mail_does_not_walk_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "store"
    bulk = root / "projects" / "demo" / "worktrees" / "seat"
    bulk.mkdir(parents=True)
    for index in range(200):
        (bulk / f"{index}.txt").write_text("bulk", encoding="utf-8")
    mail = root / "projects" / "demo" / "fleets" / "main" / "board" / "mail"
    mail.mkdir(parents=True)
    marker = "projects/demo/fleets/main/board/mail/marker.txt"
    note = "projects/demo/fleets/main/board/mail/note.txt"
    (root / marker).write_text("marker", encoding="utf-8")
    (root / "projects" / "demo" / "note.txt").write_text("outside-the-watch", encoding="utf-8")
    monkeypatch.setenv("FOIL_HOME", str(root))
    monkeypatch.setenv("FOIL_BRIDGE_INTERVAL", "0.05")
    monkeypatch.setattr("foil_bridge.tailnet.tailnet", lambda: None)

    entered = threading.Event()
    release = threading.Event()
    walked: list[str] = []
    real_scandir = os.scandir

    def recording(path: str | os.PathLike[str]):
        first = not entered.is_set()
        entered.set()
        if first:
            release.wait(timeout=10)
        walked.append(str(path))
        return real_scandir(path)

    monkeypatch.setattr("foil_bridge.watch.os.scandir", recording)
    done: list[bool] = []
    servers: list[object] = []
    errors: list[BaseException] = []

    def launch() -> None:
        try:
            servers.append(open_server(0))
        except BaseException as exc:
            errors.append(exc)
        finally:
            done.append(True)

    starter = threading.Thread(target=launch)
    starter.start()
    server = None
    serve: threading.Thread | None = None
    try:
        assert entered.wait(2)
        starter.join(1)
        assert done and not errors
        server = servers[0]
        port = server.server_address[1]
        probe = socket.create_connection(("127.0.0.1", port), timeout=1)
        probe.close()
        serve = threading.Thread(target=server.serve_forever, daemon=True)
        serve.start()
        token = read_desk_token()
        assert token is not None
        status, body = _request(port, "GET", "/v1/items", token=token)
        assert status == 200 and marker.encode() not in body
        release.set()
        assert server.watch.baseline.wait(3)
        status, body = _request(port, "GET", "/v1/items", token=token)
        assert status == 200 and marker.encode() in body
        assert b"projects/demo/note.txt" not in body
        assert b"worktrees/" not in body
        sock = socket.create_connection(("127.0.0.1", port), timeout=3)
        try:
            target = "/v1/events?token=" + quote(token, safe="")
            sock.sendall(f"GET {target} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode())
            (mail / "note.txt").write_text(SENTINEL, encoding="utf-8")
            sock.settimeout(0.3)
            buf = b""
            deadline = time.time() + 3
            wanted = note.encode()
            while time.time() < deadline and wanted not in buf:
                try:
                    chunk = sock.recv(4096)
                except TimeoutError:
                    continue
                if not chunk:
                    break
                buf += chunk
        finally:
            sock.close()
        assert f'data: {{"id":"{note}"}}'.encode() in buf
        assert SENTINEL.encode() not in buf
        assert b"worktrees/" not in buf
        assert walked
        assert all("worktrees" not in path for path in walked)
        assert any(path.endswith(f"{os.sep}board{os.sep}mail") for path in walked)
        status, body = _request(port, "GET", "/v1/items", token=token)
        assert status == 200 and note.encode() in body
        assert b"worktrees/" not in body
    finally:
        release.set()
        starter.join(6)
        found = servers[0] if servers else None
        if found is not None:
            found.stopped.set()
            found.watch.stop()
            if serve is not None:
                found.shutdown()
                serve.join(5)
            found.server_close()


def test_doctor_is_clear_when_the_page_answers_401(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    binary = tmp_path / "bin" / "foil-bridge"
    binary.parent.mkdir()
    binary.write_text("#!/bin/sh\nprintf 'foil-bridge 0.1.0\\n'\n", encoding="utf-8")
    binary.chmod(0o755)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("PATH", str(binary.parent))
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    with _serving(monkeypatch) as server:
        port = server.server_address[1]
        monkeypatch.setenv("FOIL_BRIDGE_PORT", str(port))
        deadline = time.time() + 3
        while time.time() < deadline:
            try:
                status, _body = _request(port, "GET", "/")
            except OSError:
                time.sleep(0.02)
                continue
            if status == 401:
                break
        else:
            raise AssertionError("the page did not answer")
        assert main(["bridge", "install"]) == 0
        capsys.readouterr()
        assert main(["doctor"]) == 0
        assert capsys.readouterr().out.splitlines() == [
            "bridge: installed",
            "unit: ok",
            "token: ok",
            "listen: up",
            "tailscale: not installed",
            "master: not started",
            "runners: none",
            "push: off",
        ]


def test_overview_refuses_a_missing_token_a_wrong_host_and_post(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with _serving(monkeypatch) as server:
        port = server.server_address[1]
        token = read_desk_token()
        status, body = _request(port, "GET", "/v1/overview")
        assert status == 401 and body == b""
        status, body = _request(
            port, "GET", "/v1/overview", token=token, headers={"Host": "evil.example"}
        )
        assert status == 403 and body == b""
        status, body = _request(
            port,
            "POST",
            "/v1/overview",
            token=token,
            headers=_origin(port),
            body={},
        )
        assert status == 404 and body == b""
        status, body = _request(port, "GET", "/v1/overview", token=token)
        assert status == 200
        payload = json.loads(body)
        assert set(payload) == {
            "at",
            "goals",
            "finished_more",
            "empty",
            "approvals",
            "changes",
        }
        status, body = _request(port, "HEAD", "/v1/overview", token=token)
        assert status == 200 and body == b""
        status, body = _request(port, "GET", "/v1/home", token=token)
        assert status == 200
        assert "summary" not in json.loads(body)


def test_overview_since_cases(monkeypatch: pytest.MonkeyPatch) -> None:
    with _serving(monkeypatch) as server:
        port = server.server_address[1]
        token = read_desk_token()
        status, body = _request(port, "GET", "/v1/overview?since=yesterday", token=token)
        assert status == 400
        assert json.loads(body)["error"] == "foil: since is YYYY-MM-DDTHH:MM:SSZ"
        status, body = _request(port, "GET", "/v1/overview", token=token)
        assert status == 200
        payload = json.loads(body)
        at = payload["at"]
        missing = payload["changes"]["since"]
        status, body = _request(
            port, "GET", "/v1/overview?since=2020-01-01T00:00:00Z", token=token
        )
        assert status == 200
        old = json.loads(body)
        assert old["changes"]["since"] == missing
        future = "2099-01-01T00:00:00Z"
        status, body = _request(port, "GET", f"/v1/overview?since={future}", token=token)
        assert status == 200
        ahead = json.loads(body)
        assert ahead["changes"]["since"] == ahead["at"]
        assert at.endswith("Z")


def test_a_request_during_the_fill_waits_for_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A request that arrives during the start fill shares that fill."""

    from foil_bridge import overview as overview_mod

    active = {"n": 0, "peak": 0}
    lock = threading.Lock()
    real = overview_mod.snapshot

    def slow(since: str = "") -> dict:
        with lock:
            active["n"] += 1
            active["peak"] = max(active["peak"], active["n"])
        time.sleep(0.8)
        try:
            return real(since)
        finally:
            with lock:
                active["n"] -= 1

    monkeypatch.setattr(overview_mod, "snapshot", slow)
    with _serving(monkeypatch) as server:
        port = server.server_address[1]
        token = read_desk_token()
        deadline = time.time() + 2
        while active["n"] == 0 and time.time() < deadline:
            time.sleep(0.01)
        assert active["n"] == 1
        status, body = _request(port, "GET", "/v1/overview", token=token)
        assert status == 200
        assert json.loads(body)["goals"] == []
        assert server.overview_filled.is_set()
        assert active["peak"] == 1


def test_overview_answers_when_the_start_fill_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failed start fill still lets GET /v1/overview answer."""

    from foil_bridge import overview as overview_mod

    real = overview_mod.snapshot
    calls = {"n": 0}

    def boom(since: str = "") -> dict:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("fill failed")
        return real(since)

    monkeypatch.setattr(overview_mod, "snapshot", boom)
    with _serving(monkeypatch) as server:
        port = server.server_address[1]
        token = read_desk_token()
        deadline = time.time() + 2
        while not server.overview_filled.is_set() and time.time() < deadline:
            time.sleep(0.01)
        assert server.overview_filled.is_set()
        status, body = _request(port, "GET", "/v1/overview", token=token)
        assert status == 200
        assert json.loads(body)["goals"] == []
        assert calls["n"] >= 2


def test_overview_answers_when_the_start_fill_hangs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A hung start fill still lets GET /v1/overview answer after the wait."""

    from foil_bridge import overview as overview_mod
    from foil_bridge import server as server_mod

    started = threading.Event()
    release = threading.Event()
    real = overview_mod.snapshot
    calls = {"n": 0}

    def hang(since: str = "") -> dict:
        calls["n"] += 1
        if calls["n"] == 1:
            started.set()
            release.wait(30)
        return real(since)

    monkeypatch.setattr(server_mod, "_OVERVIEW_FILL_WAIT", 0.2)
    monkeypatch.setattr(overview_mod, "snapshot", hang)
    with _serving(monkeypatch) as server:
        port = server.server_address[1]
        token = read_desk_token()
        assert started.wait(2)
        began = time.time()
        status, body = _request(port, "GET", "/v1/overview", token=token)
        elapsed = time.time() - began
        release.set()
        assert status == 200
        assert json.loads(body)["goals"] == []
        assert elapsed < 2
        assert not server.overview_filled.is_set()


def test_a_large_change_is_one_star() -> None:
    current = {f"files/{index}.txt": 1 for index in range(501)}
    assert diff({}, current) == ["*"]


def test_scan_records_board_files_and_skips_symlinks(tmp_path: Path) -> None:
    board = tmp_path / "projects" / "demo" / "fleets" / "main" / "board"
    board.mkdir(parents=True)
    note = board / "status.md"
    note.write_text("ok\n", encoding="utf-8")
    outside = tmp_path / "outside.txt"
    outside.write_text("secret\n", encoding="utf-8")
    (board / "linked.md").symlink_to(outside)
    work = tmp_path / "projects" / "demo" / "worktrees" / "main"
    work.mkdir(parents=True)
    (work / "hidden.md").write_text("no\n", encoding="utf-8")
    found = scan(tmp_path)
    assert "projects/demo/fleets/main/board/status.md" in found
    assert "projects/demo/fleets/main/board/linked.md" not in found
    assert "projects/demo/worktrees/main/hidden.md" not in found
