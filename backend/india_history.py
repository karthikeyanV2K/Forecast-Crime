"""Reproducible NCRB 2012 aggregate table import, offline and independent of forecasts.

Native 2012 police jurisdictions, not modern civil boundaries. No incident-level
records, exact times, coordinates or inferred motives are produced.
"""
import argparse
import csv
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess

BASE = "https://www.ncrb.mha.gov.in/uploads/2022/July/11/custom/crime-in-india/"
SOURCES = {
    "district": "Table1.14.pdf", "city": "Table1.15.pdf",
    "motives": "Table-3.2.pdf",
}
STATES = """ANDHRA PRADESH|ARUNACHAL PRADESH|ASSAM|BIHAR|CHHATTISGARH|GOA|GUJARAT|HARYANA|HIMACHAL PRADESH|JAMMU & KASHMIR|JHARKHAND|KARNATAKA|KERALA|MADHYA PRADESH|MAHARASHTRA|MANIPUR|MEGHALAYA|MIZORAM|NAGALAND|ODISHA|PUNJAB|RAJASTHAN|SIKKIM|TAMIL NADU|TRIPURA|UTTAR PRADESH|UTTARAKHAND|WEST BENGAL|A&N ISLANDS|CHANDIGARH|D&N HAVELI|DAMAN & DIU|DELHI UT|LAKSHADWEEP|PUDUCHERRY""".split("|")
ALIASES = {"A & N ISLANDS":"A&N ISLANDS", "D & N HAVELI":"D&N HAVELI", "DELHI":"DELHI UT", "CHANDIGARH UT":"CHANDIGARH"}
WRAPS = {"UPPER DIBANG", "TRIVANDRUM", "AURANGABAD", "THIRUNELVELI", "GAUTAMBUDH", "THIRUVANANTHAPURA", "THIRUVANANTHAPUR"}
CATEGORIES = (
    "murder", "attempt_to_murder", "culpable_homicide", "rape_total",
    "rape_custodial", "rape_other", "kidnapping_total", "kidnapping_women_girls",
    "kidnapping_other", "dacoity", "preparation_for_dacoity", "robbery",
    "burglary", "theft_total", "auto_theft", "other_theft", "riots",
    "criminal_breach_of_trust", "cheating", "counterfeiting", "arson", "hurt",
    "dowry_death", "assault_on_women", "insult_to_modesty_of_women",
    "cruelty_by_husband_or_relatives", "importation_of_girls", "death_by_negligence",
    "other_ipc_crime", "total_cognizable_ipc",
)
# Native categories; never interpret a source-reported motive as verified causal inference.
MOTIVES = ("gain", "property_dispute", "personal_vendetta_or_enmity",
           "love_affairs_or_sexual_causes", "dowry", "lunacy_source_label",
           "witchcraft_source_label", "political_reasons", "terrorist_extremist_violence",
           "communalism", "casteism", "class_conflict", "other_motives", "total")
# Count only non-overlapping heads to reconcile the source's IPC total.
SUM_HEADS = [i for i in range(29) if i not in (4,5,7,8,14,15)]

def pages(text):
    return [p for p in text.split("\f") if p.strip()]

def body(page):
    lines = page.splitlines()
    return lines[next(i for i,l in enumerate(lines) if "(1)" in l and "(2)" in l)+1:]

def numbers(line, n):
    # The table aligns a block of integer (not rate or victim) values at the right.
    match = re.fullmatch(r"\s*(.*?)\s+" + r"\s+".join([r"(\d+)"]*n) + r"\s*", line)
    return (match[1].strip(), tuple(map(int, match.groups()[1:]))) if match else None

def parse_geography(text, level):
    pp = pages(text)
    if len(pp) % 3 or not pp:
        raise ValueError("expected three panels per page group")
    panels = []
    for idx in range(3):
        state = None
        result = {}
        totals = {}
        pending = ""
        for page in pp[idx::3]:
            for line in body(page):
                s = " ".join(line.split())
                if not s or s.isdigit() or s.startswith(("Note :", "Rural Data.")):
                    continue
                if s in STATES or s in ALIASES:
                    if pending: raise ValueError("unresolved wrapped district")
                    state = ALIASES.get(s, s)
                    continue
                if s in WRAPS:
                    if pending: raise ValueError("double wrapped name")
                    pending = s
                    continue
                row = numbers(line, 10)
                if not row:
                    raise ValueError(f"unparsed {level} panel {idx}: {s}")
                label, vals = row
                label = " ".join(label.split())
                if label.startswith("TOTAL"):
                    # The city total may be labelled differently; state totals are not cities.
                    key = "ALL" if "ALL" in label or "CITIES" in label else state
                    if not key or key in totals: raise ValueError(f"duplicate total {key}")
                    totals[key] = vals
                    continue
                if pending.startswith("THIRUVANANTHAPUR"): label = re.sub(r"^(\d+)(AM|M)$", r"\1 \2", label)
                m = re.fullmatch(r"(\d+)\s+(.+)", label)
                if not m or not state: raise ValueError(f"missing location {label}")
                name = "THIRUVANANTHAPURAM" if pending.startswith("THIRUVANANTHAPUR") and pending + m[2] == "THIRUVANANTHAPURAM" else " ".join(filter(None, (pending, m[2])))
                pending = ""
                key = (state, int(m[1]), name)
                if key in result: raise ValueError(f"duplicate row {key}")
                result[key] = vals
        if pending: raise ValueError("unresolved wrapped district")
        panels.append((result, totals))
    keys = panels[0][0].keys()
    if any(p[0].keys() != keys for p in panels[1:]):
        raise ValueError("panels disagree on location identities")
    records = {k: sum((p[0][k] for p in panels), ()) for k in keys}
    totals = panels[0][1].keys()
    if any(p[1].keys() != totals for p in panels[1:]):
        raise ValueError("panels disagree on totals")
    aggregates = {k: sum((p[1][k] for p in panels), ()) for k in totals}
    for k, v in records.items():
        if v[3] != v[4]+v[5] or v[6] != v[7]+v[8] or v[13] != v[14]+v[15] or sum(v[i] for i in SUM_HEADS) != v[-1]:
            raise ValueError(f"category reconciliation failed for {k}")
    for key, expected in aggregates.items():
        selected = [v for k,v in records.items() if key == "ALL" or k[0] == key]
        if tuple(map(sum,zip(*selected))) != expected:
            raise ValueError(f"reported aggregate differs from rows: {key}")
    return records, aggregates

def parse_motives(text):
    pp = pages(text)
    if len(pp) != 3: raise ValueError("expected three motive panels")
    joined = {}
    for page,n in zip(pp,(10,8,10)):
        seen = set()
        for line in body(page):
            s = " ".join(line.split())
            if not s or s.isdigit() or s.startswith(("TOTAL", "STATES:", "UNION TERRITORIES:")):
                continue
            row = numbers(line,n)
            if not row: raise ValueError(f"unparsed motive row: {s}")
            label, vals = row
            m = re.fullmatch(r"\d+\s+(.+)", " ".join(label.split()))
            if not m: raise ValueError(label)
            state = ALIASES.get(m[1],m[1])
            if state not in STATES or state in seen: raise ValueError(state)
            seen.add(state)
            joined[state] = joined.get(state, ()) + vals
        if seen != set(STATES): raise ValueError("incomplete motive geography")
    for state, v in joined.items():
        if sum(v[:-2:2]) != v[-2] or sum(v[1:-2:2]) != v[-1]:
            raise ValueError(f"motive totals disagree {state}")
    return joined

def load(files, output):
    """Import only known layout, reject data with inconsistent totals, write once."""
    data = {}
    manifest = {"source":"NCRB Crime in India 2012","year":2012,"period":"year",
                "precision":"source-era police jurisdictions","artifacts":{}}
    for kind, name in SOURCES.items():
        path = files / name
        raw = path.read_bytes()
        if not raw.startswith(b"%PDF"): raise ValueError(f"not PDF: {name}")
        txt = subprocess.run(["pdftotext","-layout",str(path),"-"], check=True, capture_output=True).stdout.decode()
        manifest["artifacts"][kind] = {"url":BASE+name,"sha256":hashlib.sha256(raw).hexdigest(),"bytes":len(raw)}
        data[kind] = parse_motives(txt) if kind=="motives" else parse_geography(txt, kind)
    rows = []
    def add(kind, level, state, area, category, count, context="not_reported"):
        rows.append((2012,"year",level,state,area,category,count,context,kind,manifest["artifacts"][kind]["sha256"]))
    for kind in ("district","city"):
        records, totals = data[kind]
        for (state,_,area), values in sorted(records.items()):
            for cat, v in zip(CATEGORIES,values):
                add(kind,"police_district" if kind=="district" else "city",state,area,cat,v)
        if kind=="district":
            for state,values in sorted(totals.items()):
                for cat,v in zip(CATEGORIES,values):
                    add(kind,"country" if state=="ALL" else "state_ut","" if state=="ALL" else state,"India" if state=="ALL" else state,cat,v)
    for state, values in sorted(data["motives"].items()):
        for idx,motive in enumerate(MOTIVES):
            for j,cat in enumerate(("murder","culpable_homicide")):
                add("motives","state_ut",state,state,cat,values[2*idx+j],motive)
    # Independent source check: reported statewide total for each offence.
    for state,vals in data["motives"].items():
        ag = data["district"][1][state]
        if (ag[0],ag[2]) != vals[-2:]: raise ValueError(f"motive vs district totals {state}")
    manifest["coverage"] = {"police_districts":len(data["district"][0]),"cities":len(data["city"][0]),
                            "states_uts":len(data["motives"]),"category_columns":len(CATEGORIES),
                            "motive_columns":len(MOTIVES),"rows":len(rows)}
    output.mkdir(parents=True,exist_ok=True)
    with (output/"india_2012.csv").open("w",newline="",encoding="utf-8") as f:
        w=csv.writer(f);w.writerow(("year","period","level","state_ut_2012","area_2012","native_category","reported_cases","reported_motive","source_table","source_sha256"));w.writerows(rows)
    # Compact, lossless archive: one row per reporting geography and category
    # vector. Keep table-specific schema and source hashes in the manifest.
    archive = []
    for kind in ("district","city","motives"):
        if kind == "motives":
            entries = [("state_ut",state,state,*v) for state,v in sorted(data[kind].items())]
            columns = [f"{cat}:{m}" for m in MOTIVES for cat in ("murder","culpable_homicide")]
        else:
            records, totals = data[kind]
            entries = [("police_district" if kind=="district" else "city",state,area,*v)
                       for (state,_,area),v in sorted(records.items())]
            if kind == "district":
                entries += [("country" if state=="ALL" else "state_ut","" if state=="ALL" else state,
                             "India" if state=="ALL" else state,*v) for state,v in sorted(totals.items())]
            columns = list(CATEGORIES)
        for start in range(0,len(entries),150):
            buffer=io.StringIO(newline="")
            writer=csv.writer(buffer,lineterminator="\n")
            writer.writerow(["level","state_ut_2012","area_2012",*columns])
            batch=entries[start:start+150]
            writer.writerows(batch)
            filename=f"{kind}-{start//150:02}.csv.gz"
            compressed=gzip.compress(buffer.getvalue().encode(),mtime=0)
            (output/filename).write_bytes(compressed)
            archive.append({"file":filename,"table":kind,"rows":len(batch),"sha256":hashlib.sha256(compressed).hexdigest()})
    manifest["archive"] = archive
    manifest["csv_sha256"] = hashlib.sha256((output/"india_2012.csv").read_bytes()).hexdigest()
    (output/"manifest.json").write_text(json.dumps(manifest,indent=2)+"\n")
    return manifest

if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdfs",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    print(json.dumps(load(args.pdfs,args.output),indent=2))
