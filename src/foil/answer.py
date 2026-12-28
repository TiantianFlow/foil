"""Answer one closed question. The mail quotes the question id (section 12)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from foil.board import mail_name, send_mail
from foil.board_ops import split_front_matter
from foil.errors import FoilError, shown
from foil.inbox import _questions, _status, projects
from foil.store import (
    SAFE_ID,
    actor,
    exclusive_lock,
    fleet_dir,
    fleet_ids,
    in_seat,
    remembered_text,
)


def answer_question(root: Path, question_id: str, text: str) -> None:
    """Mail ``lead`` as ``user``. The first line is ``question: ID``."""

    if os.environ.get("FOIL_MASTER") == "1" and not in_seat():
        raise FoilError("foil: the master does not answer")
    if actor(root) != "user":
        raise FoilError("foil: answer is from user")
    if not SAFE_ID.fullmatch(question_id):
        raise FoilError(f"foil: unknown question '{shown(question_id)}'")
    body = text.strip()
    if not body:
        raise FoilError("foil: answer text is empty")
    questions = _open(root)
    match = next((item for item in questions if item["id"] == question_id), None)
    if match is None:
        raise FoilError(f"foil: unknown question '{shown(question_id)}'")
    if match["from"] == "master":
        raise FoilError("foil: that question is for the master")
    board = fleet_dir(root) / "board"
    with exclusive_lock(fleet_dir(root) / "run" / "answer.lock"):
        # The first mail is the answer. A later one, from the desk or the app, writes nothing.
        _readable_quotes(board)
        since, recorded = _asked(board, question_id, match["title"])
        found = quoted_answer(
            board, question_id, since, match["title"], recorded=recorded
        )
        if found is not None:
            return
        ask = " ".join(str(match["title"]).split())
        send_mail(root, "lead", f"question: {question_id}\nask: {ask}\n\n{body}\n")


def _asked(board: Path, question_id: str, ask: str) -> tuple[str | None, bool]:
    from foil.statuslog import asked_since, question_recorded

    fleet = board.parent
    recorded = question_recorded(fleet, question_id, ask)
    return asked_since(fleet, question_id, ask), recorded


def _open(root: Path) -> list[dict[str, Any]]:
    board = fleet_dir(root) / "board"
    fields, _body, raw = _status(board)
    parsed = _questions(fields, raw)
    return parsed or []


def _readable_quotes(board: Path) -> None:
    """Refuse to decide from a mailbox this process cannot trust.

    A symlink is not followed. A user mail file that cannot be read might
    already be the answer, so the command writes nothing and names the failure.
    """

    mail_dir = board / "mail"
    if mail_dir.is_symlink():
        raise FoilError("foil: refusing symlink")
    directory = mail_dir / "lead"
    if directory.is_symlink():
        raise FoilError("foil: refusing symlink")
    if not directory.is_dir():
        return
    mail_root = mail_dir.resolve()
    if not directory.resolve().is_relative_to(mail_root):
        raise FoilError("foil: refusing symlink")
    for path in directory.glob("*.md"):
        named = mail_name(path.name)
        if named is None or named[1] != "user":
            continue
        if path.is_symlink() or not path.resolve().is_relative_to(mail_root):
            raise FoilError("foil: refusing symlink")
        if not path.is_file():
            continue
        try:
            path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise FoilError("foil: mail cannot be read") from exc


def quoted_answer(
    board: Path,
    question_id: str,
    since: str | None = None,
    ask: str | None = None,
    *,
    recorded: bool = True,
) -> str | None:
    """The first mail from ``user`` whose first line quotes ``question_id``.

    None means no such mail. An empty string is a quote with no further text.
    A later mail for the same id is not the answer. ``since``, when given, skips
    mail older than that stamp. Mail that names ``ask:`` answers only that ask.
    While the log has not recorded this id and ask, mail with no ask line does
    not close the question.
    """

    found = _first_quote(board, question_id, since, ask, recorded)
    return None if found is None else found[1]


def quoted_stamp(
    board: Path,
    question_id: str,
    since: str | None = None,
    ask: str | None = None,
    *,
    recorded: bool = True,
) -> str:
    found = _first_quote(board, question_id, since, ask, recorded)
    return "" if found is None else found[0]


def _first_quote(
    board: Path,
    question_id: str,
    since: str | None,
    ask: str | None,
    recorded: bool,
) -> tuple[str, str] | None:
    mail_dir = board / "mail"
    directory = mail_dir / "lead"
    if (
        mail_dir.is_symlink()
        or directory.is_symlink()
        or not directory.is_dir()
        or not directory.resolve().is_relative_to(mail_dir.resolve())
    ):
        return None
    mail_root = mail_dir.resolve()
    first_name = ""
    first: tuple[str, str] | None = None
    prefix = f"question: {question_id}"
    wanted = None if ask is None else " ".join(str(ask).split())
    for path in directory.glob("*.md"):
        named = mail_name(path.name)
        if named is None or named[1] != "user" or path.is_symlink() or not path.is_file():
            continue
        if since and named[0] < since:
            continue
        if not path.resolve().is_relative_to(mail_root):
            continue
        try:
            text = remembered_text(path)
        except (OSError, UnicodeDecodeError):
            continue
        fields, mail_body = split_front_matter(text)
        if fields is None or fields.get("contract") != "mail/v1":
            continue
        parsed = _quote_body(mail_body, prefix, wanted, recorded)
        if parsed is None:
            continue
        if first_name and path.name >= first_name:
            continue
        first_name = path.name
        first = (named[0], parsed)
    return first


def _quote_body(
    mail_body: str, prefix: str, ask: str | None, recorded: bool
) -> str | None:
    content = mail_body.splitlines()
    filled = [line for line in content if line.strip()]
    if not filled or filled[0] != prefix:
        return None
    index = content.index(prefix) + 1
    while index < len(content) and not content[index].strip():
        index += 1
    named_ask = None
    if index < len(content) and content[index].startswith("ask: "):
        named_ask = " ".join(content[index][5:].split())
        index += 1
        if index < len(content) and content[index] == "":
            index += 1
    if named_ask is not None and ask is not None and named_ask != ask:
        return None
    if not recorded and named_ask != ask:
        return None
    return "\n".join(content[index:]).strip()


def question_cards() -> list[dict[str, Any]]:
    """Open questions for the human, and whether mail from ``user`` already quotes them."""

    found = []
    for key, root in projects():
        for fleet in fleet_ids(root):
            board = fleet_dir(root, fleet) / "board"
            fields, _body, raw = _status(board)
            parsed = _questions(fields, raw)
            if not parsed:
                continue
            for question in parsed:
                if question["from"] == "master":
                    continue
                since, recorded = _asked(board, question["id"], question["title"])
                answer = quoted_answer(
                    board,
                    question["id"],
                    since,
                    question["title"],
                    recorded=recorded,
                )
                found.append(
                    {
                        "project": key,
                        "fleet": fleet,
                        "id": question["id"],
                        "ask": question["title"],
                        "options": question["options"],
                        "recommended": question["recommended"],
                        "why": question["why"],
                        "evidence": question["evidence"],
                        "state": "answered" if answer is not None else "open",
                        "answer": answer or "",
                    }
                )
    return found
