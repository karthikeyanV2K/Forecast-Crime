from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import sys
from zoneinfo import ZoneInfo
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"backend"))

from forecast_learning import scores, cell_scores
from forecast_intervals import issued_hourly_band, CALIBRATION_DAYS
from test_global_hourly import records, NOW
import global_hourly as hourly


def test_many_partial_days_do_not_establish_evidence():
    start=date(2026,1,1)
    rows=[{"day":(start+timedelta(days=i)).isoformat(),
           "expected":[1]*24,"observed":[1]+[None]*23,
           "baseline":[2]*24} for i in range(14)]
    result=scores(rows)
    assert result["matched_days"]==14
    assert result["complete_days"]==0
    assert result["partial_days"]==14
    assert result["state"]=="insufficient_evidence"
    assert result["skill_state"]=="insufficient_evidence"
    assert result["paired_baseline_complete_days"]==0
    assert result["pending_periods"]==14*23
    for row in rows: row["observed"]=[1]*24
    assert scores(rows)["state"]=="scored"
    assert scores(rows)["skill_state"]=="scored"
    rows[0].pop("baseline")
    assert scores(rows)["state"]=="scored"
    assert scores(rows)["skill_state"]=="insufficient_evidence"


def test_cell_scores_match_exact_issued_cells_and_explicit_zero():
    rows=[{"day":"2026-01-01","expected":{"a":2,"b":0},"observed":{"a":1,"outside":300},
           "baseline":{"a":3,"b":0}}]
    s=cell_scores(rows)
    assert s["matched_periods"]==1 and s["pending_periods"]==1
    assert s["complete_days"]==0 and s["partial_days"]==1
    assert s["unique_issued_cells"]==2
    rows[0]["observed"]["b"]=0
    s=cell_scores(rows, minimum_days=1)
    assert s["complete_days"]==1 and s["state"]=="scored"
    assert s["paired_baseline_complete_days"]==1
    assert s["paired_improvement_pct"]==50
    assert s["unit"]=="cell-day"


def test_hourly_cell_requires_all_issued_cells_complete():
    row={"day":"2026-01-01","expected":{"a":[1]*24,"b":[2]*24},
         "observed":{"a":[1]*24,"b":[2]*23+[None]}}
    s=cell_scores([row],hourly=True,minimum_days=1)
    assert s["matched_periods"]==47
    assert s["pending_periods"]==1 and s["complete_days"]==0
    assert s["unit"]=="cell-hour"
    assert s["paired_baseline_periods"]==0 and "paired_improvement_pct" not in s


def test_calibration_only_complete_past_same_model_immutable_days():
    start=date(2026,8,1)
    rows=[]
    for i in range(CALIBRATION_DAYS):
        day=start+timedelta(days=i)
        rows.append({"day":day.isoformat(),"issued_at":(day-timedelta(days=1)).isoformat()+"T12:00:00+00:00",
                     "expected":[2]*24,"observed":[1]*24,"observed_complete":True,"model":"m"})
    zone=ZoneInfo("America/Chicago")
    cutoff=start+timedelta(days=CALIBRATION_DAYS-1)
    assert issued_hourly_band(rows,"m",cutoff,zone)["radius"]==1
    assert issued_hourly_band(rows,"another_model",cutoff,zone) is None
    assert issued_hourly_band(rows,"m",cutoff-timedelta(days=1),zone) is None
    invalid=dict(rows[0],observed_complete=False)
    assert issued_hourly_band([invalid]+rows[1:],"m",cutoff,zone) is None
    late=dict(rows[0],issued_at=start.isoformat()+"T12:00:00+00:00")
    assert issued_hourly_band([late]+rows[1:],"m",cutoff,zone) is None
    assert issued_hourly_band([rows[0]]*CALIBRATION_DAYS,"m",cutoff,zone) is None


def test_source_does_not_score_day_with_invalid_hour():
    first=hourly.source("chicago",{},NOW,records)
    target=date.fromisoformat(first["forecast_day"]["day"])
    def partial(key,start,end):
        rows=records(key,start,end)
        for row in rows:
            if row["date"]==target.isoformat()+"T04:00:00":
                row["date"]=target.isoformat()+"T99:00:00"
                break
        return rows
    later=hourly.source("chicago",first,NOW+timedelta(days=20),partial)
    assert later["state"]=="forecast_available"
    assert "observed" not in later["issued_days"][0]
    assert later["prospective"]["matched_periods"]==0
    assert later["h3_prospective"]["matched_periods"]==0
    assert later["h3_hourly_prospective"]["matched_periods"]==0


def test_h3_frozen_baseline_and_real_ledger_coverage():
    first=hourly.source("chicago",{},NOW,records)
    same=hourly.source("chicago",first,NOW+timedelta(hours=1),records)
    assert first["h3_issued"]==same["h3_issued"]
    assert first["h3_hourly_issued"]==same["h3_hourly_issued"]
    assert first["h3"]["cells"]==same["h3"]["cells"]
    later=hourly.source("chicago",first,NOW+timedelta(days=20),records)
    assert later["h3_prospective"]["complete_days"]==1
    assert later["h3_hourly_prospective"]["paired_baseline_periods"]==24
    assert later["h3_hourly_prospective"]["complete_days"]==1
    assert later["h3_hourly_prospective"]["state"]=="insufficient_evidence"


def test_hourly_band_attached_to_new_issue_only_when_enough_reconciled_history():
    zone=ZoneInfo("America/Chicago")
    end=NOW.astimezone(zone).date()-timedelta(days=hourly.LAG)
    dates=[end-timedelta(days=i) for i in range(CALIBRATION_DAYS+3,0,-1)]
    rows=[{"day":d.isoformat(),"issued_at":(d-timedelta(days=1)).isoformat()+"T12:00:00+00:00",
           "expected":[2]*24,"baseline":[2]*24,"model":"lagged-city-hour-count-v3"} for d in dates if hourly.regular_day(d,zone)]
    result=hourly.source("chicago",{"issued_days":rows},NOW,records,extend_history=True)
    band=result["forecast_day"]["interval"]
    assert band["calibration_days"]==CALIBRATION_DAYS and band["radius"]==1
    assert result["forecast"]["interval"]==band
    retry=hourly.source("chicago",result,NOW+timedelta(hours=1),records,extend_history=True)
    assert retry["forecast_day"]==result["forecast_day"]
