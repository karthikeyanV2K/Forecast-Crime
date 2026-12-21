import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"backend"))
from forecast_learning import scores
from datetime import timedelta
from test_global_hourly import records, NOW
import global_hourly as hourly

class LearningTests(unittest.TestCase):
    def test_zero_and_pending_are_distinct(self):
        rows=[{"target":"2026-01-01","expected":0,"observed":0,"raw_expected":2},
              {"target":"2026-01-02","expected":3,"observed":None,"raw_expected":4}]
        s=scores(rows,daily=True)
        self.assertEqual(s["matched_periods"],1)
        self.assertEqual(s["pending_periods"],1)
        self.assertEqual(s["mae"],0)
        self.assertEqual(s["paired_improvement_pct"],100)
        self.assertEqual(s["state"],"insufficient_evidence")
    def test_legacy_baseline_not_fabricated(self):
        s=scores([{"target":"2026-01-01","expected":1,"observed":2}],daily=True)
        self.assertEqual(s["mae"],1)
        self.assertEqual(s["paired_baseline_periods"],0)
        self.assertNotIn("paired_improvement_pct",s)
    def test_zero_expected_positive_observed_deviance_undefined(self):
        s=scores([{"target":"2026-01-01","expected":0,"observed":1}],daily=True)
        self.assertIsNone(s["poisson_deviance"])
    def test_hourly_hours_do_not_count_as_independent_days(self):
        row={"day":"2026-01-01","expected":[2]*24,"observed":[1]*24,"baseline":[3]*24}
        s=scores([row,row])
        self.assertEqual(s["matched_days"],1)
        self.assertEqual(s["matched_periods"],24)
        self.assertEqual(s["state"],"insufficient_evidence")
        self.assertEqual(s["paired_improvement_pct"],50)
    def test_new_issuance_baseline_frozen(self):
        first=hourly.source("chicago",{},NOW,records)
        self.assertEqual(first["forecast_day"]["baseline"],[1]*24)
        same=hourly.source("chicago",first,NOW+timedelta(hours=1),records)
        self.assertEqual(first["forecast_day"],same["forecast_day"])
        later=hourly.source("chicago",first,NOW+timedelta(days=20),records)
        self.assertEqual(later["prospective"]["matched_periods"],24)
        self.assertEqual(later["prospective"]["paired_baseline_periods"],24)
    def test_partial_geocodes_do_not_score_cells(self):
        first=hourly.source("chicago",{},NOW,records)
        def partial(key,start,end):
            rs=records(key,start,end)
            for i,r in enumerate(rs):
                if i%24==0:r["latitude"]=None
            return rs
        later=hourly.source("chicago",first,NOW+timedelta(days=20),partial)
        self.assertEqual(later["state"],"forecast_available")
        self.assertNotIn("observed",later["h3_issued"][0])
        self.assertNotIn("observed",later["h3_hourly_issued"][0])
        self.assertEqual(later["prospective"]["matched_periods"],24)

    def test_adaptive_daily_model_has_separate_selection_and_gate(self):
        import global_daily as daily
        from datetime import date
        start=date(2025,1,1)
        dates=[start+timedelta(days=i) for i in range(daily.TRAIN+daily.GAP+daily.HOLDOUT)]
        values=[(d, 30+i//2+d.weekday()*3) for i,d in enumerate(dates)]
        result=daily.fit(values,dates[-1]+timedelta(days=16))
        self.assertEqual(result["selection_days"]+result["backtest_days"],daily.HOLDOUT)
        if result["selected_model"]!="weekday":
            self.assertLess(result["candidate_mae"],result["baseline_mae"])
        self.assertEqual(len(result["recent_backtest"]),result["backtest_days"])
