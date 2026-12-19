# Manual Cloudflare / Render deployment

The public Cloudflare Worker serves the compiled React/Vite dashboard from
`frontend/dist`. Requests under `/api`, plus `/hourly` and `/world.svg`, go
through the Worker to `https://forecast-crime.onrender.com` on the same public
origin. The backend still validates the caller's Bearer token for writes; no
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

Manual deployment order: deploy the Worker first, then Render. Do not enable
automatic deploys. The Worker has no cron triggers, public SQL endpoint,
or delete API. All storage operations require the storage token. The
database stores immutable issuance rows keyed by city and target hour,
deduplicated snapshot payloads, and append-only version records. Exact
retries are idempotent; a changed issuance for an existing hour is rejected.
The latest stored forecasts and scoring views are available via the existing
public hourly endpoints. An older import will not replace a newer hour.

Use the following **authenticated** endpoints from an administrator's trusted
client; supply the Render admin token via a secret manager or hidden input
in that client, not a URL parameter:

* `POST /api/hourly/storage-check` initializes the schema idempotently and
  verifies that Render can communicate with D1. Returns the archive count.
* `POST /api/hourly/refresh?scope=all` starts a single manual refresh in the existing
  Render process; `GET /api/hourly/refresh-status` shows its outcome.
  Previously issued forecasts are restored before model fitting and published
  with their scoring results; both cities are attempted independently.
  The all-sources option also collects crime-related headlines, bounded
  official H3 observation samples and selected UK monthly estimates.
  Use `scope=cities` (the default) for just Chicago and San Francisco.
  The free Render process can sleep or restart during work: retry a failed or
  interrupted run. It does not automatically schedule forecasts.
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

### First refresh from a phone

Once both services are manually deployed, open the public dashboard's
Overview tab. Enter the existing **Render admin token** in the admin field
(not the storage token). Tap **Initialize/check D1**, then **Refresh all public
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
records into D1. D1 stores public aggregate forecast issuances, score views,
news, monthly views and H3 snapshots. Older issuances remain available for
scoring. The browser's optional notifications announce new saved forecasts
while Overview is open; no background push, emergency alert, scheduled job,
or automatic deployment is added.

D1 Free has a 500 MB per-database limit as of December 2026. Monitor usage in
the Cloudflare dashboard. This initial integration deliberately does not
silently prune archives or upgrade plans; a long-running installation will
need an explicit retention/export or sharding strategy for large score views.
