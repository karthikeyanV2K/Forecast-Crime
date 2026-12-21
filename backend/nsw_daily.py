"""Bounded daily statewide crime counts from the NSW Bureau of Crime Statistics and Research.

The workbook explicitly reports state-level daily counts. No geography below
the state, time of day, or individual records are inferred. Source counts may
be revised and are not a census of actual crime.
"""
from datetime import date, timedelta
from io import BytesIO
import re
from urllib.request import Request, urlopen
from zipfile import ZipFile, BadZipFile

HOST = "csi.nsw.gov.au"
PAGE = "https://csi.nsw.gov.au/content/dcj/bocsar/bocsar-home/statistics-dashboards/open-datasets/daily-incident-data.html"
URL = "https://csi.nsw.gov.au/content/dam/dcj/bocsar/documents/open-datasets/NSW_criminal_incidents_daily.xlsx"
ATTRIBUTION = "Source: NSW Bureau of Crime Statistics and Research"
# A report can be several months old just before the next quarterly release.
LAG = 180
MAX_BYTES = 5_000_000
MAX_UNPACKED = 50_000_000
MAX_ROWS = 18_000
MAX_COLUMNS = 100
SERIES = {
    "au-nsw-retail-theft": ("Retail theft", "Steal from retail store"),
    "au-nsw-personal-theft": ("Personal theft", "Steal from person"),
    "au-nsw-vehicle-theft": ("Motor vehicle theft", "Motor vehicle theft"),
    "au-nsw-burglary": ("Residential break and enter", "Break and enter dwelling"),
    "au-nsw-nondomestic-assault": ("Non-domestic violence related assault", "Non-domestic violence related assault"),
    "au-nsw-domestic-assault": ("Domestic violence related assault", "Domestic violence related assault"),
    "au-nsw-fraud": ("Fraud", "Fraud"),
    "au-nsw-property-damage": ("Malicious damage to property", "Malicious damage to property"),
}
_MONTHS = {name: i for i, name in enumerate(("JAN","FEB","MAR","APR","MAY","JUN","JUL","AUG","SEP","OCT","NOV","DEC"), 1)}

def _date(value):
    if not isinstance(value,str) or not re.fullmatch(r"\d{2}[A-Z]{3}\d{4}",value):
        raise ValueError("invalid NSW date")
    try:
        return date(int(value[5:]), _MONTHS[value[2:5]], int(value[:2]))
    except KeyError:
        raise ValueError("invalid NSW date month") from None

def download():
    with urlopen(Request(URL, headers={"Accept":"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                      "User-Agent":"Forecast-Crime/1.0"}), timeout=35) as response:
        data = response.read(MAX_BYTES+1)
    if not data or len(data)>MAX_BYTES:
        raise ValueError("NSW workbook download cap")
    return data

def parse(data):
    if not data or len(data)>MAX_BYTES:
        raise ValueError("NSW workbook byte cap")
    try:
        with ZipFile(BytesIO(data)) as archive:
            entries = archive.infolist()
            if len(entries)>200 or sum(i.file_size for i in entries)>MAX_UNPACKED:
                raise ValueError("NSW workbook uncompressed size cap")
        from openpyxl import load_workbook
        workbook = load_workbook(BytesIO(data), read_only=True, data_only=True)
        try:
            return parse_rows(workbook["Offence daily"].values)
        finally:
            workbook.close()
    except (KeyError, BadZipFile, OSError, TypeError, ValueError) as error:
        raise ValueError("invalid NSW daily workbook") from error
    except Exception as error:
        # Third-party malformed XML/schema exceptions must fail closed as well.
        raise ValueError("invalid NSW daily workbook") from error

def parse_rows(rows):
    rows = iter(rows)
    title = next(rows, (None,))[0]
    match = re.fullmatch(r"NSW Recorded Crime Statistics (\d{2}[A-Z]{3}\d{4}) to (\d{2}[A-Z]{3}\d{4})", title or "")
    if match is None:
        raise ValueError("NSW workbook period heading missing")
    start, end = map(_date,match.groups())
    if start>end or (end-start).days+1>MAX_ROWS:
        raise ValueError("invalid NSW workbook period")
    next(rows,None); next(rows,None)
    header = tuple(next(rows,()))
    if not header or header[0]!="Date" or len(header)>MAX_COLUMNS:
        raise ValueError("NSW workbook header changed")
    indexes = {}
    for key,(_,column) in SERIES.items():
        if header.count(column)!=1:
            raise ValueError("NSW category column missing or duplicate")
        indexes[key]=header.index(column)
    counts = {key:{} for key in SERIES}
    expected = start
    for i,row in enumerate(rows):
        if expected>end:
            # Remaining rows contain explanatory notes; no further data allowed.
            if row and isinstance(row[0],str) and re.fullmatch(r"\d{2}[A-Z]{3}\d{4}",row[0]):
                raise ValueError("NSW workbook has rows outside declared range")
            if i>(end-start).days+30:
                raise ValueError("NSW workbook footer exceeded cap")
            continue
        if not row or _date(row[0])!=expected:
            raise ValueError("NSW daily records missing or out of order")
        for key,index in indexes.items():
            n=row[index] if index<len(row) else None
            # No inferred zeros for blanks, suppression markers, decimals, or booleans.
            if type(n) is not int or n<0:
                raise ValueError("invalid NSW daily count")
            counts[key][expected]=n
        expected+=timedelta(days=1)
    if expected!=end+timedelta(days=1):
        raise ValueError("NSW workbook incomplete")
    return counts

def fetch():
    return parse(download())

def select(counts,key,start,end):
    if not start<end or key not in counts:
        raise ValueError("invalid NSW bounds or category")
    return {d:n for d,n in counts[key].items() if start<=d<end}
