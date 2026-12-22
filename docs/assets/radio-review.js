// Keep every passage in the static page. Selecting a report traces its evidence
// through the example without filtering the collection or recalculating totals.
(() => {
  const diagram = document.getElementById("radio-review");
  if (!diagram) return;

  const sources = diagram.querySelectorAll("[data-source]");
  function trace(report) {
    for (const item of diagram.querySelectorAll("[data-passage], [data-search]")) {
      item.hidden = (item.dataset.passage || item.dataset.search) !== report;
    }
    for (const row of sources) {
      const active = row.dataset.source === report;
      row.classList.toggle("om-traced", active);
      row.querySelector("button").setAttribute("aria-pressed", String(active));
    }
    for (const item of diagram.querySelectorAll("[data-support]")) {
      item.classList.toggle("om-traced", item.dataset.support.includes(report));
    }
  }

  for (const row of sources) {
    const cell = row.firstElementChild;
    const button = document.createElement("button");
    button.type = "button";
    button.className = "om-source";
    button.textContent = cell.textContent;
    button.setAttribute("aria-label", "Trace report " + cell.textContent);
    button.addEventListener("click", () => trace(row.dataset.source));
    cell.replaceChildren(button);
  }
  trace("B");
})();
