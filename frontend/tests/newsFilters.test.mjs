import test from "node:test";
import assert from "node:assert/strict";
import { uniqueHeadlines, filterHeadlines } from "../src/newsFilters.ts";
const headlines = [
  { title: "New fraud report", url: "https://example.com/a", published: "2026-12-20T12:30:00Z", edition: "Asia", topic: "Fraud", publisher: "Zeta" },
  { title: "Old justice report", url: "https://example.com/b", published: "2026-12-19T10:30:00Z", edition: "Europe", topic: "Justice", publisher: "Alpha" },
  { title: "Unknown date", url: "https://example.com/c", published: "", edition: "Asia", topic: "Fraud", publisher: "Alpha" },
];
test("latest duplicate wins, unsafe URLs excluded", () => {
  const rows = uniqueHeadlines([{...headlines[0], published: "2026-12-18"}, ...headlines, {...headlines[0], url:"javascript:alert(1)"}]);
  assert.deepEqual(rows, headlines);
});
test("latest and oldest sort valid dates first", () => {
  assert.deepEqual(filterHeadlines(headlines, "", "", "", "newest"), headlines);
  assert.deepEqual(filterHeadlines(headlines, "", "", "", "oldest"), [headlines[1], headlines[0], headlines[2]]);
});
test("region, category and search combine without changing source rows", () => {
  assert.deepEqual(filterHeadlines(headlines, " FRAUD ", "Asia", "Fraud", "newest"), [headlines[0], headlines[2]]);
  assert.deepEqual(filterHeadlines(headlines, "ZETA", "Asia", "Fraud", "newest"), [headlines[0]]);
  assert.equal(filterHeadlines(headlines, "missing", "", "", "newest").length, 0);
  assert.equal(headlines.length, 3);
});
test("publisher sort", () => assert.deepEqual(filterHeadlines(headlines, "", "", "", "publisher"), [headlines[1], headlines[2], headlines[0]]));
