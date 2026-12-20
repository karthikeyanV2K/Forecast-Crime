// A bounded, replaceable coverage index derived from original snapshots.
// No counts of individual incidents, occurrence coordinates, or credentials.
export const REGIONAL_VIEWS = [
  "regional-europe", "regional-europe-assault", "regional-europe-robbery",
  "regional-europe-burglary", "regional-europe-residential-burglary",
  "regional-europe-theft", "regional-europe-motor-theft",
  "regional-colombia-homicide", "regional-colombia-injury",
];
export const AUDIT_VIEWS = [
  "regions", "observed", "global", "global-hourly",
  "national-homicide", "national-violent", "national-property",
  "national-corruption", "national-trafficking", "national-environment", "national-rate",
  ...REGIONAL_VIEWS,
];
export const COVERAGE_SCHEMA = `CREATE TABLE IF NOT EXISTS forecast_coverage_audit (
    view TEXT PRIMARY KEY, snapshot_id INTEGER NOT NULL,
    source_sha TEXT NOT NULL, payload TEXT NOT NULL
  )`;
const isObject = v => Boolean(v && typeof v === "object" && !Array.isArray(v));
const finiteCount = v => typeof v === "number" && Number.isFinite(v) && v >= 0;
const integerCount = v => Number.isSafeInteger(v) && v >= 0;
const array = v => Array.isArray(v) ? v : [];
const records = v => isObject(v) ? Object.values(v) : [];
const knownCountry = v => typeof v === "string" && /^[A-Z]{2}$/.test(v);
const forecast = v => isObject(v?.forecast) && finiteCount(v.forecast.expected)
  && typeof v.forecast.target === "string" && v.forecast.target.length > 0;
const observation = v => array(v?.history).some(x => Array.isArray(x) && finiteCount(x[1]))
  || integerCount(v?.valid_time_rows) && v.valid_time_rows > 0
  || integerCount(v?.source_rows) && v.source_rows > 0;

// Every record belongs to one mutually exclusive state. These are data
// series, not an inventory of all places or crime prevalence, nor can they
// be added across providers/granularities.
const missingStates = new Set(["not_covered", "unsupported_daily_feed",
  "insufficient_or_unavailable", "withheld", "unavailable", "failed", "unsupported",
  "no_data", "no_usable_reports", "not_available", "insufficient_history", "missing"]);
export function summarizeCoverage(view, snapshot) {
  if (!AUDIT_VIEWS.includes(view) || !isObject(snapshot)) return null;
  const unit = view === "observed" ? "sources" : view === "regions" ? "areas"
    : view === "global" || view === "global-hourly" ? "locations" : "series";
  const container = unit === "sources" ? snapshot.sources
    : unit === "areas" ? snapshot.areas : snapshot.locations;
  // Missing container is unrecognized, not a zero-coverage report.
  if (!isObject(container)) return null;
  const summary = {
    unit, total: 0, forecast_available: 0, historical_only: 0, retained: 0,
    withheld: 0, observed_only: 0, unknown: 0,
    h3_forecast_cells: view === "global-hourly" ? 0 : null,
    h3_hourly_cells: view === "global-hourly" ? 0 : null,
    countries_with_data: [],
    source_rows: integerCount(snapshot.source_rows) ? snapshot.source_rows : null,
  };
  const countries = new Set();
  // Only explicit source-reported counts, not extrapolation from samples.
  const sourceRows = [];
  for (const r of records(container)) {
    summary.total++;
    if (!isObject(r)) { summary.unknown++; continue; }
    if (integerCount(r.source_rows)) sourceRows.push(r.source_rows);
    let state = "unknown";
    if (r.state === "retained_after_error") state = "retained";
    else if (r.state === "forecast_available" && forecast(r)) state = "forecast_available";
    else if (r.state === "historical_only" && observation(r)) state = "historical_only";
    else if (missingStates.has(r.state)) state = "withheld";
    // Older UK endpoint is an unvalidated monthly estimate, not verified
    // forecast evidence. H3 observations are observations, not forecasts.
    else if (unit === "sources" && r.state === "sampled" && (array(r.cells).length > 0 || records(r.cells).length > 0 || observation(r)
        || integerCount(r.sample_rows) && r.sample_rows > 0)) state = "observed_only";
    else if (r.state === "observed_only" && observation(r)) state = "observed_only";
    summary[state]++;
    if (knownCountry(r.country_code) && ["forecast_available","historical_only","observed_only"].includes(state)) countries.add(r.country_code);
    if (view === "global-hourly" && state === "forecast_available" && r.h3?.state === "forecast_available") {
      summary.h3_forecast_cells += records(r.h3.cells).filter(c => finiteCount(c?.expected)).length;
      summary.h3_hourly_cells += records(r.h3.cells).filter(c=>finiteCount(c?.expected)&&Array.isArray(c?.hourly_expected)&&c.hourly_expected.length===24&&c.hourly_expected.every(finiteCount)).length;
    }
  }
  summary.countries_with_data = [...countries].sort();
  if (summary.source_rows === null && sourceRows.length > 0) summary.source_rows = sourceRows.reduce((sum,n) => sum + n, 0);
  return summary;
}

// A delayed/out-of-order publish or manual backfill must not replace the
// latest index. Check the latest snapshot in the same SQL statement.
export function writeCoverage(db, view, sha, summary) {
  return db.prepare(`INSERT INTO forecast_coverage_audit(view,snapshot_id,source_sha,payload)
    SELECT s.view,s.id,s.sha256,? FROM forecast_snapshot s
    WHERE s.id=(SELECT id FROM forecast_snapshot WHERE view=? ORDER BY rank_key DESC,id DESC LIMIT 1)
      AND s.sha256=?
    ON CONFLICT(view) DO UPDATE SET snapshot_id=excluded.snapshot_id,
      source_sha=excluded.source_sha,payload=excluded.payload
    WHERE forecast_coverage_audit.snapshot_id<>excluded.snapshot_id
      OR forecast_coverage_audit.source_sha<>excluded.source_sha
      OR forecast_coverage_audit.payload<>excluded.payload`).bind(JSON.stringify(summary), view, sha);
}

export async function getCoverage(db) {
  const rows = await db.prepare(`SELECT v.value AS view,s.id AS snapshot_id,
      s.sha256 AS snapshot_sha,s.rank_key AS snapshot_rank,s.created_at AS published_at,
      a.payload AS summary
    FROM json_each(?) v
    LEFT JOIN forecast_snapshot s ON s.id=(SELECT id FROM forecast_snapshot WHERE view=v.value ORDER BY rank_key DESC,id DESC LIMIT 1)
    LEFT JOIN forecast_coverage_audit a ON a.view=s.view AND a.snapshot_id=s.id AND a.source_sha=s.sha256
    ORDER BY CAST(v.key AS INTEGER)`).bind(JSON.stringify(AUDIT_VIEWS)).all();
  return {views: rows.results.map(r => {
    const summary = r.summary === null ? null : JSON.parse(r.summary);
    return {view:r.view, state:r.snapshot_id === null ? "unpublished" : summary === null ? "pending_index" : "indexed",
      snapshot_sha:r.snapshot_sha, snapshot_rank:r.snapshot_rank, published_at:r.published_at, summary};
  }), disclaimer:"Published snapshot metadata only; indexed at publication or manual backfill. Counts are provider series, never geographic completeness or crime rates. Unpublished, pending, unknown and withheld data are not zero crime. Country codes are counted only when reported in metadata. Do not sum across views."};
}
