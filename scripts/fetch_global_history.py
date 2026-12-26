"""Explicit offline operator command. No automatic downloads during web startup."""
import argparse
from pathlib import Path
import json
import sys
from urllib.parse import urlencode
from urllib.request import Request,urlopen

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend.global_history_archive import WB_URL, CHI_URL, UNODC_URL, REPORTS
from backend.postal_reference import URL as POSTAL_URL

def fetch(url,path,cap=8_000_000):
    with urlopen(Request(url,headers={"User-Agent":"Forecast-Crime offline archive/1.0"}),timeout=90) as r:
        data=r.read(cap+1)
    if len(data)>cap:raise ValueError("response cap exceeded")
    path.write_bytes(data)
    return data

def run(dest,postal=False):
    dest.mkdir(parents=True,exist_ok=True)
    fetch(WB_URL,dest/"wb")
    for report,filename in REPORTS.items():
        p={"unitofmeasurement":"Counts","age":"Total","sex":"Total","year_start":1990,"year_end":2025,"limit":10000}
        if report=="hom-victim":p.update(indicator="Victims of intentional homicide",dimension="Total",category="Total")
        if report=="tip-offences":p.update(dimension="Total",category="Total")
        offset=0;total=None
        while True:
            name=filename if offset==0 else f"{filename}-{offset}"
            data=json.loads(fetch(UNODC_URL+report+"/data?"+urlencode({**p,"offset":offset}),dest/name))
            m=data["meta"]
            if total is None:total=m["total"]
            if m["offset"]!=offset or m["total"]!=total or total>25000 or m["count"]!=len(data["data"]) or not data["data"]:
                raise ValueError("invalid report pagination")
            offset+=m["count"]
            if offset==total and not m["next"]:break
            if offset>=total or not m["next"]:raise ValueError("incomplete report")
    for y in range(2001,2026):
        p={"$select":"date_trunc_ymd(date) as day,date_extract_hh(date) as hour,count(*) as n",
           "$where":f"date >= '{y}-01-01T00:00:00' AND date < '{y+1}-01-01T00:00:00'",
           "$group":"day,hour","$order":"day,hour","$limit":10000}
        fetch(CHI_URL+"?"+urlencode(p),dest/f"chicago{y}")
    p={"$select":"date_extract_y(date) as year,count(*) as n","$where":"date >= '2001-01-01T00:00:00' AND date < '2026-01-01T00:00:00'","$group":"year","$order":"year","$limit":100}
    fetch(CHI_URL+"?"+urlencode(p),dest/"chicago-totals")
    if postal:fetch(POSTAL_URL,dest/"postal.zip",100_000_000)

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("directory",type=Path);p.add_argument("--postal",action="store_true")
    a=p.parse_args();run(a.directory,a.postal)
