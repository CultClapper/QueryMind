const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const test = require("node:test");
const { runInNewContext } = require("node:vm");

const source = readFileSync(join(__dirname, "../frontend/assets/csv.js"), "utf8");
const csv = runInNewContext(source + "\nformatCsv");

test("CSV quotes columns and values, doubles quotes, and preserves Unicode and embedded newlines", () => {
  assert.equal(
    csv(["Track", 'Quoted "label"', "Notes"], [["Café, Live", null, "one\ntwo"], ["Plain", 0, ""]]),
    '"Track","Quoted ""label""","Notes"\r\n"Café, Live","","one\ntwo"\r\n"Plain","0",""\r\n',
  );
  assert.equal(csv(["Name"], []), '"Name"\r\n');
});

test("CSV neutralizes formula-like text in headers and values and preserves numeric signs", () => {
  const text = csv(["=Header", "value"], [
    [" +SUM(1,2)", -42],
    ["\u200b@text", 12],
    ["＝1+2", null],
    ["\ttext", "-42"],
    ['ok";=1', "regular"],
  ]);
  assert.equal(text,
    '"\'=Header","value"\r\n"\' +SUM(1,2)","-42"\r\n"\'\u200b@text","12"\r\n' +
    '"\'＝1+2",""\r\n"\'\ttext","\'-42"\r\n"ok"";=1","regular"\r\n');
});
