"""Daily-dated *victim counts* from the Colombian Ministry of Defense.

Monthly release; no live incidents, timestamps, or H3 coordinates. Query
provider-side sums, independently reconcile row and victim totals twice.
"""
from datetime import date
import json
from urllib.parse import urlencode
from urllib.request import Request, urlopen

DATASET = "4rxi-8m8d"
INJURY_DATASET = "jr6v-i33g"
HOST = "www.datos.gov.co"
LAG = 75  # conservative assumed lag, not a measured reporting vintage
MUNICIPALITIES = {
    "co-bogota-theft": ("Bogotá", "11001"),
    "co-medellin-theft": ("Medellín", "05001"),
    "co-cali-theft": ("Cali", "76001"),
    "co-barranquilla-theft": ("Barranquilla", "08001"),
    "co-cartagena-theft": ("Cartagena", "13001"),
    "co-bucaramanga-theft": ("Bucaramanga", "68001"),
    "co-ibague-theft": ("Ibagué", "73001"),
    "co-pereira-theft": ("Pereira", "66001"),
    "co-cucuta-theft": ("Cúcuta", "54001"),
    "co-santa-marta-theft": ("Santa Marta", "47001"),
    "co-bogota-injury": ("Bogotá", "11001"),
    "co-medellin-injury": ("Medellín", "05001"),
    "co-cali-injury": ("Cali", "76001"),
    "co-barranquilla-injury": ("Barranquilla", "08001"),
    "co-cartagena-injury": ("Cartagena", "13001"),
}
LIMIT = 501

def dataset_for(key):
    if key not in MUNICIPALITIES: raise KeyError(key)
    return INJURY_DATASET if key.endswith("-injury") else DATASET

def category_for(key):
    return "Personal injury" if dataset_for(key)==INJURY_DATASET else "Personal theft"

def query(params, dataset=DATASET):
    url = f"https://{HOST}/resource/{dataset}.json?" + urlencode(params)
    with urlopen(Request(url, headers={"Accept":"application/json","User-Agent":"Forecast-Crime/1.0"}),timeout=25) as response:
        raw = response.read(300_001)
    if len(raw) > 300_000:
        raise ValueError("Colombia daily response cap")
    rows = json.loads(raw)
    if not isinstance(rows, list):
        raise ValueError("Colombia daily response invalid")
    return rows

def integer(value):
    # Reject fractions, nulls, booleans rather than round or silently coerce.
    if isinstance(value, bool) or not str(value).isdigit():
        raise ValueError("invalid Colombia count")
    return int(value)

def fetch_counts(key, start, end, request=None):
    _, code = MUNICIPALITIES[key]
    if request is None: request=lambda params: query(params,dataset_for(key))
    if not 0 < (end-start).days < LIMIT:
        raise ValueError("daily window out of bounds")
    where = f"cod_muni='{code}' AND fecha_hecho >= '{start}' AND fecha_hecho < '{end}'"
    def control():
        rows = request({"$select":"count(*) AS rows,sum(cantidad) AS n,count(cantidad) AS known",
                        "$where":where})
        if len(rows)!=1:
            raise ValueError("invalid Colombia control")
        row=rows[0]
        nrows, n, known = integer(row["rows"]),integer(row["n"]),integer(row["known"])
        if not nrows or known!=nrows:
            raise ValueError("empty or null Colombia counts")
        return nrows,n
    totals=control()
    grouped=request({"$select":"date_trunc_ymd(fecha_hecho) AS day,sum(cantidad) AS n,count(*) AS rows",
                     "$where":where,"$group":"day","$order":"day","$limit":LIMIT})
    if len(grouped)>=LIMIT:
        raise ValueError("truncated Colombia daily response")
    counts={}; row_count=0
    for row in grouped:
        day=date.fromisoformat(row["day"][:10])
        if not start<=day<end or day in counts:
            raise ValueError("invalid/duplicate Colombia day")
        counts[day]=integer(row["n"])
        nrows=integer(row["rows"])
        if not nrows:
            raise ValueError("empty grouped period")
        row_count+=nrows
    if (row_count,sum(counts.values()))!=totals or control()!=totals:
        raise ValueError("Colombia daily control mismatch or revision during query")
    # Missing dates remain absent. Do not invent zero-count days.
    return counts
