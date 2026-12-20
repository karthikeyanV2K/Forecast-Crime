-- Optional manual Cloudflare D1 migration. The authenticated /api/storage/init
-- also applies this table creation automatically. Idempotent; no data deleted.
CREATE TABLE IF NOT EXISTS forecast_coverage_audit (
    view TEXT PRIMARY KEY, snapshot_id INTEGER NOT NULL,
    source_sha TEXT NOT NULL, payload TEXT NOT NULL
  );
-- Index is derived/replaced independently of the immutable originals.
-- Do not insert fabricated counts. To populate older snapshots, use the
-- authenticated POST /api/storage/coverage-backfill with {"view":"..."}.
