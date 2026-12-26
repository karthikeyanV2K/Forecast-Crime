# Global historical archive and geographic precision audit

This additive offline archive is separate from live forecasts. It has no
startup network requests, deployment changes, D1 writes, or prediction claims.

## Actual acquisition

* World Bank / UNODC WDI intentional homicide **rates**: 4,047 observations
  for 194 countries/territories, 1990–2023. 38 series have at least 30
  consecutive reported years. These are rates per 100,000, not case counts.
* UNODC six native annual reports: homicide victim counts, violent offences,
  property/other offences, corruption offences, trafficking offences and
  environmental offences. 29,939 observations. Combined with WDI the archive
  covers 214 distinct ISO3 codes and 33,986 observations. Definition, native
  category, source and country kept separate, no cross-series addition.
* Chicago: all calendar years 2001–2025 queried through the City open-data API.
  The aggregate daily-by-hour bins sum to independent provider annual totals:
  8,481,463 reported rows, 219,139 observed local hour bins. Homicide source
  rows can be victim-level, reported times can be approximate, and ambiguous
  daylight saving hours cannot be separated. Five absent hour bins remain
  blank; no exact crime address or individual record is published here.
* UK Police: one public London-area query (October 2025) returned 2,481
  records with anonymised street labels and points. This verifies field
  availability only, not completeness or actual precise locations. The API
  uses the reporting month, not an occurrence hour. The audit retains no
  individual incidents or coordinates.
* GeoNames: processed 1,836,061 postal-reference rows for 125 country codes
  (155,570 Indian rows). Some codes are partial, some coordinates estimated,
  and one row has no place name. Separately built the existing India
  populated-place/island index with 558,349 source features. The postal and
  India place databases are reproducible local products, **not** checked into
  Git or deployed; metadata and hashes are committed. Place coordinates
  cannot be interpreted as crime coordinates or used to downscale a count.

## Source links and reproducibility

- [World Bank WDI](https://data.worldbank.org/indicator/VC.IHR.PSRC.P5), CC BY 4.0.
- [UNODC Data Portal](https://dataunodc.un.org/), source-native reporting units.
- [Chicago](https://data.cityofchicago.org/Public-Safety/Crimes-2001-to-Present/ijzp-q8t2), city open data.
- [UK Police](https://data.police.uk/about/), Open Government Licence.
- [GeoNames](https://www.geonames.org/), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

From the repository root, explicitly run:

```sh
python scripts/fetch_global_history.py /tmp/forecast-raw --postal
python -m backend.global_history_archive /tmp/forecast-raw /tmp/forecast-archive
python -m backend.postal_reference /tmp/forecast-raw/postal.zip /tmp/postal.sqlite
python -m unittest discover -s tests -p test_global_history_archive.py -v
```

Provider snapshots may be revised; regenerated file hashes can change. The
committed manifest records input-response SHA-256 hashes and the compact
output hashes, and records persistent source failures if present. UNODC
pagination is verified; unknown/suppressed or conflicting observations are
not zero-filled. Empty CSV cells mean unknown. Explicit reported zero is 0.
The fixed date range enables a reproducible baseline; extending it needs a
reviewed adapter or configuration change. The UK/geography audit uses the
specific source URLs and SHA-256 in its JSON manifest.

## Boundaries of this implementation

Historical coverage is not forecast coverage. 30 years of comparable,
geocoded hourly observations do not exist in these global annual sources.
Street labels, village reference locations and postcodes are not evidence of
incident-level positions. They must never be used to infer a more precise
time or location than officially reported. Neither news, population, nor
postal coordinates can certify a missing crime observation. There is no
person-level profiling or surveillance. Model validation and public dashboard
integration remain separate work; no live forecast or D1 changes are made.
