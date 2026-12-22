"use strict";

const MAX_CHART_ROWS = 20;
const MAX_METRICS = 4;
const DAY_MS = 86400000;

function isMeasure(column, value) {
  const name = column.replace(/([a-z0-9])([A-Z])/g, "$1 $2");
  return !/\b(?:id|identifier)$/i.test(name.trim()) &&
    Number.isFinite(value) && (!Number.isInteger(value) || Number.isSafeInteger(value));
}

function dateInDays(label) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(label)) return null;
  const time = Date.parse(label);
  if (!Number.isFinite(time) || new Date(time).toISOString().slice(0, 10) !== label) return null;
  return time / DAY_MS;
}

function selectAnalytics({ columns, rows, truncated }) {
  if (truncated || !columns?.length || !rows?.length) return null;
  if (rows.length === 1) {
    const metrics = columns.flatMap((column, index) =>
      isMeasure(column, rows[0][index]) ? [[column, rows[0][index]]] : []);
    return metrics.length && metrics.length <= MAX_METRICS ? { metrics } : null;
  }

  if (columns.length !== 2 || rows.length > MAX_CHART_ROWS) return null;
  const measure = [0, 1].find((index) => rows.every((row) => isMeasure(columns[index], row[index])));
  if (measure === undefined) return null;
  const category = 1 - measure;
  const labels = rows.map((row) => row[category]);
  if (!labels.every((label) => typeof label === "string" && label.trim()) ||
      new Set(labels.map((label) => label.trim())).size !== labels.length) return null;

  const values = rows.map((row) => row[measure]);
  const dates = labels.map(dateInDays);
  return {
    category: columns[category],
    measure: columns[measure],
    labels,
    values,
    dates: dates.every((day) => day !== null) ? dates : null,
  };
}

function renderAnalytics(entry, result) {
  const analytics = selectAnalytics(result);
  if (!analytics) return;

  if (analytics.metrics) {
    const list = element("dl", undefined, "metrics");
    list.setAttribute("aria-label", "Result metrics");
    for (const [label, value] of analytics.metrics) {
      const metric = element("div");
      metric.append(element("dt", formatColumn(label)), element("dd", formatNumber(value)));
      list.append(metric);
    }
    entry.output.append(list);
    return analytics.metrics.length === result.columns.length;
  }
  if (!globalThis.Chart) return;

  const { labels, values, dates } = analytics;
  const category = formatColumn(analytics.category);
  const measure = formatColumn(analytics.measure);
  const caption = `${measure} by ${category.toLowerCase()}`;
  const figure = element("figure", undefined, "result-chart");
  const title = element("figcaption", caption);
  const plot = element("div", undefined, "chart-plot");
  plot.style.setProperty("--plot-height", dates ? "248px" : `${Math.max(160, labels.length * 26 + 48)}px`);
  const canvas = element("canvas");
  canvas.setAttribute("role", "img");
  canvas.setAttribute("aria-label", `${dates ? "Line" : "Bar"} chart showing ${caption}. Exact values in the result table below.`);
  plot.append(canvas);
  figure.append(title, plot);
  entry.output.append(figure);

  const colors = getComputedStyle(figure);
  const accent = colors.getPropertyValue("--accent").trim();
  const secondary = colors.getPropertyValue("--secondary").trim();
  const grid = colors.getPropertyValue("--border").trim();
  const font = { family: "IBM Plex Sans, system-ui, sans-serif" };
  const scale = { grid: { color: grid }, ticks: { color: secondary, font } };
  const dateLabel = (day) => new Date(day * DAY_MS).toISOString().slice(0, 10);
  const points = dates?.map((x, index) => ({ x, y: values[index] })).sort((a, b) => a.x - b.x);
  const config = {
    type: dates ? "line" : "bar",
    data: {
      labels: dates ? undefined : labels,
      datasets: [{ label: measure, data: points ?? values, backgroundColor: accent, borderColor: accent, maxBarThickness: 20 }],
    },
    options: {
      animation: false,
      responsive: true,
      maintainAspectRatio: false,
      indexAxis: dates ? "x" : "y",
      plugins: {
        legend: { display: false },
        tooltip: {
          callbacks: {
            title: ([item]) => dates ? dateLabel(item.parsed.x) : item.label,
            label: (item) => `${measure}: ${formatNumber(dates ? item.parsed.y : item.parsed.x)}`,
          },
        },
      },
      scales: dates ? {
        x: { ...scale, type: "linear", min: points[0].x, max: points.at(-1).x,
          ticks: { ...scale.ticks, precision: 0, maxTicksLimit: 5, callback: dateLabel } },
        y: scale,
      } : {
        x: { ...scale, beginAtZero: true },
        y: { ...scale, ticks: { ...scale.ticks, autoSkip: false,
          callback(index) {
            const label = labels[index];
            const limit = this.chart.width < 420 ? 12 : 25;
            return label.length > limit ? `${label.slice(0, limit - 1)}…` : label;
          } } },
      },
    },
  };
  try {
    entry.chart = new Chart(canvas, config);
  } catch {
    Chart.getChart(canvas)?.destroy();
    figure.remove();
  }
}
