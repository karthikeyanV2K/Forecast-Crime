# Forecast-Crime

Backend crime/incident prediction and analysis engine with TimesFM forecasting, news verification, connectors, scheduled ingestion, and a live dashboard with an animated map.

- Worldwide data (GDELT 1979-2026, UK police, UNODC, Eurostat, open city crime portals).
- Fast recent-level and weekday forecast by default; TimesFM optional.
- Dark animated live dashboard map with fixed pinpoints.

See docs/scheduled-ingestion.md for ingestion details.

## Daily count forecasts

The default model estimates reported incident counts by area. It uses the latest
contiguous run of observed days ending yesterday, up to 56 days for the daily
level. Observed days may still be incomplete. It adds each weekday's deviation from the full training mean, scaled
by n/(n+26), where n is the number of that weekday in the training window.
This reduces the influence of noisy weekday estimates. Both constants are
heuristics. The default window is 365 days ending yesterday UTC. Tomorrow
is the first prediction. Set window_days to 0 for all history explicitly.

### Historical comparison

On the [Chicago public crime dataset](https://data.cityofchicago.org/d/ijzp-q8t2),
22 district codes had counts on all 731 days of 2023 and 2024. The script
excludes incomplete series because a missing row could indicate missing data.
It uses 52 weekly origins starting January 1, 2024, each with 365 preceding
days, skipping the origin itself and scoring the next seven days. Both
formulas get identical history. This isolates the formula change from date
and ingestion fixes. Across 8,008 district-days, 19 districts improved in MAE.

| Method | MAE | RMSE | WAPE | Mean prediction minus actual |
|---|---:|---:|---:|---:|
| Weekday average | 5.522 | 7.083 | 17.16% | +0.493 |
| Revised | 5.306 | 6.844 | 16.49% | +0.278 |

Reproduce from the repository root with Python, NumPy and pandas. The source
may revise past records. The script expects one row per day and district.

```bash
curl -fsSG 'https://data.cityofchicago.org/resource/ijzp-q8t2.csv' \
  --data-urlencode '$select=date_trunc_ymd(date) as day,district,count(*) as n' \
  --data-urlencode "\$where=date >= '2023-01-01' AND date < '2025-01-01'" \
  --data-urlencode '$group=date_trunc_ymd(date),district' \
  --data-urlencode '$limit=50000' -o counts.csv
python scripts/backtest.py counts.csv
python -m pytest tests -q
```

### Limits

* Historical counts reflect later corrections and reporting delays. This
  comparison uses the city's reported dates and does not replay live ingestion.
  Validate each deployment on its own feeds and measure reporting lag.
* Missing days break the training window instead of counting as zero. Stale
  areas are withheld. True zero days require a certified coverage ledger (the
  separate H3 research tool supports certified complete periods). Monthly UK
  Police rows and records marked monthly or annual are excluded.
* Area names can collide across jurisdictions. Mixed feeds can include
  non-crime events or duplicate reports. Check source and geography before use.
* Risk labels rank expected volume relative to that day's busiest series.
  They do not estimate individual danger. The low and high bounds are
  heuristic and have no verified coverage.
* The React dashboard was reconstructed from the recoverable source prefix;
  its missing original tail could not be recovered byte-for-byte. See
  [frontend recovery notes](docs/frontend-recovery.md). The optional TimesFM
  path has a simulated alignment test only.

## Chicago one-hour dashboard

This independent route works without the unfinished React build. Use Python
3.12 with the project requirements installed. Run these in separate terminals
from the repository root, using one worker and a persistent data directory.

```sh
OPENBLAS_NUM_THREADS=1 python backend/hourly.py --watch
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8090
```

Visit http://127.0.0.1:8090/hourly. Omit --watch for a single refresh. The
worker runs immediately and at five minutes past each UTC hour until stopped.
It retries failures after five minutes. GET /api/hourly/latest, /backtest
and /verified (all under /api/hourly) read the saved JSON. The next whole
Chicago hour is marked expired when it starts. The first prediction issued
for each hour is retained under data/hourly/forecasts. Refresh compares it
with published records once available. The comparison file covers forecasts
within the rolling 210-day dataset. Published counts remain subject to revision.

### Inputs and evaluation

* The City of Chicago Crimes 2001 to Present feed supplies timestamps and
  district codes. Six cached 35-day downloads end before the latest date
  in the feed. Only the 22 configured districts are included. A recent day
  may still be incomplete. There is no live dispatch feed.
* Open-Meteo Previous Runs supplies city-level day-ahead temperature,
  precipitation and wind forecasts. Three-hour temperature and wind changes
  are included. The model uses local wall hours. Repeated fall hours merge
  in historical data and a spring gap may appear as zero. The worker skips
  ambiguous fall targets. Weather is citywide and changes volume only.
* Ridge regression fits the last 140 days of hourly totals with a two-week
  residual adjustment. District shares pool 28-day, hour-of-day and weekend
  patterns. Count estimates are expectations, not individual probabilities.
* Each backtest rolls through 42 days with the current publication gap
  simulated before every day. It uses revised records, not historical
  publication snapshots. The top-five metric divides all incidents inside
  the five highest-ranked districts each hour by all evaluated incidents.
  District counts are not land area. The 80% and 90% figures describe
  historical cumulative coverage across all hours, not a guarantee per hour.
* December 18, 2026 run, October 28 through December 8 evaluation, 24,928
  incidents across 1,008 hourly bins. Mean absolute errors were 5.435
  (weekday/hour), 5.110 (calendar with recent adjustment), and 4.744
  (weather). The latter two captured 30.98% in five districts, versus
  30.08% for the baseline. Reaching 80% and 90% required 16 and 19 districts.
  Monitor prospective outcomes separately before relying on these estimates.

## San Francisco prospective comparison

Run one additional worker with `python backend/sf_live.py --watch`. It polls
[DataSF dispatches](https://data.sf.gov/d/gnap-fj3t) every ten minutes and
writes citywide totals separately from Chicago. See /api/hourly/sf and the
San Francisco section of /hourly. DataSF publishes under ODC PDDL 1.0.
It delays the 48-hour feed by ten minutes. Law enforcement includes parking
enforcement and calls may be unverified. A missing or stale feed can prevent
issuance. Local hours crossing daylight saving changes are skipped.

The first forecast for the next Pacific hour is saved before it begins.
Two ridge regressions use hour of week, with one also using dispatch volume
from three hourly slots before the target. Training uses
[closed dispatches](https://data.sf.gov/d/2zdj-bwza) as a historical proxy.
The input may differ from final counts. The experiment measures whether this
signal reduces error against [police reports](https://data.sf.gov/d/wg3w-h783).
The outcome is distinct incident numbers per occurrence hour, including
non-criminal reports. Scores update from the daily snapshot seven days after
the hour ends, within the rolling 84-day history. Later revisions can
change scores. Only aggregate counts are requested. Forecasts are stored
in data/hourly/sf/issued. This worker does not change the Chicago model.

## Manual dashboard build (no CI/CD)

The GitHub Actions publication workflow was removed. Existing forecast-data
branch history is retained; the separate private hosted Site is not managed
by this repository workflow. Run exports only when explicitly needed.

To reproduce the static build after running both Python workers once, run
`python scripts/publish_dashboard.py public` and serve that directory over
HTTP. Keep public/history across deployments and run
`python scripts/publish_dashboard.py public --restore` before forecasting on
a clean runner. Use requirements-hourly.txt for the standalone workers.

## Incident Atlas

The standalone dashboard at /hourly adds three views. Use #world, #areas or
#audit to open one directly. The original React source is separate.

* World news searches English-language crime and justice headlines from
  16 RSS feeds. Each marker represents an editorial region, not a crime
  location or crime rate. The feed keeps stories published in the past 72
  hours, deduplicates links and uses keyword filters. Coverage is selective
  and classification can be wrong. Links lead to the publishers. News is
  never used to confirm forecasts. The dotted basemap uses public-domain
  Natural Earth 1:110m land outlines.
* Forecasts show Chicago police districts, citywide San Francisco, and
  monthly estimates within one mile of selected city centres in England
  and Wales. They do not represent ZIP boundaries. Police.uk data contains
  public sector information licensed under the Open Government Licence v3.0.
  Monthly estimates use six published months, excluding antisocial behaviour.
  The worker stores counts only. Missing months and values below 20% of the
  six-month median withhold an area for review. This heuristic can also
  suppress genuine drops. The current-month estimate may be issued after
  the month begins. It is unvalidated and separate from the hourly models.
* Missed predictions displays published minus predicted counts. Chicago's
  outside-top-five measure counts all reports outside the five highest
  predicted districts. Missing outcomes stay pending. Use the historical
  simulation selector for all 1,008 evaluation hours and per-district
  review. Predictions in the simulation are rounded to three decimals.
  All time filters use local wall time. The CSV contains the filtered rows.

Run `python backend/headlines.py` and `python backend/regions.py` before the
static export alongside the two hourly scripts. These manual commands preserve
the first monthly estimate via regions.json.
The first monthly fetch makes up to 36 area/month requests. In later runs
it reuses complete months. The hosted public dashboard also attempts RSS
refresh on demand with a ten-minute cache. If a source fails it can show
earlier data with its collection time.

## Admin protection and frontend

Set `FORECAST_ADMIN_TOKEN` in the backend process environment to a randomly
generated secret of at least 32 characters. Unconfigured writes return 503;
incorrect or missing bearer tokens return 401 when configured. Use HTTPS. Enter
the token in the React dashboard admin field to authorize writes; it is kept in
page memory only. Read-only routes remain open; restrict service access when
handling private incident information. Same-origin clients work by default;
set `FORECAST_ALLOWED_ORIGINS` only for explicitly trusted cross-origin clients.
Install frontend dependencies with `npm ci` and build with `npm run build`.

See [historical research](docs/micro-history.md) for archive evaluation.
