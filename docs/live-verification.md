# Read-only deployment checklist

Do not treat a geographic name, news article, or missing feed as a measured crime outcome.

## Deployment audit, 20 December 2026

The public deployment was still running the pre-PR-15 UI. Browser checks showed:
- 249 country/territory choices, 5,046 subdivisions, 34,006 catalog places; the India result contained 3,779 catalog entries.
- Country transitions tested: India, United States, United Kingdom, Colombia, Japan, South Africa, Australia, Antarctica. A stale India page/count could remain visible after another country was selected.
- US hourly list had two saved city forecasts. Daily/monthly/annual selections did not have loaded estimates at the time of inspection. Other selected countries had no loaded forecasting series.
- Coverage map loaded; observations and H3 forecast map reported HTTP 503. News list showed 42 loaded items; region/category and sorting controls changed the list.
- Chicago and San Francisco D1 receipt checks succeeded. Their comparison panels had no matched actuals at the time of inspection.

This is not a certification of every location. No production writes were performed.

## Repair and acceptance criteria

After deploying the updated branch, manually repeat browser checks at 320, 390 and 1440 px:
1. Country, subdivision, city search, pagination; rapidly switch countries. No stale results from the previous selection.
2. All interval filters, category/place search, list selection, calculation chart, comparison and retrain panel must refer to the same series.
3. All map modes; zoom, reset, current-hour timeline, individual eligible aggregate cell selection, street map and available external imagery.
4. News region/category/search/sort and show-more. News never counts as an incident observation.
5. D1 receipt, saved source health, job result and coverage audit. Require real source snapshots before claiming forecast availability.
6. For every available series, compare only the same provider, unit, geographic aggregate and target period. Unknown is not zero.
7. Verify the deployed dashboard exposes no public admin or injection controls; authenticated machine-only storage remains separate.

The backend now distributes atlas work across existing hourly UTC slots (one view per job) instead of a long once-daily sequential task. Both city jobs still run each hour. All 21 atlas views have a daily slot; the first three repeat. This changes job work distribution, not the cron configuration. Failed stages retain saved snapshots; no history is deleted. A successful rotation does not guarantee an upstream feed will supply usable data.

Run unit tests manually, not in CI:
```sh
node --test frontend/tests/*.test.mjs cloudflare/*.test.mjs
python -m unittest discover -s tests -p test_refresh_rotation.py
cd frontend && npm run build
```
