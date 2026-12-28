"""Verified tmux window identity and lifecycle."""

from __future__ import annotations

import subprocess
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path


@dataclass(frozen=True, slots=True)
class TmuxTarget:
    session_name: str
    window_name: str
    session_id: str | None
    window_id: str | None

_PROBE_FORMAT = (
    "#{session_id}|#{window_id}|"
    "#{@foil-fleet-id}|#{@foil-seat-id}|#{pane_dead}"
)
_IDENTITY_FORMAT = "#{session_id}|#{window_id}|#{window_name}"
_LIST_FORMAT = "#{window_id}|#{@foil-fleet-id}|#{@foil-seat-id}|#{pane_dead}"
_LIST_CAP = 1024 * 1024

# tmux 3.7b replaces a literal tab in -F/-p format output with '_'
# under LC_ALL=C, and keeps the tab under LC_ALL=C.UTF-8. A rewritten
# tab made Foil reject new seats ("malformed identity data"). '|'
# survives both locales. Every consumer of this format splits on '|'.


_budget = threading.local()


@contextmanager
def time_budget(seconds: float) -> Iterator[None]:
    """Every tmux call in this thread ends within ``seconds``; one still running is stopped."""

    outer = getattr(_budget, "until", None)
    until = time.monotonic() + seconds
    _budget.until = until if outer is None else min(outer, until)
    try:
        yield
    finally:
        _budget.until = outer


class TmuxError(RuntimeError):
    """A tmux operation could not be completed safely."""


class ProbeState(StrEnum):
    ALIVE = "alive"
    DEAD = "dead"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class ProbeResult:
    state: ProbeState
    identity_matches: bool | None
    observed: TmuxTarget | None = None


class TmuxController:
    def __init__(self, executable: str = "tmux", timeout: float = 10.0):
        self.executable = executable
        self.timeout = timeout

    def _run(self, argv: list[str]) -> subprocess.CompletedProcess[str]:
        until = getattr(_budget, "until", None)
        limit = self.timeout if until is None else min(self.timeout, until - time.monotonic())
        if limit <= 0:
            raise TmuxError("tmux command could not be executed")
        try:
            return subprocess.run(
                [self.executable, *argv],
                capture_output=True,
                text=True,
                check=False,
                timeout=limit,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise TmuxError("tmux command could not be executed") from exc

    def _required(self, argv: list[str], operation: str) -> str:
        result = self._run(argv)
        if result.returncode != 0:
            raise TmuxError(f"tmux {operation} failed")
        if len(result.stdout) > 64 * 1024 or len(result.stderr) > 64 * 1024:
            raise TmuxError(f"tmux {operation} output exceeded the limit")
        return result.stdout

    def _session_exists(self, session_name: str) -> bool:
        result = self._run(["has-session", "-t", session_name])
        return result.returncode == 0

    def _session_fleet_marker(self, session_name: str) -> str | None:
        result = self._run(
            ["show-options", "-qv", "-t", session_name, "@foil-fleet-id"]
        )
        return result.stdout.strip() if result.returncode == 0 else None

    def _exact_window_id(self, target: TmuxTarget) -> str | None:
        """Resolve the recorded window to its exact id, never a name fallback.

        A stored ``@N`` window id is already exact. A name-only target is
        resolved through tmux and kept only when the resolved window carries
        the exact recorded name (and session id, when one was recorded); a
        stale name that tmux would fall back onto another window yields None.
        """

        # A stored id is exact or absent. Empty and non-@ values are not
        # names, so they are not resolved through tmux. A name-only target
        # is the one case that leaves window_id as None.
        if target.window_id is not None:
            if not target.window_id.startswith("@"):
                return None
            return target.window_id
        result = self._run(
            [
                "display-message",
                "-p",
                "-t",
                f"{target.session_name}:{target.window_name}",
                _IDENTITY_FORMAT,
            ]
        )
        if result.returncode != 0:
            return None
        parts = result.stdout.strip().split("|")
        if len(parts) != 3:
            return None
        session_id, window_id, window_name = parts
        if window_name != target.window_name:
            return None
        if target.session_id and session_id != target.session_id:
            return None
        if not window_id.startswith("@"):
            return None
        return window_id

    def launch(
        self,
        *,
        fleet_id: str,
        seat_id: str,
        session_name: str,
        window_name: str,
        working_directory: Path,
        runner_argv: list[str],
        environment: dict[str, str] | None = None,
    ) -> TmuxTarget:
        """Create a detached verified window running a fixed Foil runner argv.

        ``environment`` entries are injected with tmux ``-e`` so selected host
        variables reach the runner process without being persisted in any
        Foil state file. The new window's exact id is captured at creation
        (``-P``/``-F``) so duplicate window names can never alias the seat.
        """

        env_args: list[str] = []
        for key, value in (environment or {}).items():
            env_args.extend(["-e", f"{key}={value}"])
        created_session = False
        if self._session_exists(session_name):
            if self._session_fleet_marker(session_name) != fleet_id:
                raise TmuxError("existing tmux session has a mismatched fleet marker")
            created = self._required(
                [
                    "new-window",
                    "-d",
                    "-P",
                    "-F",
                    "#{session_id}|#{window_id}",
                    "-t",
                    session_name,
                    "-n",
                    window_name,
                    "-c",
                    str(working_directory),
                    *env_args,
                    *runner_argv,
                ],
                "window launch",
            )
        else:
            created = self._required(
                [
                    "new-session",
                    "-d",
                    "-P",
                    "-F",
                    "#{session_id}|#{window_id}",
                    "-s",
                    session_name,
                    "-n",
                    window_name,
                    "-c",
                    str(working_directory),
                    *env_args,
                    *runner_argv,
                ],
                "session launch",
            )
            created_session = True
        parts = created.strip().split("|")
        if len(parts) != 2 or not parts[1].startswith("@"):
            if created_session:
                self._run(["kill-session", "-t", session_name])
            raise TmuxError("tmux returned malformed identity data")
        session_id, window_id = parts
        try:
            self._required(
                ["set-option", "-t", session_name, "@foil-fleet-id", fleet_id],
                "session marker update",
            )
            self._required(
                ["set-option", "-w", "-t", window_id, "@foil-seat-id", seat_id],
                "window marker update",
            )
            self._required(
                ["set-option", "-w", "-t", window_id, "remain-on-exit", "on"],
                "remain-on-exit",
            )
            output = self._required(
                ["display-message", "-p", "-t", window_id, _PROBE_FORMAT],
                "identity capture",
            ).strip()
            observed = output.split("|")
            if len(observed) != 5:
                raise TmuxError("tmux returned malformed identity data")
            observed_session, observed_window, observed_fleet, observed_seat = observed[:4]
            if observed_session != session_id or observed_window != window_id:
                raise TmuxError("tmux identity capture drifted")
            if observed_fleet != fleet_id or observed_seat != seat_id:
                raise TmuxError("tmux markers did not persist")
            return TmuxTarget(
                session_name=session_name,
                window_name=window_name,
                session_id=session_id,
                window_id=window_id,
            )
        except Exception:
            if created_session:
                self._run(["kill-session", "-t", session_name])
            else:
                self._run(["kill-window", "-t", window_id])
            raise

    def probe(self, fleet_id: str, seat_id: str, target: TmuxTarget) -> ProbeResult:
        # Exact window identity only: a stored @N id, or a name resolved with
        # an exact name match. tmux falls a stale session:name target back
        # onto the session's current window, which must report DEAD instead.
        # A pane list is not a source: a killed window, a new window, and a
        # dead pane that sorts last in a live window all need this probe.
        exact = self._exact_window_id(target)
        if exact is None:
            return ProbeResult(ProbeState.DEAD, False)
        result = self._run(
            ["display-message", "-p", "-t", exact, _PROBE_FORMAT]
        )
        if result.returncode != 0:
            return ProbeResult(ProbeState.DEAD, False)
        parts = result.stdout.strip().split("|")
        if not any(parts):
            return ProbeResult(ProbeState.DEAD, False)
        if len(parts) != 5:
            return ProbeResult(ProbeState.UNKNOWN, None)
        session_id, window_id, observed_fleet, observed_seat, pane_dead = parts
        return self._from_parts(
            fleet_id,
            seat_id,
            target,
            session_id,
            window_id,
            observed_fleet,
            observed_seat,
            pane_dead,
        )

    def _from_parts(
        self,
        fleet_id: str,
        seat_id: str,
        target: TmuxTarget,
        session_id: str,
        window_id: str,
        observed_fleet: str,
        observed_seat: str,
        pane_dead: str,
    ) -> ProbeResult:
        observed = TmuxTarget(
            session_name=target.session_name,
            window_name=target.window_name,
            session_id=session_id,
            window_id=window_id,
        )
        session_ok = target.session_id is None or session_id == target.session_id
        matches = (
            observed_fleet == fleet_id
            and observed_seat == seat_id
            and session_ok
            and window_id == target.window_id
        )
        # #{pane_dead} is a tmux fact about the process, not a reading of the pane.
        state = ProbeState.DEAD if pane_dead == "1" else ProbeState.ALIVE
        return ProbeResult(state, matches, observed)

    def window_facts(self) -> dict[str, tuple[str, str, str]]:
        """Every window on this server: id -> (fleet marker, seat marker, pane_dead).

        One list replaces a probe per seat. A missing server is an empty map.
        """

        result = self._run(["list-windows", "-a", "-F", _LIST_FORMAT])
        if result.returncode != 0:
            return {}
        if len(result.stdout) > _LIST_CAP or len(result.stderr) > _LIST_CAP:
            raise TmuxError("tmux list-windows output exceeded the limit")
        found: dict[str, tuple[str, str, str]] = {}
        for line in result.stdout.splitlines():
            parts = line.split("|")
            if len(parts) != 4 or not parts[0].startswith("@"):
                continue
            found[parts[0]] = (parts[1], parts[2], parts[3])
        return found

    def matches_window(
        self, fleet_id: str, seat_id: str, session_name: str, window_id: str
    ) -> bool:
        """True only when this window still carries this fleet and this seat."""

        if not window_id.startswith("@"):
            return False
        probe = self.probe(
            fleet_id,
            seat_id,
            TmuxTarget(
                session_name=session_name,
                window_name=seat_id,
                session_id=None,
                window_id=window_id,
            ),
        )
        return probe.state is ProbeState.ALIVE and bool(probe.identity_matches)

    def start_server(self) -> None:
        self._required(["start-server"], "start-server")

    def window_exists(self, window_id: str) -> bool:
        if not window_id.startswith("@"):
            return False
        try:
            result = self._run(
                ["display-message", "-p", "-t", window_id, "#{window_id}"]
            )
        except TmuxError:
            return False
        return result.returncode == 0 and result.stdout.strip() == window_id

    def capture_pane(self, window_id: str, lines: int) -> str:
        if not window_id.startswith("@") or lines < 1:
            raise TmuxError("tmux capture-pane failed")
        return self._required(
            ["capture-pane", "-p", "-t", window_id, "-S", f"-{lines}"],
            "capture-pane",
        )

    def remove_verified(self, fleet_id: str, seat_id: str, target: TmuxTarget) -> bool:
        """Remove this seat's window, including one whose process has exited.

        The marker check is the same as a stop. A dead pane still belongs to
        this seat, so the leftover window is removed. A window that is gone,
        or that now carries another seat, is left alone.
        """

        probe = self.probe(fleet_id, seat_id, target)
        # Only this seat's own window is removed. A stored id that now names
        # another window, or a window that is already gone, is left alone.
        if (
            not probe.identity_matches
            or probe.observed is None
            or not probe.observed.window_id
        ):
            if probe.state is ProbeState.UNKNOWN:
                raise TmuxError("refusing to stop an unverified tmux target")
            return False
        self._required(
            ["kill-window", "-t", probe.observed.window_id],
            "verified window stop",
        )
        return True

    def stop_verified(self, fleet_id: str, seat_id: str, target: TmuxTarget) -> bool:
        probe = self.probe(fleet_id, seat_id, target)
        if probe.state is ProbeState.DEAD:
            return False
        if probe.state is not ProbeState.ALIVE or not probe.identity_matches:
            raise TmuxError("refusing to stop an unverified tmux target")
        return self.remove_verified(fleet_id, seat_id, target)

    def abandon_window(self, target: TmuxTarget) -> None:
        """Best-effort kill of a window created during a failed spawn.

        Targets the exact recorded window id only; a stale name must never
        fall back onto another live window.
        """

        exact = self._exact_window_id(target)
        if exact is not None:
            self._run(["kill-window", "-t", exact])
