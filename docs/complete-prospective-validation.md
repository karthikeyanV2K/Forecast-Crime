# Complete-date prospective verification and uncertainty

The existing country/city models are unchanged in meaning: estimates are counts of records in each official dataset, not predictions of specific incidents, people, addresses or personal safety. This phase improves only the accounting of issued and observed forecasts, and does not infer data for locations without sufficient evidence.

## Evidence and baseline

- `matched_days` retains its backward-compatible meaning: at least one forecast period matched a later provider count. `complete_days` requires every period of that issued day to be matched (24 for hourly, one for daily). `partial_days` is the difference. Provisional error metrics can be shown with incomplete observations, but `state=scored` requires the minimum number of complete days (currently 14 hourly and the calling model's chosen threshold otherwise).
- `skill_state` separately requires the threshold of days with all periods matched against a baseline frozen at issuance. Legacy forecasts with no frozen baseline are not silently assigned one. `paired_improvement_pct` is improvement on identical matched periods, not guaranteed forecast skill. `interval_state` distinguishes provisional observed coverage from the minimum observed interval-day count.
- City-hour ingestion does not assign new observed vectors for days with invalid/missing occurrence hours. An invalid date that cannot be localized prevents new outcome matching across that source window. Historical forecasts are preserved. A previously recorded reconciled observation is not replaced by a partial fetch.
- H3 summaries `h3_prospective` and `h3_hourly_prospective` evaluate only cells issued on each day. All issued cells/periods must match for a complete day. The daily and hourly H3 baselines are frozen with new issuances, never backfilled against legacy forecasts. A missing cell is not an observed zero. City source timestamps and geocodes must both reconcile before new H3 outcomes are attached. H3 precision is aggregate and selected, never street-level prediction. No expansion to anonymized/unverified source coordinates.
- Provider observations may be revised after publication; these metrics measure agreement with currently stored provider records, not ground-truth crime and not a claim that prospective vintages are unrevised.

## Bands from actually issued forecasts

In sources using the bounded US city-hour ledger, the model now optionally computes a 90% nominal simultaneous 24-hour residual band from the most recent 28 complete, reconciled outcomes of earlier, same-model immutable forecasts, before the reporting cutoff. The maximum absolute residual per day is used with the existing conservative rank rule. Duplicate dates, late-issued forecasts, unverified observations, future outcomes and other model versions cannot calibrate this band. The band is absent if fewer than 28 eligible days exist.

The method `hourly_daily_max_abs_issued_residual` is distinct from retrospective replay bands. It uses actual frozen historical issuance residuals when they become available, not an additional expensive feed download. Future coverage is unverified until actual matching outcomes arrive. Earlier bands remain unchanged; no fabricated uncertainty for a new source. The bounded city ledger grows from 32 to 64 recent issuances to support the publication lag and calibration sample. H3 remains bounded to 32 issuances.

The changes require no D1 migration, new credentials or cron setting. Older snapshots remain readable, and new fields are optional additions. Full production synchronization and prospective accuracy remain pending deployment and enough later observations.
