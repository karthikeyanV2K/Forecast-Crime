import assert from "node:assert/strict";
import { test } from "node:test";
import { DatabaseSync } from "node:sqlite";
import { createWorker } from "./worker.mjs";

const URL = "https://forecast-crime.mr-v2k.workers.dev";
const TOKEN = "fixture-only-" + "x".repeat(32);
const auth = { authorization: "Bearer " + TOKEN, "content-type": "application/json" };

// Exercise the real SQLite statements and transactions without cloud credentials.
function fixture() {
  const sql = new DatabaseSync(":memory:");
  sql.exec("PRAGMA foreign_keys=ON");
  const db = {
    prepare(query) {
      const prepared = {
        args: [],
        bind(...args) { this.args = args; return this; },
        run() { return sql.prepare(query).run(...this.args); },
        first() { return sql.prepare(query).get(...this.args) || null; },
        all() { return { results: sql.prepare(query).all(...this.args) }; },
      };
      return prepared;
    },
    async batch(stmts) {
      sql.exec("BEGIN");
      try { const result = stmts.map(s => s.run()); sql.exec("COMMIT"); return result; }
      catch (error) { sql.exec("ROLLBACK"); throw error; }
    },
  };
  const env = { FORECAST_STORAGE_TOKEN: TOKEN, FORECAST_DB: db,
    ASSETS: { fetch: () => new Response("asset") } };
  const worker = createWorker(() => new Response("fallback"));
  const call = (path, method = "GET", body, authorized = true, overrides = {}) =>
    worker.fetch(new Request(URL + path, {
      method, ...(authorized ? { headers: auth } : {}),
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    }), { ...env, ...overrides });
  return { sql, env, call };
}

const chicago = (hour, n = 8) => ({
  city: "Chicago", target_hour: `2026-12-18T${hour}:00:00`,
  issued_utc: "2026-12-18T18:05:00+00:00", expected_incidents: n,
  districts: { "005": 4, "001": 2, "002": 2 },
});
const sf = {
  target: "2026-12-18T15:00:00", issued: "2026-12-18T14:05:00",
  estimates: { calendar: 8, with_dispatch: 9 },
};
const chicagoEntry = (hour, n) => ({ city: "chicago", key: `20261218-${hour}.json`, value: chicago(hour, n) });
const sfEntry = { city: "sf", key: "20261218-15.json", value: sf };
const chicagoBatch = (hour, n) => ({ archive: [chicagoEntry(hour, n)], views: { latest: chicago(hour, n),
  verified: [], backtest: { scores: {} }, issued: [chicago(hour, n).target_hour] } });

test("rejects missing, invalid or short storage credentials; no public SQL or delete", async () => {
  const { call } = fixture();
  assert.equal((await call("/api/storage/init", "POST", {}, false)).status, 401);
  assert.equal((await call("/api/storage/init", "POST", {}, true, { FORECAST_STORAGE_TOKEN: "short" })).status, 401);
  assert.equal((await call("/api/storage/init", "POST", {}, true, { FORECAST_DB: null })).status, 503);
  assert.equal((await call("/api/storage/init", "POST", {})).status, 200);
  assert.equal((await call("/api/storage/issuance", "DELETE")).status, 404);
  assert.equal((await call("/api/storage/sql", "POST", { sql: "DROP TABLE forecast_issuance" })).status, 404);
  assert.deepEqual(await (await call("/api/storage/check")).json(), { initialized: true, archives: 0 });
});

test("stores both cities, preserves ranking, deduplicates retries, exposes public views", async () => {
  const { call, sql, env } = fixture();
  await call("/api/storage/init", "POST", {});
  const batch = chicagoBatch("16");
  batch.archive.push(sfEntry);
  batch.views.sf = { city: "San Francisco", forecast: sf, latest_dispatch: "2026-12-18T14:00:00", prospective: { hours: 0 } };
  for (let i = 0; i < 2; i++) {
    assert.equal((await call("/api/storage/publish", "POST", batch)).status, 200);
  }
  assert.equal(sql.prepare("SELECT COUNT(*) AS n FROM forecast_issuance").get().n, 2);
  assert.equal(sql.prepare("SELECT COUNT(*) AS n FROM forecast_snapshot").get().n, 5);
  const newWorker = createWorker(() => new Response("bad fallback"));
  const latest = await (await newWorker.fetch(new Request(URL + "/api/hourly/latest"), env)).json();
  assert.equal(latest.expected_incidents, 8);
  assert.deepEqual(Object.keys(latest.districts), ["005", "001", "002"]);
  assert.equal(typeof latest.expired, "boolean");
  const city = await (await call("/api/hourly/sf", "GET", undefined, false)).json();
  assert.equal(city.forecast.estimates.with_dispatch, 9);
  assert.equal(typeof city.stale, "boolean");
  const page = await (await call("/api/storage/archive?city=chicago")).json();
  assert.equal(page.entries.length, 1);
  assert.match(page.entries[0].sha256, /^[a-f0-9]{64}$/);
  assert.deepEqual(JSON.parse(page.entries[0].payload), chicago("16"));
  assert.equal((await call("/api/storage/issuance?city=sf&key=20261218-15.json", "GET", undefined, false)).status, 401);
  assert.equal((await call("/api/storage/issuance?city=sf&key=20261218-15.json")).status, 200);
});

test("conflicting issuance rolls back entire batch; even raw SQL cannot update/delete", async () => {
  const { call, sql } = fixture();
  await call("/api/storage/init", "POST", {});
  await call("/api/storage/publish", "POST", chicagoBatch("16"));
  const batch = chicagoBatch("16", 99);
  batch.archive.unshift(sfEntry);
  assert.equal((await call("/api/storage/publish", "POST", batch)).status, 409);
  assert.equal(sql.prepare("SELECT COUNT(*) AS n FROM forecast_issuance").get().n, 1);
  assert.throws(() => sql.exec("UPDATE forecast_issuance SET payload='{}'"), /immutable issuance/);
  assert.throws(() => sql.exec("DELETE FROM forecast_issuance"), /immutable issuance/);
  assert.throws(() => sql.exec("DELETE FROM forecast_payload"), /immutable payload/);
  assert.throws(() => sql.exec("DELETE FROM forecast_snapshot"), /immutable snapshot/);
});

test("rejects missing issuance, invalid keys, late issuance and unranked scores", async () => {
  const { call } = fixture();
  await call("/api/storage/init", "POST", {});
  assert.equal((await call("/api/storage/publish", "POST", { archive: [], views: { latest: chicago("16") } })).status, 400);
  assert.equal((await call("/api/storage/publish", "POST", { archive: [], views: { verified: [] } })).status, 400);
  const bad = chicagoBatch("16");
  bad.archive[0].key = "../latest.json";
  assert.equal((await call("/api/storage/publish", "POST", bad)).status, 400);
  const late = chicagoBatch("16");
  late.archive[0].value.issued_utc = "2026-12-18T22:01:00+00:00";
  assert.equal((await call("/api/storage/publish", "POST", late)).status, 400);
  assert.equal((await call("/api/storage/archive?city=other")).status, 400);
});

test("older imports cannot regress latest; unchanged large snapshots reuse payloads", async () => {
  const { call, sql } = fixture();
  await call("/api/storage/init", "POST", {});
  assert.equal((await call("/api/storage/publish", "POST", chicagoBatch("17"))).status, 200);
  assert.equal((await call("/api/storage/publish", "POST", chicagoBatch("16"))).status, 200);
  const latest = await (await call("/api/hourly/latest")).json();
  assert.equal(latest.target_hour, "2026-12-18T17:00:00");
  assert.deepEqual(await (await call("/api/hourly/issued")).json(), ["2026-12-18T17:00:00"]);
  assert.equal(sql.prepare("SELECT COUNT(*) AS n FROM forecast_snapshot WHERE view='backtest'").get().n, 2);
  assert.equal(sql.prepare("SELECT COUNT(DISTINCT sha256) AS n FROM forecast_snapshot WHERE view='backtest'").get().n, 1);
});

test("D1 failures do not masquerade as valid public forecasts", async () => {
  const { call } = fixture();
  assert.equal((await call("/api/hourly/latest")).status, 503);
  await call("/api/storage/init", "POST", {});
  assert.equal(await (await call("/api/hourly/latest")).text(), "fallback");
});

test("authenticates atlas restore and preserves the newest snapshot", async () => {
  const { call } = fixture();
  await call("/api/storage/init", "POST", {});
  assert.equal((await call("/api/storage/view?view=observed", "GET", undefined, false)).status, 401);
  assert.deepEqual(await (await call("/api/storage/view?view=observed")).json(), { snapshot: null });
  const latest = { fetched_at: "2026-12-19T10:00:00Z", sources: { chicago: { state: "sampled", cells: [] } } };
  const old = { fetched_at: "2026-12-18T10:00:00Z", sources: {} };
  for (const value of [latest, old]) {
    assert.equal((await call("/api/storage/publish", "POST", { archive: [], views: { observed: value } })).status, 200);
  }
  assert.deepEqual(await (await call("/api/hourly/observed", "GET", undefined, false)).json(), latest);
  const stored = await (await call("/api/storage/view?view=observed")).json();
  assert.deepEqual(JSON.parse(stored.snapshot.payload), latest);
  assert.equal(stored.snapshot.sha256.length, 64);
});
