export const REFUSED =
  "This machine refused the page. Open the Bridge desk on the computer running Foil and ask for a new code.";
export const UNREACHABLE = "This machine can't be reached. Check Tailscale.";

export function recover(target, message) {
  const node = typeof target === "string" ? document.querySelector(target) : target;
  if (!node) return;
  node.hidden = false;
  node.textContent = message;
  delete node.dataset.recover;
  if (node.querySelector("[data-try-again]")) return;
  const again = document.createElement("button");
  again.type = "button";
  again.dataset.tryAgain = "";
  again.textContent = "Try again";
  again.addEventListener("click", () => {
    const next = new URL(location.href);
    next.searchParams.set("again", "1");
    location.assign(next);
  });
  node.append(document.createElement("br"), again);
}

export function refused(target) {
  recover(target, REFUSED);
}

export function unreachable(target) {
  recover(target, UNREACHABLE);
}

export function failed(error) {
  return Boolean(error) && error.offline === true;
}

export function stale(sections) {
  for (const section of sections) {
    if (section.querySelector("[data-stale]")) continue;
    if (!section.children.length) continue;
    const mark = document.createElement("p");
    mark.className = "quiet";
    mark.dataset.stale = "";
    mark.textContent = "Stale. The machine could not be reached.";
    section.prepend(mark);
  }
}
