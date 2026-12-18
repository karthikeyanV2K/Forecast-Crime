# Manual Cloudflare / Render deployment

The public Cloudflare Worker serves the compiled React/Vite dashboard from
`frontend/dist`. Requests under `/api`, plus `/hourly` and `/world.svg`, go
through the Worker to `https://forecast-crime.onrender.com` on the same public
origin. The backend still validates the caller's Bearer token for writes; no
admin secret is stored in the Worker, frontend, or repository.

## Cloudflare Workers Builds

* Worker: `forecast-crime`
* Repository: `karthikeyanV2K/Forecast-Crime`, branch `main`
* Root directory: `/`
* Build command: leave empty; `wrangler.jsonc` runs `npm ci` and the Vite build
* Deploy command: `npx wrangler deploy`
* Keep automatic deployments disabled; deploy manually from the dashboard
* Public URL: `https://forecast-crime.mr-v2k.workers.dev`

Do not override the assets directory with `frontend`: that exposes source
files rather than the compiled app.

## Render

Run the FastAPI service at `https://forecast-crime.onrender.com`. Keep
`FORECAST_ADMIN_TOKEN` as a secret on Render (at least 32 characters), never
in a `VITE_*` variable or public Worker binding. Set
`FORECAST_ALLOWED_ORIGINS=https://forecast-crime.mr-v2k.workers.dev` if direct
browser access is needed. The proxy itself does not depend on cross-origin CORS.

The free Render filesystem is not durable. Deploying the frontend does not
migrate forecast data or start hourly jobs; durable storage and independent
ingestion must be configured separately. Existing private Site refreshes are unaffected.

## Verify after manual deployment

1. Open the public Worker URL and check that the React dashboard renders.
2. Open `/api/health` on the Worker and verify that it returns the Render API's
   JSON response, not the SPA HTML.
3. Open `/hourly` and `/world.svg` through the Worker. Forecast results depend
   on the availability of data on Render; a 503 means data is not initialized.
4. Run the proxy tests locally with `node --test cloudflare/worker.test.mjs`.

