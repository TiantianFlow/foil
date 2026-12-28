"""Read the page-word table from ``web/words.js``. The table lives there only."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from importlib.resources import files
from typing import Any

_TABLE: dict[str, dict[str, str]] | None = None
_MARKS: dict[str, str] | None = None


def _source() -> str:
    return (files("foil_bridge") / "web" / "words.js").read_text(encoding="utf-8")


def _extract(name: str) -> Any:
    text = _source()
    needle = f"export const {name} = "
    start = text.index(needle) + len(needle)
    value, _end = json.JSONDecoder().raw_decode(text[start:])
    return value


def table() -> dict[str, dict[str, str]]:
    global _TABLE
    if _TABLE is None:
        loaded = _extract("TABLE")
        if not isinstance(loaded, dict):
            raise ValueError("words.js TABLE")
        _TABLE = loaded
    return _TABLE


def marks() -> dict[str, str]:
    global _MARKS
    if _MARKS is None:
        loaded = _extract("MARKS")
        if not isinstance(loaded, dict):
            raise ValueError("words.js MARKS")
        _MARKS = {str(key): str(value) for key, value in loaded.items()}
    return _MARKS


def pick_lang(tag: str) -> str:
    return "zh" if str(tag or "").lower().startswith("zh") else "en"


def lang_from_accept(header: str) -> str:
    first = (header or "").split(",")[0].split(";")[0].strip()
    return pick_lang(first)


def word(code: str, lang: str = "en", **vars: str) -> str:
    chosen = pick_lang(lang)
    text = table().get(chosen, {}).get(code)
    if text is None:
        text = table().get("en", {}).get(code)
    if text is None:
        return code
    for key, value in vars.items():
        text = text.replace("{" + key + "}", value)
    return text


def mark(state: str) -> str:
    return marks().get(state, "")


def _parse(stamp: str) -> datetime | None:
    try:
        return datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    except ValueError:
        return None


def relative(stamp: str, lang: str = "en", now: datetime | None = None) -> str:
    """Relative time in the same words the home uses."""

    if not stamp:
        return ""
    then = _parse(stamp)
    if then is None:
        return stamp
    moment = now or datetime.now(UTC)
    delta = (moment - then).total_seconds()
    age = abs(delta)
    ahead = delta < 0
    if age < 60:
        return word("just_now", lang)
    if age < 3600:
        return word("in_minutes" if ahead else "minutes", lang, n=str(int(age // 60)))
    if age < 86400:
        return word("in_hours" if ahead else "hours", lang, n=str(int(age // 3600)))
    return word("in_days" if ahead else "days", lang, n=str(int(age // 86400)))


def duration(seconds: float, lang: str = "en") -> str:
    age = max(0.0, float(seconds) or 0.0)
    if age < 3600:
        return word("duration_minutes", lang, n=str(max(1, int(age // 60))))
    if age < 86400:
        return word("duration_hours", lang, n=str(int(age // 3600)))
    return word("duration_days", lang, n=str(int(age // 86400)))


def reason_line(record: dict[str, Any], lang: str = "en") -> str:
    """One reason sentence from an overview record. Codes come from words.js."""

    reason = str(record.get("reason") or "")
    running = record.get("running") if isinstance(record.get("running"), list) else []
    first = running[0] if running and isinstance(running[0], dict) else {}
    wait = record.get("wait") if isinstance(record.get("wait"), dict) else {}
    result = record.get("result") if isinstance(record.get("result"), dict) else {}
    alerts = record.get("alerts") if isinstance(record.get("alerts"), list) else []
    if reason == "done":
        outcome = str(result.get("outcome") or "")
        if outcome in {"pass", "fail", "dropped"}:
            return word("done_" + outcome, lang)
        return word("done", lang)
    if reason == "refused":
        line = ""
        for alert in alerts:
            if isinstance(alert, dict) and alert.get("kind") == "status_refused":
                text = str(alert.get("text") or "")
                digits = "".join(char for char in text if char.isdigit())
                if digits:
                    line = digits
                    break
        return word("refused", lang, n=line)
    if reason == "running":
        return word(
            "running",
            lang,
            seat=str(first.get("seat") or ""),
            task=str(first.get("title") or ""),
        )
    if reason in {"wait", "no_check_time"}:
        return word(
            reason,
            lang,
            on=str(wait.get("on") or ""),
            time=relative(str(wait.get("check_at") or ""), lang),
        )
    if reason == "check_overdue":
        stamp = str(wait.get("check_at") or record.get("since") or "")
        return word("check_overdue", lang, time=relative(stamp, lang))
    if reason == "seat_down":
        seat = ""
        for alert in alerts:
            if isinstance(alert, dict) and alert.get("kind") == "seat":
                seat = str(alert.get("text") or "")
                break
        return word("seat_down", lang, seat=seat or str(first.get("seat") or ""))
    if reason == "question":
        return word("question", lang, time=relative(str(record.get("since") or ""), lang))
    if reason == "quiet":
        since = _parse(str(record.get("since") or ""))
        seconds = 0.0
        if since is not None:
            seconds = max(0.0, (datetime.now(UTC) - since).total_seconds())
        return word("quiet", lang, duration=duration(seconds, lang))
    return word(reason, lang)
