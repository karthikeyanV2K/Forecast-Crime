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
    "observed": "observed.json", "global": "global.json",
}
MAX_BODY = 1_800_000
NATIONAL_VIEWS = ('national-homicide', 'national-violent', 'national-property', 'national-corruption', 'national-trafficking', 'national-environment', 'national-rate')
REGIONAL_VIEWS = ("regional-europe", "regional-europe-assault", "regional-europe-robbery",
                  "regional-europe-burglary", "regional-europe-residential-burglary",
                  "regional-europe-theft", "regional-europe-motor-theft",
                  "regional-colombia-homicide", "regional-colombia-injury")
PATHS.update({view: view + ".json" for view in (*NATIONAL_VIEWS, *REGIONAL_VIEWS, "national-index", "global-hourly")})


class StorageError(RuntimeError):
    pass


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


def same(a, b):
    # Preserve district ordering (a ranking used in scoring).
    if isinstance(a, dict) and isinstance(b, dict):
        return list(a) == list(b) and all(same(a[k], b[k]) for k in a)
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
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

    def save_job_status(self, status):
        # Only fixed, public status fields cross the storage boundary.
        result = self.request("POST", "/api/storage/job-status", status)
        if result != {"saved": True}:
            raise StorageError("Status readback failed")

    def maintain(self):
        result = self.request("POST", "/api/storage/maintenance", {})
        if (not isinstance(result, dict) or result.get("pruned") not in (0, 1)
                or not isinstance(result.get("complete"), bool)
                or not isinstance(result.get("score_rows"), int) or result["score_rows"] < 0):
            raise StorageError("Invalid retention acknowledgement")
        return result

    def job_status(self):
        response = self.request("GET", "/api/storage/job-status")
        value = response.get("status")
        return value if isinstance(value, dict) else {}

    def source_cache(self, city):
        if city not in FOLDERS:
            raise StorageError("Unsupported source cache")
        response = self.request("GET", "/api/storage/cache?" + urlencode({"city": city}))
        row = response.get("cache")
        if row is None:
            return None
        try:
            if hashlib.sha256(row["payload"].encode()).hexdigest() != row["sha256"]:
                raise ValueError()
            envelope = json.loads(row["payload"])
            if envelope["version"] != 1 or not isinstance(envelope["value"], dict):
                raise ValueError()
            return envelope["value"]
        except (KeyError, TypeError, ValueError, AttributeError):
            raise StorageError("Source cache integrity check failed") from None

    def save_source_cache(self, city, value):
        if city not in FOLDERS:
            raise StorageError("Unsupported source cache")
        self.request("POST", "/api/storage/cache?" + urlencode({"city": city}),
                     {"version": 1, "generated_at": datetime.now(timezone.utc).isoformat(), "value": value})

    def snapshot(self, view):
        from hourly_archive import ARCHIVE_KEY
        if view not in PATHS and not ARCHIVE_KEY.fullmatch(view):
            raise StorageError("Unsupported atlas view")
        response = self.request("GET", "/api/storage/view?" + urlencode({"view": view}))
        if "snapshot" not in response:
            raise StorageError("Invalid snapshot response")
        row = response["snapshot"]
        if row is None:
            return None
        try:
            if hashlib.sha256(row["payload"].encode()).hexdigest() != row["sha256"]:
                raise ValueError()
            value = json.loads(row["payload"])
            if not isinstance(value, list if view in ("issued", "verified") else dict):
                raise ValueError()
            return value
        except (KeyError, ValueError, TypeError, AttributeError):
            raise StorageError("Snapshot integrity check failed") from None

    def archive_state(self, city, since=""):
        response = self.request("GET", "/api/storage/archive-state?" + urlencode({"city": city, "since": since}))
        count, last = response.get("count"), response.get("last")
        if type(count) is not int or count < 0 or (count == 0 and last is not None) or (
                count > 0 and (not isinstance(last, str) or not KEY.fullmatch(last) or last < since)):
            raise StorageError("Invalid archive state")
        return count, last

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
        from hourly_archive import ARCHIVE_KEY
        for view, expected in views.items():
            saved = self.snapshot(view) if ARCHIVE_KEY.fullmatch(view) else self.request("GET", "/api/hourly/" + view, private=False)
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


# Process-local acceleration only. A cold process has no trusted cursor and
# always starts with the authoritative archive. Keys are marked verified only
# after an entire restore pass succeeds.
_restored_keys = {}
_restored_fingerprints = {}


def restore(client, city, root=ROOT):
    folder = root / FOLDERS[city]
    folder.mkdir(parents=True, exist_ok=True)
    days = 212 if city == "chicago" else 86
    since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y%m%d") + "-00.json"
    token = (city, str(folder.resolve()))
    known = {key for key in _restored_keys.get(token, set()) if key >= since}
    def fingerprints(keys):
        try:
            return {key: hashlib.sha256((folder / key).read_bytes()).digest() for key in keys}
        except OSError:
            return {}

    prior = _restored_fingerprints.get(token, {})
    if known and fingerprints(known) != {key: prior.get(key) for key in known}:
        known = set()

    def remember(keys):
        _restored_keys[token] = keys
        _restored_fingerprints[token] = fingerprints(keys)
        return keys

    def read(from_key, keys):
        for key, value in client.archive(city, from_key):
            path = folder / key
            if path.exists():
                if not same(json.loads(path.read_text()), value):
                    raise StorageError("Local and durable issuance conflict; neither replaced")
            else:
                # Exclusive creation protects any earlier local forecast.
                with path.open("x") as f:
                    f.write(json.dumps(value, ensure_ascii=False, allow_nan=False))
            keys.add(key)
        return keys

    state = None
    try:
        state = client.archive_state(city, since)
        if not isinstance(state, tuple) or len(state) != 2:
            state = None
    except StorageError:
        # Earlier Worker deployment: fall back to the complete restore path.
        pass
    if known and state is not None:
        if state == (len(known), max(known)):
            return remember(known)
        if state[1] and state[1] >= max(known) and state[0] >= len(known):
            candidate = read(max(known), set(known))
            # The count check detects late imports at old keys. Those require
            # a full scan, rather than silently omitted scoring evidence.
            if (len(candidate), max(candidate)) == state:
                return remember(candidate)
    remote = read(since, set())
    return remember(remote)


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
    try:
        source_cache = client.source_cache(city)
    except StorageError:
        source_cache = None

    def cache_saved(value):
        # Aggregate caches are an optimization, never authoritative issuance
        # evidence. Old Worker or intermittent cache writes must not block a
        # forecast that otherwise passed the official source checks.
        if source_cache == value:
            return
        try:
            client.save_source_cache(city, value)
        except StorageError:
            pass

    if city == "chicago":
        prior_replay = client.snapshot("backtest")
        if prior_replay is not None:
            hourly.save(root / PATHS["backtest"], prior_replay)
        hourly.refresh(source_cache=source_cache, cache_saved=cache_saved)
        names = ("latest", "verified", "backtest", "issued")
    else:
        sf_live.refresh(source_cache=source_cache, cache_saved=cache_saved)
        names = ("sf",)
    views = {name: json.loads((root / PATHS[name]).read_text()) for name in names}
    publish_city(client, city, views)


def annual_supplements_ready(view, snapshot):
    """Old releases and transient supplemental outages must bypass weekly reuse."""
    import singapore_annual
    if view not in singapore_annual.VIEW_CATEGORIES:
        return True
    states = (snapshot or {}).get("source_status") or {}
    return all(states.get(dataset, {}).get("state") == "validated"
               for dataset in singapore_annual.DATASETS)


def refresh_atlas(client, view, root=ROOT):
    """Publish one independent atlas view; retain prior D1 data on failure."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import hourly

    root.mkdir(parents=True, exist_ok=True)
    path = root / PATHS[view]
    if view == "headlines":
        import headlines
        headlines.refresh()
        value = json.loads(path.read_text())
    elif view == "regions":
        import regions
        # A new free Render instance may have lost its local cache. Restore
        # earlier issued monthly forecasts and history before fitting again.
        prior = client.snapshot(view)
        if prior is not None:
            hourly.save(path, prior)
        regions.refresh()
        value = json.loads(path.read_text())
    elif view in (*NATIONAL_VIEWS, *REGIONAL_VIEWS):
        if view.startswith("regional-europe"):
            import international_sources as official_report
        elif view.startswith("regional-colombia"):
            import colombia_regions as official_report
        else:
            import national_forecasts as official_report
        index = client.snapshot("national-index") or {}
        checks = dict(index.get("checks", {}))
        now = datetime.now(timezone.utc)
        prior = client.snapshot(view)
        check = checks.get(view)
        if (prior and check and prior.get("target_year") == now.year + 1
                and datetime.fromisoformat(check) > now - timedelta(days=7)
                and annual_supplements_ready(view, prior)):
            return
        value = official_report.refresh(view, prior, now)
        if value is not prior:
            hourly.save(path, value)
            client.publish([], {view: value})
        if not annual_supplements_ready(view, value):
            raise StorageError("Annual supplemental source incomplete; retained available records")
        # Small check receipts avoid rewriting unchanged multi-megabyte
        # national archives on weekly refreshes. No old issuance is deleted.
        checks[view] = now.isoformat()
        client.publish([], {"national-index": {"fetched_at": now.isoformat(), "checks": checks}})
        return
    elif view == "global-hourly":
        import global_hourly
        prior=client.snapshot(view)
        now=datetime.now(timezone.utc)
        if prior and prior.get("fetched_at","")[:10]==now.date().isoformat():
            return
        value=global_hourly.refresh(prior,now)
        if not any(s["state"]=="forecast_available" for s in value["locations"].values()):
            raise StorageError("No verified complete hourly source; earlier snapshot retained")
        # At most one monthly count partition per city is committed each run.
        # A failed historical write must not block a usable current forecast.
        from hourly_archive import archive_plan, fingerprint
        plan=archive_plan(value,now)
        if plan:
            try:
                payloads={}
                for partition_view,(_,_,_,payload) in plan.items():
                    previous=client.snapshot(partition_view)
                    # Do not drop older validated days when the rolling year moves.
                    payload["days"]=dict(sorted({**(previous or {}).get("days",{}),**payload["days"]}.items()))
                    if not previous or fingerprint(previous.get("days",{}))!=fingerprint(payload["days"]):
                        payloads[partition_view]=payload
                if payloads:client.publish([],payloads)
                for partition_view,(key,month,sha,_) in plan.items():
                    value["locations"][key]["archive_months"][month]=sha
                    value["locations"][key]["history_archive_status"]["partition_state"]="verified"
            except StorageError:
                for key,_,_,_ in plan.values():
                    value["locations"][key]["history_archive_status"]["partition_state"]="pending_storage_retry"
        hourly.save(path,value)
    elif view == "global":
        import global_daily
        prior = client.snapshot(view)
        # Daily model does not need refitting each hourly atlas refresh.
        if prior and prior.get("fetched_at", "")[:10] == datetime.now(timezone.utc).date().isoformat():
            return
        value = global_daily.refresh(prior)
        if not any(s["state"] == "forecast_available" for s in value["locations"].values()):
            raise StorageError("No complete daily count series; prior snapshot retained")
        hourly.save(path, value)
    elif view == "observed":
        import public_atlas
        value = public_atlas.refresh(client.snapshot(view))
        if not any(s["state"] in {"sampled", "no_usable_reports"} for s in value["sources"].values()):
            raise StorageError("No current official crime source responded; earlier snapshot retained")
        hourly.save(path, value)
    else:
        raise StorageError("Unknown atlas view")
    client.publish([], {view: value})


ATLAS_VIEWS = ("headlines", "observed", "regions", "global", "global-hourly", *NATIONAL_VIEWS, *REGIONAL_VIEWS)


def scheduled_atlas_view(slot):
    """Round-robin one independent source per existing hourly trigger.
    UTC days cover all configured views. No new cron or unauthenticated route.
    """
    return ATLAS_VIEWS[slot % 24 % len(ATLAS_VIEWS)]


def refresh(include_atlas=False, progress=None, scheduled_slot=None, resume=None):
    client = Storage()
    client.init()
    result = {}
    # Independent feed failures must not erase other saved results.
    jobs = [("sf", refresh_city), ("chicago", refresh_city)]
    if scheduled_slot is not None:
        # Avoid a single long daily job on a sleep-prone free instance.
        # The UTC 01:00 request still performs its normal bounded slot, not
        # an expensive sequential sweep. Every source has a daily slot.
        jobs.append((scheduled_atlas_view(scheduled_slot), refresh_atlas))
    elif include_atlas:
        jobs += [(view, refresh_atlas) for view in ATLAS_VIEWS]
    # A same-slot retry resumes only positively acknowledged sources; new
    # slots never issue historical hours that already started.
    result.update({name: "saved_and_verified" for name, _ in jobs
                   if (resume or {}).get(name) == "saved_and_verified"})
    for name, callback in jobs:
        if name in result:
            continue
        if progress:
            progress(name, dict(result))
        try:
            callback(client, name)
            result[name] = "saved_and_verified"
        except Exception as exc:
            # Only sanitized errors; never log exception request context.
            result[name] = str(exc) if isinstance(exc, StorageError) else type(exc).__name__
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


_schedule_lock = threading.Lock()
_last_scheduled_slot = None


def start_scheduled_job(slot, include_atlas=False):
    """Coalesce cron retries across process restarts using durable receipts."""
    global _last_scheduled_slot
    with _schedule_lock:
        if _last_scheduled_slot is not None and slot < _last_scheduled_slot:
            return False
        if slot == _last_scheduled_slot and job_status().get("state") not in ("partial", "failed"):
            return False
        local = job_status()
        resume = local.get("sources", {}) if local.get("slot") == slot and local.get("trigger") == "scheduled" else {}
        try:
            durable = Storage().job_status()
        except StorageError:
            durable = {}
        if durable.get("trigger") == "scheduled" and isinstance(durable.get("slot"), int):
            if durable["slot"] > slot:
                return False
            if durable["slot"] == slot:
                if durable.get("state") == "complete":
                    return False
                if durable.get("state") == "running":
                    try:
                        age = datetime.now(timezone.utc) - datetime.fromisoformat(durable["started_at"])
                        if age < timedelta(minutes=20):
                            # The previous process may still be draining during
                            # a rolling deploy. Do not start a duplicate job.
                            return False
                    except (ValueError, TypeError, KeyError):
                        return False
                resume = durable.get("sources") or {}
        accepted = start_job(include_atlas, scheduled_slot=slot, resume=resume)
        if accepted:
            _last_scheduled_slot = slot
        return accepted


def start_job(include_atlas=False, scheduled_slot=None, resume=None):
    global _status
    status_client = Storage()  # Fail closed if the Render secrets are absent.
    if not _lock.acquire(blocking=False):
        return False
    trigger = {"trigger": "manual"} if scheduled_slot is None else {"trigger": "scheduled", "slot": scheduled_slot}
    _status = {"state": "running", "started_at": datetime.now(timezone.utc).isoformat(),
               "sources": {name: value for name, value in (resume or {}).items()
                           if value == "saved_and_verified"}, **trigger}

    def persist():
        public = {k: v for k, v in _status.items() if k in
                  ("state", "started_at", "finished_at", "sources", "current", "trigger", "slot")}
        public["sources"] = {k: "saved_and_verified" if v == "saved_and_verified" else "failed"
                             for k, v in public.get("sources", {}).items()}
        try:
            status_client.save_job_status(public)
        except StorageError:
            # Old Worker or transient storage failure must not prevent ingestion.
            pass

    def run():
        global _status
        started = _status["started_at"]
        try:
            persist()
            def progress(name, result):
                global _status
                _status = {"state": "running", "started_at": started, "current": name, "sources": result, **trigger}
                persist()

            result = refresh(include_atlas=include_atlas, progress=progress, scheduled_slot=scheduled_slot, resume=resume)
            success = all(value == "saved_and_verified" for value in result.values())
            _status = {"state": "complete" if success else "partial" if any(v == "saved_and_verified" for v in result.values()) else "failed",
                       "cities": {k: v for k, v in result.items() if k in FOLDERS}, "sources": result,
                       "started_at": started, "finished_at": datetime.now(timezone.utc).isoformat(), **trigger}
        except Exception as exc:
            _status = {"state": "failed", "error": str(exc) if isinstance(exc, StorageError) else type(exc).__name__,
                       "started_at": started, "finished_at": datetime.now(timezone.utc).isoformat(),
                       "sources": dict(_status.get("sources", {})), **trigger}
        finally:
            try:
                persist()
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
    parser.add_argument("--atlas", action="store_true", help="Also refresh crime news, official H3 observations and UK monthly views")
    args = parser.parse_args()
    try:
        if args.command == "refresh":
            result = refresh(include_atlas=args.atlas)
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
