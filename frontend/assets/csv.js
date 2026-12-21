"use strict";

function csvCell(value) {
  if (value === null) return '""';
  const text = String(value);
  // Protect text without turning genuine numeric values into spreadsheet text.
  const formula = typeof value === "string" &&
    (/^[\t\r\n]/.test(text) || /^[=+\-@＝＋－＠]/u.test(text.replace(/^[\s\p{Cc}\p{Cf}]+/u, "")));
  return `"${formula ? "'" : ""}${text.replaceAll('"', '""')}"`;
}

function formatCsv(columns, rows) {
  return [columns, ...rows].map((row) => row.map(csvCell).join(",")).join("\r\n") + "\r\n";
}

function downloadCsv(result) {
  const blob = new Blob(["\ufeff", formatCsv(result.columns, result.rows ?? [])], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = result.truncated ? "querymind-results-truncated.csv" : "querymind-results.csv";
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
