const token = new URLSearchParams(location.search).get("token") || "";
const { failed, recover, refused, unreachable } = await import(
  "./recover.js?token=" + encodeURIComponent(token)
);

function headers(extra) {
  const result = { Authorization: "Bearer " + token };
  if (extra) Object.assign(result, extra);
  return result;
}

async function readJSON(path) {
  let response;
  try {
    response = await fetch(path, { headers: headers() });
  } catch (error) {
    error.offline = true;
    throw error;
  }
  if (response.status === 401) {
    const error = new Error(String(response.status));
    error.status = 401;
    throw error;
  }
  if (!response.ok) {
    const error = new Error(String(response.status));
    error.status = response.status;
    throw error;
  }
  try {
    return await response.json();
  } catch (error) {
    error.status = response.status;
    throw error;
  }
}

function enableMint() {
  const mint = document.querySelector("#mint");
  if (!mint.hidden) mint.disabled = false;
}

function unusable(status) {
  const error = new Error("unusable");
  error.status = status;
  return error;
}

function textField(value) {
  return typeof value === "string" && value !== "";
}

function deskFailure(error) {
  if (failed(error)) unreachable("#lede");
  else if (error && error.status === 401) refused("#lede");
  else if (error && error.status) {
    recover("#lede", "This machine refused the page.");
  }
}

const UNVERIFIED = "The result could not be verified.";

function noteOn(item, text) {
  let line = item.querySelector(".refused");
  if (!line) {
    line = document.createElement("span");
    line.className = "refused";
    item.append(line);
  }
  line.textContent = text;
}

const DEVICE_ID = /^[0-9a-f]{16}$/;

function deviceRows(rows) {
  if (
    !Array.isArray(rows) ||
    !rows.every(
      (row) =>
        row !== null &&
        typeof row === "object" &&
        textField(row.id) &&
        typeof row.created === "string" &&
        DEVICE_ID.test(row.id),
    )
  ) {
    return null;
  }
  return rows;
}

function showDevices(rows) {
  const list = document.querySelector("#devices");
  list.replaceChildren();
  if (!rows.length) {
    const item = document.createElement("li");
    item.textContent = "None yet.";
    list.append(item);
    return;
  }
  for (const row of rows) {
    const item = document.createElement("li");
    const name = document.createElement("span");
    name.textContent = row.id;
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = "Revoke";
    button.addEventListener("click", () => revokeDevice(row.id, item));
    const again = document.createElement("button");
    again.type = "button";
    again.textContent = "Try again";
    again.hidden = true;
    again.addEventListener("click", () => reloadDevices(item));
    item.append(name, button, again);
    list.append(item);
  }
}

function keepRecovery(item) {
  if (item && !item.isConnected) item = null;
  const list = document.querySelector("#devices");
  if (!item) {
    list.replaceChildren();
    item = document.createElement("li");
    const again = document.createElement("button");
    again.type = "button";
    again.textContent = "Try again";
    again.hidden = true;
    again.addEventListener("click", () => reloadDevices(item));
    item.append(again);
    list.append(item);
  }
  noteOn(item, UNVERIFIED);
  item.querySelector("button:last-of-type").hidden = false;
  // The row keeps the newest-read note. The lede keeps the page recovery
  // for the same read, and a session line stays on #session.
  recover("#lede", "This machine refused the page.");
}

let deviceRead = 0;
let deviceFailed = 0;
let deviceShown = 0;

async function reloadDevices(item) {
  const generation = ++deviceRead;
  const renderFailure = () => {
    if (generation !== deviceRead || generation < deviceShown) return;
    deviceFailed = generation;
    keepRecovery(item);
  };
  try {
    const response = await fetch("/v1/devices", { headers: headers() });
    if (response.status === 401) {
      if (generation !== deviceRead || generation < deviceShown) return;
      deviceFailed = generation;
      refused("#lede");
      if (item && item.isConnected) {
        noteOn(item, UNVERIFIED);
        const again = item.querySelector("button:last-of-type");
        if (again) again.hidden = false;
      }
      return;
    }
    if (!response.ok) {
      renderFailure();
      return;
    }
    let parsed;
    try {
      parsed = await response.json();
    } catch {
      renderFailure();
      return;
    }
    const rows = deviceRows(parsed);
    if (rows === null) {
      renderFailure();
      return;
    }
    // A stale failure never renders. A stale success renders only when the
    // newest read has already failed and nothing newer has succeeded.
    const stale = generation !== deviceRead;
    if (stale && (deviceFailed !== deviceRead || generation < deviceShown)) return;
    if (generation < deviceShown) return;
    deviceShown = generation;
    showDevices(rows);
  } catch {
    if (generation === deviceRead) {
      unreachable("#lede");
      renderFailure();
    }
  }
}

async function revokeDevice(id, item) {
  const button = item.querySelector("button");
  if (button.disabled) return;
  button.disabled = true;
  let response;
  try {
    response = await fetch("/v1/devices/" + encodeURIComponent(id) + "/revoke", {
      method: "POST",
      headers: headers(),
    });
  } catch {
    button.disabled = false;
    unreachable("#lede");
    noteOn(item, UNVERIFIED);
    item.querySelector("button:last-of-type").hidden = false;
    return;
  }
  if (response.status === 401) {
    button.disabled = false;
    refused("#lede");
    return;
  }
  if (response.status === 403 || response.status === 404) {
    button.disabled = false;
    noteOn(item, "The device wasn't revoked");
    return;
  }
  if (!response.ok) {
    button.disabled = false;
    noteOn(item, UNVERIFIED);
    item.querySelector("button:last-of-type").hidden = false;
    return;
  }
  await reloadDevices(item);
}

async function loadDevices() {
  await reloadDevices(null);
}

async function loadSession() {
  const session = await readJSON("/v1/session");
  if (!session || (session.kind !== "desk" && session.kind !== "device")) {
    throw unusable(200);
  }
  if (session.kind === "device" && !textField(session.id)) throw unusable(200);
  if (session.kind === "desk") return;
  document.querySelector("#mint").hidden = true;
  document.querySelector("#pair").hidden = true;
  const status = document.querySelector("#session");
  status.hidden = false;
  status.textContent = "Paired with this machine.";
}

let retireTimer = 0;
let minting = false;
let mintGesture = 0;

function clearCode() {
  window.clearTimeout(retireTimer);
  const code = document.querySelector("#code");
  code.hidden = true;
  code.textContent = "";
  const image = document.querySelector("#qr");
  image.hidden = true;
  image.removeAttribute("src");
  image.alt = "";
}

function retire(note, clock) {
  clearCode();
  const button = document.querySelector("#mint");
  button.textContent = "Show a new code";
  note.hidden = false;
  note.textContent = "This code expired at " + clock + ".";
}

function wholeSeconds(value) {
  return typeof value === "number" && Number.isInteger(value) && value >= 0;
}

const CODE = /^[2-9A-HJ-NP-Z]{8}$/;

function usableMint(body) {
  return (
    body !== null &&
    typeof body === "object" &&
    typeof body.code === "string" &&
    CODE.test(body.code) &&
    (body.url === undefined || typeof body.url === "string") &&
    wholeSeconds(body.expires) &&
    wholeSeconds(body.remaining)
  );
}

function showMinted(body) {
  window.clearTimeout(retireTimer);
  const code = document.querySelector("#code");
  const note = document.querySelector("#pair-note");
  const image = document.querySelector("#qr");
  const button = document.querySelector("#mint");
  const clock = new Date(body.expires * 1000).toLocaleTimeString([], {
    hour: "numeric",
    minute: "2-digit",
  });
  // The countdown starts when this response arrives. Date, Age, and the
  // browser clock do not change it; no-store only keeps a cache from replaying it.
  const started = performance.now();
  if (!(body.remaining > 0)) {
    retire(note, clock);
    return;
  }
  button.textContent = "Show a code";
  code.hidden = false;
  code.textContent = body.code;
  note.hidden = false;
  if (body.url) {
    image.hidden = false;
    image.src =
      "/v1/pairing/" + encodeURIComponent(body.code) + "/qr.svg?token=" + encodeURIComponent(token);
    image.alt = "The pairing address";
    note.textContent = "Open this on the phone. It works once, until " + clock + ".";
  } else {
    image.hidden = true;
    image.removeAttribute("src");
    note.textContent =
      "Run tailscale serve, then show a code again. This one still works once, until " +
      clock +
      ".";
  }
  retireTimer = window.setTimeout(
    () => retire(note, clock),
    Math.max(0, body.remaining * 1000 - (performance.now() - started)),
  );
}

function unverifiedMint() {
  clearCode();
  const note = document.querySelector("#pair-note");
  note.hidden = false;
  note.textContent = UNVERIFIED;
  document.querySelector("#pair-retry").hidden = false;
}

function finishMint(button) {
  minting = false;
  button.disabled = false;
}

document.querySelector("#pair-retry").addEventListener("click", () => {
  location.reload();
});

document.querySelector("#mint").addEventListener("click", async (event) => {
  if (minting || event.detail > 1) return;
  const gesture = ++mintGesture;
  minting = true;
  const button = document.querySelector("#mint");
  button.disabled = true;
  document.querySelector("#pair-retry").hidden = true;
  const note = document.querySelector("#pair-note");
  let response;
  try {
    response = await fetch("/v1/pairing", { method: "POST", headers: headers() });
  } catch {
    if (gesture === mintGesture) {
      unreachable("#lede");
      unverifiedMint();
    }
    finishMint(button);
    return;
  }
  if (gesture !== mintGesture) {
    finishMint(button);
    return;
  }
  if (response.status === 401) {
    clearCode();
    refused("#lede");
    finishMint(button);
    return;
  }
  if (response.status === 403) {
    clearCode();
    note.hidden = false;
    note.textContent = "No new code was made. Try again";
    finishMint(button);
    return;
  }
  if (!response.ok) {
    unverifiedMint();
    finishMint(button);
    return;
  }
  let body;
  try {
    body = await response.json();
  } catch {
    unverifiedMint();
    finishMint(button);
    return;
  }
  if (!usableMint(body)) {
    unverifiedMint();
    finishMint(button);
    return;
  }
  showMinted(body);
  finishMint(button);
});

loadSession()
  .catch(deskFailure)
  .finally(enableMint);
loadDevices();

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
  source.onmessage = (event) => {
    let body;
    try {
      body = JSON.parse(event.data);
    } catch {
      return;
    }
    const line = document.querySelector("#changed");
    if (!line || !body.id) return;
    if (body.id === "*") {
      line.textContent = "Several files changed.";
      return;
    }
    const item = "/v1/items/" + body.id.split("/").map(encodeURIComponent).join("/");
    fetch(item, { headers: headers() })
      .then((response) => (response.ok ? response.json() : null))
      .then((row) => {
        if (row && row.id) line.textContent = "Updated " + row.id;
      })
      .catch(() => {});
  };
}
