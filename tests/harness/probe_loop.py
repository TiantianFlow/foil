"""Keep a live preset probe going after one failure, and classify a wake check.

The wake check is one prompt to the real CLI. It asks for a background
``sleep 3`` and a later reply only if that command finishing starts another
model turn. Nothing here sends a second prompt.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from collections.abc import Callable, Iterable

WAKE_PROMPT = (
    "Run exactly one shell command in the background and do not wait for it: sleep 3\n"
    "Reply with exactly ARMED and stop.\n"
    "If you are notified that the command finished and there is no new user message, "
    "reply with exactly WOKEN.\n"
    "Do not edit files. Do not run any other command."
)

_SCRUB = (
    "FOIL_SEAT_ID",
    "FOIL_PROJECT",
    "FOIL_FLEET",
    "FOIL_E2E_HARNESS",
    "TMUX",
    "TMUX_PANE",
    "CODEX_THREAD_ID",
    "CLAUDE_CODE_SESSION_ID",
    "GROK_SESSION_ID",
)


def run_named(
    names: Iterable[str], probe: Callable[[str], None],
) -> list[tuple[str, BaseException]]:
    """Run ``probe`` for every name. A raised probe does not skip the later names."""

    failures: list[tuple[str, BaseException]] = []
    for name in names:
        try:
            probe(name)
        except Exception as exc:
            failures.append((name, exc))
    return failures


def wake_argv(harness: str, binary: str) -> list[str]:
    """The observation argv. ``binary`` is the real CLI, not a name on ``PATH``."""

    prompt = WAKE_PROMPT
    if harness == "agy":
        return [
            binary, "-p", prompt, "--output-format", "stream-json",
            "--dangerously-skip-permissions",
        ]
    if harness == "claude":
        return [
            binary, "-p", prompt, "--disallowedTools", "AskUserQuestion",
            "--output-format", "stream-json", "--permission-mode", "auto",
        ]
    if harness == "codex":
        return [binary, "exec", "--dangerously-bypass-approvals-and-sandbox", "--json", prompt]
    if harness == "opencode":
        return [binary, "run", "--auto", "--format", "json", prompt]
    if harness == "grok":
        return [binary, "-p", prompt, "--output-format", "streaming-json", "--always-approve"]
    raise ValueError(f"unknown harness {harness}")


def classify_wake(text: str, *, timed_out: bool) -> tuple[str, str]:
    """``wakes``, ``does not wake``, or ``not observed``, plus a short reason.

    Assistant text is the only place ``ARMED`` and ``WOKEN`` count. The prompt
    itself contains both words, and a copy of that prompt does not.
    """

    sequence = _sequence(text)
    if "armed" not in sequence:
        if "GEMINI_API_KEY" in text or "modelProvider" in text:
            return "not observed", "the process stopped on a settings error before a model turn"
        if "budget_exceeded" in text:
            return "not observed", "the process stopped on a budget error before a model turn"
        if "request refused by policy" in text or "Failed to authenticate" in text:
            return "not observed", "the process stopped on a policy refusal before a model turn"
        if timed_out:
            return "not observed", "the process was still running and had not replied"
        return "not observed", "no assistant reply and no background sleep command were visible"

    if _woke(sequence):
        return (
            "wakes",
            "after the background sleep, the CLI began another model turn with no second prompt",
        )
    if "background" in sequence and ("end" in sequence or timed_out):
        return (
            "does not wake",
            "a background sleep was started and no later model turn began after that turn ended",
        )
    return "not observed", "a reply was visible but not a background sleep command"


def observe_wake(harness: str, binary: str, *, timeout: float = 90) -> tuple[str, str]:
    """Run one wake check. The CLI's own output is not returned."""

    env = os.environ.copy()
    for name in _SCRUB:
        env.pop(name, None)
    if harness == "opencode":
        env["OPENCODE_CONFIG_CONTENT"] = '{"permission":{"question":"deny"}}'
    argv = wake_argv(harness, binary)
    try:
        with tempfile.TemporaryDirectory(prefix="foil-wake-") as scratch:
            ran = subprocess.run(
                argv, cwd=scratch, env=env, stdin=subprocess.DEVNULL,
                capture_output=True, text=True, timeout=timeout, check=False,
            )
        text = f"{ran.stdout}\n{ran.stderr}"
        return classify_wake(text, timed_out=False)
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout or ""
        err = exc.stderr or ""
        if isinstance(out, bytes):
            out = out.decode("utf-8", "replace")
        if isinstance(err, bytes):
            err = err.decode("utf-8", "replace")
        return classify_wake(f"{out}\n{err}", timed_out=True)
    except (OSError, subprocess.SubprocessError):
        return "not observed", "the wake check could not start the CLI"


def _sequence(text: str) -> list[str]:
    sequence: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("{"):
            try:
                payload = json.loads(stripped)
            except json.JSONDecodeError:
                continue
            _walk(payload, None, sequence, 0)
            continue
        token = stripped.strip(".!")
        if token == "ARMED":
            sequence.append("armed")
        elif token == "WOKEN":
            sequence.append("woken")
    return sequence


def _walk(value: object, role: str | None, sequence: list[str], depth: int) -> None:
    if depth > 12:
        return
    if isinstance(value, dict):
        kind = str(value.get("type") or value.get("event") or "")
        next_role = role
        assistant = kind in {"assistant", "agent_message", "assistant_message"}
        if assistant or value.get("role") == "assistant":
            next_role = "assistant"
        elif kind in {"user", "user_message"} or value.get("role") == "user":
            next_role = "user"
        if kind in {"turn.completed", "turn.failed", "result", "step_finish"}:
            sequence.append("end")
        elif kind in {"turn.started", "step_start"}:
            sequence.append("start")
        if value.get("run_in_background") is True or value.get("background") is True:
            sequence.append("background")
        if value.get("block_until_ms") == 0:
            sequence.append("background")
        command = value.get("command")
        if isinstance(command, str) and "sleep" in command and "&" in command:
            sequence.append("background")
        for item in value.values():
            _walk(item, next_role, sequence, depth + 1)
        return
    if isinstance(value, list):
        for item in value:
            _walk(item, role, sequence, depth + 1)
        return
    if role == "assistant" and isinstance(value, str):
        token = value.strip().strip(".!")
        if token == "ARMED":
            sequence.append("armed")
        elif token == "WOKEN":
            sequence.append("woken")


def _woke(sequence: list[str]) -> bool:
    """A new model turn after the background command, not a second sentence in the first turn."""

    if "background" not in sequence or "armed" not in sequence:
        return False
    tail = sequence[sequence.index("armed") + 1:]
    if "end" not in tail:
        return False
    later = tail[tail.index("end") + 1:]
    return "woken" in later or "start" in later
