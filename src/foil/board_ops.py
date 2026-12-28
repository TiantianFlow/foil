"""Board reads: one file or a glob, plus the front matter helper mail shares."""

from __future__ import annotations

import json
from pathlib import Path

from foil.errors import FoilError
from foil.project import discover_project, is_initialized, refuse_legacy_layout
from foil.store import (
    actor,
    cached_text,
    fleet_dir,
    reading_files,
    remembered_bytes,
    text_from_bytes,
)


def board_root() -> Path:
    try:
        toplevel = discover_project()
    except FoilError as exc:
        raise FoilError("foil: not in a foil project") from exc
    refuse_legacy_layout(toplevel)
    if not is_initialized(toplevel):
        raise FoilError("foil: not in a foil project")
    return (fleet_dir(toplevel) / "board").resolve()


def _flow_list(value: str) -> list[str] | None:
    if len(value) < 2 or value[0] != "[" or value[-1] != "]":
        return None
    inner = value[1:-1].strip()
    if not inner:
        return []
    return [part.strip().strip("\"'") for part in inner.split(",")]


def split_front_matter(text: str) -> tuple[dict[str, str | list[str]] | None, str]:
    lines = text.split("\n")
    if not lines or lines[0] != "---" or "---" not in lines[1:]:
        return None, text
    end = lines.index("---", 1)
    fields: dict[str, str | list[str]] = {}
    key: str | None = None
    listing = False
    block = False
    for line in lines[1:end]:
        if key is not None and (line[:1] in " \t" or line == ""):
            stripped = line.strip()
            if listing:
                items = fields[key]
                if stripped.startswith("-") and isinstance(items, list):
                    items.append(stripped[1:].strip())
                continue
            if not block and fields[key] == "" and stripped.startswith("-"):
                listing = True
                fields[key] = [stripped[1:].strip()]
                continue
            fields[key] = f"{fields[key]}\n{stripped}".strip()
            continue
        if ":" not in line:
            continue
        name, _, raw = line.partition(":")
        key = name.strip()
        value = raw.strip()
        block = value in ("|", ">")
        flow = None if block else _flow_list(value)
        listing = flow is not None
        if flow is not None:
            fields[key] = flow
        else:
            fields[key] = "" if block else value
    body = "\n".join(lines[end + 1 :])
    return fields, body[1:] if body.startswith("\n") else body


FRONT_SCAN = 8 * 1024


def front_fields(path: Path) -> dict[str, str | list[str]] | None:
    """Front matter from the first FRONT_SCAN bytes of ``path``, or None when it does not close."""

    if reading_files():
        try:
            head = remembered_bytes(path)[:FRONT_SCAN]
            text = text_from_bytes(head)
        except (OSError, UnicodeDecodeError):
            return None
    else:
        cached = cached_text(path)
        if cached is not None:
            try:
                text = text_from_bytes(cached.encode("utf-8")[:FRONT_SCAN])
            except UnicodeDecodeError:
                return None
        else:
            try:
                with path.open("rb") as handle:
                    head = handle.read(FRONT_SCAN)
                text = head.decode("utf-8")
            except (OSError, UnicodeDecodeError):
                return None
    fields, _ = split_front_matter(text)
    return fields


def body_for_inline(path: Path, limit: int) -> str | None:
    """The body when it is at most ``limit`` bytes, else None. Reads at most limit+1 body bytes."""

    try:
        with path.open("rb") as handle:
            head = handle.read(FRONT_SCAN)
        text = head.decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    lines = text.split("\n")
    if not lines or lines[0] != "---" or "---" not in lines[1:]:
        return None
    end = lines.index("---", 1)
    prefix = "\n".join(lines[: end + 1]) + "\n"
    try:
        offset = len(prefix.encode("utf-8"))
        with path.open("rb") as handle:
            handle.seek(offset)
            # Mail bodies start with a blank line after the closing ---.
            chunk = handle.read(limit + 2)
    except OSError:
        return None
    if chunk.startswith(b"\n"):
        chunk = chunk[1:]
    if len(chunk) > limit:
        return None
    try:
        return chunk.decode("utf-8")
    except UnicodeDecodeError:
        return None


def inside(path_text: str, root: Path) -> Path:
    given = Path(path_text)
    if ".." in given.parts:
        raise FoilError("foil: path must not contain '..'")
    path = (given if given.is_absolute() else root / given).resolve()
    if not path.is_relative_to(root):
        raise FoilError(f"foil: path not inside {root.parent.name}/{root.name}")
    return path


def read_text(path: Path, shown: str) -> str:
    if not path.is_file():
        raise FoilError(f"foil: file not found: {shown}")
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        raise FoilError(f"foil: cannot read: {shown}") from None


def board_read_payload(path_text: str) -> tuple[str, dict]:
    text = read_text(inside(path_text, board_root()), path_text)
    fields, body = split_front_matter(text)
    payload = {**fields, "body": body} if fields is not None else {"body": text}
    return text, payload


def show_board_read(text: str, payload: dict, *, as_json: bool) -> None:
    if not as_json:
        print(text, end="" if text.endswith("\n") else "\n")
        return
    print(json.dumps(payload))


def board_read(path_text: str, *, as_json: bool = False) -> None:
    text, payload = board_read_payload(path_text)
    show_board_read(text, payload, as_json=as_json)


def board_list_payload(pattern: str) -> dict[str, list[str]]:
    root = board_root()
    if ".." in Path(pattern).parts or Path(pattern).is_absolute():
        raise FoilError("foil: pattern must be relative and must not contain '..'")
    try:
        found = root.glob(pattern)
        files = sorted(
            str(p.relative_to(root))
            for p in found
            if not p.is_symlink()
            and p.is_file()
            and p.resolve().is_relative_to(root)
        )
    except (ValueError, NotImplementedError):
        raise FoilError(f"foil: invalid pattern: {pattern}") from None
    return {"files": files}


def _room_posts(directory: Path) -> list[tuple[str, str, str]]:
    """(time, name, text) for the room's own files, in room_state order."""

    from foil.board import _ROOM_CHILD

    posts = []
    for path in directory.glob("*.md"):
        if path.is_symlink() or not path.is_file():
            continue
        if path.name != f"{directory.name}.md" and not _ROOM_CHILD.match(path.name):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        fields, _body = split_front_matter(text)
        when = str(fields.get("time", "")) if fields else ""
        posts.append((when, path.name != f"{directory.name}.md", path.name, text, fields))
    posts.sort(key=lambda post: post[:3])
    return [(when, name, text) for when, _later, name, text, _fields in posts]


def open_rooms_payload() -> dict[str, list[dict[str, str | int | bool | list[str]]]]:
    """Open rooms where the caller is a member or named as @name.

    Closed rooms stay out. ``answered`` is whether the caller's latest file
    in the room, in the same order as room state, is not a decline.
    """

    from foil.board import _ROOM_ID, ROOM_CONTRACTS, mentions, room_state

    root = board_root()
    seat = actor()
    room = root / "room"
    rows: list[dict[str, str | int | bool | list[str]]] = []
    if room.is_symlink() or not room.is_dir():
        return {"rooms": rows}
    for directory in sorted(room.iterdir(), key=lambda path: path.name):
        if directory.is_symlink() or not directory.is_dir() or not _ROOM_ID.match(directory.name):
            continue
        try:
            if not directory.resolve().is_relative_to(root):
                continue
        except (OSError, ValueError):
            continue
        posts = _room_posts(directory)
        if not posts:
            continue
        state = room_state(directory.name, [(name, text) for _when, name, text in posts])
        if state["closed"]:
            continue
        members = [str(name) for name in state["members"]]
        named = False
        latest = ""
        answered = False
        seen_own = False
        for when, name, text in posts:
            fields, body = split_front_matter(text)
            if fields and fields.get("contract") in ROOM_CONTRACTS and when:
                latest = when
            if seat in mentions(text):
                named = True
            own = f"-{seat}-" in name or (
                name == f"{directory.name}.md" and fields and fields.get("from") == seat
            )
            if own:
                seen_own = True
                answered = body.strip() != "decline"
        if seat not in members and not named:
            continue
        if not seen_own:
            answered = False
        rows.append(
            {
                "id": directory.name,
                "purpose": str(state["purpose"]),
                "members": members,
                "time": latest,
                "files": len(posts),
                "answered": answered,
            }
        )
    return {"rooms": rows}


def show_board_list(
    payload: dict[str, list[str]] | dict[str, list[dict[str, str | int | bool | list[str]]]],
    *,
    as_json: bool,
    rooms: bool = False,
) -> None:
    if as_json:
        print(json.dumps(payload))
        return
    if rooms:
        for row in payload["rooms"]:
            members = ", ".join(row["members"])
            answered = "yes" if row["answered"] else "no"
            print(
                f"{row['id']}\t{row['purpose']}\t{members}\t{row['time']}\t"
                f"{row['files']}\t{answered}"
            )
        return
    for name in payload["files"]:
        print(name)


def board_list(
    pattern: str, *, as_json: bool = False, open_mine: bool = False
) -> None:
    if open_mine:
        show_board_list(open_rooms_payload(), as_json=as_json, rooms=True)
        return
    show_board_list(board_list_payload(pattern), as_json=as_json)
