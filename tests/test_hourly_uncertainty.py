import sys
from pathlib import Path
from datetime import datetime,timedelta,timezone,date
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"backend"))
from forecast_intervals import band
from forecast_learning import scores
import global_daily as gd
import toronto_hourly as th
import pytest

NOW=datetime(2026,12,21,12,tzinfo=timezone.utc)
def fixture(start,end):
    return {start+timedelta(days=i):[1+(h%3)+(i%7) for h in range(24)] for i in range((end-start).days)}

def test_band_rank_and_minimum():
    assert band([1]*27,"daily_abs_residual") is None
    assert band(range(28),"daily_abs_residual")["radius"]==26

def test_toronto_freeze_score_and_failure():
    first=th.source({},NOW,fixture)
    assert first["state"]=="forecast_available"
    assert first["forecast_day"]["interval"]["calibration_days"]==28
    assert first["h3"]["cells"]=={}
    retry=th.source(first,NOW+timedelta(hours=1),fixture)
    assert retry["forecast_day"]==first["forecast_day"]
    later=th.source(first,NOW+timedelta(days=102),fixture)
    assert later["issued_days"][0]["interval"]==first["forecast_day"]["interval"]
    assert later["prospective"]["interval_matched_periods"]==24
    assert later["prospective"]["interval_matched_days"]==1
    bad=th.source(first,NOW+timedelta(days=1),lambda *_:{})
    assert bad["state"]=="retained_after_error"
    assert bad["forecast_day"]==first["forecast_day"]

def test_reconcile_and_invalid_hour(monkeypatch):
    start=date(2026,4,1);end=start+timedelta(days=1)
    monkeypatch.setattr(th.td,"fetch_counts",lambda *a:{start:3})
    def result(hour,n=3):
        return {"features":[{"attributes":{"OCC_YEAR":"2026","OCC_DOY":"91","OCC_HOUR":str(hour),"n":n}}]}
    assert th.fetch_hours(start,end,lambda _:result(4))[start][4]==3
    for hour,n in [(24,3),(4,2),(0,3)]:
        with pytest.raises(ValueError):th.fetch_hours(start,end,lambda _:result(hour,n))

def test_daily_band_frozen_and_without_extra_history():
    def f(key,start,end):return {start+timedelta(days=i):100 for i in range((end-start).days)}
    first=gd.update_source("seattle",{},NOW,f)
    assert first["forecast"]["interval"]["radius"]==0
    retry=gd.update_source("seattle",first,NOW+timedelta(hours=1),f)
    assert retry["forecast"]==first["forecast"]
    def short(key,start,end):
        return f(key,end-timedelta(days=gd.TRAIN+gd.LAG+1+gd.HOLDOUT),end)
    assert "interval" not in gd.update_source("seattle",{},NOW,short)["forecast"]

def test_coverage_frozen_not_legacy_and_complete_days():
    interval=band([1]*28,"hourly_daily_max_abs_residual")
    rows=[{"day":"a","expected":[2]*24,"observed":[2]*24},
          {"day":"b","expected":[2]*24,"observed":[2]*23+[5],"interval":interval},
          {"day":"c","expected":[2]*24,"observed":[None]+[2]*23,"interval":interval}]
    s=scores(rows)
    assert s["interval_matched_periods"]==47 and s["interval_covered_periods"]==46
    assert s["interval_matched_days"]==1 and s["interval_day_coverage"]==0
    assert s["state"]=="insufficient_evidence"
