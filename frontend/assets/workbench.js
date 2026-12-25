"use strict";

const byId = (id) => document.getElementById(id);
const form = byId("query-form");
const question = byId("question");
const provider = byId("provider");
const run = byId("run");
const inspectQuery = byId("inspect-query");
const entries = new Map();
let nextEntryId = 0;
let pending = false;
const narrowLayout = matchMedia("(max-width: 650px)");
const numbers = new Intl.NumberFormat(undefined, { maximumSignificantDigits: 21 });
const formatNumber = (value) => numbers.format(value);
const clarificationLabels = new Map([
  ["units_sold", "Units sold"], ["item_revenue", "Sales revenue"],
  ["customer_spend", "Total spending"], ["receipt_count", "Number of receipts"],
]);

function formatColumn(name) {
  return name.replaceAll("_", " ").replace(/([a-z0-9])([A-Z])/g, "$1 $2")
    .replace(/\s+/g, " ").trim().replace(/^./, (letter) => letter.toUpperCase()) || name;
}

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function setPanel(name, open) {
  const panel = byId(name);
  const toggle = byId(`toggle-${name}`);
  if (!open && panel.contains(document.activeElement)) toggle.focus({ preventScroll: true });
  panel.inert = !open;
  panel.closest(".panel-slot").dataset.open = String(open);
  toggle.setAttribute("aria-expanded", String(open));
}

for (const name of ["sidebar", "inspector"]) {
  const toggle = byId(`toggle-${name}`);
  const panel = byId(name);
  const slot = panel.closest(".panel-slot");
  const heading = byId(name === "inspector" ? "inspector-heading" : "history-heading");
  const stacked = name === "sidebar" ? narrowLayout : matchMedia("(max-width: 1050px)");
  let revealFrame;

  function followReveal() {
    if (panel.inert || document.activeElement !== heading || !stacked.matches) return;
    // Follow a short inspector reveal, or keep the heading in view for a tall panel.
    const target = name === "inspector" && slot.clientHeight <= innerHeight / 2 ? slot : heading;
    target.scrollIntoView({ block: "nearest", behavior: "instant" });
    if (slot.getAnimations().some(animation => animation.transitionProperty === "grid-template-rows")) {
      revealFrame = requestAnimationFrame(followReveal);
    }
  }

  toggle.addEventListener("click", () => {
    cancelAnimationFrame(revealFrame);
    const open = toggle.getAttribute("aria-expanded") === "false";
    setPanel(name, open);
    if (open) {
      heading.focus({ preventScroll: stacked.matches });
      followReveal();
    }
  });
  panel.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      toggle.focus();
      setPanel(name, false);
    }
  });
}

setPanel("sidebar", !narrowLayout.matches);
narrowLayout.addEventListener("change", ({ matches }) => setPanel("sidebar", !matches));

byId("sidebar").querySelector(".new-query").addEventListener("click", (event) => {
  event.preventDefault();
  if (narrowLayout.matches) setPanel("sidebar", false);
  question.focus();
});

for (const example of byId("examples").querySelectorAll("button")) {
  example.addEventListener("click", () => {
    question.value = example.textContent;
    question.setCustomValidity("");
    question.focus();
  });
}

function addEntry(text, selectedProvider) {
  const id = String(++nextEntryId);
  const label = text.length > 72 ? `${text.slice(0, 71)}…` : text;
  const article = element("article", undefined, "entry");
  const heading = element("h3", text);
  heading.id = `question-${id}`;
  heading.tabIndex = -1;
  article.setAttribute("aria-labelledby", heading.id);
  const output = element("div", undefined, "entry-output");
  article.append(heading, output);
  byId("entries").prepend(article);
  byId("empty-results").hidden = true;

  const link = element("a", label);
  link.href = `#${heading.id}`;
  link.addEventListener("click", (event) => {
    event.preventDefault();
    showEntry(entry);
  });
  const item = element("li");
  item.append(link);
  byId("query-nav").prepend(item);
  updateSessionNav();

  if (!entries.size) {
    inspectQuery.replaceChildren();
    inspectQuery.disabled = false;
  }
  const option = element("option", label);
  option.value = id;
  inspectQuery.prepend(option);
  inspectQuery.value = id;

  const entry = { id, text, provider: selectedProvider, heading, article, item, option, output, result: null };
  entries.set(id, entry);
  updateSelection();
  return entry;
}

function updateSessionNav() {
  const nav = byId("query-nav");
  nav.hidden = !nav.querySelector("li:not([hidden])");
  byId("session-heading").hidden = nav.hidden;
}

function updateSelection() {
  const selected = entries.get(inspectQuery.value);
  for (const entry of entries.values()) {
    const link = entry.item.firstElementChild;
    if (entry === selected) link.setAttribute("aria-current", "true");
    else link.removeAttribute("aria-current");
  }
  for (const button of byId("saved-queries").querySelectorAll(".history-open")) {
    if (button.parentElement.dataset.historyId === selected?.historyId) button.setAttribute("aria-current", "true");
    else button.removeAttribute("aria-current");
  }
}

function showEntry(entry) {
  inspectQuery.value = entry.id;
  updateSelection();
  updateInspector();
  if (narrowLayout.matches) setPanel("sidebar", false);
  entry.heading.focus();
}

function removeEntry(entry) {
  entry.chart?.destroy();
  entry.article.remove();
  entry.item.remove();
  entry.option.remove();
  entries.delete(entry.id);
  if (!entries.size) {
    inspectQuery.append(element("option", "No queries yet"));
    inspectQuery.disabled = true;
    byId("empty-results").hidden = false;
  }
  updateSessionNav();
  updateSelection();
  updateInspector();
}

inspectQuery.addEventListener("change", () => {
  updateSelection();
  updateInspector();
});

function renderTable(entry, columns, rows, target) {
  const region = element("div", undefined, "table-region");
  region.setAttribute("role", "region");
  region.setAttribute("aria-label", `Result table for question ${entry.id}`);
  region.tabIndex = 0;
  const table = element("table");
  table.setAttribute("aria-labelledby", entry.heading.id);
  const header = table.createTHead().insertRow();
  for (const [index, name] of columns.entries()) {
    const cell = element("th", formatColumn(name));
    cell.scope = "col";
    if (rows.every((row) => typeof row[index] === "number")) cell.className = "numeric";
    header.append(cell);
  }
  const body = table.createTBody();
  for (const row of rows) {
    const line = body.insertRow();
    for (const value of row) {
      const cell = line.insertCell();
      cell.textContent = value === null ? "NULL" : typeof value === "number" ? formatNumber(value) : String(value);
      if (value === null) cell.className = "null";
      if (typeof value === "number") cell.className = "numeric";
    }
  }
  region.append(table);
  target.append(region);
}

function renderResult(entry, result, choice) {
  const output = entry.output;
  output.replaceChildren();

  if (result.clarification) {
    const { prompt, options } = result.clarification;
    const label = element("p", prompt, "status");
    label.id = `clarification-${entry.id}`;
    if (result.error) output.append(element("p", result.error, "status-error"));
    const choices = element("div", undefined, "choices");
    choices.setAttribute("role", "group");
    choices.setAttribute("aria-labelledby", label.id);
    for (const option of options) {
      const button = element("button", clarificationLabels.get(option.id) ?? option.label);
      button.type = "button";
      button.setAttribute("aria-disabled", String(pending));
      button.addEventListener("click", () => submit(entry, option));
      choices.append(button);
    }
    output.append(label, choices);
    return prompt;
  }

  if (choice) output.append(element("p", `Ranking by ${clarificationLabels.get(choice.id)?.toLowerCase() ?? choice.label ?? choice.id}`, "selected-choice"));
  const details = executionDetails(result);
  const metadata = [
    details.providers && `Actual provider: ${details.providers}`,
    details.retrieval && `Retrieval: ${details.retrieval}`,
  ].filter(Boolean);
  if (metadata.length) output.append(element("p", metadata.join(" · "), "metadata"));

  if (!result.success) {
    const error = result.error || "The query could not be completed.";
    output.append(element("p", error, "status-error"));
    return error;
  }

  const rows = result.rows ?? [];
  const status = rows.length ? `${formatNumber(rows.length)} ${rows.length === 1 ? "row" : "rows"} returned` : "No rows returned";
  output.append(element("p", status, "status-success"));
  if (result.truncated) {
    output.append(element("p", "Result truncated. Refine your question to narrow the results.", "status-warning"));
  }
  if (result.explanation) output.append(element("p", result.explanation));
  const metricsCoverRow = renderAnalytics(entry, result);
  if (result.columns?.length) {
    const exportButton = element("button", result.truncated ? "Export visible rows (CSV)" : "Export CSV");
    exportButton.type = "button";
    exportButton.addEventListener("click", () => downloadCsv(result));
    output.append(exportButton);
  }
  if (rows.length) {
    const target = metricsCoverRow ? detailGroup("Result table") : output;
    renderTable(entry, result.columns ?? [], rows, target);
    if (metricsCoverRow) output.append(target);
  }
  return result.truncated ? `${status}. Result truncated.` : status;
}

function setPending(value) {
  pending = value;
  updateHistoryControls();
  run.setAttribute("aria-disabled", String(value || historyBusy));
  for (const button of document.querySelectorAll(".choices button")) {
    button.setAttribute("aria-disabled", String(value || historyBusy));
  }
}

async function requestQuery(entry, choice) {
  const payload = { question: entry.text };
  if (entry.provider) payload.provider = entry.provider;
  if (choice) payload.clarification_choice = choice.id;
  try {
    const response = await fetch("/query", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-QueryMind-History": "save" },
      body: JSON.stringify(payload),
    });
    if (!response.ok) {
      return { error: response.status === 422 ? "Check the question and provider, then try again." : "The query service could not complete the request. Try again." };
    }
    entry.historyId = response.headers.get("X-QueryMind-History-Id");
    entry.historyNotSaved = response.headers.has("X-QueryMind-History-Status");
    return await response.json();
  } catch {
    return { error: "Could not read the query response. Try again." };
  }
}

async function submit(entry, choice) {
  if (pending || historyBusy) return;
  setPending(true);
  const moveFocus = choice && entry.output.contains(document.activeElement);
  if (moveFocus) entry.heading.focus();
  entry.chart?.destroy();
  entry.chart = null;
  entry.result = null;
  entry.output.setAttribute("aria-busy", "true");
  entry.output.replaceChildren(element("p", "Running query…", "status"));
  byId("announcement").textContent = "Running query.";
  if (inspectQuery.value === entry.id) updateInspector();

  try {
    entry.result = await requestQuery(entry, choice);
    byId("announcement").textContent = renderResult(entry, entry.result, choice);
    if (entry.historyNotSaved) {
      const message = "This result could not be saved to history.";
      entry.output.append(element("p", message, "status-warning"));
      byId("announcement").textContent += ` ${message}`;
    }
    if (inspectQuery.value === entry.id) updateInspector();
    if (entry.historyId) await refreshHistory();
  } finally {
    entry.output.removeAttribute("aria-busy");
    setPending(false);
  }
}

question.addEventListener("input", () => question.setCustomValidity(""));
form.addEventListener("submit", (event) => {
  event.preventDefault();
  if (pending || historyBusy) return;
  const text = question.value.trim();
  if (!text) {
    question.setCustomValidity("Enter a question.");
    question.reportValidity();
    return;
  }
  const entry = addEntry(text, provider.value);
  question.value = "";
  submit(entry);
});
