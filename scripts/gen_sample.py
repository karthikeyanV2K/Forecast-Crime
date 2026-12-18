import os, random, csv
import numpy as np
from datetime import datetime, timedelta

random.seed(42)
out = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "incidents.csv")
os.makedirs(os.path.dirname(out), exist_ok=True)

areas = [
    ("Downtown", 41.8781, -87.6298),
    ("North Side", 41.95, -87.65),
    ("South Side", 41.75, -87.62),
    ("West Side", 41.88, -87.72),
    ("Airport", 41.9742, -87.9073),
]
types = ["theft", "assault", "vandalism", "robbery", "burglary",
         "fraud", "drug offense", "weapon violation", "protest", "strike",
         "riot", "arson", "sexual assault", "homicide", "kidnapping"]

rows = []
start = datetime(2024, 1, 1)
for d in range(365):
    dt = start + timedelta(days=d)
    wboost = 1.6 if dt.weekday() >= 5 else 1.0
    for area, lat, lon in areas:
        base = random.choice([2, 3, 5, 8])
        n = int(np.random.poisson(base * wboost * random.uniform(0.7, 1.3)))
        for _ in range(n):
            hour = random.choice([0,1,2,22,23,12,13,18,19,20,9,10,15])
            t = dt.replace(hour=hour, minute=random.randint(0,59))
            itype = random.choice(types)
            sev = random.randint(1, 5)
            deaths = 1 if (itype == "homicide" and random.random() < 0.3) else 0
            injured = random.randint(0, 3) if itype in ("assault","robbery","riot","protest") else 0
            rows.append({
                "id": "",
                "datetime": t.strftime("%Y-%m-%d %H:%M:%S"),
                "lat": round(lat + random.uniform(-0.02, 0.02), 5),
                "lon": round(lon + random.uniform(-0.02, 0.02), 5),
                "area": area,
                "incident_type": itype,
                "severity": sev,
                "deaths": deaths,
                "injured": injured,
                "source": "sample",
            })

# write with extra columns
fieldnames = ["id","datetime","lat","lon","area","incident_type","severity","deaths","injured","source"]
with open(out, "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=fieldnames)
    w.writeheader()
    for r in rows:
        w.writerow(r)
print("wrote", len(rows), "rows to", out)
