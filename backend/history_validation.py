"""Reproducible offline assessment of verified history, separate from live issuance.

Retrospective snapshot, not a prospective accuracy result. No forecast writes,
person-level data, or spatial extrapolation. Archive files must pass SHA checks.
"""
from bisect import bisect_left
from collections import defaultdict
from datetime import date, timedelta
import csv
import gzip
import hashlib
import io
import json
from pathlib import Path
from statistics import mean, median

ROOT = Path(__file__).resolve().parents[1] / "data"
DAY = timedelta(days=1)

def digest(raw):
    return hashlib.sha256(raw).hexdigest()

def manifest(path):
    raw = path.read_bytes()
    return json.loads(raw), digest(raw)

def rows(root, shard):
    name = shard["file"]
    if Path(name).name != name or not name.endswith(".csv.gz"):
        raise ValueError("invalid archive member")
    raw = (root / name).read_bytes()
    if digest(raw) != shard["sha256"]:
        raise ValueError("archive checksum mismatch")
    table = list(csv.reader(io.StringIO(gzip.decompress(raw).decode("utf-8"))))
    if not table or len(table) - 1 != shard["rows"] or any(len(r) != len(table[0]) for r in table):
        raise ValueError("archive row count or width mismatch")
    return table[0], table[1:]

def chicago_history(root, src):
    history = {}
    for f in src["files"]:
        header, data = rows(root, f)
        if header != ["local_date", *map(str,range(24))]:
            raise ValueError("unexpected hourly header")
        year = f["file"][8:12]
        annual_total = 0
        for row in data:
            day = date.fromisoformat(row[0])
            if str(day.year)!=year or day in history:
                raise ValueError("duplicate or inconsistent local date")
            vals = tuple(int(v) if v else None for v in row[1:])
            if any(v is not None and v < 0 for v in vals):
                raise ValueError("negative counts")
            annual_total += sum(v for v in vals if v is not None)
            history[day] = vals
        if annual_total != src["years"][year]["reported_rows"]:
            raise ValueError("annual reconciliation failure")
    return history

def chicago_benchmark(history):
    # Every Monday, fixed 168-hour schedule, 21-day conservative embargo.
    # The snapshot has no historic publication vintages, so this is only a
    # retrospective comparison. Missing hours are excluded, not set to zero.
    groups = defaultdict(lambda: ([], [0]))
    for day, vals in sorted(history.items()):
        for hour, v in enumerate(vals):
            if v is not None:
                days, sums = groups[day.weekday(), hour]
                days.append(day.toordinal()); sums.append(sums[-1] + v)
    windows = {"baseline_180d":180, "1y":365, "3y":1095, "5y":1825, "10y":3650, "20y":7300}
    scores = {phase:{k:[] for k in windows} for phase in ("selection","holdout")}
    origins = {phase:0 for phase in scores}
    origin = date(2022,1,3)
    while origin + timedelta(days=6) <= date(2025,12,31):
        cutoff = origin - timedelta(days=21)
        phase = "selection" if origin.year < 2024 else "holdout"
        weekly = {k:[] for k in windows}
        for offset in range(7):
            day = origin + timedelta(days=offset)
            if day not in history: continue
            for hour, actual in enumerate(history[day]):
                if actual is None: continue
                days, sums = groups[day.weekday(),hour]
                end = bisect_left(days, cutoff.toordinal())
                estimates = {}
                for name, width in windows.items():
                    start = bisect_left(days,cutoff.toordinal()-width)
                    if end-start < 12:break
                    estimates[name]=(sums[end]-sums[start])/(end-start)
                if len(estimates)!=len(windows):continue
                for name,pred in estimates.items():weekly[name].append(abs(actual-pred))
        if all(weekly.values()):
            origins[phase]+=1
            for k in windows:scores[phase][k].extend(weekly[k])
        origin += timedelta(days=7)
    if not all(origins.values()):raise ValueError("insufficient independent comparison windows")
    selected=min(windows,key=lambda k: mean(scores["selection"][k]))
    summary={p:{k:round(mean(v),4) for k,v in vals.items()} for p,vals in scores.items()}
    return {"source":"Chicago citywide provider rows","frequency":"local wall-clock hourly counts",
            "selection_period":"2022–2023","holdout_period":"2024–2025","reporting_embargo_days":21,
            "target":"weekly fixed schedule, 168 hours per origin","origins":origins,
            "scored_hours":{p:len(s["baseline_180d"]) for p,s in scores.items()},
            "selected":selected,"baseline":"baseline_180d","mae":summary,
            "holdout_beats_baseline":mean(scores["holdout"][selected])<mean(scores["holdout"]["baseline_180d"]),
            "promotion":"not_promoted; retrospective only"}

def annual_series(root, src):
    seen=set()
    for f in src["files"]:
        header, data=rows(root,f)
        start=header.index("1990")
        if header[start:]!=list(map(str,range(1990,2026))):raise ValueError("invalid annual schema")
        for row in data:
            key=tuple(row[:start])
            if key in seen:raise ValueError("duplicate annual series")
            seen.add(key)
            values={int(y):float(v) for y,v in zip(header[start:],row[start:]) if v!=""}
            if any(not v>=0 or v==float("inf") for v in values.values()):raise ValueError("invalid annual value")
            yield key,values

def contiguous_tail(values):
    if not values:return []
    y=max(values);out=[]
    while y in values:
        out.append((y,values[y]));y-=1
    return list(reversed(out))

def annual_benchmark(series):
    # Same three-year horizon in selection and holdout. Per-series selection
    # from only the three development targets, with three final annual targets
    # never used for model choice. No comparisons of rates to counts.
    methods={"persistence":1,"mean3":3,"mean5":5}
    n=eligible=wins=ties=positive_baseline=0
    ratios=[];picked=defaultdict(int);countries=set();long_history=0
    for key,values in series:
        n+=1
        tail=contiguous_tail(values)
        if len(tail)<13:continue # 5 training + 2 horizon gap + 6 evaluations
        eligible+=1;countries.add(key[0])
        if len(tail)>=28:long_history+=1
        candidates=dict(methods)
        if len(tail)>=18:candidates["mean10"]=10
        if len(tail)>=28:candidates["mean20"]=20
        targets=range(len(tail)-6,len(tail))
        errors={m:[] for m in candidates}
        for i in targets:
            train=[v for _,v in tail[:i-2]]
            for m,width in candidates.items():
                errors[m].append(abs(tail[i][1]-mean(train[-width:])))
        chosen=min(candidates,key=lambda m:mean(errors[m][:3]))
        picked[chosen]+=1
        holdout=mean(errors[chosen][3:]);baseline=mean(errors["persistence"][3:])
        wins+=holdout<baseline;ties+=holdout==baseline
        if baseline>0:
            positive_baseline+=1;ratios.append(holdout/baseline)
    return {"series":n,"eligible_series":eligible,"country_count":len(countries),
            "insufficient_series":n-eligible,"long_history_eligible":long_history,
            "horizon_years":3,"development_targets":3,"holdout_targets":3,
            "selected":dict(picked),"holdout_wins":wins,"holdout_ties":ties,
            "median_relative_mae":round(median(ratios),4) if ratios else None,
            "nonzero_baseline_series":positive_baseline,"promotion":"not_promoted; retrospective only"}

def build(root=ROOT):
    root=Path(root)
    glob=root/"global-history";ind=root/"india/2012"
    m,gm=manifest(glob/"manifest.json");i,im=manifest(ind/"manifest.json")
    if m["unavailable"]:raise ValueError("incomplete global archive")
    chicago=chicago_benchmark(chicago_history(glob,m["sources"]["chicago-hourly"]))
    annual={}
    for name,src in sorted(m["sources"].items()):
        if name=="chicago-hourly":continue
        annual[name]={**annual_benchmark(annual_series(glob,src)),"unit":src["unit"]}
    # Single annual vintage cannot support a rolling evaluation; verify all
    # shards before exposing coverage, and do not manufacture forecasts.
    cells=0
    for shard in i["archive"]:
        header,data=rows(ind,shard);cells+=sum(len(r)-3 for r in data)
    if cells!=i["coverage"]["rows"]:raise ValueError("India archive coverage mismatch")
    return {"schema":1,"state":"retrospective_only","provenance":{"global_manifest_sha256":gm,"india_manifest_sha256":im},
            "chicago":chicago,"annual":annual,"india":{"status":"insufficient_history","years":[i["year"]],"observations":cells},
            "limitations":["No historical publication vintages; not prospective validation.","Annual rate and count series remain separate.","Single-year India observations cannot train a time-series model.","No street-level or individual forecasts.","No automatic model promotion or production writes."]}

def read_report(root=ROOT):
    root=Path(root)
    report=json.loads((root/"history-validation.json").read_text())
    for filename,key in (("global-history/manifest.json","global_manifest_sha256"),("india/2012/manifest.json","india_manifest_sha256")):
        if digest((root/filename).read_bytes())!=report["provenance"][key]:
            raise ValueError("archive report is out of date")
    if report["schema"]!=1 or report["state"]!="retrospective_only":
        raise ValueError("invalid validation report")
    return report

if __name__=="__main__":
    print(json.dumps(build(),indent=2,sort_keys=True,allow_nan=False))
