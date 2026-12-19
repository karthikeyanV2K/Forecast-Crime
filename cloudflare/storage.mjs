// The only D1 writer is this authenticated gateway. Never expose raw SQL,
// account credentials, or archive mutation operations to HTTP clients.
const VIEWS = new Set(["latest", "sf", "verified", "backtest", "issued", "headlines", "regions", "observed"]);
const ATLAS_VIEWS = new Set(["headlines", "regions", "observed"]);
const CITIES = new Set(["chicago", "sf"]);
const KEY = /^\d{8}-\d{2}\.json$/;
const MAX_BODY = 1_800_000;
const MAX_ENTRY = 1_500_000;
const encoder = new TextEncoder();

export const SCHEMA = [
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
  `CREATE TRIGGER IF NOT EXISTS payload_no_delete BEFORE DELETE ON forecast_payload
    BEGIN SELECT RAISE(ABORT, 'immutable payload'); END`,
  `CREATE TABLE IF NOT EXISTS forecast_snapshot (
    id INTEGER PRIMARY KEY, view TEXT NOT NULL, rank_key TEXT NOT NULL,
    sha256 TEXT NOT NULL REFERENCES forecast_payload(sha256), created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(view, rank_key, sha256))`,
  `CREATE INDEX IF NOT EXISTS snapshot_latest ON forecast_snapshot(view, rank_key DESC, id DESC)`,
  `CREATE TRIGGER IF NOT EXISTS snapshot_no_update BEFORE UPDATE ON forecast_snapshot
    BEGIN SELECT RAISE(ABORT, 'immutable snapshot'); END`,
  `CREATE TRIGGER IF NOT EXISTS snapshot_no_delete BEFORE DELETE ON forecast_snapshot
    BEGIN SELECT RAISE(ABORT, 'immutable snapshot'); END`,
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

async function publish(request, db) {
  let body;
  try { body = await readBody(request); } catch { return json({ error: "Invalid or oversized JSON" }, 400); }
  if (!object(body) || !Array.isArray(body.archive) || body.archive.length > 30 || !object(body.views) || Object.keys(body.views).some(v => !VIEWS.has(v)) || !body.archive.every(validArchive)) {
    return json({ error: "Invalid aggregate forecast batch" }, 400);
  }
  if (["verified", "backtest", "issued"].some(view => view in body.views) && !body.views.latest) return json({ error: "Chicago scoring views require their forecast snapshot" }, 400);
  for (const [view, value] of Object.entries(body.views)) {
    if (view === "latest" && !validArchive({ city: "chicago", key: archiveKey(value?.target_hour), value })) return json({ error: "Invalid Chicago snapshot" }, 400);
    if (view === "sf" && !validArchive({ city: "sf", key: archiveKey(value?.forecast?.target), value: value?.forecast })) return json({ error: "Invalid San Francisco snapshot" }, 400);
    if (!object(value) && !Array.isArray(value)) return json({ error: "Invalid snapshot" }, 400);
    if (view === "latest" || view === "sf") {
      const city = view === "latest" ? "chicago" : "sf";
      const forecast = city === "chicago" ? value : value.forecast;
      if (!body.archive.some(item => item.city === city && serialize(item.value) === serialize(forecast))) return json({ error: "Snapshot must include its immutable issuance" }, 400);
    }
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
      ATLAS_VIEWS.has(view) && typeof value.fetched_at === "string" && Number.isFinite(Date.parse(value.fetched_at))
        ? new Date(value.fetched_at).toISOString() : "";
    if (encoder.encode(payload).length > MAX_ENTRY) return json({ error: "Oversized snapshot" }, 413);
    const sha = await digest(payload);
    statements.push(db.prepare("INSERT INTO forecast_payload(sha256,payload) VALUES(?,?) ON CONFLICT(sha256) DO NOTHING").bind(sha, payload));
    statements.push(db.prepare("INSERT INTO forecast_snapshot(view,rank_key,sha256) VALUES(?,?,?) ON CONFLICT(view,rank_key,sha256) DO NOTHING").bind(view, rank, sha));
  }
  if (statements.length) await db.batch(statements);
  return json({ accepted: body.archive.length, snapshots: Object.keys(body.views).length });
}

function archiveKey(target) {
  return typeof target === "string" ? target.slice(0, 10).replaceAll("-", "") + "-" + target.slice(11, 13) + ".json" : "";
}

// Return null for paths outside the storage API or a dashboard view not yet
// published to D1. The existing Render proxy then remains the fallback.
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
        const row = await db.prepare("SELECT COUNT(*) AS archives FROM forecast_issuance").first();
        return json({ initialized: true, archives: row.archives });
      }
      if (path === "/api/storage/view" && request.method === "GET") {
        const view = url.searchParams.get("view");
        if (!ATLAS_VIEWS.has(view)) return json({ error: "Invalid snapshot view" }, 400);
        const row = await db.prepare("SELECT p.payload, s.sha256 FROM forecast_snapshot s JOIN forecast_payload p ON s.sha256=p.sha256 WHERE s.view=? ORDER BY s.rank_key DESC, s.id DESC LIMIT 1").bind(view).first();
        if (row && await digest(row.payload) !== row.sha256) return json({ error: "Snapshot integrity check failed" }, 503);
        return json({ snapshot: row || null });
      }
      if (path === "/api/storage/publish" && request.method === "POST") return await publish(request, db);
      if (path === "/api/storage/issuance" && request.method === "GET") {
        const city = url.searchParams.get("city"), key = url.searchParams.get("key") || "";
        if (!CITIES.has(city) || !KEY.test(key)) return json({ error: "Invalid issuance query" }, 400);
        const row = await db.prepare("SELECT archive_key, payload, sha256 FROM forecast_issuance WHERE city=? AND archive_key=?").bind(city, key).first();
        return row ? json(row) : json({ error: "Not found" }, 404);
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
  const view = path.startsWith("/api/hourly/") ? path.slice("/api/hourly/".length) : "";
  if (!VIEWS.has(view) || !["GET", "HEAD"].includes(request.method) || !env.FORECAST_DB) return null;
  try {
    const row = await env.FORECAST_DB.prepare("SELECT p.payload, s.sha256 FROM forecast_snapshot s JOIN forecast_payload p ON s.sha256=p.sha256 WHERE s.view=? ORDER BY s.rank_key DESC, s.id DESC LIMIT 1").bind(view).first();
    if (!row) return null;
    if (await digest(row.payload) !== row.sha256) return json({ error: "Snapshot integrity check failed" }, 503);
    const value = JSON.parse(row.payload);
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
