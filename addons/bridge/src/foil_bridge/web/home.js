const token = new URLSearchParams(location.search).get("token") || "";

let MARKS = {};
let applyLang = () => "en";
let duration = () => "";
let relative = () => "";
let word = (code) => String(code || "");

let recovery = null;
function recover() {
  if (!recovery) {
    recovery = import("./recover.js?token=" + encodeURIComponent(token)).catch((error) => {
      recovery = null;
      throw error;
    });
  }
  return recovery;
}

let loadedModule = null;

async function message(target, kind) {
  let module;
  try {
    module = await recover();
  } catch {
    return;
  }
  loadedModule = module;
  module[kind](target);
}

function failed(error) {
  return Boolean(error) && error.offline === true;
}

const acted = new Set();
const cardRefused = new Map();
const HOME_SECTIONS = ["#questions", "#fleets", "#needs-you", "#since-items"];
const MORE_SECTIONS = ["#plan", "#watches", "#modes"];

const PANELS = {
  "#fleets": "home-panel",
  "#conversation": "conversation-panel",
  "#more": "more-panel",
};
let restore = "";
let lastAt = "";
let overviewSeq = 0;
let homeSeq = 0;
let recoveryEpoch = 0;
let overviewBusy = false;
let overviewAgain = false;
let homeBusy = false;
let homeAgain = false;
let eventTimer = 0;
let tickTimer = 0;
let conversationOpened = false;
let moreOpened = false;
let paintedAt = "";

function currentPanel() {
  const hash = location.hash || "#fleets";
  return PANELS[hash] || "home-panel";
}

function showPanel() {
  const wanted = currentPanel();
  for (const node of document.querySelectorAll("main .panel")) {
    node.hidden = node.id !== wanted;
  }
  for (const tab of document.querySelectorAll("nav.tabs .tab")) {
    const active = tab.dataset.panel === wanted;
    tab.setAttribute("aria-selected", active ? "true" : "false");
    if (active) tab.setAttribute("aria-current", "page");
    else tab.removeAttribute("aria-current");
  }
  if (wanted === "conversation-panel" && !conversationOpened) {
    conversationOpened = true;
    loadHome();
  }
  if (wanted === "more-panel" && !moreOpened) {
    moreOpened = true;
    loadHome();
  }
}

function switchPanel() {
  if (restore && `#${restore}` !== location.hash) {
    restore = "";
  }
  showPanel();
  if (restore) {
    const node = document.getElementById(restore);
    restore = "";
    if (node) node.focus();
  }
}

function drafting() {
  const box = document.querySelector("#questions");
  for (const field of box.querySelectorAll("textarea")) {
    if (field.value || document.activeElement === field) return true;
  }
  return false;
}

function storeGet(key) {
  try {
    return localStorage.getItem(key) || "";
  } catch {
    return "";
  }
}

function storeSet(key, value) {
  try {
    localStorage.setItem(key, value);
  } catch {
    /* behave as if nothing is stored */
  }
}

function hoursAgo(stamp, hours) {
  const then = Date.parse(stamp);
  if (Number.isNaN(then)) return "";
  return new Date(then - hours * 3600 * 1000).toISOString().replace(/\.\d{3}Z$/, "Z");
}

function dayAgo(at) {
  const stamp = at || new Date().toISOString().replace(/\.\d{3}Z$/, "Z");
  return hoursAgo(stamp, 24);
}

function prepareSeen(at) {
  const last = storeGet("foil.last");
  if (!last) {
    const stored = storeGet("foil.seen");
    if (stored) return stored;
    const since = dayAgo(at);
    storeSet("foil.seen", since);
    return since;
  }
  if (at && Date.parse(at) - Date.parse(last) >= 10 * 60 * 1000) {
    storeSet("foil.seen", last);
  }
  return storeGet("foil.seen") || dayAgo(at);
}

function paintChrome() {
  const set = (id, code) => {
    const node = document.querySelector(id);
    if (node) node.textContent = word(code);
  };
  set("#since-heading", "since_you_left");
  set("#needs-heading", "needs_you_heading");
  set("#goals-heading", "goals");
  set("#since-all", "show_all");
  set("#since-got-it", "got_it");
  set("#tab-home", "home");
  set("#tab-conversation", "conversation");
  set("#tab-more", "more");
}

function markLoading() {
  const keep = drafting();
  for (const id of HOME_SECTIONS) {
    if (keep && id === "#questions") continue;
    const box = document.querySelector(id);
    if (!box) continue;
    box.replaceChildren();
    line(box, word("loading"), "quiet loading");
  }
}

function recoveryRow(tag) {
  const wrap = document.createElement(tag);
  wrap.className = "recovery";
  const row = tag === "li" ? document.createElement("span") : document.createElement("p");
  row.className = "quiet";
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = word("try_again");
  button.addEventListener("click", () => load(true));
  wrap.append(row, button);
  return wrap;
}

function note(box, text, retained) {
  let wrap = box.querySelector(".recovery");
  if (!wrap) {
    wrap = recoveryRow(box.tagName === "OL" || box.tagName === "UL" ? "li" : "div");
    box.prepend(wrap);
  }
  const row = wrap.querySelector(".quiet");
  row.textContent = text;
  if (retained) wrap.dataset.stale = "refused";
  else wrap.removeAttribute("data-stale");
}

function kept(box) {
  return [...box.children].some(
    (node) => !node.classList.contains("recovery") && !node.classList.contains("loading")
  );
}

function failBox(box, text) {
  if (!box) return;
  if (kept(box)) {
    note(box, text, true);
    return;
  }
  box.replaceChildren();
  note(box, text, false);
}

function markFailed(text) {
  const keep = drafting();
  for (const id of HOME_SECTIONS) {
    if (keep && id === "#questions") continue;
    failBox(document.querySelector(id), text);
  }
}

function headers(extra) {
  const result = { Authorization: "Bearer " + token };
  if (extra) Object.assign(result, extra);
  return result;
}

function line(parent, text, className) {
  const node = document.createElement("p");
  if (className) node.className = className;
  node.textContent = text;
  parent.append(node);
  return node;
}

function linkFor(parent, item) {
  const anchor = document.createElement("a");
  const query = new URLSearchParams({ target: item.target, token });
  anchor.href = "/evidence?" + query.toString();
  anchor.textContent = item.path || item.target;
  parent.append(anchor);
}

function sentenceEnd(line) {
  for (let index = 0; index < line.length; index += 1) {
    const char = line[index];
    if (char === "。" || char === "！" || char === "？") return index;
    if (char === "." || char === "!" || char === "?") {
      const next = index + 1;
      if (next === line.length || /\s/.test(line[next])) return index;
    }
  }
  return -1;
}

function shortAsk(text, limit) {
  const cap = limit || 64;
  let line = String(text || "")
    .split(/\s+/)
    .join(" ")
    .trim();
  const end = sentenceEnd(line);
  if (end >= 0) {
    const piece = line.slice(0, end + 1).trim();
    if (piece) line = piece;
  }
  if (line.length <= cap) return line;
  const head = line.slice(0, cap - 1).replace(/\s+\S*$/, "");
  return (head || line.slice(0, cap - 1)) + "…";
}

function cardsFrom(goals) {
  const rows = [];
  for (const goal of goals || []) {
    if (goal.state === "finished") continue;
    for (const question of goal.questions || []) {
      if (question.owner === "master") continue;
      rows.push({
        project: goal.project,
        fleet: goal.fleet,
        title: goal.title || goal.fleet,
        target: goal.target,
        id: question.id,
        ask: question.ask,
        why: question.why,
        recommended: question.recommended,
        options: question.options || [],
        state: question.state,
        answer: question.answer || "",
        links: question.links || [],
      });
    }
  }
  return rows;
}

let questionsMore = false;

function showQuestions(rows) {
  const box = document.querySelector("#questions");
  box.replaceChildren();
  if (!rows.length) {
    questionsMore = false;
    return;
  }
  const limit = questionsMore ? rows.length : 3;
  for (const row of rows.slice(0, limit)) {
    const card = document.createElement("article");
    card.className = "card ask-line";
    card.dataset.card = "q/" + row.project + "/" + row.fleet + "/" + row.id;
    const full = row.ask || row.id;
    const short = shortAsk(full);
    const clipped = short !== full;
    const opener = document.createElement("button");
    opener.type = "button";
    opener.className = "ask tap";
    opener.textContent = short;
    const rest = document.createElement("div");
    rest.className = "ask-rest";
    rest.hidden = row.state !== "answered";
    const fillFull = () => {
      if (!clipped || rest.querySelector(".ask-full")) return;
      const fullLine = document.createElement("p");
      fullLine.className = "ask-full";
      fullLine.textContent = full;
      rest.prepend(fullLine);
    };
    if (row.state === "answered") fillFull();
    const goalName = row.title || row.fleet || "";
    if (goalName) {
      if (row.state === "open" && row.fleet) {
        const named = document.createElement("a");
        const target = row.target || "projects/" + row.project + "/fleets/" + row.fleet;
        named.href =
          "/evidence?" +
          new URLSearchParams({ target, token }).toString() +
          "#q-" +
          row.id;
        named.className = "tap ask-goal";
        named.textContent = goalName;
        rest.append(named);
      } else {
        line(rest, goalName, "ask-goal");
      }
    }
    if (row.why) line(rest, row.why, "quiet");
    if (row.recommended) line(rest, word("recommended", { text: row.recommended }), "quiet");
    for (const item of row.links || []) linkFor(rest, item);
    if (row.state === "answered") {
      line(rest, word("answered"));
      if (row.answer) line(rest, row.answer);
    } else {
      for (const option of row.options || []) {
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = option;
        button.addEventListener("click", () => reply(row, option, card));
        rest.append(button);
      }
      const words = document.createElement("textarea");
      words.rows = 2;
      words.id = "words-" + row.project + "-" + row.fleet + "-" + row.id;
      const label = document.createElement("label");
      label.htmlFor = words.id;
      label.textContent = word("or_reply");
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = word("send_reply");
      button.addEventListener("click", () => reply(row, words.value, card));
      rest.append(label, words, button);
    }
    opener.addEventListener("click", () => {
      const open = rest.hidden;
      if (open) fillFull();
      rest.hidden = !open;
    });
    card.append(opener, rest);
    box.append(card);
  }
  if (rows.length > 3 && !questionsMore) {
    const more = document.createElement("button");
    more.type = "button";
    more.className = "ask-more";
    more.textContent = word("more_questions", { n: rows.length - 3 });
    more.addEventListener("click", () => {
      questionsMore = true;
      showQuestions(rows);
    });
    box.append(more);
  }
}

function showApprovals(rows) {
  const box = document.querySelector("#approvals");
  box.replaceChildren();
  for (const row of rows || []) {
    const card = document.createElement("article");
    card.className = "card";
    line(card, row.project + " / " + row.fleet, "who");
    line(card, row.into ? "Merge into " + row.into : word("merge_approve"));
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = acted.has(row.id) ? "Done." : word("merge_approve");
    button.disabled = acted.has(row.id);
    button.addEventListener("click", () => act({ id: row.id, card: { label: word("merge_approve") } }, button, card));
    card.append(button);
    box.append(card);
  }
}

function showNeeds(questions, approvals) {
  const node = document.querySelector("#needs-you");
  node.replaceChildren();
  if (!questions.length && !(approvals || []).length) {
    line(node, word("nothing_needs_you"));
  }
}

function reasonLine(goal) {
  const reason = goal.reason || "";
  const vars = {
    time: relative(goal.since || (goal.last && goal.last.time) || ""),
    seat: (goal.running && goal.running[0] && goal.running[0].seat) || "",
    task: (goal.running && goal.running[0] && goal.running[0].title) || "",
    on: (goal.wait && goal.wait.on) || "",
    duration: duration(
      goal.since ? Math.max(0, (Date.parse(lastAt) - Date.parse(goal.since)) / 1000) : 0
    ),
    n: "",
  };
  if (reason === "done") {
    const outcome = goal.result && goal.result.outcome;
    if (outcome === "pass" || outcome === "fail" || outcome === "dropped") {
      return word("done_" + outcome);
    }
    return word("done");
  }
  if (reason === "refused") {
    const alert = (goal.alerts || []).find((item) => item.kind === "status_refused");
    const n = alert && /\d+/.exec(alert.text || "");
    return word("refused", { n: n ? n[0] : "" });
  }
  if (reason === "question") return word("question", vars);
  if (reason === "running") return word("running", vars);
  if (reason === "wait" || reason === "no_check_time") {
    vars.time = relative((goal.wait && goal.wait.check_at) || "");
    return word(reason, vars);
  }
  if (reason === "check_overdue") {
    vars.time = relative((goal.wait && goal.wait.check_at) || goal.since || "");
    return word("check_overdue", vars);
  }
  if (reason === "seat_down") {
    const alert = (goal.alerts || []).find((item) => item.kind === "seat");
    vars.seat = (alert && alert.text) || vars.seat;
    return word("seat_down", vars);
  }
  return word(reason, vars);
}

function fleetHref(row) {
  const query = new URLSearchParams({ target: row.target, token });
  return "/evidence?" + query.toString();
}

function goalRow(goal) {
  const cell = document.createElement("li");
  const anchor = document.createElement("a");
  anchor.href = fleetHref(goal);
  anchor.className = "row";
  const state = goal.state || "unclear";
  const mark = (MARKS[state] || "") + " " + word(state);
  anchor.setAttribute("aria-label", (goal.title || goal.fleet) + " " + word(state));
  const name = document.createElement("span");
  name.className = "fleet-name";
  name.textContent = goal.title || goal.fleet;
  const stateNode = document.createElement("span");
  stateNode.className = "state-mark";
  stateNode.dataset.state = state;
  stateNode.textContent = mark;
  const project = document.createElement("span");
  project.className = "quiet fleet-project";
  project.textContent = goal.project || "";
  const reason = document.createElement("span");
  reason.className = "fleet-reason";
  const when = relative(goal.since || "");
  const lineText = reasonLine(goal);
  const timed =
    ["question", "wait", "no_check_time", "check_overdue"].includes(goal.reason || "") &&
    Boolean(when);
  reason.textContent = lineText + (when && !timed ? " · " + when : "");
  anchor.append(name, stateNode, project, reason);
  const unread = ["refused", "oversized", "unreadable", "linked"].includes(
    goal.status_file || ""
  );
  if (!unread && goal.now && goal.now.text) {
    const now = document.createElement("span");
    now.className = "fleet-now quiet";
    now.textContent = goal.now.text;
    anchor.append(now);
  }
  if (state === "moving" && goal.running && goal.running.length) {
    const seats = document.createElement("span");
    seats.className = "fleet-running quiet";
    seats.textContent = goal.running.map((item) => item.seat + " · " + item.title).join(", ");
    anchor.append(seats);
  }
  for (const alert of goal.alerts || []) {
    const text = alertLine(alert);
    if (!text) continue;
    const note = document.createElement("span");
    note.className = "fleet-alert quiet";
    note.textContent = text;
    anchor.append(note);
  }
  cell.append(anchor);
  return cell;
}

function alertLine(alert) {
  if (!alert || typeof alert !== "object") return "";
  const kind = alert.kind || "";
  const n = String(alert.text || "");
  if (kind === "mail") return word("alert_mail", { n });
  if (kind === "undelivered") return word("alert_undelivered", { n });
  if (kind === "merge") return word("alert_merge");
  return "";
}

function showTotals(goals) {
  const node = document.querySelector("#totals");
  if (!node) return;
  const counts = { needs_you: 0, stalled: 0, unclear: 0, moving: 0, waiting: 0 };
  for (const goal of goals || []) {
    if (counts[goal.state] !== undefined) counts[goal.state] += 1;
  }
  const order = ["needs_you", "stalled", "unclear", "moving", "waiting"];
  node.hidden = false;
  node.textContent = order
    .map((state) => word("total_" + state) + " " + counts[state])
    .join(" · ");
}

function fillList(box, rows) {
  const list = document.createElement("ul");
  list.className = "fleets";
  for (const goal of rows) list.append(goalRow(goal));
  box.append(list);
}

function showGoals(goals, finishedMore) {
  const box = document.querySelector("#fleets");
  box.replaceChildren();
  const live = (goals || []).filter((goal) => goal.state !== "finished");
  const done = (goals || []).filter((goal) => goal.state === "finished");
  if (!live.length && !done.length) {
    line(box, word("empty_goals"), "quiet");
  } else if (live.length) {
    fillList(box, live);
  }
  const fold = document.querySelector("#finished-fold");
  const finished = document.querySelector("#finished");
  const summary = document.querySelector("#finished-summary");
  finished.replaceChildren();
  const total = done.length + (finishedMore || 0);
  if (!total) {
    fold.hidden = true;
    return;
  }
  fold.hidden = false;
  summary.textContent = word("finished_n", { n: total });
  if (done.length) fillList(finished, done);
}

let sinceOpen = false;

function showSince(changes) {
  const section = document.querySelector("#since-you-left");
  const count = document.querySelector("#since-count");
  const box = document.querySelector("#since-items");
  const more = document.querySelector("#since-all");
  const got = document.querySelector("#since-got-it");
  const items = (changes && changes.items) || [];
  box.replaceChildren();
  if (!items.length) {
    section.hidden = true;
    sinceOpen = false;
    return;
  }
  section.hidden = false;
  const heading = document.querySelector("#since-heading");
  const total = items.length + ((changes && changes.more) || 0);
  const counted =
    total === 1 ? word("since_count_one") : word("since_count", { n: total });
  count.setAttribute("role", "button");
  count.tabIndex = 0;
  const paint = () => {
    box.replaceChildren();
    const groups = [];
    const index = new Map();
    for (const item of items) {
      const key = (item.project || "") + "/" + (item.fleet || item.title || "");
      if (!index.has(key)) {
        index.set(key, groups.length);
        groups.push({ title: item.title || item.fleet || "", items: [] });
      }
      index.get(key);
      groups[index.get(key)].items.push(item);
    }
    for (const group of groups) {
      const head = document.createElement("p");
      head.className = "since-goal";
      head.textContent = group.title;
      box.append(head);
      for (const item of group.items) {
        const row = document.createElement("p");
        row.className = "since-item";
        const detail = item.kind === "asked" ? shortAsk(item.text || "") : item.text || "";
        const bits = [word("change_" + item.kind)];
        if (detail && detail !== group.title) bits.push(detail);
        row.textContent = bits.filter(Boolean).join(" · ");
        box.append(row);
      }
    }
  };
  const sync = () => {
    box.hidden = !sinceOpen;
    more.hidden = true;
    got.hidden = !sinceOpen;
    if (heading) heading.hidden = !sinceOpen;
    count.textContent = sinceOpen
      ? counted
      : word("since_you_left") + " · " + counted;
    if (sinceOpen) paint();
  };
  const toggle = () => {
    sinceOpen = !sinceOpen;
    sync();
  };
  count.onclick = toggle;
  count.onkeydown = (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      toggle();
    }
  };
  sync();
}

function showMessages(rows) {
  const list = document.querySelector("#thread");
  list.replaceChildren();
  if (!rows.length) {
    const item = document.createElement("li");
    item.textContent = "No messages yet.";
    list.append(item);
    return;
  }
  for (const row of rows) {
    const item = document.createElement("li");
    const who = document.createElement("p");
    who.className = "who";
    who.textContent = row.from + "  " + row.time;
    item.append(who);
    if (row.body) line(item, row.body);
    if (row.queued) line(item, "queued behind " + row.queued, "quiet");
    for (const link of row.links || []) linkFor(item, link);
    if (row.card) showCard(item, row);
    list.append(item);
  }
}

function showCard(item, row) {
  const card = document.createElement("div");
  card.className = "card";
  for (const field of row.card.fields) line(card, field.key + ": " + field.value);
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = acted.has(row.id) ? "Done." : row.card.label;
  button.disabled = acted.has(row.id);
  button.addEventListener("click", () => act(row, button, card));
  card.append(button);
  const prior = cardRefused.get(row.id);
  if (prior) showRefusal(card, prior);
  item.append(card);
}

function showPlan(log) {
  const box = document.querySelector("#plan");
  box.replaceChildren();
  const fleets = log.fleets || [];
  if (!fleets.length) {
    line(box, "No plan.", "quiet");
    return;
  }
  for (const fleet of fleets) {
    line(box, fleet.project + " / " + fleet.fleet, "who");
    line(box, "Did");
    if (!fleet.did.length) line(box, "None.", "quiet");
    for (const item of fleet.did) line(box, item);
    line(box, "Next");
    if (!fleet.next.length) line(box, "None.", "quiet");
    for (const item of fleet.next) line(box, item);
  }
  if (log.truncated) line(box, "truncated", "quiet");
}

function showWatches(rows) {
  const box = document.querySelector("#watches");
  box.replaceChildren();
  if (!rows.length) {
    line(box, "None.", "quiet");
    return;
  }
  for (const row of rows) {
    const item = document.createElement("p");
    item.textContent = row.id + "  " + row.check + "  " + row.on + " ";
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = "Remove";
    button.addEventListener("click", () => removeWatch(row.id, item));
    item.append(button);
    box.append(item);
  }
}

function showModes(rows) {
  const box = document.querySelector("#modes");
  box.replaceChildren();
  for (const row of rows) {
    const item = document.createElement("p");
    item.textContent = row.kind + "  " + row.mode + " ";
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = row.mode === "act" ? "Observe" : "Act";
    button.addEventListener("click", () => switchMode(row, item));
    item.append(button);
    box.append(item);
  }
}

async function switchMode(row, item) {
  const next = row.mode === "act" ? "observe" : "act";
  try {
    await post("/v1/mode", { kind: row.kind, mode: next });
    await loadHome();
  } catch (error) {
    if (failed(error)) {
      await message("#lede", "unreachable");
      return;
    }
    if (error.status === 401) {
      noteRecovery();
      await message("#lede", "refused");
      return;
    }
    line(item, error.message, "quiet");
  }
}

async function removeWatch(id, item) {
  try {
    await post("/v1/watch", { id });
    await loadHome();
  } catch (error) {
    if (failed(error)) {
      await message("#lede", "unreachable");
      return;
    }
    if (error.status === 401) {
      noteRecovery();
      await message("#lede", "refused");
      return;
    }
    line(item, error.message, "quiet");
  }
}

function showWorking(working) {
  const section = document.querySelector("#working");
  const tail = document.querySelector("#tail");
  section.hidden = !working.running;
  tail.textContent = working.tail || "The turn is running.";
}

function httpError(response, message) {
  const error = new Error(message);
  error.status = response.status;
  return error;
}

async function readError(response) {
  if (response.status === 401) return httpError(response, "");
  try {
    const body = await response.json();
    const error = httpError(response, body.error || word("refused_page"));
    error.diff = body.diff || null;
    return error;
  } catch {
    return httpError(response, word("refused_page"));
  }
}

const LEDE = "The conversation with the master on this machine.";

function noteRecovery() {
  recoveryEpoch += 1;
}

function isObject(value) {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function strings(row, keys) {
  return keys.every((key) => typeof row[key] === "string");
}

function optionalString(row, key) {
  return row[key] === undefined || typeof row[key] === "string";
}

function stringList(rows) {
  return Array.isArray(rows) && rows.every((item) => typeof item === "string");
}

function linkEntry(item) {
  if (!isObject(item) || typeof item.target !== "string") return false;
  return item.path === undefined || typeof item.path === "string";
}

function links(rows) {
  if (rows === undefined) return true;
  if (!Array.isArray(rows)) return false;
  return rows.every(linkEntry);
}

function cardField(field) {
  return isObject(field) && strings(field, ["key", "value"]);
}

function cardEntry(card) {
  if (!isObject(card) || typeof card.label !== "string" || !Array.isArray(card.fields)) {
    return false;
  }
  if (!card.fields.every(cardField)) return false;
  if (card.confirm !== undefined && typeof card.confirm !== "boolean") return false;
  if (card.route !== undefined && typeof card.route !== "string") return false;
  return true;
}

function messageEntry(row) {
  if (!isObject(row) || !strings(row, ["id", "from", "time"])) return false;
  if (!optionalString(row, "body") || !optionalString(row, "queued")) return false;
  if (!links(row.links)) return false;
  if (row.card !== undefined && row.card !== null && !cardEntry(row.card)) return false;
  return true;
}

function fleetRow(row) {
  if (!isObject(row) || !strings(row, ["fleet", "target"])) return false;
  if (!optionalString(row, "kind") || !optionalString(row, "title")) return false;
  return row.rank === null || typeof row.rank === "number";
}

function fleetGroup(group) {
  if (!isObject(group) || typeof group.project !== "string" || !Array.isArray(group.fleets)) {
    return false;
  }
  return group.fleets.every(fleetRow);
}

function planFleet(fleet) {
  if (!isObject(fleet) || !strings(fleet, ["project", "fleet"])) return false;
  return stringList(fleet.did) && stringList(fleet.next);
}

function planLog(log) {
  if (!isObject(log) || !Array.isArray(log.fleets) || !log.fleets.every(planFleet)) return false;
  return log.truncated === undefined || typeof log.truncated === "boolean";
}

function watchEntry(row) {
  return isObject(row) && strings(row, ["id", "check", "on"]);
}

function modeEntry(row) {
  return isObject(row) && strings(row, ["kind", "mode"]);
}

function workingView(working) {
  if (!isObject(working) || typeof working.running !== "boolean") return false;
  return working.tail === undefined || typeof working.tail === "string";
}

function homeShape(body) {
  if (!isObject(body) || !workingView(body.working)) return false;
  if (!Array.isArray(body.messages) || !body.messages.every(messageEntry)) return false;
  if (!Array.isArray(body.questions) || !body.questions.every(questionEntry)) return false;
  if (!Array.isArray(body.fleets) || !body.fleets.every(fleetGroup)) return false;
  if (!planLog(body.log)) return false;
  if (!Array.isArray(body.watches) || !body.watches.every(watchEntry)) return false;
  if (!Array.isArray(body.modes) || !body.modes.every(modeEntry)) return false;
  return true;
}

function questionEntry(row) {
  if (!isObject(row) || !strings(row, ["project", "id"])) return false;
  if (!optionalString(row, "fleet") || !optionalString(row, "ask")) return false;
  if (!optionalString(row, "why") || !optionalString(row, "recommended")) return false;
  if (!optionalString(row, "state") || !optionalString(row, "answer")) return false;
  if (!links(row.links)) return false;
  if (row.options !== undefined && !stringList(row.options)) return false;
  return true;
}

function goalEntry(row) {
  if (!isObject(row) || !strings(row, ["project", "fleet", "title", "state", "reason", "target"])) {
    return false;
  }
  if (!Array.isArray(row.questions) || !Array.isArray(row.running) || !Array.isArray(row.alerts)) {
    return false;
  }
  return true;
}

function overviewShape(body) {
  if (!isObject(body) || typeof body.at !== "string") return false;
  if (!Array.isArray(body.goals) || !body.goals.every(goalEntry)) return false;
  if (typeof body.finished_more !== "number" || typeof body.empty !== "number") return false;
  if (!Array.isArray(body.approvals)) return false;
  if (!isObject(body.changes) || !Array.isArray(body.changes.items)) return false;
  return true;
}

function painted() {
  return HOME_SECTIONS.some((id) => {
    const node = document.querySelector(id);
    return node && kept(node);
  });
}

const STALE = ["#questions", "#fleets", "#needs-you", "#since-items"];

function markStale() {
  if (!loadedModule) return;
  loadedModule.stale(STALE.map((id) => document.querySelector(id)).filter(Boolean));
  if (paintedAt) {
    for (const id of STALE) {
      const node = document.querySelector(id + " [data-stale]");
      if (node) node.textContent = word("stale_from", { time: paintedAt });
    }
  }
}

async function fetchTimed(path) {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), 10000);
  try {
    return await fetch(path, { headers: headers(), signal: controller.signal });
  } catch (error) {
    error.offline = true;
    throw error;
  } finally {
    window.clearTimeout(timer);
  }
}

async function load(again) {
  if (overviewBusy) {
    overviewAgain = true;
    return;
  }
  overviewBusy = true;
  const seq = ++overviewSeq;
  const seen = recoveryEpoch;
  const keep = drafting();
  if (!painted()) markLoading();
  const since = prepareSeen(lastAt);
  let response;
  try {
    const query = since ? "?since=" + encodeURIComponent(since) : "";
    response = await fetchTimed("/v1/overview" + query);
  } catch {
    overviewBusy = false;
    if (seq !== overviewSeq || seen !== recoveryEpoch) return;
    await message("#lede", "unreachable");
    if (seq !== overviewSeq || seen !== recoveryEpoch) return;
    document.querySelector("#lede").dataset.recover = "home";
    markStale();
    if (overviewAgain) {
      overviewAgain = false;
      load();
    }
    return;
  }
  if (seq !== overviewSeq || seen !== recoveryEpoch) {
    overviewBusy = false;
    return;
  }
  if (response.status === 401) {
    overviewBusy = false;
    noteRecovery();
    const now = recoveryEpoch;
    await message("#lede", "refused");
    if (seq !== overviewSeq || now !== recoveryEpoch) return;
    markFailed(word("refused_page"));
    return;
  }
  if (!response.ok) {
    overviewBusy = false;
    const lede = document.querySelector("#lede");
    lede.hidden = false;
    lede.textContent = word("refused_page");
    markFailed(word("refused_page"));
    return;
  }
  let body;
  try {
    body = await response.json();
  } catch {
    body = null;
  }
  if (seq !== overviewSeq || seen !== recoveryEpoch) {
    overviewBusy = false;
    return;
  }
  if (!overviewShape(body)) {
    overviewBusy = false;
    markFailed(word("load_failed"));
    return;
  }
  lastAt = body.at;
  const first = !storeGet("foil.last");
  if (first && body.at) storeSet("foil.seen", dayAgo(body.at));
  const wanted = prepareSeen(body.at);
  const sinceMismatch = Boolean(wanted && wanted !== body.changes.since && !again && !first);
  const lede = document.querySelector("#lede");
  const recoverable = lede.dataset.recover === "home";
  const refusedPage = lede.textContent === word("refused_page") || lede.textContent === "This machine refused the page.";
  if (recoverable || refusedPage || !painted()) {
    lede.textContent = LEDE;
    lede.hidden = true;
    delete lede.dataset.recover;
  }
  const questions = cardsFrom(body.goals);
  showTotals(body.goals);
  showSince(body.changes);
  showNeeds(questions, body.approvals);
  if (!keep && !drafting()) showQuestions(questions);
  showApprovals(body.approvals);
  showGoals(body.goals, body.finished_more);
  paintedAt = body.at;
  if (!document.hidden) storeSet("foil.last", body.at);
  openCard();
  overviewBusy = false;
  if (sinceMismatch) {
    load(true);
    return;
  }
  if (overviewAgain) {
    overviewAgain = false;
    load();
  }
}

async function loadHome(again) {
  if (homeBusy) {
    homeAgain = true;
    return;
  }
  homeBusy = true;
  const seq = ++homeSeq;
  let response;
  try {
    response = await fetchTimed("/v1/home");
  } catch {
    homeBusy = false;
    await message("#lede", "unreachable");
    if (overviewSeq && loadedModule) {
      loadedModule.stale(
        ["#thread", "#plan", "#watches", "#modes"].map((id) => document.querySelector(id))
      );
    }
    return;
  }
  if (seq !== homeSeq) {
    homeBusy = false;
    return;
  }
  if (response.status === 401) {
    homeBusy = false;
    noteRecovery();
    await message("#lede", "refused");
    return;
  }
  if (!response.ok) {
    homeBusy = false;
    return;
  }
  let body;
  try {
    body = await response.json();
  } catch {
    body = null;
  }
  homeBusy = false;
  if (seq !== homeSeq) return;
  if (!homeShape(body)) {
    failBox(document.querySelector("#thread"), word("load_failed"));
    failBox(document.querySelector("#plan"), word("load_failed"));
    failBox(document.querySelector("#watches"), word("load_failed"));
    failBox(document.querySelector("#modes"), word("load_failed"));
    return;
  }
  showWorking(body.working);
  showPlan(body.log);
  showWatches(body.watches);
  showModes(body.modes);
  showMessages(body.messages);
  if (body.working.running) scheduleHome();
  if (homeAgain) {
    homeAgain = false;
    loadHome();
  }
}

let homeTimer = 0;
function scheduleHome() {
  if (homeTimer) return;
  homeTimer = window.setTimeout(() => {
    homeTimer = 0;
    loadHome();
  }, 2000);
}

async function post(path, payload) {
  let response;
  try {
    response = await fetch(path, {
      method: "POST",
      headers: headers({ "Content-Type": "application/json" }),
      body: JSON.stringify(payload),
    });
  } catch (error) {
    error.offline = true;
    throw error;
  }
  if (!response.ok) throw await readError(response);
  return response.json();
}

async function reply(row, text, card) {
  try {
    await post("/v1/answer", {
      project: row.project,
      fleet: row.fleet,
      id: row.id,
      text,
    });
    const box = card && card.querySelector("textarea");
    if (box) {
      box.value = "";
      box.blur();
    }
    await load();
    if (card && card.isConnected) line(card, word("answered"));
  } catch (error) {
    if (failed(error)) {
      await message("#lede", "unreachable");
      return;
    }
    if (error.status === 401) {
      noteRecovery();
      await message("#lede", "refused");
      return;
    }
    line(card, error.message, "quiet");
  }
}

function showRefusal(node, error) {
  line(node, error.message, "quiet");
  if (!error.diff) return;
  line(node, "before: " + error.diff.before, "quiet");
  line(node, "now: " + error.diff.now, "quiet");
  line(node, "after: " + error.diff.after, "quiet");
}

async function act(row, button, node) {
  const card = row.card;
  if (card.confirm && !window.confirm(card.label + "?")) return;
  const path = card.route === "control" ? "/v1/control" : "/v1/act";
  const payload = { id: row.id };
  if (card.confirm) payload.confirm = true;
  button.disabled = true;
  try {
    await post(path, payload);
    cardRefused.delete(row.id);
    acted.add(row.id);
    button.textContent = "Done.";
  } catch (error) {
    button.disabled = false;
    button.textContent = card.label;
    if (failed(error)) {
      await message("#lede", "unreachable");
      return;
    }
    if (error.status === 401) {
      noteRecovery();
      await message("#lede", "refused");
      return;
    }
    cardRefused.set(row.id, error);
    showRefusal(node, error);
  }
}

document.querySelector("#say").addEventListener("submit", async (event) => {
  event.preventDefault();
  const field = document.querySelector("#message");
  const note = document.querySelector("#say-error");
  note.textContent = "";
  try {
    await post("/v1/send", { text: field.value });
    field.value = "";
    await loadHome();
  } catch (error) {
    if (failed(error)) {
      await message("#lede", "unreachable");
      return;
    }
    if (error.status === 401) {
      noteRecovery();
      await message("#lede", "refused");
      return;
    }
    note.textContent = error.message;
  }
});

document.querySelector("#since-got-it").addEventListener("click", () => {
  if (lastAt) storeSet("foil.seen", lastAt);
  document.querySelector("#since-you-left").hidden = true;
  sinceOpen = false;
});

function sameKey(left, right) {
  if (left.length !== right.length) return false;
  for (let index = 0; index < left.length; index += 1) {
    if (left[index] !== right[index]) return false;
  }
  return true;
}

function keyBytes(text) {
  const padded = text + "=".repeat((4 - (text.length % 4)) % 4);
  const raw = atob(padded.replace(/-/g, "+").replace(/_/g, "/"));
  const bytes = new Uint8Array(raw.length);
  for (let index = 0; index < raw.length; index += 1) bytes[index] = raw.charCodeAt(index);
  return bytes;
}

let pushKey = "";

async function loadNotify() {
  let response;
  try {
    response = await fetch("/v1/push", { headers: headers() });
  } catch {
    await message("#notify-note", "unreachable");
    return;
  }
  if (response.status === 401) {
    noteRecovery();
    await message("#lede", "refused");
    return;
  }
  if (!response.ok) return;
  const body = await response.json();
  pushKey = body.publicKey || "";
  for (const box of document.querySelectorAll("#notify input")) {
    box.checked = Boolean(body.kinds[box.dataset.kind]);
    box.dataset.saved = box.checked ? "on" : "off";
    box.addEventListener("change", () => saveKind(box));
  }
  const on = Object.values(body.kinds).some(Boolean);
  const again = new URLSearchParams(location.search).get("again") === "1";
  if (
    !again &&
    !body.subscribed &&
    on &&
    "Notification" in window &&
    Notification.permission === "granted"
  ) {
    subscribe(body.publicKey);
  }
}

let kindQueue = Promise.resolve();

function saveKind(box) {
  const wanted = box.checked;
  kindQueue = kindQueue.then(() => writeKind(box, wanted));
}

async function writeKind(box, wanted) {
  const note = document.querySelector("#notify-note");
  box.checked = wanted;
  try {
    await post("/v1/push/settings", { [box.dataset.kind]: wanted });
    box.dataset.saved = wanted ? "on" : "off";
    if (wanted) await subscribe(pushKey);
  } catch (error) {
    box.checked = box.dataset.saved === "on";
    if (failed(error)) {
      await message("#notify-note", "unreachable");
      return;
    }
    if (error.status === 401) {
      noteRecovery();
      await message("#lede", "refused");
      return;
    }
    note.textContent = error.message;
  }
}

async function subscribe(publicKey) {
  const note = document.querySelector("#notify-note");
  if (!("serviceWorker" in navigator) || !("PushManager" in window) || !publicKey) {
    note.textContent = "This browser has no push. The switch is saved.";
    return;
  }
  try {
    const registration = await navigator.serviceWorker.ready;
    const wanted = keyBytes(publicKey);
    let subscription = await registration.pushManager.getSubscription();
    const current = subscription && subscription.options && subscription.options.applicationServerKey;
    if (subscription && current && !sameKey(new Uint8Array(current), wanted)) {
      await subscription.unsubscribe();
      subscription = null;
    }
    if (!subscription) {
      subscription = await registration.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: wanted,
      });
    }
    const json = subscription.toJSON();
    await post("/v1/push", {
      endpoint: json.endpoint,
      p256dh: json.keys.p256dh,
      auth: json.keys.auth,
    });
  } catch (error) {
    if (failed(error)) {
      await message("#notify-note", "unreachable");
      return;
    }
    if (error.status === 401) {
      noteRecovery();
      await message("#lede", "refused");
      return;
    }
    note.textContent = "This browser did not subscribe. The switch is saved.";
  }
}

let opened = "";
let openSeq = 0;
let highlighted = null;

async function openCard() {
  const box = document.querySelector("#opened");
  const card = new URLSearchParams(location.search).get("card") || "";
  if (!card || card.includes("..") || !/^[A-Za-z0-9][A-Za-z0-9./_-]{0,400}$/.test(card)) {
    box.replaceChildren();
    opened = "";
    return;
  }
  const node = document.querySelector("#questions [data-card=\"" + CSS.escape(card) + "\"]");
  if (node) {
    openSeq += 1;
    if (opened !== card) node.scrollIntoView({ block: "nearest" });
    box.replaceChildren();
    if (highlighted && highlighted !== node) highlighted.removeAttribute("aria-current");
    highlighted = node;
    node.setAttribute("aria-current", "true");
    opened = card;
    return;
  }
  const seq = ++openSeq;
  let response;
  try {
    response = await fetch("/v1/push/card?id=" + encodeURIComponent(card), {
      headers: headers(),
    });
  } catch {
    if (seq !== openSeq) return;
    await message("#lede", "unreachable");
    return;
  }
  if (seq !== openSeq) return;
  if (response.status === 401) {
    noteRecovery();
    await message("#lede", "refused");
    return;
  }
  if (response.status === 404) {
    if (seq !== openSeq) return;
    box.replaceChildren();
    line(box, "That card is gone.", "quiet");
    opened = card;
    return;
  }
  if (!response.ok) {
    if (seq !== openSeq) return;
    box.replaceChildren();
    line(box, word("refused_page"), "quiet");
    opened = card;
    return;
  }
  let label = "";
  try {
    const body = await response.json();
    if (body && typeof body.label === "string") label = body.label;
  } catch {
    label = "";
  }
  if (seq !== openSeq) return;
  box.replaceChildren();
  if (!label) {
    line(box, word("refused_page"), "quiet");
    opened = card;
    return;
  }
  const article = document.createElement("article");
  article.className = "card";
  article.dataset.card = card;
  article.setAttribute("aria-current", "true");
  line(article, label);
  box.append(article);
  opened = card;
}

function scheduleEvent() {
  if (document.hidden) return;
  if (eventTimer) window.clearTimeout(eventTimer);
  eventTimer = window.setTimeout(() => {
    eventTimer = 0;
    reloadOpen();
  }, 1000);
}

function reloadOpen() {
  const panel = currentPanel();
  if (panel === "home-panel") load();
  else loadHome();
}

function startTick() {
  stopTick();
  tickTimer = window.setInterval(() => {
    if (!document.hidden) reloadOpen();
  }, 60000);
}

function stopTick() {
  if (tickTimer) window.clearInterval(tickTimer);
  tickTimer = 0;
  if (eventTimer) window.clearTimeout(eventTimer);
  eventTimer = 0;
}

document.addEventListener("visibilitychange", () => {
  if (document.hidden) {
    stopTick();
    return;
  }
  prepareSeen(lastAt);
  reloadOpen();
  startTick();
});

function boot(mod) {
  MARKS = mod.MARKS;
  applyLang = mod.applyLang;
  duration = mod.duration;
  relative = mod.relative;
  word = mod.word;
  applyLang(navigator.language || "en");
  window.loadHome = load;
  window.loadConversation = loadHome;
  paintChrome();
  showPanel();
  window.addEventListener("hashchange", switchPanel);
  load();
  loadNotify();
  startTick();
  if (token && "serviceWorker" in navigator && "caches" in window) {
    const worker = "sw.js?token=" + encodeURIComponent(token);
    caches
      .open("foil-bridge-1")
      .then((cache) => cache.add("/offline?token=" + encodeURIComponent(token)))
      .then(() => navigator.serviceWorker.register(worker))
      .catch(() => {});
  }
  if (token && "EventSource" in window) {
    const source = new EventSource("/v1/events?token=" + encodeURIComponent(token));
    source.onmessage = () => scheduleEvent();
  }
  recover();
}

import("./words.js?token=" + encodeURIComponent(token)).then(boot);
