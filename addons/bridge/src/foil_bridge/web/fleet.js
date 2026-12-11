const token = new URLSearchParams(location.search).get("token") || "";
const { failed, refused, unreachable } = await import(
  "./recover.js?token=" + encodeURIComponent(token)
);
const root = document.querySelector("#controls");
const seen = new Set();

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

function report(error) {
  if (failed(error)) {
    unreachable("#lede");
    return;
  }
  if (error.status === 401) {
    refused("#lede");
    return;
  }
  const note = document.querySelector("#control-error");
  if (note) note.textContent = error.message || "This machine refused the page.";
}

async function merge(button) {
  const id = button.dataset.act;
  if (!id || seen.has(id)) return;
  seen.add(id);
  button.disabled = true;
  try {
    await post("/v1/act", { id });
    button.textContent = "Merged.";
    button.disabled = true;
    line(button.parentElement, "The merge ran. The master records it.", "quiet");
  } catch (error) {
    seen.delete(id);
    button.disabled = false;
    report(error);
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
    after();
  } catch (error) {
    seen.delete(id);
    button.disabled = false;
    report(error);
  }
}

function goal() {
  const button = document.querySelector("#show-goal");
  const text = document.querySelector("#fleet-goal");
  if (!button || !text) return;
  if (text.scrollHeight > text.clientHeight + 1) button.hidden = false;
  button.addEventListener("click", () => {
    const open = text.classList.toggle("open");
    button.setAttribute("aria-expanded", open ? "true" : "false");
    button.textContent = open ? "Hide full goal" : "Show full goal";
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

goal();
