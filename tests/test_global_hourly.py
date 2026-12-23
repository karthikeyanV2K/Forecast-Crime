import sys, unittest
from unittest.mock import patch
from pathlib import Path
from datetime import datetime,timedelta,timezone
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"backend"))
import global_hourly as g

NOW=datetime(2026,12,20,12,tzinfo=timezone.utc)
def records(key,start,end):
    return [{"date":f"{start+timedelta(days=i)}T{h:02d}:00:00","latitude":41.88,"longitude":-87.63}
            for i in range((end-start).days) for h in range(24)]
class HourlyTests(unittest.TestCase):
    def test_mixed_snapshot_model_metadata(self):
        with patch.object(g,"source",return_value={"metrics":{"model":g.CITY_MODEL_VERSION}}), patch("toronto_hourly.source",return_value={"metrics":{"model":"toronto-lagged-hour-count-v1"}}):
            result=g.refresh(now=NOW,fetch=records)
        self.assertEqual(result["model"],"mixed-city-hour-models")
        self.assertEqual(result["engine_version"],g.CITY_MODEL_VERSION)
        self.assertEqual(result["locations"]["toronto"]["metrics"]["model"],"toronto-lagged-hour-count-v1")
    def test_hourly_and_hex(self):
        s=g.source("chicago",{},NOW,records)
        self.assertEqual(s["state"],"forecast_available")
        self.assertEqual(s["forecast_day"]["expected"],[1]*24)
        self.assertEqual(s["metrics"]["candidate_mae"],0)
        self.assertEqual(len(s["h3"]["cells"]),1)
        cell=next(iter(s["h3"]["cells"]))
        self.assertEqual(g.h3.get_resolution(cell),8)
        self.assertEqual(s["h3"]["cells"][cell]["expected"],24)
        self.assertEqual(s["h3"]["cells"][cell]["hourly_expected"],[1]*24)
        self.assertNotIn("latitude",str(s))
    def test_missing_day(self):
        def missing(key,start,end):return records(key,start+timedelta(days=1),end)
        self.assertEqual(g.source("chicago",{},NOW,missing)["state"],"insufficient_or_unavailable")
    def test_retention_and_scoring(self):
        first=g.source("chicago",{},NOW,records)
        same=g.source("chicago",first,NOW+timedelta(hours=1),records)
        self.assertEqual(same["forecast_day"],first["forecast_day"])
        later=g.source("chicago",first,NOW+timedelta(days=20),records)
        self.assertEqual(later["issued_days"][0]["expected"],first["forecast_day"]["expected"])
        self.assertEqual(later["issued_days"][0]["observed"],[1]*24)
        self.assertEqual(later["h3_issued"][0]["observed"],later["h3_issued"][0]["expected"])
        self.assertEqual(later["h3_hourly_issued"][0]["observed"],first["h3_hourly_issued"][0]["expected"])
        self.assertEqual(first["h3_hourly_issued"][0],same["h3_hourly_issued"][0])
    def test_geocode_missing_not_zero(self):
        def missing(key,start,end):return [{**r,"latitude":None} for r in records(key,start,end)]
        s=g.source("chicago",{},NOW,missing)
        self.assertEqual(s["state"],"forecast_available")
        self.assertEqual(s["h3"]["state"],"insufficient_geocoded_history")
    def test_fall_transition_excluded(self):
        from zoneinfo import ZoneInfo
        from datetime import date
        self.assertFalse(g.regular_day(date(2026,11,1),ZoneInfo("America/Chicago")))
if __name__=="__main__":unittest.main()
