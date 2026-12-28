"""Atomic JSON, locks, and the project registry."""

from __future__ import annotations

import errno
import fcntl
import json
import os
import re
import stat
import tempfile
import threading
import time
import uuid
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from foil.errors import FoilError, assert_no_secret, shown
from foil.project import foil_root
from foil.scope import caller_var, fleet_var

SCHEMA_VERSION = 1
MAX_BYTES = 1024 * 1024
SEAT_FIELDS = (
    "name",
    "template",
    "harness",
    "model",
    "window_id",
    "state",
    "worktree",
    "branch",
    "session_id",
    "effort",
)
SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_read_memo: threading.local = threading.local()
_fact_lock = threading.Lock()
_facts: dict[tuple, Any] = {}
_fact_latest: dict[tuple, tuple] = {}
_FACT_CAP = 100_000
_RECENT_NS = 2_000_000_000


@contextmanager
def remembered_reads() -> Iterator[None]:
    """Remember file text, bytes, and JSON for this thread until the read ends."""

    outer = getattr(_read_memo, "files", None)
    if outer is not None:
        yield
        return
    _read_memo.files = {}
    _read_memo.inodes = {}
    _read_memo.stats = {}
    _read_memo.delivery = {}
    try:
        yield
    finally:
        _read_memo.files = None
        _read_memo.inodes = None
        _read_memo.stats = None
        _read_memo.delivery = None


def _memo() -> dict[tuple, Any] | None:
    return getattr(_read_memo, "files", None)


def _inodes() -> dict[tuple, Any] | None:
    return getattr(_read_memo, "inodes", None)


def _stats() -> dict[str, Any] | None:
    return getattr(_read_memo, "stats", None)


def delivery_indexes() -> dict[tuple[str, str], dict[str, dict]] | None:
    """Latest delivery line by mail path, kept for one read."""

    return getattr(_read_memo, "delivery", None)


def read_lstat(path: Path) -> os.stat_result:
    """``path.lstat()``, remembered for this read."""

    memo = _stats()
    key = str(path)
    if memo is not None and key in memo:
        stored = memo[key]
        if isinstance(stored, BaseException):
            raise stored
        return stored
    try:
        info = path.lstat()
    except OSError as exc:
        if memo is not None:
            memo[key] = exc
        raise
    if memo is not None:
        memo[key] = info
    return info


def read_is_symlink(path: Path) -> bool:
    try:
        return stat.S_ISLNK(read_lstat(path).st_mode)
    except OSError:
        return False


def read_is_file(path: Path) -> bool:
    try:
        info = read_lstat(path)
    except OSError:
        return False
    return stat.S_ISREG(info.st_mode)


def read_is_dir(path: Path) -> bool:
    try:
        info = read_lstat(path)
    except OSError:
        return False
    return stat.S_ISDIR(info.st_mode)


def reading_files() -> bool:
    """True while this thread is inside ``remembered_reads``."""

    return _memo() is not None


def read_token() -> object | None:
    """The current read's memo, or None outside a read. Identity changes each read."""

    return _memo()


def _now_ns() -> int:
    return time.time_ns()


def _recent(info: os.stat_result) -> bool:
    changed = max(info.st_mtime_ns, info.st_ctime_ns)
    return _now_ns() - changed < _RECENT_NS


def _fact_key(kind: str, path: Path, encoding: str, info: os.stat_result) -> tuple:
    return (
        kind,
        str(path),
        encoding,
        info.st_mtime_ns,
        info.st_size,
        info.st_ino,
        info.st_ctime_ns,
    )


def _fact_get(key: tuple, info: os.stat_result) -> Any:
    if _recent(info):
        return None
    with _fact_lock:
        return _facts.get(key)


def _fact_put(key: tuple, info: os.stat_result, value: Any) -> None:
    if _recent(info):
        return
    with _fact_lock:
        if len(_facts) >= _FACT_CAP:
            _facts.clear()
            _fact_latest.clear()
        slot = (key[0], key[1], key[2])
        previous = _fact_latest.get(slot)
        if previous is not None and previous != key:
            _facts.pop(previous, None)
        _fact_latest[slot] = key
        _facts[key] = value


def _file_info(path: Path) -> os.stat_result | None:
    try:
        info = read_lstat(path)
    except OSError:
        return None
    if stat.S_ISLNK(info.st_mode):
        try:
            info = path.stat()
        except OSError:
            return None
    return info


def _cached_fact(kind: str, path: Path, encoding: str = "") -> tuple[Any, os.stat_result | None]:
    info = _file_info(path)
    if info is None:
        return None, None
    return _fact_get(_fact_key(kind, path, encoding, info), info), info


def _store_fact(
    kind: str, path: Path, encoding: str, before: os.stat_result | None, value: Any
) -> None:
    if before is None:
        return
    if _stats() is not None:
        _fact_put(_fact_key(kind, path, encoding, before), before, value)
        return
    try:
        after = path.stat()
    except OSError:
        return
    if _fact_key(kind, path, encoding, before) != _fact_key(kind, path, encoding, after):
        return
    _fact_put(_fact_key(kind, path, encoding, after), after, value)


def _remember_raw(path: Path) -> bytes:
    memo = _memo()
    inodes = _inodes()
    key = ("b", str(path))
    if memo is not None and key in memo:
        stored = memo[key]
        if isinstance(stored, BaseException):
            raise stored
        return stored
    info = _file_info(path)
    inode = None if info is None else ("b", info.st_dev, info.st_ino)
    if inodes is not None and inode is not None and inode in inodes:
        stored = inodes[inode]
        if isinstance(stored, BaseException):
            if memo is not None:
                memo[key] = stored
            raise stored
        if memo is not None:
            memo[key] = stored
        return stored
    cached, info = _cached_fact("b", path)
    if isinstance(cached, bytes):
        if memo is not None:
            memo[key] = cached
        if inodes is not None and inode is not None:
            inodes[inode] = cached
        return cached
    try:
        raw = path.read_bytes()
    except OSError as exc:
        if memo is not None:
            memo[key] = exc
        if inodes is not None and inode is not None:
            inodes[inode] = exc
        raise
    if memo is not None:
        memo[key] = raw
    if inodes is not None and inode is not None:
        inodes[inode] = raw
    _store_fact("b", path, "", info, raw)
    return raw


def text_from_bytes(raw: bytes, encoding: str = "utf-8") -> str:
    """Decode ``raw`` with the newline translation ``Path.read_text`` uses."""

    return raw.decode(encoding).replace("\r\n", "\n").replace("\r", "\n")


def remembered_text(path: Path, encoding: str = "utf-8") -> str:
    memo = _memo()
    key = ("t", str(path), encoding)
    if memo is not None and key in memo:
        stored = memo[key]
        if isinstance(stored, BaseException):
            raise stored
        return stored
    try:
        text = text_from_bytes(_remember_raw(path), encoding)
    except (OSError, UnicodeDecodeError) as exc:
        if memo is not None:
            memo[key] = exc
        raise
    if memo is not None:
        memo[key] = text
    return text


def cached_text(path: Path, encoding: str = "utf-8") -> str | None:
    memo = _memo()
    if memo is not None:
        stored = memo.get(("t", str(path), encoding))
        if isinstance(stored, str):
            return stored
        raw = memo.get(("b", str(path)))
        if isinstance(raw, bytes):
            try:
                return text_from_bytes(raw, encoding)
            except UnicodeDecodeError:
                return None
    cached, _info = _cached_fact("b", path)
    if isinstance(cached, bytes):
        try:
            return text_from_bytes(cached, encoding)
        except UnicodeDecodeError:
            return None
    return None


def remembered_bytes(path: Path) -> bytes:
    return _remember_raw(path)


# Fleet ids also name tmux suffixes and git branches: no '.' (F20).
FLEET_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")
RESERVED = ("user", "foil", "master")


def in_seat() -> bool:
    """True when this call is a seat. A bound caller wins over the environment."""

    chosen = caller_var.get()
    if chosen is not None:
        return chosen[1]
    return bool(os.environ.get("FOIL_SEAT_ID", "").strip())


def actor(toplevel: Path | None = None) -> str:
    """A seat acts as itself. Outside: `lead` while one is joined, else `user`.

    A pinned caller is that call's identity in every fleet. ``user`` stays the
    human while a lead is joined. An unpinned caller is the outside default:
    ``lead`` while the fleet in scope has a joined lead, otherwise ``user``.
    With no bound caller, the process environment decides.
    """

    chosen = caller_var.get()
    if chosen is not None:
        name, _inside, pinned = chosen
        if pinned:
            return name
        return "lead" if joined(toplevel) else "user"
    seat = os.environ.get("FOIL_SEAT_ID", "").strip()
    if not seat:
        return "lead" if joined(toplevel) else "user"
    if not SAFE_ID.fullmatch(seat) or seat in RESERVED:
        raise FoilError("foil: unknown seat")
    return seat


def joined(toplevel: Path | None = None) -> bool:
    if toplevel is None:
        from foil.project import discover_project

        try:
            toplevel = discover_project()
        except FoilError:
            return False
    try:
        record = load_registry(toplevel)["seats"].get("lead")
    except (FoilError, OSError):
        return False
    return bool(record) and record.get("state") == "joined"


def scan(value: Any) -> None:
    assert_no_secret(value)
    if isinstance(value, str):
        assert_no_secret(value.splitlines())
        return
    if isinstance(value, Mapping):
        for child in value.values():
            scan(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            scan(child)


def fleet_id() -> str:
    """The fleet these commands talk to. Unset means ``main``.

    A bound fleet wins, so one process can serve two fleets at once.
    """

    chosen = fleet_var.get()
    raw = chosen if chosen is not None else (os.environ.get("FOIL_FLEET", "").strip() or "main")
    if not FLEET_ID.fullmatch(raw):
        raise FoilError(f"foil: invalid fleet '{shown(raw)}'")
    return raw


def fleet_ids(toplevel: Path) -> list[str]:
    """Every fleet of the project that has a registry, in id order.

    A symlink at the fleet or at ``run``, and a registry that cannot be
    looked up, are not fleets.
    """

    directory = foil_root(toplevel) / "fleets"
    try:
        if read_is_symlink(directory) or not read_is_dir(directory):
            return []
        names = list(directory.iterdir())
    except OSError:
        return []
    found = []
    for path in names:
        if not FLEET_ID.fullmatch(path.name):
            continue
        try:
            if read_is_symlink(path) or not _registry_present(path):
                continue
        except OSError:
            continue
        found.append(path.name)
    return sorted(found)


def _registry_present(fleet: Path) -> bool:
    run = fleet / "run"
    registry = run / "registry.json"
    return (
        not read_is_symlink(run)
        and not read_is_symlink(registry)
        and read_is_file(registry)
    )


@contextmanager
def in_fleet(fleet: str | None) -> Iterator[None]:
    """Run the body against ``fleet``. None leaves the current fleet as it is.

    This does not write the process environment. Another thread's fleet stays
    its own.
    """

    if fleet is None:
        yield
        return
    token = fleet_var.set(fleet)
    try:
        yield
    finally:
        fleet_var.reset(token)


def fleet_dir(toplevel: Path, fleet: str | None = None) -> Path:
    """Per-fleet board, registry, and overrides. Project lists stay above this.

    ``fleet`` names a fleet the caller has already checked; None reads
    ``FOIL_FLEET``.
    """

    return foil_root(toplevel) / "fleets" / (fleet or fleet_id())


def registry_path(toplevel: Path, fleet: str | None = None) -> Path:
    return fleet_dir(toplevel, fleet) / "run" / "registry.json"


def empty_registry() -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "fleet_id": uuid.uuid4().hex,
        "tmux_session": "",
        "lead": "",
        "seats": {},
        "rotation": {},
    }


def private_dir(path: Path) -> None:
    if path.is_symlink() or path.parent.is_symlink():
        raise FoilError("foil: refusing symlink")
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.is_symlink():
        raise FoilError("foil: refusing symlink")
    path.chmod(0o700)


@contextmanager
def exclusive_lock(path: Path) -> Iterator[None]:
    private_dir(path.parent)
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags, 0o600)
    except OSError as exc:
        if exc.errno in {errno.ELOOP, errno.EISDIR}:
            raise FoilError("foil: refusing symlink") from exc
        raise
    locked = False
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise FoilError("foil: refusing symlink")
        os.fchmod(descriptor, 0o600)
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        locked = True
        yield
    finally:
        if locked:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)


def _fsync_dir(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _spill(directory: Path, prefix: str, payload: bytes) -> Path:
    private_dir(directory)
    descriptor, name = tempfile.mkstemp(dir=directory, prefix=prefix, suffix=".tmp")
    temporary = Path(name)
    closed = False
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            closed = True
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
    except Exception:
        if not closed:
            os.close(descriptor)
        temporary.unlink(missing_ok=True)
        raise
    return temporary


def write_bytes(path: Path, payload: bytes) -> None:
    if path.is_symlink():
        raise FoilError("foil: refusing symlink")
    temporary = _spill(path.parent, f".{path.name}.", payload)
    try:
        os.replace(temporary, path)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    path.chmod(0o600)
    _fsync_dir(path.parent)


def create_exclusive(path: Path, payload: bytes) -> None:
    if path.is_symlink() or path.exists():
        raise FileExistsError(path)
    temporary = _spill(path.parent, f".{path.name}.", payload)
    try:
        os.link(temporary, path)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    temporary.unlink(missing_ok=True)
    path.chmod(0o600)
    _fsync_dir(path.parent)


def write_json(path: Path, payload: Mapping[str, Any]) -> None:
    if payload.get("schema_version") != SCHEMA_VERSION:
        raise FoilError("foil: unsupported schema")
    scan(payload)
    encoded = (
        json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n"
    ).encode()
    if len(encoded) > MAX_BYTES:
        raise FoilError("foil: record is too large")
    write_bytes(path, encoded)


def read_json(path: Path) -> dict[str, Any]:
    memo = _memo()
    key = ("j", str(path))
    if memo is not None and key in memo:
        stored = memo[key]
        if isinstance(stored, BaseException):
            raise stored
        return dict(stored)
    try:
        payload = _read_json(path)
    except FoilError as exc:
        if memo is not None:
            memo[key] = exc
        raise
    if memo is not None:
        memo[key] = payload
        return dict(payload)
    return payload


def _read_json(path: Path) -> dict[str, Any]:
    try:
        info = read_lstat(path)
    except FileNotFoundError:
        raise FoilError("foil: missing record") from None
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        raise FoilError("foil: refusing symlink")
    if info.st_size > MAX_BYTES:
        raise FoilError("foil: record is too large")
    cached = _fact_get(_fact_key("j", path, "", info), info)
    if isinstance(cached, dict):
        return dict(cached)
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError as exc:
        raise FoilError("foil: refusing symlink") from exc
    try:
        raw = os.read(descriptor, info.st_size + 1)
    finally:
        os.close(descriptor)
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise FoilError("foil: invalid record") from exc
    if not isinstance(payload, dict) or payload.get("schema_version") != SCHEMA_VERSION:
        raise FoilError("foil: unsupported schema")
    if _stats() is not None:
        _fact_put(_fact_key("j", path, "", info), info, payload)
        return payload
    try:
        after = path.lstat()
    except OSError:
        return payload
    if _fact_key("j", path, "", info) == _fact_key("j", path, "", after):
        _fact_put(_fact_key("j", path, "", after), after, payload)
    return payload


def _seat_map(raw: Any) -> dict[str, dict[str, str]]:
    if isinstance(raw, dict):
        items = [(key, value) for key, value in raw.items()]
    elif isinstance(raw, list):
        items = [(item.get("name"), item) for item in raw if isinstance(item, dict)]
        if len(items) != len(raw):
            raise FoilError("foil: invalid record")
    else:
        raise FoilError("foil: invalid record")
    seats: dict[str, dict[str, str]] = {}
    for name, value in items:
        if not isinstance(name, str) or not SAFE_ID.fullmatch(name) or not isinstance(value, dict):
            raise FoilError("foil: invalid record")
        record = {key: "" for key in SEAT_FIELDS}
        record["name"] = name
        for key in SEAT_FIELDS:
            field = value.get(key, "")
            if field is None:
                field = ""
            if not isinstance(field, str):
                raise FoilError("foil: invalid record")
            record[key] = field
        seats[name] = record
    return seats


def _rotation(raw: Any) -> dict[str, dict[str, Any]]:
    """Per role, the list the last spawn took from and the index the next spawn takes (F3)."""

    if not isinstance(raw, dict):
        raise FoilError("foil: invalid record")
    for role, value in raw.items():
        if (
            not isinstance(role, str)
            or not SAFE_ID.fullmatch(role)
            or not isinstance(value, dict)
            or set(value) != {"list", "next"}
            or not isinstance(value["list"], str)
            or type(value["next"]) is not int
            or value["next"] < 0
        ):
            raise FoilError("foil: invalid record")
    return {role: dict(value) for role, value in raw.items()}


def load_registry(toplevel: Path, fleet: str | None = None) -> dict[str, Any]:
    path = registry_path(toplevel, fleet)
    try:
        linked = path.is_symlink() or path.parent.is_symlink()
    except OSError as exc:
        raise FoilError("foil: registry cannot be read") from exc
    if linked:
        raise FoilError("foil: refusing symlink")
    if not path.exists():
        return empty_registry()
    payload = read_json(path)
    record = empty_registry()
    record["fleet_id"] = payload.get("fleet_id") or record["fleet_id"]
    for key in ("tmux_session", "lead"):
        value = payload.get(key, "")
        if not isinstance(value, str):
            raise FoilError("foil: invalid record")
        record[key] = value
    if not isinstance(record["fleet_id"], str):
        raise FoilError("foil: invalid record")
    record["seats"] = _seat_map(payload.get("seats", {}))
    record["rotation"] = _rotation(payload.get("rotation", {}))
    return record


def save_registry(toplevel: Path, payload: Mapping[str, Any]) -> None:
    path = registry_path(toplevel)
    with exclusive_lock(path.with_suffix(".lock")):
        write_json(path, payload)


def update_registry(toplevel: Path, mutate) -> dict[str, Any]:
    """Apply ``mutate`` to a registry read under the lock, then write it.

    Callers that loaded a registry earlier must not write that copy back.
    An archive that removed a seat in between stays removed.
    """

    path = registry_path(toplevel)
    with exclusive_lock(path.with_suffix(".lock")):
        registry = load_registry(toplevel)
        mutate(registry)
        write_json(path, registry)
        return registry


def ensure_registry(toplevel: Path) -> None:
    path = registry_path(toplevel)
    if path.is_symlink():
        raise FoilError("foil: refusing symlink")
    if path.is_file():
        return
    save_registry(toplevel, empty_registry())


def find_seat(toplevel: Path, name: str) -> dict[str, str] | None:
    if not SAFE_ID.fullmatch(name):
        return None
    return load_registry(toplevel)["seats"].get(name)
