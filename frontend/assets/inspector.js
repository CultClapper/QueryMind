"use strict";

const providerNames = new Map([["groq", "Groq"], ["gemini", "Gemini"], ["fake", "Fake"]]);
const retrievalNames = { keyword: "Keyword (BM25)", semantic: "Semantic", hybrid: "Hybrid" };

function providerName(provider) {
  return providerNames.get(provider) ?? provider;
}

function executionDetails(result) {
  const calls = result.model_usage?.provider_calls ?? [];
  return {
    providers: [...new Set(calls.map((call) =>
      `${providerName(call.provider)}${call.error_code ? " (failed)" : ""}`))].join(" → "),
    retrieval: retrievalNames[result.retrieval?.mode],
  };
}

function definitions(pairs) {
  const list = element("dl");
  for (const [label, value] of pairs) {
    if (value !== undefined && value !== null && value !== "") {
      list.append(element("dt", label), element("dd", String(value)));
    }
  }
  return list;
}

function detailGroup(title, ...content) {
  const group = element("details", undefined, "inspector-group");
  group.append(element("summary", title), ...content);
  return group;
}

function textList(values) {
  const list = element("ul");
  for (const value of values) list.append(element("li", value));
  return list;
}

function retrievalGroup(retrieval) {
  const tables = Object.entries(retrieval.context.tables);
  const content = [definitions([
    ["Retrieval mode", retrievalNames[retrieval.mode]],
    ["Tables selected", tables.length],
  ])];

  for (const [name, table] of tables) {
    const scores = definitions([
      ["Rank score", retrieval.table_scores[name]],
      ["BM25 score", retrieval.keyword_scores[name]],
      ["Semantic score", retrieval.semantic_scores[name]],
      ["Selection reasons", retrieval.selection_reasons[name]?.join(", ")],
      ["Columns", table.columns.map((column) => column.name).join(", ")],
      ["Foreign keys", table.foreign_keys.map((key) => `${key.from_column} → ${key.table}.${key.column}`).join(", ")],
    ]);
    content.push(detailGroup(name, scores));
  }
  if (retrieval.fk_paths.length) {
    content.push(element("h3", "Foreign-key paths"), textList(retrieval.fk_paths.map((path) => path.join(" → "))));
  }
  return detailGroup("Schema retrieval", ...content);
}

function intentGroup(intent, guidance) {
  const content = [];
  if (intent) {
    content.push(definitions([
      ["Predicted intent", intent.label.replaceAll("_", " ")],
      ["Classifier score", `${(intent.confidence * 100).toFixed(1)}%`],
      ["Advisory", intent.advisory ? "Yes" : "No"],
    ]));
  }
  if (guidance?.length) content.push(element("h3", "Applied rules"), textList(guidance));
  return detailGroup("Intent and guidance", ...content);
}

function reviewGroup({ review, attempts }) {
  const content = [definitions([
    ["SQL attempts", attempts],
    ["Semantic review", review?.status.replaceAll("_", " ")],
    ["Semantic checks", review?.checks],
    ["Corrections", review?.corrections.length],
    ["Correction sequence", review?.corrections.join(" → ")],
  ])];
  if (review?.issues.length) content.push(element("h3", "Review issues"), textList(review.issues));
  return detailGroup("SQL checks and corrections", ...content);
}

function providerGroup(usage) {
  const calls = usage.provider_calls ?? [];
  const hasTokens = (key) => calls.some((call) => call.usage[key] != null);
  const content = [definitions([
    ["Model calls", usage.llm_calls],
    ["Fallback used", usage.fallback_used ? "Yes" : "No"],
    ["Total model time", `${Math.round(usage.llm_time_ms)} ms`],
    ["Reported input tokens", hasTokens("prompt_tokens") ? usage.prompt_tokens : undefined],
    ["Reported output tokens", hasTokens("completion_tokens") ? usage.completion_tokens : undefined],
  ])];

  for (const [index, call] of calls.entries()) {
    const details = definitions([
      ["Reported model", call.model],
      ["Outcome", call.error_code ?? "Completed"],
      ["HTTP attempts", call.http_attempts],
      ["Latency", `${Math.round(call.latency_ms)} ms`],
      ["Input tokens", call.usage.prompt_tokens],
      ["Output tokens", call.usage.completion_tokens],
    ]);
    content.push(detailGroup(`Call ${index + 1} · ${providerName(call.provider)}`, details));
  }
  return detailGroup("Provider activity", ...content);
}

function updateInspector() {
  const entry = entries.get(inspectQuery.value);
  const target = byId("inspect-details");
  const result = entry?.result;
  if (!result) {
    target.replaceChildren(element("p", entry ? "Query running…" : "Execution details will appear after you run a query."));
    return;
  }
  if (result.clarification) {
    target.replaceChildren(element("p", "Waiting for a clarification choice."));
    return;
  }

  target.replaceChildren();
  const status = result.success ? "Query completed" : "Query failed";
  target.append(element("p", status, result.success ? "status-success" : "status-error"));
  if (result.success && result.sql) {
    const sql = detailGroup("Executed SQL", element("pre", result.sql));
    sql.open = true;
    target.append(sql);
  }
  if (result.retrieval) target.append(retrievalGroup(result.retrieval));
  if (result.intent || result.guidance?.length) target.append(intentGroup(result.intent, result.guidance));
  if (result.review || result.attempts) target.append(reviewGroup(result));
  if (result.model_usage) target.append(providerGroup(result.model_usage));
  if (target.childElementCount === 1) target.append(element("p", "No execution details for this question."));
}
