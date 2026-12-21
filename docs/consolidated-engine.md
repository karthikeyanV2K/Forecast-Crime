# Consolidated global crime intelligence engine

This change preserves the existing read-only public dashboard, owner-managed deployment, and scheduled update rotation. It does not claim real-time access to every police report or worldwide forecast validation.

## Release and cold-start acceptance

1. Deploy the Worker first, then Render, from the same merged commit. The authenticated existing storage initialization creates the additional bounded aggregate cache table. No secret changes are needed. Do not give the service secret to the browser or enable public writes.
2. The first successful job may still need a full provider history download to seed an absent or invalid cache. Retained forecasts should remain readable from D1 throughout. Subsequent restarts should restore aggregate inputs and immutable forecasts; refresh only missing/new input periods or independently-required freshness checks.
3. Check the public `/api/hourly/d1-status`, `/api/hourly/refresh-status`, `/api/hourly/coverage-audit` and city/atlas views. Record target, issue time, observed-through date and snapshot publication timestamp separately. A successful job acknowledgment is not proof that a forecast was saved.
4. Verify one same-slot retry, a true cold restart and a normal next-slot run, then check that the original issuance hash remains unchanged and old results remain eligible for scoring. This requires a real deployed instance; local tests cannot certify it. Do not stop, restart, or modify production without approval.
5. A stale or absent source must remain clearly labelled. Never create missing incident counts as zeros or translate national/annual data into local hourly forecasts.

## Data and model coverage

- Source-native historical observations (yearly, monthly, daily or hourly) and provider-specific count units are separate series. Historical revision dates and publication delays are disclosed.
- Country/territory geography is useful as a discovery catalog, not evidence of crime data availability. Not every village, island, postcode or H3 cell has licensed, reliably timed data.
- Only geographically appropriate and sufficiently supported data allow aggregate cell forecasts; deliberately displaced points are not suitable for street-level estimates.
- Validated model comparisons require frozen pre-outcome forecasts, matching provider records, a paired baseline, and independent complete days. Historical replay and retrospective intervals are diagnostics.
- Forecast and observation timestamps must not be retroactively altered to fill missed sleeping-instance hours. Gaps remain visible.
- Storage for mutable training inputs is separate from immutable forecasts and scoring evidence; bounded input caches may be replaced, not historical issuances.

## Remaining work, not hidden by this release

Global incident-level historical archives cannot be promised where agencies do not publish them. Measurable live accuracy takes time as issued target dates mature and delayed reports arrive. Source additions must be checked for rate limits, licensing, schema changes and data completeness before activation. The production cold-start recovery and storage capacity need measurement on actual hosted services after rollout.

### Additional official sources verified locally

- NSW BOCSAR daily workbook: 8 selected state-level category series, 6,117 observations each, 2010-01-01 through 2026-09-30. Source: https://csi.nsw.gov.au/content/dcj/bocsar/bocsar-home/statistics-dashboards/open-datasets/daily-incident-data.html
- France SSMSI: 8 selected national monthly indicators, 131 months each, January 2016 through November 2026. Adjusted indicators, victim counts and offence counts are distinguished. Source: https://www.data.gouv.fr/datasets/service-statistique-ministeriel-de-la-securite-interieure-base-des-series-chronologiques
- Singapore official annual supplements: 255 provider series and 3,215 observations spanning 2011–2025 across available geographic and category breakdowns. Overlapping administrative totals must not be summed. Annual series are not evidence for hourly/H3 forecasts.

The verified downloads are not committed. The adapters retrieve bounded official datasets during refresh. Counts are measurements of selected source series, not unique incident totals.
