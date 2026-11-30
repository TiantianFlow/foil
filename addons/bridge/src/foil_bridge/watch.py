"""File times for boards, mail, and run state, once a second. Events carry ids, not bytes."""

from __future__ import annotations

import os
import threading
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
    root_resolved = root.resolve()
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        current = Path(dirpath)
        try:
            relative = current.relative_to(root)
        except ValueError:
            dirnames[:] = []
            continue
        kept: list[str] = []
        for name in dirnames:
            child = current / name
            if child.is_symlink() or not _enter(relative, name):
                continue
            kept.append(name)
        dirnames[:] = kept
        if not _record(relative):
            continue
        for name in filenames:
            path = current / name
            if path.is_symlink():
                continue
            try:
                relative = path.relative_to(root)
                resolved = path.resolve()
            except (OSError, ValueError):
                continue
            if relative.parts[:1] == ("bridge",) or not resolved.is_relative_to(root_resolved):
                continue
            try:
                found[relative.as_posix()] = path.stat().st_mtime_ns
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
