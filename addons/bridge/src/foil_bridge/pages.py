"""The desk page, the home, the offline page, the manifest, and the icon."""

from __future__ import annotations

import html
import json
import struct
import zlib
from importlib.resources import files
from typing import Any
from urllib.parse import quote, urlencode

from foil.overview import short_ask
from foil_bridge.words import lang_from_accept, mark, reason_line, relative, word

_ICONS: dict[int, bytes] = {}


def asset(name: str) -> bytes:
    return (files("foil_bridge") / "web" / name).read_bytes()


def desk_html(token: str) -> bytes:
    page = asset("desk.html").decode()
    return page.replace("__TOKEN__", quote(token, safe="")).encode()


def home_html(token: str) -> bytes:
    page = asset("home.html").decode()
    return page.replace("__TOKEN__", quote(token, safe="")).encode()


def settings_html(token: str) -> bytes:
    page = asset("settings.html").decode()
    return page.replace("__TOKEN__", quote(token, safe="")).encode()


def _href(token: str, target: str, level: str = "") -> str:
    query = {"target": target, "token": token}
    if level:
        query["level"] = level
    return "/evidence?" + urlencode(query)


def _anchor(token: str, target: str, label: str, level: str = "") -> str:
    address = html.escape(_href(token, target, level), quote=True)
    return f'<a href="{address}">{html.escape(label)}</a>'


def _crumbs(model: dict[str, Any], token: str) -> str:
    parts = []
    for crumb in model["crumbs"]:
        target = crumb["target"]
        if target == "/":
            address = "/?" + urlencode({"token": token})
        elif target:
            address = _href(token, target)
        else:
            parts.append(html.escape(crumb["label"]))
            continue
        parts.append(
            f'<a href="{html.escape(address, quote=True)}">{html.escape(crumb["label"])}</a>'
        )
    return f'<p class="crumbs">{" / ".join(parts)}</p>'


def _meter(totals: dict[str, int], lang: str = "en") -> str:
    incoming = word("tokens_in", lang, n=str(totals["input"]))
    outgoing = word("tokens_out", lang, n=str(totals["output"]))
    return f'<p class="mono">{html.escape(incoming)} {html.escape(outgoing)}</p>'


def _shell(
    token: str,
    body: str,
    *,
    wide: bool = False,
    phone: bool = False,
    klass: str = "",
    lang: str = "en",
    head: str = "",
) -> bytes:
    style = quote(token, safe="")
    main = '<main class="desk-page">' if wide else "<main>"
    names = " ".join(part for part in ("phone" if phone else "", klass) if part)
    klass = f' class="{names}"' if names else ""
    html_lang = "zh" if lang == "zh" else "en"
    return f"""<!doctype html>
<html lang="{html_lang}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Foil</title>
<link rel="stylesheet" href="desk.css?token={style}">
{head}</head>
<body{klass}>
{main}
<p class="mark">Foil</p>
<p class="lede" id="lede" hidden></p>
{body}
</main>
</body>
</html>
""".encode(errors="replace")


def evidence_html(model: dict[str, Any], token: str, accept: str = "") -> bytes:
    """One evidence page. Text in ``model`` is already masked."""

    lang = lang_from_accept(accept)
    kind = model["kind"]
    if kind == "fleets":
        inner = _fleets_html(model, token, lang)
    elif kind == "fleet":
        body = (
            _fleet_summary(model, token, lang)
            + _timeline_html(model, token, lang)
            + _fleet_detail(model, token, lang)
        )
        note = html.escape(model["note"])
        held = quote(token, safe="")
        script = f'<script src="fleet.js?token={held}" type="module"></script>'
        return _shell(
            token,
            body + f'<p class="quiet">{note}</p>' + script,
            phone=True,
            klass="fleet",
            lang=lang,
            head=f'<script src="taps.js?token={held}"></script>\n',
        )
    elif kind == "file":
        inner = _file_html(model, token)
    else:
        inner = _seat_html(model, token)
    note = html.escape(model["note"])
    body = _crumbs(model, token) + inner + f'<p class="quiet">{note}</p>'
    return _shell(token, body, wide=kind == "seat", lang=lang)


def _fleets_html(model: dict[str, Any], token: str, lang: str) -> str:
    rows = model["fleets"]
    if not rows:
        listing = "<p>No fleet.</p>"
    else:
        items = []
        for row in rows:
            state = str(row.get("state") or "unclear")
            title = str(row.get("title") or row.get("fleet") or "")
            link = f'<a class="row fleet-link" href="{_attr(_href(token, row["target"]))}">'
            link += f"<span>{html.escape(title)}</span></a>"
            detail = f"{mark(state)} {word(state, lang)}".strip()
            reason = reason_line(row, lang)
            if reason:
                detail = f"{detail} · {reason}" if detail else reason
            items.append(f"<li>{link}<span>{html.escape(detail)}</span></li>")
        listing = "<ul>" + "".join(items) + "</ul>"
    return f"<h1>{html.escape(model['title'])}</h1>{listing}"


def _fleet_html(model: dict[str, Any], token: str, lang: str = "en") -> str:
    return (
        _fleet_summary(model, token, lang)
        + _timeline_html(model, token, lang)
        + _fleet_detail(model, token, lang)
    )


def _fleet_summary(model: dict[str, Any], token: str, lang: str) -> str:
    """Goal, state, the first ask, the seats, the merge, then the doors."""

    summary = model["summary"]
    project = _crumb_label(model, 1)
    fleet = _crumb_label(model, 2)
    rows = model.get("ask_rows") or []
    open_rows = [row for row in rows if row.get("state") != "answered"]
    first = open_rows[0] if open_rows else None
    seats = model.get("seats") or []
    merge = model.get("merge_targets") or []
    if first:
        ask_link = (
            f'<a class="fleet-ask tap" href="#q-{html.escape(first["id"], quote=True)}">'
            f'<span class="ask-head">{html.escape(first["ask"])}</span>'
            '<span class="bracket" aria-hidden="true">›</span></a>'
        )
    elif rows:
        # p1 keeps the visible answer and ``answered, waiting for lead``; the
        # ask is not repeated here. A long answer is clamped to one line so
        # the seats and the merge row stay above the dock at 360x640.
        answer = _answer_line(rows[0])
        shown = f'<p class="fleet-answer quiet">{answer}</p>' if answer else ""
        ask_link = (
            f'<p data-answered="yes">{html.escape(word("answered", lang))}</p>{shown}'
        )
    else:
        ask_link = f'<p class="quiet">{html.escape(word("nothing_waiting", lang))}</p>'
    shown_seats = [seat for seat in seats if seat["state"] != "killed"]
    if shown_seats:
        seat_items = "".join(
            f'<li><a class="row" href="{_attr(_seat_href(token, project, fleet, seat["name"]))}">'
            f'<span>{html.escape(seat["name"])}</span>'
            f'<span class="seat-meta">{html.escape(seat["template"])} · '
            f'{html.escape(_seat_word(seat["state"], lang))}</span></a></li>'
            for seat in shown_seats
        )
        seat_list = f'<ul class="seats">{seat_items}</ul>'
    else:
        seat_list = f'<p class="quiet">{html.escape(word("no_seat", lang))}</p>'
    merge_rows = "".join(
        f'<div class="merge-row"><p class="quiet">'
        f"{html.escape(_merge_label(item, lang))}"
        "</p>"
        f'<button type="button" data-act="{html.escape(item["id"], quote=True)}">'
        f'{html.escape(word("merge_approve", lang))}</button></div>'
        for item in merge
    )
    more = ""
    rest = [row for row in rows if row is not first]
    question_count = len(rows)
    if first:
        more += _question_card(first, token, lang)
    if rest:
        more += (
            f'<details class="questions-door"><summary>'
            f'{html.escape(word("all_questions", lang, n=str(question_count)))}</summary>'
            f'{"".join(_question_card(row, token, lang) for row in rest)}</details>'
        )
    unread = str(summary.get("status_file") or "") in {
        "refused",
        "oversized",
        "unreadable",
        "linked",
    }
    now = summary.get("now") if isinstance(summary.get("now"), dict) else {}
    now_text = "" if unread else str((now or {}).get("text") or "")
    next_text = "" if unread else str(summary.get("next") or "")
    wait = summary.get("wait") if isinstance(summary.get("wait"), dict) else None
    result = summary.get("result") if isinstance(summary.get("result"), dict) else None
    extra = ""
    if now_text:
        extra += (
            f'<p class="quiet">{html.escape(word("now", lang))}  {html.escape(now_text)}</p>'
        )
    if next_text:
        extra += (
            f'<p class="quiet">{html.escape(word("next", lang))}  {html.escape(next_text)}</p>'
        )
    if wait:
        on = str(wait.get("on") or "")
        check = relative(str(wait.get("check_at") or ""), lang)
        shown_wait = on + ((" · " + check) if check else "")
        extra += (
            f'<p class="quiet">{html.escape(word("wait_label", lang))}  '
            f"{html.escape(shown_wait)}</p>"
        )
    if result:
        outcome = str(result.get("outcome") or "")
        text = str(result.get("text") or "")
        if outcome in {"pass", "fail", "dropped"}:
            label = word("done_" + outcome, lang)
        else:
            label = word("done", lang)
        shown_result = label + ((" · " + text) if text else "")
        extra += (
            f'<p class="quiet">{html.escape(word("result", lang))}  '
            f"{html.escape(shown_result)}</p>"
        )
    alerts = summary.get("alerts") if isinstance(summary.get("alerts"), list) else []
    for alert in alerts:
        if not isinstance(alert, dict):
            continue
        kind = str(alert.get("kind") or "")
        n = str(alert.get("text") or "")
        if kind == "mail":
            note = word("alert_mail", lang, n=n)
        elif kind == "undelivered":
            note = word("alert_undelivered", lang, n=n)
        elif kind == "merge":
            note = word("alert_merge", lang)
        else:
            continue
        extra += f'<p class="quiet fleet-alert">{html.escape(note)}</p>'
    goal = html.escape(model["goal"] or word("none", lang))
    home = _attr(_home_href(token))
    state = str(summary.get("state") or "unclear")
    reason = reason_line(summary, lang)
    if model["paused"]:
        dock = _button(
            word("resume_fleet", lang),
            "resume-fleet",
            confirm=bool(model["resume_confirm"]),
        )
    else:
        dock = _button(word("pause", lang), "pause", confirm=bool(model["pause_confirm"]))
    return (
        f'<p class="crumbs"><a class="tap" href="{home}">'
        f'{html.escape(word("crumb_home", lang))}</a> '
        f'{_anchor(token, project, _crumb_label(model, 1))} '
        f'<span class="goal-place">{html.escape(fleet)}</span></p>'
        f"<h1>{html.escape(str(model['title']))}</h1>"
        f'<div class="fleet-head"><h2>{html.escape(word("goal_heading", lang))}</h2>'
        '<button type="button" class="tap" id="show-goal" aria-expanded="false" hidden>'
        f"{html.escape(word('show_full_goal', lang))}</button></div>"
        f'<p class="fleet-goal" id="fleet-goal">{goal}</p>'
        f'<p class="status" id="fleet-state"'
        f' data-state="{html.escape(state, quote=True)}">'
        f'<span class="state-mark">{html.escape(mark(state))}</span> '
        f"{html.escape(word(state, lang))}</p>"
        f'<p class="quiet fleet-reason">{html.escape(reason)}</p>'
        f"{extra}"
        f'<div class="fleet-needs"><h2>{html.escape(word("needs_you_heading", lang))}</h2>'
        f"{ask_link}</div>"
        f'<h2>{html.escape(word("seats", lang))}</h2>{seat_list}'
        f"{merge_rows}{more}"
        f'<p class="fleet-doors"><a class="tap" href="#evidence">'
        f'{html.escape(word("evidence", lang))}</a>'
        f'<a class="tap" href="#controls">{html.escape(word("controls", lang))}</a></p>'
        f'<div class="dock" role="group" aria-label="Fleet control">{dock}</div>'
    )


def _timeline_html(model: dict[str, Any], token: str, lang: str) -> str:
    rows = list(model.get("timeline") or [])
    shown = rows[:100]
    rest = rows[100:]
    project, fleet = _quote_ids(model)

    def item(row: dict[str, Any]) -> str:
        kind = str(row.get("kind") or "")
        when = str(row.get("time") or "")
        title = str(row.get("title") or row.get("text") or row.get("seat") or "")
        title = short_ask(title, 64) if title else title
        target = str(row.get("target") or "")
        label = html.escape(word(kind, lang) if kind else kind)
        if kind == "returned":
            outcome = str(row.get("outcome") or "")
            seat = str(row.get("seat") or "")
            bits = [label]
            if outcome in {"pass", "fail", "blocked", "dropped"}:
                bits.append(html.escape(word("return_" + outcome, lang)))
            if seat:
                bits.append(html.escape(seat))
            label = " ".join(bits)
        body = html.escape(title)
        boardish = target.endswith(".md") or target.startswith(("tasks/", "results/"))
        if boardish:
            path = target if target.startswith("board/") else f"board/{target}"
            href = _href(token, f"projects/{project}/fleets/{fleet}/{path}")
            body = f'<a href="{_attr(href)}">{body}</a>'
        approx = " · approx" if row.get("approx") else ""
        return (
            f'<li data-time="{html.escape(when, quote=True)}" '
            f'data-kind="{html.escape(kind, quote=True)}">'
            f'<time datetime="{html.escape(when, quote=True)}">{html.escape(when)}</time> '
            f"{label} {body}{html.escape(approx)}</li>"
        )

    listing = "".join(item(row) for row in shown) or (
        f"<li>{html.escape(word('none', lang))}</li>"
    )
    earlier = ""
    if rest:
        earlier = (
            f"<details><summary>{html.escape(word('earlier', lang, n=str(len(rest))))}</summary>"
            f"<ol>{''.join(item(row) for row in rest)}</ol></details>"
        )
    return (
        f'<section id="timeline"><h2>{html.escape(word("timeline", lang))}</h2>'
        f'<ol id="timeline-list">{listing}</ol>{earlier}</section>'
    )


def _fleet_detail(model: dict[str, Any], token: str, lang: str = "en") -> str:
    state = model["state"] or "—"
    rows = model.get("ask_rows") or []
    opened = [row for row in rows if row.get("state") != "answered"]
    first = (opened or rows or [{"id": ""}])[0]["id"]
    project, fleet = _quote_ids(model)
    decisions = _quote_html(
        project, fleet, "status.md#decisions", model["decisions"], token, lang
    ) or f"<p>{html.escape(word('none', lang))}</p>"
    journal = _lines(model["journal"], lang)
    seats = _seats(model["seats"], token, lang)
    files = _files(model["files"], token, lang)
    return (
        "<details id=\"evidence\" class=\"door\">"
        f"<summary>{html.escape(word('evidence', lang))}</summary>"
        f'<p class="quiet">{html.escape(word("state_label", lang))}  {html.escape(state)}</p>'
        f"<h2>{html.escape(word('decisions', lang))}</h2>{decisions}"
        f"<h2>{html.escape(word('journal', lang))}</h2>{journal}"
        f"<h2>{html.escape(word('questions', lang))}</h2>"
        f"{_fleet_questions(model, token, skip=first, lang=lang)}"
        f"<h2>{html.escape(word('seats', lang))}</h2>{seats}"
        f"<h2>{html.escape(word('tokens', lang))}</h2>{_meter(model['tokens'], lang)}"
        f"<h2>{html.escape(word('board', lang))}</h2>{files}"
        f"{_attach_html(model.get('attach') or '', lang)}"
        "</details>"
        f'<details id="controls" class="door" data-project="{_attr(_crumb_label(model, 1))}"'
        f' data-fleet="{_attr(_crumb_label(model, 2))}">'
        f"<summary>{html.escape(word('controls', lang))}</summary>"
        f"{_fleet_controls(model, token, lang)}</details>"
    )


def _button(
    label: str, op: str, *, confirm: bool = False, role: str = "", seat: str = ""
) -> str:
    parts = [f' data-op="{html.escape(op, quote=True)}"']
    if role:
        parts.append(f' data-role="{html.escape(role, quote=True)}"')
    if seat:
        parts.append(f' data-seat="{html.escape(seat, quote=True)}"')
    if confirm:
        parts.append(' data-confirm="yes"')
    return f'<button type="button" disabled{"".join(parts)}>{html.escape(label)}</button>'


def _control_open(project: str, fleet: str, *, ident: bool = True, lang: str = "en") -> str:
    project_attr = html.escape(project, quote=True)
    fleet_attr = html.escape(fleet, quote=True)
    name = ' id="controls"' if ident else ""
    head = f"<h2>{html.escape(word('controls', lang))}</h2>" if ident else ""
    return (
        f'<section{name} data-project="{project_attr}" data-fleet="{fleet_attr}">'
        f"{head}"
        f'<p class="quiet">{html.escape(word("tap_runs", lang))}</p>'
    )


def _control_script(token: str) -> str:
    script = quote(token, safe="")
    return (
        '<p id="control-error" class="quiet"></p></section>'
        f'<script src="controls.js?token={script}" type="module"></script>'
        f'<script src="term.js?token={script}" type="module"></script>'
    )


def _fleet_controls(model: dict[str, Any], token: str, lang: str = "en") -> str:
    project = model["crumbs"][1]["label"]
    fleet = model["crumbs"][2]["label"]
    if model["paused"]:
        toggle = _button(
            word("resume_fleet", lang), "resume-fleet", confirm=bool(model["resume_confirm"])
        )
    else:
        toggle = _button(word("pause", lang), "pause", confirm=bool(model["pause_confirm"]))
    roles = model["roles"]
    if not roles:
        listing = f"<p>{html.escape(word('none', lang))}</p>"
    else:
        items = []
        for row in roles:
            if row["note"]:
                detail = html.escape(row["note"])
                button = ""
            else:
                shown = row["model"] or word("harness_default", lang)
                if row.get("effort"):
                    shown += word("effort_suffix", lang, effort=str(row["effort"]))
                detail = html.escape(f"{row['harness']} / {shown}")
                button = _button(
                    word("spawn_role", lang, role=str(row["role"])),
                    "spawn",
                    role=row["role"],
                    confirm=bool(row["confirm"]),
                )
            items.append(f"<li>{html.escape(row['role'])} <span>{detail}</span> {button}</li>")
        listing = "<ul>" + "".join(items) + "</ul>"
    goal = (
        f'<p><label>{html.escape(word("fleet_label", lang))} '
        '<input id="goal-fleet" maxlength="128"></label> '
        f'<label>{html.escape(word("goal_heading", lang))} '
        '<input id="goal-task" maxlength="4000"></label> '
        + _button(word("start_goal", lang), "fleet")
        + "</p>"
    )
    return (
        _control_open(project, fleet, ident=False, lang=lang)
        + toggle
        + f"<h2>{html.escape(word('spawn', lang))}</h2>"
        + listing
        + f"<h2>{html.escape(word('new_goal', lang))}</h2>"
        + goal
        + _control_script(token)
    )


def _seat_controls(model: dict[str, Any], token: str) -> str:
    chat = model["chat"]
    buttons = "".join(
        _button(row["label"], row["op"], confirm=bool(row["confirm"]), seat=chat["seat"])
        for row in model["actions"]
    )
    return _control_open(chat["project"], chat["fleet"]) + buttons + _control_script(token)


def _lines(rows: list[str], lang: str = "en") -> str:
    if not rows:
        return f"<p>{html.escape(word('none', lang))}</p>"
    return "<ul>" + "".join(f"<li>{html.escape(row)}</li>" for row in rows) + "</ul>"


def _questions(rows: list[dict[str, Any]], token: str) -> str:
    if not rows:
        return "<p>None.</p>"
    blocks = []
    for row in rows:
        links = "".join(
            " " + _anchor(token, item["target"], item["path"] or item["target"])
            for item in row["links"]
        )
        blocks.append(f"<li>{html.escape(row['title'])}{links}</li>")
    return "<ul>" + "".join(blocks) + "</ul>"


def _seats(rows: list[dict[str, Any]], token: str, lang: str = "en") -> str:
    if not rows:
        return f"<p>{html.escape(word('none', lang))}</p>"
    items = []
    for row in rows:
        link = _anchor(token, row["target"], row["name"])
        branch = row["branch"] or word("no_branch", lang)
        totals = row["tokens"]
        detail = (
            f"{row['template']} {_seat_word(str(row['state']), lang)} {branch} "
            f"{word('tokens_in', lang, n=str(totals['input']))} "
            f"{word('tokens_out', lang, n=str(totals['output']))}"
        )
        items.append(f"<li>{link}<span>{html.escape(detail)}</span></li>")
    return "<ul>" + "".join(items) + "</ul>"


def _files(rows: list[dict[str, str]], token: str, lang: str = "en") -> str:
    if not rows:
        return f"<p>{html.escape(word('none', lang))}</p>"
    items = "".join(f"<li>{_anchor(token, row['target'], row['path'])}</li>" for row in rows)
    return "<ul>" + items + "</ul>"


def _attach_html(command: str, lang: str = "en") -> str:
    if not command:
        return (
            f"<h2>{html.escape(word('attach', lang))}</h2>"
            f"<p>{html.escape(word('no_session', lang))}</p>"
        )
    shown = html.escape(command)
    value = html.escape(command, quote=True)
    return (
        f"<h2>{html.escape(word('attach', lang))}</h2>"
        f'<p class="mono">{shown}</p>'
        f'<button type="button" data-copy="{value}">'
        f"{html.escape(word('copy_attach', lang))}</button>"
    )


def _terminal_html(model: dict[str, Any]) -> str:
    path = model.get("worktree") or ""
    attach = _attach_html(model.get("attach") or "")
    if path:
        shown = html.escape(path)
        value = html.escape(path, quote=True)
        body = (
            f'<p id="term-path" class="mono">{shown}</p>'
            '<p class="quiet">Your shell in this worktree. Nothing is typed into the seat.</p>'
            '<p id="term-note" class="quiet"></p>'
            '<button type="button" id="term-open">Open terminal</button>'
            '<button type="button" id="term-close" hidden>Close</button>'
            '<pre id="term-screen" hidden tabindex="0" aria-label="Terminal"></pre>'
        )
        return f'<aside id="term" data-path="{value}"><h2>Terminal</h2>{body}{attach}</aside>'
    return (
        '<aside id="term"><h2>Terminal</h2>'
        "<p>This seat has no worktree Foil owns.</p>"
        f"{attach}</aside>"
    )


def _quote_ids(model: dict[str, Any]) -> tuple[str, str]:
    crumbs = model["crumbs"]
    return crumbs[1]["label"], crumbs[2]["label"]


def _crumb_label(model: dict[str, Any], index: int) -> str:
    return model["crumbs"][index]["label"]


def _crumb_target(model: dict[str, Any], index: int) -> str:
    return model["crumbs"][index]["target"]


def _attr(value: str) -> str:
    return html.escape(value, quote=True)


def _home_href(token: str) -> str:
    return "/?" + urlencode({"token": token})


def _seat_href(token: str, project: str, fleet: str, name: str) -> str:
    return _href(token, f"projects/{project}/fleets/{fleet}/seats/{name}")


def _seat_word(state: str, lang: str = "en") -> str:
    codes = {
        "working": "seat_working",
        "idle": "seat_idle",
        "paused": "seat_paused",
        "dead": "seat_dead",
    }
    code = codes.get(state)
    if code:
        return word(code, lang)
    return state or word("seat_unknown", lang)


def _merge_label(item: dict[str, Any], lang: str) -> str:
    into = str(item.get("into") or "")
    if into:
        return word("merge_into", lang, into=into)
    return word("merge_approve", lang)


def _fleet_questions(
    model: dict[str, Any], token: str, skip: str = "", lang: str = "en"
) -> str:
    """Open questions beyond the summary's first card, masked and actionable."""

    rows = [row for row in model.get("ask_rows") or [] if row["id"] != skip]
    if not rows:
        return f"<p>{html.escape(word('none', lang))}</p>"
    return "".join(_question_card(row, token, lang) for row in rows)


def _question_card(row: dict[str, Any], token: str, lang: str = "en") -> str:
    """One question: its ask, evidence, recommendation, options and words."""

    linked = bool(row.get("links"))
    links = "".join(
        " " + _anchor(token, item["target"], item["path"] or item["target"])
        for item in row.get("links") or []
    )
    why = _ask_line(word("why", lang), row.get("why")) if linked else ""
    recommended = ""
    ident = html.escape(row["id"], quote=True)
    if row.get("state") == "answered":
        reply = f'<p data-answered="yes">{html.escape(word("answered", lang))}</p>'
        if row.get("answer"):
            reply += f"<p>{html.escape(row['answer'])}</p>"
    else:
        options = "".join(
            f'<button type="button" data-answer="{ident}" '
            f'data-text="{html.escape(option, quote=True)}">{html.escape(option)}</button>'
            for option in row.get("options") or []
        )
        words_id = "reply-" + ident
        reply = (
            '<div class="reply">'
            f"{options}"
            f'<label for="{words_id}">{html.escape(word("or_reply", lang))}</label>'
            f'<textarea id="{words_id}" data-words="{ident}" rows="2"></textarea>'
            f'<button type="button" data-send="{ident}">'
            f"{html.escape(word('send_reply', lang))}</button>"
            "</div>"
        )
    asked = html.escape(row.get("ask") or row["id"])
    return (
        f'<section id="q-{ident}" class="fleet-question">'
        f'<p class="ask-text"><span class="ask-head">{asked}</span>{links}</p>'
        f"{why}{recommended}{reply}</section>"
    )


def _answer_line(row: dict[str, Any]) -> str:
    """The person's answer, masked. Empty when the card carries none yet."""

    return html.escape(str(row.get("answer") or ""))


def _ask_line(label: str, value: str | None) -> str:
    if not value:
        return ""
    span = f'<span class="ask-label">{html.escape(label)}</span>'
    return f'<p class="quiet">{span} {html.escape(value)}</p>'


def _slug(text: str) -> str:
    """A short id-safe tail of ``text`` for a form field's id."""

    kept = [part if part.isalnum() else "-" for part in text]
    return "".join(kept).strip("-") or "lines"


def _quote_html(
    project: str,
    fleet: str,
    path: str,
    lines: list[str],
    token: str,
    lang: str = "en",
) -> str:
    """Numbered lines and a sentence. Empty when there is nothing to send."""

    if not lines:
        return ""
    items = "".join(f"<li>{html.escape(line)}</li>" for line in lines)
    project_attr = html.escape(project, quote=True)
    fleet_attr = html.escape(fleet, quote=True)
    path_attr = html.escape(path, quote=True)
    slug = "q-" + _slug(path)[-16:]
    start_id = slug + "-from"
    end_id = slug + "-to"
    script = quote(token, safe="")
    return (
        f'<section data-quote data-project="{project_attr}" data-fleet="{fleet_attr}" '
        f'data-path="{path_attr}">'
        f'<ol class="pick">{items}</ol>'
        "<form>"
        f'<label for="{start_id}">{html.escape(word("lines_from", lang))}</label>'
        f'<input id="{start_id}" data-start type="number" min="1" inputmode="numeric"> '
        f'<label for="{end_id}">{html.escape(word("lines_to", lang))}</label>'
        f'<input id="{end_id}" data-end type="number" min="1" inputmode="numeric">'
        f'<label>{html.escape(word("sentence", lang))} <textarea rows="2"></textarea></label>'
        f'<button type="submit">{html.escape(word("send", lang))}</button>'
        '<p data-note class="quiet"></p>'
        "</form></section>"
        f'<script src="quote.js?token={script}" type="module"></script>'
    )


def _file_html(model: dict[str, Any], token: str) -> str:
    body = model["file"]
    if body["error"]:
        shown = f"<p>{html.escape(body['error'])}</p>"
    else:
        extra = "<p>truncated</p>" if body["truncated"] else ""
        project, fleet = _quote_ids(model)
        shown = (
            f'<p class="quiet">{body["size"]} bytes</p>'
            + _quote_html(project, fleet, body["path"], body["text"].splitlines(), token)
            + extra
        )
    return f"<h1>{html.escape(model['title'])}</h1>{shown}"


def _seat_html(model: dict[str, Any], token: str) -> str:
    target = model["target"]
    current = model["level"]
    levels = []
    for level in model["levels"]:
        if level == current:
            levels.append(html.escape(level))
        else:
            levels.append(_anchor(token, target, level, level))
    conversation = model["conversation"]
    source = conversation.get("source") or "none"
    format_id = conversation.get("format") or "unknown"
    parts = [
        f"<h1>{html.escape(model['title'])}</h1>",
        f'<p class="crumbs">{html.escape(model["seat"]["template"])} '
        f'{html.escape(model["seat"]["state"])}</p>',
        _seat_controls(model, token),
        f'<p class="crumbs">{" ".join(levels)}</p>',
        f'<p class="mono">{html.escape(format_id)} {html.escape(source)}</p>',
    ]
    if source == "pane":
        parts.append("<p>Live pane.</p>")
        text = ""
        events = conversation.get("events") or []
        if events:
            text = events[0].get("text") or ""
        parts.append(f'<pre class="tail">{html.escape(text)}</pre>')
    elif model["missing"]:
        parts.append(f"<p>{html.escape(model['missing'])}</p>")
    else:
        lines = "".join(f"<li>{html.escape(line)}</li>" for line in model["lines"])
        parts.append(f"<ul>{lines}</ul>" if lines else "<p>None.</p>")
    if conversation.get("omitted"):
        parts.append(f"<p>omitted {conversation['omitted']}</p>")
    if conversation.get("truncated"):
        parts.append("<p>truncated</p>")
    parts.append("<h2>Tokens</h2>" + _meter(conversation["tokens"]))
    chat = model["chat"]
    project = html.escape(chat["project"], quote=True)
    fleet = html.escape(chat["fleet"], quote=True)
    seat = html.escape(chat["seat"], quote=True)
    script = quote(token, safe="")
    parts.append(
        f'<section id="chat" data-project="{project}" data-fleet="{fleet}" data-seat="{seat}">'
        "<h2>Chat</h2>"
        '<p id="chat-note" class="quiet"></p>'
        '<div id="questions"></div>'
        '<ol id="thread" class="thread"></ol>'
        '<form id="say"><label for="message">Message</label>'
        '<textarea id="message" name="message" rows="3"></textarea>'
        '<button type="submit">Send</button>'
        '<p id="say-error" class="quiet"></p></form></section>'
        f'<script src="seat.js?token={script}" type="module"></script>'
    )
    diff = model["diff"]
    diff_parts = ['<div class="span"><h2 id="diff">Diff</h2>']
    if diff["base"] and diff["branch"]:
        diff_parts.append(
            f'<p class="mono">{html.escape(diff["base"])}...{html.escape(diff["branch"])}</p>'
        )
    if diff["text"]:
        diff_parts.append(
            _quote_html(
                chat["project"],
                chat["fleet"],
                "branch:" + diff["branch"],
                diff["text"].splitlines(),
                token,
            )
        )
    if diff["note"]:
        diff_parts.append(f"<p>{html.escape(diff['note'])}</p>")
    diff_parts.append("</div>")
    talk = "".join(parts)
    terminal = _terminal_html(model)
    diff_html = "".join(diff_parts)
    return f'<div class="desk"><div class="talk">{talk}</div>{terminal}{diff_html}</div>'


def manifest(token: str) -> bytes:
    quoted = quote(token, safe="")
    body = {
        "name": "Foil Bridge",
        "short_name": "Bridge",
        "start_url": f"/?token={quoted}",
        "scope": "/",
        "display": "standalone",
        "background_color": "#f3ecdf",
        "theme_color": "#f3ecdf",
        "icons": [
            {
                "src": f"/icon-192.png?token={quoted}",
                "sizes": "192x192",
                "type": "image/png",
                "purpose": "any",
            },
            {
                "src": f"/icon-512.png?token={quoted}",
                "sizes": "512x512",
                "type": "image/png",
                "purpose": "any",
            },
        ],
    }
    return json.dumps(body).encode()


_NEW_CODE = "On the computer running Foil, open the Bridge desk and choose Show a code."
_EXPLAIN = {
    "missing": f"This pairing code is missing or not a code. {_NEW_CODE}",
    "expired": f"This code expired. {_NEW_CODE}",
    "unknown": f"This code can't be used. It may have expired or already been used. {_NEW_CODE}",
    "used": f"This code can't be used. It may have expired or already been used. {_NEW_CODE}",
}
_REFUSED = f"This code can't be used. It may have expired or already been used. {_NEW_CODE}"
_FORBIDDEN = "This address is not allowed. Open the Bridge address from the computer running Foil."
_UNREACHABLE = "This machine can't be reached. Check Tailscale."


def explain_page(kind: str) -> bytes:
    """A page for a missing, expired, or already used code. It is never empty."""

    text = _EXPLAIN[kind]
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Foil Bridge</title>
</head>
<body>
<main>
<p id="status">{text}</p>
</main>
</body>
</html>
""".encode()


def pair_page(code: str, nonce: str) -> bytes:
    """The phone page. The code is spent by the script's POST, not by opening this page."""

    payload = json.dumps(code)
    refused = json.dumps(_REFUSED)
    forbidden = json.dumps(_FORBIDDEN)
    unreachable = json.dumps(_UNREACHABLE)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Foil Bridge</title>
</head>
<body>
<main>
<p>Pairing this phone with the machine.</p>
<p id="status"></p>
</main>
<script nonce="{nonce}">
const code = {payload};
const status = document.querySelector("#status");
fetch("/v1/pair", {{
  method: "POST",
  headers: {{"Content-Type": "application/json"}},
  body: JSON.stringify({{code}})
}}).then((response) => {{
  if (response.status === 401) {{
    status.textContent = {refused};
    return null;
  }}
  if (response.status === 403) {{
    status.textContent = {forbidden};
    return null;
  }}
  if (!response.ok) {{
    status.textContent = "This machine refused the page.";
    return null;
  }}
  return response.json().then((body) => {{
    const token = body && typeof body.token === "string" ? body.token : "";
    const issued = /^[0-9a-f]{{16}}\\.[A-Za-z0-9_-]{{43}}$/.test(token);
    if (!issued) {{
      status.textContent = "This machine refused the page.";
      return;
    }}
    try {{
      localStorage.setItem("foil-bridge-token", body.token);
    }} catch {{
      status.textContent = "This browser did not keep the pairing.";
      return;
    }}
    location.replace("/?token=" + encodeURIComponent(body.token));
  }}, () => {{
    status.textContent = "This machine refused the page.";
  }});
}}, () => {{
  status.textContent = {unreachable};
}});
</script>
</body>
</html>
""".encode()


def icon_png(size: int) -> bytes:
    """A copper diamond on paper. Generated, not a copied mark."""

    cached = _ICONS.get(size)
    if cached is not None:
        return cached
    paper = (243, 236, 223, 255)
    copper = (141, 79, 36, 255)
    center = (size - 1) / 2
    outer = size * 0.38
    inner = size * 0.30
    raw = bytearray()
    for y in range(size):
        raw.append(0)
        for x in range(size):
            distance = abs(x - center) + abs(y - center)
            raw.extend(copper if inner <= distance <= outer else paper)

    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    image = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
        + chunk(b"IEND", b"")
    )
    _ICONS[size] = image
    return image
