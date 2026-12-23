"""Offline reproducible snapshots of global annual and source-native hourly history.

No production writes, no fabricated empty intervals, no individual addresses,
identifiers or coordinates. Rates, reported counts, and reference geography
are separate datasets. Chicago hours are local wall-clock bins (DST folds
are not resolvable from the provider's timestamp).
"""
import argparse
from collections import defaultdict
from datetime import date,timedelta,datetime
import csv
import gzip
import hashlib
import io
import json
import math
from pathlib import Path
try:
    from .national_codes import ISO3_TO_2
except ImportError:
    from national_codes import ISO3_TO_2

YEARS=tuple(range(1990,2026))
WB_URL="https://api.worldbank.org/v2/country/all/indicator/VC.IHR.PSRC.P5?date=1990:2025&format=json&per_page=20000"
CHI_URL="https://data.cityofchicago.org/resource/ijzp-q8t2.json"
UNODC_URL="https://data.unodc.org/api/dataset/v1/reports/"
REPORTS={"other-crime":"unodc","hom-victim":"unodc-hom-victim","violent-offences":"unodc-violent-offences",
         "econ-corruption":"unodc-econ-corruption","tip-offences":"unodc-tip-offences","econ-environ":"unodc-econ-environ"}
def sha(raw):return hashlib.sha256(raw).hexdigest()

def longest(years):
    best=n=0;last=None
    for y in sorted(set(years)):
        n=n+1 if last is not None and y==last+1 else 1
        best=max(n,best);last=y
    return best

def load_json(path):
    raw=path.read_bytes()
    return json.loads(raw),sha(raw)

def world_bank(data):
    meta,rows=data
    if meta["pages"]!=1 or meta["total"]!=len(rows):raise ValueError("incomplete World Bank response")
    groups={};seen=set()
    for r in rows:
        code=r["countryiso3code"];year=int(r["date"])
        if code not in ISO3_TO_2 or year not in YEARS:continue
        if r["indicator"]["id"]!="VC.IHR.PSRC.P5":raise ValueError("unexpected measure")
        if (code,year) in seen:raise ValueError("duplicate country year")
        seen.add((code,year)); v=r["value"]
        if v is None:continue
        if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or v<0:raise ValueError("invalid rate")
        groups.setdefault((code,r["country"]["value"]),{})[year]=v
    return groups

def read_unodc(inputs,filename):
    data,digest=load_json(inputs/filename);digests=[digest]
    meta=data["meta"]; rows=list(data["data"])
    if meta["offset"]!=0 or meta["count"]!=len(rows) or not 0<len(rows)<=meta["total"]<=25000:
        raise ValueError("invalid first UNODC page")
    while len(rows)<meta["total"]:
        page,digest=load_json(inputs/f"{filename}-{len(rows)}")
        m=page["meta"]
        if not meta["next"] or page["report"]["id"]!=data["report"]["id"] or m["offset"]!=len(rows) or m["total"]!=data["meta"]["total"] or m["count"]!=len(page["data"]) or not page["data"]:
            raise ValueError("invalid UNODC pagination")
        rows.extend(page["data"]);digests.append(digest);meta=m
    if len(rows)!=meta["total"] or meta["next"]:raise ValueError("incomplete UNODC pagination")
    return {**data,"data":rows,"meta":{**data["meta"],"count":len(rows),"next":None}},digests

def unodc(data,report):
    meta,rows=data["meta"],data["data"]
    if data["report"]["id"]!=report or meta["offset"]!=0 or meta["count"]!=len(rows) or meta["total"]!=len(rows) or meta["next"]:
        raise ValueError("incomplete UNODC report")
    groups=defaultdict(dict);invalid=set()
    for r in rows:
        code=r.get("iso3_code");y=r.get("year")
        if code not in ISO3_TO_2 or y not in YEARS or r.get("unitofmeasurement")!="Counts" or r.get("age")!="Total" or r.get("sex")!="Total":continue
        if report=="hom-victim" and (r.get("indicator"),r.get("dimension"),r.get("category"))!=("Victims of intentional homicide","Total","Total"):continue
        if report=="tip-offences" and (r.get("dimension"),r.get("category"))!=("Total","Total"):continue
        key=tuple(r.get(k) or "" for k in ("iso3_code","country","indicator","dimension","category","source"))
        if not all(isinstance(x,str) for x in key):raise ValueError("invalid group")
        v=r.get("value")
        if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or v<0 or int(v)!=v or (y in groups[key] and groups[key][y]!=v):
            invalid.add((key,y));continue
        groups[key][y]=int(v)
    for key,y in invalid:groups[key].pop(y,None)
    return {k:v for k,v in groups.items() if v}

def chicago(rows,year,total):
    # No row means unknown, not zero. Independent official total verifies
    # returned reported counts, but does not certify occurrence completeness.
    out={}
    for row in rows:
        dt=datetime.fromisoformat(row["day"])
        h=int(row["hour"]);n=int(row["n"])
        if dt.year!=year or dt.time()!=datetime.min.time() or dt.tzinfo or not 0<=h<24 or n<=0:raise ValueError("invalid hourly bin")
        key=(dt.date().isoformat(),h)
        if key in out:raise ValueError("duplicate hourly bin")
        out[key]=n
    if sum(out.values())!=total:raise ValueError("hourly counts disagree with independent annual total")
    return out

def write_shard(out,name,header,rows):
    buf=io.StringIO(newline="");w=csv.writer(buf,lineterminator="\n");w.writerow(header);w.writerows(rows)
    b=gzip.compress(buf.getvalue().encode("utf-8"),mtime=0)
    (out/name).write_bytes(b)
    return {"file":name,"sha256":sha(b),"rows":len(rows),"bytes":len(b)}

def archive_groups(out,name,groups,header):
    keys=sorted(groups);files=[]
    for i in range(0,len(keys),100):
        batch=[[*key,*[groups[key].get(y,"") for y in YEARS]] for key in keys[i:i+100]]
        files.append(write_shard(out,f"{name}-{i//100:02}.csv.gz",[*header,*YEARS],batch))
    by_country=defaultdict(set)
    for key,vals in groups.items():by_country[key[0]].update(vals)
    return {"files":files,"series":len(groups),"countries":len(by_country),"observations":sum(map(len,groups.values())),
            "series_with_30_contiguous_years":sum(longest(v)>=30 for v in groups.values()),
            "first_year":min(y for v in groups.values() for y in v),"last_year":max(y for v in groups.values() for y in v)}

def build(inputs,out):
    inputs,out=Path(inputs),Path(out);out.mkdir(parents=True,exist_ok=True)
    result={"schema":1,"missing":"blank=unknown; 0=reported zero","sources":{},"unavailable":{}}
    data,digest=load_json(inputs/"wb");groups=world_bank(data)
    result["sources"]["world-bank-rate"]={"url":WB_URL,"raw_sha256":digest,"unit":"victims per 100,000 population",
        **archive_groups(out,"wb-rate",groups,["iso3","country"])}
    for report,filename in REPORTS.items():
        try:
            data,digests=read_unodc(inputs,filename);groups=unodc(data,report)
            if not groups:raise ValueError("no usable observations")
            result["sources"][report]={"url":UNODC_URL+report+"/data","raw_page_sha256":digests,
                "unit":"reported victims" if report=="hom-victim" else "reported offences",
                **archive_groups(out,"unodc-"+report,groups,["iso3","country","indicator","dimension","category","provider_series"])}
        except (OSError,ValueError,KeyError) as e:result["unavailable"][report]=str(e)
    totals,totals_hash=load_json(inputs/"chicago-totals")
    totals={int(r["year"]):int(r["n"]) for r in totals}
    files=[];years={}
    for year in range(2001,2026):
        try:
            data,digest=load_json(inputs/f"chicago{year}");vals=chicago(data,year,totals[year])
            day=date(year,1,1);rows=[]
            while day.year==year:
                k=day.isoformat();rows.append([k,*[vals.get((k,h),"") for h in range(24)]])
                day+=timedelta(days=1)
            f=write_shard(out,f"chicago-{year}.csv.gz",["local_date",*range(24)],rows);files.append(f)
            years[str(year)]={"source_sha256":digest,"reported_rows":totals[year],"observed_hour_bins":len(vals),"missing_hour_bins":len(rows)*24-len(vals)}
        except (OSError,ValueError,KeyError) as e:result["unavailable"][f"chicago-{year}"]=str(e)
    result["sources"]["chicago-hourly"]={"url":CHI_URL,"unit":"provider records; homicide rows may be victim-level",
        "time_precision":"reported local wall-clock hour; some occurrence times estimated; no DST disambiguation",
        "annual_totals_raw_sha256":totals_hash,"files":files,"years":years}
    (out/"manifest.json").write_text(json.dumps(result,indent=2,sort_keys=True)+"\n")
    return result

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("inputs");p.add_argument("output");a=p.parse_args()
    print(json.dumps(build(a.inputs,a.output),indent=2))
