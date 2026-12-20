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
