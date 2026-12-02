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

function releaseMint() {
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
    button.addEventListener("click", async () => {
      let response;
      try {
        response = await fetch(
          "/v1/devices/" + encodeURIComponent(row.id) + "/revoke",
          { method: "POST", headers: headers() },
        );
      } catch {
        unreachable("#lede");
        return;
      }
      if (response.status === 401) {
        refused("#lede");
        return;
      }
      if (response.ok) {
        try {
          await loadDevices();
        } catch (error) {
          deskFailure(error);
        }
      }
    });
    item.append(name, button);
    list.append(item);
  }
}

async function loadDevices() {
  const rows = await readJSON("/v1/devices");
  if (
    !Array.isArray(rows) ||
    rows.some(
      (row) =>
        !row ||
        typeof row !== "object" ||
        !textField(row.id) ||
        typeof row.created !== "string"
    )
  ) {
    throw unusable(200);
  }
  showDevices(rows);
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

document.querySelector("#mint").addEventListener("click", async () => {
  let response;
  try {
    response = await fetch("/v1/pairing", { method: "POST", headers: headers() });
  } catch {
    unreachable("#lede");
    return;
  }
  if (response.status === 401) {
    refused("#lede");
    return;
  }
  if (!response.ok) return;
  const body = await response.json();
  const code = document.querySelector("#code");
  code.hidden = false;
  code.textContent = body.code;
  const note = document.querySelector("#pair-note");
  note.hidden = false;
  const image = document.querySelector("#qr");
  const clock = new Date(body.expires * 1000).toLocaleTimeString([], {
    hour: "numeric",
    minute: "2-digit",
  });
  if (body.url) {
    image.hidden = false;
    image.src =
      "/v1/pairing/" + encodeURIComponent(body.code) + "/qr.svg?token=" + encodeURIComponent(token);
    image.alt = "The pairing address";
    note.textContent = "Open this on the phone. It works once, until " + clock + ".";
  } else {
    image.hidden = true;
    note.textContent =
      "Run tailscale serve, then show a code again. This one still works once, until " +
      clock +
      ".";
  }
});

loadSession()
  .catch(deskFailure)
  .finally(releaseMint);
loadDevices().catch(deskFailure);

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
