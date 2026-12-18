"""GDACS disaster alert connector (RSS)."""
import os, sys, feedparser, requests
from datetime import datetime
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from ingest.base import Connector, make_incident


class GdacsConnector(Connector):
    name = "gdacs"

    def fetch(self, limit=200, **kwargs):
        url = "https://www.gdacs.org/xml/rss.xml"
        d = feedparser.parse(url)
        return list(d.entries)[:limit]

    def normalize(self, raw):
        e = raw
        title = getattr(e, "title", "")
        lat = getattr(e, "geo_lat", None) or getattr(e, "gdacs_latitude", None) or getattr(e, "lat", None)
        lon = getattr(e, "geo_long", None) or getattr(e, "gdacs_longitude", None) or getattr(e, "lon", None)
        where = getattr(e, "where", None)
        if (lat in (None, "") or lon in (None, "")) and isinstance(where, dict):
            coords = where.get("coordinates")
            if isinstance(coords, (tuple, list)) and len(coords) >= 2:
                lon, lat = coords[0], coords[1]
        try:
            lat = float(lat) if lat not in (None, "") else None
        except Exception:
            lat = None
        try:
            lon = float(lon) if lon not in (None, "") else None
        except Exception:
            lon = None
        published = getattr(e, "published_parsed", None) or getattr(e, "updated_parsed", None)
        dt = None
        if published:
            try:
                dt = datetime(*published[:6]).strftime("%Y-%m-%d %H:%M:%S")
            except Exception:
                dt = None
        if not dt:
            dt = getattr(e, "published", None)
        country = getattr(e, "gdacs_country", None)
        eventtype = getattr(e, "gdacs_eventtype", None) or "disaster"
        inc = make_incident(
            source="gdacs",
            source_id=getattr(e, "id", None) or getattr(e, "gdacs_eventid", None) or getattr(e, "link", None),
            event_type="crime",
            datetime=dt,
            lat=lat, lon=lon,
            area=country or title,
            country=country,
            incident_type=f"disaster: {eventtype}",
            raw={"title": title, "link": getattr(e, "link", ""), "published": getattr(e, "published", "")},
            text=title,
        )
        return inc
