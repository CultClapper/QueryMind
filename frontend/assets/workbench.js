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

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function setPanel(name, open) {
  byId(name).hidden = !open;
  byId(`toggle-${name}`).setAttribute("aria-expanded", String(open));
}

for (const name of ["sidebar", "inspector"]) {
  const toggle = byId(`toggle-${name}`);
  toggle.addEventListener("click", () => {
    const open = byId(name).hidden;
    setPanel(name, open);
    if (open && name === "inspector") byId("inspector-heading").focus();
  });
  byId(name).addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      setPanel(name, false);
      toggle.focus();
    }
  });
}

if (matchMedia("(max-width: 650px)").matches) setPanel("sidebar", false);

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
  const item = element("li");
  item.append(link);
  byId("query-nav").prepend(item);
  item.dataset.entryId = id;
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
  return entry;
}

function updateSessionNav() {
  const nav = byId("query-nav");
  nav.hidden = !nav.querySelector("li:not([hidden])");
  byId("session-heading").hidden = nav.hidden;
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
  updateInspector();
}

inspectQuery.addEventListener("change", updateInspector);

function renderTable(entry, columns, rows) {
  const region = element("div", undefined, "table-region");
  region.setAttribute("role", "region");
  region.setAttribute("aria-label", `Result table for question ${entry.id}`);
  region.tabIndex = 0;
  const table = element("table");
  table.setAttribute("aria-labelledby", entry.heading.id);
  const header = table.createTHead().insertRow();
  for (const [index, name] of columns.entries()) {
    const cell = element("th", name);
    cell.scope = "col";
    if (rows.every((row) => typeof row[index] === "number")) cell.className = "numeric";
    header.append(cell);
  }
  const body = table.createTBody();
  for (const row of rows) {
    const line = body.insertRow();
    for (const value of row) {
      const cell = line.insertCell();
      cell.textContent = value === null ? "NULL" : String(value);
      if (value === null) cell.className = "null";
      if (typeof value === "number") cell.className = "numeric";
    }
  }
  region.append(table);
  entry.output.append(region);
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
      const button = element("button", option.label);
      button.type = "button";
      button.setAttribute("aria-disabled", String(pending));
      button.addEventListener("click", () => submit(entry, option));
      choices.append(button);
    }
    output.append(label, choices);
    return prompt;
  }

  if (choice) output.append(element("p", choice.label, "selected-choice"));
  const details = executionDetails(result);
  const metadata = [
    details.providers && `Provider: ${details.providers}`,
    details.retrieval && `Retrieval: ${details.retrieval}`,
  ].filter(Boolean);
  if (metadata.length) output.append(element("p", metadata.join(" · "), "metadata"));

  if (!result.success) {
    const error = result.error || "The query could not be completed.";
    output.append(element("p", error, "status-error"));
    return error;
  }

  const rows = result.rows ?? [];
  const status = rows.length ? `${rows.length} ${rows.length === 1 ? "row" : "rows"} returned` : "No rows returned";
  output.append(element("p", status, "status-success"));
  if (result.truncated) {
    output.append(element("p", "Result truncated. Refine your question to narrow the results.", "status-warning"));
  }
  if (result.explanation) output.append(element("p", result.explanation));
  renderAnalytics(entry, result);
  if (result.columns?.length) {
    const exportButton = element("button", result.truncated ? "Export visible rows (CSV)" : "Export CSV");
    exportButton.type = "button";
    exportButton.addEventListener("click", () => downloadCsv(result));
    output.append(exportButton);
  }
  if (rows.length) renderTable(entry, result.columns ?? [], rows);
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
