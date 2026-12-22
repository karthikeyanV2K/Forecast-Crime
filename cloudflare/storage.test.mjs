import assert from "node:assert/strict";
import { test } from "node:test";
import { DatabaseSync } from "node:sqlite";
import { createWorker } from "./worker.mjs";

const URL = "https://forecast-crime.mr-v2k.workers.dev";
const TOKEN = "fixture-only-" + "x".repeat(32);
const auth = { authorization: "Bearer " + TOKEN, "content-type": "application/json" };

// Exercise the real SQLite statements and transactions without cloud credentials.
function fixture(sizeAfter) {
  const sql = new DatabaseSync(":memory:");
  sql.exec("PRAGMA foreign_keys=ON");
  const db = {
    prepare(query) {
      const prepared = {
        args: [],
        bind(...args) { this.args = args; return this; },
        run() { return sql.prepare(query).run(...this.args); },
        first() { return sql.prepare(query).get(...this.args) || null; },
        all() { return { results: sql.prepare(query).all(...this.args), ...(sizeAfter===undefined?{}:{meta:{size_after:sizeAfter}}) }; },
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
  assert.deepEqual(await (await call("/api/storage/check")).json(), { initialized: true, archives: 0, score_revisions: 0, database_bytes: null });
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

// Age only isolated fixture rows. Production updates remain forbidden.
function age(sql, condition) {
  sql.exec("DROP TRIGGER snapshot_no_update");
  sql.exec(`UPDATE forecast_snapshot SET created_at=datetime('now','-8 days') WHERE ${condition}`);
  sql.exec("CREATE TRIGGER snapshot_no_update BEFORE UPDATE ON forecast_snapshot BEGIN SELECT RAISE(ABORT,'immutable snapshot'); END");
}

test("maintenance compacts old Chicago score revisions without deleting an issuance or latest view", async () => {
  const { call, sql } = fixture();
  await call("/api/storage/init", "POST", {});
  const original = chicago("16");
  const comparison = { ...original, status: "compared_with_published_counts", observed: 7, absolute_error: 1 };
  for (const hour of ["16", "17", "18"]) {
    const batch = chicagoBatch(hour);
    batch.views.verified = [{ ...comparison, observed: hour === "17" ? 9 : 7 }];
    assert.equal((await call("/api/storage/publish", "POST", batch)).status, 200);
  }
  age(sql, "rank_key<'2026-12-18T18:00:00'");
  assert.equal((await call("/api/storage/maintenance", "POST", {}, false)).status, 401);
  assert.throws(() => sql.exec("DELETE FROM forecast_snapshot WHERE view='verified'"), /immutable snapshot/);
  const preserved = sql.prepare("SELECT sha256 FROM forecast_snapshot WHERE view='verified' ORDER BY rank_key DESC LIMIT 1").get().sha256;
  let pruned = 0;
  for (let i = 0; i < 12; i++) {
    const r = await call("/api/storage/maintenance", "POST", {});
    assert.equal(r.status, 200);
    const value = await r.json();
    pruned += value.pruned;
    if (value.complete) break;
  }
  assert.equal(pruned, 6); // two latest, two verified, two issued; backtests remain.
  assert.equal(sql.prepare("SELECT COUNT(*) AS n FROM forecast_issuance").get().n, 3);
  assert.equal(sql.prepare("SELECT COUNT(*) AS n FROM forecast_snapshot WHERE view='backtest'").get().n, 3);
  assert.equal(sql.prepare("SELECT COUNT(*) AS n FROM forecast_snapshot WHERE view='verified'").get().n, 1);
  assert.equal(sql.prepare("SELECT sha256 FROM forecast_snapshot WHERE view='verified'").get().sha256, preserved);
  assert.equal(sql.prepare("SELECT COUNT(*) AS n FROM forecast_score").get().n, 2);
  assert.equal((await call("/api/storage/scores?city=chicago", "GET", undefined, false)).status, 401);
  const page = await (await call("/api/storage/scores?city=chicago")).json();
  assert.deepEqual(page.entries.map(r => JSON.parse(r.payload).observed).sort(), [7,9]);
  assert.throws(() => sql.exec("DELETE FROM forecast_score"), /immutable score/);
  assert.throws(() => sql.exec("DELETE FROM forecast_issuance"), /immutable issuance/);
  // Same payload remains referenced by the newest verified snapshot.
  assert.ok(sql.prepare("SELECT payload FROM forecast_payload WHERE sha256=?").get(preserved));
  assert.deepEqual(await (await call("/api/hourly/verified", "GET", undefined, false)).json(), [comparison]);
});

test("SF comparisons survive snapshot pruning; corrupt or malformed evidence fails closed", async () => {
  const { call, sql } = fixture();
  await call("/api/storage/init", "POST", {});
  const sample = { target: sf.target, observed: 4, calendar: 8, with_dispatch: 9 };
  for (const fetched_at of ["2026-12-18T15:10:00", "2026-12-18T15:20:00"]) {
    const batch = { archive: [sfEntry], views: { sf: { forecast: sf, fetched_at, latest_dispatch: sf.issued,
      prospective: { hours: 1, comparisons: [sample] } } } };
    assert.equal((await call("/api/storage/publish", "POST", batch)).status, 200);
  }
  age(sql, "view='sf'");
  assert.equal((await call("/api/storage/maintenance", "POST", {})).status, 200);
  assert.equal(sql.prepare("SELECT COUNT(*) AS n FROM forecast_issuance").get().n, 1);
  assert.deepEqual(JSON.parse(sql.prepare("SELECT payload FROM forecast_score WHERE city='sf'").get().payload), sample);
  assert.equal(sql.prepare("SELECT COUNT(*) AS n FROM forecast_snapshot WHERE view='sf'").get().n, 1);

  // An old view with unknown score shape must remain in place.
  const bad = { archive: [sfEntry], views: { sf: { forecast: sf, fetched_at: "2026-12-18T15:05:00", prospective: { hours: 1 } } } };
  assert.equal((await call("/api/storage/publish", "POST", bad)).status, 200);
  age(sql, "view='sf'");
  assert.equal((await call("/api/storage/maintenance", "POST", {})).status, 409);
  assert.equal(sql.prepare("SELECT COUNT(*) AS n FROM forecast_snapshot WHERE view='sf'").get().n, 2);
});

test("retention migrates old triggers, keeps current atlas view, and removes only orphan payloads", async () => {
  const { call, sql } = fixture();
  await call("/api/storage/init", "POST", {});
  // Simulate v1 trigger definitions before an idempotent init.
  sql.exec("DROP TRIGGER snapshot_no_delete; DROP TRIGGER payload_no_delete;");
  sql.exec("CREATE TRIGGER snapshot_no_delete BEFORE DELETE ON forecast_snapshot BEGIN SELECT RAISE(ABORT,'immutable snapshot'); END;");
  sql.exec("CREATE TRIGGER payload_no_delete BEFORE DELETE ON forecast_payload BEGIN SELECT RAISE(ABORT,'immutable payload'); END;");
  for (const fetched_at of ["2026-12-18T00:00:00Z", "2026-12-19T00:00:00Z"]) {
    assert.equal((await call("/api/storage/publish", "POST", {archive: [], views: {observed: {fetched_at, sources: {}}}})).status, 200);
  }
  age(sql, "view='observed'");
  await call("/api/storage/init", "POST", {});
  await call("/api/storage/init", "POST", {});
  assert.equal((await call("/api/storage/maintenance", "POST", {})).status, 200);
  assert.equal(sql.prepare("SELECT COUNT(*) AS n FROM forecast_payload").get().n, 1);
  assert.equal(sql.prepare("SELECT COUNT(*) AS n FROM retention_receipt").get().n, 1);
  assert.equal((await (await call("/api/hourly/observed", "GET", undefined, false)).json()).fetched_at, "2026-12-19T00:00:00Z");
  assert.deepEqual(await (await call("/api/storage/maintenance", "POST", {})).json(), {pruned: 0, score_rows: 0, complete: true});
});

test("retention refuses hash corruption and rolls back evidence if pruning fails", async () => {
  const { call, sql } = fixture();
  await call("/api/storage/init", "POST", {});
  for (const hour of ["16", "17"]) {
    const batch = chicagoBatch(hour);
    batch.views.verified = [{ ...chicago("16"), status: "compared_with_published_counts", observed: 7, absolute_error: 1 }];
    assert.equal((await call("/api/storage/publish", "POST", batch)).status, 200);
  }
  age(sql, "view='verified'");
  const before = sql.prepare("SELECT COUNT(*) AS n FROM forecast_snapshot").get().n;
  sql.exec("CREATE TRIGGER test_fail_retention BEFORE DELETE ON forecast_snapshot BEGIN SELECT RAISE(ABORT,'fixture failure'); END");
  assert.equal((await call("/api/storage/maintenance", "POST", {})).status, 503);
  assert.equal(sql.prepare("SELECT COUNT(*) AS n FROM forecast_snapshot").get().n, before);
  assert.equal(sql.prepare("SELECT COUNT(*) AS n FROM forecast_score").get().n, 0);
  assert.equal(sql.prepare("SELECT COUNT(*) AS n FROM retention_receipt").get().n, 0);
  sql.exec("DROP TRIGGER test_fail_retention; DROP TRIGGER payload_no_update");
  sql.exec("UPDATE forecast_payload SET payload='[]' WHERE sha256 IN (SELECT sha256 FROM forecast_snapshot WHERE view='verified')");
  assert.equal((await call("/api/storage/maintenance", "POST", {})).status, 409);
  assert.equal(sql.prepare("SELECT COUNT(*) AS n FROM forecast_snapshot").get().n, before);
  assert.equal(sql.prepare("SELECT COUNT(*) AS n FROM forecast_score").get().n, 0);
});

test("durable refresh status rejects anonymous and arbitrary data, preserves newer run", async () => {
  const { call } = fixture();
  await call("/api/storage/init", "POST", {});
  const iso = ms => new Date(ms).toISOString().replace("Z", "+00:00");
  const now = Date.now();
  const first = {state:"running",started_at:iso(now-30*60000),trigger:"scheduled",slot:123,sources:{},current:"sf"};
  assert.equal((await call("/api/storage/job-status","POST",first,false)).status,401);
  assert.equal((await call("/api/storage/job-status","POST",{...first,secret:"forbidden"})).status,400);
  assert.equal((await call("/api/storage/job-status","POST",first)).status,200);
  assert.equal((await (await call("/api/hourly/refresh-status","GET",undefined,false)).json()).state,"interrupted");
  const newer = {...first,started_at:iso(now-60000),slot:124};
  await call("/api/storage/job-status","POST",newer);
  await call("/api/storage/job-status","POST",{...first,state:"failed",finished_at:iso(now)});
  assert.deepEqual(await (await call("/api/hourly/refresh-status","GET",undefined,false)).json(),newer);
  const done = {...newer,state:"complete",finished_at:iso(now),sources:{sf:"saved_and_verified",chicago:"saved_and_verified"}};
  await call("/api/storage/job-status","POST",done);
  await call("/api/storage/job-status","POST",newer);
  assert.deepEqual(await (await call("/api/hourly/refresh-status","GET",undefined,false)).json(),done);
});

test("global daily forecast snapshots remain immutable and publicly readable", async () => {
  const { call, sql } = fixture();
  await call("/api/storage/init", "POST", {});
  const first = { fetched_at: "2026-12-18T12:00:00Z", locations: { seattle: { state: "forecast_available", forecast: {target:"2026-12-19",expected:10} } } };
  const second = { ...first, fetched_at: "2026-12-19T12:00:00Z" };
  assert.equal((await call("/api/storage/publish", "POST", {archive:[],views:{global:first}}, false)).status, 401);
  for(const value of [first,second]) assert.equal((await call("/api/storage/publish","POST",{archive:[],views:{global:value}})).status,200);
  assert.deepEqual(await (await call("/api/hourly/global","GET",undefined,false)).json(),second);
  const restored=await (await call("/api/storage/view?view=global")).json();
  assert.deepEqual(JSON.parse(restored.snapshot.payload),second);
  age(sql,"view='global'");
  assert.deepEqual(await (await call("/api/storage/maintenance","POST",{})).json(),{pruned:0,score_rows:0,complete:true});
  assert.equal(sql.prepare("SELECT COUNT(*) AS n FROM forecast_snapshot WHERE view='global'").get().n,2);
  assert.throws(()=>sql.exec("DELETE FROM forecast_snapshot WHERE view='global'"),/immutable snapshot/);
});

test("annual reports and refresh receipts are protected and immutable", async () => {
  const {call,sql}=fixture();
  await call("/api/storage/init","POST",{});
  const first={fetched_at:"2026-12-18T12:00:00Z",locations:{india:{history:[[2024,15]],forecast:{target:"2027",expected:15}}}};
  const second={...first,fetched_at:"2026-12-19T12:00:00Z"};
  const receipt={fetched_at:second.fetched_at,checks:{"national-homicide":second.fetched_at}};
  assert.equal((await call("/api/storage/publish","POST",{archive:[],views:{"national-homicide":first}},false)).status,401);
  for(const item of [first,second]) assert.equal((await call("/api/storage/publish","POST",{archive:[],views:{"national-homicide":item}})).status,200);
  assert.equal((await call("/api/storage/publish","POST",{archive:[],views:{"national-index":receipt}})).status,200);
  assert.deepEqual(await (await call("/api/hourly/national-homicide","GET",undefined,false)).json(),second);
  assert.deepEqual(JSON.parse((await (await call("/api/storage/view?view=national-index")).json()).snapshot.payload),receipt);
  age(sql,"view='national-homicide'");
  await call("/api/storage/maintenance","POST",{});
  assert.equal(sql.prepare("SELECT COUNT(*) AS n FROM forecast_snapshot WHERE view='national-homicide'").get().n,2);
  assert.throws(()=>sql.exec("DELETE FROM forecast_snapshot WHERE view='national-homicide'"),/immutable snapshot/);
});

test("compressed atlas snapshots round-trip, retain older forecasts, and detect corruption", async () => {
  const {call,sql}=fixture();
  await call("/api/storage/init","POST",{});
  const first={fetched_at:"2026-12-18T12:00:00Z",locations:{chicago:{expected:Array(2400).fill(15)}}};
  const second={...first,fetched_at:"2026-12-19T12:00:00Z"};
  for(const value of [first,second]) assert.equal((await call("/api/storage/publish","POST",{archive:[],views:{"global-hourly":value}})).status,200);
  assert.deepEqual(await (await call("/api/hourly/global-hourly","GET",undefined,false)).json(),second);
  const privateRow=(await (await call("/api/storage/view?view=global-hourly")).json()).snapshot;
  assert.deepEqual(JSON.parse(privateRow.payload),second);
  const stored=sql.prepare("SELECT payload FROM forecast_payload WHERE sha256=?").get(privateRow.sha256).payload;
  assert.ok(stored.startsWith("gz1:"));
  assert.ok(stored.length<privateRow.payload.length/4);
  assert.equal(sql.prepare("SELECT COUNT(*) AS n FROM forecast_snapshot WHERE view='global-hourly'").get().n,2);
  assert.throws(()=>sql.exec("DELETE FROM forecast_snapshot WHERE view='global-hourly'"),/immutable snapshot/);
  sql.exec("DROP TRIGGER payload_no_update");
  sql.prepare("UPDATE forecast_payload SET payload=? WHERE sha256=?").run("gz1:broken",privateRow.sha256);
  assert.equal((await call("/api/hourly/global-hourly","GET",undefined,false)).status,503);
});


test("atlas capacity guard refuses new writes without touching archives",async()=>{
 const {call,sql}=fixture(399_000_000);
 await call("/api/storage/init","POST",{});
 assert.equal((await call("/api/storage/publish","POST",chicagoBatch("16"))).status,200);
 assert.equal((await call("/api/storage/publish","POST",{archive:[],views:{"global-hourly":{fetched_at:"2026-12-19T12:00:00Z",locations:{}}}})).status,507);
 assert.equal(sql.prepare("SELECT COUNT(*) AS n FROM forecast_issuance").get().n,1);
 assert.equal(sql.prepare("SELECT COUNT(*) AS n FROM forecast_snapshot WHERE view='global-hourly'").get().n,0);
});

test("regional views use the same authenticated immutable, compressed storage and job allowlist", async () => {
  const {call,sql}=fixture();
  await call("/api/storage/init","POST",{});
  const names=["regional-europe","regional-europe-assault","regional-europe-robbery","regional-europe-burglary",
    "regional-europe-residential-burglary","regional-europe-theft","regional-europe-motor-theft",
    "regional-colombia-homicide","regional-colombia-injury"];
  const value={fetched_at:"2026-12-18T12:00:00Z",locations:{territory:{country_code:"FR",state:"historical_only",history:Array(3000).fill([2017,14])}}};
  for(const name of names){
    const batch={archive:[],views:{[name]:value}};
    assert.equal((await call("/api/storage/publish","POST",batch,false)).status,401);
    assert.equal((await call("/api/storage/publish","POST",batch)).status,200);
    assert.deepEqual(await (await call("/api/hourly/"+name,"GET",undefined,false)).json(),value);
    const row=(await (await call("/api/storage/view?view="+name)).json()).snapshot;
    assert.deepEqual(JSON.parse(row.payload),value);
    assert.ok(sql.prepare("SELECT payload FROM forecast_payload WHERE sha256=?").get(row.sha256).payload.startsWith("gz1:"));
  }
  assert.equal(sql.prepare("SELECT COUNT(*) AS n FROM forecast_snapshot").get().n,names.length);
  assert.throws(()=>sql.exec("DELETE FROM forecast_snapshot WHERE view='regional-europe'"),/immutable snapshot/);
  const status={state:"running",started_at:"2026-12-20T12:00:00+00:00",trigger:"manual",current:names[0],sources:Object.fromEntries(names.map(n=>[n,"saved_and_verified"]))};
  assert.equal((await call("/api/storage/job-status","POST",status)).status,200);
  assert.equal((await call("/api/storage/publish","POST",{archive:[],views:{"regional-europe-fake":value}})).status,400);
  assert.equal((await call("/api/storage/publish","POST",{archive:[],views:{"regional-europe":{locations:{},fetched_at:"invalid"}}})).status,400);
});

test("coverage distinguishes unsupported, stale, observed and forecast data, and out-of-order imports cannot regress it", async()=>{
  const {call,sql}=fixture();
  await call("/api/storage/init","POST",{});
  let response=await (await call("/api/hourly/coverage-audit","GET",undefined,false)).json();
  const get=(view)=>response.views.find(r=>r.view===view);
  assert.equal(get("regional-colombia-homicide").state,"unpublished");
  assert.equal(get("regional-colombia-homicide").summary,null);
  const latest={fetched_at:"2026-12-19T12:00:00Z",locations:{
    chicago:{country_code:"US",state:"forecast_available",forecast:{target:"2026-12-21",expected:0},source_rows:200,
      h3:{state:"forecast_available",cells:{a:{expected:0},b:{expected:11},c:{expected:null}}}},
    seattle:{country_code:"US",state:"historical_only",history:[[2024,0]]},
    unknown:{country_code:"MX",state:"insufficient_or_unavailable"},
    sf:{state:"retained_after_error",forecast:{target:"2026-12-18",expected:10}},
    malformed:{state:"forecast_available",forecast:{target:"2026-12-20",expected:null}},
    observed:{country_code:"CA",state:"observed_only",source_rows:30},
  }};
  assert.equal((await call("/api/storage/publish","POST",{archive:[],views:{"global-hourly":latest}})).status,200);
  response=await (await call("/api/hourly/coverage-audit","GET",undefined,false)).json();
  const newest=get("global-hourly");
  assert.equal(newest.state,"indexed");
  assert.match(newest.snapshot_sha,/^[a-f0-9]{64}$/);
  assert.deepEqual(newest.summary,{unit:"locations",total:6,forecast_available:1,historical_only:1,retained:1,withheld:1,
    observed_only:1,unknown:1,h3_forecast_cells:2,h3_hourly_cells:0,countries_with_data:["CA","US"],source_rows:230});
  const old={fetched_at:"2026-12-17T12:00:00Z",locations:{}};
  assert.equal((await call("/api/storage/publish","POST",{archive:[],views:{"global-hourly":old}})).status,200);
  response=await (await call("/api/hourly/coverage-audit","GET",undefined,false)).json();
  assert.deepEqual(get("global-hourly"),newest);
  assert.equal(sql.prepare("SELECT COUNT(*) AS n FROM forecast_coverage_audit").get().n,1);
  assert.equal(sql.prepare("SELECT COUNT(*) AS n FROM forecast_snapshot WHERE view='global-hourly'").get().n,2);
  assert.equal((await call("/api/hourly/coverage-audit","POST",{},false)).status,405);
});

test("coverage migration is additive, explicit historical backfill requires auth and verifies original hashes",async()=>{
  const {call,sql}=fixture();
  await call("/api/storage/init","POST",{});
  const value={fetched_at:"2026-12-19T12:00:00Z",locations:{aruba:{country_code:"AW",state:"historical_only",history:[[2024,0]]}}};
  await call("/api/storage/publish","POST",{archive:[],views:{"national-homicide":value}});
  sql.exec("DROP TABLE forecast_coverage_audit"); // simulate pre-migration durable snapshot
  await call("/api/storage/init","POST",{});
  let audit=await(await call("/api/hourly/coverage-audit","GET",undefined,false)).json();
  assert.equal(audit.views.find(r=>r.view==="national-homicide").state,"pending_index");
  assert.equal((await call("/api/storage/coverage-backfill","POST",{view:"national-homicide"},false)).status,401);
  assert.equal((await call("/api/storage/coverage-backfill","POST",{view:"SELECT 1"})).status,400);
  assert.equal((await call("/api/storage/coverage-backfill","POST",{view:"regional-colombia-homicide"})).status,404);
  assert.equal((await call("/api/storage/coverage-backfill","POST",{view:"national-homicide"})).status,200);
  audit=await(await call("/api/hourly/coverage-audit","GET",undefined,false)).json();
  assert.equal(audit.views.find(r=>r.view==="national-homicide").summary.historical_only,1);
  assert.deepEqual(audit.views.find(r=>r.view==="national-homicide").summary.countries_with_data,["AW"]);
  assert.equal(sql.prepare("SELECT COUNT(*) AS n FROM forecast_snapshot").get().n,1);
  sql.exec("DROP TRIGGER payload_no_update"); // simulate corruption, not a normal API operation
  sql.exec("UPDATE forecast_payload SET payload='{}'");
  assert.equal((await call("/api/storage/coverage-backfill","POST",{view:"national-homicide"})).status,503);
});

test("storage capacity diagnostics use metadata and preserve regional publication guard",async()=>{
  const {call}=fixture(399_000_000);
  await call("/api/storage/init","POST",{});
  assert.equal((await call("/api/storage/capacity","GET",undefined,false)).status,401);
  const result=await(await call("/api/storage/capacity")).json();
  assert.equal(result.database_bytes,399_000_000);
  assert.equal(result.atlas_budget_bytes,400_000_000);
  assert.equal(result.conservative_remaining_bytes,0);
  assert.equal(result.status,"blocked");
  assert.equal((await call("/api/storage/publish","POST",{archive:[],views:{"regional-colombia-injury":{fetched_at:"2026-12-19T12:00:00Z",locations:{}}}})).status,507);
  const unknown=fixture();
  assert.equal((await(await unknown.call("/api/storage/capacity")).json()).status,"unknown");
});

test("observed H3 samples stay separate from eligible model counts even when low-count cells are suppressed",async()=>{
  const {call}=fixture();
  await call("/api/storage/init","POST",{});
  const observed={fetched_at:"2026-12-19T12:00:00Z",sources:{
    city:{state:"sampled",sample_rows:12,crime_reports:4,cells:[]},
    old:{state:"retained_after_error",sample_rows:12,cells:[{h3:"bad-example",count:5}]},
    empty:{state:"no_usable_reports",cells:[]},
  }};
  assert.equal((await call("/api/storage/publish","POST",{archive:[],views:{observed}})).status,200);
  const audit=await(await call("/api/hourly/coverage-audit","GET",undefined,false)).json();
  const item=audit.views.find(r=>r.view==="observed").summary;
  assert.equal(item.observed_only,1);
  assert.equal(item.retained,1);
  assert.equal(item.withheld,1);
  assert.equal(item.forecast_available,0);
  assert.equal(item.h3_forecast_cells,null);
});

test("public D1 status directly verifies both snapshots against immutable archives", async () => {
  const {call,sql}=fixture();
  assert.equal((await call("/api/hourly/d1-status","GET",undefined,false)).status,503);
  await call("/api/storage/init","POST",{});
  let state=await (await call("/api/hourly/d1-status","GET",undefined,false)).json();
  assert.equal(state.state,"incomplete");
  assert.equal(state.cities.chicago.state,"not_saved");
  const batch=chicagoBatch("16");
  batch.archive.push(sfEntry);
  batch.views.sf={city:"San Francisco",forecast:sf,latest_dispatch:"2026-12-18T14:00:00",prospective:{hours:0}};
  assert.equal((await call("/api/storage/publish","POST",batch)).status,200);
  state=await(await call("/api/hourly/d1-status","GET",undefined,false)).json();
  assert.equal(state.storage,"D1");
  assert.equal(state.state,"verified");
  assert.equal(state.cities.sf.target,sf.target);
  assert.equal((await call("/api/hourly/d1-status","POST",{},false)).status,405);
  sql.exec("DROP TRIGGER issuance_no_update; UPDATE forecast_issuance SET payload='{}' WHERE city='sf'");
  state=await(await call("/api/hourly/d1-status","GET",undefined,false)).json();
  assert.equal(state.state,"incomplete");
  assert.equal(state.cities.sf.state,"archive_missing_or_mismatch");
});

test("monthly count partitions are authenticated, validated, ranked, and immutable",async()=>{
 const {call,sql}=fixture();await call("/api/storage/init","POST",{});
 const view="hourly-history:chicago:2026-08";
 const one={source:"chicago",month:"2026-08",schema:"city-hour-count-v1",fetched_at:"2026-12-20T12:00:00Z",days:{"2026-08-01":Array(24).fill(1)}};
 const two={...one,fetched_at:"2026-12-21T12:00:00Z",days:{"2026-08-01":Array(24).fill(2)}};
 const save=v=>call("/api/storage/publish","POST",{archive:[],views:{[view]:v}});
 assert.equal((await save(one)).status,200);assert.equal((await save(two)).status,200);
 assert.equal((await save({...one,days:{"2026-08-32":Array(24).fill(1)}})).status,400);
 assert.equal((await save({...one,days:{"2026-08-01":Array(24).fill(-1)}})).status,400);
 assert.equal((await call("/api/hourly/"+view,"GET",undefined,false)).status,404);
 assert.equal((await call("/api/storage/view?view="+view,"GET",undefined,false)).status,401);
 const row=(await (await call("/api/storage/view?view="+view)).json()).snapshot;
 assert.deepEqual(JSON.parse(row.payload),two);
 assert.equal(sql.prepare("SELECT count(*) AS n FROM forecast_snapshot WHERE view=?").get(view).n,2);
 assert.throws(()=>sql.prepare("DELETE FROM forecast_snapshot WHERE view=?").run(view),/immutable snapshot/);
});
