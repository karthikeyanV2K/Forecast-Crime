"""Offline aggregate event-count vintages, honest as-of replay and verification.

The input contract is deliberately aggregate-only. Source-native categories are
mapped upstream using documented codebooks, never personal data or headlines.
This module neither publishes forecasts nor fetches data from production.
"""
from dataclasses import dataclass, asdict
from datetime import datetime, timezone, timedelta
from hashlib import sha256
import json
import math
import re
import sqlite3
from statistics import mean

UTC = timezone.utc
VERSION = "aggregate-vintage-replay-v1"
CRIME = {f"C{i:02}" for i in range(1, 12)} | {"unknown_crime", "all_crime", "provider_reported_total"}
PUBLIC_ACTIVITY = {"strike", "protest", "public_disruption", "political_violence", "organized_violence", "unknown_event"}
PERIODS = {"hour", "day", "week", "month", "year"}
# Explicit provider separation. No general web or social account input.
SOURCE_KINDS = {
    "chicago": "official_crime", "datasf": "official_crime", "nyc": "official_crime",
    "seattle": "official_crime", "dallas": "official_crime", "boston": "official_crime",
    "austin": "official_crime", "toronto": "official_crime", "uk_police": "official_crime",
    "fbi": "official_crime", "unodc": "official_crime", "ncrb": "official_crime",
    "eurostat": "official_crime", "acled": "public_event", "ucdp": "public_event",
    "ilostat": "public_event",
}
# Native maximum precision, not a statement that a provider publishes every bucket.
MIN_PERIOD = {"uk_police": "month", "fbi": "month", "unodc": "year",
              "ncrb": "year", "eurostat": "year", "acled": "day",
              "ucdp": "day", "ilostat": "year"}
MIN_LEVEL = {"unodc": "country", "ncrb": "region", "eurostat": "country", "ilostat": "country",
             "acled": "region", "ucdp": "region", "fbi": "city", "uk_police": "district"}
ORDER = ("hour", "day", "week", "month", "year")
LEVELS = ("country", "region", "city", "district")
# No micro-location or exact time prediction for public political/violent events.
MAX_TARGETS = 30
MIN_COMPLETE = 12
MAX_HISTORY = 180
HISTORY_BY_PERIOD = {"hour":2160,"day":180,"week":156,"month":120,"year":50}
ID = re.compile(r"^[A-Za-z0-9:_-]{2,96}$")
HEX = re.compile(r"^[0-9a-f]{64}$")
CONTEXT_CATEGORIES = CRIME | PUBLIC_ACTIVITY
CAUSES = {"economic", "social", "political", "domestic", "organized", "environmental", "other", "unknown"}


def instant(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise ValueError("UTC offset required")
    return value.astimezone(UTC)


def stamp(value):
    return instant(value).isoformat(timespec="microseconds")


def floor_period(value, period):
    t = instant(value)
    if period == "hour":
        return t.replace(minute=0, second=0, microsecond=0)
    t = t.replace(hour=0, minute=0, second=0, microsecond=0)
    if period == "day":
        return t
    if period == "week":
        return t - timedelta(days=t.weekday())
    if period == "month":
        return t.replace(day=1)
    if period == "year":
        return t.replace(month=1, day=1)
    raise ValueError("unsupported period")


def next_period(value, period):
    t = instant(value)
    if period == "hour":
        return t + timedelta(hours=1)
    if period == "day":
        return t + timedelta(days=1)
    if period == "week":
        return t + timedelta(weeks=1)
    if period == "month":
        return t.replace(year=t.year + (t.month == 12), month=t.month % 12 + 1, day=1)
    if period == "year":
        return t.replace(year=t.year + 1)
    raise ValueError("unsupported period")


def prev_period(value, period):
    return floor_period(instant(value) - timedelta(microseconds=1), period)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return sha256(canonical(value).encode()).hexdigest()


@dataclass(frozen=True)
class Series:
    source: str
    area: str             # Official geographic code (not address or user identifier).
    level: str            # country/region/city/district
    category: str
    period: str
    definition: str       # Versioned series definition, including boundary and coding.
    native_code: str      # Documented upstream aggregate code or code group.

    def __post_init__(self):
        kind = SOURCE_KINDS.get(self.source)
        if kind is None or self.category not in (CRIME if kind == "official_crime" else PUBLIC_ACTIVITY):
            raise ValueError("source and category incompatible")
        if self.level not in LEVELS or self.period not in PERIODS:
            raise ValueError("unsupported geographic/time precision")
        if not all(isinstance(v, str) and ID.fullmatch(v) for v in (self.area, self.definition, self.native_code)):
            raise ValueError("use official aggregate identifiers, not free text")
        if ORDER.index(self.period) < ORDER.index(MIN_PERIOD.get(self.source, "hour")):
            raise ValueError("period finer than provider reporting floor")
        if LEVELS.index(self.level) > LEVELS.index(MIN_LEVEL.get(self.source, "city")):
            raise ValueError("geography finer than provider reporting floor")
        if kind == "public_event" and (self.level not in {"country", "region"} or self.period == "hour"):
            raise ValueError("public-event forecasts require broad area/day-or-coarser counts")
        if self.category in {"C01", "C09"} and (self.period == "hour" or self.level == "district"):
            raise ValueError("severe harm/security categories require broad time and area")

    @property
    def key(self):
        return digest(asdict(self))

    @property
    def measure(self):
        return SOURCE_KINDS[self.source]


SCHEMA = """
CREATE TABLE IF NOT EXISTS observations(
 series TEXT NOT NULL, start TEXT NOT NULL, end TEXT NOT NULL,
 published TEXT NOT NULL, collected TEXT NOT NULL, state TEXT NOT NULL,
 count INTEGER, payload TEXT NOT NULL, hash TEXT NOT NULL UNIQUE,
 PRIMARY KEY(series,start,collected)
);
CREATE INDEX IF NOT EXISTS obs_knowledge ON observations(series,collected,start);
CREATE TABLE IF NOT EXISTS issues(
 id TEXT PRIMARY KEY, series TEXT NOT NULL, origin TEXT NOT NULL,
 target TEXT NOT NULL, payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS context_reports(
 id TEXT PRIMARY KEY, area TEXT NOT NULL, level TEXT NOT NULL,
 category TEXT NOT NULL, day TEXT NOT NULL, published TEXT NOT NULL,
 collected TEXT NOT NULL, publisher_group TEXT NOT NULL, cluster TEXT NOT NULL,
 payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS context_lookup ON context_reports(area,level,category,day,collected);
"""
TABLES = ("observations", "issues", "context_reports")


def connect(path=":memory:"):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA recursive_triggers=ON")
    conn.executescript(SCHEMA)
    for table in TABLES:
        for action in ("UPDATE", "DELETE"):
            conn.execute(f"CREATE TRIGGER IF NOT EXISTS {table}_no_{action.lower()} BEFORE {action} ON {table} "
                         "BEGIN SELECT RAISE(ABORT,'append-only ledger'); END")
    return conn


def _hash(value):
    if not isinstance(value, str) or not HEX.fullmatch(value):
        raise ValueError("source artifact SHA-256 required")
    return value


def _identifier(value):
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise ValueError("invalid aggregate identifier")
    return value


def append_observation(conn, series, *, start, published_at, collected_at, state, count,
                       artifact_sha256, documented_cause="unknown", cause_evidence_sha256=None):
    """Input must be an authentic captured publication vintage, not today's export backdated."""
    start = instant(start)
    if start != floor_period(start, series.period):
        raise ValueError("unaligned UTC bucket")
    end = next_period(start, series.period)
    pub, collected = instant(published_at), instant(collected_at)
    if not end <= pub <= collected:
        raise ValueError("outcome must be published after bucket and captured after publication")
    if state not in {"complete", "partial", "unavailable", "sampled"}:
        raise ValueError("explicit coverage status required")
    if state == "complete":
        if type(count) is not int or not 0 <= count <= 10**12:
            raise ValueError("complete counts must be nonnegative integers")
    elif count is not None:
        raise ValueError("incomplete counts must be unknown, not zero")
    if documented_cause not in CAUSES:
        raise ValueError("unknown cause taxonomy")
    if documented_cause != "unknown" and not cause_evidence_sha256:
        raise ValueError("documented aggregate cause requires separate evidence")
    if cause_evidence_sha256 is not None:
        _hash(cause_evidence_sha256)
    payload = dict(series=asdict(series), start=stamp(start), end=stamp(end), published_at=stamp(pub),
                   collected_at=stamp(collected), state=state, count=count,
                   artifact_sha256=_hash(artifact_sha256), documented_cause=documented_cause,
                   cause_evidence_sha256=cause_evidence_sha256)
    h = digest(payload)
    prev = conn.execute("SELECT hash FROM observations WHERE series=? AND start=? AND collected=?",
                        (series.key, payload["start"], payload["collected_at"])).fetchone()
    if prev:
        if prev["hash"] != h:
            raise ValueError("conflicting same-capture vintage")
        return h
    # Capture timestamps must be authentic; a digest is provenance, not an attestation.
    with conn:
        conn.execute("INSERT INTO observations VALUES(?,?,?,?,?,?,?,?,?)",
                     (series.key, payload["start"], payload["end"], payload["published_at"],
                      payload["collected_at"], state, count, canonical(payload), h))
    return h


def as_of(conn, series, origin, *, limit=MAX_HISTORY):
    """Most recent vintage visible at origin per bucket, including revised unknowns."""
    if type(limit) is not int or not 1 <= limit <= 10000:
        raise ValueError("invalid history limit")
    t = stamp(origin)
    return [dict(r) for r in conn.execute("""
      SELECT start,end,state,count,hash,collected FROM (
       SELECT *,ROW_NUMBER() OVER(PARTITION BY start ORDER BY collected DESC) AS rn
       FROM observations WHERE series=? AND end<=? AND published<=? AND collected<=?
      ) WHERE rn=1 ORDER BY start DESC LIMIT ?
    """, (series.key,t,t,t,limit))][::-1]


def _season(t, period):
    if period == "hour":
        return t.weekday(), t.hour
    if period == "day":
        return t.weekday()
    if period == "month":
        return t.month
    # ISO weeks have varying calendar years; no unsupported seasonality claim.
    return None


def training(conn, series, origin):
    limit=HISTORY_BY_PERIOD[series.period]
    rows = as_of(conn, series, origin, limit=limit)
    if not rows:
        return [], 0.0
    # Count gaps in history, not merely rows returned. Reporting lag remains visible.
    first, last = instant(rows[0]["start"]), instant(rows[-1]["start"])
    n = 0
    t = last
    while t >= first and n < limit:
        n += 1
        t = prev_period(t, series.period)
    start_floor = next_period(t, series.period)
    complete = [r for r in rows if instant(r["start"]) >= start_floor and r["state"] == "complete"]
    return complete, len(complete)/n if n else 0.0


def candidates(rows, target, period):
    values = [r["count"] for r in rows]
    if not values:
        return {}
    baseline = mean(values)
    seasonal = [r["count"] for r in rows if _season(instant(r["start"]),period)==_season(target,period)]
    weights = [2 ** (-(len(values)-1-i)/12) for i in range(len(values))]
    return {"mean":baseline, "seasonal":mean(seasonal) if len(seasonal)>=4 else baseline,
            "recency":sum(v*w for v,w in zip(values,weights))/sum(weights)}


def verify(conn, series, issue, as_of_time):
    """Comparable official/public-event count only; media is not an outcome label."""
    stored=conn.execute("SELECT payload FROM issues WHERE id=?",(issue.get("id"),)).fetchone()
    if not stored or canonical(issue)!=stored["payload"]:
        raise ValueError("verification requires original frozen ledger issue")
    now = instant(as_of_time)
    if now < instant(issue["origin"]):
        raise ValueError("evaluation predates issuance")
    target, end = instant(issue["target"]), instant(issue["target_end"])
    if issue["series"] != asdict(series):
        raise ValueError("series mismatch")
    if issue.get("state") != "issued":
        return {"state":"withheld", "observed":None}
    if now < end:
        return {"state":"pending", "observed":None}
    r = conn.execute("""SELECT state,count,hash FROM observations
      WHERE series=? AND start=? AND published<=? AND collected<=?
      ORDER BY collected DESC LIMIT 1""", (series.key,stamp(target),stamp(now),stamp(now))).fetchone()
    if not r or r["state"]!="complete":
        return {"state":"outcome_unavailable", "observed":None}
    x = r["count"]
    return {"state":"matched_reported_count","observed":x,"outcome_hash":r["hash"],
            "absolute_error":abs(x-issue["expected"]), "baseline_error":abs(x-issue["baseline"]),
            "within_interval":None if issue["interval"] is None else issue["interval"][0]<=x<=issue["interval"][1]}


def _replay_errors(conn, series, origin, rows, lead):
    # Fixed chronological selection using only real historical vintages.
    # Outcomes must themselves be available at the outer origin.
    errors = {k:[] for k in ("mean","seasonal","recency")}
    for row in rows[-36:]:
        target = instant(row["start"])
        train, coverage = training(conn,series,target-lead)
        if len(train)<MIN_COMPLETE or coverage<.8:
            continue
        for k,p in candidates(train,target,series.period).items():
            errors[k].append(p-row["count"])
    return errors


def issue(conn, series, origin, target):
    origin, target = instant(origin), instant(target)
    if target < origin or target != floor_period(target, series.period):
        raise ValueError("target must be a future aligned bucket")
    payload = dict(engine=VERSION, series=asdict(series), origin=stamp(origin), target=stamp(target),
                   target_end=stamp(next_period(target,series.period)))
    key = digest(payload)
    frozen = conn.execute("SELECT payload FROM issues WHERE id=?", (key,)).fetchone()
    if frozen:
        return json.loads(frozen["payload"])
    rows, coverage = training(conn,series,origin)
    latest = instant(rows[-1]["end"]) if rows else None
    age = None if latest is None else (origin-latest).total_seconds()/86400
    last_target=floor_period(origin,series.period)
    for _ in range(MAX_TARGETS):
        last_target=next_period(last_target,series.period)
    if target>last_target:
        raise ValueError("target outside bounded timeline")
    # A stale history may not safely support new estimates. This is a prototype
    # cadence rule; validated provider reporting schedules should refine it.
    max_age = {"hour":21,"day":60,"week":120,"month":365,"year":5*366}[series.period]
    payload.update(id=key, training_count=len(rows), history_coverage=round(coverage,4),
                   history_age_days=age, input_hashes=[r["hash"] for r in rows],
                   state="withheld", reason=None, expected=None, baseline=None, interval=None,
                   model=None, replay_matched=0)
    if len(rows)<MIN_COMPLETE or coverage<.8 or age is None or age>max_age:
        payload["reason"]="insufficient_complete_or_current_history"
    elif sum(r["count"] for r in rows)<10 or sum(r["count"]>0 for r in rows)<4:
        payload["reason"]="sparse_history_requires_broader_area_or_period"
    else:
        p=candidates(rows,target,series.period)
        errors=_replay_errors(conn,series,origin,rows,target-origin)
        n=len(errors["mean"])
        chosen=min(errors,key=lambda k: (mean(abs(x) for x in errors[k]), k!="mean")) if n>=8 else "mean"
        # Intervals use empirical replay error quantiles only; not certified calibration.
        interval=None
        if n>=20:
            residual=sorted(-x for x in errors[chosen])
            lo=residual[math.floor(.05*(n-1))]; hi=residual[math.ceil(.95*(n-1))]
            interval=[round(max(0,p[chosen]+min(0,lo)),4),round(max(0,p[chosen]+max(0,hi)),4)]
        payload.update(state="issued",model=chosen,expected=round(p[chosen],4),
                       baseline=round(p["mean"],4),interval=interval,replay_matched=n,
                       validation="historical_as_of_selection_not_independent_accuracy",
                       interval_type="empirical_selection_residuals_not_calibrated" if interval else None)
    with conn:
        conn.execute("INSERT INTO issues VALUES(?,?,?,?,?)",(key,series.key,stamp(origin),stamp(target),canonical(payload)))
    return payload


def timeline(conn, series, origin, horizon=1):
    if type(horizon) is not int or not 1<=horizon<=MAX_TARGETS:
        raise ValueError("horizon must be 1–30 buckets")
    origin = instant(origin)
    target = floor_period(origin,series.period)
    if target < origin:
        target = next_period(target,series.period)
    result=[]
    for _ in range(horizon):
        result.append(issue(conn,series,origin,target))
        target=next_period(target,series.period)
    return result


def append_context(conn, *, area, level, category, day, published_at, collected_at,
                   publisher_group, cluster, artifact_sha256):
    """Curated broad-area news references; no text, personal identities or exact places."""
    area=_identifier(area); publisher_group=_identifier(publisher_group);cluster=_identifier(cluster)
    d=instant(day); pub=instant(published_at); collected=instant(collected_at)
    if level not in {"country","region","city"} or category not in CONTEXT_CATEGORIES:
        raise ValueError("unsupported context resolution/category")
    if d!=floor_period(d,"day") or not d<=pub<=collected:
        raise ValueError("invalid context time")
    p=dict(area=area,level=level,category=category,day=stamp(d),published_at=stamp(pub),
           collected_at=stamp(collected),publisher_group=publisher_group,cluster=cluster,
           artifact_sha256=_hash(artifact_sha256))
    key=digest(p)
    with conn:
        conn.execute("INSERT OR IGNORE INTO context_reports VALUES(?,?,?,?,?,?,?,?,?,?)",
                     (key,area,level,category,p["day"],p["published_at"],p["collected_at"],publisher_group,cluster,canonical(p)))
    return key


def context_for(conn, series, target, as_of_time):
    """Matching media context is never proof of event, occurrence count, guilt or correctness."""
    t=instant(target)
    start=floor_period(t,"day"); end=next_period(start,"day") if series.period=="hour" else next_period(t,series.period)
    rows=conn.execute("""SELECT cluster,publisher_group FROM context_reports
      WHERE area=? AND level=? AND category=? AND day>=? AND day<? AND published<=? AND collected<=?""",
      (series.area,series.level,series.category,stamp(start),stamp(end),stamp(as_of_time),stamp(as_of_time))).fetchall()
    clusters={}
    for r in rows:
        clusters.setdefault(r["cluster"],set()).add(r["publisher_group"])
    return {"state":"related_media_context" if rows else "no_matching_media_not_proof_of_absence",
            "cluster_count":len(clusters), "multi_publisher_clusters":sum(len(groups)>1 for groups in clusters.values()),
            "verifies_count":False, "verifies_incident":False}


def replay(conn, series, origins, evaluation_time, horizon=1):
    """Freeze historical issue at each origin, score later matched outcomes.
    This is as-of replay, not proof forecasts were prospectively published.
    No re-selection using the evaluation outcome window.
    """
    end=instant(evaluation_time)
    origins=sorted(set(instant(x) for x in origins))
    if not origins or len(origins)>366 or any(o>end for o in origins):
        raise ValueError("bounded historical origins at or before evaluation time required")
    if any(floor_period(o,series.period)!=o for o in origins):
        raise ValueError("replay origins must align to UTC buckets")
    records=[]
    for origin in origins:
        for p in timeline(conn,series,origin,horizon):
            v=verify(conn,series,p,end)
            records.append({"issue":p,"outcome":v})
    matched=[r["outcome"] for r in records if r["outcome"]["state"]=="matched_reported_count"]
    intervals=[r["within_interval"] for r in matched if r["within_interval"] is not None]
    mae=mean(x["absolute_error"] for x in matched) if matched else None
    bmae=mean(x["baseline_error"] for x in matched) if matched else None
    return {"engine":VERSION,"kind":"historical_as_of_replay_not_prospective",
            "issued_windows":len(records),"matched":len(matched),
            "withheld":sum(r["outcome"]["state"]=="withheld" for r in records),
            "pending":sum(r["outcome"]["state"]=="pending" for r in records),
            "outcome_unavailable":sum(r["outcome"]["state"]=="outcome_unavailable" for r in records),
            "mae":mae,"baseline_mae":bmae,"relative_mae_improvement":None if not bmae else 1-mae/bmae,
            "interval_matches":len(intervals),"interval_coverage":mean(intervals) if intervals else None,
            "records":records}


def historical_profile(conn, series, origin):
    """Descriptive rarity across comparable observed aggregate buckets.
    Not the probability of an individual event, not unique-event identification.
    """
    rows,coverage=training(conn,series,origin)
    n=len(rows); positive=sum(r["count"]>0 for r in rows)
    frequency=positive/n if n else None
    rarity="insufficient_evidence"
    if n>=30 and coverage>=.8:
        rarity=("not_observed_in_sample" if not positive else "rare_in_sample" if frequency<.05
                else "uncommon_in_sample" if frequency<.25 else "common_in_sample")
    causes={}
    for r in rows:
        p=conn.execute("SELECT payload FROM observations WHERE hash=?",(r["hash"],)).fetchone()
        cause=json.loads(p["payload"])["documented_cause"]
        causes[cause]=causes.get(cause,0)+1
    return {"series":asdict(series),"origin":stamp(origin),"complete_buckets":n,
            "history_coverage":round(coverage,4),"positive_buckets":positive,"zero_buckets":n-positive,
            "positive_frequency":frequency,"rarity":rarity,"sample_total":sum(r["count"] for r in rows) if n else None,
            "single_positive_bucket":positive==1 if n>=30 and coverage>=.8 else None,
            "documented_cause_bucket_counts":causes,
            "note":"Descriptive frequency in comparable reported buckets only; unknown cause stays unknown."}
