# Global forecast learning: phase 1

The daily model compares the stationary weekday count mean, rolling residual
correction, and exponentially recency-weighted weekday count mean. Selection
uses early lag-matched retrospective periods and promotion requires a lower
MAE in a later gate. This is not an independent prospective accuracy test,
and original publication vintages are unavailable. The city-hour model keeps
its existing weekday-versus-mean selection. New forecasts preserve the model,
target, expected values and baseline at issuance.

The dashboard exposes prospective MAE, RMSE, matched days/periods, pending
periods and baseline-paired comparisons. Legacy hourly issues without a
recorded baseline are scored only for their own errors. 28 observed days
(daily) or 14 observed days (hourly) are minimum evidence thresholds, not
statistical significance or claims of model accuracy. D1 snapshots remain
immutable; the rolling summaries use the existing 90-day daily and 32-day
hourly ledgers. No schema or scheduled rotation changes are required.

H3 retrospective calculations estimate geocoded provider records, not all
crime. New prospective cell observations are matched only on days with all
timestamped records geocoded. Existing older matched values are retained as
legacy observations and are not independently recertified.

Remaining: validate every published view against live D1, expand and test
official sources, perform source-specific publication-lag validation, add
calibrated prediction intervals and prospective model promotion, benchmark
H3 on real records, and measure production storage growth. No universal
street-level forecasts or real-time crime ground truth are implied.
