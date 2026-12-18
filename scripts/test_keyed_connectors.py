import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
from ingest import registry

has_acled = bool(os.getenv("ACLED_TOKEN") or os.getenv("ACLED_ACCESS_TOKEN") or (os.getenv("ACLED_EMAIL") and os.getenv("ACLED_PASSWORD")))
has_ucdp = bool(os.getenv("UCDP_TOKEN") or os.getenv("UCDP_ACCESS_TOKEN"))
fbi_key = os.getenv("FBI_API_KEY") or os.getenv("FBI_CDE_API_KEY") or "DEMO_KEY"

checks = [
    ("acled", has_acled, lambda: registry.get("acled").run(limit=5)),
    ("ucdp", has_ucdp, lambda: registry.get("ucdp").run(pagesize=5, pages=1)),
    ("fbi", True, lambda: registry.get("fbi").run(
        path="summarized/state/CA/V", params={"from": "01-2025", "to": "12-2025"}, api_key=fbi_key)),
]

missing = {
    "acled": "set ACLED_TOKEN or ACLED_EMAIL + ACLED_PASSWORD",
    "ucdp": "set UCDP_TOKEN (request free token at https://ucdp.uu.se/apidocs)",
}

for name, ready, fn in checks:
    if not ready:
        print(f"{name}: SKIP - {missing[name]}")
        continue
    try:
        res = fn()
        print(f"{name}: OK ({res.get('inserted')} rows, job {res.get('job_id')})")
    except Exception as e:
        print(f"{name}: FAIL - {e}")
