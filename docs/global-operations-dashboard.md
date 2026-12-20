# Global operations dashboard and daily count models

The public dashboard is one responsive page. The left column contains the
official H3 observation map, crime-related headlines and comparison chart.
The right column contains location selection, prospective scoring and
recorded model retraining/correction metrics. Mobile stacks the same panels.
The 249-entry ISO country/territory selector is a catalog, **not a claim of
loaded incident coverage**. Missing countries have no forecast and no zero count.
The existing Chicago/SF hourly and UK monthly model views remain separately
identified by location, interval and provider unit.

## New official daily layer

`backend/global_daily.py` requests only grouped daily provider record counts
from the existing Chicago, San Francisco, New York, Seattle, Dallas and Boston
official portals. No source record or exact incident coordinate is downloaded.
Toronto remains unsupported by this bounded connector. A city needs a complete
contiguous series, with an assumed 14-day publication lag, 84 training days,
15 gap days and 28 rolling evaluation days. A missing day or failed query
withholds a new estimate; previous issuance is retained and marked stale.
The weekday baseline and bias-corrected candidate are evaluated separately;
the correction is used when its retrospective MAE is no worse than baseline.
Revision vintages and reporting completeness are unverified. This model
estimates provider records, not actual crimes or future individual incidents.

Existing authenticated "Refresh all public data" includes the new view.
At most one saved daily snapshot per UTC day is generated in the normal
single-process refresh path. Existing cron configuration is unchanged; the
global daily stage uses the existing atlas refresh scope. Every previous
global snapshot remains immutable and outside existing pruning rules.
The recent 90-issuance ledger per location is carried into the next snapshot;
matched counts can be revised by providers, but issued expected values remain.
No prospective score is asserted until later published counts are available.
D1 capacity must be monitored; this does not solve worldwide 30-year archival
storage and is not a street-level predictive model.

Deploy the Worker first (recognizes global storage view), then Render, then
use the existing authenticated Refresh all button. No new tokens or binding
are required. Verify GET /api/hourly/global and source status after refresh.
If the global view has never been saved, the UI displays unavailable status.
Do not fabricate results or expose admin secrets to public browsers.

Local checks: python -m unittest discover -s tests -p test_global_daily.py;
node --test cloudflare/*.test.mjs; cd frontend && npm run build.

## Worldwide official annual layer

The seven new sources are UNODC homicide victim counts, violent offences,
property/other offences, corruption, trafficking and environmental offences,
and World Bank/UNODC homicide rates (per 100,000 people). They are annual
national/provider-jurisdiction observations, not street-level incident
predictions or comprehensive crime totals. Overlapping categories and rates
must never be added together. The rate series extends to 1990; count series
have different start years and reporting gaps.

The live local source-validation run found 214 ISO country/territory codes
with actual observations, 33,986 valid series-year observations, and 878
eligible forecasts across 99 codes. The numbers describe this run, not
permanent coverage. The other countries are explicitly historical-only or
unsupported. Annual estimates target the following year; a contiguous
series, at least five training years, three horizon-matched retrospective
checks, and a maximum four-year horizon are required. Earlier forecasts
remain unchanged; later observations are matched to their original estimate.
Retrospective accuracy is not prospective accuracy.

The existing authenticated full atlas refresh writes each annual view
independently, verifies the readback, and checks reports weekly. Normalized
source hashes prevent duplicate large payloads when the source has not
changed; a small national-index receipt records the check. Old snapshots
remain immutable. The largest initial report was about 1.04 MB; existing
D1 row/body limits apply, and storage/growth must still be monitored.
No new credentials, tables, automation or public write endpoint are required.
These local checks did not write to production D1.

## Hourly city schedules and H3 estimates

The new global-hourly view uses a fixed, bounded connector registry for
Chicago, San Francisco, Seattle, New York, Dallas and Boston. It requests only
row identifiers, occurrence timestamps and available coordinates, compares
control totals before and after paging, rejects duplicate IDs, truncated
pages and incomplete day coverage, and discards raw records after aggregation.
Date-only records are not treated as midnight events. Source revisions may
still occur during a run; provider publication vintages are unavailable.
Toronto and UK feeds remain unsupported for this hourly layer; other
countries have no verified hourly connector.

The model uses 84 historical days with a 14-day assumed reporting lag and
42 training days; a 14-day rolling lag-matched evaluation compares weekday
hour means with overall hourly means. Target is the next local calendar day,
with 24 expected provider-record counts issued together; daylight-saving
transition days are excluded. This is not an emergency feed, crime certainty,
or an independent accuracy claim. The same holdout selects the candidate,
so prospective scoring remains essential. Each H3 resolution-8 model
predicts a **daily** aggregate, not individual event locations or hours.
Cells are selected using training-only counts (minimum 30 records, maximum
100 per city), with >=80% geocoding completeness per day and valid bounds.
H3 resolution 8 has an average edge length of about 460 m, not diameter.
No exact incident coordinates or identifiers are persisted. Low-data cells
and unsupported locations are unknown, not zero.

The dashboard displays the 24-hour schedule and optional daily H3 map layer,
separate from sampled observations. Preserved day schedules and H3
issuances are matched with later available local-date outcomes. The latest
32 day ledgers carry forward scoring state; all older immutable snapshots
remain saved. New sources are checked once per UTC day through the existing
full refresh; no new scheduler or credentials.

## Storage compression and capacity guard

New national and global-hourly payloads are stored as gzip/base64 when that
is smaller, with the same SHA-256 of original JSON and bounded verified
decompression on read. Old uncompressed snapshots remain readable; there is
no destructive migration or deletion. The seven earlier local national
snapshots total ~2.68 MB uncompressed and ~0.43 MB gzip/base64 (84% reduction
measured locally). Actual D1 size includes indexes and overhead.
Cloudflare free D1 allows 5 GB total across databases, but only 500 MB per
database (see https://developers.cloudflare.com/d1/platform/limits/).
New atlas writes stop before 400 MB using D1's size_after metadata when
provided. Earlier forecasts remain intact. This is headroom protection,
not unlimited archival: production limits, Worker compression CPU cost,
and actual long-term growth need monitoring; no paid storage is enabled.
Deploy Worker first, then Render, then manually refresh and verify the
global-hourly view. No production database write was performed here.

## Global geographic explorer and subnational records

The public read-only `GET /api/world-coverage` geographic catalog uses pinned
ISO 3166 country/subdivision codes and GeoNames cities15000 (population over
15,000 plus included administrative seats). Local validation produced 249
ISO countries/territories, 5,046 subdivisions and 34,006 populated-place
catalog entries (including separately labeled non-ISO Kosovo). Search and
paging are bounded by country; `?country=CO&q=Medellin&offset=0&limit=100`
is an example. Coordinates are the gazetteer's place reference locations,
not crime locations. Catalog presence does not prove crime coverage; every
physical island, village, street and locality is not in this inventory.
GeoNames attribution and licensing metadata accompany the API.

Nine independently saved subnational report views add Eurostat's official
police-recorded offence series (NUTS levels 1/2/3) and Colombia Ministerio
de Defensa annual department/municipality victim counts. The live local
Eurostat checks returned 146,564 numeric observations in 12,440
category-region series spanning 1,856 region codes in 35 reporting countries;
5,804 series qualified for the annual forecast model. NUTS 1/2/3 levels
overlap and must not be summed. Island geography follows the provider
labels and distinct NUTS codes; overseas territory aliases are explicit,
never guessed from names. Source: https://doi.org/10.2908/crim_gen_reg.

Colombia: two official grouped report runs, homicide and personal injury,
cover 1,141 and 1,149 department/municipality series, respectively; 51
and 174 eligible annual forecasts. Control counts and total victims were
verified before/after retrieval. 2,039 and 5,308 complete-month annual
observations passed normalization; other region-years lack all twelve
reported months and remain unknown. Provider raw records overlap categories
and geographic levels, so do not sum regional series. Source links:
https://www.datos.gov.co/d/m8fd-ahd9 and https://www.datos.gov.co/d/jr6v-i33g.

All new regional report views use existing weekly source-hash checks,
immutable forecast issuance retention, gzip/base64 storage and the capacity
guard. The SQL migration `cloudflare/coverage-audit.sql` is additive,
optional, and also automatically applied through authenticated init. The
public `/api/hourly/coverage-audit` returns current derived evidence by view
and identifies unpublished or pending-index snapshots. Admin-only
`POST /api/hourly/coverage-backfill?view=...` indexes an already published
snapshot, without modifying original issuance; the storage API exposes
capacity diagnostics to the service credential. No live storage mutations
were performed during development.

A worldwide gazetteer and annual regional data do not imply worldwide
hourly/H3 forecasts. The existing hourly/cell layer is only available where
timestamped, geocoded official data pass completeness requirements.

### Next-stage hourly cells and detailed geography

The hourly model additionally issues a 24-hour count schedule for up to
12 H3 resolution-8 cells per eligible city. Selection requires at least
120 training records and activity on at least 12 pre-holdout days; a
lag-matched replay compares weekday and mean models. Values are aggregate
provider counts, not times or locations of individual events. Existing
daily H3 and city forecasts are retained. Later complete reporting windows
are used to score immutable schedules; only the current bounded 32-day
window is returned, while D1 keeps original global-hourly snapshots.
No extrapolation to unobserved cells or cities.

Austin's official Crime Reports source exposes occurrence dates and local
numeric HHMM times, not coordinates in its current schema. Its hourly
connector must pass the same complete-day checks and withholds H3 rather
than guessing coordinates from census block groups.

GeoNames full country extracts can optionally be imported into a separate
read-only gazetteer index on the backend. Download the relevant official
country ZIP from https://download.geonames.org/export/dump/ (CC BY 4.0):
```sh
python backend/geography_detail.py MT MT.zip /path/to/geography
export GEONAMES_DETAIL_DIR=/path/to/geography
```
Repeat by country. Includes all eligible named populated places and named
island/archipelago features in each imported extract, not every physical
island or settlement on Earth. Imports are atomic, bounded and offline;
public requests only query an existing index. If no index exists, the
cities15000 catalog remains available. Free Render instances do not have
persistent local storage; provision indexes on durable storage or rebuild
at deploy before enabling the path. This is separate from forecast D1
capacity; do not put the complete unfiltered world gazetteer into D1.

### D1 rollout and independent verification

No new database or secret is required. Deploy this Worker and Render
revision using the existing FORECAST_DB binding and matching storage
secret. The existing scheduled forecast refresh calls authenticated
/storage/init (full path /api/storage/init) and runs the schema statements
idempotently. The dashboard's admin Storage check does the same. No
manual SQL is needed when this succeeds; the optional additive standalone
coverage-audit.sql is only for a missing audit table after initialization.
Do not drop archive tables or immutability triggers.

GET /api/hourly/d1-status is served directly by the Worker; it checks
the latest Chicago and SF snapshot hashes and matches each against its
immutable archive hash. No Render fallback or token is used by this
public read. The public job receipt alone describes the worker's result,
not independent archive verification; the new endpoint supplies the
independent check. A missing/mismatched archive or absent D1 binding
fails closed. The dashboard shows this receipt separately from model status.
GET /api/hourly/coverage-audit lists regional and H3 coverage; a saved
view is not proof of broad geographic forecasting accuracy.
