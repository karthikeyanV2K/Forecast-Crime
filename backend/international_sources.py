"""Official regional annual forecasts from Eurostat's police-recorded crime table.

NUTS levels are overlapping statistical territories: never sum levels, categories,
or combine with national series. No subregional values are allocated to cities,
individual locations, hours or H3 cells. Historical geography vintages remain
separate and unavailable data stay unavailable.
"""
from datetime import datetime, timezone
from collections import defaultdict
from urllib.request import Request, urlopen
from urllib.parse import urlencode
import hashlib
import json
import re
from national_codes import ISO3_TO_2
from national_forecasts import model, tail

URL = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/crim_gen_reg"
SOURCE = "https://doi.org/10.2908/crim_gen_reg"
CATEGORIES = {
    "regional-europe": ("ICCS0101", "Intentional homicide"),
    "regional-europe-assault": ("ICCS02011", "Assault"),
    "regional-europe-robbery": ("ICCS0401", "Robbery"),
    "regional-europe-burglary": ("ICCS0501", "Burglary"),
    "regional-europe-residential-burglary": ("ICCS05012", "Burglary of private residential premises"),
    "regional-europe-theft": ("ICCS0502", "Theft"),
    "regional-europe-motor-theft": ("ICCS050211", "Theft of a motorized land vehicle"),
}
REGIONAL_VIEWS = tuple(CATEGORIES)
MAX_RESPONSE = 4_000_000
MAX_SERIES = 2500
MAX_PERIODS = 30
MAX_SNAPSHOT = 1_450_000
ISO2 = set(ISO3_TO_2.values())
OVERSEAS_ISO2 = {"FRY1": "GP", "FRY2": "MQ", "FRY3": "GF", "FRY4": "RE", "FRY5": "YT"}


def fetch_report(view):
    category, _ = CATEGORIES[view]
    params = {"lang": "en", "unit": "NR", "iccs": category}
    req = Request(URL + "?" + urlencode(params), headers={"Accept": "application/json", "User-Agent": "Forecast-Crime/1.0"})
    with urlopen(req, timeout=40) as response:
        raw = response.read(MAX_RESPONSE + 1)
    if len(raw) > MAX_RESPONSE:
        raise ValueError("Eurostat response exceeds limit")
    return json.loads(raw)


def axis(payload, axis_name, size):
    category = payload["dimension"][axis_name]["category"]
    index = category["index"]
    if len(index) != size or set(index.values()) != set(range(size)):
        raise ValueError("invalid Eurostat dimension indices")
    keys = [k for k, _ in sorted(index.items(), key=lambda item: item[1])]
    return keys, category.get("label", {})


def region_country(geo):
    # Eurostat uses EL (Greece) and UK (United Kingdom) rather than ISO alpha-2.
    prefix = geo[:2]
    return {"EL": "GR", "UK": "GB"}.get(prefix, prefix)


def normalized(view, payload, year):
    category, label = CATEGORIES[view]
    if payload.get("id") != ["freq", "unit", "iccs", "geo", "time"]:
        raise ValueError("unexpected Eurostat JSON-stat schema")
    shape = payload.get("size")
    if not isinstance(shape, list) or len(shape) != 5 or shape[:3] != [1, 1, 1]:
        raise ValueError("query returned unexpected dimensions")
    n_geo, n_time = shape[3:]
    if not 1 <= n_geo <= MAX_SERIES or not 1 <= n_time <= MAX_PERIODS:
        raise ValueError("dataset out of bounds")
    axes = [axis(payload, name, n) for name, n in zip(payload["id"], shape)]
    if axes[0][0] != ["A"] or axes[1][0] != ["NR"] or axes[2][0] != [category]:
        raise ValueError("mixed frequency, units, or crime categories")
    geos, geo_labels = axes[3]
    years, _ = axes[4]
    if any(not re.fullmatch(r"\d{4}", y) for y in years):
        raise ValueError("nonannual periods")
    values = payload.get("value")
    if not isinstance(values, dict) or len(values) > n_geo * n_time:
        raise ValueError("invalid sparse values")
    flags = payload.get("status", {})
    if not isinstance(flags, dict):
        raise ValueError("invalid sparse status")
    grouped = defaultdict(dict)
    for idx, n in values.items():
        i = int(idx)
        if not 0 <= i < n_geo * n_time:
            raise ValueError("Eurostat sparse index outside dimensions")
        gi, yi = divmod(i, n_time)
        geo, y = geos[gi], int(years[yi])
        if not 2008 <= y < year:
            continue
        gname = geo_labels.get(geo, "")
        # Real NUTS statistical levels only; no country/EU aggregate, no
        # Extra-Regio (territories not allocated to any region).
        if not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{1,3}", geo) or "extra-regio" in gname.lower() or region_country(geo) not in ISO2:
            continue
        if not isinstance(gname, str) or not gname:
            continue
        # Sparse JSON-stat omits missing observations; flags can denote
        # suppressed/confidential/missing. Provisional or estimate flags
        # remain attached (not silently interpreted as measured counts).
        flag = str(flags.get(idx, "")).strip()
        if any(x in flag.split() for x in ("m", "c", "n")):
            continue
        if isinstance(n, bool) or not isinstance(n, (int, float)) or not 0 <= n <= 10**12 or int(n) != n:
            continue
        grouped[geo][y] = (int(n), flag)
    out = {}
    for geo, vals in grouped.items():
        code = region_country(geo)
        name = geo_labels[geo]
        country = geo_labels.get(geo[:2], code)
        meta = {
            "name": name,
            "country": country,
            "country_code": code,
            "region_code": geo,
            "level": f"NUTS {len(geo)-2}",
            "category": label,
            "frequency": "annual",
            "count_unit": "police-recorded offences",
            "source_url": SOURCE,
        }
        territory = OVERSEAS_ISO2.get(geo[:4])
        if territory:
            meta["territory_code"] = territory
        out[geo] = (meta, {y:n for y,(n,_) in vals.items()}, {str(y):flag for y,(_,flag) in vals.items() if flag})
    return out


def refresh(view="regional-europe", prior=None, now=None, fetch=fetch_report):
    now = now or datetime.now(timezone.utc)
    target = now.year + 1
    payload = fetch(view)
    groups = normalized(view, payload, now.year)
    if not groups:
        raise ValueError("no reported regional data")
    source_hash = hashlib.sha256(json.dumps(groups, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
    if prior and prior.get("source_hash") == source_hash and prior.get("target_year") == target:
        return prior
    old = (prior or {}).get("locations", {})
    locations = {}
    for geo, (meta, counts, flags) in groups.items():
        key = geo  # categories have independent views; geography codes never merged
        previous = old.get(key, {})
        issued = [dict(r) for r in previous.get("issued", [])]
        old_forecast = previous.get("forecast")
        if old_forecast and not any(r["target"] == old_forecast["target"] for r in issued):
            issued.append(dict(old_forecast))
        for item in issued:
            y = int(item["target"])
            if y in counts:
                item.update(observed=counts[y], error=round(counts[y] - item["expected"], 2))
        fit = model(tail(counts), target)
        if fit and not any(r["target"] == str(target) for r in issued):
            issued.append({"target": str(target), "expected": fit["expected"], "raw_expected": fit["raw_expected"],
                           "correction": fit["correction"], "issued_at": now.isoformat(), "observed": None, "error": None})
        forecast = next((r for r in issued if r["target"] == str(target)), None)
        if fit is None and forecast is None:
            state = "historical_only"
        elif fit is None:
            state = "retained_after_error"
        else:
            state = "forecast_available"
        # Snapshot carries recent issued ledger and official observations;
        # use bounded compact evaluation only; prior snapshots immutable.
        if fit:
            fit["recent_backtest"] = fit.get("recent_backtest", [])[-1:]
            fit["comparison_kind"] = "Horizon-matched retrospective; vintages unavailable"
        locations[key] = {
            **meta, "state": state, "through": str(max(counts)), "history": [[y,n] for y,n in sorted(counts.items())],
            **({"observation_flags": flags} if flags else {}),
            **({"issued": past[-5:]} if (past := [r for r in issued if r.get("target") != str(target)]) else {}),
            **({"forecast": forecast} if forecast else {}),
            **({"metrics": fit} if fit else {"reason": "Incomplete or stale annual history"}),
        }
    for key, row in old.items():
        if key not in locations:
            locations[key] = {**row, "state": "retained_after_error", "reason": "Series absent in current provider table"}
    result = {
        "fetched_at": now.isoformat(), "source_hash": source_hash, "target_year": target,
        "report": "crim_gen_reg", "category": CATEGORIES[view][1], "publisher": "Eurostat",
        "frequency": "annual", "locations": locations,
        "source_rows": sum(len(v[1]) for v in groups.values()),
        "source_updated": payload.get("updated"),
        "disclaimer": "Reported annual police-recorded offences in overlapping NUTS regions; never add levels or infer city/hour/H3 counts. Provider definitions, coverage and geographic vintages vary.",
    }
    if len(json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode()) > MAX_SNAPSHOT:
        raise ValueError("regional snapshot exceeds bounded storage; prior unchanged")
    return result
