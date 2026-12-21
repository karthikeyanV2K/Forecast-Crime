import sys
from pathlib import Path
from datetime import date,datetime,timedelta,timezone
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"backend"))
import colombia_daily as co
import global_daily as gd

NOW=datetime(2026,12,21,12,tzinfo=timezone.utc)

def test_category_specific_query_and_metadata(monkeypatch):
    seen=[]
    start=date(2026,1,1)
    def query(params,dataset):
        seen.append(dataset)
        assert "cod_muni='11001'" in params["$where"]
        if "$group" in params:
            return [{"day":"2026-01-01","n":"3","rows":"2"}]
        return [{"rows":"2","n":"3","known":"2"}]
    monkeypatch.setattr(co,"query",query)
    assert co.fetch_counts("co-bogota-injury",start,start+timedelta(days=1))=={start:3}
    assert seen==[co.INJURY_DATASET]*3
    def fixture(key,start,end):
        return {start+timedelta(days=i):12 for i in range((end-start).days)}
    injury=gd.update_source("co-bogota-injury",{},NOW,fixture)
    theft=gd.update_source("co-bogota-theft",{},NOW,fixture)
    assert injury["category"]=="Personal injury" and theft["category"]=="Personal theft"
    assert injury["dataset"]==co.INJURY_DATASET and theft["dataset"]==co.DATASET
    assert injury["source_url"].endswith(co.INJURY_DATASET)
    assert injury["region_code"]==theft["region_code"]=="CO-11001"

def test_new_municipalities_are_not_interchangeable():
    keys={"co-bucaramanga-theft":"68001","co-ibague-theft":"73001","co-pereira-theft":"66001","co-cucuta-theft":"54001","co-santa-marta-theft":"47001"}
    for key,code in keys.items():
        assert key in gd.SOURCES
        assert co.MUNICIPALITIES[key][1]==code
        def missing(key,start,end):
            return {start+timedelta(days=i):10 for i in range((end-start).days-1)}
        outcome=gd.update_source(key,{},NOW,missing)
        assert outcome["state"]=="insufficient_or_unavailable"
        assert "forecast" not in outcome
