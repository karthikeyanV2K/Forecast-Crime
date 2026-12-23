# Forecast-Crime advisory readiness audit — 2026-12-23

Base revision reviewed: `878273e398593af8318ed9659a04347fd76917d1` (PR 23 merged).

## Production observation (read-only)
At 06:55 UTC, the public D1 status returned `saved_and_verified` for Chicago (2026-12-23 01:00 local) and San Francisco (2026-12-22 23:00 local). The 06:07–06:08 UTC scheduled refresh reported completion. This checks publication, not prediction accuracy. The independent global-hourly view was captured with `fetched_at=2026-12-23T04:08:07.234525+00:00`.

| Location | Citywide hourly | H3 hourly schedules | Matched H3 hours |
| --- | --- | ---: | ---: |
| Chicago | Available | 12 cells | 0 |
| San Francisco | Available | 12 cells | 0 |
| Seattle | Available | 0 | 0 |
| Dallas | Available | 0 | 0 |
| Austin | Available | 0 | 0 |
| Toronto | Available | 0 | 0 |
| Boston | Insufficient source | 0 | 0 |
| New York | Insufficient source | 0 | 0 |

The worldwide dashboard can represent unknown coverage and navigate geography; it does not provide validated street-level predictions worldwide. National annual statistics, news stories, citywide forecasts, and daily H3 estimates cannot establish next-hour street-level incident risk. Citywide publication and a historical backtest cannot substitute for prospective cell-level evidence. Existing issued estimates and raw D1 retention rules remain unchanged.

## Corrections in this branch

* Correct mixed-model snapshot metadata: most citywide models use v3, but Toronto has a distinct v1 engine.
* Browser-only opt-in proximity advisory using the current hour and next source-local hour, with actual polygon distance and local time range.
* Fail closed unless same-cell past issued forecasts, paired frozen baseline and independently reconciled observations meet the pilot evidence gate. Exclude duplicate dates, unknown truth, stale or retained forecasts, inaccurate GPS and forecast periods with ambiguous repeated clock hours.
* Pilot elevated-count threshold: at least 2 and at least 50% and 1 report above baseline; at least 14 complete matched target days, 10 predicted and 10 observed elevated periods, 80% precision, 50% recall, and 10% reduction in absolute count error against baseline. These thresholds are engineering choices, not certified risk bounds or a personal safety guarantee.
* Location never leaves the browser. Notifications require separate explicit permission, and are supported only while the page is open/active. No push subscription, public writes, background tracking, admin endpoint or storage migration added.

## Verification

* Backend: 155 tests passed, 16 subtests passed; existing dependency deprecation warnings.
* Worker and frontend: 64 tests passed, including synthetic positive and negative advisory cases and the captured live snapshot (zero eligible advisory windows).
* Production frontend build passed; the existing main JavaScript chunk remains above the size warning threshold.
* Chromium smoke tests across 14 viewport sizes: forecast horizons, unavailable location, navigation, map layer toggles, diagnostics and mobile overflow; synthetic GPS enable/stop in three sizes; no runtime errors or writes. Tests use captured public read-only fixtures, not real GPS; no actual eligible production notification or physical-device background delivery was tested.

## Remaining readiness gates

1. Expand reliable timestamped/geocoded sources, not fake coverage. Address incomplete Boston/New York history, missing geocodes or limited history in other sources, and international country data licensing/coverage.
2. Collect sufficient independently reconciled H3 outcomes and establish prospective calibration, interval quality and performance across locations and subgroups. Assess alert false positives/missed elevated periods and report them transparently. Revisit thresholds only against separate validation and prospective outcomes.
3. An opt-in native application or suitably supported platform integration is needed for reliable background location checks; a web page cannot guarantee alerts before entering an area when closed. Alerting about actual events should depend on authoritative emergency alerts, not statistical forecasts.
4. Define sustainable archive retention/storage capacity before claiming worldwide historical or hourly support. No deployment, production writes or infrastructure changes made in this audit.
