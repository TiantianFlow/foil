"""Answer one closed question. The mail quotes the question id (section 12)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from foil.board import mail_name, send_mail
from foil.errors import FoilError, shown
from foil.flow import quoted_answer
from foil.inbox import _questions, _status, projects
from foil.store import SAFE_ID, actor, exclusive_lock, fleet_dir, fleet_ids, in_seat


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
        if quoted_answer(board, question_id) is not None:
            return
        send_mail(root, "lead", f"question: {question_id}\n\n{body}\n")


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
                answer = quoted_answer(board, question["id"])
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
