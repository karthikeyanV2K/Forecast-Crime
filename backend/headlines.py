"""Public RSS headlines grouped by edition. No story text or geocoding."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import json
from pathlib import Path
import re
from urllib.parse import urlparse
from urllib.request import urlopen
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1] / "data/hourly"
FEEDS = [
    ("World", "BBC", "https://feeds.bbci.co.uk/news/world/rss.xml"),
    ("World", "Al Jazeera", "https://www.aljazeera.com/xml/rss/all.xml"),
    ("World", "The Guardian", "https://www.theguardian.com/world/rss"),
    ("Africa", "Africanews", "https://www.africanews.com/feed/rss"),
    ("Africa", "The Guardian", "https://www.theguardian.com/world/africa/rss"),
    ("Asia", "CNA", "https://www.channelnewsasia.com/api/v1/rss-outbound-feed?_format=xml&category=6511"),
    ("Asia", "NDTV", "https://feeds.feedburner.com/ndtvnews-india-news"),
    ("Asia", "Times of India", "https://timesofindia.indiatimes.com/rssfeeds/-2128936835.cms"),
    ("Asia", "The Guardian", "https://www.theguardian.com/world/asia-pacific/rss"),
    ("Europe", "The Guardian", "https://www.theguardian.com/uk/ukcrime/rss"),
    ("North America", "The Guardian", "https://www.theguardian.com/us-news/us-crime/rss"),
    ("North America", "NBC News", "https://feeds.nbcnews.com/nbcnews/public/news"),
    ("Latin America", "MercoPress", "https://en.mercopress.com/rss"),
    ("Latin America", "The Guardian", "https://www.theguardian.com/world/americas/rss"),
    ("Oceania", "ABC Australia", "https://www.abc.net.au/news/feed/51120/rss.xml"),
    ("Oceania", "RNZ", "https://www.rnz.co.nz/rss/national.xml"),
]
TOPICS = {
    "Violence": r"murder|shooting|homicide|stabb|assault|kidnap|abduct|manslaughter|rape\b",
    "Property": r"burgl|theft|robb|shoplift|stolen|arson",
    "Fraud": r"fraud|scam|launder|cybercrime|embezzl",
    "Justice": r"arrest|jail|prison|convict|charged with|sentenced|traffick|indict|crimes?\b|criminal|pleads? guilty",
}
ADDRESS = re.compile(r"\b\d{1,6}\s+(?:[\w.'-]+\s+){1,4}(?:st|rd|ave|street|road|avenue|drive|lane|boulevard|blvd)\b", re.I)


def parse(xml, edition, publisher, now):
    for item in ElementTree.fromstring(xml).iter("item"):
        title = " ".join((item.findtext("title") or "").split())
        link = (item.findtext("link") or "").strip()
        topic = next((k for k, v in TOPICS.items() if re.search(r"\b(?:"+v+")", title, re.I)), None)
        if not topic or re.search(r"Grand Theft Auto|podcast|true crime series", title, re.I) or ADDRESS.search(title) or not link.startswith("https://") or not urlparse(link).hostname:
            continue
        raw = item.findtext("pubDate") or ""
        try:
            try:
                stamp = parsedate_to_datetime(raw)
            except ValueError:
                stamp = datetime.fromisoformat(raw)
            if not stamp.tzinfo or not now-timedelta(hours=72) <= stamp <= now:
                continue
        except (ValueError, TypeError, OverflowError):
            continue
        yield dict(title=title, url=link, edition=edition, publisher=publisher, topic=topic,
                   published=stamp.astimezone(timezone.utc).isoformat())


def refresh():
    now = datetime.now(timezone.utc)

    def read(feed):
        edition, publisher, url = feed
        try:
            with urlopen(url, timeout=10) as response:
                return list(parse(response.read(2500000), edition, publisher, now))
        except (OSError, ValueError, ElementTree.ParseError):
            return None

    articles = {}
    with ThreadPoolExecutor(6) as pool:
        batches = list(pool.map(read, FEEDS))
    for batch in batches:
        for item in batch or []:
            articles[item["url"]] = item
    if not articles:
        raise ValueError("No usable headlines")
    feed = dict(fetched_at=now.isoformat(), feeds_ok=sum(b is not None for b in batches),
                feeds_total=len(batches), items=sorted(articles.values(), key=lambda i:i["published"], reverse=True))
    ROOT.mkdir(parents=True, exist_ok=True)
    temp = ROOT / "headlines.tmp"
    temp.write_text(json.dumps(feed))
    temp.replace(ROOT / "headlines.json")
    print(feed["feeds_ok"], len(articles))


if __name__ == "__main__":
    refresh()
