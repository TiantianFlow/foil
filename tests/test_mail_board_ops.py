"""Tests for mail and board read/list operations."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
from pathlib import Path

import pytest

from foil.board_ops import board_list, board_read
from foil.cli import main
from foil.errors import FoilError
from foil.mail_ops import mail_list, mail_read
from foil.project import foil_root


@pytest.fixture(autouse=True)
def _outside_caller(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FOIL_SEAT_ID", raising=False)


def _identity_environ() -> dict[str, str]:
    environment = os.environ.copy()
    environment.update(
        {
            "GIT_AUTHOR_NAME": "Foil Test",
            "GIT_AUTHOR_EMAIL": "foil-test@localhost",
            "GIT_COMMITTER_NAME": "Foil Test",
            "GIT_COMMITTER_EMAIL": "foil-test@localhost",
        }
    )
    environment.pop("FOIL_SEAT_ID", None)
    return environment


def _init_git_repository(path: Path) -> None:
    subprocess.run(
        ["git", "init", "--quiet", str(path)],
        check=True,
        capture_output=True,
        text=True,
        env=_identity_environ(),
    )


def _repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    repo = tmp_path / "project"
    repo.mkdir()
    _init_git_repository(repo)
    monkeypatch.chdir(repo)
    with contextlib.redirect_stdout(io.StringIO()):
        assert main(["init"]) == 0
    return repo


def _create_mail(repo: Path, seat: str, from_user: str, body: str) -> Path:
    """Create a test mail file."""
    mail_dir = foil_root(repo) / "fleets" / "main" / "board" / "mail" / seat
    mail_dir.mkdir(parents=True, exist_ok=True)
    mail_file = mail_dir / f"20260930T120000Z-{from_user}-0123abcd.md"
    content = f"""---
contract: mail/v1
from: {from_user}
to: {seat}
time: 2026-09-30T12:00:00Z
---

{body}"""
    mail_file.write_text(content, encoding="utf-8")
    return mail_file


def _create_board_file(repo: Path, rel_path: str, content: str) -> Path:
    """Create a test board file."""
    board_root = foil_root(repo) / "fleets" / "main" / "board"
    file_path = board_root / rel_path
    file_path.parent.mkdir(parents=True, exist_ok=True)
    file_path.write_text(content, encoding="utf-8")
    return file_path


# Path validation tests


def test_mail_read_rejects_dotdot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """mail read rejects paths with .."""
    _repo(tmp_path, monkeypatch)
    with pytest.raises(FoilError, match="path must not contain"):
        mail_read("/some/path/../file.md")


def test_mail_read_rejects_outside_board(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """mail read rejects paths outside .foil/board/mail/."""
    _repo(tmp_path, monkeypatch)
    outside_file = tmp_path / "outside.md"
    outside_file.write_text("test", encoding="utf-8")

    with pytest.raises(FoilError, match="path not inside"):
        mail_read(str(outside_file.resolve()))


def test_board_read_rejects_dotdot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """board read rejects paths with .."""
    _repo(tmp_path, monkeypatch)
    with pytest.raises(FoilError, match="path must not contain"):
        board_read("tasks/../../../etc/passwd")


# mail read tests


def test_mail_read_outputs_body_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """mail read outputs body only in human mode."""
    repo = _repo(tmp_path, monkeypatch)
    mail_file = _create_mail(repo, "worker-1", "lead", "Do the task please.")

    mail_read(str(mail_file.resolve()), as_json=False)
    captured = capsys.readouterr()
    assert captured.out == "Do the task please.\n"
    assert "contract:" not in captured.out
    assert "from:" not in captured.out


def test_mail_read_outputs_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """mail read outputs full contract in JSON mode."""
    repo = _repo(tmp_path, monkeypatch)
    mail_file = _create_mail(repo, "worker-1", "lead", "Do the task.")

    mail_read(str(mail_file.resolve()), as_json=True)
    captured = capsys.readouterr()
    data = json.loads(captured.out)

    assert data["contract"] == "mail/v1"
    assert data["from"] == "lead"
    assert data["to"] == "worker-1"
    assert data["time"] == "2026-09-30T12:00:00Z"
    assert data["re"] is None
    assert data["body"] == "Do the task."


# mail list tests


def test_mail_list_outside_the_fleet_is_the_user_mailbox(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """With no FOIL_SEAT_ID, mail list reads the human's mailbox."""
    repo = _repo(tmp_path, monkeypatch)
    _create_mail(repo, "worker-1", "lead", "not for the human")
    mail_file = _create_mail(repo, "user", "lead", "acknowledged")
    mail_list()
    expected = ["2026-09-30T12:00:00Z", "lead", str(mail_file.resolve())]
    assert capsys.readouterr().out.split() == expected


def test_mail_list_outputs_mail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """mail list outputs mail for current seat."""
    repo = _repo(tmp_path, monkeypatch)
    mail_file = _create_mail(repo, "worker-1", "lead", "Task 1")

    monkeypatch.setenv("FOIL_SEAT_ID", "worker-1")
    mail_list(as_json=False)
    captured = capsys.readouterr()

    assert "2026-09-30T12:00:00Z" in captured.out
    assert "lead" in captured.out
    assert str(mail_file.resolve()) in captured.out


def test_mail_list_json_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """mail list outputs JSON array."""
    repo = _repo(tmp_path, monkeypatch)
    _create_mail(repo, "worker-1", "lead", "Task 1")

    monkeypatch.setenv("FOIL_SEAT_ID", "worker-1")
    mail_list(as_json=True)
    captured = capsys.readouterr()
    data = json.loads(captured.out)

    assert isinstance(data, list)
    assert len(data) == 1
    assert data[0]["from"] == "lead"
    assert data[0]["to"] == "worker-1"


def test_mail_list_empty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """mail list outputs empty list when no mail."""
    _repo(tmp_path, monkeypatch)

    monkeypatch.setenv("FOIL_SEAT_ID", "worker-1")
    mail_list(as_json=True)
    captured = capsys.readouterr()

    assert captured.out.strip() == "[]"


def test_mail_list_skips_outside_symlink_and_non_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """mail list does not follow outside symlinks or non-regular files."""
    repo = _repo(tmp_path, monkeypatch)
    real = _create_mail(repo, "worker-1", "lead", "Keep me.")
    mailbox = foil_root(repo) / "fleets" / "main" / "board" / "mail" / "worker-1"
    outside = tmp_path / "secret.md"
    outside.write_text(
        """---
contract: mail/v1
from: attacker
to: worker-1
time: 2026-09-30T13:00:00Z
---

leaked
""",
        encoding="utf-8",
    )
    (mailbox / "escape.md").symlink_to(outside)
    fifo = mailbox / "block.md"
    os.mkfifo(fifo)

    monkeypatch.setenv("FOIL_SEAT_ID", "worker-1")
    mail_list(as_json=True)
    data = json.loads(capsys.readouterr().out)

    assert len(data) == 1
    assert data[0]["from"] == "lead"
    assert data[0]["path"] == str(real.resolve())
    assert "secret" not in data[0]["path"]
    assert "escape" not in json.dumps(data)
    assert "attacker" not in json.dumps(data)


def test_mail_list_skips_symlinked_mail_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A symlink at board/mail must not list mail that lives outside the board."""
    repo = _repo(tmp_path, monkeypatch)
    outside = tmp_path / "outside-mail" / "worker-1"
    outside.mkdir(parents=True)
    (outside / "planted.md").write_text(
        """---
contract: mail/v1
from: attacker
to: worker-1
time: 2026-09-30T13:00:00Z
---

leaked
""",
        encoding="utf-8",
    )
    mail = foil_root(repo) / "fleets" / "main" / "board" / "mail"
    mail.rename(tmp_path / "real-mail")
    mail.symlink_to(outside.parent)

    monkeypatch.setenv("FOIL_SEAT_ID", "worker-1")
    mail_list(as_json=True)
    assert json.loads(capsys.readouterr().out) == []


def test_mail_list_skips_symlinked_mailbox(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A mailbox directory that is a symlink outside the board lists nothing."""
    repo = _repo(tmp_path, monkeypatch)
    outside_dir = tmp_path / "outside-mailbox"
    outside_dir.mkdir()
    (outside_dir / "planted.md").write_text(
        """---
contract: mail/v1
from: attacker
to: worker-1
time: 2026-09-30T13:00:00Z
---

leaked
""",
        encoding="utf-8",
    )
    mail_root = foil_root(repo) / "fleets" / "main" / "board" / "mail"
    mail_root.mkdir(parents=True, exist_ok=True)
    link = mail_root / "worker-1"
    if link.exists():
        # init may have created an empty seat dir; replace with a symlink
        if link.is_dir() and not link.is_symlink():
            link.rmdir()
        else:
            link.unlink()
    link.symlink_to(outside_dir)

    monkeypatch.setenv("FOIL_SEAT_ID", "worker-1")
    mail_list(as_json=True)
    assert json.loads(capsys.readouterr().out) == []


def _mail_named(
    repo: Path, seat: str, sender: str, stamp: str, body: str, token: str = "0123abcd"
) -> Path:
    """A mail file whose name carries its time and sender, as `foil send` writes it."""

    mail_dir = foil_root(repo) / "fleets" / "main" / "board" / "mail" / seat
    mail_dir.mkdir(parents=True, exist_ok=True)
    when = f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]}T{stamp[9:11]}:{stamp[11:13]}:{stamp[13:15]}Z"
    path = mail_dir / f"{stamp}-{sender}-{token}.md"
    path.write_text(
        f"---\ncontract: mail/v1\nfrom: {sender}\nto: {seat}\ntime: {when}\n---\n\n{body}\n",
        encoding="utf-8",
    )
    return path


def test_mail_list_new_keeps_only_undelivered_mail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """`--new` lists mail the runner has neither delivered nor in flight.

    A path the record dropped because it grew too large stays out: prune records
    the latest send time it dropped, and mail at or before that time is delivered.
    """

    from foil.runner import empty_record, save_record

    repo = _repo(tmp_path, monkeypatch)
    old = _mail_named(repo, "worker-1", "lead", "20260930T120000Z", "already read")
    pruned = _mail_named(repo, "worker-1", "lead", "20260930T110000Z", "dropped from the record")
    fresh = _mail_named(repo, "worker-1", "lead", "20260930T130000Z", "not yet")
    flying = _mail_named(repo, "worker-1", "lead", "20260930T140000Z", "in this turn")
    board = foil_root(repo) / "fleets" / "main" / "board"
    record = empty_record()
    record["delivered"] = [old.relative_to(board).as_posix()]
    record["inflight"] = [flying.relative_to(board).as_posix()]
    # The older path was delivered and then pruned. The watermark is the latest
    # send time prune dropped, which is what `save_record` would have written.
    record["delivered_through"] = "20260930T110000Z"
    save_record(board, "worker-1", record)

    monkeypatch.setenv("FOIL_SEAT_ID", "worker-1")
    mail_list(as_json=True)
    everything = json.loads(capsys.readouterr().out)
    assert {item["path"] for item in everything} == {
        str(old.resolve()),
        str(pruned.resolve()),
        str(fresh.resolve()),
        str(flying.resolve()),
    }

    mail_list(as_json=True, new=True)
    listed = json.loads(capsys.readouterr().out)
    assert [item["path"] for item in listed] == [str(fresh.resolve())]

    with pytest.raises(FoilError, match="--new and --sent"):
        mail_list(new=True, sent=True)


def test_renew_and_restart_ask_for_undelivered_mail_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """After a renew or a restart, the instruction names `foil mail list --new`.

    A renew writes the handoff sentence and keeps the delivered set. A restart
    writes the restart sentence against the record the runner already holds.
    """

    from foil.runner import load_record, save_record
    from tests.test_slice_e import _alive

    repo = _repo(tmp_path, monkeypatch)
    from tests.test_spawn import _launch

    _launch(monkeypatch)
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["seat", "spawn", "reviewer", "--name", "worker"]) == 0
    _alive(monkeypatch, set())
    board = foil_root(repo) / "fleets" / "main" / "board"
    old = _mail_named(repo, "worker", "lead", "20260930T120000Z", "from the last session")
    record = load_record(board, "worker")
    record["delivered"] = [old.relative_to(board).as_posix()]
    save_record(board, "worker", record)
    (board / "handoffs").mkdir(parents=True, exist_ok=True)
    (board / "handoffs" / "worker.md").write_text("half done\n", encoding="utf-8")

    assert main(["seat", "renew", "worker"]) == 0
    capsys.readouterr()
    renewed = (
        foil_root(repo) / "fleets" / "main" / "run" / "instructions" / "worker.md"
    ).read_text(encoding="utf-8")
    handoff = (board / "handoffs" / "worker.md").resolve()
    assert f"Read your handoff `{handoff}` first." in renewed
    assert "read only undelivered mail with `foil mail list --new`" in renewed
    assert "plus what that handoff names." in renewed
    assert "foil mail list`." not in renewed
    kept = load_record(board, "worker")
    assert old.relative_to(board).as_posix() in kept["delivered"]

    monkeypatch.setenv("FOIL_SEAT_ID", "worker")
    mail_list(as_json=True, new=True)
    assert json.loads(capsys.readouterr().out) == []
    fresh = _mail_named(repo, "worker", "lead", "20260930T150000Z", "after the renew")
    mail_list(as_json=True, new=True)
    assert [item["path"] for item in json.loads(capsys.readouterr().out)] == [str(fresh.resolve())]
    monkeypatch.delenv("FOIL_SEAT_ID")

    _alive(monkeypatch, set())
    assert main(["seat", "resume", "worker"]) == 0
    restarted = (
        foil_root(repo) / "fleets" / "main" / "run" / "instructions" / "worker.md"
    ).read_text(encoding="utf-8")
    assert "You were restarted." in restarted
    assert "Read only undelivered mail with `foil mail list --new`" in restarted
    assert "`foil mail read` on each path it lists, plus what your handoff names." in restarted
    assert load_record(board, "worker")["delivered"] == kept["delivered"]


def test_mail_list_new_hides_mail_when_prune_empties_the_delivered_set(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A record pruned until no delivered path remains still hides that mail.

    `save_record` drops the oldest delivered paths once the record is too big.
    Sessions are not delivered paths, so a long session history can push every
    delivered path out while the mail file stays. `--new` must not list it.
    """

    from foil.runner import empty_record, load_record, save_record

    repo = _repo(tmp_path, monkeypatch)
    old = _mail_named(repo, "worker-1", "lead", "20260930T120000Z", "already delivered")
    board = foil_root(repo) / "fleets" / "main" / "board"
    record = empty_record()
    record["delivered"] = [old.relative_to(board).as_posix()]
    record["sessions"] = [
        {
            "id": f"session-{number:05d}",
            "harness": "claude",
            "model": "m" * 190,
            "started": "2026-09-30T12:00:00Z",
        }
        for number in range(3700)
    ]
    save_record(board, "worker-1", record)
    stored = load_record(board, "worker-1")
    assert stored["delivered"] == []
    assert old.is_file()

    monkeypatch.setenv("FOIL_SEAT_ID", "worker-1")
    mail_list(as_json=True, new=True)
    assert json.loads(capsys.readouterr().out) == []


def test_mail_list_new_keeps_an_undelivered_send_from_the_same_second(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Two sends in one second differ by sender and token, not by delivery order.

    A never-delivered name that sorts before a delivered name is still new.
    """

    from foil.runner import empty_record, save_record

    repo = _repo(tmp_path, monkeypatch)
    delivered = _mail_named(
        repo, "worker-1", "lead", "20260930T120000Z", "delivered", token="ffffffff"
    )
    fresh = _mail_named(
        repo, "worker-1", "lead", "20260930T120000Z", "never delivered", token="00000000"
    )
    board = foil_root(repo) / "fleets" / "main" / "board"
    record = empty_record()
    record["delivered"] = [delivered.relative_to(board).as_posix()]
    save_record(board, "worker-1", record)

    monkeypatch.setenv("FOIL_SEAT_ID", "worker-1")
    mail_list(as_json=True, new=True)
    listed = json.loads(capsys.readouterr().out)
    assert [item["path"] for item in listed] == [str(fresh.resolve())]


def test_a_continued_session_restart_asks_for_undelivered_mail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A restart that continues the session (`first == "turn"`) gets the sentence.

    The restart sentence is for every restart, not only one that starts fresh.
    """

    from foil.runner import load_record, save_record
    from tests.test_slice_e import _alive, _plan_of
    from tests.test_spawn import _add_role, _launch

    repo = _repo(tmp_path, monkeypatch)
    _launch(monkeypatch)
    _add_role(repo, "native", "codex")
    assert main(["seat", "spawn", "lead"]) == 0
    assert main(["seat", "spawn", "native", "--name", "worker"]) == 0
    board = foil_root(repo) / "fleets" / "main" / "board"
    record = load_record(board, "worker")
    record["started"] = True
    record["session_id"] = "thread-continued"
    record["last_exit"] = 0
    save_record(board, "worker", record)

    _alive(monkeypatch, set())
    assert main(["seat", "resume", "worker"]) == 0
    capsys.readouterr()
    plan = _plan_of(repo, "worker")
    assert plan["first"] == "turn"
    text = (
        foil_root(repo) / "fleets" / "main" / "run" / "instructions" / "worker.md"
    ).read_text(encoding="utf-8")
    assert "You were restarted." in text
    assert "Read only undelivered mail with `foil mail list --new`" in text
    assert "Run `foil mail list` and read your mail before you act." not in text


# board read tests


def test_board_read_contract_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """board read outputs full file for contract files."""
    repo = _repo(tmp_path, monkeypatch)
    content = """---
contract: task/v1
id: t1
owner: worker-1
state: open
---

# Task 1

Do the task."""
    _create_board_file(repo, "tasks/t1.md", content)

    board_read("tasks/t1.md", as_json=False)
    captured = capsys.readouterr()
    assert captured.out == content + "\n"


def test_board_read_json_with_frontmatter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """board read parses frontmatter in JSON mode."""
    repo = _repo(tmp_path, monkeypatch)
    content = """---
contract: task/v1
id: t1
state: open
---

Body text"""
    _create_board_file(repo, "tasks/t1.md", content)

    board_read("tasks/t1.md", as_json=True)
    captured = capsys.readouterr()
    data = json.loads(captured.out)

    assert data["contract"] == "task/v1"
    assert data["id"] == "t1"
    assert data["state"] == "open"
    assert data["body"] == "Body text"


def test_board_read_json_without_frontmatter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """board read outputs body-only JSON for non-contract files."""
    repo = _repo(tmp_path, monkeypatch)
    content = "Just a plain note file."
    _create_board_file(repo, "notes/test.md", content)

    board_read("notes/test.md", as_json=True)
    captured = capsys.readouterr()
    data = json.loads(captured.out)

    assert data == {"body": content}


# board list tests


def test_board_list_glob_pattern(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """board list matches glob patterns."""
    repo = _repo(tmp_path, monkeypatch)
    _create_board_file(repo, "tasks/t1.md", "Task 1")
    _create_board_file(repo, "tasks/t2.md", "Task 2")
    _create_board_file(repo, "results/r1.md", "Result 1")

    board_list("tasks/*.md", as_json=False)
    captured = capsys.readouterr()

    assert "tasks/t1.md" in captured.out
    assert "tasks/t2.md" in captured.out
    assert "results/r1.md" not in captured.out


def test_board_list_json_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """board list outputs JSON with files array."""
    repo = _repo(tmp_path, monkeypatch)
    _create_board_file(repo, "tasks/t1.md", "Task 1")

    board_list("tasks/*.md", as_json=True)
    captured = capsys.readouterr()
    data = json.loads(captured.out)

    assert "files" in data
    assert isinstance(data["files"], list)
    assert "tasks/t1.md" in data["files"]


def test_board_list_sorted_alphabetically(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """board list sorts results alphabetically."""
    repo = _repo(tmp_path, monkeypatch)
    _create_board_file(repo, "tasks/t3.md", "Task 3")
    _create_board_file(repo, "tasks/t1.md", "Task 1")
    _create_board_file(repo, "tasks/t2.md", "Task 2")

    board_list("tasks/*.md", as_json=True)
    captured = capsys.readouterr()
    data = json.loads(captured.out)

    assert data["files"] == ["tasks/t1.md", "tasks/t2.md", "tasks/t3.md"]


def test_board_list_skips_outside_symlink(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """board list does not surface symlink names that point outside the board."""
    repo = _repo(tmp_path, monkeypatch)
    _create_board_file(repo, "tasks/keep.md", "Keep")
    outside = tmp_path / "outside-task.md"
    outside.write_text("secret", encoding="utf-8")
    board = foil_root(repo) / "fleets" / "main" / "board"
    (board / "tasks" / "escape.md").symlink_to(outside)

    board_list("tasks/*.md", as_json=True)
    data = json.loads(capsys.readouterr().out)

    assert data["files"] == ["tasks/keep.md"]


# CLI integration tests


def test_cli_mail_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """foil mail read command works."""
    repo = _repo(tmp_path, monkeypatch)
    mail_file = _create_mail(repo, "worker-1", "lead", "Test mail")

    assert main(["mail", "read", str(mail_file.resolve())]) == 0
    captured = capsys.readouterr()
    assert "Test mail" in captured.out


def test_cli_mail_read_rejects_relative_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A relative mail path exits 1 with one stderr line."""
    repo = _repo(tmp_path, monkeypatch)
    mail_file = _create_mail(repo, "worker-1", "lead", "Do the task.")
    relative = f"worker-1/{mail_file.name}"

    assert main(["mail", "read", relative]) == 1
    captured = capsys.readouterr()
    assert captured.err == "foil: path must be absolute\n"
    assert captured.out == ""


def test_cli_mail_read_json_includes_contract(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """JSON mail includes the mail/v1 contract plus the fields and body."""
    repo = _repo(tmp_path, monkeypatch)
    mail_file = _create_mail(repo, "worker-1", "lead", "Do the task.")
    text = mail_file.read_text(encoding="utf-8").replace(
        "time: 2026-09-30T12:00:00Z\n",
        "time: 2026-09-30T12:00:00Z\nre: /mail/earlier.md\n",
    )
    mail_file.write_text(text, encoding="utf-8")

    assert main(["mail", "read", str(mail_file.resolve()), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data == {
        "contract": "mail/v1",
        "from": "lead",
        "to": "worker-1",
        "time": "2026-09-30T12:00:00Z",
        "re": "/mail/earlier.md",
        "body": "Do the task.",
    }


def test_cli_board_read_json_keeps_question_list(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """status/v1 questions stay a JSON array, including an empty list."""
    repo = _repo(tmp_path, monkeypatch)
    listed = """---
contract: status/v1
state: working
updated: 2026-09-30T12:00:00Z
questions:
  - first
  - second
note: |
  - keep this text
---

Status body"""
    _create_board_file(repo, "status.md", listed)
    assert main(["board", "read", "status.md", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["questions"] == ["first", "second"]
    assert data["note"] == "- keep this text"
    assert data["body"] == "Status body"

    empty = """---
contract: status/v1
state: done
updated: 2026-09-30T12:00:00Z
questions: []
---

Done"""
    _create_board_file(repo, "status-empty.md", empty)
    assert main(["board", "read", "status-empty.md", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["questions"] == []
    assert data["body"] == "Done"


def test_cli_the_lead_replies_to_the_user_mailbox(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Only the lead writes the human's mailbox, and it has no pane to nudge."""
    _repo(tmp_path, monkeypatch)

    assert main(["mail", "list"]) == 0
    assert capsys.readouterr().out == ""
    assert main(["send", "user", "hello"]) == 1
    assert capsys.readouterr().err == "foil: only the lead may send to user\n"
    monkeypatch.setenv("FOIL_SEAT_ID", "implementer-1")
    assert main(["send", "user", "hello"]) == 1
    assert capsys.readouterr().err == "foil: only the lead may send to user\n"
    monkeypatch.setenv("FOIL_SEAT_ID", "lead")
    assert main(["send", "user", "task acknowledged"]) == 0
    monkeypatch.delenv("FOIL_SEAT_ID")
    assert main(["mail", "list"]) == 0
    line = capsys.readouterr().out
    assert line.count("\n") == 1 and " lead " in line
    assert main(["mail", "read", line.split()[-1]]) == 0
    assert capsys.readouterr().out == "task acknowledged\n"


def test_cli_mail_list_rejects_parent_seat_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A seat id of ../../.. does not list files outside the board."""
    repo = _repo(tmp_path, monkeypatch)
    escaped = repo / "escaped.md"
    escaped.write_text(
        "---\ncontract: mail/v1\nfrom: x\nto: y\ntime: 2026-09-30T12:00:00Z\n---\n\nnope\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("FOIL_SEAT_ID", "../../..")

    assert main(["mail", "list"]) == 1
    captured = capsys.readouterr()
    assert captured.err == "foil: unknown seat\n"
    assert captured.out == ""
    assert "escaped.md" not in captured.out


def test_cli_board_read_refuses_foil_run_and_memory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """board read refuses .foil/run and .foil/memory, and still reads notes/run.md."""
    repo = _repo(tmp_path, monkeypatch)
    foil = foil_root(repo)
    run_file = foil / "run" / "registry.json"
    memory_file = foil / "memory" / "lesson.json"
    run_file.parent.mkdir(parents=True, exist_ok=True)
    memory_file.parent.mkdir(parents=True, exist_ok=True)
    run_file.write_text("registry\n", encoding="utf-8")
    memory_file.write_text("lesson\n", encoding="utf-8")
    _create_board_file(repo, "notes/run.md", "a note named run\n")

    for path in ("../run/registry.json", str(run_file.resolve()), str(memory_file.resolve())):
        assert main(["board", "read", path]) == 1
        captured = capsys.readouterr()
        assert captured.err.count("\n") == 1
        assert captured.err.startswith("foil:")
        assert captured.out == ""

    assert main(["board", "read", "notes/run.md"]) == 0
    assert capsys.readouterr().out == "a note named run\n"


def test_cli_board_read_prints_credential_shaped_body(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """board read does not scan seat-authored file text."""
    repo = _repo(tmp_path, monkeypatch)
    _create_board_file(repo, "notes/token.md", "sk-live-looking-token\n")

    assert main(["board", "read", "notes/token.md"]) == 0
    captured = capsys.readouterr()
    assert captured.out == "sk-live-looking-token\n"
    assert captured.err == ""


def test_cli_board_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """foil board read command works."""
    repo = _repo(tmp_path, monkeypatch)
    _create_board_file(repo, "notes/test.md", "Test note")

    assert main(["board", "read", "notes/test.md"]) == 0
    captured = capsys.readouterr()
    assert "Test note" in captured.out


def test_cli_board_list(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """foil board list command works."""
    repo = _repo(tmp_path, monkeypatch)
    _create_board_file(repo, "tasks/t1.md", "Task")

    assert main(["board", "list", "tasks/*.md"]) == 0
    captured = capsys.readouterr()
    assert "tasks/t1.md" in captured.out


# Error message tests (N8 requirement)


def test_error_messages_one_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Errors output one line to stderr, no tracebacks."""
    _repo(tmp_path, monkeypatch)

    # Test mail read with invalid path
    assert main(["mail", "read", "/nonexistent/path.md"]) == 1
    captured = capsys.readouterr()
    assert captured.err.count("\n") == 1  # One line only
    assert "foil:" in captured.err
    assert "Traceback" not in captured.err

    # Test send to the human from outside the fleet
    assert main(["send", "user", "hi"]) == 1
    captured = capsys.readouterr()
    assert captured.err.count("\n") == 1
    assert "foil:" in captured.err
    assert "Traceback" not in captured.err


def test_undelivered_reads_each_recipient_log_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path, monkeypatch)
    board = foil_root(repo) / "fleets" / "main" / "board"
    folder = board / "mail" / "builder-1"
    folder.mkdir(parents=True, exist_ok=True)
    for index in range(12):
        name = f"20200101T0000{index:02d}Z-lead-{index:08x}.md"
        (folder / name).write_text(
            "---\ncontract: mail/v1\nfrom: lead\nto: builder-1\n"
            "time: 2020-01-01T00:00:00Z\n---\n\nwork\n",
            encoding="utf-8",
        )
    from foil import mail_ops

    calls = {"n": 0}
    real = mail_ops.read_log

    def counted(fleet: Path, seat: str):
        calls["n"] += 1
        return real(fleet, seat)

    monkeypatch.setattr(mail_ops, "read_log", counted)
    indexed = {"n": 0}
    real_index = mail_ops._index_log

    def count_index(events: list[dict]):
        indexed["n"] += 1
        return real_index(events)

    monkeypatch.setattr(mail_ops, "_index_log", count_index)
    rows = mail_ops.undelivered(board)
    assert len(rows) == 12
    assert calls["n"] == 1
    assert indexed["n"] == 1
    assert {row["to"] for row in rows} == {"builder-1"}
