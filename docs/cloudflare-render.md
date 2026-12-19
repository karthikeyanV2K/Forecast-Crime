# Manual Cloudflare / Render deployment

The public Cloudflare Worker serves the compiled React/Vite dashboard from
`frontend/dist`. Requests under `/api`, plus `/hourly` and `/world.svg`, go
through the Worker to `https://forecast-crime.onrender.com` on the same public
origin. The backend validates the caller's Bearer token for writes and
private workspace reads; no
admin secret is stored in the Worker, frontend, or repository.

## Cloudflare Workers Builds

* Worker: `forecast-crime`
* Repository: `karthikeyanV2K/Forecast-Crime`, branch `main`
* Root directory: `/`
* Build command: leave empty; `wrangler.jsonc` runs `npm ci` and the Vite build
* Deploy command: `npx wrangler deploy`
* Keep automatic deployments disabled; deploy manually from the dashboard
* Public URL: `https://forecast-crime.mr-v2k.workers.dev`

Do not override the assets directory with `frontend`: that exposes source
files rather than the compiled app.

## Render

Run the FastAPI service at `https://forecast-crime.onrender.com`. Keep
`FORECAST_ADMIN_TOKEN` as a secret on Render (at least 32 characters), never
in a `VITE_*` variable or public Worker binding. Set
`FORECAST_ALLOWED_ORIGINS=https://forecast-crime.mr-v2k.workers.dev` if direct
browser access is needed. The proxy itself does not depend on cross-origin CORS.

The free Render filesystem is not durable. Deploying the frontend does not
migrate forecast data or start hourly jobs; durable storage and independent
ingestion must be configured separately. Existing private Site refreshes are unaffected.

## Verify after manual deployment

1. Open the public Worker URL and check that the React dashboard renders.
2. Open `/api/health` on the Worker and verify that it returns the Render API's
   JSON response, not the SPA HTML.
3. Open `/hourly` and `/world.svg` through the Worker. Forecast results depend
   on the availability of data on Render; a 503 means data is not initialized.
4. Run the proxy tests locally with `node --test cloudflare/worker.test.mjs`.


## Durable hourly forecasts: Cloudflare D1

The Worker uses the existing `FORECAST_DB` binding. Set a Cloudflare **secret**
named `FORECAST_STORAGE_TOKEN` (at least 32 random characters) and the same
value in Render's Environment tab. Do not put the value in Wrangler config,
the frontend, source control, or chat. On Render set
`FORECAST_STORAGE_URL=https://forecast-crime.mr-v2k.workers.dev`.
Keep `FORECAST_ADMIN_TOKEN` separately configured for admin requests.

Manual deployment order for this security release: deploy Render first
(this closes legacy anonymous raw-data reads), then the Worker with the
matching frontend and D1 migration. Do not enable automatic deploys.
Until both deployments finish, an older frontend may not have the unlock
controls. The Worker has signed cron triggers, but no public SQL endpoint or archive
delete API. All storage operations require the storage token. The
database stores immutable issuance rows keyed by city and target hour,
deduplicated snapshot payloads, and guarded version records. Exact
retries are idempotent; a changed issuance for an existing hour is rejected.
The latest stored forecasts and scoring views are available via the existing
public hourly endpoints. An older import will not replace a newer hour.

Use the following **authenticated** endpoints from an administrator's trusted
client; supply the Render admin token via a secret manager or hidden input
in that client, not a URL parameter:

* `POST /api/hourly/storage-check` initializes the schema idempotently and
  verifies that Render can communicate with D1. Returns archive and compacted
  score revision counts plus database size when D1 reports it.
* `POST /api/hourly/maintenance` is an explicit authenticated request to
  compact one eligible expired snapshot. Initialize/check D1 first.
  It never deletes an issuance, score record, latest view, or historical
  monthly forecast/backtest. No maintenance is run on a schedule.
* `POST /api/hourly/refresh?scope=all` starts a single manual refresh in the existing
  Render process; `GET /api/hourly/refresh-status` shows its outcome.
  Previously issued forecasts are restored before model fitting and published
  with their scoring results; both cities are attempted independently.
  The all-sources option also collects crime-related headlines, bounded
  official H3 observation samples and selected UK monthly estimates.
  Use `scope=cities` (the default) for just Chicago and San Francisco.
  The free Render process can sleep or restart during work: retry a failed or
  interrupted run. After manual deployment the Worker also requests a refresh
  at minute 7 and 17 UTC each hour; the second attempt retries failed/partial
  work, or skips a running/completed job in the same process.
* `python -m backend.d1_storage refresh --atlas` is the equivalent all-sources
  manual CLI. Omit `--atlas` for the two hourly city forecasts only.
* `python -m backend.d1_storage import-state /path/to/authorized-state.json`
  imports earlier aggregate forecasts from a separately authorized export.
  Use `--archives-only` when importing history into an already-live database.
  This command never contacts the private Site. Existing Site automation
  remains separate; exporting or publishing its historical aggregates requires
  owner authorization.

Successful writes are read back via the protected issuance endpoint, checked
against their SHA-256 and then compared with the public snapshots. Never
treat a missing forecast as an observed zero. No raw crime records are
stored in D1 by this feature, and no plan/billing changes are required by
the code. Provider free-tier limits and the maximum aggregate request size
still apply; the service returns errors rather than deleting old issuances
to free space. Earlier results remain in D1 across Render restarts. The
Render filesystem is only a working cache.

### Unattended refresh (after manual deployment)

The Worker uses the existing storage secret to sign a time-limited server-to-server
request to one dedicated Render route. The secret is never returned to the public
browser; anonymous callers cannot invoke this route or supply arbitrary SQL.
No additional Cloudflare account token is needed. Both cities are attempted
hourly; the 01 UTC run also refreshes the bounded atlas, headlines and UK monthly
views. The status is stored in D1 so readers can see progress without waking
Render. Acceptance is not proof of success: check the stored source results.
Free Render can restart and provider requests can fail. An interrupted run
does not erase previously issued forecasts.

D1 Free is limited to 500 MB per individual database (5 GB across the account
as of December 2026). Keep immutable aggregate forecasts and scores instead of
raw worldwide incidents. No universal 30-year street/ZIP-level crime dataset
exists: source dates and granularity vary. Add independently validated regional
feeds, aggregate by supported geography and time, and budget storage before
expansion. Never substitute news events or missing records for police counts.
No paid external storage or public anonymous writes are enabled. Chicago's
current comparison view is capped at 720 recent mature hours and its 42-day
replay is reused until the feed cutoff or reporting lag changes. Earlier
immutable issuance and comparison/replay snapshots are retained. These bounds
reduce growth but do not promise indefinite retention in one 500 MB database:
monitor usage and perform the existing evidence-preserving manual compaction
before the database fills.

Both pilots now retain raw and adjusted estimates on new issuances. A bounded
bias correction is learned only from mature verified hours with enough evidence
(at least 120 hours, including at least 48 chronological holdout hours).
The correction is accepted only if holdout MAE improves by at least 3%;
otherwise the raw estimate is issued. Old issuances are never rewritten,
and holdout improvement is not a guarantee of future accuracy.

### Optional manual refresh from a phone

Once both services are manually deployed, open the public dashboard's
Overview tab. Enter the existing **Render admin token** in the admin field
(not the storage token) and tap **Unlock**. Tap **Initialize/check D1**, then **Refresh all public
data**. Check the source-by-source refresh status. Public readers need no token
to view saved forecasts, scores, news, and the coverage map. No CSV upload or
local computer is needed for these public data sources.

The world map shows official sampled police reports, not worldwide coverage
or predicted crime locations. The six configured city portals each return
at most 2,500 recent rows; the aggregation uses H3 resolution 8, excludes
non-crime or unknown categories, withholds cells with fewer than three reports,
and displays up to 200 cells per source. Missing or delayed data remains
unknown. Individual incident coordinates, identifiers and descriptions are
not published or written to D1 by this feature. Toronto's large CSV connector
is not included in the bounded public refresh. Public news is a separate
crime-related media feed, not official forecast verification.

The original uploaded-incident workspace remains separate on Render's
working filesystem; this release does not migrate private/raw uploaded
records into D1. Private reads, including maps, forecasts trained on that
workspace, quality samples, and exports, now require the Render admin token.
The unlocked browser keeps that token in page memory and clears the private
workspace on lock. Direct export URLs no longer work without authorization.
Exports are paged (1,000 records by default, 5,000 maximum, and a response
byte budget); the dashboard shows a next-page offset. CSV exports only
selected fields and neutralize spreadsheet formulas. JSON retains raw fields
for authorized readers; an oversized single record requires using CSV.
D1 stores public aggregate forecast issuances, score views,
news, monthly views and H3 snapshots. Older issuances remain available for
scoring. The browser's optional notifications announce new saved forecasts
while Overview is open; no background push, emergency alert, scheduled job,
or automatic deployment is added.

### Manual retention

Tap **Prune expired cache (up to 10)** in Overview after a successful
initialization. Each request validates one non-current snapshot's SHA-256
and only deletes it if it is older than seven days (three days for news).
The newest view is always kept. Before an old Chicago verification or SF
comparison snapshot is removed, the complete distinct comparison records
are inserted into an immutable score ledger. Those records, their source
digest, and the retention receipt are committed in the same D1 transaction
as the cache deletion. For forecast views the original issuance must
already exist and match; if data is corrupt or unknown, no deletion occurs.
Only payloads without remaining snapshot references can be removed.

Historical scoring revisions can be audited with the storage-token-protected
`GET /api/storage/scores?city=chicago&after=0` (or `city=sf`), following
the returned cursor. Old monthly forecasts and backtest snapshots remain
immutable, as do all original hourly issuances. No private Site data is
imported or modified here. This is manual, bounded compaction rather than
unlimited storage: D1 Free has a 500 MB per-database limit as of December
2026. The storage check displays actual database size when available and
warns at 400 MB. Monitor usage in Cloudflare, export archival evidence if
needed, and plan sharding or score-view pagination before capacity is
exhausted. The code does not silently prune protected evidence or upgrade
plans.
