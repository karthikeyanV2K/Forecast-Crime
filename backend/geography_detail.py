"""Optional country-level GeoNames gazetteer index (not a forecast source).
Build offline from an official country ZIP, then query a read-only local index.
No public request downloads archives or mutates data.
"""
import argparse
from pathlib import Path
import sqlite3
import zipfile
import io
import os
import re
import math
from datetime import date
from tempfile import NamedTemporaryFile
import unicodedata

ISLANDS={"ISL","ISLS","ISLET","ISLF","ISLM","ISLT"}
MAX_UNCOMPRESSED=2_000_000_000

def fold(s):
    return "".join(c for c in unicodedata.normalize("NFKD",s.casefold()) if not unicodedata.combining(c))

def build(country,archive,directory):
    if not re.fullmatch("[A-Z]{2}",country):raise ValueError("invalid country code")
    directory=Path(directory);directory.mkdir(parents=True,exist_ok=True)
    dest=directory/(country+".sqlite")
    with NamedTemporaryFile(dir=directory,suffix=".tmp",delete=False) as f: temp=Path(f.name)
    n=0
    try:
        with sqlite3.connect(temp) as db, zipfile.ZipFile(archive) as z:
            member=z.getinfo(country+".txt")
            if member.file_size>MAX_UNCOMPRESSED:raise ValueError("country file exceeds import limit")
            db.execute("CREATE TABLE places(id INTEGER PRIMARY KEY,name TEXT NOT NULL,folded TEXT NOT NULL,admin1 TEXT NOT NULL,lat REAL NOT NULL,lon REAL NOT NULL,kind TEXT NOT NULL,feature TEXT NOT NULL,modified TEXT NOT NULL)")
            with z.open(member) as raw,io.TextIOWrapper(raw,encoding="utf-8",errors="strict") as rows:
                batch=[]
                for line in rows:
                    a=line.rstrip("\r\n").split("\t")
                    if len(a)!=19:raise ValueError("malformed GeoNames row")
                    if a[8]!=country:continue
                    kind="populated_place" if a[6]=="P" else "island" if a[6]=="T" and a[7] in ISLANDS else None
                    if not kind:continue
                    ident=int(a[0]);lat,lon=float(a[4]),float(a[5]);date.fromisoformat(a[18])
                    if ident<=0 or not a[1] or not math.isfinite(lat+lon) or not -90<=lat<=90 or not -180<=lon<=180:
                        raise ValueError("invalid place")
                    batch.append((ident,a[1],fold(a[1]+" "+a[2]),a[10],lat,lon,kind,a[7],a[18]))
                    if len(batch)>=1000:
                        db.executemany("INSERT INTO places VALUES(?,?,?,?,?,?,?,?,?)",batch);n+=len(batch);batch=[]
                db.executemany("INSERT INTO places VALUES(?,?,?,?,?,?,?,?,?)",batch);n+=len(batch)
            if not n:raise ValueError("no eligible places")
            db.execute("CREATE INDEX place_name ON places(folded,id)")
            db.execute("CREATE TABLE metadata(country TEXT PRIMARY KEY, records INTEGER NOT NULL)")
            db.execute("INSERT INTO metadata VALUES(?,?)",(country,n))
        os.replace(temp,dest)
    finally:
        temp.unlink(missing_ok=True)
    return n

def read(country,q,offset,limit,directory):
    if not re.fullmatch("[A-Z]{2}",country) or not 0<=offset<=100000 or not 1<=limit<=200 or len(q)>100:
        raise ValueError("invalid geography query")
    path=Path(directory)/f"{country}.sqlite"
    if not path.is_file():return None
    pattern="%"+fold(q).replace("\\","\\\\").replace("%","\\%").replace("_","\\_")+"%"
    with sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True) as db:
        meta=db.execute("SELECT country,records FROM metadata").fetchone()
        if not meta or meta[0]!=country:raise ValueError("country index mismatch")
        total=db.execute("SELECT count(*) FROM places WHERE folded LIKE ? ESCAPE '\\'",(pattern,)).fetchone()[0]
        rows=db.execute("SELECT id,name,admin1,lat,lon,kind,feature FROM places WHERE folded LIKE ? ESCAPE '\\' ORDER BY folded,id LIMIT ? OFFSET ?",(pattern,limit,offset)).fetchall()
    return {"total":total,"inventory":meta[1],"rows":rows}

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("country");p.add_argument("archive",type=Path);p.add_argument("directory",type=Path)
    a=p.parse_args();print(build(a.country,a.archive,a.directory))
