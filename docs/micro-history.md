# Global H3 crime-history research (phase 1)

This is an **offline evaluation tool**, not a live service, deployment, or claim
of worldwide incident availability. It can consume one official local incident
series from any jurisdiction using a normalized CSV, or a supported existing
official city connector's stored incidents. The separate manual archive command
below collects bounded historical windows. Neither research command changes
live forecasts, jobs or databases.

H3 resolution 8 has an average hexagon edge length of about 461 m and an average
area of about 0.74 km²; cells vary. It is not a 461 m diameter.
See [H3 cell statistics](https://h3geo.org/docs/core-library/restable/).

## Data requirements

For each jurisdiction/official series, first document:
- earliest/latest dates actually covered, gaps, release delays, and changes in
  definitions or geocoding;
- whether coordinates are anonymized or displaced, and what offense/report
  unit the source records (an offense, report, incident, etc.);
- the official source URL and local calendar-day convention;
- completeness for the **same** reporting scope throughout the supplied period.
  Omit incomplete/recent days; split the experiment at material reporting breaks.
  Do not certify a period merely because there is a first and last incident.

Use all trustworthy daily history available, including 29–40 years where it
exists. There is no universal 29–40 year geocoded dataset. National annual
statistics, news (including GDELT), and monthly street maps must not be
substituted for daily incident records. Never infer daily coordinates from
regional totals. For overlapping sources, harmonize and deduplicate first.

Normalized CSV header: `source_id,date,lat,lon` (unique official record
identity, ISO local date e.g. `2018-12-31`, WGS84 coordinates). Exclude records
outside the certified dataset before export; invalid dates/coordinates or
conflicting duplicate IDs fail rather than silently alter counts. Exact
duplicate IDs/coordinates/dates are counted once. If location data is missing,
audit that gap before certifying completeness. One dataset per run keeps city
boundaries and different reporting units from being mixed. Different cities
need independent coverage manifests and evaluations.

Existing database source IDs supported: `chicago_crime`, `nyc_crime`,
`sf_crime`, `seattle_crime`, `boston_crime`, `dallas_crime`, `toronto_crime`.
These are existing connectors, not a certification of their historical
availability, local date correctness, or successful full backfill. SQLite
access is read-only. For other cities, use the normalized CSV interface.

Example coverage manifest (illustrative only; do not copy as a certification):

```json
{
  "dataset": "official_city_incidents",
  "jurisdiction": "Example city, country",
  "provenance_url": "https://example.org/official-incidents",
  "start": "2001-01-01",
  "end": "2025-12-31",
  "complete": true
}
```

## Run

From repository root:

```bash
python -m pip install -r requirements-micro.txt
python -m backend.micro_history --csv incidents.csv --coverage coverage.json \
  --output evaluation-2025.json --horizon 7 --folds 8
# Or use an existing local DB; manifest dataset must match the source ID:
python -m backend.micro_history --db data/crime_engine.db --source chicago_crime \
  --coverage chicago-coverage.json --output chicago-evaluation-2025.json
```

Reports are created with exclusive file creation to preserve previous reports.
By default only aggregate evaluation metrics are saved. Add
`--include-candidates` to include non-published, unvalidated cell-level expected
counts and baseline counts for the days immediately after the last certified
complete date; a historical cutoff produces historical estimates, not a
current forecast. No raw records or individual-level predictions are published
by this tool.

## Model and evaluation

Each incident is indexed into H3 resolution 8. The model is a weekday
count-rate estimate with exponential age weighting (365-day half-life) and
Gamma-Poisson-style shrinkage toward pooled eligible-cell weekday rates.
The baseline is each cell's trailing 56-day daily mean. A cell is eligible only
if at least 20 incidents occurred during the trailing 56 complete training
days; training requires 90 complete days. Sparse or unseen cells are **not**
scored as zero-risk. This threshold is an initial research choice, not a
validated universal operating threshold.

Non-overlapping rolling test windows use only earlier dates and training-selected
cells. Report mean absolute error and mean Poisson deviance for both models,
alongside total incidents and the proportion within eligible cells. Missing
scores are JSON null rather than evidence of accuracy. Coverage can be low,
particularly outside urban centers. Compare real data with the baseline before
adopting any model; a low MAE alone does not establish practical accuracy.

Historical records are reports, not ground truth of all criminal activity:
under-reporting, policy/recording changes and location masking can bias results.
These estimates are research outputs, not individual risk predictions or
recommendations for enforcement or safety decisions.

## Official archive collection and evaluation

Run the bounded public Socrata archive collector manually, for a historical
window ending at least 31 days ago. It reconciles downloaded geocoded daily
counts against provider-side counts before and after pagination, checks for
missing days and duplicate IDs, and reports the fraction of published records
with coordinates. This validates the published geocoded snapshot, not all
incidents. No raw coordinates or individual records are published.

```sh
python -m backend.archive_benchmark chicago --start 2024-01-01 --end 2024-05-31 --output chicago-eval.json
```

Other adapter IDs: `newyork` (historic NYPD complaints), `sanfrancisco`
(DataSF incident report rows). Their different reporting units must not be
pooled; inspect metadata and validate each separately. Additional jurisdictions
can use the normalized CSV interface with documented provenance. Chicago's
official dataset starts in 2001, NYPD historic complaints in 2006 and DataSF's
current series in 2018. UK Police street-level data is monthly and therefore
not valid daily ground truth. Worldwide archive availability remains unverified.

- [Chicago Crimes 2001–present](https://data.cityofchicago.org/d/ijzp-q8t2)
- [NYPD historic complaints](https://data.cityofnewyork.us/d/qgea-i56i)
- [DataSF incident reports 2018–present](https://data.sf.gov/d/wg3w-h783)
- [UK Police open data](https://data.police.uk/data/) (monthly, excluded)

Historical research results are not prospective proof; live model deployment
requires separate validation.

## Next phases

1. Inventory and validate worldwide official archives, one jurisdiction at a
   time; automate reproducible, rate-limited archival imports and manifests.
2. Move deduplication/aggregation to disk-backed partitioned storage for large
   files (phase 1 retains record identities and sparse counts in memory).
3. Compare short windows against older recency-weighted data, tune only on
   training/validation, then evaluate on an untouched prospective holdout.
   Compare negative-binomial/hierarchical spatial models, calibrated intervals,
   and coarser H3 parents for low-volume areas.
4. Only after coverage, bias, predictive accuracy, and uncertainty are assessed,
   consider a separately reviewed product integration. No deployment or
   scheduling change is included in phase 1.
