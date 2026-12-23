# Global aggregate event replay engine — Phase 1

This is an independent offline engine, not a new production API or a replacement of the existing scheduled forecasts. It is compatible with the current repository's validated city archive view. No production storage, auth, sharing, billing or scheduler changes.

## What is runnable
- `backend/event_replay.py`: versioned, append-only observations and forecasts with explicit availability, UTC bucket boundaries, source/series identity, and artifact hashes. Unknown/sampled/partial rows never become zero. Results are frozen at issuance; later revisions remain separate. Verification requires the exact frozen issue and a comparable observed count from the same series.
- `scripts/event_history.py`: local JSONL ingest, existing validated hourly-capture bridge, timeline, retrospective as-of replay, descriptive rarity/cause profile, curated media context ingest and optional TimesFM comparison.
- `backend/event_timesfm.py`: optional local TimesFM **2.5** candidate wrapper, using the latest contiguous known counts and bridging the reporting lag before selecting target outputs. Compare on paired matched observations against frozen baseline and selected conventional model. No automatic checkpoint download; no Torch or TimesFM added to Render requirements. Actual checkpoint has not been executed.
- Source discovery and licensing/precision gates: [catalog](global-event-source-catalog.md); [model benchmarking plan](timesfm-benchmark-plan.md).

### Forecast vocabulary
Counts are provider-reported counts, not future incidents, individual criminality, or personal danger. All estimates here are experimental and are not eligible to trigger public warnings. Official crime, political/organized violence and lawful public activity have separate source/category constraints. Public event projections are regional/country aggregate day-or-coarser windows. No exact violent event, identity, address, online behavior, account or private communications are modeled. Observations and media evidence are separate. Multiple publishers reporting the same cluster is contextual corroboration only, not an incident verification or count.

The pilot models are mean, seasonality and recency-weighted means, selected using earlier authentic captures. The model with lowest replay selection error is used only when enough matched periods exist; otherwise the mean is an unvalidated research baseline. Sparse, stale or incomplete series are withheld. Intervals use selection residuals and are not prospectively calibrated. As-of replay is not prospective forecasting unless predictions were actually published at that date.

## Local commands

Capture a validated global-hourly snapshot from the existing public view (read-only). Record the **actual retrieval UTC timestamp** separately. Do not substitute an assumed historical publication date for newly recovered data.

```sh
python scripts/event_history.py --db ./research-event-ledger.sqlite import-hourly-capture ./global-hourly.json --retrieved-at 2026-12-23T06:55:33.478Z
```

The timestamp is an example from the audit; for your own capture use its actual timestamp. Source totals may cover only selected incident types. Arbitrary JSONL imports require curated official geographic codes, authenticated source provenance, native category definitions, verified licensing and honest publication/capture metadata. The offline ledger does not itself prove a source hash or timestamp is authentic. SQLite triggers prevent regular UPDATE/DELETE/REPLACE; file owners can still alter the database, so it is not cryptographic tamper-proof storage. Do not expose this CLI as a public ingest endpoint.

```sh
SERIES='{"source":"chicago","area":"US-CHI","level":"city","category":"provider_reported_total","period":"hour","definition":"global-hourly-archive-v1","native_code":"provider-total"}'
python scripts/event_history.py --db ./research-event-ledger.sqlite timeline --series "$SERIES" --origin 2026-12-23T08:00:00Z --horizon 3
python scripts/event_history.py --db ./research-event-ledger.sqlite profile --series "$SERIES" --origin 2026-12-23T08:00:00Z
python scripts/event_history.py --db ./research-event-ledger.sqlite replay --series "$SERIES" --origins '["2026-12-22T08:00:00Z"]' --evaluate-at 2026-12-23T08:00:00Z
```

A historical replay predating the snapshot capture cannot train from that snapshot. To evaluate genuine historical cutoffs, collect authenticated historical publication vintages or collect future immutable snapshots over time. A dry proof using the real source capture cannot be substituted for independent outcomes.

Optional TimesFM offline comparison with authorized local model weights (not installed or downloaded by this work):
```sh
python scripts/event_history.py --db ./research-event-ledger.sqlite benchmark-timesfm --series "$SERIES" --origins '["2026-12-22T08:00:00Z"]' --evaluate-at 2026-12-23T08:00:00Z --horizon 1 --checkpoint ./reviewed-timesfm-2.5
```
Use a series with genuine prior publication vintages and subsequently observed comparable outcomes. The benchmark code is tested with a fake deterministic model; the actual pretrained model is not validated here.

## Captured-data proof (2026-12-23)
Existing public global-hourly archive saved as of 04:08:07 UTC and retrieved during the 06:55 UTC read-only production audit. Only reconciled regular-day aggregate vectors from archive states marked verified were imported.

| Source | Imported hourly buckets | Offline forecast at simulated 08:00 UTC | As-of observations before capture |
|---|---:|---|---:|
| Chicago | 2,664 | Research mean issued | 0 |
| San Francisco | 2,664 | Research mean issued | 0 |
| Seattle | 2,664 | Research mean issued | 0 |
| Dallas | 2,664 | Research mean issued | 0 |
| Austin | 2,664 | Research mean issued | 0 |
| Toronto | 7,008 | Withheld (stale) | 0 |
| Boston | 0 | Unavailable | 0 |
| New York | 0 | Unavailable | 0 |

**Total: 20,328 aggregate hourly buckets**, not unique individual crimes. No historical matched replay evidence from this one capture, no real TimesFM accuracy claims, no verified future events. No data or model artifact committed to GitHub. Local SQLite proof occupied about 31 MB including frozen research issues (not a D1 capacity estimate).

## Remaining production work
- Confirm lawful use and completeness of each source, build resumable archive adapters, version definitions and geographic IDs from official registries, collect genuine publication vintages. No single source covers all world history.
- Legacy general ingestion still overwrites revisions, has keyword-based cause labels and sampled archives. This new engine deliberately avoids those inputs; correction of the legacy stored records requires migration and provenance review rather than silently rewriting history.
- News ingestion here accepts only curated aggregate area/time/category plus publisher grouping and story cluster. Automated multilingual extraction, deduplication and source independence verification need an audited adapter; regional RSS editions do not establish incident locations.
- Extend independent time/geographic holdouts and model calibration, source-coverage-aware rare-count testing, and reliable public announcement ingestion. Do not promote the model before independent validation.
- Integrate timeline UI and serving API only after validation. Review scalable archive storage separately; D1 remains a serving/immutable forecast ledger. No production changes in Phase 1.
