import feedparser, requests, urllib.parse, re
from datetime import datetime, timedelta

RSS_FEEDS = [
    "https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en",
]

def fetch_news(query, limit=8):
    articles = []
    q = urllib.parse.quote(query)
    for tmpl in RSS_FEEDS:
        url = tmpl.format(q=q)
        try:
            d = feedparser.parse(url)
            for e in d.entries[:limit]:
                articles.append({
                    "title": getattr(e, "title", ""),
                    "link": getattr(e, "link", ""),
                    "published": getattr(e, "published", ""),
                    "source": getattr(e, "source", {}).get("title", "") if hasattr(e,"source") else "",
                })
        except Exception:
            continue
    return articles

def verify_predictions(predictions, city="", incident_type="", max_areas=10):
    # predictions: list of dicts with area,date,predicted_count
    # Check only the highest predicted areas (avoids hundreds of news requests).
    best = {}
    for p in predictions:
        if p.get("predicted_count", 0) <= 0:
            continue
        area = p.get("area")
        if not area:
            continue
        best[area] = max(best.get(area, 0), p["predicted_count"])
    areas = sorted(best, key=lambda a: -best[a])
    if city:
        city_l = city.lower()
        matched = [a for a in areas if city_l in a.lower()]
        if matched:
            areas = matched
    results = {}
    for area in areas[:max_areas]:
        clean_area = re.sub(r"^On or near\s+", "", str(area), flags=re.I)
        extra_city = city if city and city.lower() not in clean_area.lower() else ""
        q = " ".join(x for x in ["crime", incident_type, clean_area, extra_city] if x).strip()
        arts = fetch_news(q)
        results[area] = {
            "area": area,
            "query": q,
            "article_count": len(arts),
            "articles": arts[:5],
            # Article search is contextual only: it cannot establish an
            # observed count or confirm that a forecast was correct.
            "related_articles_found": bool(arts),
            "verified": False,
        }
    return results
