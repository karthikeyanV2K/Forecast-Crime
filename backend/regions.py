"""Monthly reporting areas from data.police.uk. Never persist individual records."""
from datetime import date, datetime, timezone
import json
from pathlib import Path
from statistics import mean, median
from time import sleep
from urllib.parse import urlencode
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1] / "data/hourly"
BASE = "https://data.police.uk/api/"
CENTRES = {
    "London": (51.507, -0.127), "Birmingham": (52.48, -1.90),
    "Cardiff": (51.48, -3.18), "Bristol": (51.455, -2.59),
    "Leeds": (53.798, -1.55), "Liverpool": (53.41, -2.98),
}


def months(end, size=6):
    last = end.year * 12 + end.month - 1
    return [f"{i // 12:04d}-{i % 12 + 1:02d}" for i in range(last-size+1, last+1)]


def count(lat, lng, month):
    params = urlencode(dict(lat=lat, lng=lng, date=month))
    with urlopen(BASE+"crimes-street/all-crime?"+params, timeout=20) as response:
        rows = json.load(response)
    if not rows or any(row["month"] != month for row in rows):
        raise ValueError("Missing monthly data")
    return len({row["id"] for row in rows if row["category"] != "anti-social-behaviour"})


def refresh():
    ROOT.mkdir(parents=True, exist_ok=True)
    path = ROOT / "regions.json"
    previous = json.loads(path.read_text()) if path.exists() else {}
    now = datetime.now(timezone.utc)
    target = months(now, 1)[0]
    with urlopen(BASE+"crime-last-updated", timeout=15) as response:
        end = date.fromisoformat(json.load(response)["date"])
    period = months(end)
    if period[-1] >= target or (now.date()-end).days > 125:
        raise ValueError("Police release outside monthly forecast window")
    history = previous.get("history", {})
    areas = {}
    withheld = []
    for name, (lat, lng) in CENTRES.items():
        values = history.setdefault(name, {})
        try:
            for month in period:
                if month not in values:
                    sleep(.45)
                    values[month] = count(lat, lng, month)
            baseline = median(values[m] for m in period)
            suspect = [m for m in period if values[m] < .2 * baseline]
            if suspect:
                for m in suspect:
                    del values[m]
                withheld.append(name)
                continue
            areas[name] = {"estimate": round(mean(values[m] for m in period), 1),
                           "latest": values[period[-1]]}
        except (OSError, KeyError, ValueError) as exc:
            withheld.append(name)
            print(name, str(exc))
    if not areas:
        raise ValueError("No complete areas")
    forecasts = previous.get("forecasts", {})
    forecasts.setdefault(target, {})
    for area, info in areas.items():
        forecasts[target].setdefault(area, dict(issued=now.isoformat(), **info))
    result = dict(withheld=withheld, target=target, through=period[-1], period=period, areas=areas,
                  forecasts=forecasts, history=history, fetched_at=now.isoformat())
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(result))
    temp.replace(path)
    print(areas)


if __name__ == "__main__":
    refresh()
