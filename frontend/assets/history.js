"use strict";

const savedQueries = byId("saved-queries");
const historyStatus = byId("history-status");
const clearHistory = byId("clear-history");
const clearDialog = byId("clear-dialog");
let historyBusy = false;
let historyRefresh = 0;

function updateHistoryControls() {
  for (const button of [clearHistory, ...savedQueries.querySelectorAll("button")]) {
    button.setAttribute("aria-disabled", String(pending || historyBusy));
  }
}

function setHistoryBusy(value) {
  historyBusy = value;
  setPending(pending);
}

function historyEntry(id) {
  return [...entries.values()].find((entry) => entry.historyId === id);
}

function formatHistoryDate(timestamp) {
  return new Date(timestamp).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
}

function renderHistory(records) {
  const savedIds = new Set(records.map(({ id }) => String(id)));
  for (const entry of entries.values()) {
    entry.item.hidden = savedIds.has(entry.historyId);
  }
  updateSessionNav();

  const list = records.map((record) => {
    const id = String(record.id);
    const label = record.question.length > 72 ? `${record.question.slice(0, 72)}…` : record.question;
    const item = element("li", undefined, "history-item");
    item.dataset.historyId = id;
    const open = element("button", label, "history-open");
    const time = element("time", formatHistoryDate(record.created_at));
    time.dateTime = record.created_at;
    open.type = "button";
    open.append(time);
    open.addEventListener("click", () => restoreHistory(id));

    const remove = element("button", "Delete", "history-delete");
    remove.type = "button";
    remove.setAttribute("aria-label", `Delete saved query: ${label}`);
    remove.addEventListener("click", () => deleteHistory(id));
    item.append(open, remove);
    return item;
  });
  savedQueries.replaceChildren(...list);
  historyStatus.textContent = records.length ? "" : "No saved queries yet.";
  clearHistory.hidden = records.length === 0;
  updateHistoryControls();
}

async function refreshHistory() {
  const refresh = ++historyRefresh;
  try {
    const response = await fetch("/history", { cache: "no-store" });
    if (!response.ok) throw new Error();
    const records = await response.json();
    if (refresh === historyRefresh) {
      const hadFocus = savedQueries.contains(document.activeElement);
      renderHistory(records);
      if (hadFocus) byId("history-heading").focus();
    }
  } catch {
    if (refresh === historyRefresh) historyStatus.textContent = "Could not load saved queries.";
  }
}

async function restoreHistory(id) {
  if (historyBusy || pending) return;
  const existing = historyEntry(id);
  if (existing) {
    showHistoryEntry(existing);
    return;
  }
  setHistoryBusy(true);
  historyStatus.textContent = "Restoring saved query…";
  try {
    const response = await fetch(`/history/${id}`, { cache: "no-store" });
    if (response.status === 404) {
      await refreshHistory();
      historyStatus.textContent = "That saved query is no longer available.";
      return;
    }
    if (!response.ok) throw new Error();
    const result = await response.json();
    const choice = response.headers.get("X-QueryMind-Clarification");
    const entry = addEntry(result.question, "");
    entry.historyId = id;
    entry.result = result;
    entry.item.hidden = true;
    updateSessionNav();
    renderResult(entry, result, choice ? { label: `Clarification choice: ${choice.replaceAll("_", " ")}` } : null);
    showHistoryEntry(entry);
    historyStatus.textContent = "";
  } catch {
    historyStatus.textContent = "Could not restore that saved query.";
  } finally {
    setHistoryBusy(false);
  }
}

function showHistoryEntry(entry) {
  inspectQuery.value = entry.id;
  updateInspector();
  if (matchMedia("(max-width: 650px)").matches) setPanel("sidebar", false);
  entry.heading.focus();
  entry.heading.scrollIntoView({ block: "nearest" });
  byId("announcement").textContent = "Saved query restored.";
}

async function deleteHistory(id) {
  if (historyBusy || pending) return;
  setHistoryBusy(true);
  const clearAll = id === undefined;
  try {
    const response = await fetch(clearAll ? "/history" : `/history/${id}`, { method: "DELETE" });
    if (!response.ok) throw new Error();
    for (const entry of entries.values()) {
      if (clearAll ? entry.historyId : entry.historyId === id) removeEntry(entry);
    }
    if (clearAll) renderHistory([]);
    else {
      [...savedQueries.children].find((item) => item.dataset.historyId === id)?.remove();
      const empty = !savedQueries.childElementCount;
      clearHistory.hidden = empty;
      historyStatus.textContent = empty ? "No saved queries yet." : "";
    }
    byId("history-heading").focus();
    byId("announcement").textContent = clearAll ? "Saved queries cleared." : "Saved query deleted.";
  } catch {
    historyStatus.textContent = clearAll ? "Could not clear saved queries." : "Could not delete that saved query.";
  } finally {
    setHistoryBusy(false);
  }
}

clearHistory.addEventListener("click", () => {
  if (historyBusy || pending) return;
  clearDialog.returnValue = "";
  clearDialog.showModal();
});
clearDialog.addEventListener("close", () => {
  if (clearDialog.returnValue === "clear") deleteHistory();
});
refreshHistory();
