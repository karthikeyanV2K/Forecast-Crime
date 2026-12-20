"""Read-only geography inventory, not a crime-data or forecast inventory.

ISO 3166-1 and ISO 3166-2 are supplied by pycountry's pinned Debian iso-codes
copy. GeoNames cities15000 provides populated places / administrative seats
and reference coordinates. These data establish names and IDs, not incident
coverage, exact jurisdiction boundaries or individual incident locations.
"""
from collections import Counter, defaultdict
from functools import lru_cache
from threading import Lock
import math
import os
import unicodedata

import geonamescache
import pycountry

SCHEMA_VERSION = 1
MAX_CITY_PAGE = 200
MAX_QUERY_LENGTH = 100
MIN_CITY_POPULATION = 15000
ISO_URL = "https://www.iso.org/iso-3166-country-codes.html"
GEONAMES_URL = "https://www.geonames.org/"
GEONAMES_LICENSE = "https://creativecommons.org/licenses/by/4.0/"
SOURCE = {
    "standard": "ISO 3166-1 / ISO 3166-2",
    "package": "pycountry",
    "version": pycountry.__version__,
    "url": ISO_URL,
    "distribution": "Debian iso-codes",
    "gazetteer": {
        "name": "GeoNames cities15000",
        "package": "geonamescache",
        "version": geonamescache.__version__,
        "url": GEONAMES_URL,
        "license": GEONAMES_LICENSE,
        "attribution": "GeoNames — CC BY 4.0",
        "population_threshold": MIN_CITY_POPULATION,
    },
}
LIMITATIONS = [
    "Catalog presence is not evidence of crime observations, a working connector, or forecasting coverage.",
    "ISO country/territory and principal-subdivision codes include separately coded island territories and administrative islands; they do not enumerate every physical island, street, or locality.",
    "GeoNames cities15000 lists populated places of over 15,000 people and administrative seats included by the source. This is not an exhaustive list of settlements.",
    "Gazetteer coordinates denote geographic reference locations of places, not incident locations, geographic centroids of boundaries, or forecast targets.",
    "GeoNames admin1 codes are source-specific. ISO subdivisions are linked only where an explicit code crosswalk is known; no guessed administrative mapping.",
    "Forecasts and provider records retain their own geographic scope and counting units. A reported series associated with one country code may cover a smaller provider jurisdiction; no nationwide coverage is implied.",
]
# Explicit associations to currently registered portal connectors, keyed by
# stable GeoNames ID, never case-insensitive city name guesses.
CONNECTORS = {
    "4887398": ("chicago", "US-IL"),
    "5391959": ("sanfrancisco", "US-CA"),
    "4684888": ("dallas", "US-TX"),
    "4930956": ("boston", "US-MA"),
    "5128581": ("newyork", "US-NY"),
    "5809844": ("seattle", "US-WA"),
}
# Unsupported city candidates may still have a verified administrative mapping.
EXPLICIT_PARENTS = {"6167865": "CA-ON"}
EXPLICIT_PARENTS.update({place_id: parent for place_id,(_,parent) in CONNECTORS.items()})
# A non-ISO gazetteer region is offered separately without pretending ISO
# assigned the code (XK is a user-assigned code, used by GeoNames).
SUPPLEMENTAL_REGIONS = {"XK": "Kosovo"}

_INDEX_LOCK = Lock()


def _fold(value):
    return "".join(c for c in unicodedata.normalize("NFKD", value.casefold()) if not unicodedata.combining(c))


@lru_cache(maxsize=1)
def _iso_index():
    countries = {item.alpha_2: item.name for item in pycountry.countries}
    subdivisions = defaultdict(list)
    by_code = {}
    for item in pycountry.subdivisions:
        rec = (item.code, item.name, item.type, item.parent_code)
        subdivisions[item.country_code].append(rec)
        by_code[item.code] = rec
    # Deterministic order ignores case and accent but preserves displayed names.
    return (
        countries,
        {k: tuple(sorted(v,key=lambda x: (_fold(x[1]),x[0]))) for k,v in subdivisions.items()},
        by_code,
    )


@lru_cache(maxsize=1)
def _gazetteer_index():
    """Transform source to compact tuples once; discard alternate-name lists."""
    countries,_,_ = _iso_index()
    rows = defaultdict(list)
    # geonamescache.get_cities() uses local package files, not network.
    raw = geonamescache.GeonamesCache(min_city_population=MIN_CITY_POPULATION).get_cities()
    for place_id,item in raw.items():
        code = item["countrycode"]
        if code not in countries and code not in SUPPLEMENTAL_REGIONS:
            continue
        lat,lon = float(item["latitude"]),float(item["longitude"])
        if not math.isfinite(lat) or not math.isfinite(lon) or not -90<=lat<=90 or not -180<=lon<=180:
            continue
        name = str(item["name"])
        rows[code].append((str(place_id),name,_fold(name),str(item["admin1code"]),lat,lon))
    del raw
    return {code: tuple(sorted(items,key=lambda x: (x[2],x[0]))) for code,items in rows.items()}


def _city_index():
    # lru_cache alone can run concurrent cold calls; avoid multiple large
    # source JSON parses on a small Render instance.
    with _INDEX_LOCK:
        return _gazetteer_index()


def _connector_ids(place_id):
    if place_id not in CONNECTORS:
        return []
    key = CONNECTORS[place_id][0]
    return ["global:"+key, "global-hourly:"+key]


def _country_row(code,name,children,city_count,region_kind="country_or_territory"):
    return {
        "id": code,"code": code,"name": name,"country_code":code,
        "level":"country_or_territory","kind":region_kind,
        "coverage_state":"catalog_only","connector_ids":[],
        "subdivision_count":len(children),"city_count":city_count,
        "child_connector_count":sum(parent.startswith(code+"-") for _,parent in CONNECTORS.values()),
    }


def _subdivision_row(code,name,kind,parent,country):
    return {
        "id":code,"code":code,"name":name,"country_code":country,
        "level":"subdivision","kind":kind,"parent_code":parent or country,
        "coverage_state":"catalog_only","connector_ids":[],
        "child_connector_count":sum(p==code for _,p in CONNECTORS.values()),
    }


def _city_row(country,item,by_subdivision):
    place_id,name,_,admin1,lat,lon=item
    parent=EXPLICIT_PARENTS.get(place_id)
    # United States GeoNames admin1 values are postal state codes; verify each
    # exists in this pinned ISO dataset. Other FIPS/numeric systems are never
    # mistaken for ISO subdivision suffixes.
    if not parent and country=="US" and "US-"+admin1 in by_subdivision:
        parent="US-"+admin1
    if parent not in by_subdivision:
        parent=None
    connectors=_connector_ids(place_id)
    return {
        "id":"geonames:"+place_id,"code":place_id,"name":name,
        "country_code":country,"level":"city","kind":"populated_place",
        "parent_code":parent,"geo_admin1_code":admin1,
        "latitude":lat,"longitude":lon,"coordinate_kind":"gazetteer_place_reference",
        "source_url":f"https://www.geonames.org/{place_id}/",
        "coverage_state":"connector_configured" if connectors else "catalog_only",
        "connector_ids":connectors,
    }


def catalog(country=None,q="",offset=0,limit=100):
    """Bounded public catalog response. No DB writes, network, or forecasting."""
    countries,subdivisions,by_subdivision=_iso_index()
    if country is not None:
        if not isinstance(country,str):
            raise ValueError("country must be an ISO alpha-2 code or a listed supplemental region")
        country=country.strip().upper()
        if country not in countries and country not in SUPPLEMENTAL_REGIONS:
            raise ValueError("unknown country/territory code")
    if not isinstance(q,str) or len(q)>MAX_QUERY_LENGTH:
        raise ValueError("invalid city query")
    if isinstance(offset,bool) or not isinstance(offset,int) or offset<0:
        raise ValueError("invalid city page offset")
    if isinstance(limit,bool) or not isinstance(limit,int) or not 1<=limit<=MAX_CITY_PAGE:
        raise ValueError("city page limit must be from 1 to 200")
    query=_fold(q.strip())
    if country is None and (query or offset):
        raise ValueError("select a country before searching or paging cities")
    index=_city_index()
    selected=index.get(country,()) if country else ()
    matches=[x for x in selected if query in x[2]]
    page=matches[offset:offset+limit]
    detail=None
    detail_dir=os.environ.get("GEONAMES_DETAIL_DIR")
    if country and detail_dir:
        try:
            from .geography_detail import read
        except ImportError:
            from geography_detail import read
        detail=read(country,q,offset,limit,detail_dir)
    if detail:
        city_rows=[]
        for ident,name,admin1,lat,lon,kind,feature in detail["rows"]:
            row=_city_row(country,(str(ident),name,_fold(name),admin1,lat,lon),by_subdivision)
            row.update(kind=kind,level="island" if kind=="island" else "populated_place",feature_code=feature)
            city_rows.append(row)
        total=detail["total"]
    else:
        city_rows=[_city_row(country,item,by_subdivision) for item in page]
        total=len(matches)
    summary=[
        _country_row(code,name,subdivisions.get(code,()),len(index.get(code,())))
        for code,name in sorted(countries.items(),key=lambda x: (_fold(x[1]),x[0]))
    ]
    extra=[
        _country_row(code,name,(),len(index.get(code,())),"non_iso_gazetteer_region")
        for code,name in sorted(SUPPLEMENTAL_REGIONS.items())
    ]
    return {
        "schema_version":SCHEMA_VERSION,"source":SOURCE,
        "country_count":len(countries),"subdivision_count":len(by_subdivision),
        "city_count":sum(len(v) for v in index.values()),
        "countries":summary,"supplemental_regions":extra,"selected_country":country,
        "subdivisions":[_subdivision_row(code,name,kind,parent,country)
                        for code,name,kind,parent in subdivisions.get(country,())],
        "cities":city_rows,
        "country_detail_scope":"geonames_country_extract" if detail else "cities15000",
        "country_detail_count":detail["inventory"] if detail else None,
        "city_page":{"total":total,"offset":offset,"limit":limit,
                     "next_offset":offset+limit if offset+limit<total else None},
        "limitations":LIMITATIONS,
    }


def coverage_report(snapshots,country=None,q="",offset=0,limit=100):
    """Optional evidence summary from caller-supplied, already-read snapshots.

    National observations stay attached to provider-coded series only. Child
    evidence and forecast state are never promoted to an enclosing subdivision
    or country. The route can serve catalog() without reading any snapshots.
    """
    result=catalog(country,q,offset,limit)
    if not isinstance(snapshots,dict):
        raise ValueError("snapshot mapping required")
    annual=defaultdict(Counter)
    for view,data in snapshots.items():
        if not view.startswith("national-") or not isinstance(data,dict):
            continue
        for loc in data.get("locations",{}).values():
            code=loc.get("country_code")
            if code not in _iso_index()[0]:
                continue
            annual[code][str(loc.get("state","unknown"))]+=1
    for row in result["countries"]:
        counts=annual.get(row["code"],{})
        row["associated_provider_series"]={"total":sum(counts.values()),"states":dict(counts),
                                           "scope":"provider records sharing country code; not necessarily entire territory"}
    for row in result["cities"]:
        reports=[]
        for connector_id in row["connector_ids"]:
            view,key=connector_id.split(":",1)
            data=snapshots.get(view,{})
            loc=data.get("locations",{}).get(key) if isinstance(data,dict) else None
            if isinstance(loc,dict):
                reports.append({"connector_id":connector_id,"state":loc.get("state","unknown"),
                                "through":loc.get("through"),"has_forecast":bool(loc.get("forecast")),
                                "h3_state":loc.get("h3",{}).get("state") if isinstance(loc.get("h3"),dict) else None})
        row["provider_evidence"]=reports
    return result
