const token = new URLSearchParams(location.search).get("token") || "";

// The fetch starts here but is not awaited: a top-level await would hold the
// listeners below until recover.js arrived, and a tap in that window is lost.
// A failed fetch is retried on the next use, so a page opened offline heals.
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
const HOME_SECTIONS = ["#questions", "#fleets", "#plan", "#watches", "#modes"];

const PANELS = {
  "#fleets": "home-panel",
  "#conversation": "conversation-panel",
  "#more": "more-panel",
};
let restore = "";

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

function markLoading() {
  const keep = drafting();
  for (const id of HOME_SECTIONS) {
    if (keep && id === "#questions") continue;
    const box = document.querySelector(id);
    box.replaceChildren();
    line(box, "Loading.", "quiet loading");
  }
  const count = document.querySelector("#fleet-count");
  if (count) count.textContent = "Loading.";
  const needs = document.querySelector("#needs-you");
  if (needs) needs.textContent = "Loading.";
  const list = document.querySelector("#thread");
  list.replaceChildren();
  const item = document.createElement("li");
  item.textContent = "Loading.";
  list.append(item);
}

function recoveryRow(tag) {
  const wrap = document.createElement(tag);
  wrap.className = "recovery";
  const row = tag === "li" ? document.createElement("span") : document.createElement("p");
  row.className = "quiet";
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = "Try again";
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

// Content a person can still read: everything but a recovery note or a
// placeholder that was never content.
function kept(box) {
  return [...box.children].some(
    (node) => !node.classList.contains("recovery") && !node.classList.contains("loading")
  );
}

function failBox(box, text) {
  if (kept(box)) {
    // Keep what was drawn, as historical, and show the recovery above it.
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
  const count = document.querySelector("#fleet-count");
  if (count) count.textContent = "";
  const needs = document.querySelector("#needs-you");
  if (needs) failBox(needs, text);
  failBox(document.querySelector("#thread"), text);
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

function questionLink(row) {
  const anchor = document.createElement("a");
  const target = "projects/" + row.project + "/fleets/" + row.fleet;
  anchor.href =
    "/evidence?" + new URLSearchParams({ target, token }).toString() + "#q-" + row.id;
  anchor.className = "tap ask";
  anchor.textContent = row.ask || row.id;
  return anchor;
}

function showQuestions(rows) {
  const box = document.querySelector("#questions");
  box.replaceChildren();
  if (!rows.length) {
    line(box, "None.", "quiet");
    return;
  }
  for (const row of rows) {
    const card = document.createElement("article");
    card.className = "card";
    card.dataset.card = "q/" + row.project + "/" + row.fleet + "/" + row.id;
    line(card, row.fleet ? row.project + " / " + row.fleet : row.project, "who");
    if (row.state === "open" && row.fleet) card.append(questionLink(row));
    else line(card, row.ask || row.id);
    if (row.why) line(card, row.why, "quiet");
    if (row.recommended) line(card, "Recommended: " + row.recommended, "quiet");
    for (const item of row.links || []) linkFor(card, item);
    if (row.state === "answered") {
      line(card, "answered, waiting for lead");
      if (row.answer) line(card, row.answer);
    } else {
      for (const option of row.options || []) {
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = option;
        button.addEventListener("click", () => reply(row, option, card));
        card.append(button);
      }
      const words = document.createElement("textarea");
      words.rows = 2;
      words.id = "words-" + row.project + "-" + row.fleet + "-" + row.id;
      const label = document.createElement("label");
      label.htmlFor = words.id;
      label.textContent = "Or reply in words";
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = "Send this reply";
      button.addEventListener("click", () => reply(row, words.value, card));
      card.append(label, words, button);
    }
    box.append(card);
  }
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

function fleetHref(row) {
  const query = new URLSearchParams({ target: row.target, token });
  return "/evidence?" + query.toString();
}

function evidenceHref(target) {
  return "/evidence?" + new URLSearchParams({ target, token }).toString();
}

function showNeeds(node, rows, summary) {
  node.replaceChildren();
  const waiting = rows.filter((row) => row.waiting);
  if (!waiting.length) {
    line(node, "Nothing needs you.");
    return;
  }
  const total = (summary && summary.questions) || 0;
  if (total) {
    const label = total === 1 ? "1 question" : total + " questions";
    line(node, "Needs you  " + label);
  } else {
    line(node, "Needs you");
  }
  const ask = rows.filter((row) => row.questions > 0)[0] || waiting[0];
  const detail = document.createElement("p");
  detail.className = "needs-ask";
  const fleetName = document.createElement("span");
  fleetName.className = "quiet";
  fleetName.textContent = ask.fleet + " · ";
  detail.append(fleetName);
  if (ask.questions > 0 && ask.id) {
    detail.append(
      questionLink({ project: ask.project, fleet: ask.fleet, id: ask.id, ask: ask.reason })
    );
  } else {
    detail.append(document.createTextNode(ask.reason || ask.headline));
  }
  node.append(detail);
}

function showFleets(groups, summary) {
  const box = document.querySelector("#fleets");
  box.replaceChildren();
  const rows = (summary && summary.fleets) || [];
  const count = document.querySelector("#fleet-count");
  const needs = document.querySelector("#needs-you");
  if (count) count.textContent = rows.length === 1 ? "1 fleet" : rows.length + " fleets";
  if (needs) showNeeds(needs, rows, summary);
  if (!groups.length) {
    line(box, "No fleet.", "quiet");
    return;
  }
  const shown = new Map(rows.map((row) => [row.project + "/" + row.fleet, row]));
  for (const group of groups) {
    const head = document.createElement("p");
    head.className = "who";
    const project = document.createElement("a");
    project.href = evidenceHref("projects/" + group.project);
    project.className = "tap";
    project.textContent = group.project;
    head.append(project);
    box.append(head);
    const list = document.createElement("ul");
    list.className = "fleets";
    for (const item of group.fleets) {
      const row = shown.get(group.project + "/" + item.fleet) || {
        ...item,
        project: group.project,
        state: "State unavailable",
        headline: "State unavailable",
        mark: "○",
        reason: item.title || "",
      };
      const cell = document.createElement("li");
      const anchor = document.createElement("a");
      anchor.href = fleetHref(row);
      anchor.className = "row";
      anchor.setAttribute("aria-label", group.project + " " + row.fleet + " " + row.headline);
      const name = document.createElement("span");
      name.className = "fleet-name";
      name.textContent = row.fleet;
      const mark = document.createElement("span");
      mark.className = "state-mark";
      mark.dataset.state = row.headline;
      mark.textContent = row.mark + " " + row.headline;
      anchor.append(name, mark);
      if (row.reason) {
        const reason = document.createElement("span");
        reason.className = "fleet-reason";
        reason.textContent = row.reason;
        anchor.append(reason);
      }
      cell.append(anchor);
      list.append(cell);
    }
    box.append(list);
  }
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
    await load();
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
    await load();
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
    const error = httpError(response, body.error || "This machine refused the page.");
    error.diff = body.diff || null;
    return error;
  } catch {
    return httpError(response, "This machine refused the page.");
  }
}

const LEDE = "The conversation with the master on this machine.";
let loadSeq = 0;
let recoveryEpoch = 0;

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

function questionEntry(row) {
  if (!isObject(row) || !strings(row, ["project", "id"])) return false;
  if (!optionalString(row, "fleet") || !optionalString(row, "ask")) return false;
  if (!optionalString(row, "why") || !optionalString(row, "recommended")) return false;
  if (!optionalString(row, "state") || !optionalString(row, "answer")) return false;
  if (!links(row.links)) return false;
  if (row.options !== undefined && !stringList(row.options)) return false;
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
  if (body.summary !== undefined && !summaryView(body.summary)) return false;
  return true;
}

function summaryRow(row) {
  if (!isObject(row) || !strings(row, ["fleet", "project", "state", "headline"])) return false;
  if (!optionalString(row, "reason") || !optionalString(row, "next")) return false;
  if (typeof row.waiting !== "boolean") return false;
  if (typeof row.questions !== "number" || typeof row.merge !== "boolean") return false;
  if (row.mark !== undefined && typeof row.mark !== "string") return false;
  if (!optionalString(row, "id")) return false;
  if (!Array.isArray(row.seats)) return false;
  return row.seats.every((seat) => isObject(seat) && strings(seat, ["name", "template", "state"]));
}

function summaryView(summary) {
  if (!isObject(summary) || !Array.isArray(summary.fleets)) return false;
  if (typeof summary.questions !== "number") return false;
  return summary.fleets.every(summaryRow);
}

function painted() {
  return HOME_SECTIONS.some((id) => kept(document.querySelector(id)));
}

const STALE = [
  "#questions",
  "#fleets",
  "#plan",
  "#watches",
  "#modes",
  "#thread",
];

// Called only after `message` loaded recover.js, so the mark is synchronous
// and the read that calls it keeps its newest-read guard.
function markStale() {
  loadedModule.stale(STALE.map((id) => document.querySelector(id)));
}

async function load(again) {
  const seq = ++loadSeq;
  const seen = recoveryEpoch;
  const keep = drafting();
  if (again || !painted()) markLoading();
  let response;
  try {
    response = await fetch("/v1/home", { headers: headers() });
  } catch {
    if (seq !== loadSeq || seen !== recoveryEpoch) return;
    await message("#lede", "unreachable");
    if (seq !== loadSeq || seen !== recoveryEpoch) return;
    document.querySelector("#lede").dataset.recover = "home";
    markStale();
    return;
  }
  if (seq !== loadSeq || seen !== recoveryEpoch) return;
  if (response.status === 401) {
    noteRecovery();
    // A newer read may paint while recover.js loads. It wins.
    const now = recoveryEpoch;
    await message("#lede", "refused");
    if (seq !== loadSeq || now !== recoveryEpoch) return;
    markFailed("This machine refused the page.");
    return;
  }
  if (!response.ok) {
    document.querySelector("#lede").textContent = "This machine refused the page.";
    markFailed("This machine refused the page.");
    return;
  }
  let body;
  try {
    body = await response.json();
  } catch {
    body = null;
  }
  if (seq !== loadSeq || seen !== recoveryEpoch) return;
  if (!homeShape(body)) {
    markFailed("The result could not be loaded.");
    return;
  }
  const lede = document.querySelector("#lede");
  const recoverable = lede.dataset.recover === "home";
  const refusedPage = lede.textContent === "This machine refused the page.";
  if (recoverable || refusedPage || !painted()) {
    lede.textContent = LEDE;
    delete lede.dataset.recover;
  }
  showWorking(body.working);
  showFleets(body.fleets, body.summary);
  showPlan(body.log);
  showWatches(body.watches);
  showModes(body.modes);
  if (!keep && !drafting()) showQuestions(body.questions);
  showMessages(body.messages);
  openCard();
  if (body.working.running) schedule();
}

let timer = 0;
function schedule() {
  if (timer) return;
  timer = window.setTimeout(() => {
    timer = 0;
    load();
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
    await load();
    if (card && card.isConnected) line(card, "answered, waiting for lead");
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
    await load();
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
    line(box, "This machine refused the page.", "quiet");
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
    line(box, "This machine refused the page.", "quiet");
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

window.loadHome = load;
showPanel();
window.addEventListener("hashchange", switchPanel);
load();
loadNotify();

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
  source.onmessage = () => load();
}

// Warm the fetch now, after every listener above is bound.
recover();
