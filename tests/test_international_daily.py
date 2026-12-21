from datetime import date,datetime,timedelta,timezone
from pathlib import Path
import sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"backend"))
import colombia_daily as co
import toronto_daily as to
import global_daily as g
NOW=datetime(2026,12,21,12,tzinfo=timezone.utc)
class InternationalDailyTests(unittest.TestCase):
 def test_colombia_sums_victims_not_rows_and_preserves_missing(self):
    start=date(2026,1,1);end=start+timedelta(days=3)
    def request(p):
        self.assertIn("cod_muni='11001'",p["$where"])
        return ([{"day":"2026-01-01","n":"8","rows":"2"},{"day":"2026-01-03","n":"0","rows":"1"}] if "$group" in p else [{"n":"8","rows":"3","known":"3"}])
    self.assertEqual(co.fetch_counts("co-bogota-theft",start,end,request),{start:8,end-timedelta(days=1):0})
 def test_colombia_control_mismatch(self):
    def request(p):
        return [{"day":"2026-01-01","n":"8","rows":"2"}] if "$group" in p else [{"n":"9","rows":"2","known":"2"}]
    with self.assertRaises(ValueError):co.fetch_counts("co-bogota-theft",date(2026,1,1),date(2026,1,3),request)
 def test_colombia_null_counts_rejected(self):
    with self.assertRaises(ValueError):co.fetch_counts("co-bogota-theft",date(2026,1,1),date(2026,1,3),lambda p:[{"n":"8","rows":"2","known":"1"}])
 def test_toronto_local_occurrence_day_leap_and_no_geometry(self):
    def request(p):
        if "returnCountOnly" in p:return {"count":9}
        self.assertEqual(p["returnGeometry"],"false")
        return {"features":[{"attributes":{"OCC_YEAR":"2024","OCC_DOY":"60","n":9}}]}
    self.assertEqual(to.fetch_counts(date(2024,2,28),date(2024,3,2),request),{date(2024,2,29):9})
 def test_toronto_rejects_truncation(self):
    def request(p):
        return {"count":9} if "returnCountOnly" in p else {"exceededTransferLimit":True,"features":[]}
    with self.assertRaises(ValueError):to.fetch_counts(date(2026,1,1),date(2026,1,3),request)
 def test_lag_controls_training_and_preserves_late_outcomes(self):
    def source(k,start,end): return {start+timedelta(days=i):20 for i in range((end-start).days)}
    for key,lag in [("toronto",100),("co-bogota-theft",75)]:
        first=g.update_source(key,{},NOW,source)
        self.assertEqual(first["assumed_reporting_lag_days"],lag)
        self.assertEqual(first["through"],(NOW.date()-timedelta(days=lag+1)).isoformat())
        self.assertEqual(first["forecast"]["target"],"2026-12-22")
        later=g.update_source(key,first,NOW+timedelta(days=lag+2),source)
        self.assertEqual(later["issued"][0]["observed"],20)
        self.assertEqual(later["issued"][0]["expected"],first["forecast"]["expected"])
        self.assertEqual(later["prospective"]["matched_periods"],1)
 def test_stale_source_never_issues(self):
    def missing(k,start,end):return {start+timedelta(days=i):4 for i in range((end-start).days-1)}
    self.assertEqual(g.update_source("toronto",{},NOW,missing)["state"],"insufficient_or_unavailable")
