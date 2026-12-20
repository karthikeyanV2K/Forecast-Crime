"""Local browser smoke test using cached official aggregate results, never live writes.
Run from repo root with local-hourly-final.json and local-regional-colombia-homicide.json.
Start npm run preview on port 4173 before running. Requires Playwright/Chromium.
"""
import json
from pathlib import Path
import sys
import os
from urllib.parse import urlparse, parse_qs
from datetime import datetime, timezone
from playwright.sync_api import sync_playwright
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from backend.world_coverage import catalog
root = Path(__file__).resolve().parents[2]
def read(path):
    return json.loads((root/path).read_text())
hourly=read("local-hourly-final.json")
if (root/"local-hourly-extra.json").exists(): hourly.update(read("local-hourly-extra.json"))
for key in ("chicago","sanfrancisco"):
    if (root/f"local-hourly-new-{key}.json").exists():hourly[key]=read(f"local-hourly-new-{key}.json")
if (root/"local-hourly-austin.json").exists():hourly["austin"]=read("local-hourly-austin.json")
now=datetime.now(timezone.utc).isoformat()
responses={"global-hourly":{"fetched_at":now,"locations":hourly,"unsupported":{}},
           "regional-colombia-homicide":read("local-regional-colombia-homicide.json"),
           "d1-status":{"storage":"D1","state":"verified","cities":{"chicago":{"state":"saved_and_verified"},"sf":{"state":"saved_and_verified"}}},
           "coverage-audit":{"views":[],"disclaimer":"Local test: production audit not fetched."},
           "observed":{"fetched_at":now,"resolution":8,"window_days":30,"row_limit":1000,"min_cell_count":3,"sources":{}},
           "refresh-status":{"state":"idle"}}
for path in (root/"local-national").glob("national-*.json"): responses[path.stem]=json.loads(path.read_text())
def route(r):
    url=urlparse(r.request.url)
    if url.path=="/api/world-coverage":
        args=parse_qs(url.query)
        data=catalog(args.get("country",[None])[0],args.get("q",[""])[0],int(args.get("offset",[0])[0]),int(args.get("limit",[60])[0]))
    elif url.path.startswith("/api/hourly/"):
        key=url.path.split("/")[-1]; data=responses.get(key)
        if data is None: return r.fulfill(status=503,content_type="application/json",body='{"error":"Not supplied in local test"}')
    elif url.hostname!="127.0.0.1": return r.abort()
    else: return r.continue_()
    r.fulfill(status=200,content_type="application/json",body=json.dumps(data))
with sync_playwright() as w:
    b=w.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH"),args=["--no-sandbox"])
    for width,height in [(1440,900),(390,844),(320,700)]:
        page=b.new_page(viewport={"width":width,"height":height},is_mobile=width<600,has_touch=width<600)
        errors=[];page.on("pageerror",lambda e:errors.append(str(e)))
        page.route("**/*",route)
        page.goto("http://127.0.0.1:4173/")
        page.wait_for_function("document.querySelectorAll('.leaflet-overlay-pane path').length > 100")
        print("world map paths",page.locator(".leaflet-overlay-pane path").count(),flush=True)
        page.locator(".coverage-explorer select").first.select_option("CO")
        page.locator(".command-right section select").first.select_option("regional-colombia-homicide")
        page.locator(".command-right input[type=search]").first.fill("ANTIOQUIA")
        page.locator(".location-row").filter(has_text="ANTIOQUIA").first.click(timeout=30000)
        page.locator(".recharts-surface").first.wait_for()
        print("chart SVGS",page.locator(".recharts-surface").count(),"axes",page.locator(".recharts-cartesian-axis").count(),flush=True)
        assert page.locator(".recharts-cartesian-axis").count()>0
        page.locator(".coverage-explorer select").first.select_option("AQ")
        page.locator(".command-right input[type=search]").first.fill("")
        page.get_by_text("No loaded official forecasting series",exact=False).wait_for(timeout=10000)
        page.locator("#live-map > label select").last.select_option("forecast")
        page.locator("#live-map > label select").first.select_option("chicago")
        page.wait_for_timeout(800)
        assert page.locator('.leaflet-overlay-pane path[stroke="#5ae0ae"]').count()>0, "No eligible H3 forecast polygon rendered"
        if any("hourly_expected" in c for c in hourly["chicago"]["h3"]["cells"].values()):
            page.locator("#live-map > label select").last.select_option("12")
            page.wait_for_function('document.querySelectorAll(".leaflet-overlay-pane path[stroke=\\"#5ae0ae\\"]").length > 0')
        page.get_by_text("D1 receipt: verified",exact=True).wait_for()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"),f"overflow {width}"
        assert not errors,errors
        print(f"PASS {width}x{height}: map, regional chart axes, no-data state, H3 zoom, no JS errors or overflow",flush=True)
        page.close()
    b.close()
