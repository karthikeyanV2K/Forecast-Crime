import sys
from pathlib import Path
from datetime import date,datetime,timedelta,timezone
from unittest.mock import Mock
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"backend"))
import global_hourly as g
from hourly_models import benchmark,CANDIDATES
from hourly_archive import merge_history,backfill_window,archive_plan
from backfill_hourly_archive import backfill
from test_global_hourly import NOW,records


def test_model_selection_never_trains_on_holdout_or_recent_unpublished():
    dates=[date(2026,1,1)+timedelta(days=i) for i in range(150)]
    calls=[]
    def predictor(train,targets,vector,candidates):
        assert max(train)<min(targets)-timedelta(days=15)
        calls.append((train,targets,candidates))
        return {c:np.full((len(targets),24),1 if c=="weekday" else 2) for c in candidates}
    r=benchmark(dates,dates[-1]+timedelta(days=16),lambda d:[1]*24,14,predictor)
    assert len(calls)==3
    assert max(calls[0][1])<min(calls[1][1])-timedelta(days=15)
    assert set(calls[0][2])==set(CANDIDATES)
    assert r["selected"]=="weekday" and r["holdout_mae"]=={"mean":1,"weekday":0}
    assert r["expected"]==[1]*24


def test_partition_recurses_only_on_explicit_budget_and_reconciles():
    start=date(2026,8,1); end=start+timedelta(days=8)
    calls=[]
    def fetch(key,a,b):
        calls.append((a,b))
        if (b-a).days>2:raise g.PartitionBudgetExceeded()
        return records(key,a,b)
    days,hours,_,_,valid,_,complete,total=g.aggregate_partitions("chicago",start,end,fetch)
    assert len(days)==len(complete)==8 and valid==total==192
    assert len(calls)==7 and all(sum(hours[d].values())==24 for d in days)


def test_archives_only_complete_valid_vectors_and_plan_is_bounded():
    end=date(2026,12,1)
    old={"2025-11-30":[1]*24,"2026-10-01":[1]*24,"2026-10-02":[1]*23}
    history=merge_history(old,{"2026-10-01":[2]*24,"2026-10-03":[0]*24},end,"America/Chicago")
    assert history=={"2026-10-01":[2]*24}
    assert backfill_window(history,date(2026,10,1),end)==(date(2026,9,3),date(2026,10,1))
    snapshot={"locations":{"chicago":{"state":"forecast_available","timezone":"America/Chicago","history_archive":history}}}
    assert archive_plan(snapshot,NOW)=={} # incomplete month not archived
    history={(date(2026,10,1)+timedelta(days=i)).isoformat():[2]*24 for i in range(31)}
    snapshot["locations"]["chicago"]["history_archive"]=history
    plan=archive_plan(snapshot,NOW); assert len(plan)==1
    key,(city,month,sha,payload)=next(iter(plan.items()))
    assert key=="hourly-history:chicago:2026-10" and payload["days"]==history
    snapshot["locations"][city]["archive_months"][month]=sha
    assert archive_plan(snapshot,NOW)=={}


def test_backfill_resume_and_no_unobserved_zero():
    client=Mock();client.snapshot.return_value=None
    r=backfill(client,"chicago",date(2026,8,1),date(2026,10,1),1,NOW,records)
    assert r=={"verified_existing":0,"published":1,"pending":0,"processed":1,"next_month":"2026-09-01"}
    view,payload=next(iter(client.publish.call_args.args[1].items()))
    assert view=="hourly-history:chicago:2026-08" and len(payload["days"])==31
    client.snapshot.return_value=payload;client.publish.reset_mock()
    r=backfill(client,"chicago",date(2026,8,1),date(2026,9,1),1,NOW,records)
    assert r["verified_existing"]==1
    client.publish.assert_not_called()


def test_late_issuance_not_reconciled_and_historical_geometry_retained():
    first=g.source("chicago",{},NOW,records)
    row=dict(first["issued_days"][0]);row["issued_at"]=row["day"]+"T23:59:59+00:00"
    first["issued_days"]=[row]
    later=g.source("chicago",first,NOW+timedelta(days=20),records)
    assert "observed" not in later["issued_days"][0]
    assert set(first["h3_hourly_issued"][0]["expected"])<=set(later["h3_geometry"])


def test_monthly_archive_and_global_forecast_are_separate_writes(tmp_path,monkeypatch):
    import d1_storage as storage
    snapshot={"fetched_at":NOW.isoformat(),"locations":{"chicago":{"state":"forecast_available","timezone":"America/Chicago",
        "history_archive":{(date(2026,8,1)+timedelta(days=i)).isoformat():[1]*24 for i in range(31)},"history_archive_status":{},"archive_months":{}}}}
    monkeypatch.setattr(g,"refresh",lambda *_:snapshot)
    c=Mock();c.snapshot.return_value=None
    storage.refresh_atlas(c,"global-hourly",tmp_path)
    writes=[x.args[1] for x in c.publish.call_args_list]
    assert list(writes[0])==["hourly-history:chicago:2026-08"]
    assert list(writes[1])==["global-hourly"]
    assert snapshot["locations"]["chicago"]["history_archive_status"]["partition_state"]=="verified"


def test_failed_archive_write_does_not_block_current_forecast(tmp_path,monkeypatch):
    import d1_storage as storage
    snapshot={"fetched_at":NOW.isoformat(),"locations":{"chicago":{"state":"forecast_available","timezone":"America/Chicago",
        "history_archive":{(date(2026,8,1)+timedelta(days=i)).isoformat():[1]*24 for i in range(31)},"history_archive_status":{},"archive_months":{}}}}
    monkeypatch.setattr(g,"refresh",lambda *_:snapshot)
    c=Mock();c.snapshot.return_value=None
    c.publish.side_effect=[storage.StorageError("unavailable"),None]
    storage.refresh_atlas(c,"global-hourly",tmp_path)
    assert list(c.publish.call_args.args[1])==["global-hourly"]
    assert snapshot["locations"]["chicago"]["history_archive_status"]["partition_state"]=="pending_storage_retry"
    assert snapshot["locations"]["chicago"]["archive_months"]=={}
