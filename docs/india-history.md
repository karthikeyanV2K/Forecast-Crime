# India: source-era annual crime archive (first verified import)

Source: National Crime Records Bureau, [Crime in India 2012, tables](https://www.ncrb.mha.gov.in/crime-in-india-table-content?year=2012).
This is historical **reported police case counts**, not individual incidents or forecasts.
The archive covers 776 police reporting districts (including railway and special
police jurisdictions), 79 city reporting areas and all 35 state/UT reporting
jurisdictions in 2012. These are not the current 36 state/UT boundaries.

* Table 1.14: police district, state/UT, national annual IPC categories.
* Table 1.15: city annual IPC categories, not every municipality.
* Table 3.2: state/UT reported motive classification counts for murder and
  culpable homicide; not inferred causes, no case linkage.
* Counts include overlapping totals and subcategories; do not sum all columns.
  City and police-district scopes overlap. Do not add city counts to district
  counts. Data definitions are IPC-era and cannot be mapped automatically to BNS.
* No exact occurrence dates, times, street, postcode, coordinates, individual
  identities or causal evidence are present. Annual counts cannot be divided
  into hourly/H3 targets or used to claim street-level warning accuracy.

## Reproduce and validate

Download the three PDF URLs in `data/india/2012/manifest.json` into a directory
using the listed filenames. Check SHA-256 against the manifest.
Install Poppler's `pdftotext` and use Python 3:

```sh
python -m backend.india_history /path/to/pdfs /tmp/india2012
python -m unittest discover -s tests -p test_india_history.py -v
```

The parser checks panel identities, district and city category reconciliation,
district/state/national totals, and the separate motive table against the
offence totals. It fails on unknown layout or missing numeric cells.
Output includes a normalised 27,710-cell CSV and a compact lossless archive
(the eight gzip files in the repo); one cell is an aggregate, **not one crime**.
Each source SHA and each archive SHA is in the manifest. The archive occupies
well under 100 KiB. Store once, with provenance; do not upload all annual
history on each service restart. No D1 schema change, automated job, prediction
or production route was added.

## Coverage roadmap

1. Acquire every available annual NCRB table vintage, including older archives
   and the newest published year. Build separate reviewed layout adapters;
   compare district/region changes, missing rows, offence definition changes,
   renamed jurisdictions and reporting completeness. Never substitute zero.
2. Store geography identifiers by source and vintage; map to contemporary
   state/district boundaries only where documented. Police districts and civil
   districts are distinct. Keep native city names and avoid double counting.
3. Add additional official state/city data only when publicly available, with
   period precision, licence, methodology, source checksum and publication date.
   Expand crime categories with separate measures for cases/victims/rates;
   retain documented context only at the provider's published aggregation.
4. Evaluate annual state/city models with rolling as-of vintages against naive
   baselines. Require independent dated official observations for finer time
   resolution. Unknown or unsupported locations stay unknown: a street map or
   a newspaper story is not a substitute for an official incident count.
