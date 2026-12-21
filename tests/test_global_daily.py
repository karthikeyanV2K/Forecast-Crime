import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"backend"))
import global_daily as g

NOW = datetime(2026,12,20,12,tzinfo=timezone.utc)

def fixture(key,start,end):
    return {start+timedelta(days=i):100+(start+timedelta(days=i)).weekday()*4 for i in range((end-start).days)}

class GlobalDailyTests(unittest.TestCase):
    def test_fit_and_real_forecast(self):
        result=g.update_source("seattle",{},NOW,fixture)
        self.assertEqual(result["state"],"forecast_available")
        self.assertEqual(result["target"],"2026-12-21")
        self.assertEqual(result["forecast"]["expected"],100)
        self.assertEqual(result["metrics"]["candidate_mae"],0)
        self.assertIsNone(result["forecast"]["observed"])
    def test_missing_does_not_become_zero(self):
        def missing(key,start,end):
            res=fixture(key,start,end)
            del res[end-timedelta(days=1)]
            return res
        result=g.update_source("newyork",{},NOW,missing)
        self.assertEqual(result["state"],"insufficient_or_unavailable")
        self.assertNotIn("forecast",result)
    def test_preserve_issuance_and_score_later(self):
        first=g.update_source("seattle",{},NOW,fixture)
        retry=g.update_source("seattle",first,NOW+timedelta(hours=1),fixture)
        self.assertEqual(first["forecast"],retry["forecast"])
        later=g.update_source("seattle",first,NOW+timedelta(days=20),fixture)
        original=later["issued"][0]
        self.assertEqual(original["expected"],first["forecast"]["expected"])
        self.assertEqual(original["observed"],100)
        self.assertIsNone(first["forecast"]["observed"])
    def test_failed_feed_preserves_previous(self):
        first=g.update_source("seattle",{},NOW,fixture)
        def fail(*args):raise OSError("offline")
        retained=g.update_source("seattle",first,NOW+timedelta(days=1),fail)
        self.assertEqual(retained["state"],"retained_after_error")
        self.assertEqual(retained["forecast"],first["forecast"])
    def test_global_unknown(self):
        result=g.refresh(now=NOW,fetch=fixture)
        self.assertEqual(len([x for x in result["locations"].values() if x["state"]=="forecast_available"]),len(g.SOURCES))
        self.assertEqual(result["locations"]["other"]["state"],"not_covered")
        self.assertEqual(result["locations"]["toronto"]["state"],"forecast_available")
if __name__=="__main__": unittest.main()
