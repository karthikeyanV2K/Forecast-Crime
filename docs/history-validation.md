# Archive-backed model validation

Run offline from the repository root:

```sh
python -m backend.history_validation > /tmp/history-validation.json
cmp /tmp/history-validation.json data/history-validation.json
```

The pipeline verifies each compressed archive shard against its manifest SHA-256 and row count, checks schemas and annual citywide totals, and preserves missing observations. The report records the hashes of both archive manifests. The offline verifier checks manifest hashes against the committed report. The read-only Worker route `GET /api/history-validation` and frontend bundle consume the same versioned report, both available during Render sleep. This is repository-versioned evidence, not live D1 storage. No migration, new credentials, write route, scheduled task, or model promotion is needed.

## Chicago

Train weekly fixed 168-hour schedules using historical mean counts for the same weekday and local wall-clock hour. Compare a 180-day reference against trailing 365, 1095, 1825, 3650 and 7300 days. Exclude the preceding 21 days from training to approximately account for reporting lag; use at least 12 observed values per group in every candidate. Score the same observed target hours for every method. Choose the window by MAE over 2022–23 and evaluate without reselection over 2024–25. Rolling training may incorporate earlier holdout-era data after the embargo; never fit on target-week observations. These are local clock bins (not UTC elapsed hours across DST).

The 180-day reference is a simple benchmark, not a replay of the existing production engine. At 5.3015 versus 5.6007 MAE, one year improved retrospective holdout error by approximately 5.3%; twenty years was worse (9.2348). No claim of statistical significance or production superiority is made. Historical publication vintages are unavailable and the embargo is only an approximation.

## Annual international data

Keep source datasets, counts and per-capita rates separate. Use each series' most recent contiguous run with at least 13 years. Forecast three years ahead, compare persistence and trailing means of 3 or 5 years (10 or 20 when enough observations are available for all targets). Fit separately for each target; select using three development targets, then score the final three annual targets without reselection. Missing years break runs. Relative MAE excludes zero-baseline series, but wins/ties include them. The median is calculated within each source, not across distinct rates/counts. The benchmark is conditional on series with sufficient archived coverage; series overlap across sources.

India's single 2012 archive is verified but cannot support time-series inference. No missing years or geographic detail are manufactured. Annual evidence does not validate hourly or street-level forecasts. No individual data are used.

## Release gate

Retain previously issued forecasts and verification history in existing D1 storage. Before any production model change, require prospectively timestamped official data, matched baseline and candidate forecasts, independent scoring across locations and periods, uncertainty calibration, and documented review. In particular, no historic backtest is an assurance of personal safety or a precise future incident. This report does not alter forecast refresh or issuance.
