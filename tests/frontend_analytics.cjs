const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const test = require("node:test");
const { runInNewContext } = require("node:vm");

const script = readFileSync(join(__dirname, "../frontend/assets/analytics.js"), "utf8");
const select = runInNewContext(script + "\nselectAnalytics");

test("a one-row aggregate keeps exact values and omits identifier columns", () => {
  const view = select({ columns: ["TrackID", "COUNT(TrackId)", "Total"], rows: [[5, 17, -1.625]] });
  assert.deepEqual(structuredClone(view.metrics), [["COUNT(TrackId)", 17], ["Total", -1.625]]);
});

test("category charts preserve order, signs, and zeros", () => {
  const view = select({ columns: ["Net", "Genre"], rows: [[-2, "Rock"], [0, "Jazz"]] });
  assert.deepEqual(structuredClone(view), {
    category: "Genre", measure: "Net", labels: ["Rock", "Jazz"], values: [-2, 0], dates: null,
  });
});

test("valid dates preserve elapsed time and pair with the original row values", () => {
  const view = select({ columns: ["Date", "Net"], rows: [["2024-03-04", 7], ["2024-02-28", 2]] });
  assert.equal(view.dates[0] - view.dates[1], 5);
  assert.deepEqual(structuredClone(view.values), [7, 2]);
  const invalid = select({ columns: ["Date", "Net"], rows: [["2024-02-30", 7], ["2024-02-28", 2]] });
  assert.equal(invalid.dates, null);
});

test("unsuitable and truncated results keep the table alone", () => {
  for (const result of [
    { columns: ["Total"], rows: [[4]], truncated: true },
    { columns: ["Total"], rows: [] },
    { columns: ["Total"], rows: [[Number.MAX_SAFE_INTEGER + 1]] },
    { columns: ["Total"], rows: [[Infinity]] },
    { columns: ["Genre", "Total"], rows: [["A", 1], ["A ", 2]] },
    { columns: ["Genre", "Total"], rows: [["A", 1], ["B", null]] },
    { columns: ["Genre", "Total"], rows: [["A", "1"], ["B", "2"]] },
    { columns: ["Genre", "TrackId"], rows: [["A", 1], ["B", 2]] },
    { columns: ["Genre", "Total"], rows: Array.from({ length: 21 }, (_, i) => [`Label ${i}`, i]) },
    { columns: ["A", "B", "C", "D", "E"], rows: [[1, 2, 3, 4, 5]] },
  ]) {
    assert.equal(select(result), null);
  }
});
