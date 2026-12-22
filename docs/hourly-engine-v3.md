# Hourly engine upgrade: scope, verification, and limits

## Production path

The seven Socrata/CKAN city adapters now download and reconcile bounded
28-day partitions (split recursively if a provider row budget is exceeded).
Raw incident rows are transient. The 84-day recent window is retained for
H3 coverage; validated, complete local city-hour vectors are retained for
up to 365 days in the saved global-hourly snapshot. One additional older
28-day partition is attempted per successful production source refresh.
The prior validated archive is reused after a cold start; rejected/incomplete
older partitions do not generate zeros or block a current forecast. Toronto
retains its source-specific grouped-count model and long reporting lag,
but also contributes its validated city-hour archive.

Citywide selection runs six fixed candidates: hourly global mean,
weekday-hour mean, exponentially weighted recency, regularized Poisson
regression, negative-binomial regression (estimated training-only
dispersion), and Poisson gradient boosting. Selection and holdout are
two disjoint seven-day blocks; both the fitting data and model-selection
outcomes obey the assumed publication lag. The chosen model is frozen
before the later holdout; even when it loses, the score is reported.
Training uses up to 180 complete city-count days; if the longer archive
or an estimator is unavailable, the old lagged historical-average model
is used and disclosed. The new model version deliberately does not reuse
old-version calibration intervals. Existing target issuances are not
rewritten. The H3 estimator remains the original conservative selected-cell
average model and is not forced to match the citywide estimate.

Observations are attached only to previously issued target days whose
publication-lagged timestamps reconcile. A recorded observation timestamp
changes only when actual published counts change. Historical hourly H3
geometries are reconstructed from the original H3 identifiers, not the
latest cell selection. The dashboard rejects late issuance at the precise
source-local hour boundary, including ambiguous repeated hours.

## Durable older archive

The existing authenticated Worker/D1 snapshot protocol accepts narrowly
validated private keys `hourly-history:<source>:YYYY-MM`. The public API
does not expose this partition endpoint. Each partition holds only
validated aggregate day/hour counts, no incident coordinates or IDs.
A new revision is an immutable snapshot; previously saved validated days
are merged, not deleted. Each global-hourly refresh attempts at most one
changed older monthly partition per successful city, then verifies readback
before recording its manifest. Failure is visible as pending retry and does
not prevent current forecast publication. This uses the existing size guard
and schema; no new billing, public write access, or scheduled trigger.

For a trusted server with the already-configured service secret, the
owner-only resumable historical migration is:

    python backend/backfill_hourly_archive.py chicago --start 2010-01-01 --end 2011-01-01 --max-months 2

A run verifies existing complete monthly partitions before skipping, and
publishes only reconciled complete months (excluding DST-transition days).
The returned next_month is an explicit resume cursor. Provider gaps stop the
run instead of inventing counts. The command does not change forecast
issuances, schedule, sharing, or billing. It has not been run against live
D1 by this PR. Its older partitions are durable storage, not automatically
included in the bounded 180-day production model training window.

## Real-data retrospective benchmark (Chicago)

Read-only queries to the City of Chicago Crimes 2001–present dataset
(`ijzp-q8t2`): 2026-09-01 inclusive to 2026-12-01 exclusive. The hourly
grouped total reconciled with a separately retrieved daily grouped count
on each of 91 calendar days, 58,200 reported records. The autumn DST
transition day was excluded from the 90 regular-day model vectors.
Validation ends 2026-11-08; holdout ends 2026-11-30. Both obey the
14-day assumed lag; publication vintages are unavailable.

| Candidate | Selection MAE |
| --- | ---: |
| Hourly mean | 5.0486 |
| Weekday-hour mean | 4.7219 |
| Recency | 5.0226 |
| Poisson regression | 4.6865 |
| Negative binomial | 4.6995 |
| Gradient-boosted Poisson | 4.7288 |

Poisson was selected. The separate seven-day holdout MAE was 5.4976
records/hour versus 6.4060 for the simple mean (about 14.18% less MAE).
This is a historical evaluation on the provider's current published
snapshot, **not** verified prospective accuracy. One city and one
holdout do not establish worldwide model skill.

## Explicit remaining work

- Current data sources remain limited. Boston/New York may still be
  unavailable, and Dallas may retain older schedules.
- No new category-level or worldwide village/island source coverage has
  been claimed. National annual and news data are not hourly incidents.
- H3 is restricted to eligible selected cells (100 daily, 12 hourly per
  city); no individual incident or address forecasts.
- The 365-day rolling history and monthly archive migration are not a
  completed 30-year historical collection. The migration needs authorized
  execution and provider-specific availability checks.
- The 14-day assumed reporting lag (100 days Toronto) is not a promise
  of reporting completeness or live ground truth.
- D1 storage, provider quotas, free Render CPU/RAM and cold starts need
  production monitoring after merge. The main frontend bundle still
  raises a size warning. No deploy or production writes were performed.
