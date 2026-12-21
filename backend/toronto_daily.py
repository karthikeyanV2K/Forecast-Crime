"""Toronto Police Service CSI offence/victim rows, citywide occurrence day.

Uses provider's local occurrence year/day-of-year, not UTC timestamp buckets.
No coordinates or offence identifiers are requested. Historical release lag
is conservatively assumed; missing recent days withhold new predictions.
"""
from datetime import date,timedelta
import json
from urllib.parse import urlencode
from urllib.request import Request,urlopen

HOST="services.arcgis.com"
LAYER="https://services.arcgis.com/S9th0jAJ7bqgIRjw/arcgis/rest/services/Major_Crime_Indicators_Open_Data/FeatureServer/0"
LAG=100
def query(params):
    with urlopen(Request(LAYER+"/query?"+urlencode({"f":"json",**params}),headers={"Accept":"application/json","User-Agent":"Forecast-Crime/1.0"}),timeout=25) as r:
        raw=r.read(300_001)
    if len(raw)>300_000: raise ValueError("Toronto response cap")
    data=json.loads(raw)
    if not isinstance(data,dict) or data.get("error") or data.get("exceededTransferLimit"):
        raise ValueError("Toronto query failed or truncated")
    return data

def integer(x):
    if isinstance(x,bool) or not str(x).isdigit(): raise ValueError("invalid Toronto count")
    return int(x)

def fetch_counts(start,end,request=query):
    if not 0<(end-start).days<=366: raise ValueError("Toronto window out of bounds")
    years=range(start.year,(end-timedelta(days=1)).year+1)
    where="OCC_YEAR IN ("+",".join(f"'{y}'" for y in years)+")"
    def control():
        return integer(request({"where":where,"returnCountOnly":"true"})["count"])
    expected=control()
    if not expected: raise ValueError("empty Toronto source")
    result=request({"where":where,"groupByFieldsForStatistics":"OCC_YEAR,OCC_DOY",
                    "outStatistics":json.dumps([{"statisticType":"count","onStatisticField":"OBJECTID","outStatisticFieldName":"n"}]),
                    "returnGeometry":"false"})
    if result.get("error") or result.get("exceededTransferLimit"): raise ValueError("Toronto truncated")
    rows=result["features"]
    if not isinstance(rows,list) or len(rows)>732: raise ValueError("invalid Toronto grouping")
    counts={}
    for row in rows:
        a=row["attributes"]; y=integer(a["OCC_YEAR"]); doy=integer(a["OCC_DOY"])
        day=date(y,1,1)+timedelta(days=doy-1)
        if y not in years or doy<1 or day.year!=y or day in counts: raise ValueError("invalid Toronto date")
        counts[day]=integer(a["n"])
    if sum(counts.values())!=expected or control()!=expected: raise ValueError("Toronto source changed or incomplete")
    return {d:n for d,n in counts.items() if start<=d<end}
