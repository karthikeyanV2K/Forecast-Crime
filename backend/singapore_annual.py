"""Official annual Singapore offence counts, not local incident or hourly data.

Two SINGSTAT tables sourced from Singapore Police Force. Regional table only
counts known-location cases, with police divisions and NPC locations that may
overlap or change. Keep all published geographic levels separate.
"""
import hashlib
import json
import re
from urllib.parse import urlencode
from urllib.request import Request, urlopen

NATIONAL = "d_02d07531b84cd0cf2cf901fc1bf5d395"
REGIONAL = "d_5767147db6e5b4c4cfa874db132fef39"
DATASETS = (NATIONAL, REGIONAL)
PUBLISHER = "Singapore Police Force / SINGSTAT"
ROOT = "https://data.gov.sg"
LIMIT = 1000
MAX_BYTES = 1_000_000
VIEW_CATEGORIES = {
    "national-violent": frozenset(("Murder", "Serious Hurt", "Rape", "Outrage Of Modesty", "Rioting", "Robbery")),
    "national-property": frozenset(("Housebreaking", "Theft Of Motor Vehicle", "Snatch Theft", "Cheating Related Offences")),
}
NPC_CATEGORIES = frozenset(("Robbery", "Housebreaking", "Snatch Theft", "Theft Of Motor Vehicle", "Outrage Of Modesty"))


def fetch_dataset(dataset):
    """The official datastore endpoint exposes all rows; fail on truncation."""
    if dataset not in DATASETS:
        raise ValueError("unrecognized Singapore dataset")
    url = ROOT + "/api/action/datastore_search?" + urlencode({"resource_id": dataset, "limit": LIMIT, "sort": "_id asc"})
    with urlopen(Request(url, headers={"Accept": "application/json", "User-Agent": "Forecast-Crime/1.0"}), timeout=20) as source:
        raw = source.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("Singapore response cap")
    return json.loads(raw)


def _validated(response, year):
    if not isinstance(response, dict) or response.get("success") is not True:
        raise ValueError("unsuccessful Singapore response")
    result = response["result"]
    rows = result["records"]
    total = result["total"]
    if (type(total) is not int or not isinstance(rows, list) or total != len(rows)
            or not 0 < total < LIMIT):
        raise ValueError("incomplete Singapore response")
    field_ids = [field["id"] for field in result["fields"]]
    if len(field_ids) != len(set(field_ids)) or not {"DataSeries", "_id"}.issubset(field_ids):
        raise ValueError("invalid Singapore schema")
    years = sorted(int(f) for f in field_ids if isinstance(f, str) and re.fullmatch(r"\d{4}", f))
    if (len(years) + 2 != len(field_ids) or not years or years[0] < 1990
            or years[-1] >= year or years != list(range(years[0], years[-1] + 1))):
        raise ValueError("invalid Singapore year columns")
    if any(not isinstance(row, dict) or set(row) != set(field_ids) or type(row["_id"]) is not int
           or not isinstance(row["DataSeries"], str) or not row["DataSeries"].strip() for row in rows):
        raise ValueError("invalid Singapore row")
    rows = sorted(rows, key=lambda row: row["_id"])
    if [row["_id"] for row in rows] != list(range(1, total + 1)):
        raise ValueError("missing/duplicate Singapore row identifiers")
    return years, rows


def _counts(row, years):
    counts, unknown = {}, []
    for year in years:
        val = row[str(year)]
        if val is None or isinstance(val, str) and val.strip().lower() in {"", "na", "n.a.", "-", "—"}:
            unknown.append(year)
        elif type(val) is int and val >= 0:
            counts[year] = val
        elif isinstance(val, str) and re.fullmatch(r"[0-9]+", val):
            counts[year] = int(val)
        else:
            raise ValueError("invalid Singapore annual count")
    return counts, unknown


def _group(rows, years, expected):
    """Validate a parent aggregate and its known distinct category children."""
    if not rows or rows[0]["DataSeries"] != rows[0]["DataSeries"].strip():
        raise ValueError("missing Singapore parent row")
    name = rows[0]["DataSeries"]
    parent_counts, _ = _counts(rows[0], years)
    children = {}
    for row in rows[1:]:
        label = row["DataSeries"].strip()
        if row["DataSeries"] == label or label in children:
            raise ValueError("duplicate or unindented Singapore category")
        children[label] = _counts(row, years)
    if set(children) != set(expected):
        raise ValueError("changed Singapore categories")
    for y in years:
        amounts = [counts.get(y) for counts, _ in children.values()]
        if all(c is not None for c in amounts):
            if y not in parent_counts or sum(amounts) != parent_counts[y]:
                raise ValueError("Singapore annual subtotal mismatch")
        elif y in parent_counts and sum(c for c in amounts if c is not None) > parent_counts[y]:
            raise ValueError("Singapore known counts exceed subtotal")
    return name, children


def _metadata(dataset, name, category, level):
    key = "sg-" + hashlib.sha256(json.dumps([dataset, name, category], ensure_ascii=False).encode()).hexdigest()[:24]
    meta = {
        "country": "Singapore", "country_code": "SG", "name": name,
        "category": category, "indicator": category, "frequency": "annual",
        "count_unit": "reported cases", "publisher": PUBLISHER,
        "source_url": ROOT + "/datasets/" + dataset + "/view",
        "source_dataset": dataset, "source_release_frequency": "annual",
        "source_license": "Singapore Open Data Licence",
        "level": level,
        "coverage_note": ("Selected offence cases with known locations; geographic levels overlap; police boundaries may change."
                          if dataset == REGIONAL else "Selected reported offence cases nationwide."),
    }
    if dataset == REGIONAL:
        # Internal label-derived identifier; not an official region code or H3 cell.
        meta["region_code"] = "SG-" + hashlib.sha256(name.encode()).hexdigest()[:12]
        meta["region_code_kind"] = "provider-label-derived"
    return key, meta


def normalize(view, dataset, year, response):
    """Return independently labeled annual series; never infer missing zeros."""
    if view not in VIEW_CATEGORIES or dataset not in DATASETS:
        raise ValueError("unsupported Singapore dataset/view")
    years, rows = _validated(response, year)
    groups = []
    if dataset == NATIONAL:
        expected = frozenset().union(*VIEW_CATEGORIES.values())
        name, children = _group(rows, years, expected)
        if name != "Total":
            raise ValueError("invalid Singapore national parent")
        groups.append(("Singapore", "country", children))
    else:
        current = []
        parents = []
        for row in rows:
            if row["DataSeries"] == row["DataSeries"].strip():
                if current:
                    parents.append(_group(current, years, NPC_CATEGORIES))
                current = []
            current.append(row)
        parents.append(_group(current, years, NPC_CATEGORIES))
        seen = set()
        for name, children in parents:
            if name in seen or " Police Division - " not in name:
                raise ValueError("invalid Singapore region label")
            seen.add(name)
            division, area = name.rsplit(" - ", 1)
            if area == "Total":
                groups.append((division, "police division", children))
            elif area == "Unknown NPC" or area == "Checkpoint":
                # The source explicitly lacks a usable NPC location or has a
                # distinct border checkpoint. Do not infer a geographic area.
                continue
            elif area.endswith(" NPC"):
                groups.append((name, "neighbourhood police centre", children))
            else:
                raise ValueError("unrecognized Singapore geographic level")
    out = {}
    for name, level, children in groups:
        for category, (counts, unknown) in children.items():
            if category not in VIEW_CATEGORIES[view]:
                continue
            key, meta = _metadata(dataset, name, category, level)
            if key in out:
                raise ValueError("duplicate Singapore series")
            out[key] = (meta, counts, unknown)
    if not out:
        raise ValueError("no Singapore series")
    return len(rows), out
