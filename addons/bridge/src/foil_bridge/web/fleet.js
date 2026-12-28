const token = new URLSearchParams(location.search).get("token") || "";
const root = document.querySelector("#controls");
const seen = new Set();
let word = (code) => String(code || "");
let wordsReady = import("./words.js?token=" + encodeURIComponent(token))
  .then((module) => {
    word = (code, vars) => module.word(code, vars);
  })
  .catch(() => {});

// The fetch starts here but is not awaited: a top-level await would leave the
// buttons below unbound until recover.js arrived, and a tap is lost. A failed
// fetch is retried on the next use.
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

async function message(target, kind) {
  let module;
  try {
    module = await recover();
  } catch {
    return;
  }
  module[kind](target);
}

function failed(error) {
  return Boolean(error) && error.offline === true;
}

function headers() {
  const result = { Authorization: "Bearer " + token };
  return result;
}

async function readError(response) {
  const error = new Error("");
  error.status = response.status;
  try {
    const body = await response.json();
    if (body && typeof body.error === "string") error.message = body.error;
  } catch {
    error.message = "";
  }
  return error;
}

async function post(path, payload) {
  let response;
  try {
    response = await fetch(path, {
      method: "POST",
      headers: Object.assign(headers(), { "Content-Type": "application/json" }),
      body: JSON.stringify(payload),
    });
  } catch (error) {
    error.offline = true;
    throw error;
  }
  if (!response.ok) throw await readError(response);
  return response.json();
}

function line(parent, text, className) {
  const node = document.createElement("p");
  if (className) node.className = className;
  node.textContent = text;
  parent.append(node);
  return node;
}

function typed() {
  if (location.hash.startsWith("#q-")) return false;
  for (const box of document.querySelectorAll("textarea")) {
    if (box.value) return true;
  }
  return false;
}

function after() {
  if (typed()) return;
  location.assign(location.pathname + location.search);
}

async function report(error) {
  if (failed(error)) {
    await message("#lede", "unreachable");
    return;
  }
  if (error.status === 401) {
    await message("#lede", "refused");
    return;
  }
  return error.message || "This machine refused the page.";
}

// A refusal belongs at the control that was tapped, not behind a door. The
// row already carries one line for its target, so the refusal replaces that
// line instead of adding one: the row keeps its height above the dock.
function beside(button, text) {
  const row = button.parentElement;
  const note = row.querySelector("p");
  if (!note) return;
  if (note.dataset.target === undefined) {
    note.dataset.target = note.textContent;
    // A wider fallback font can wrap the target onto a second line. The
    // refusal is often one line, so hold the height the row already had.
    const held = note.getBoundingClientRect().height;
    if (held) note.style.minHeight = held + "px";
  }
  note.dataset.error = "yes";
  note.setAttribute("role", "status");
  note.textContent = text;
}

function restore(row) {
  const note = row.querySelector("p[data-error]");
  if (!note) return;
  note.textContent = note.dataset.target || "";
  note.style.minHeight = "";
  delete note.dataset.error;
  note.removeAttribute("role");
}

async function merge(button) {
  const id = button.dataset.act;
  if (!id || seen.has(id)) return;
  seen.add(id);
  button.disabled = true;
  restore(button.parentElement);
  try {
    await post("/v1/act", { id });
    button.textContent = "Merged.";
    button.disabled = true;
    line(button.parentElement, "The merge ran. The master records it.", "quiet");
  } catch (error) {
    seen.delete(id);
    button.disabled = false;
    const said = await report(error);
    if (said) beside(button, said);
  }
}

async function answer(button, text) {
  const id = button.dataset.answer || button.dataset.send;
  if (!id || !text || !root || seen.has(id)) return;
  seen.add(id);
  button.disabled = true;
  try {
    await post("/v1/answer", {
      project: root.dataset.project,
      fleet: root.dataset.fleet,
      id,
      text,
    });
    button.textContent = "Answered.";
    answered(button);
    after();
  } catch (error) {
    seen.delete(id);
    button.disabled = false;
    const said = await report(error);
    if (said) beside(button, said);
  }
}

// An answered card keeps its answer and loses every way to answer again.
function answered(button) {
  const card = button.closest(".fleet-question");
  if (!card) return;
  for (const node of card.querySelectorAll(".reply")) node.remove();
  for (const node of card.querySelectorAll("[data-answer], [data-send]")) node.remove();
  const note = document.createElement("p");
  note.dataset.answered = "yes";
  note.textContent = word("answered") === "answered"
    ? "Answered, waiting for the lead"
    : word("answered");
  card.append(note);
}

function goal() {
  const button = document.querySelector("#show-goal");
  const text = document.querySelector("#fleet-goal");
  if (!button || !text) return;
  if (text.scrollHeight > text.clientHeight + 1) button.hidden = false;
  button.addEventListener("click", () => {
    const open = text.classList.toggle("open");
    button.setAttribute("aria-expanded", open ? "true" : "false");
    const hide = word("hide_full_goal");
    const show = word("show_full_goal");
    button.textContent = open
      ? (hide === "hide_full_goal" ? "Hide full goal" : hide)
      : (show === "show_full_goal" ? "Show full goal" : show);
  });
}

for (const button of document.querySelectorAll("[data-act]")) {
  button.addEventListener("click", () => merge(button));
}

for (const button of document.querySelectorAll("[data-answer]")) {
  button.addEventListener("click", () => answer(button, button.dataset.text || ""));
}

for (const button of document.querySelectorAll("[data-send]")) {
  button.addEventListener("click", () => {
    const box = document.querySelector("#reply-" + CSS.escape(button.dataset.send || ""));
    answer(button, box ? box.value : "");
  });
}

document.documentElement.dataset.fleetBound = "1";
const queued = window.__foilTapQueue;
if (queued) {
  window.__foilTapQueue = [];
  for (const button of queued) {
    if (button.isConnected) button.click();
  }
}

function localClock(stamp) {
  const date = new Date(stamp);
  if (Number.isNaN(date.getTime())) return stamp;
  const hh = String(date.getHours()).padStart(2, "0");
  const mm = String(date.getMinutes()).padStart(2, "0");
  return hh + ":" + mm;
}

function paintTimelineTimes() {
  for (const node of document.querySelectorAll("#timeline time[datetime]")) {
    const stamp = node.getAttribute("datetime") || "";
    if (stamp) node.textContent = localClock(stamp);
  }
}

function timelineDays() {
  const list = document.querySelector("#timeline-list");
  if (!list) return;
  paintTimelineTimes();
  const items = [...list.querySelectorAll("li[data-time]")];
  if (!items.length) return;
  const groups = [];
  let current = "";
  for (const item of items) {
    const stamp = item.dataset.time || "";
    const day = stamp ? new Date(stamp).toLocaleDateString() : "";
    if (day !== current) {
      current = day;
      groups.push({ day, items: [] });
    }
    groups[groups.length - 1].items.push(item);
  }
  list.replaceChildren();
  for (const group of groups) {
    const wrap = document.createElement("li");
    wrap.className = "timeline-day";
    const heading = document.createElement("p");
    heading.className = "quiet";
    heading.textContent = group.day;
    const inner = document.createElement("ol");
    for (const item of group.items) inner.append(item);
    wrap.append(heading, inner);
    list.append(wrap);
  }
}

wordsReady.then(() => {
  goal();
  timelineDays();
});

// Warm the fetch now, after every listener above is bound.
recover();
