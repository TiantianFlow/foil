// A fleet button is in the HTML before fleet.js runs. A tap in that gap is
// kept and replayed once the module has bound its listeners.
(function () {
  const queue = [];
  window.__foilTapQueue = queue;
  document.addEventListener(
    "click",
    function (event) {
      if (document.documentElement.dataset.fleetBound === "1") return;
      const node = event.target;
      if (!(node instanceof Element)) return;
      const button = node.closest("[data-act], [data-answer], [data-send]");
      if (!button || button.disabled) return;
      queue.push(button);
    },
    true,
  );
})();
