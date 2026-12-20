import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"backend"))
import world_coverage as w


class WorldCoverageTests(unittest.TestCase):
    def test_authoritative_catalog_counts_and_islands(self):
        d=w.catalog()
        self.assertEqual(d["country_count"],249)
        self.assertEqual(d["subdivision_count"],5046)
        self.assertEqual(d["city_count"],34006)
        codes={x["code"] for x in d["countries"]}
        self.assertTrue({"AX","AQ","PF","GU","BV","GG","FO","PN","NF"}<=codes)
        self.assertEqual(len(codes),249)
        self.assertEqual(d["subdivisions"],[])
        self.assertEqual(d["cities"],[])
        self.assertTrue(all(x["coverage_state"]=="catalog_only" for x in d["countries"]))
        self.assertEqual(d["source"]["version"],"24.6.1")
        self.assertEqual(d["source"]["gazetteer"]["version"],"3.0.2")
        self.assertIn("CC BY",d["source"]["gazetteer"]["attribution"])

    def test_subdivision_parentage_and_island(self):
        d=w.catalog("IN",limit=1)
        islands=next(x for x in d["subdivisions"] if x["code"]=="IN-AN")
        self.assertIn("Andaman",islands["name"])
        self.assertEqual(islands["coverage_state"],"catalog_only")
        d=w.catalog("US",limit=1)
        self.assertIn("US-HI",{x["code"] for x in d["subdivisions"]})
        illinois=next(x for x in d["subdivisions"] if x["code"]=="US-IL")
        self.assertEqual(illinois["parent_code"],"US")
        self.assertEqual(illinois["coverage_state"],"catalog_only")
        self.assertEqual(illinois["connector_ids"],[])
        self.assertEqual(illinois["child_connector_count"],1)

    def test_city_search_real_reference_and_configured_not_forecast(self):
        d=w.catalog("us","CHICAGO")
        chicago=next(x for x in d["cities"] if x["id"]=="geonames:4887398")
        self.assertEqual(chicago["name"],"Chicago")
        self.assertEqual(chicago["parent_code"],"US-IL")
        self.assertIn("global-hourly:chicago",chicago["connector_ids"])
        self.assertEqual(chicago["coverage_state"],"connector_configured")
        self.assertEqual(chicago["coordinate_kind"],"gazetteer_place_reference")
        self.assertTrue(41<chicago["latitude"]<42)
        self.assertTrue(-88<chicago["longitude"]<-87)
        self.assertNotIn("forecast",chicago)
        unknown=w.catalog("IN","madurai")["cities"]
        self.assertTrue(unknown)
        self.assertTrue(all(x["coverage_state"]=="catalog_only" and x["parent_code"] is None for x in unknown))

    def test_pagination_stable_and_bounded(self):
        a=w.catalog("US",limit=7)
        b=w.catalog("US",offset=a["city_page"]["next_offset"],limit=7)
        c=w.catalog("US",limit=14)
        self.assertEqual(a["cities"]+b["cities"],c["cities"])
        self.assertEqual(len(c["cities"]),14)
        self.assertTrue(len({x["id"] for x in c["cities"]})==14)
        last=w.catalog("US",offset=a["city_page"]["total"],limit=10)
        self.assertEqual(last["cities"],[])
        self.assertIsNone(last["city_page"]["next_offset"])

    def test_reject_invalid_queries(self):
        for kw in [
            {"country":"ZZ"},{"country":2},{"country":"USA"},
            {"q":"Chicago"},{"offset":7},{"country":"US","limit":0},
            {"country":"US","limit":201},{"country":"US","offset":-1},
            {"country":"US","limit":True},{"country":"US","q":"a"*101},
        ]:
            with self.subTest(kw=kw),self.assertRaises(ValueError):
                w.catalog(**kw)

    def test_supplemental_non_iso_region(self):
        d=w.catalog("XK")
        self.assertNotIn("XK",{x["code"] for x in d["countries"]})
        self.assertEqual(d["supplemental_regions"][0]["kind"],"non_iso_gazetteer_region")
        self.assertEqual(d["city_page"]["total"],21)
        self.assertTrue(d["cities"])
        self.assertEqual(d["subdivisions"],[])

    def test_evidence_never_promoted(self):
        d=w.coverage_report({
            "national-homicide":{"locations":{"provider":{"country_code":"US","state":"historical_only"}}},
            "global-hourly":{"locations":{
                "chicago":{"state":"forecast_available","forecast":{"expected":7},"through":"2026-11-01"},
                "fake":{"state":"forecast_available","forecast":{"expected":777}},
            }},
        },"US","Chicago")
        us=next(x for x in d["countries"] if x["code"]=="US")
        self.assertEqual(us["coverage_state"],"catalog_only")
        self.assertEqual(us["associated_provider_series"]["states"],{"historical_only":1})
        chicago=next(x for x in d["cities"] if x["code"]=="4887398")
        self.assertEqual(chicago["provider_evidence"][0]["connector_id"],"global-hourly:chicago")
        self.assertTrue(chicago["provider_evidence"][0]["has_forecast"])
        illinois=next(x for x in d["subdivisions"] if x["code"]=="US-IL")
        self.assertEqual(illinois["coverage_state"],"catalog_only")
        self.assertNotIn("provider_evidence",illinois)
        self.assertNotIn("forecast",illinois)


if __name__=="__main__":
    unittest.main()
