# React frontend recovery

PR #3 originally contained a truncated base64 string at
`frontend/src/App.tsx`, not compilable TypeScript. The base branch also
contained only an incomplete 6,750-byte React source file.

The intended original Git blob
`b72d03fd2266d925d28118cb27a3b3b26bd7dc3e` (68,480 bytes) was not
available through the GitHub blob endpoint, repository history, or the
available hosted dashboard source. The branch's 32,015-byte base64 file
decoded into a 23,988-byte prefix, ending in an incomplete expression.

The recoverable types, components and API wiring are retained in
`frontend/src/AppParts.tsx` and `frontend/src/App.tsx`. The missing JSX
was reconstructed using the available API contract. The rebuilt views
cover overview, map, daily forecast, alerts, news, engine/backfill and CSV
upload/export. Two misspelled health-loader calls were corrected. The
existing standalone hourly dashboard, world atlas, area and evaluation
views are accessible through links; their backend, static dashboard and
publication workflow are unchanged.

This is a functional reconstruction, not the exact local original; unknown
UI details from the missing tail may differ. The original lockfile and
dashboard image files were not available in the remote sources.

Verification: install the declared frontend dependencies and run
`npm run build` in `frontend`. The production build passed TypeScript and
Vite; Vite reported a non-blocking large bundle warning. Runtime validation
against actual live data is separate from build validation.
