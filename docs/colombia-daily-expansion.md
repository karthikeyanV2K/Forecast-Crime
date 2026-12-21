# Colombia daily coverage expansion

Adds ten series to the existing global-daily snapshot, not a new scheduled job. The official Colombian Ministry of Defense datasets are [personal theft](https://www.datos.gov.co/d/4rxi-8m8d) and [personal injury](https://www.datos.gov.co/d/jr6v-i33g). Both count reported victims, not incident counts, and use occurrence dates. The category-specific dataset and municipal DANE code are recorded separately.

New theft municipalities: Bucaramanga (68001), Ibagué (73001), Pereira (66001), Cúcuta (54001), Santa Marta (47001). New injury series: Bogotá (11001), Medellín (05001), Cali (76001), Barranquilla (08001), Cartagena (13001).

The provider groups and sums counts; control totals are reconciled before and after the grouped query. No raw incident coordinates are requested. The existing assumed 75-day lag and contiguous-day requirements apply. Monthly release and unknown revision vintages prevent real-time incident claims. Missing daily rows are unknown, not zero. No new hourly or H3 forecasts are implied.

Live source test on 2026-12-21, using the existing model at 12:00 UTC: six new series issued local daily candidate estimates (Bucaramanga, Ibagué, Cúcuta theft; Bogotá, Medellín, Cali injury); four withheld due to insufficient daily history (Pereira/Santa Marta theft; Barranquilla/Cartagena injury). Five of the six had enough data for a retrospective residual band. These were local tests, not production writes. Mexico City's official API returned HTTP 503 during source discovery, and Edmonton's catalogue describes mixed report types with unspecified licensing; neither is activated.

No database schema, billing, sharing, schedule or deployment changes. Existing daily estimates and prospective ledger behavior remain unchanged.
