import hashlib
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import d1_storage as store
import hourly
import sf_live
import main


def test_cache_verified_readback_only_aggregate(monkeypatch):
    monkeypatch.setenv("FORECAST_STORAGE_URL", store.ORIGIN)
    monkeypatch.setenv("FORECAST_STORAGE_TOKEN", "fixture-only-" + "x"*32)
    client = store.Storage()
    value = {"kind": "sf-aggregates-v1", "history": {}}
    envelope = {"version": 1, "generated_at": "2026-12-21T00:00:00+00:00", "value": value}
    payload = json.dumps(envelope)
    valid = {"cache": {"payload": payload, "sha256": hashlib.sha256(payload.encode()).hexdigest()}}
    monkeypatch.setattr(client, "request", Mock(side_effect=[valid, {"cache": {"payload": payload, "sha256": "wrong"}}]))
    assert client.source_cache("sf") == value
    with pytest.raises(store.StorageError, match="integrity"):
        client.source_cache("sf")


def test_restart_archive_rehydrate_then_incremental_and_late_import(tmp_path):
    today = datetime.now(timezone.utc).date()
    entries = {}
    client = Mock()
    def insert(days, hour):
        target = datetime.combine(today - timedelta(days=days), datetime.min.time()).replace(hour=hour)
        key = target.strftime("%Y%m%d-%H.json")
        entries[key] = {"target_hour": target.isoformat(), "expected_incidents": 2}
        return key
    first, last = insert(2, 1), insert(0, 1)
    client.archive.side_effect = lambda city, since: sorted((k,v) for k,v in entries.items() if k >= since)
    client.archive_state.side_effect = lambda city, since: (len(entries), max(entries))
    assert store.restore(client, "chicago", tmp_path) == {first,last}
    client.archive.reset_mock()
    assert store.restore(client, "chicago", tmp_path) == {first,last}
    client.archive.assert_not_called()
    newest = insert(0, 2)
    assert store.restore(client, "chicago", tmp_path) == {first,last,newest}
    client.archive.assert_called_once_with("chicago",last)
    old = insert(1, 1)
    client.archive.reset_mock()
    assert store.restore(client, "chicago", tmp_path) == {first,last,newest,old}
    assert client.archive.call_count == 2  # suffix then full scan
    # A damaged local copy may not be silently trusted just because the count
    # and latest remote issuance key match.
    (tmp_path/"forecasts"/first).write_text(json.dumps({**entries[first], "expected_incidents": 3}))
    with pytest.raises(store.StorageError, match="conflict"):
        store.restore(client, "chicago", tmp_path)


def chicago_cache(target):
    end = target.normalize()-pd.Timedelta(days=7)
    return dict(kind="chicago-aggregates-v1", start=str((end-pd.Timedelta(days=210)).date()),
        end=str(end.date()), counts_checked_day=str(target.date()),
        counts=[[1]*22 for _ in range(5040)], weather=[[7.0,0.0,2.0] for _ in range(5040)])


def fake_weather(target, cache, monkeypatch):
    calls = []
    def fetch(url, params):
        calls.append((url,params))
        if url == hourly.CRIME:
            return ("max\n"+cache["end"]+"T03:00:00\n").encode()
        idx = pd.date_range(params["start_date"], params["end_date"], freq="h", tz="UTC")
        payload = {"time": [str(t) for t in idx]}
        for col in hourly.FIELDS: payload[col] = [1.0]*len(idx)
        return json.dumps({"hourly":payload}).encode()
    monkeypatch.setattr(hourly,"fetch",fetch)
    return calls


def test_chicago_cold_start_reuses_210_day_aggregate_and_fetches_fresh_weather(tmp_path,monkeypatch):
    target = pd.Timestamp("2026-12-21T11:00:00")
    cache = chicago_cache(target)
    calls = fake_weather(target,cache,monkeypatch)
    monkeypatch.setattr(hourly,"ROOT",tmp_path)
    monkeypatch.setattr(hourly,"_download_counts",Mock(side_effect=AssertionError("must not redownload unchanged count window")))
    save = Mock()
    counts, weather = hourly.collect(target,cache,save)
    assert len(counts) == 5040 and counts.sum().sum() == 5040*22
    assert weather.loc[target].tolist() == [1.0]*3
    assert calls[1][1]["start_date"] > cache["start"]
    assert save.call_args.args[0]["counts"] == cache["counts"]


def test_chicago_new_cutoff_downloads_only_recent_count_window(tmp_path,monkeypatch):
    target = pd.Timestamp("2026-12-21T11:00:00")
    cache = chicago_cache(target-pd.Timedelta(days=1))
    fresh = chicago_cache(target)
    fake_weather(target,fresh,monkeypatch)
    monkeypatch.setattr(hourly,"ROOT",tmp_path)
    calls = []
    def counts(start,end):
        calls.append((start,end))
        idx = pd.date_range(start,end,freq="h",inclusive="left")
        return pd.DataFrame(2,index=idx,columns=hourly.DISTRICTS)
    monkeypatch.setattr(hourly,"_download_counts",counts)
    result,_=hourly.collect(target,cache)
    assert len(result) == 5040
    assert calls == [(pd.Timestamp(fresh["end"])-pd.Timedelta(days=14),pd.Timestamp(fresh["end"]))]
    assert result.iloc[0].sum() == 22 and result.iloc[-1].sum() == 44


def test_sf_reuses_durable_history_on_empty_disk_and_invalid_cache_refetches(tmp_path,monkeypatch):
    today=pd.Timestamp("2026-12-21")
    idx=pd.date_range(today-pd.Timedelta(days=84),today,freq="h",inclusive="left")
    data={t.isoformat():2 for t in idx}
    cache={"kind":"sf-aggregates-v1","history":{"day":str(today.date()),"values":[data,data]}}
    monkeypatch.setattr(sf_live,"STORE",tmp_path)
    monkeypatch.setattr(sf_live,"hourly_counts",Mock(side_effect=AssertionError("Unexpected historical query")))
    reports,closed=sf_live.history(today,cache)
    assert len(reports)==len(closed)==2016 and (tmp_path/"history.json").exists()
    sf_live.hourly_counts.assert_not_called()
    broken=dict(data)
    broken.pop(next(iter(broken)))
    assert sf_live._cached_history({"day":str(today.date()),"values":[broken,data]},today) is None


def test_durable_slot_complete_deduplicates_after_wake(monkeypatch):
    monkeypatch.setattr(store,"_last_scheduled_slot",None)
    client=Mock()
    client.job_status.return_value={"state":"complete","trigger":"scheduled","slot":123}
    monkeypatch.setattr(store,"Storage",lambda:client)
    mocked=Mock(return_value=True)
    monkeypatch.setattr(store,"start_job",mocked)
    assert not store.start_scheduled_job(123)
    mocked.assert_not_called()
    assert store.start_scheduled_job(124)
    mocked.assert_called_once_with(False,scheduled_slot=124,resume={})


def test_partial_same_slot_resumes_only_pending_sources(monkeypatch):
    monkeypatch.setattr(store,"_last_scheduled_slot",None)
    monkeypatch.setattr(store,"_status",{"state":"idle"})
    client=Mock()
    client.job_status.return_value={"state":"partial","trigger":"scheduled","slot":123,
                                    "sources":{"sf":"saved_and_verified","chicago":"failed"}}
    monkeypatch.setattr(store,"Storage",lambda:client)
    mocked=Mock(return_value=True)
    monkeypatch.setattr(store,"start_job",mocked)
    assert store.start_scheduled_job(123)
    resume=mocked.call_args.kwargs["resume"]
    attempted=[]
    monkeypatch.setattr(store,"refresh_city",lambda c,name:attempted.append(name))
    monkeypatch.setattr(store,"refresh_atlas",lambda c,name:attempted.append(name))
    result=store.refresh(scheduled_slot=123,resume=resume)
    assert attempted==["chicago",store.scheduled_atlas_view(123)]
    assert result["sf"]=="saved_and_verified"


def test_direct_render_read_uses_d1_on_cold_filesystem(monkeypatch):
    client=Mock()
    client.snapshot.return_value=["2026-12-21T00:00:00"]
    monkeypatch.setattr(store,"Storage",lambda:client)
    result=TestClient(main.app).get("/api/hourly/issued")
    assert result.status_code==200
    assert result.json()==client.snapshot.return_value
    client.snapshot.assert_called_once_with("issued")
