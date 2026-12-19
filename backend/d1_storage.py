"""Manual, authenticated Cloudflare D1 storage for the existing hourly models.

The Worker is the sole database writer. The service token never goes to the
browser, public feeds, Git, or a redirect destination. No scheduler starts here.
"""
import argparse
import hashlib
import json
import os
import re
import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode

import requests

ORIGIN = "https://forecast-crime.mr-v2k.workers.dev"
ROOT = Path(__file__).resolve().parents[1] / "data" / "hourly"
KEY = re.compile(r"\d{8}-\d{2}\.json\Z")
FOLDERS = {"chicago": "forecasts", "sf": "sf/issued"}
PATHS = {
    "latest": "latest.json", "sf": "sf/latest.json",
    "verified": "verified.json", "backtest": "backtest.json",
    "issued": "issued.json", "headlines": "headlines.json", "regions": "regions.json",
}
MAX_BODY = 1_800_000


class StorageError(RuntimeError):
    pass


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


def same(a, b):
    # Preserve district ordering (a ranking used in scoring).
    if isinstance(a, dict) and isinstance(b, dict):
        return list(a) == list(b) and all(same(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    return a == b and isinstance(a, bool) == isinstance(b, bool)


def archive_key(city, value):
    target = value["target_hour" if city == "chicago" else "target"]
    return datetime.fromisoformat(target).strftime("%Y%m%d-%H.json")


def checked_row(row):
    try:
        key, raw, digest = row["archive_key"], row["payload"], row["sha256"]
        if not KEY.fullmatch(key) or hashlib.sha256(raw.encode()).hexdigest() != digest:
            raise ValueError()
        return key, json.loads(raw)
    except (KeyError, ValueError, TypeError, AttributeError):
        raise StorageError("Archive integrity check failed") from None


class Storage:
    def __init__(self):
        self.origin = os.environ.get("FORECAST_STORAGE_URL", "").rstrip("/")
        self.token = os.environ.get("FORECAST_STORAGE_TOKEN", "")
        if self.origin != ORIGIN or len(self.token) < 32:
            raise StorageError("Storage URL or service secret is not configured")

    def request(self, method, path, body=None, private=True):
        raw = encode(body) if body is not None else None
        if raw is not None and len(raw) > MAX_BODY:
            raise StorageError("Storage batch exceeds size limit")
        headers = {"Accept": "application/json"}
        if private:
            headers["Authorization"] = "Bearer " + self.token
        if raw is not None:
            headers["Content-Type"] = "application/json"
        try:
            response = requests.request(method, self.origin + path, data=raw, headers=headers,
                                        timeout=(10, 90), allow_redirects=False)
            if not response.ok or response.status_code != 200:
                raise StorageError(f"Storage request failed (HTTP {response.status_code})")
            return response.json()
        except (requests.RequestException, ValueError):
            # Do not leak request objects, headers or upstream response bodies.
            raise StorageError("Storage request or JSON readback failed") from None

    def init(self):
        if self.request("POST", "/api/storage/init", {}) != {"initialized": True}:
            raise StorageError("Storage initialization failed")

    def check(self):
        return self.request("GET", "/api/storage/check")

    def archive(self, city, since=""):
        after = ""
        while True:
            page = self.request("GET", "/api/storage/archive?" + urlencode(
                {"city": city, "since": since, "after": after}))
            for row in page["entries"]:
                key, value = checked_row(row)
                if key <= after or (since and key < since) or archive_key(city, value) != key:
                    raise StorageError("Invalid archive ordering")
                after = key
                yield key, value
            if not page["next"]:
                break
            if page["next"] != after or not page["entries"]:
                raise StorageError("Invalid archive cursor")

    def verify_issuance(self, item):
        row = self.request("GET", "/api/storage/issuance?" + urlencode(
            {"city": item["city"], "key": item["key"]}))
        key, value = checked_row(row)
        if key != item["key"] or not same(value, item["value"]):
            raise StorageError("Immutable archive readback differs")

    def publish(self, archive, views):
        result = self.request("POST", "/api/storage/publish", {"archive": archive, "views": views})
        if result != {"accepted": len(archive), "snapshots": len(views)}:
            raise StorageError("Storage publish acknowledgement differs")
        for item in archive:
            self.verify_issuance(item)
        for view, expected in views.items():
            saved = self.request("GET", "/api/hourly/" + view, private=False)
            if view in {"latest", "sf"}:
                saved.pop("expired", None)
                if view == "sf":
                    saved.pop("stale", None)
            if not same(saved, expected):
                raise StorageError(f"Public {view} snapshot readback differs")


def entry(city, key, value):
    if not KEY.fullmatch(key) or archive_key(city, value) != key:
        raise StorageError("Invalid forecast archive key")
    return {"city": city, "key": key, "value": value}


def restore(client, city, root=ROOT):
    folder = root / FOLDERS[city]
    folder.mkdir(parents=True, exist_ok=True)
    days = 212 if city == "chicago" else 86
    since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y%m%d") + "-00.json"
    remote = {}
    for key, value in client.archive(city, since):
        path = folder / key
        if path.exists():
            if not same(json.loads(path.read_text()), value):
                raise StorageError("Local and durable issuance conflict; neither replaced")
        else:
            # Exclusive creation protects any earlier local forecast.
            with path.open("x") as f:
                f.write(json.dumps(value, ensure_ascii=False, allow_nan=False))
        remote[key] = value
    return remote


def publish_archives(client, items):
    batch = []
    for item in items:
        if batch and (len(batch) == 30 or len(encode({"archive": batch + [item], "views": {}})) > MAX_BODY):
            client.publish(batch, {})
            batch = []
        batch.append(item)
    if batch:
        client.publish(batch, {})


def publish_city(client, city, views):
    view = "latest" if city == "chicago" else "sf"
    value = views[view] if city == "chicago" else views[view]["forecast"]
    item = entry(city, archive_key(city, value), value)
    client.publish([item], views)


def refresh_city(client, city, root=ROOT):
    # Match the existing module import convention, including the CLI entrypoint.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import hourly
    import sf_live

    remote = restore(client, city, root)
    # Recover any issuance that was created locally before an interrupted
    # publish. A same-key mismatch raises rather than replacing either copy.
    pending = []
    for path in sorted((root / FOLDERS[city]).glob("*.json")):
        value = json.loads(path.read_text())
        if path.name not in remote:
            pending.append(entry(city, path.name, value))
    publish_archives(client, pending)
    if city == "chicago":
        hourly.refresh()
        names = ("latest", "verified", "backtest", "issued")
    else:
        sf_live.refresh()
        names = ("sf",)
    views = {name: json.loads((root / PATHS[name]).read_text()) for name in names}
    publish_city(client, city, views)


def refresh():
    client = Storage()
    client.init()
    result = {}
    # Independent feed failures must not erase the other city.
    for city in ("sf", "chicago"):
        try:
            refresh_city(client, city)
            result[city] = "saved_and_verified"
        except Exception as exc:
            # Only sanitized errors; never log exception request context.
            result[city] = str(exc) if isinstance(exc, StorageError) else type(exc).__name__
    return result


def import_state(client, state, archives_only=False):
    """Import an explicitly supplied, owner-authorized aggregate export.
    No private Site access or credential is used by this command.
    """
    client.init()
    for city, folder in FOLDERS.items():
        records = state.get(folder, {})
        items = [entry(city, key, value) for key, value in sorted(records.items())]
        publish_archives(client, items)
    if archives_only:
        return
    chicago = {v: state[v] for v in ("latest", "verified", "backtest", "issued") if v in state}
    if "latest" in chicago:
        if "issued" not in chicago:
            chicago["issued"] = sorted(item["target_hour"] for item in state.get("forecasts", {}).values())
        publish_city(client, "chicago", chicago)
    if "sf" in state:
        publish_city(client, "sf", {"sf": state["sf"]})
    optional = {v: state[v] for v in ("headlines", "regions") if v in state}
    if optional:
        client.publish([], optional)


_lock = threading.Lock()
_status = {"state": "idle"}


def job_status():
    return dict(_status)


def start_job():
    global _status
    Storage()  # Fail closed if the Render secrets are absent.
    if not _lock.acquire(blocking=False):
        return False
    _status = {"state": "running", "started_at": datetime.now(timezone.utc).isoformat()}

    def run():
        global _status
        started = _status["started_at"]
        try:
            result = refresh()
            success = all(value == "saved_and_verified" for value in result.values())
            _status = {"state": "complete" if success else "failed", "cities": result,
                       "started_at": started, "finished_at": datetime.now(timezone.utc).isoformat()}
        except Exception as exc:
            _status = {"state": "failed", "error": str(exc) if isinstance(exc, StorageError) else type(exc).__name__}
        finally:
            _lock.release()

    try:
        threading.Thread(target=run, daemon=True, name="forecast-manual-refresh").start()
    except Exception:
        _lock.release()
        _status = {"state": "failed", "error": "Could not start refresh"}
        raise
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("refresh", "check", "import-state"))
    parser.add_argument("path", nargs="?", type=Path)
    parser.add_argument("--archives-only", action="store_true")
    args = parser.parse_args()
    try:
        if args.command == "refresh":
            result = refresh()
            print(json.dumps(result))
            sys.exit(0 if all(v == "saved_and_verified" for v in result.values()) else 1)
        elif args.command == "check":
            print(json.dumps(Storage().check()))
        else:
            if not args.path:
                parser.error("import-state requires an aggregate JSON path")
            import_state(Storage(), json.loads(args.path.read_text()), args.archives_only)
            print("Import saved and verified")
    except (StorageError, ValueError, OSError, KeyError) as exc:
        print(str(exc) if isinstance(exc, StorageError) else type(exc).__name__, file=sys.stderr)
        sys.exit(1)
