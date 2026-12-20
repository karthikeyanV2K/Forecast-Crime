"""Official Colombia Ministerio de Defensa annual department and municipality series.

Only server-aggregated victim counts, never individual records or coordinates.
A missing municipality month is unknown, not zero. Department and municipal
levels overlap; they must never be combined. No daily/hourly claims.
"""
from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
import re
from urllib.request import Request, urlopen
from urllib.parse import urlencode
from national_forecasts import model, tail

VIEWS={
    "regional-colombia-homicide":("m8fd-ahd9","Homicide victims"),
    "regional-colombia-injury":("jr6v-i33g","Personal injury victims"),
}
LIMIT=30001
MAX_RESPONSE=8_000_000

def query(dataset, params):
    url="https://www.datos.gov.co/resource/"+dataset+".json?"+urlencode(params)
    with urlopen(Request(url,headers={"Accept":"application/json","User-Agent":"Forecast-Crime/1.0"}),timeout=60) as r:
        raw=r.read(MAX_RESPONSE+1)
    if len(raw)>MAX_RESPONSE:raise ValueError("Colombia response cap")
    rows=json.loads(raw)
    if not isinstance(rows,list):raise ValueError("invalid Colombia response")
    return rows

def fetch_report(view,year):
    dataset,_=VIEWS[view]
    where=f"fecha_hecho >= '2003-01-01' AND fecha_hecho < '{year}-01-01'"
    def control():
        row=query(dataset,{"$select":"count(*) AS rows,sum(cantidad) AS n","$where":where})[0]
        return int(row["rows"]),int(row["n"])
    expected=control()
    if expected[0]<=0:raise ValueError("empty Colombia report")
    result=[]
    for level,code,name in [("department","cod_depto","departamento"),("municipality","cod_muni","municipio")]:
        data=query(dataset,{"$select":f"{code} AS code,max({name}) AS name,date_trunc_y(fecha_hecho) AS year,sum(cantidad) AS n,count(*) AS rows,count(distinct date_trunc_ym(fecha_hecho)) AS months",
            "$where":where,"$group":"code,year","$order":"code,year","$limit":LIMIT})
        if len(data)>=LIMIT:raise ValueError("Colombia report truncated")
        if (sum(int(r["rows"]) for r in data),sum(int(r["n"]) for r in data))!=expected:
            raise ValueError("Colombia count or source total mismatch")
        result.extend({**r,"level":level} for r in data)
    if control()!=expected:raise ValueError("Colombia report revised while downloading")
    return expected[0],result

def normalize(rows,year):
    groups={}
    for r in rows:
        level=r.get("level");code=r.get("code")
        if level not in ("department","municipality") or not isinstance(code,str) or not re.fullmatch(r"\d{2}" if level=="department" else r"\d{5}",code):
            continue
        name=r.get("name")
        if not isinstance(name,str) or not name.strip():continue
        y=int(r["year"][:4]);n=int(r["n"]);months=int(r["months"])
        if not 2003<=y<year or n<0 or not 1<=months<=12:raise ValueError("invalid Colombia period")
        key=level+":"+code
        g=groups.setdefault(key,{"level":level,"region_code":"CO-"+code,"name":name,"counts":{},"unknown":[],"seen":set()})
        if y in g["seen"]:raise ValueError("duplicate Colombia region year")
        g["seen"].add(y)
        if months==12:g["counts"][y]=n
        else:g["unknown"].append(y)
    return groups

def refresh(view,prior=None,now=None,fetch=fetch_report):
    now=now or datetime.now(timezone.utc);year=now.year;target=year+1
    source_rows,rows=fetch(view,year)
    groups=normalize(rows,year)
    if not groups:raise ValueError("no eligible Colombian region series")
    fingerprint=hashlib.sha256(json.dumps(rows,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    if prior and prior.get("source_hash")==fingerprint and prior.get("target_year")==target:return prior
    old=(prior or {}).get("locations",{})
    dataset,category=VIEWS[view];source="https://www.datos.gov.co/d/"+dataset
    locations={}
    for key,g in groups.items():
        counts=g["counts"]
        issued=[dict(i) for i in old.get(key,{}).get("issued",[])]
        for i in issued:
            y=int(i["target"])
            if y in counts:i.update(observed=counts[y],error=round(counts[y]-i["expected"],2))
        fit=model(tail(counts),target)
        if fit and not any(i["target"]==str(target) for i in issued):
            issued.append({"target":str(target),"expected":fit["expected"],"raw_expected":fit["raw_expected"],"correction":fit["correction"],"issued_at":now.isoformat(),"observed":None,"error":None})
        current=next((i for i in issued if i["target"]==str(target)),None)
        locations[key]={"name":g["name"],"country":"Colombia","country_code":"CO","region_code":g["region_code"],"level":g["level"],
            "frequency":"annual","category":category,"count_unit":"reported victims","source_url":source,
            "state":"forecast_available" if fit else "retained_after_error" if current else "historical_only",
            "through":str(max(counts)) if counts else None,"history":sorted([y,n] for y,n in counts.items()),"unknown_years":sorted(g["unknown"]),"issued":issued[-10:],
            **({"forecast":current} if current else {}),**({"metrics":fit,"trained_at":now.isoformat()} if fit else {"reason":"Insufficient contiguous full-month annual history"})}
    for key,value in old.items():
        if key not in locations:locations[key]={**value,"state":"retained_after_error","reason":"Region absent from latest report"}
    payload={"fetched_at":now.isoformat(),"source_hash":fingerprint,"target_year":target,"report":category,"publisher":"Colombia Ministerio de Defensa Nacional",
        "frequency":"annual","source_rows":source_rows,"locations":locations,"disclaimer":"Annual victim counts at department and municipality level; overlapping areas must not be summed. Missing months remain unknown. No hourly or exact-location data."}
    if len(json.dumps(payload,ensure_ascii=False,separators=(",",":")).encode())>1_500_000:
        raise ValueError("Colombia snapshot exceeds safe size")
    return payload
