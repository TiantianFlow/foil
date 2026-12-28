const token = new URLSearchParams(location.search).get("token") || "";
let word = (code, vars) => {
  const fallback = {
    choose_range: "Choose a line range.",
    add_sentence: "Add a sentence.",
    could_not_send: "Could not send.",
    sent_to: "Sent to " + ((vars && vars.to) || ""),
  };
  return fallback[code] || code;
};
const wordsReady = import("./words.js?token=" + encodeURIComponent(token))
  .then((module) => {
    word = (code, vars) => module.word(code, vars);
  })
  .catch(() => {});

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

async function message(target, kind) {
  let module;
  try {
    module = await recover();
  } catch {
    return;
  }
  module[kind](target);
}

function headers() {
  return {
    Authorization: "Bearer " + token,
    "Content-Type": "application/json",
  };
}

function mark(items, start, end) {
  const first = Number(start.value);
  const last = Number(end.value);
  items.forEach((item, index) => {
    const line = index + 1;
    const on = Number.isInteger(first) && Number.isInteger(last) && line >= first && line <= last;
    item.classList.toggle("picked", on);
  });
}

async function send(box, note) {
  await wordsReady;
  const start = Number(box.querySelector("[data-start]").value);
  const end = Number(box.querySelector("[data-end]").value);
  const text = box.querySelector("textarea").value;
  if (!Number.isInteger(start) || !Number.isInteger(end) || start < 1 || end < start) {
    note.textContent = word("choose_range");
    return;
  }
  if (!text.trim()) {
    note.textContent = word("add_sentence");
    return;
  }
  let response;
  try {
    response = await fetch("/v1/quote", {
      method: "POST",
      headers: headers(),
      body: JSON.stringify({
        project: box.dataset.project,
        fleet: box.dataset.fleet,
        path: box.dataset.path,
        start,
        end,
        text,
      }),
    });
  } catch {
    await message(note, "unreachable");
    return;
  }
  let body = {};
  try {
    body = await response.json();
  } catch {
    body = {};
  }
  if (response.status === 401) {
    await message("#lede", "refused");
    return;
  }
  if (!response.ok) {
    note.textContent = body.error || word("could_not_send");
    return;
  }
  note.textContent = word("sent_to", { to: body.to });
  box.querySelector("textarea").value = "";
}

for (const box of document.querySelectorAll("[data-quote]")) {
  const items = [...box.querySelectorAll("ol.pick li")];
  const start = box.querySelector("[data-start]");
  const end = box.querySelector("[data-end]");
  const note = box.querySelector("[data-note]");
  let anchor = 1;
  items.forEach((item, index) => {
    item.addEventListener("click", (event) => {
      const line = index + 1;
      if (event.shiftKey) {
        start.value = String(Math.min(anchor, line));
        end.value = String(Math.max(anchor, line));
      } else {
        anchor = line;
        start.value = String(line);
        end.value = String(line);
      }
      mark(items, start, end);
    });
  });
  start.addEventListener("input", () => mark(items, start, end));
  end.addEventListener("input", () => mark(items, start, end));
  box.querySelector("form").addEventListener("submit", (event) => {
    event.preventDefault();
    note.textContent = "";
    send(box, note);
  });
}

// Warm the fetch now, after the listeners above are bound.
recover();
