"""Signed lifecycle delivery and foil fleet target (F46)."""

from __future__ import annotations

import hashlib
import hmac
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from foil.cli import main
from foil.events import DEFAULT_HEADER, SECRET_NAME, runner_flush
from foil.store import load_registry
from tests.test_events import _baseline, _fleet, _records, _renew_skipped, _status
from tests.test_joined import _handoff
from tests.test_room_post import _install_tmux
from tests.test_slice_b import _repo


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0") or 0)
        body = self.rfile.read(length) if length else b""
        server = self.server
        assert isinstance(server, _Server)
        headers = {key.lower(): value for key, value in self.headers.items()}
        server.bodies.append(body)
        server.seen.append(headers)
        value = headers.get(server.header_name.lower(), "")
        if server.secret is None:
            ok, reason = (True, "")
        else:
            ok, reason = judge(value, body, server.secret, bound=server.bound)
        server.reasons.append(reason)
        code = 204 if ok else 401
        payload = b"secret-body"
        self.send_response(code)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, fmt: str, *args: object) -> None:
        return


class _Server(HTTPServer):
    def __init__(self, *, secret: bytes | None, header_name: str, bound: int) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.secret = secret
        self.header_name = header_name
        self.bound = bound
        self.bodies: list[bytes] = []
        self.seen: list[dict[str, str]] = []
        self.reasons: list[str] = []


def judge(
    value: str, body: bytes, secret: bytes, *, bound: int, now: int | None = None
) -> tuple[bool, str]:
    """The suite's receiver. Core does not apply ``bound``."""

    if now is None:
        now = int(time.time())
    parts: dict[str, str] = {}
    for item in value.split(","):
        key, sep, rest = item.partition("=")
        if sep:
            parts[key] = rest
    stamp = parts.get("t", "")
    mac = parts.get("v1", "")
    try:
        instant = int(stamp)
    except ValueError:
        return False, "bad"
    expected = hmac.new(secret, stamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    if len(mac) != len(expected) or not hmac.compare_digest(mac, expected):
        return False, "bad"
    if now - instant > bound:
        return False, "stale"
    return True, ""


def _serve(
    *, secret: bytes | None = None, header_name: str = DEFAULT_HEADER, bound: int = 300
) -> tuple[_Server, str]:
    server = _Server(secret=secret, header_name=header_name, bound=bound)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    return server, f"http://127.0.0.1:{port}/hook"


def _stop(server: _Server) -> None:
    server.shutdown()
    server.server_close()


def _pause(fleet: Path) -> None:
    runner_flush(fleet, "pause", seat="implementer-1", code=1, when="2026-11-30T03:29:21Z")


def test_set_show_and_secret_do_not_print_the_secret(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    capsys.readouterr()
    fleet = _fleet(repo)
    url = "http://127.0.0.1:9/hook"
    assert main(["fleet", "target", "show"]) == 0
    assert capsys.readouterr().out == "foil: no target\n"
    assert main(["fleet", "target", "set", url]) == 0
    assert capsys.readouterr().out == "foil: target set\n"
    stored = json.loads((fleet / "run" / "lifecycle.json").read_text(encoding="utf-8"))
    assert list(stored) == ["url"]
    assert stored["url"] == url
    assert main(["fleet", "target", "show"]) == 0
    shown = capsys.readouterr().out
    assert shown == f"{url}\n{DEFAULT_HEADER}\n"
    assert main(["fleet", "target", "secret"]) == 0
    path = fleet / "run" / SECRET_NAME
    secret = path.read_bytes()
    printed = capsys.readouterr().out
    assert printed == f"{path}\n"
    assert secret not in printed.encode()
    assert secret not in shown.encode()
    assert path.stat().st_mode & 0o777 == 0o600
    assert main(["fleet", "target", "secret"]) == 0
    assert capsys.readouterr().out == f"{path}\n"
    assert path.read_bytes() == secret


def test_a_bad_header_or_url_leaves_the_file_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    fleet = _fleet(repo)
    url = "http://127.0.0.1:9/hook"
    assert main(["fleet", "target", "set", url]) == 0
    capsys.readouterr()
    path = fleet / "run" / "lifecycle.json"
    before = path.read_bytes()
    for header in ("", "Not A Name", "Bad:Name", "ghp_" + "a" * 36):
        assert main(["fleet", "target", "set", url, header]) == 1
        err = capsys.readouterr().err
        assert err.startswith("foil: ")
        assert path.read_bytes() == before
    assert main(["fleet", "target", "set", "http://ada:bob@127.0.0.1/hook"]) == 1
    assert capsys.readouterr().err == "foil: invalid target URL\n"
    assert path.read_bytes() == before


def test_clear_uses_the_no_target_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    fleet = _fleet(repo)
    server, url = _serve()
    try:
        assert main(["fleet", "target", "set", url]) == 0
        capsys.readouterr()
        assert main(["fleet", "target", "clear"]) == 0
        assert capsys.readouterr().out == "foil: target cleared\n"
        assert not (fleet / "run" / "lifecycle.json").exists()
        _pause(fleet)
    finally:
        _stop(server)
    assert server.bodies == []
    record = _records(fleet)[0]
    assert record["attempted"] is False
    assert record["payload"]["event_type"] == "failure"


def test_a_file_with_only_a_url_sends_no_signature_until_the_secret_exists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    fleet = _fleet(repo)
    server, url = _serve()
    try:
        (fleet / "run" / "lifecycle.json").write_text(
            json.dumps({"url": url}) + "\n", encoding="utf-8"
        )
        runner_flush(fleet, "pause", seat="implementer-1", code=1, when="2026-11-30T03:29:21Z")
        assert "foil-signature" not in server.seen[0]
        assert "authorization" not in server.seen[0]
        assert main(["fleet", "target", "secret"]) == 0
        printed = capsys.readouterr().out
        secret = (fleet / "run" / SECRET_NAME).read_bytes()
        assert secret not in printed.encode()
        runner_flush(fleet, "pause", seat="implementer-1", code=1, when="2026-11-30T03:29:22Z")
    finally:
        _stop(server)
    assert len(server.bodies) == 2
    assert "foil-signature" in server.seen[1]
    assert server.seen[1]["foil-signature"].startswith("t=")


def test_a_signed_post_matches_and_a_bad_or_stale_one_is_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    fleet = _fleet(repo)
    assert main(["fleet", "target", "secret"]) == 0
    capsys.readouterr()
    secret = (fleet / "run" / SECRET_NAME).read_bytes()
    server, url = _serve(secret=secret, header_name="X-Wake")
    try:
        assert main(["fleet", "target", "set", url, "X-Wake"]) == 0
        capsys.readouterr()
        stored = json.loads((fleet / "run" / "lifecycle.json").read_text(encoding="utf-8"))
        assert stored["header"] == "X-Wake"
        assert list(stored) == ["url", "header"]
        _pause(fleet)
        header = server.seen[0]["x-wake"]
        body = server.bodies[0]
        assert header.startswith("t=") and ",v1=" in header
        mac = header.split(",v1=", 1)[1]
        assert len(mac) == 64 and mac == mac.lower()
        assert judge(header, body, secret, bound=300) == (True, "")
        assert judge(header, body, b"other-secret", bound=300)[0] is False
        stamp = int(header.split(",", 1)[0].removeprefix("t="))
        assert judge(header, body, secret, bound=300, now=stamp + 301) == (False, "stale")
        assert _records(fleet)[0]["accepted"] is True
        assert "authorization" not in server.seen[0]
        assert "secret-body" not in json.dumps(_records(fleet)[0])
    finally:
        _stop(server)


def test_the_receiver_rejects_a_stale_delivery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    fleet = _fleet(repo)
    assert main(["fleet", "target", "secret"]) == 0
    capsys.readouterr()
    secret = (fleet / "run" / SECRET_NAME).read_bytes()
    server, url = _serve(secret=secret, bound=-1)
    try:
        assert main(["fleet", "target", "set", url]) == 0
        capsys.readouterr()
        _pause(fleet)
    finally:
        _stop(server)
    assert server.reasons == ["stale"]
    assert _records(fleet)[0]["accepted"] is False
    assert _records(fleet)[0]["error"] == "status 401"


def test_a_worker_a_launched_lead_and_the_master_cannot_set_the_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    url = "http://127.0.0.1:9/hook"
    monkeypatch.setenv("FOIL_SEAT_ID", "implementer-1")
    assert main(["fleet", "target", "set", url]) == 1
    assert capsys.readouterr().err == "foil: not allowed\n"
    monkeypatch.setenv("FOIL_SEAT_ID", "lead")
    assert main(["fleet", "target", "set", url]) == 1
    assert capsys.readouterr().err == "foil: not allowed\n"
    monkeypatch.delenv("FOIL_SEAT_ID")
    monkeypatch.setenv("FOIL_MASTER", "1")
    assert main(["fleet", "target", "show"]) == 1
    assert capsys.readouterr().err == "foil: the master does not set the target\n"
    assert not (_fleet(repo) / "run" / "lifecycle.json").exists()


def test_a_joined_lead_may_set_the_target_and_leave_still_returns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _install_tmux(monkeypatch)
    assert main(["seat", "join", "lead"]) == 0
    capsys.readouterr()
    _handoff(repo)
    fleet = _fleet(repo)
    _renew_skipped(fleet)
    _baseline(fleet)
    assert main(["fleet", "target", "set", "http://127.0.0.1:9/hook"]) == 0
    capsys.readouterr()
    calls: list[str] = []
    monkeypatch.setattr(
        "foil.events._deliver", lambda url, payload: calls.append(url) or (True, "")
    )
    assert main(["fleet", "target", "clear"]) == 0
    _status(fleet)
    assert main(["seat", "leave"]) == 0
    assert calls == []
    assert load_registry(repo)["seats"]["lead"]["state"] == "killed"
    assert _records(fleet)[0]["attempted"] is False
