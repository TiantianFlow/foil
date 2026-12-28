"""File times for boards, mail, and run state, once a second. Events carry ids, not bytes."""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path

CAP = 500


def diff(previous: dict[str, int], current: dict[str, int], *, cap: int = CAP) -> list[str]:
    """Ids whose time appeared, disappeared, or moved. ``*`` means list again."""

    changed = [
        key
        for key in sorted(set(previous) | set(current))
        if previous.get(key) != current.get(key)
    ]
    if len(changed) > cap:
        return ["*"]
    return changed


def _enter(parent: Path, name: str) -> bool:
    """Whether ``parent/name`` can hold a board, mail, or run state."""

    parts = parent.parts
    if not parts:
        return name in {"master", "projects"}
    if parts == ("master",):
        return name in {"mail", "run"}
    if parts[0] == "master" and parts[1] in {"mail", "run"}:
        return True
    if parts == ("projects",):
        return True
    if len(parts) == 2 and parts[0] == "projects":
        return name == "fleets"
    if len(parts) == 3 and parts[0] == "projects" and parts[2] == "fleets":
        return True
    if len(parts) == 4 and parts[0] == "projects" and parts[2] == "fleets":
        return name in {"board", "run"}
    return (
        len(parts) >= 5
        and parts[0] == "projects"
        and parts[2] == "fleets"
        and parts[4] in {"board", "run"}
    )


def _record(relative: Path) -> bool:
    """True when files in this directory are boards, mail, or run state."""

    parts = relative.parts
    if len(parts) >= 2 and parts[0] == "master" and parts[1] in {"mail", "run"}:
        return True
    return (
        len(parts) >= 5
        and parts[0] == "projects"
        and parts[2] == "fleets"
        and parts[4] in {"board", "run"}
    )


def scan(root: Path) -> dict[str, int]:
    """Modification times, in nanoseconds, for watched regular files.

    Watched files live under a fleet board, that fleet's ``run/`` directory,
    the master's mail, and the master's run directory. Worktrees, ``bridge/``,
    other trees, and symlinks are skipped.
    """

    found: dict[str, int] = {}
    if not root.is_dir() or root.is_symlink():
        return found
    stack = [root]
    while stack:
        current = stack.pop()
        try:
            relative = current.relative_to(root)
        except ValueError:
            continue
        try:
            entries = os.scandir(current)
        except OSError:
            continue
        record = _record(relative)
        with entries:
            seen = 0
            for entry in entries:
                seen += 1
                if seen % 256 == 0:
                    time.sleep(0)
                try:
                    if entry.is_symlink():
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        if _enter(relative, entry.name):
                            stack.append(Path(entry.path))
                        continue
                    if not record or not entry.is_file(follow_symlinks=False):
                        continue
                    rel = relative / entry.name
                    if rel.parts[:1] == ("bridge",):
                        continue
                    found[rel.as_posix()] = entry.stat(follow_symlinks=False).st_mtime_ns
                except OSError:
                    continue
    return found


class Watcher:
    """Polls ``scan`` and wakes stream threads with the latest ids.

    ``ready`` is set when the thread starts, before the first scan, so the
    server can listen while that scan is still running. ``baseline`` is set
    when the first scan has been stored. A thread that never starts leaves
    ``ready`` unset.
    """

    def __init__(self, root: Path, interval: float) -> None:
        self.root = root
        self.interval = interval
        self.ready = threading.Event()
        self.baseline = threading.Event()
        self.stopped = threading.Event()
        self.generation = 0
        self._previous: dict[str, int] = {}
        self._pending: list[str] = []
        self._cond = threading.Condition()
        self._thread = threading.Thread(target=self._run, name="foil-bridge-watch", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self.stopped.set()
        with self._cond:
            self._cond.notify_all()

    def items(self) -> list[dict[str, int | str]]:
        with self._cond:
            current = dict(self._previous)
        return [
            {"id": key, "mtime": current[key] // 1_000_000_000} for key in sorted(current)
        ]

    def wait(self, cursor: int, timeout: float) -> tuple[list[str], int]:
        """Ids published after ``cursor``. An empty list is a heartbeat."""

        with self._cond:
            if self.generation == cursor and not self.stopped.is_set():
                self._cond.wait(timeout=timeout)
            if self.generation == cursor:
                return [], cursor
            return list(self._pending), self.generation

    def _run(self) -> None:
        self.ready.set()
        while not self.stopped.is_set():
            current = scan(self.root)
            with self._cond:
                if not self.baseline.is_set():
                    self._previous = current
                    self.baseline.set()
                else:
                    changed = diff(self._previous, current)
                    self._previous = current
                    if changed:
                        self._pending = changed
                        self.generation += 1
                        self._cond.notify_all()
            self.stopped.wait(self.interval)
