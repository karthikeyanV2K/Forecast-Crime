"""Offline GeoNames postal reference catalog, never an incident-location lookup.

GeoNames CC BY 4.0; partial codes and estimated coordinates are retained as
published. Do not use this catalog to assign an incident to a street or H3 cell.
"""
import argparse
from collections import Counter
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import zipfile

URL = "https://download.geonames.org/export/zip/allCountries.zip"
LICENSE = "https://creativecommons.org/licenses/by/4.0/"
MAX_TEXT = 500_000_000

def sha_file(path):
    h=hashlib.sha256()
    with open(path,"rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""): h.update(chunk)
    return h.hexdigest()

def build(archive, dest):
    archive,dest=Path(archive),Path(dest)
    dest.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(dir=dest.parent,suffix=".sqlite")
    os.close(fd)
    counts=Counter(); missing_place=0
    try:
        with sqlite3.connect(tmp) as db,zipfile.ZipFile(archive) as z:
            member=z.getinfo("allCountries.txt")
            if member.file_size>MAX_TEXT: raise ValueError("postal archive exceeds cap")
            db.execute("""CREATE TABLE postal(country TEXT,code TEXT,place TEXT,admin1 TEXT,admin2 TEXT,admin3 TEXT,
                  lat REAL,lon REAL,accuracy TEXT)""")
            batch=[]
            with z.open(member) as raw,io.TextIOWrapper(raw,encoding="utf-8",errors="strict") as f:
                for line in f:
                    a=line.rstrip("\r\n").split("\t")
                    if len(a)!=12 or not re.fullmatch("[A-Z]{2}",a[0]) or not a[1]:
                        raise ValueError("invalid postal record")
                    if not a[2]: missing_place+=1
                    lat,lon=None,None
                    if a[9] or a[10]:
                        if not a[9] or not a[10]: raise ValueError("incomplete coordinate")
                        lat,lon=float(a[9]),float(a[10])
                        if not math.isfinite(lat+lon) or not -90<=lat<=90 or not -180<=lon<=180:
                            raise ValueError("invalid coordinate")
                    batch.append((a[0],a[1],a[2],a[3],a[5],a[7],lat,lon,a[11]))
                    counts[a[0]]+=1
                    if len(batch)>=5000:
                        db.executemany("INSERT INTO postal VALUES(?,?,?,?,?,?,?,?,?)",batch);batch=[]
                db.executemany("INSERT INTO postal VALUES(?,?,?,?,?,?,?,?,?)",batch)
            if not counts:raise ValueError("empty archive")
            db.execute("CREATE INDEX postal_code ON postal(country,code)")
            db.execute("CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL)")
            summary={"source":URL,"license":LICENSE,"attribution":"GeoNames",
                     "sha256":sha_file(archive),"rows":sum(counts.values()),"missing_place_names":missing_place,"countries":dict(sorted(counts.items())),
                     "precision":"postal reference, potentially partial codes and estimated coordinates; not incident data"}
            db.execute("INSERT INTO metadata VALUES('summary',?)",(json.dumps(summary,sort_keys=True),))
        os.replace(tmp,dest)
        return summary
    finally:
        Path(tmp).unlink(missing_ok=True)

def lookup(dbpath,country,code,limit=50):
    if not re.fullmatch("[A-Z]{2}",country) or not isinstance(code,str) or not 1<=len(code)<=20 or not 1<=limit<=200:
        raise ValueError("invalid postal query")
    with sqlite3.connect(Path(dbpath).resolve().as_uri()+"?mode=ro",uri=True) as db:
        db.row_factory=sqlite3.Row
        rows=db.execute("SELECT * FROM postal WHERE country=? AND code=? ORDER BY place,admin1,admin2,admin3,lat,lon LIMIT ?",(country,code,limit+1)).fetchall()
    return {"kind":"postal_reference","incident_location":False,"truncated":len(rows)>limit,"rows":[dict(r) for r in rows[:limit]]}

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("archive",type=Path);p.add_argument("database",type=Path)
    a=p.parse_args();print(json.dumps(build(a.archive,a.database),indent=2))
