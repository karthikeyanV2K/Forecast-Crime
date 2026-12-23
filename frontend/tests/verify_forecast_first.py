"""Responsive smoke test against captured read-only production API JSON.
FORECAST_FIXTURES must point to a directory of <view>.json files.
Serve frontend/dist on port 4174 before running. No production writes.
"""
import json, os
from pathlib import Path
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright
from datetime import datetime, timezone

fixtures=Path(os.environ["FORECAST_FIXTURES"])
data={p.stem:json.loads(p.read_text()) for p in fixtures.glob("*.json")}
# Test the hour after the captured issuance deterministically.
stamp=datetime.fromisoformat(data["global-hourly"]["fetched_at"].replace("Z","+00:00"))
from datetime import timedelta
clock=stamp+timedelta(hours=2)
def route(r):
    path=urlparse(r.request.url).path
    if path.startswith("/api/hourly/"):
        value=data.get(path.split("/")[-1])
        return r.fulfill(status=200 if value is not None else 503, json=value if value is not None else {"error":"not captured"})
    if path=="/api/world-coverage":
        return r.fulfill(status=200,json={"countries":[],"places":[],"total":0})
    if urlparse(r.request.url).hostname!="127.0.0.1":return r.abort()
    return r.continue_()

sizes=[(320,568),(360,800),(375,667),(390,844),(414,896),(430,932),(768,1024),(820,1180),(1024,768),(1280,800),(1440,900),(1920,1080),(2560,1440),(844,390)]
with sync_playwright() as pw:
    b=pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH","/usr/bin/chromium"),args=["--no-sandbox"])
    for width,height in sizes:
        page=b.new_page(viewport={"width":width,"height":height},is_mobile=False,has_touch=width<600)
        errors=[]; writes=[]
        page.on("pageerror",lambda e:errors.append(str(e)))
        page.on("request",lambda r: writes.append(r.url) if r.method not in ("GET","HEAD","OPTIONS") else None)
        page.route("**/*",route)
        page.clock.set_fixed_time(clock)
        page.goto("http://127.0.0.1:4174/")
        page.locator(".next-hour").first.wait_for()
        page.get_by_role("combobox",name="Forecast city").select_option("schedule:chicago")
        assert page.locator(".next-number").inner_text()!="—"
        assert page.locator("#next-forecast").bounding_box()["y"]<height
        assert page.locator("#system-diagnostics").get_attribute("open") is None
        for horizon in (1,3,6,12,24):
            button=page.get_by_role("button",name=f"{horizon}h",exact=True)
            button.evaluate("(el)=>el.scrollIntoView({block: 'center',behavior: 'instant'})")
            button.click(timeout=5000)
            assert page.locator(".next-hour").count()==horizon
        page.get_by_role("combobox",name="Forecast city").select_option("schedule:boston")
        assert page.locator(".next-number").inner_text()=="—"
        page.get_by_role("combobox",name="Forecast city").select_option("schedule:chicago")
        assert page.locator(".next-number").inner_text()!="—"
        page.get_by_role("button",name="6h",exact=True).evaluate("(el)=>el.scrollIntoView({block: 'center',behavior: 'instant'})")
        page.get_by_role("button",name="6h",exact=True).click(timeout=5000)
        page.evaluate("window.scrollTo(0,0)")
        if not page.evaluate("document.documentElement.scrollWidth <= innerWidth"):
            print(page.evaluate("""()=>({width:innerWidth,scroll:document.documentElement.scrollWidth, offenders:[...document.querySelectorAll('body *')].map(el=>({el:el.tagName,cl:String(el.className).slice(0,100),right:el.getBoundingClientRect().right,width:el.getBoundingClientRect().width,overflow:getComputedStyle(el).overflowX})).filter(r=>r.right>innerWidth+1 && r.width>0).slice(0,35)})"""),flush=True)
            page.screenshot(path="/tmp/fc-overflow.png")
            raise AssertionError(f"page overflow {width}")
        assert not errors,errors
        assert not writes,writes
        if width in (320,768,1440):
            # Synthetic GPS coordinates only. Never request a real user's location.
            page.context.grant_permissions(["geolocation"])
            page.context.set_geolocation({"latitude":41.88,"longitude":-87.63,"accuracy":20})
            page.get_by_role("link",name="Nearby alerts").click(timeout=5000)
            advisory=page.locator("#area-advisories")
            assert "No local area has sufficient independent evidence" in advisory.inner_text()
            advisory.get_by_role("button",name="Enable nearby advisories").click(timeout=5000)
            advisory.get_by_role("button",name="Stop location monitoring").wait_for()
            assert advisory.locator(".advisory-item").count()==0
            advisory.get_by_role("button",name="Stop location monitoring").click(timeout=5000)
            assert advisory.get_by_role("button",name="Enable nearby advisories").is_visible()
            assert not writes,writes
            page.get_by_role("link",name="View forecast map").click(timeout=5000)
            assert page.evaluate("location.hash")=="#live-map"
            page.get_by_role("combobox",name="Map layer").select_option("coverage")
            page.get_by_role("combobox",name="Map layer").select_option("forecast")
            page.get_by_role("link",name="Compare with reported counts").click(timeout=5000)
            assert page.evaluate("location.hash")=="#verification"
            page.locator("#system-diagnostics summary").first.evaluate("(el)=>el.scrollIntoView({block: 'center',behavior:'instant'})")
            page.locator("#system-diagnostics summary").first.click(timeout=5000)
            assert page.locator("#system-diagnostics").get_attribute("open") is not None
            page.locator("#system-diagnostics summary").first.click(timeout=5000)
            assert page.locator("#system-diagnostics").get_attribute("open") is None
            page.evaluate("window.scrollTo(0,0)")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert not errors,errors
            assert not writes,writes
        if width in (320,390,768,1440,1920):
            page.screenshot(path=f"/tmp/forecast-first-{width}.png")
        print(f"PASS {width}x{height} | next hour, all horizons, unavailable source, no overflow or runtime errors, read-only",flush=True)
        page.close()
    b.close()
