from __future__ import annotations

import json
import sys
import tomllib
from pathlib import Path

# The flags each CLI documents for a headless turn. Effort, per each CLI's docs:
# `--effort LEVEL` for claude, agy and grok, `--variant NAME` for opencode, and
# `-c model_reasoning_effort=LEVEL` for codex, whose `-c` may be given more than once.
_SHAPES = {
    "claude": ({"-p", "--disallowedTools", "--session-id", "--resume", "--model",
                "--permission-mode", "--append-system-prompt-file", "--effort"}, set(), []),
    "agy": ({"-p", "--output-format", "--conversation", "--model", "--effort"},
            {"--dangerously-skip-permissions"}, []),
    "grok": ({"-p", "--session-id", "--resume", "--model", "--effort", "--rules"},
             {"--always-approve"}, []),
    "codex": (
        {"--model", "-c"}, {"--json", "--dangerously-bypass-approvals-and-sandbox"}, ["exec"]
    ),
    "opencode": ({"--format", "--session", "--model", "--variant"}, {"--auto"}, ["run"]),
}
_REPEATED = {"-c"}
_CODEX_KEYS = ("developer_instructions", "model_reasoning_effort")
# Claude Code 2.1.346 lists these in --help, and for any other value prints this
# warning and runs at its default effort.
_CLAUDE_LEVELS = ("low", "medium", "high", "xhigh", "max")


def _flags(name: str, argv: list[str]) -> tuple[dict[str, str], set[str], list[str]]:
    valued, bare, words = _SHAPES[name]
    if argv[: len(words)] != words:
        raise SystemExit(f"{name} stand-in: expected {' '.join(words)}")
    values: dict[str, str] = {}
    configs: dict[str, str] = {}
    flags: set[str] = set()
    positional: list[str] = []
    rest = argv[len(words):]
    index = 0
    while index < len(rest):
        token = rest[index]
        if (token in valued and index + 1 < len(rest)
                and rest[index + 1] and not rest[index + 1].startswith("-")):
            if token in values and token not in _REPEATED:
                # Stricter than the CLIs, which may take the last one: catches a
                # preset that passes the same flag twice.
                raise SystemExit(f"{name} stand-in: repeated flag {token}")
            if token == "-c":
                key, equals, value = rest[index + 1].partition("=")
                if not equals or key not in _CODEX_KEYS:
                    raise SystemExit(f"codex stand-in: unexpected -c {key}")
                if not value:
                    raise SystemExit(f"codex stand-in: empty -c {key}")
                configs[key] = value  # a later -c for the same key wins, as in codex
            else:
                values[token] = rest[index + 1]
            index += 2
            continue
        if token in bare and token not in flags:
            flags.add(token)
        elif token.startswith("-"):
            raise SystemExit(f"{name} stand-in: unknown flag {token}")
        else:
            positional.append(token)
        index += 1
    values.update({f"-c {key}": value for key, value in configs.items()})
    return values, flags, positional


def effort(name: str, argv: list[str]) -> str:
    """Return the reasoning effort the CLI would run this turn at, empty for its default."""

    if name == "foil-fake":
        return ""
    values = _flags(name, argv)[0]
    if name == "codex":
        return values.get("-c model_reasoning_effort", "")
    if name == "opencode":
        return values.get("--variant", "")
    level = values.get("--effort", "")
    if name == "claude" and level and level not in _CLAUDE_LEVELS:
        print(f"Warning: Unknown --effort value '{level}' — ignoring it and using the "
              f"default effort. Valid values: {', '.join(_CLAUDE_LEVELS)}.", file=sys.stderr)
        return ""
    return level


def parse(name: str, argv: list[str]) -> tuple[str, str, bool]:
    """Return the prompt, session id (empty for an output-id start), and start flag."""

    if name == "foil-fake":
        if (len(argv) != 3 or argv[0] not in ("--session", "--resume")
                or not argv[1] or argv[1].startswith("-")):
            raise SystemExit("foil-fake: usage: --session|--resume ID PROMPT")
        return argv[2], argv[1], argv[0] == "--session"
    values, flags, positional = _flags(name, argv)
    if name == "agy":
        if positional or "-p" not in values:
            raise SystemExit("agy stand-in: the prompt goes in -p")
        if values.get("--output-format") != "stream-json":
            raise SystemExit("agy stand-in: --output-format stream-json")
        session = values.get("--conversation", "")
        return values["-p"], session, not session
    if name in ("claude", "grok"):
        if positional or "-p" not in values:
            raise SystemExit(f"{name} stand-in: the prompt goes in -p")
        if ("--session-id" in values) == ("--resume" in values):
            raise SystemExit(f"{name} stand-in: one of --session-id and --resume")
        if name == "claude" and values.get("--disallowedTools") != "AskUserQuestion":
            raise SystemExit("claude stand-in: --disallowedTools AskUserQuestion")
        if "--permission-mode" in values and values["--permission-mode"] != "auto":
            raise SystemExit("claude stand-in: --permission-mode auto")
        session = values.get("--session-id") or values["--resume"]
        return values["-p"], session, "--session-id" in values
    if name == "codex":
        if "--json" not in flags:
            raise SystemExit("codex stand-in: --json")
        if len(positional) == 1:
            return positional[0], "", True
        if len(positional) == 3 and positional[0] == "resume" and positional[1]:
            return positional[2], positional[1], False
        raise SystemExit("codex stand-in: PROMPT or resume ID PROMPT")
    if values.get("--format") != "json" or len(positional) != 1:
        raise SystemExit("opencode stand-in: --format json and one PROMPT")
    session = values.get("--session", "")
    return positional[0], session, not session


def queue(argv: list[str]) -> dict[str, str]:
    if (len(argv) != 6 or argv[1::2] != ["--thread", "--message", "--resume"]
            or any(not value or value.startswith("-") for value in argv[2:5:2])):
        raise SystemExit("codex stand-in: queue --thread ID --message TEXT --resume")
    return {"thread": argv[2], "message": argv[4]}


def system(name: str, argv: list[str], config: str | None) -> str:
    """The text each CLI's docs say it adds to its own system prompt on this turn.

    `claude` reads `--append-system-prompt-file`, `codex` the `developer_instructions`
    config value, `grok` `--rules`, and `opencode` each file in its inline config's
    `instructions` list. `agy` has no such input.
    """

    if name in ("foil-fake", "agy"):
        return ""
    values, _flags_seen, _positional = _flags(name, argv)
    if name == "claude":
        return _text(values.get("--append-system-prompt-file", ""))
    if name == "codex":
        given = values.get("-c developer_instructions", "")
        return tomllib.loads("v = " + given)["v"] if given else ""
    if name == "grok":
        return values.get("--rules", "")
    listed = json.loads(config).get("instructions", []) if config else []
    return "\n".join(_text(file) for file in listed)


def _text(file: str) -> str:
    """A named file's text. A file that is not there adds nothing."""

    path = Path(file)
    return path.read_text(encoding="utf-8") if file and path.is_file() else ""
