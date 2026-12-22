import { REGIONAL_VIEWS, AUDIT_VIEWS, COVERAGE_SCHEMA, getCoverage, summarizeCoverage, writeCoverage } from "./coverage.mjs";

// The only D1 writer is this authenticated gateway. Never expose raw SQL,
// account credentials, or archive mutation operations to HTTP clients.
const VIEWS = new Set(["latest", "sf", "verified", "backtest", "issued", "headlines", "regions", "observed", "global", "national-homicide", "national-violent", "national-property", "national-corruption", "national-trafficking", "national-environment", "national-rate", "national-index", "global-hourly", ...REGIONAL_VIEWS]);
const ATLAS_VIEWS = new Set(["headlines", "regions", "observed", "global", "national-homicide", "national-violent", "national-property", "national-corruption", "national-trafficking", "national-environment", "national-rate", "national-index", "global-hourly", ...REGIONAL_VIEWS]);
const HISTORY_KEY = /^hourly-history:(chicago|sanfrancisco|seattle|dallas|boston|austin|newyork|toronto):(\d{4}-(?:0[1-9]|1[0-2]))$/;
const archiveView = view => typeof view === "string" && HISTORY_KEY.test(view);
const privateView = view => VIEWS.has(view) || archiveView(view);
function validHistory(view,value) {
  const match=HISTORY_KEY.exec(view);
  if(!match||!object(value)||value.source!==match[1]||value.month!==match[2]
    ||value.schema!=="city-hour-count-v1"||typeof value.fetched_at!=="string"||!Number.isFinite(Date.parse(value.fetched_at))
    ||!object(value.days)||Object.keys(value).some(k=>!["source","month","fetched_at","schema","days"].includes(k)))return false;
  const rows=Object.entries(value.days);
  return rows.length>0&&rows.length<=31&&rows.every(([day,v])=>day.startsWith(match[2]+"-")
    && /^\d{4}-\d{2}-\d{2}$/.test(day)&&Number.isFinite(Date.parse(day+"T00:00:00Z"))
    && new Date(day+"T00:00:00Z").toISOString().slice(0,10)===day
    &&Array.isArray(v)&&v.length===24&&v.every(n=>Number.isSafeInteger(n)&&n>=0)&&v.some(n=>n>0));
}
const CITIES = new Set(["chicago", "sf"]);
const KEY = /^\d{8}-\d{2}\.json$/;
const MAX_BODY = 1_800_000;
const MAX_ENTRY = 1_500_000;
const encoder = new TextEncoder();
// Original issuances and compact score revisions remain immutable. Keep
// historical monthly forecasts and backtests intact; their evidence is not
// interchangeable with an hourly dashboard cache.
const PRUNABLE = "('latest','sf','verified','issued','headlines','observed')";
const OLD = (alias) => `${alias}.created_at < datetime('now', CASE WHEN ${alias}.view='headlines' THEN '-3 days' ELSE '-7 days' END)`;
const NEWER = (alias) => `EXISTS (SELECT 1 FROM forecast_snapshot n WHERE n.view=${alias}.view AND
  (n.rank_key>${alias}.rank_key OR (n.rank_key=${alias}.rank_key AND n.id>${alias}.id)))`;

export const SCHEMA = [
  COVERAGE_SCHEMA,
  `CREATE TABLE IF NOT EXISTS forecast_issuance (
    city TEXT NOT NULL, archive_key TEXT NOT NULL, payload TEXT NOT NULL,
    sha256 TEXT NOT NULL, PRIMARY KEY (city, archive_key))`,
  `CREATE TRIGGER IF NOT EXISTS issuance_no_update BEFORE UPDATE ON forecast_issuance
    BEGIN SELECT RAISE(ABORT, 'immutable issuance'); END`,
  `CREATE TRIGGER IF NOT EXISTS issuance_no_delete BEFORE DELETE ON forecast_issuance
    BEGIN SELECT RAISE(ABORT, 'immutable issuance'); END`,
  `CREATE TABLE IF NOT EXISTS forecast_payload (
    sha256 TEXT PRIMARY KEY, payload TEXT NOT NULL)`,
  `CREATE TRIGGER IF NOT EXISTS payload_no_update BEFORE UPDATE ON forecast_payload
    BEGIN SELECT RAISE(ABORT, 'immutable payload'); END`,
  `CREATE TABLE IF NOT EXISTS forecast_snapshot (
    id INTEGER PRIMARY KEY, view TEXT NOT NULL, rank_key TEXT NOT NULL,
    sha256 TEXT NOT NULL REFERENCES forecast_payload(sha256), created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(view, rank_key, sha256))`,
  `CREATE INDEX IF NOT EXISTS snapshot_latest ON forecast_snapshot(view, rank_key DESC, id DESC)`,
  `CREATE TRIGGER IF NOT EXISTS snapshot_no_update BEFORE UPDATE ON forecast_snapshot
    BEGIN SELECT RAISE(ABORT, 'immutable snapshot'); END`,
  `CREATE TABLE IF NOT EXISTS forecast_score (
    id INTEGER PRIMARY KEY, city TEXT NOT NULL CHECK(city IN ('chicago','sf')),
    target_hour TEXT NOT NULL, payload TEXT NOT NULL, source_sha TEXT NOT NULL,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, UNIQUE(city, target_hour, payload))`,
  `CREATE INDEX IF NOT EXISTS score_city_id ON forecast_score(city,id)`,
  `CREATE TRIGGER IF NOT EXISTS score_no_update BEFORE UPDATE ON forecast_score
    BEGIN SELECT RAISE(ABORT,'immutable score'); END`,
  `CREATE TRIGGER IF NOT EXISTS score_no_delete BEFORE DELETE ON forecast_score
    BEGIN SELECT RAISE(ABORT,'immutable score'); END`,
  `CREATE TABLE IF NOT EXISTS retention_receipt (
    snapshot_id INTEGER NOT NULL, view TEXT NOT NULL, rank_key TEXT NOT NULL, sha256 TEXT NOT NULL,
    scores INTEGER NOT NULL, archived_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(snapshot_id,view,rank_key,sha256))`,
  `CREATE TRIGGER IF NOT EXISTS receipt_no_update BEFORE UPDATE ON retention_receipt
    BEGIN SELECT RAISE(ABORT,'immutable receipt'); END`,
  `CREATE TRIGGER IF NOT EXISTS receipt_no_delete BEFORE DELETE ON retention_receipt
    BEGIN SELECT RAISE(ABORT,'immutable receipt'); END`,
  `CREATE TABLE IF NOT EXISTS forecast_job_status (
    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    started_at TEXT NOT NULL, state TEXT NOT NULL, payload TEXT NOT NULL)`,
  // Mutable model inputs are not forecast issuances. One bounded cache per
  // supported city survives Render restarts; no historical evidence is changed.
  `CREATE TABLE IF NOT EXISTS forecast_input_cache (
    city TEXT PRIMARY KEY CHECK(city IN ('chicago','sf')),
    generated_at TEXT NOT NULL, payload TEXT NOT NULL, sha256 TEXT NOT NULL)`,
  // Atomically migrate the two v1 delete triggers. Never relax issuance
  // immutability; even a cache delete needs an old, non-current snapshot
  // and an evidence receipt from the same transaction.
  "DROP TRIGGER IF EXISTS snapshot_no_delete",
  `CREATE TRIGGER snapshot_no_delete BEFORE DELETE ON forecast_snapshot
    WHEN NOT (OLD.view IN ${PRUNABLE} AND ${OLD("OLD")} AND ${NEWER("OLD")}
      AND EXISTS (SELECT 1 FROM retention_receipt r WHERE r.snapshot_id=OLD.id
        AND r.view=OLD.view AND r.rank_key=OLD.rank_key AND r.sha256=OLD.sha256))
    BEGIN SELECT RAISE(ABORT, 'immutable snapshot'); END`,
  "DROP TRIGGER IF EXISTS payload_no_delete",
  `CREATE TRIGGER payload_no_delete BEFORE DELETE ON forecast_payload
    WHEN EXISTS (SELECT 1 FROM forecast_snapshot s WHERE s.sha256=OLD.sha256)
      OR NOT EXISTS (SELECT 1 FROM retention_receipt r WHERE r.sha256=OLD.sha256)
    BEGIN SELECT RAISE(ABORT, 'immutable payload'); END`,
];

function json(value, status = 200) {
  return Response.json(value, { status, headers: { "cache-control": "no-store" } });
}

// Preserve the model's district ranking order. The Chicago scorer uses the
// first five district keys; sorting object keys would corrupt that score.
const serialize = value => JSON.stringify(value);

async function digest(text) {
  const result = await crypto.subtle.digest("SHA-256", encoder.encode(text));
  return Array.from(new Uint8Array(result), b => b.toString(16).padStart(2, "0")).join("");
}

// New large immutable snapshots use lossless gzip; hashes remain over original
// UTF-8 JSON. The old plain-text format remains readable without migration.
const ATLAS_BUDGET = 400_000_000;
const COMPRESSED_VIEWS = new Set(["global", "global-hourly", "regions", ...REGIONAL_VIEWS]);
const compactView = view => COMPRESSED_VIEWS.has(view) || view.startsWith("national-") || archiveView(view);
async function pack(payload) {
  if (encoder.encode(payload).length < 4096) return payload;
  const stream = new Blob([payload]).stream().pipeThrough(new CompressionStream("gzip"));
  const bytes = new Uint8Array(await new Response(stream).arrayBuffer());
  let binary = "";
  for (let i=0;i<bytes.length;i+=8192) binary+=String.fromCharCode(...bytes.subarray(i,i+8192));
  const packed = "gz1:"+btoa(binary);
  return packed.length < encoder.encode(payload).length ? packed : payload;
}
async function unpack(payload) {
  if (!payload.startsWith("gz1:")) return payload;
  const bytes=Uint8Array.from(atob(payload.slice(4)),c=>c.charCodeAt(0));
  const reader=new Blob([bytes]).stream().pipeThrough(new DecompressionStream("gzip")).getReader();
  const decoder=new TextDecoder("utf-8",{fatal:true});
  let result="",size=0;
  try {
    while(true) {
      const {done,value}=await reader.read();
      if(done) break;
      size+=value.byteLength;
      if(size>MAX_ENTRY) {await reader.cancel();throw new Error("oversized decoded payload");}
      result+=decoder.decode(value,{stream:true});
    }
    return result+decoder.decode();
  } finally {reader.releaseLock();}
}
async function checkedSnapshot(row) {
  if (!row) return row;
  const payload=await unpack(row.payload);
  if(await digest(payload)!==row.sha256)throw new Error("Snapshot integrity check failed");
  return {...row,payload};
}

async function authenticated(request, env) {
  const secret = env.FORECAST_STORAGE_TOKEN;
  if (typeof secret !== "string" || secret.length < 32) return false;
  const supplied = request.headers.get("authorization") || "";
  const a = await crypto.subtle.digest("SHA-256", encoder.encode(supplied));
  const b = await crypto.subtle.digest("SHA-256", encoder.encode("Bearer " + secret));
  // Compare fixed-length digests without early exit.
  let mismatch = 0;
  const aa = new Uint8Array(a), bb = new Uint8Array(b);
  for (let i = 0; i < aa.length; i++) mismatch |= aa[i] ^ bb[i];
  return mismatch === 0;
}

function object(v) { return Boolean(v && typeof v === "object" && !Array.isArray(v)); }
function validArchive(entry) {
  if (!object(entry) || !CITIES.has(entry.city) || typeof entry.key !== "string" || !KEY.test(entry.key) || !object(entry.value)) return false;
  const { city, value, key } = entry;
  const target = city === "chicago" ? value.target_hour : value.target;
  const issued = city === "chicago" ? value.issued_utc : value.issued;
  if (typeof target !== "string" || typeof issued !== "string" || !/^\d{4}-\d{2}-\d{2}T\d{2}:00:00$/.test(target)) return false;
  if (key !== target.slice(0, 10).replaceAll("-", "") + "-" + target.slice(11, 13) + ".json") return false;
  if (!Number.isFinite(Date.parse(target + "Z")) || new Date(target + "Z").toISOString().slice(0, 19) !== target || !Number.isFinite(Date.parse(issued))) return false;
  // SF source timestamps share the same local wall clock. Chicago's UTC
  // issuance is validated by its existing runner against the local target.
  if (city === "sf") return /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?$/.test(issued) && issued < target && object(value.estimates) && Object.values(value.estimates).every(n => Number.isFinite(n) && n >= 0);
  if (!Number.isFinite(value.expected_incidents) || value.expected_incidents < 0 || !object(value.districts) || !Object.values(value.districts).every(n => Number.isFinite(n) && n >= 0)) return false;
  const issuedLocal = localTime("America/Chicago", new Date(issued));
  return /(?:Z|[+-]\d{2}:\d{2})$/.test(issued) && issuedLocal < target;
}

function localTime(zone, date = new Date()) {
  const parts = Object.fromEntries(new Intl.DateTimeFormat("en-CA", {
    timeZone: zone, year: "numeric", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
  }).formatToParts(date).map(p => [p.type, p.value]));
  return `${parts.year}-${parts.month}-${parts.day}T${parts.hour}:${parts.minute}:${parts.second}`;
}

async function readBody(request) {
  const length = Number(request.headers.get("content-length") || 0);
  if (length > MAX_BODY) throw new Error("too large");
  if (!request.body) throw new Error("missing body");
  const reader = request.body.getReader();
  const decoder = new TextDecoder("utf-8", { fatal: true });
  let bytes = 0, text = "";
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      bytes += value.byteLength;
      if (bytes > MAX_BODY) { await reader.cancel(); throw new Error("too large"); }
      text += decoder.decode(value, { stream: true });
    }
    return JSON.parse(text + decoder.decode());
  } finally { reader.releaseLock(); }
}

// Input caches are deliberately distinct from immutable forecasts. Only the
// model's bounded aggregate arrays/maps are admitted; never raw incident rows.
function exactKeys(value, keys) {
  return object(value) && Object.keys(value).length === keys.length && keys.every(k => Object.hasOwn(value,k));
}

function validDay(day) {
  return typeof day === "string" && /^\d{4}-\d{2}-\d{2}$/.test(day)
    && Number.isFinite(Date.parse(day + "T00:00:00Z"))
    && new Date(day + "T00:00:00Z").toISOString().slice(0,10) === day;
}

function utcCacheTime(value) {
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|\+00:00)$/.test(value)) return null;
  const time = Date.parse(value);
  if (!Number.isFinite(time)) return null;
  const utc = new Date(time).toISOString();
  if (utc.slice(0,19) !== value.slice(0,19)) return null;
  // Preserve the sender's microseconds, but normalize to six digits and Z.
  const fraction = /\.(\d{1,6})/.exec(value)?.[1] || "";
  return utc.slice(0,19) + "." + fraction.padEnd(6,"0") + "Z";
}

function validInputCache(city, envelope) {
  if (!exactKeys(envelope,["version","generated_at","value"]) || envelope.version !== 1 ||
      !utcCacheTime(envelope.generated_at)) return false;
  const value = envelope.value;
  if (city === "chicago") {
    return exactKeys(value,["kind","start","end","counts_checked_day","counts","weather"])
      && value.kind === "chicago-aggregates-v1"
      && validDay(value.start) && validDay(value.end) && value.start < value.end
      && validDay(value.counts_checked_day)
      && Array.isArray(value.counts) && value.counts.length === 5040
      && value.counts.every(row => Array.isArray(row) && row.length === 22 && row.every(n => Number.isSafeInteger(n) && n>=0))
      && Array.isArray(value.weather) && value.weather.length === 5040
      && value.weather.every(row => Array.isArray(row) && row.length === 3 && row.every(n => n === null || Number.isFinite(n)));
  }
  if (city === "sf") {
    return exactKeys(value,["kind","history"]) && value.kind === "sf-aggregates-v1"
      && exactKeys(value.history,["day","values"]) && validDay(value.history.day)
      && Array.isArray(value.history.values) && value.history.values.length === 2
      && value.history.values.every(map => object(map) && Object.keys(map).length <= 2016 &&
        Object.entries(map).every(([hour,n])=>validTarget(hour) && Number.isSafeInteger(n) && n>=0));
  }
  return false;
}

async function loadInputCache(db, city) {
  const row = await db.prepare("SELECT payload,sha256 FROM forecast_input_cache WHERE city=?").bind(city).first();
  if (!row) return json({cache:null});
  const decoded = await checkedSnapshot(row);
  if (!validInputCache(city,JSON.parse(decoded.payload))) return json({error:"Invalid saved input cache"},503);
  return json({cache:decoded});
}

async function saveInputCache(request, db, city) {
  let value;
  try { value = await readBody(request); }
  catch { return json({error:"Invalid or oversized input cache"},400); }
  if (!validInputCache(city,value)) return json({error:"Invalid aggregate input cache"},400);
  const payload = serialize(value);
  if (encoder.encode(payload).length > MAX_ENTRY) return json({error:"Oversized input cache"},413);
  const sha = await digest(payload);
  const stored = await pack(payload);
  // Canonical UTC comparison avoids offset/fractional precision ambiguity.
  // Exact retries are accepted, while older or equal conflicting writes
  // cannot replace a fresher cache. City rows are independent and bounded.
  await db.prepare(`INSERT INTO forecast_input_cache(city,generated_at,payload,sha256) VALUES(?,?,?,?)
    ON CONFLICT(city) DO UPDATE SET generated_at=excluded.generated_at,payload=excluded.payload,sha256=excluded.sha256
    WHERE excluded.generated_at>forecast_input_cache.generated_at`)
    .bind(city,utcCacheTime(value.generated_at),stored,sha).run();
  const current = await db.prepare("SELECT sha256 FROM forecast_input_cache WHERE city=?").bind(city).first();
  return json({saved:current?.sha256===sha});
}

async function publish(request, db) {
  let body;
  try { body = await readBody(request); } catch { return json({ error: "Invalid or oversized JSON" }, 400); }
  if (!object(body) || !Array.isArray(body.archive) || body.archive.length > 30 || !object(body.views) || Object.keys(body.views).some(v => !privateView(v)) || !body.archive.every(validArchive)) {
    return json({ error: "Invalid aggregate forecast batch" }, 400);
  }
  if (["verified", "backtest", "issued"].some(view => view in body.views) && !body.views.latest) return json({ error: "Chicago scoring views require their forecast snapshot" }, 400);
  for (const [view, value] of Object.entries(body.views)) {
    if (view === "latest" && !validArchive({ city: "chicago", key: archiveKey(value?.target_hour), value })) return json({ error: "Invalid Chicago snapshot" }, 400);
    if (view === "sf" && !validArchive({ city: "sf", key: archiveKey(value?.forecast?.target), value: value?.forecast })) return json({ error: "Invalid San Francisco snapshot" }, 400);
    if (!object(value) && !Array.isArray(value)) return json({ error: "Invalid snapshot" }, 400);
    if (archiveView(view) && !validHistory(view,value)) return json({error:"Invalid monthly count partition"},400);
    if (REGIONAL_VIEWS.includes(view) && (!object(value.locations) || typeof value.fetched_at !== "string"
        || !Number.isFinite(Date.parse(value.fetched_at)))) return json({error:"Invalid regional snapshot"},400);
    if (view === "latest" || view === "sf") {
      const city = view === "latest" ? "chicago" : "sf";
      const forecast = city === "chicago" ? value : value.forecast;
      if (!body.archive.some(item => item.city === city && serialize(item.value) === serialize(forecast))) return json({ error: "Snapshot must include its immutable issuance" }, 400);
    }
  }
  // Reserve free-plan headroom using D1-reported database size, when present.
  if (Object.keys(body.views).some(compactView)) {
    const meta=await db.prepare("SELECT 1 AS ready").all();
    if(Number.isFinite(meta.meta?.size_after)&&meta.meta.size_after+MAX_BODY>ATLAS_BUDGET)
      return json({error:"Atlas storage capacity guard; earlier snapshots retained"},507);
  }
  const statements = [];
  for (const item of body.archive) {
    const payload = serialize(item.value);
    if (encoder.encode(payload).length > MAX_ENTRY) return json({ error: "Oversized archive" }, 413);
    const sha = await digest(payload);
    // Exact retries are idempotent. A differing payload for the same key
    // attempts an update, which the immutable trigger rejects atomically.
    statements.push(db.prepare(`INSERT INTO forecast_issuance(city, archive_key, payload, sha256) VALUES(?,?,?,?)
      ON CONFLICT(city, archive_key) DO UPDATE SET sha256=excluded.sha256 WHERE forecast_issuance.sha256<>excluded.sha256`).bind(item.city, item.key, payload, sha));
  }
  const chicago = body.views.latest?.target_hour || "";
  const sf = body.views.sf ? body.views.sf.forecast.target + "|" + (body.views.sf.fetched_at || "") : "";
  // Tie derived views to the forecast hour. Older imports cannot supersede
  // fresher results even when they arrive later.
  for (const [view, value] of Object.entries(body.views)) {
    const payload = serialize(value);
    const rank = view === "sf" ? sf : ["latest", "verified", "backtest", "issued"].includes(view) ? chicago :
      (ATLAS_VIEWS.has(view) || archiveView(view)) && typeof value.fetched_at === "string" && Number.isFinite(Date.parse(value.fetched_at))
        ? new Date(value.fetched_at).toISOString() : "";
    if (encoder.encode(payload).length > MAX_ENTRY) return json({ error: "Oversized snapshot" }, 413);
    const sha = await digest(payload);
    const stored = compactView(view) ? await pack(payload) : payload;
    statements.push(db.prepare("INSERT INTO forecast_payload(sha256,payload) VALUES(?,?) ON CONFLICT(sha256) DO NOTHING").bind(sha, stored));
    statements.push(db.prepare("INSERT INTO forecast_snapshot(view,rank_key,sha256) VALUES(?,?,?) ON CONFLICT(view,rank_key,sha256) DO NOTHING").bind(view, rank, sha));
    const summary = summarizeCoverage(view,value);
    if (summary) statements.push(writeCoverage(db,view,sha,summary));
  }
  if (statements.length) await db.batch(statements);
  return json({ accepted: body.archive.length, snapshots: Object.keys(body.views).length });
}

function archiveKey(target) {
  return typeof target === "string" ? target.slice(0, 10).replaceAll("-", "") + "-" + target.slice(11, 13) + ".json" : "";
}

function validTarget(target) {
  return typeof target === "string" && /^\d{4}-\d{2}-\d{2}T\d{2}:00:00$/.test(target)
    && Number.isFinite(Date.parse(target + "Z")) && new Date(target + "Z").toISOString().slice(0, 19) === target;
}

function scoreRows(view, value) {
  if (view === "verified") {
    if (!Array.isArray(value) || !value.every(r => object(r) && validTarget(r.target_hour)
      && r.status === "compared_with_published_counts" && Number.isFinite(r.observed) && r.observed >= 0
      && Number.isFinite(r.expected_incidents) && r.expected_incidents >= 0)) throw new Error("Unrecognized Chicago score");
    return { city: "chicago", field: "$.target_hour", rows: value };
  }
  if (view === "sf") {
    const p = value?.prospective;
    const rows = p?.comparisons ?? (p?.hours === 0 ? [] : null);
    if (!Array.isArray(rows) || p.hours !== rows.length || !rows.every(r => object(r) && validTarget(r.target)
      && ["observed", "calendar", "with_dispatch"].every(k => Number.isFinite(r[k]) && r[k] >= 0))) throw new Error("Unrecognized SF score");
    return { city: "sf", field: "$.target", rows };
  }
  return null;
}

// One expired snapshot per manual call. A corrupt or unrecognized payload
// stops maintenance without deleting it. The score ledger retains distinct
// official-outcome revisions, not just the latest revision of a target hour.
async function maintain(db) {
  const row = await db.prepare(`SELECT s.id,s.view,s.rank_key,s.sha256,p.payload
    FROM forecast_snapshot s JOIN forecast_payload p ON p.sha256=s.sha256
    WHERE s.view IN ${PRUNABLE} AND ${OLD("s")} AND ${NEWER("s")}
    ORDER BY s.id LIMIT 1`).first();
  if (!row) return json({ pruned: 0, score_rows: 0, complete: true });
  let snapshot;
  try { snapshot = await checkedSnapshot(row); }
  catch { return json({ error: "Retention integrity check failed; nothing deleted" }, 409); }
  let value, scores;
  try { value = JSON.parse(snapshot.payload); scores = scoreRows(row.view, value); }
  catch { return json({ error: "Unrecognized historical snapshot; nothing deleted" }, 409); }
  // The original forecast must already be present in the immutable issuance
  // ledger; older imports lacking this evidence are not prunable.
  if (row.view === "latest" || row.view === "sf") {
    const city = row.view === "latest" ? "chicago" : "sf";
    const forecast = row.view === "latest" ? value : value?.forecast;
    const key = archiveKey(city === "chicago" ? forecast?.target_hour : forecast?.target);
    const original = await db.prepare("SELECT sha256 FROM forecast_issuance WHERE city=? AND archive_key=?").bind(city, key).first();
    if (!original || original.sha256 !== await digest(serialize(forecast))) return json({ error: "Original issuance missing or differs; nothing deleted" }, 409);
  }
  if (row.view === "issued") {
    if (!Array.isArray(value) || !value.every(validTarget)) return json({ error: "Unrecognized issuance index; nothing deleted" }, 409);
    const keys = value.map(archiveKey);
    const missing = await db.prepare(`SELECT COUNT(*) AS n FROM json_each(?) j
        WHERE NOT EXISTS (SELECT 1 FROM forecast_issuance f WHERE f.city='chicago' AND f.archive_key=j.value)`).bind(serialize(keys)).first();
    if (missing.n) return json({ error: "Issuance index contains unarchived hours; nothing deleted" }, 409);
  }
  const statements = [];
  if (scores?.rows.length) {
    // json_each lets SQLite deduplicate an entire snapshot atomically without
    // one D1 subrequest per score. Preserve the entire comparison record.
    statements.push(db.prepare(`INSERT OR IGNORE INTO forecast_score(city,target_hour,payload,source_sha)
      SELECT ?,json_extract(j.value,?),json(j.value),? FROM json_each(?) j`)
      .bind(scores.city, scores.field, row.sha256, serialize(scores.rows)));
  }
  statements.push(db.prepare(`INSERT OR IGNORE INTO retention_receipt(snapshot_id,view,rank_key,sha256,scores) VALUES(?,?,?,?,?)`)
    .bind(row.id,row.view,row.rank_key,row.sha256,scores?.rows.length || 0));
  statements.push(db.prepare(`DELETE FROM forecast_snapshot WHERE id=? AND view=? AND rank_key=? AND sha256=?`)
    .bind(row.id,row.view,row.rank_key,row.sha256));
  statements.push(db.prepare(`DELETE FROM forecast_payload WHERE sha256=? AND NOT EXISTS
    (SELECT 1 FROM forecast_snapshot WHERE sha256=?)`).bind(row.sha256,row.sha256));
  const results = await db.batch(statements);
  const deletion = results.at(-2);
  const changed = Number(deletion?.meta?.changes ?? deletion?.changes ?? 0);
  const pruned = changed === 1 ? 1 : 0;
  return json({ pruned, score_rows: pruned ? scores?.rows.length || 0 : 0, complete: false });
}

// Return null for paths outside the storage API or a dashboard view not yet
// published to D1. The existing Render proxy then remains the fallback.
const JOB_STATES = new Set(["running","complete","partial","failed"]);
const JOB_SOURCES = new Set(["sf","chicago","headlines","observed","regions","global", "national-homicide", "national-violent", "national-property", "national-corruption", "national-trafficking", "national-environment", "national-rate", "global-hourly", ...REGIONAL_VIEWS]);
function validJob(value) {
  if (!object(value) || !JOB_STATES.has(value.state) || !object(value.sources) ||
      Object.keys(value).some(key => !["state","started_at","finished_at","sources","current","trigger","slot"].includes(key))) return false;
  if (!["manual","scheduled"].includes(value.trigger) ||
      typeof value.started_at !== "string" || !/^\d{4}-\d{2}-\d{2}T[^ ]+\+00:00$/.test(value.started_at) ||
      !Number.isFinite(Date.parse(value.started_at))) return false;
  if (value.trigger === "scheduled" && (!Number.isSafeInteger(value.slot) || value.slot < 0)) return false;
  if (Object.entries(value.sources).some(([name,status]) => !JOB_SOURCES.has(name) || !["saved_and_verified","failed"].includes(status))) return false;
  if (value.current !== undefined && !JOB_SOURCES.has(value.current)) return false;
  if (value.state !== "running" && (typeof value.finished_at !== "string" || !Number.isFinite(Date.parse(value.finished_at)) ||
      Date.parse(value.finished_at) < Date.parse(value.started_at))) return false;
  return true;
}

export async function storageResponse(request, env) {
  const url = new URL(request.url), path = url.pathname;
  if (path === "/api/storage" || path.startsWith("/api/storage/")) {
    if (!await authenticated(request, env)) return json({ error: "Storage authorization required" }, 401);
    if (!env.FORECAST_DB) return json({ error: "Storage unavailable" }, 503);
    const db = env.FORECAST_DB;
    try {
      if (path === "/api/storage/init" && request.method === "POST") {
        await db.batch(SCHEMA.map(sql => db.prepare(sql)));
        return json({ initialized: true });
      }
      if (path === "/api/storage/check" && request.method === "GET") {
        const check = await db.prepare(`SELECT
          (SELECT COUNT(*) FROM forecast_issuance) AS archives,
          (SELECT COUNT(*) FROM forecast_score) AS score_revisions`).all();
        const row = check.results[0];
        return json({ initialized: true, archives: row.archives, score_revisions: row.score_revisions,
          database_bytes: Number.isFinite(check.meta?.size_after) ? check.meta.size_after : null });
      }
      if (path === "/api/storage/capacity" && request.method === "GET") {
        const result = await db.prepare("SELECT 1 AS ready").all();
        const size = Number.isFinite(result.meta?.size_after) && result.meta.size_after >= 0 ? result.meta.size_after : null;
        return json({database_bytes:size,atlas_budget_bytes:ATLAS_BUDGET,
          conservative_remaining_bytes:size === null ? null : Math.max(0,ATLAS_BUDGET-size-MAX_BODY),
          status:size === null ? "unknown" : size+MAX_BODY>ATLAS_BUDGET ? "blocked" : "available",
          disclaimer:"D1-reported database size only; account-wide quota and plan are not inferred."});
      }
      if (path === "/api/storage/coverage-backfill" && request.method === "POST") {
        let body;
        try { body=await readBody(request); } catch { return json({error:"Invalid body"},400); }
        if(!object(body)||Object.keys(body).length!==1||!AUDIT_VIEWS.includes(body.view))
          return json({error:"Invalid coverage view"},400);
        const row = await db.prepare("SELECT p.payload,s.sha256 FROM forecast_snapshot s JOIN forecast_payload p ON s.sha256=p.sha256 WHERE s.view=? ORDER BY s.rank_key DESC,s.id DESC LIMIT 1").bind(body.view).first();
        if(!row)return json({error:"Snapshot not published"},404);
        const snapshot=await checkedSnapshot(row);
        const summary=summarizeCoverage(body.view,JSON.parse(snapshot.payload));
        if(!summary)return json({error:"Unrecognized coverage data"},409);
        await writeCoverage(db,body.view,row.sha256,summary).run();
        return json({view:body.view,snapshot_sha:row.sha256,indexed_if_current:true});
      }
      if (path === "/api/storage/job-status" && request.method === "GET") {
        const row = await db.prepare("SELECT payload FROM forecast_job_status WHERE singleton=1").first();
        if (!row) return json({status:null});
        const value = JSON.parse(row.payload);
        if (!validJob(value)) return json({error:"Invalid saved status"},503);
        return json({status:value});
      }
      if (path === "/api/storage/job-status" && request.method === "POST") {
        let value;
        try { value = await readBody(request); } catch { return json({error:"Invalid status"},400); }
        if (!validJob(value) || encoder.encode(serialize(value)).length > 2048) return json({error:"Invalid status"},400);
        await db.prepare(`INSERT INTO forecast_job_status(singleton,started_at,state,payload) VALUES(1,?,?,?)
          ON CONFLICT(singleton) DO UPDATE SET started_at=excluded.started_at,state=excluded.state,payload=excluded.payload
          WHERE excluded.started_at>forecast_job_status.started_at
            OR (excluded.started_at=forecast_job_status.started_at AND forecast_job_status.state='running')`)
          .bind(value.started_at,value.state,serialize(value)).run();
        return json({saved:true});
      }
      if (path === "/api/storage/cache" && ["GET","POST"].includes(request.method)) {
        const city = url.searchParams.get("city");
        if (!CITIES.has(city)) return json({error:"Unsupported cache city"},400);
        if (request.method === "GET") return await loadInputCache(db, city);
        return await saveInputCache(request, db, city);
      }
      if (path === "/api/storage/maintenance" && request.method === "POST") return await maintain(db);
      if (path === "/api/storage/scores" && request.method === "GET") {
        const city = url.searchParams.get("city"), after = Number(url.searchParams.get("after") || "0");
        if (!CITIES.has(city) || !Number.isSafeInteger(after) || after < 0) return json({ error: "Invalid score query" }, 400);
        const result = await db.prepare("SELECT id,target_hour,payload,source_sha,recorded_at FROM forecast_score WHERE city=? AND id>? ORDER BY id LIMIT 50").bind(city,after).all();
        return json({ entries: result.results, next: result.results.length === 50 ? result.results.at(-1).id : null });
      }
      if (path === "/api/storage/view" && request.method === "GET") {
        const view = url.searchParams.get("view");
        if (!privateView(view)) return json({ error: "Invalid snapshot view" }, 400);
        const row = await db.prepare("SELECT p.payload, s.sha256 FROM forecast_snapshot s JOIN forecast_payload p ON s.sha256=p.sha256 WHERE s.view=? ORDER BY s.rank_key DESC, s.id DESC LIMIT 1").bind(view).first();
        return json({ snapshot: await checkedSnapshot(row) || null });
      }
      if (path === "/api/storage/publish" && request.method === "POST") return await publish(request, db);
      if (path === "/api/storage/issuance" && request.method === "GET") {
        const city = url.searchParams.get("city"), key = url.searchParams.get("key") || "";
        if (!CITIES.has(city) || !KEY.test(key)) return json({ error: "Invalid issuance query" }, 400);
        const row = await db.prepare("SELECT archive_key, payload, sha256 FROM forecast_issuance WHERE city=? AND archive_key=?").bind(city, key).first();
        return row ? json(row) : json({ error: "Not found" }, 404);
      }
      if (path === "/api/storage/archive-state" && request.method === "GET") {
        const city = url.searchParams.get("city"), since = url.searchParams.get("since") || "";
        if (!CITIES.has(city) || (since && !KEY.test(since))) return json({error:"Invalid archive query"},400);
        const summary = await db.prepare("SELECT COUNT(*) AS n,MAX(archive_key) AS last FROM forecast_issuance WHERE city=? AND archive_key>=?")
          .bind(city,since).first();
        return json({count:summary.n,last:summary.last});
      }
      if (path === "/api/storage/archive" && request.method === "GET") {
        const city = url.searchParams.get("city"), after = url.searchParams.get("after") || "", since = url.searchParams.get("since") || "";
        if (!CITIES.has(city) || (after && !KEY.test(after)) || (since && !KEY.test(since))) return json({ error: "Invalid archive query" }, 400);
        const result = await db.prepare("SELECT archive_key, payload, sha256 FROM forecast_issuance WHERE city=? AND archive_key>? AND archive_key>=? ORDER BY archive_key LIMIT 50").bind(city, after, since).all();
        const entries = result.results;
        return json({ entries, next: entries.length === 50 ? entries.at(-1).archive_key : null });
      }
      return json({ error: "Unknown storage operation" }, 404);
    } catch (error) {
      if (String(error).includes("immutable issuance")) return json({ error: "Conflicting immutable issuance" }, 409);
      return json({ error: "Storage operation failed" }, 503);
    }
  }
  if (path === "/api/hourly/d1-status") {
    if (!["GET","HEAD"].includes(request.method)) return json({error:"Method not allowed"},405);
    const db=env.FORECAST_DB;
    if (!db) return json({error:"D1 binding unavailable"},503);
    try {
      const cities={};
      for (const [city,view] of [["chicago","latest"],["sf","sf"]]) {
        const row=await db.prepare("SELECT s.created_at,s.sha256,p.payload FROM forecast_snapshot s JOIN forecast_payload p ON p.sha256=s.sha256 WHERE s.view=? ORDER BY s.rank_key DESC,s.id DESC LIMIT 1").bind(view).first();
        if (!row) {cities[city]={state:"not_saved"};continue;}
        const value=JSON.parse((await checkedSnapshot(row)).payload);
        const issuance=city==="sf"?value.forecast:value;
        const target=city==="sf"?issuance?.target:issuance?.target_hour;
        if (!validTarget(target)) {cities[city]={state:"invalid_target"};continue;}
        const archive=await db.prepare("SELECT sha256,payload FROM forecast_issuance WHERE city=? AND archive_key=?").bind(city,archiveKey(target)).first();
        const matched=archive && await digest(archive.payload)===archive.sha256 && await digest(serialize(issuance))===archive.sha256;
        cities[city]={state:matched?"saved_and_verified":"archive_missing_or_mismatch",target,published_at:row.created_at};
      }
      const ready=Object.values(cities).every(c=>c.state==="saved_and_verified");
      const response=json({storage:"D1",state:ready?"verified":"incomplete",cities,checked_at:new Date().toISOString()});
      return request.method==="HEAD"?new Response(null,{headers:response.headers}):response;
    } catch { return json({error:"D1 schema unavailable or snapshot integrity check failed"},503); }
  }
  if (path === "/api/hourly/coverage-audit") {
    if (!["GET","HEAD"].includes(request.method)) return json({error:"Method not allowed"},405);
    if (!env.FORECAST_DB) return json({error:"Coverage index unavailable"},503);
    try {
      const response=json(await getCoverage(env.FORECAST_DB));
      return request.method === "HEAD" ? new Response(null,{headers:response.headers}) : response;
    } catch { return json({error:"Coverage index unavailable"},503); }
  }
  if (path === "/api/hourly/refresh-status" && request.method === "GET" && env.FORECAST_DB) {
    try {
      const row = await env.FORECAST_DB.prepare("SELECT payload FROM forecast_job_status WHERE singleton=1").first();
      if (row) {
        const value = JSON.parse(row.payload);
        if (!validJob(value)) return json({error:"Invalid saved status"},503);
        if (value.state === "running" && Date.now()-Date.parse(value.started_at)>20*60*1000)
          return json({...value,state:"interrupted"});
        return json(value);
      }
    } catch { /* old or unavailable database: use Render's in-memory status */ }
    return null;
  }
  const view = path.startsWith("/api/hourly/") ? path.slice("/api/hourly/".length) : "";
  if (archiveView(view)) return json({error:"Private archive"},404);
  if (!VIEWS.has(view) || !["GET", "HEAD"].includes(request.method) || !env.FORECAST_DB) return null;
  try {
    const row = await env.FORECAST_DB.prepare("SELECT p.payload, s.sha256 FROM forecast_snapshot s JOIN forecast_payload p ON s.sha256=p.sha256 WHERE s.view=? ORDER BY s.rank_key DESC, s.id DESC LIMIT 1").bind(view).first();
    if (!row) return null;
    const value = JSON.parse((await checkedSnapshot(row)).payload);
    if (view === "latest") value.expired = localTime("America/Chicago") >= value.target_hour;
    if (view === "sf") {
      const now = localTime("America/Los_Angeles");
      value.expired = now >= value.forecast.target;
      value.stale = Date.parse(now + "Z") - Date.parse(value.latest_dispatch + "Z") > 45 * 60 * 1000;
    }
    const response = json(value);
    return request.method === "HEAD" ? new Response(null, { headers: response.headers }) : response;
  } catch { return json({ error: "Storage temporarily unavailable" }, 503); }
}
