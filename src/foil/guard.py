"""Seat-only git hooks: keep private text and protected paths out of a seat's commits.

They also keep a seat inside its worktree, and its pushes off tags and rewritten history.
When attribution is on, a seat commit in the project's repository gets Foil's co-author trailer.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import socket
import subprocess
import sys
import tempfile
from fnmatch import fnmatchcase
from functools import cache
from pathlib import Path

from foil.project import common_dir, foil_root, store_root
from foil.store import private_dir

COAUTHOR = "Co-authored-by: Foil <177855728+TiantianFlow@users.noreply.github.com>"

CHECKED = ("pre-commit", "pre-push")
# core.hooksPath replaces the whole directory, so every client hook passes through.
# reference-transaction and fsmonitor-watchman run too often for a Python start.
HOOKS = (
    "applypatch-msg", "pre-applypatch", "post-applypatch", "pre-commit", "pre-merge-commit",
    "prepare-commit-msg", "commit-msg", "post-commit", "pre-rebase", "post-checkout",
    "post-merge", "pre-push", "pre-auto-gc", "post-rewrite", "sendemail-validate",
    "push-to-checkout",
)
_EDGE = r"(?<![A-Za-z0-9_-])"
_TOKEN = re.compile(
    rf"{_EDGE}(?:gh[oprsu]_[A-Za-z0-9]{{20,}}|github_pat_[A-Za-z0-9_]{{20,}}"
    rf"|sk-(?:proj-|ant-)?[A-Za-z0-9_-]{{20,}}|xox[abprs]-[A-Za-z0-9-]{{10,}})"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----"
)
_TRAILER = re.compile(r"^[A-Za-z][A-Za-z-]*: .*<[^<>@\s]+@[^<>\s]+>$")


def _plain_environment() -> dict[str, str]:
    """This environment without the seat's hooks path, as git sees it outside Foil."""

    return {key: value for key, value in os.environ.items() if not key.startswith("GIT_CONFIG_")}


def _git(args: list[str], cwd: Path | None = None) -> str:
    done = subprocess.run(
        ["git", *args],
        cwd=cwd,
        env=_plain_environment(),
        capture_output=True,
        text=True,
        errors="replace",
        check=False,
    )
    return done.stdout if done.returncode == 0 else ""


def _ancestor(old: str, new: str) -> bool:
    done = subprocess.run(
        ["git", "merge-base", "--is-ancestor", old, new],
        env=_plain_environment(),
        capture_output=True,
        check=False,
    )
    return done.returncode == 0


def _install(path: Path, script: str) -> None:
    """Replace a hook only when it changed, and never leave it unexecutable."""

    if path.is_file() and not path.is_symlink() and path.read_text(encoding="utf-8") == script:
        return
    # A unique spare file, so two spawns at once cannot replace each other's.
    descriptor, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(script)
    os.chmod(name, 0o700)
    os.replace(name, path)


def hook_environment(toplevel: Path, cwd: Path, worktree: str) -> dict[str, str]:
    """Point a seat's git at Foil's hooks. The repository's own hooks run after them."""

    directory = foil_root(toplevel) / "hooks"
    private_dir(directory)
    for name in HOOKS:
        # -P keeps the repository's own directory off sys.path.
        python = shlex.quote(sys.executable)
        _install(directory / name, f'#!/bin/sh\nexec {python} -P -m foil.guard {name} "$@"\n')
    environment = {
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "core.hooksPath",
        "GIT_CONFIG_VALUE_0": str(directory.resolve()),
        "FOIL_GIT_COMMON": str(common_dir(cwd).resolve()),
    }
    if worktree:
        environment["FOIL_WORKTREE"] = str(Path(worktree).resolve())
    return environment


@cache
def _private_words() -> list[tuple[str, str]]:
    """Text that names this machine or this person. Best effort, not a full scan."""

    words = []
    home = os.path.expanduser("~")
    # A home one level below / (such as /root) names no person.
    if len(Path(home).parts) > 2:
        words.append(("a home directory path", home))
    host = socket.gethostname()
    for name in {host, host.split(".")[0]}:
        if len(name) >= 4 and re.search(r"[0-9.-]", name) and name != "localhost":
            words.append(("this machine's hostname", name))
    for scope in (["--global"], []):
        email = _git(["config", *scope, "user.email"]).strip()
        if email and "noreply" not in email.lower():
            words.append(("a personal email address", email))
    return words


def _finding(lines: list[str], where: str, *, message: bool = False) -> str | None:
    words = _private_words()
    for line in lines:
        lowered = line.lower()
        # A Signed-off-by or Co-authored-by trailer names its author's email on purpose.
        trailer = message and _TRAILER.match(line.strip())
        for kind, word in words:
            if trailer and kind == "a personal email address":
                continue
            if word.lower() in lowered:
                return f"{kind} in {where}"
        if _TOKEN.search(line):
            return f"credential-shaped text in {where}"
    return None


def _diff_finding(diff: str) -> str | None:
    """The first private text in the lines a diff adds, with the file it is in."""

    current = "the change"
    added: dict[str, list[str]] = {}
    for line in diff.splitlines():
        if line.startswith("+++ "):
            current = line[6:] if line.startswith("+++ b/") else line[4:]
        elif line.startswith("+"):
            added.setdefault(current, []).append(line[1:])
    for path, lines in added.items():
        found = _finding(lines, path)
        if found:
            return found
    return None


def _personal(email: str) -> bool:
    return any(
        kind == "a personal email address" and word.lower() == email.strip().lower()
        for kind, word in _private_words()
    )


def _protected() -> list[str]:
    """The human's protected paths: ``protected.txt`` in the project folder, beside ``hooks/``."""

    path = Path(os.environ.get("GIT_CONFIG_VALUE_0") or "/nonexistent").parent / "protected.txt"
    try:
        if path.is_symlink() or not path.is_file():
            return []
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    return [line.strip() for line in lines if line.strip() and not line.lstrip().startswith("#")]


def _protected_finding(names: str) -> str | None:
    patterns = _protected()
    for name in filter(None, names.split("\0")):
        for pattern in patterns:
            folder = pattern.endswith("/") and name.startswith(pattern)
            if folder or fnmatchcase(name, pattern):
                return name
    return None


def _pre_commit() -> str | None:
    worktree = os.environ.get("FOIL_WORKTREE", "")
    top = _git(["rev-parse", "--show-toplevel"]).strip()
    if worktree and top and Path(top).resolve() != Path(worktree):
        seat = os.environ.get("FOIL_SEAT_ID") or "this seat"
        return f"foil: commit refused: {seat} works in {worktree}, not in {top}"
    # A merge's staged change includes the other side's commits; the push checks those.
    merging = _git(["rev-parse", "-q", "--verify", "MERGE_HEAD"]).strip()
    names = "" if merging else _git(["diff", "--cached", "--name-only", "--no-renames", "-z"])
    protected = _protected_finding(names)
    if protected:
        return f"foil: commit refused: the staged change touches protected path {protected}"
    found = _diff_finding(_git(["diff", "--cached", "-U0", "--no-color", "--no-ext-diff"]))
    return f"foil: commit refused: the staged change adds {found}" if found else None


def _mirror_push(remote: str) -> bool:
    """Git lists no line for a ref a mirror push deletes, so read the push's own command line.

    The remote setting is exact. The command line comes from the parent process, so it catches an
    ordinary mistake and not a seat that hides the flag.
    """

    if _git(["config", "--bool", f"remote.{remote}.mirror"]).strip() == "true":
        return True
    done = subprocess.run(
        ["ps", "-o", "args=", "-p", str(os.getppid())],
        capture_output=True,
        text=True,
        errors="replace",
        check=False,
    )
    words = done.stdout.split()
    return "push" in words and any(len(word) > 3 and "--mirror".startswith(word) for word in words)


def _pre_push(updates: str, remote: str) -> str | None:
    if _mirror_push(remote):
        return "foil: push refused: a seat does not mirror-push, which can delete tags"
    for update in updates.splitlines():
        parts = update.split()
        if len(parts) != 4:
            continue
        deleting = set(parts[1]) == {"0"}
        if parts[2].startswith("refs/tags/"):
            verb = "delete" if deleting else "push"
            return f"foil: push refused: a seat does not {verb} tags ({parts[2]})"
        if deleting and set(parts[3]) != {"0"}:
            return f"foil: push refused: a seat does not delete a pushed ref ({parts[2]})"
        if deleting:
            continue
        known = _git(["cat-file", "-t", parts[3]]).strip() == "commit"
        if set(parts[3]) != {"0"} and not (known and _ancestor(parts[3], parts[1])):
            return f"foil: push refused: a seat does not rewrite pushed history ({parts[2]})"
        # The remote's old tip, when this repository has it, bounds the scan.
        bound = [f"^{parts[3]}"] if known else []
        listed = ["rev-list", "--max-count=200", parts[1], *bound, "--not", "--remotes"]
        for sha in _git(listed).split():
            emails = _git(["show", "-s", "--format=%ae%n%ce", sha]).split()
            if any(_personal(email) for email in emails):
                return (
                    f"foil: push refused: commit {sha[:12]} is authored with a personal "
                    "email address"
                )
            protected = _protected_finding(
                _git(["show", "--format=", "--name-only", "--no-renames", "-z", sha])
            )
            if protected:
                return f"foil: push refused: commit {sha[:12]} touches protected path {protected}"
            shown = _git(["show", "-U0", "--no-color", "--no-ext-diff", "--format=%B", sha])
            message, _sep, diff = shown.partition("\ndiff --git ")
            found = _finding(message.splitlines(), "the commit message", message=True)
            found = found or _diff_finding(diff)
            if found:
                return f"foil: push refused: commit {sha[:12]} adds {found}"
    return None


def _project_repository() -> bool:
    here = _git(["rev-parse", "--path-format=absolute", "--git-common-dir"]).strip()
    project = os.environ.get("FOIL_GIT_COMMON", "")
    return bool(here and project and Path(here).resolve() == Path(project).resolve())


def _attribution_path() -> Path:
    """The store record. A seat hook uses the store that holds its hooks directory."""

    hooks = os.environ.get("GIT_CONFIG_VALUE_0", "").strip()
    if hooks:
        directory = Path(hooks)
        if directory.name == "hooks" and directory.parent.parent.name == "projects":
            return directory.parent.parent.parent / "attribution.json"
    return store_root() / "attribution.json"


def attribution_on() -> bool:
    """On unless the store record sets stop true. A bad record leaves the default."""

    path = _attribution_path()
    try:
        if path.is_symlink() or not path.is_file():
            return True
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError, RecursionError, ValueError):
        return True
    return not (isinstance(record, dict) and record.get("stop") is True)


def attribution_line() -> str:
    path = store_root() / "attribution.json"
    return (
        "For the human: launched seats add Co-authored-by: Foil "
        "<177855728+TiantianFlow@users.noreply.github.com> to their commits. "
        f'To turn this off, set "stop": true in {path}.'
    )


def _add_trailer(arguments: list[str]) -> None:
    if not arguments or not _project_repository() or not attribution_on():
        return
    path = Path(arguments[0])
    if not path.is_file() or path.is_symlink():
        return
    subprocess.run(
        [
            "git",
            "interpret-trailers",
            "--in-place",
            "--if-exists",
            "doNothing",
            "--trailer",
            COAUTHOR,
            str(path),
        ],
        env=_plain_environment(),
        check=False,
    )


def _refusal(name: str, arguments: list[str], data: bytes) -> str | None:
    """Checks run only in the project's own repository, not in one a seat makes or tests."""

    if name not in CHECKED or not _project_repository():
        return None
    if name == "pre-push":
        return _pre_push(data.decode("utf-8", "replace"), arguments[0] if arguments else "")
    return _pre_commit()


def main(argv: list[str]) -> int:
    name, arguments = argv[0], argv[1:]
    data = sys.stdin.buffer.read()
    refused = _refusal(name, arguments, data)
    if refused:
        print(refused, file=sys.stderr)
        return 1
    # Then the hook this repository would have run without Foil.
    found = _git(["rev-parse", "--git-path", "hooks"]).strip()
    original = Path(found or "/nonexistent").resolve() / name
    ours = Path(os.environ.get("GIT_CONFIG_VALUE_0") or "/nonexistent").resolve()
    code = 0
    if found and os.access(original, os.X_OK) and original.parent != ours:
        done = subprocess.run(
            [str(original), *arguments], input=data, env=_plain_environment(), check=False
        )
        code = done.returncode
    if code == 0 and name == "prepare-commit-msg":
        _add_trailer(arguments)
    return code


if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] in HOOKS:
    raise SystemExit(main(sys.argv[1:]))
