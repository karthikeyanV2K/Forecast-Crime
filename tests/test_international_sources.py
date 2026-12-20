import os
import sys
import unittest
from datetime import datetime, timezone
from copy import deepcopy

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
import international_sources as regional

NOW = datetime(2025, 12, 20, tzinfo=timezone.utc)
YEARS = [str(y) for y in range(2008, 2026)]
GEOS = ["EL", "EL4", "EL41", "EL411", "PT200", "PTZZZ", "EU27_2020", "FRY10"]


def fixture(view="regional-europe"):
    def axis(values, labels=None):
        return {"category": {"index": {k:i for i,k in enumerate(values)}, "label": labels or {k:k for k in values}}}
    category = regional.CATEGORIES[view][0]
    p = {
        "id": ["freq", "unit", "iccs", "geo", "time"],
        "size": [1, 1, 1, len(GEOS), len(YEARS)],
        "dimension": {
            "freq": axis(["A"]), "unit": axis(["NR"]), "iccs": axis([category]),
            "geo": axis(GEOS, {"EL":"Greece", "EL4":"Island region", "EL41":"Subregion",
                               "EL411":"Lesvos, Limnos", "PT200":"Azores", "PTZZZ":"Extra-Regio NUTS 3",
                               "EU27_2020":"EU", "FRY10":"Guadeloupe"}),
            "time": axis(YEARS)
        },
        "updated": "2025-12-18",
        "value": {str(i*len(YEARS)+j):100+i+j for i in range(len(GEOS)) for j in range(len(YEARS)-1)},
        "status": {}
    }
    return p


class RegionalTests(unittest.TestCase):
    def test_geography_levels_and_islands_are_not_collapsed(self):
        p = fixture()
        loc = regional.normalized("regional-europe", p, NOW.year)
        self.assertEqual(set(loc), {"EL4", "EL41", "EL411", "PT200", "FRY10"})
        self.assertEqual(loc["EL411"][0]["country_code"], "GR")
        self.assertEqual(loc["EL4"][0]["level"], "NUTS 1")
        self.assertEqual(loc["EL41"][0]["level"], "NUTS 2")
        self.assertEqual(loc["EL411"][0]["level"], "NUTS 3")
        self.assertEqual(loc["PT200"][0]["name"], "Azores")
        self.assertEqual(loc["FRY10"][0]["country_code"], "FR")
        self.assertEqual(loc["FRY10"][0]["territory_code"], "GP")
        self.assertNotIn("territory_code", loc["PT200"][0])
        self.assertNotEqual(loc["EL4"][1], loc["EL411"][1])

    def test_flags_and_missing_observations(self):
        p = fixture()
        gi = GEOS.index("PT200")
        n = len(YEARS)
        key = str(gi*n + YEARS.index("2022"))
        missing = str(gi*n + YEARS.index("2023"))
        zero = str(gi*n + YEARS.index("2024"))
        p["status"][key] = "c"
        p["value"].pop(missing)
        p["value"][zero] = 0
        p["status"][zero] = "p"
        meta, counts, flags = regional.normalized("regional-europe", p, NOW.year)["PT200"]
        self.assertNotIn(2022, counts)
        self.assertNotIn(2023, counts)
        self.assertEqual(counts[2024], 0)
        self.assertEqual(flags, {"2024":"p"})
        r = regional.refresh(now=NOW, fetch=lambda _:p)
        self.assertEqual(r["locations"]["PT200"]["state"], "historical_only")

    def test_schema_fail_closed(self):
        p = fixture()
        p["dimension"]["unit"]["category"]["index"] = {"P_HTHAB":0}
        with self.assertRaises(ValueError): regional.normalized("regional-europe", p, NOW.year)
        p = fixture()
        p["value"][str(len(GEOS)*len(YEARS))] = 1
        with self.assertRaises(ValueError): regional.normalized("regional-europe", p, NOW.year)
        p = fixture()
        p["dimension"]["time"]["category"]["index"]["2024"] = 0
        with self.assertRaises(ValueError): regional.normalized("regional-europe", p, NOW.year)

    def test_issue_is_immutable_and_deduplicated(self):
        p = fixture()
        old = regional.refresh(now=NOW, fetch=lambda _:p)
        forecast = old["locations"]["PT200"]["forecast"]
        self.assertEqual(forecast["target"], "2026")
        self.assertEqual(regional.refresh(prior=old, now=NOW, fetch=lambda _:p), old)
        changed = deepcopy(p)
        changed["value"][str(GEOS.index("PT200")*len(YEARS)+16)] = 999
        new = regional.refresh(prior=old, now=NOW, fetch=lambda _:changed)
        self.assertEqual(new["locations"]["PT200"]["forecast"], forecast)
        # New target carries the previous issued value rather than replacing it.
        later = datetime(2026,12,20,tzinfo=timezone.utc)
        new_year = regional.refresh(prior=new, now=later, fetch=lambda _:changed)
        self.assertEqual(new_year["locations"]["PT200"]["issued"][-1], forecast)

    def test_absent_series_retained(self):
        p=fixture()
        old=regional.refresh(now=NOW,fetch=lambda _:p)
        gi = GEOS.index("PT200")
        p["value"] = {k:v for k,v in p["value"].items() if int(k)//len(YEARS)!=gi}
        new = regional.refresh(prior=old,now=NOW,fetch=lambda _:p)
        self.assertEqual(new["locations"]["PT200"]["state"], "retained_after_error")
        self.assertEqual(new["locations"]["PT200"]["forecast"],old["locations"]["PT200"]["forecast"])

    def test_categories_stay_separate(self):
        p = fixture("regional-europe-robbery")
        with self.assertRaises(ValueError): regional.normalized("regional-europe", p, NOW.year)
        result = regional.refresh("regional-europe-robbery", now=NOW, fetch=lambda _:p)
        self.assertEqual(result["category"],"Robbery")

if __name__ == "__main__":
    unittest.main()
