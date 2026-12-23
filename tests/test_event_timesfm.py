from datetime import datetime, timezone, timedelta
import pytest
from backend.event_replay import Series,connect,append_observation,timeline
from backend.event_timesfm import forecast_candidate, benchmark, load_local

DAY=timedelta(days=1)
START=datetime(2025,1,1,tzinfo=timezone.utc)
SERIES=Series("chicago","US-CHI","city","provider_reported_total","day","v1","total")

class Model:
    def __init__(self):self.calls=[]
    def forecast(self,horizon,inputs):
        self.calls.append((horizon,inputs))
        return [[float(i+10) for i in range(horizon)]],None

def inputs(n=40, gap=None):
    c=connect()
    for i in range(n):
        if i==gap:continue
        t=START+i*DAY
        append_observation(c,SERIES,start=t,published_at=t+3*DAY,collected_at=t+3*DAY,
                           state="complete",count=10,artifact_sha256="a"*64)
    return c

def test_bridge_does_not_mislabel_last_known_forecast():
    c=inputs();m=Model();o=START+30*DAY
    p=forecast_candidate(c,SERIES,o,[o,o+DAY],m)
    assert p["state"]=="experimental"
    assert p["bridge_steps"]==2
    assert p["predictions"]==[12,13]
    assert m.calls[0][0]==4
    assert len(m.calls[0][1][0])==28

def test_contiguous_missing_is_not_interpolated():
    c=inputs(gap=24);m=Model();o=START+30*DAY
    assert forecast_candidate(c,SERIES,o,[o],m)["state"]=="withheld_short_contiguous_history"
    assert not m.calls

def test_candidate_excludes_future_data_and_scores_paired_outcomes():
    c=inputs();m=Model()
    p=benchmark(c,SERIES,[START+30*DAY],START+40*DAY,1,m)
    assert p["matched"]==1
    assert p["timesfm_mae"]==2
    assert p["baseline_mae"]==0

def test_missing_checkpoint_never_downloads(tmp_path):
    with pytest.raises(ValueError):
        load_local(tmp_path)
