"""Lifecycle records: write first, send only to one valid target (F46)."""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from foil.api import inbox
from foil.cli import main
from foil.events import KEYS, event_id, notice_flush, runner_flush
from foil.journal import note, read_log
from foil.project import foil_root
from foil.store import load_registry
from tests.test_joined import _handoff
from tests.test_room_post import _install_tmux
from tests.test_slice_b import _repo

PAYLOAD_KEYS = [
    "event_id",
    "fleet_id",
    "task_id",
    "event_type",
    "time",
    "summary",
    "status",
]


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0") or 0)
        body = self.rfile.read(length) if length else b""
        server = self.server
        assert isinstance(server, _Server)
        server.bodies.append(body)
        server.seen.append({key.lower(): value for key, value in self.headers.items()})
        index = len(server.bodies) - 1
        code = server.codes[index] if index < len(server.codes) else 204
        payload = b"secret-body"
        self.send_response(code)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, fmt: str, *args: object) -> None:
        return


class _Server(HTTPServer):
    def __init__(self, codes: list[int]) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.codes = codes
        self.bodies: list[bytes] = []
        self.seen: list[dict[str, str]] = []


def _serve(codes: list[int]) -> tuple[_Server, str]:
    server = _Server(codes)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    return server, f"http://127.0.0.1:{port}/hook"


def _fleet(repo: Path) -> Path:
    return foil_root(repo) / "fleets" / "main"


def _target(fleet: Path, url: str) -> None:
    (fleet / "run" / "lifecycle.json").write_text(
        json.dumps({"url": url}) + "\n", encoding="utf-8"
    )


def _baseline(fleet: Path, *, state: str = "working") -> None:
    directory = fleet / "run" / "lifecycle"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "baseline.json").write_text(
        json.dumps({"schema": 1, "results": [], "state": state, "updated": ""}) + "\n",
        encoding="utf-8",
    )


def _status(fleet: Path) -> None:
    board = fleet / "board"
    board.mkdir(parents=True, exist_ok=True)
    (board / "status.md").write_text(
        "---\nstate: done\nupdated: 2026-11-30T01:00:00Z\n---\n\n## Mandate\n\nDone.\n",
        encoding="utf-8",
    )


def _records(fleet: Path) -> list[dict]:
    directory = fleet / "run" / "lifecycle"
    found = []
    for path in sorted(directory.glob("*.json")):
        if path.name == "baseline.json":
            continue
        found.append(json.loads(path.read_text(encoding="utf-8")))
    return found


def _stop(server: _Server) -> None:
    server.shutdown()
    server.server_close()


def test_leave_with_no_target_returns_without_a_connection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _install_tmux(monkeypatch)
    assert main(["seat", "join", "lead"]) == 0
    capsys.readouterr()
    _handoff(repo)
    fleet = _fleet(repo)
    _baseline(fleet)
    _status(fleet)
    calls: list[str] = []

    def refuse(url: str, payload: dict) -> tuple[bool, str]:
        calls.append(url)
        raise AssertionError(url)

    monkeypatch.setattr("foil.events._deliver", refuse)
    assert main(["seat", "leave"]) == 0
    assert calls == []
    assert load_registry(repo)["seats"]["lead"]["state"] == "killed"
    records = _records(fleet)
    assert len(records) == 1
    record = records[0]
    assert record["attempted"] is False
    assert record["accepted"] is False
    assert record["payload"]["event_type"] == "fleet-done"
    assert record["payload"]["task_id"] == "goal"
    assert "secret-body" not in json.dumps(record)


def test_a_url_with_userinfo_is_not_a_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _install_tmux(monkeypatch)
    assert main(["seat", "join", "lead"]) == 0
    capsys.readouterr()
    _handoff(repo)
    fleet = _fleet(repo)
    _baseline(fleet)
    _status(fleet)
    _target(fleet, "http://user:secret@127.0.0.1:9/hook")
    calls: list[str] = []
    monkeypatch.setattr(
        "foil.events._deliver", lambda url, payload: calls.append(url) or (True, "")
    )
    assert main(["seat", "leave"]) == 0
    assert calls == []
    assert load_registry(repo)["seats"]["lead"]["state"] == "killed"
    assert _records(fleet)[0]["attempted"] is False


def test_a_refused_leave_opens_no_connection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _install_tmux(monkeypatch)
    assert main(["seat", "join", "lead"]) == 0
    capsys.readouterr()
    fleet = _fleet(repo)
    _target(fleet, "http://127.0.0.1:9/hook")
    calls: list[str] = []
    monkeypatch.setattr(
        "foil.events._deliver", lambda url, payload: calls.append(url) or (True, "")
    )
    assert main(["seat", "leave"]) == 1
    assert capsys.readouterr().err == "foil: write board/handoffs/lead.md first\n"
    assert calls == []
    assert load_registry(repo)["seats"]["lead"]["state"] == "joined"


def test_leave_posts_the_second_record_when_the_first_post_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    _install_tmux(monkeypatch)
    assert main(["seat", "join", "lead"]) == 0
    capsys.readouterr()
    _handoff(repo)
    fleet = _fleet(repo)
    _baseline(fleet)
    _status(fleet)
    results = fleet / "board" / "results"
    results.mkdir(parents=True, exist_ok=True)
    (results / "t10.md").write_text("done\n", encoding="utf-8")
    server, url = _serve([500, 204])
    try:
        _target(fleet, url)
        assert main(["seat", "leave"]) == 0
    finally:
        _stop(server)
    assert load_registry(repo)["seats"]["lead"]["state"] == "killed"
    assert len(server.bodies) == 2
    parsed = [json.loads(body) for body in server.bodies]
    for payload in parsed:
        assert list(payload) == PAYLOAD_KEYS
        assert set(payload) == set(PAYLOAD_KEYS)
    for headers in server.seen:
        assert headers["content-type"] == "application/json"
        assert "authorization" not in headers
    by_id = {record["payload"]["event_id"]: record for record in _records(fleet)}
    assert len(by_id) == 2
    first, second = parsed
    assert by_id[first["event_id"]]["attempted"] is True
    assert by_id[first["event_id"]]["accepted"] is False
    assert by_id[first["event_id"]]["error"] == "status 500"
    assert by_id[second["event_id"]]["attempted"] is True
    assert by_id[second["event_id"]]["accepted"] is True
    assert by_id[second["event_id"]]["error"] == ""
    stored = json.dumps(by_id)
    assert "secret-body" not in stored
    kinds = {record["payload"]["event_type"] for record in by_id.values()}
    assert kinds == {"completion", "fleet-done"}
    listed = [item for item in inbox(repo, "main", "user") if item["kind"] == "lifecycle"]
    assert [item["id"] for item in listed] == [f"lifecycle:{first['event_id']}"]
    assert listed[0]["rank"] == 2
    assert listed[0]["title"]
    assert listed[0]["evidence"] in {"status.md", "status.md#decisions"}


def test_a_second_delivery_uses_the_stored_event_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    fleet = _fleet(repo)
    server, url = _serve([200])
    try:
        _target(fleet, url)
        results = fleet / "board" / "results"
        results.mkdir(parents=True, exist_ok=True)
        started = time.time()
        old = results / "old.md"
        current = results / "t10.md"
        old.write_text("already\n", encoding="utf-8")
        current.write_text("done\n", encoding="utf-8")
        os.utime(old, (started - 10, started - 10))
        os.utime(current, (started + 10, started + 10))
        runner_flush(fleet, "turn", started=started)
        runner_flush(fleet, "turn", started=time.time())
        baseline = json.loads((fleet / "run" / "lifecycle" / "baseline.json").read_text())
        assert baseline["results"] == ["results/old.md"]
    finally:
        _stop(server)
    assert len(server.bodies) == 1
    payload = json.loads(server.bodies[0])
    assert list(payload) == PAYLOAD_KEYS
    binding = "results/t10.md"
    assert payload["event_id"] == event_id(fleet.name, "completion", binding)
    assert payload["event_id"] == hashlib.sha256(
        "\x1f".join((fleet.name, "completion", binding)).encode()
    ).hexdigest()[:32]
    records = _records(fleet)
    assert len(records) == 1
    assert records[0]["payload"]["event_id"] == payload["event_id"]
    assert records[0]["attempted"] is True
    assert records[0]["accepted"] is True
    assert (fleet / "run" / "lifecycle" / f"{payload['event_id']}.json").is_file()


def test_a_posted_payload_has_exactly_the_seven_keys(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    fleet = _fleet(repo)
    server, url = _serve([200])
    try:
        _target(fleet, url)
        _baseline(fleet)
        _status(fleet)
        notice_flush(fleet)
    finally:
        _stop(server)
    assert len(server.bodies) == 1
    payload = json.loads(server.bodies[0])
    assert list(payload) == PAYLOAD_KEYS
    assert list(KEYS) == PAYLOAD_KEYS
    assert payload["event_type"] == "fleet-done"
    assert payload["task_id"] == "goal"
    assert payload["summary"] == "done"
    assert payload["status"] == "status.md"
    assert payload["fleet_id"] == fleet.name
    record = _records(fleet)[0]
    assert set(record) == {"schema", "payload", "accepted", "attempted", "error"}
    assert "secret-body" not in json.dumps(record)
    mode = (fleet / "run" / "lifecycle" / f"{payload['event_id']}.json").stat().st_mode & 0o777
    assert mode == 0o600


def test_ordinary_journal_events_are_not_sent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    fleet = _fleet(repo)
    server, url = _serve([200])
    try:
        _target(fleet, url)
        note(fleet, "turn_end", seat="implementer-1", exit=1)
        note(fleet, "retry", seat="implementer-1", exit=1, wait=30)
        note(fleet, "leave", seat="lead")
        notice_flush(fleet)
        runner_flush(fleet, "between")
        runner_flush(fleet, "turn", started=time.time())
    finally:
        _stop(server)
    assert server.bodies == []
    stored = [item["event"] for item in read_log(fleet)]
    assert "turn_end" in stored
    assert "retry" in stored
    assert "leave" in stored
    names = sorted(path.name for path in (fleet / "run" / "lifecycle").glob("*.json"))
    assert names == ["baseline.json"]
