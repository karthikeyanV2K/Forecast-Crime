import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"backend"))
import national_forecasts as n

NOW = datetime(2026,12,20,tzinfo=timezone.utc)
VIEW = "national-homicide"

def row(year,value,**extra):
    return {"iso3_code":"IND","country":"India","indicator":"Victims of intentional homicide",
            "dimension":"Total","category":"Total","unitofmeasurement":"Counts",
            "sex":"Total","age":"Total","year":year,"value":value,**extra}

def fixture(view,year):
    return [row(y,100+y%5) for y in range(2003,year-1)]

class NationalTests(unittest.TestCase):
    def test_observed_and_forecast(self):
        snap=n.refresh(VIEW,now=NOW,fetch=fixture)
        result=next(iter(snap["locations"].values()))
        self.assertEqual(result["country_code"],"IN")
        self.assertEqual(result["forecast"]["target"],"2027")
        self.assertIsNone(result["forecast"]["observed"])
        self.assertGreaterEqual(result["metrics"]["backtest_periods"],3)
        self.assertEqual(result["through"],"2024")
        self.assertEqual(len(result["history"]),22)
    def test_missing_conflicting_and_aggregate(self):
        rows=[row(2020,0),row(2021,None),row(2022,3),row(2022,4),
              row(2023,4,iso3_code="WLD"),row(2024,7),row(2025,7,sex="Female")]
        groups=n.normalized(VIEW,rows,2026)
        self.assertEqual(len(groups),1)
        meta,counts,missing=next(iter(groups.values()))
        self.assertEqual(counts,{2020:0,2024:7})
        self.assertEqual(missing,[2021,2022])
        self.assertIsNone(n.model(n.tail(counts),2027))
    def test_different_provider_names_not_merged(self):
        groups=n.normalized(VIEW,[row(2024,2),row(2024,4,country="Other jurisdiction")],2026)
        self.assertEqual(len(groups),2)
    def test_unchanged_and_revised_issuance(self):
        first=n.refresh(VIEW,now=NOW,fetch=fixture)
        self.assertIs(n.refresh(VIEW,prior=first,now=NOW,fetch=fixture),first)
        def revised(view,year):return [row(y,200) for y in range(2003,year-1)]
        revised_snap=n.refresh(VIEW,prior=first,now=NOW,fetch=revised)
        original=next(iter(first["locations"].values()))["forecast"]
        self.assertEqual(next(iter(revised_snap["locations"].values()))["forecast"],original)
        later=n.refresh(VIEW,prior=revised_snap,now=NOW.replace(year=2029),fetch=revised)
        matched=next(iter(later["locations"].values()))["issued"][0]
        self.assertEqual(matched["expected"],original["expected"])
        self.assertEqual(matched["observed"],200)
        self.assertEqual(matched["error"],round(200-original["expected"],2))
    def test_rate_is_not_count(self):
        groups={"rate-IN":({"country":"India","country_code":"IN","category":"Intentional homicide rate",
            "count_unit":"victims per 100,000 population"}, {y:2.5 for y in range(2000,2025)},[])}
        with patch.object(n,"fetch_rates",return_value=(25,groups)):
            result=n.refresh(n.RATE_VIEW,now=NOW)["locations"]["rate-IN"]
        self.assertEqual(result["forecast"]["expected"],2.5)
        self.assertEqual(result["count_unit"],"victims per 100,000 population")

if __name__=="__main__":unittest.main()
