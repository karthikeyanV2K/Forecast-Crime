"""Regression tests for SINGSTAT annual counts; no network needed."""
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
import copy
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import national_forecasts as national
import singapore_annual as sg

NOW = datetime(2026, 12, 21, tzinfo=timezone.utc)
YEARS = list(range(2011, 2026))


def response(groups, dataset, *, years=YEARS):
    expected = sorted(sg.NPC_CATEGORIES if dataset == sg.REGIONAL else frozenset().union(*sg.VIEW_CATEGORIES.values()))
    rows = []
    for name, child_values in groups:
        items = {category: {str(y): child_values.get((category, y), "2") for y in years} for category in expected}
        parent = {str(y): str(sum(int(items[c][str(y)]) for c in expected))
                  if all(items[c][str(y)].isdigit() for c in expected) else "na" for y in years}
        rows.append({"DataSeries": name, "_id": len(rows) + 1, **parent})
        for label, values in items.items():
            rows.append({"DataSeries": "    " + label, "_id": len(rows) + 1, **values})
    fields = [{"id": name} for name in ("DataSeries", "_id", *(str(y) for y in years))]
    return {"success": True, "result": {"fields": fields, "total": len(rows), "records": rows}}


def primary(view, year):
    return [{"iso3_code":"IND", "country":"India", "category":"Total", "indicator":"Other offences",
             "dimension":"Total", "unitofmeasurement":"Counts","age":"Total","sex":"Total",
             "year": y, "value": y} for y in range(2003, year)]


def secondary(dataset):
    if dataset == sg.NATIONAL:
        return response([("Total", {})], dataset)
    return response([("Central Police Division - Total", {}),
                     ("Central Police Division - Example NPC", {("Robbery", 2025): "na", ("Robbery", 2024): "0"}),
                     ("Other Police Division - Example NPC", {}),
                     ("Other Police Division - Unknown NPC", {}),
                     ("Other Police Division - Checkpoint", {})], dataset)


class SingaporeAnnualTests(unittest.TestCase):
    def test_explicit_counts_missing_zero_and_overlapping_regions(self):
        _, entries = sg.normalize("national-violent", sg.REGIONAL, 2026, secondary(sg.REGIONAL))
        self.assertEqual(len(entries), 6)  # three eligible geographies, two violent categories
        names = {meta["name"] for meta, _, _ in entries.values()}
        self.assertEqual(names, {"Central Police Division", "Central Police Division - Example NPC",
                                 "Other Police Division - Example NPC"})
        keylist = [key for key,(m,_,_) in entries.items() if m["category"] == "Robbery"]
        self.assertEqual(len(set(keylist)),3)
        meta, counts, missing = next((m,c,u) for m,c,u in entries.values() if m["name"] == "Central Police Division - Example NPC" and m["category"] == "Robbery")
        self.assertEqual(meta["country_code"], "SG")
        self.assertEqual(meta["publisher"], sg.PUBLISHER)
        self.assertEqual(meta["region_code_kind"], "provider-label-derived")
        self.assertEqual(counts[2024], 0)
        self.assertNotIn(2025, counts)
        self.assertEqual(missing, [2025])
        self.assertEqual(meta["frequency"], "annual")
        self.assertNotIn("h3", meta)

    def test_reject_partial_duplicate_or_inconsistent_feed(self):
        valid = secondary(sg.NATIONAL)
        for mutation in ("truncation","duplicate","fraction","subtotal","changed_category","noncontiguous_year"):
            with self.subTest(mutation=mutation):
                bad = copy.deepcopy(valid)
                result = bad["result"]
                if mutation == "truncation":
                    result["total"] += 1
                elif mutation == "duplicate":
                    result["records"][1]["_id"] = 1
                elif mutation == "fraction":
                    result["records"][1]["2025"] = "1.5"
                elif mutation == "subtotal":
                    result["records"][0]["2025"] = "999"
                elif mutation == "changed_category":
                    result["records"][1]["DataSeries"] = "    Renamed category"
                elif mutation == "noncontiguous_year":
                    result["fields"] = [f for f in result["fields"] if f["id"] != "2024"]
                    for row in result["records"]: del row["2024"]
                with self.assertRaises(ValueError):
                    sg.normalize("national-violent", sg.NATIONAL, 2026, bad)

    def test_supplement_is_distinct_and_outage_does_not_block_primary(self):
        first = national.refresh("national-violent", now=NOW, fetch=primary, fetch_singapore=secondary)
        self.assertEqual(first["source_status"][sg.NATIONAL]["state"], "validated")
        self.assertTrue(any(v["country_code"] == "IN" for v in first["locations"].values()))
        national_key = next(k for k,v in first["locations"].items() if v.get("source_dataset") == sg.NATIONAL)
        saved = first["locations"][national_key]["forecast"]
        self.assertTrue(saved)
        def partial(dataset):
            if dataset == sg.NATIONAL:
                raise OSError("provider unavailable")
            return secondary(dataset)
        second = national.refresh("national-violent", prior=first, now=NOW, fetch=primary, fetch_singapore=partial)
        self.assertEqual(second["source_status"][sg.NATIONAL]["state"], "unavailable")
        self.assertEqual(second["source_status"][sg.REGIONAL]["state"], "validated")
        self.assertEqual(second["locations"][national_key]["forecast"], saved)
        self.assertEqual(second["locations"][national_key]["state"], "retained_after_error")
        self.assertIn("Supplemental source unavailable", second["locations"][national_key]["reason"])
        third = national.refresh("national-violent", prior=second, now=NOW, fetch=primary, fetch_singapore=secondary)
        self.assertEqual(third["locations"][national_key]["forecast"], saved)
        self.assertEqual(third["locations"][national_key]["state"], "forecast_available")
        self.assertIs(national.refresh("national-violent", prior=third, now=NOW, fetch=primary, fetch_singapore=secondary), third)

    def test_custom_primary_offline_remains_offline(self):
        with patch.object(sg, "fetch_dataset", side_effect=AssertionError("No external HTTP in fixture")):
            result = national.refresh("national-violent", now=NOW, fetch=primary)
        self.assertEqual(len(result["locations"]),1)

if __name__ == "__main__":
    unittest.main()
