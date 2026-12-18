# Scheduled ingestion (cron)

The API no longer runs a background scheduler. Run free-source ingestion on a schedule with cron.

## Manual run

```bash
cd /path/to/project
.venv/bin/python backend/scheduler.py
```

Or via the API:

```bash
curl -X POST -H "Authorization: Bearer $FORECAST_ADMIN_TOKEN" http://localhost:8000/api/ingest/schedule
```

## Cron example (every 6 hours)

```cron
0 */6 * * * cd /path/to/project && .venv/bin/python backend/scheduler.py >> /var/log/crime-ingest.log 2>&1
```

## Free sources ingested

- gdelt
- gdacs
- unodc
- eurostat
- uk_police

Keyed connectors (acled, ucdp, fbi) are not scheduled. Run them with credentials set:

```bash
ACLED_TOKEN=... UCDP_TOKEN=... FBI_API_KEY=... .venv/bin/python scripts/test_keyed_connectors.py
```
## Hatchet background worker

The free-source ingestion job also runs on Hatchet Cloud. Add `HATCHET_CLIENT_TOKEN`
to your environment (see `.env.example`), then start the worker:

```bash
.venv/bin/python backend/hatchet_worker.py
```

Trigger the workflow from Hatchet with input `{"sources": ["gdelt"]}`, or leave
`sources` empty to run all free sources. The worker task is `ingest-free-sources`.

Smoke test (synthetic input, checks status COMPLETED and exact output):

```bash
.venv/bin/python freebuff-hatchet-smoke.py
```
