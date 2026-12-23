# TimesFM: optional, offline aggregate-count forecasting benchmark

**Status:** architecture and test plan only; no model was downloaded, executed,
benchmarked, enabled, deployed, or licensed for a new cloud service by this
document. The production forecaster, D1 writes, refresh cadence, alert gates,
sharing, and billing remain unchanged.

## Which Google model?

The repository is Google's [TimesFM (Time Series Foundation Model)](https://github.com/google-research/timesfm),
not "TimeFrame." It forecasts numerical time series rather than reasoning about
future individual incidents. See the official
[original research paper](https://arxiv.org/abs/2310.10688).

As of 2026-12-23:

| Version | Capabilities | License / deployment constraint |
| --- | --- | --- |
| 2.5 | 200M parameters, 16,384 context points, up to 1,000 continuous-quantile forecast steps, optional external regressors via XReg | Apache-2.0 weights; suitable for an optional self-hosted experiment |
| 3.0 | 330M parameters, native joint multivariate prediction, historical and known-future covariates, 9 quantiles | Downloaded weights licensed for noncommercial, nonproduction use only; authorized Google Cloud services permit commercial/production use under separate terms |

Official references:
- [2.5 checkpoint and file sizes](https://huggingface.co/google/timesfm-2.5-200m-pytorch/tree/main)
- [2.5 API, configuration and hardware guidance](https://github.com/google-research/timesfm/tree/master/timesfm-forecasting)
- [3.0 checkpoint and license](https://huggingface.co/google/timesfm-3.0-pytorch/blob/main/README.md)
- [3.0 research announcement](https://research.google/blog/timesfm-3-a-zero-shot-foundation-model-for-multivariate-forecasting/)
- [Google Cloud TimesFM documentation](https://cloud.google.com/bigquery/docs/timesfm-model)

The 2.5 checkpoint alone is approximately 925 MB; Google recommends a machine
with at least 4 GB RAM. PyTorch runtime, cache, Python, context tensors,
concurrent work and peak memory are additional. Use a separate CPU/GPU research
environment, starting with one series per batch. Budget at least 2 GB disk for
the model/cache plus Python/PyTorch installation; measure actual peak RAM and
runtime. Do not add these dependencies to Render, the Worker, the frontend or
the production requirements. Do not download 3.0 weights for production or
enable a paid cloud service without explicit authorization.

TimesFM's general-domain benchmark accuracy is not evidence of crime-count
skill. The published checkpoint training corpus includes general time series,
pageviews, historical trends, and synthetic data. It is not an exhaustive
crime archive or a verified violence model.

## Scope and data contract

Reuse reconciled official aggregate counts from the existing
`backend/hourly_archive.py` and `backend/global_hourly.py` interfaces; do not
read individual incident coordinates, identifiers, or personal online behavior
into the model. Existing model candidates remain in
`backend/hourly_models.py`; `backend/archive_benchmark.py` provides a separate
bounded geocoded aggregate archive benchmark.

A forecast series is keyed by provider, geography, category taxonomy version,
count unit, time resolution and reporting time zone. Train/score only series
with that exact scope. Start with city-hour series; evaluate daily series
separately. Do not infer hour-level observations from annual statistics,
headlines, district totals or sparse H3 cells. H3 should not be part of the
first benchmark.

For every aggregate count retain: UTC period start/end, local time zone,
provider publication/first-observed time, archive version or snapshot
fingerprint, count, completeness state, category version and observation unit.
Keep the source availability time separate from the occurrence period.
Reconciled zero is admissible only if the provider confirms the period is
complete. Missing/unavailable, partial, revised-without-vintage, and
unreconciled counts are not zero. Preserve public aggregate series provenance
without retaining personal identifiers.

TimesFM consumes regular numerical sequences. Never delete missing timestamps
and concatenate distant observations as if consecutive. For the first
experiment, require at least 42 regular consecutive validated local-calendar
days, convert each unambiguous local hour to a UTC timestamp, and use a
contiguous UTC suffix. Existing archives exclude incomplete and daylight-saving
transition days; such gaps terminate the suffix. If the resulting context is
too short, exclude and log that series/origin rather than interpolate. Use the
same eligible origins and observations for all compared models. Do not change
existing archive completeness or calibration rules.

## Independent offline smoke test

These are proposed research-machine commands, not an application dependency
change. Follow the system checker instructions in Google's 2.5 API guide
before installing or loading a checkpoint. Run in a new environment with
CPU-compatible PyTorch. Pin the tested package revisions (including the
Hugging Face checkpoint commit) and record their hashes before a full replay.

```sh
python -m venv .venv-timesfm
. .venv-timesfm/bin/activate
python -m pip install --upgrade pip
python -m pip install 'torch>=2.0' --index-url https://download.pytorch.org/whl/cpu
python -m pip install 'timesfm[torch]==2.0.2' numpy
python -m pip freeze > /tmp/timesfm-benchmark-versions.txt
python - <<'PY'
import numpy as np
import torch
import timesfm

model = timesfm.TimesFM_2p5_200M_torch.from_pretrained(
    "google/timesfm-2.5-200m-pytorch"
)
model.compile(timesfm.ForecastConfig(
    max_context=1024, max_horizon=512, per_core_batch_size=1,
    normalize_inputs=True, use_continuous_quantile_head=True,
    infer_is_positive=True, fix_quantile_crossing=True,
))
# Synthetic nonnegative aggregate counts only; this tests the API, not skill.
counts = np.tile(np.arange(24, dtype=np.float32), 42)
point, quantiles = model.forecast(horizon=24, inputs=[counts])
assert point.shape == (1, 24)
assert quantiles.shape == (1, 24, 10)
assert np.isfinite(point).all() and np.isfinite(quantiles).all()
assert (point >= 0).all()
assert (quantiles[:, :, 1] <= quantiles[:, :, 9]).all()
print("Synthetic TimesFM API smoke passed; no crime benchmark performed")
PY
```

This is a documented entry point to the proposed experiment, not a command
already run or guaranteed to work on every platform. Validate package/API
compatibility against the pinned upstream version. Record resource usage and
fail closed on unavailable weights, incompatible package versions, timeout,
out-of-memory, nonfinite or nonmonotone outputs. The existing models remain
available if the optional candidate cannot execute.

## As-of replay and fair model selection

Implement a separate offline adapter around the current
`hourly_models.predictions(train, targets, vector, candidates)` interface.
Do **not** add TimesFM to the existing candidate tuple until all replay and
independent prospective gates are met. The research runner must import the
optional package lazily, only with explicit operator selection.

1. For each frozen issuance origin, filter data to periods whose validated
   publication timestamps were observable by that origin. When vintage
   timestamps are unavailable, reuse the existing conservative source-specific
   lag and label the run **historical revised-snapshot replay**, not genuine
   prospective validation. A present-day archive cannot prove what was public
   at a historical origin. Select models only from evidence known then.
2. Preserve the existing 42-to-180-day training cap for initial comparison.
   Select one frozen regular context per origin. Use the intersection of
   supported origins for all models; report excluded origins and reasons.
3. Include the observation lag in the inference horizon. For example, if the
   last observed hour is January 1 23:00 UTC, and the first target is January
   16 00:00 UTC, the intervening 336 hours are unknown; predict all 336 bridge
   hours plus the target hours, then score only the target slice. The model's
   first output is the hour after its last observed input, **not** the first
   requested target. Compute this offset from timestamps, including time-zone
   conversions. Reject ambiguous, unsupported or larger-than-configured
   horizons. Long-lag Toronto may exceed 2.5's published horizon limit; report
   as unsupported by this candidate rather than compressing time or chaining
   unvalidated forecasts. Choose model `max_horizon` accordingly within the
   documented limit; the smoke configuration above is not universal.
4. At each origin, compare the original mean, weekday-hour average, recency,
   Poisson regression, negative-binomial regression and gradient-boosted
   Poisson models with TimesFM 2.5 on identical target rows. Keep contiguous,
   lag-separated selection and holdout blocks; repeat over multiple rolling
   origins, report performance separately by city, category and resolution,
   and use geographic holdouts before extrapolation. Do not select a winning
   model based on the final untouched holdout.
5. For quantile evaluation capture mean and median separately (the 2.5 output
   includes a mean slice at index 0 and quantile slices 1–9; median is index 5).
   Check exact tensor shape and index semantics for the pinned version. Use
   one consistently defined point estimator across comparisons; record it.
   Evaluate MAE, count deviance where valid, pinball loss, interval score,
   empirical coverage and interval width, including seasonal and high/low
   count groups. Avoid MAPE for zero counts. Negative/nonfinite outputs or
   crossing interval quantiles are invalid; preserve raw outputs for analysis
   and use a separately documented nonnegative clipping rule if pre-registered.
6. Store a local, append-only JSONL replay report (no D1 mutation): source,
   aggregate series key, data fingerprint, issue and observed-through
   timestamps, lag/bridge, model/checkpoint version, seed/configuration,
   immutable target and forecasts, quantiles, observed counts and evidence
   snapshot, error, exclusions and resource usage. Missing outcomes remain
   pending; do not silently change an earlier issuance.

Begin with count-only forecasts: known holiday/calendar and historically
archived weather forecast vintages may be tested separately as public
aggregate covariates. A future covariate needs values known at issuance for
the whole bridge and horizon. Realized weather or future news must not be
used as an input to a past forecast. News volume and public event reports
are not verified crime records; keep their classification/evidence pipeline
separate. No individual personal histories, demographic targeting, private
messages, personal internet monitoring or automatic determinations of
criminality are supported.

## Promotion policy

This experiment may report that the candidate is unsupported or
underperforms. Require repeated paired held-out improvement over pre-registered
baseline, independently reconciled prospective outcomes, calibrated uncertainty,
coverage across multiple locations/time regimes and manageable runtime/resource
limits before considering promotion. Choose numerical success criteria and
minimum samples before looking at outcomes. Existing advisory thresholds and
publication rules are not relaxed by a TimesFM benchmark. No model's output
establishes a particular future crime, person-level intent, public safety,
or that an exact event must occur.

Keep results explicitly experimental until independently verified; an
operational change requires a separate reviewed PR and authorized deployment.
