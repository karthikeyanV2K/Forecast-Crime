"""Rarity/specialty tier computation (analytical convention, not official)."""

RARITY_TIERS = ["unique", "rare", "uncommon", "common"]

# Thresholds chosen so all four tiers surface across typical area-level data.
# (count = occurrences of the same incident type within the baseline group)
RARITY_THRESHOLDS = [
    ("unique", lambda count, total: count <= 1),
    ("rare", lambda count, total: count <= 3 or (total > 0 and count / total < 0.02)),
    ("uncommon", lambda count, total: total > 0 and count / total < 0.15),
    ("common", lambda count, total: True),
]

BASELINES = ["area", "global", "country", "incident_type", "month"]


def compute_tier(count, total):
    if total <= 0 or count <= 0:
        return "common"
    if count <= 1:
        return "unique"
    share = count / total
    if count <= 3 or share < 0.02:
        return "rare"
    if share < 0.15:
        return "uncommon"
    return "common"


def _baseline_key(inc, baseline):
    if baseline == "global":
        return "global"
    val = inc.get(baseline)
    if val is None or val == "":
        # fall back to common grouping fields
        for fb in ("area", "country", "region"):
            v = inc.get(fb)
            if v not in (None, ""):
                return f"{baseline}:{v}"
        return "global"
    return f"{baseline}:{val}"


def compute_rarity(incidents, baseline="area"):
    """Return dict id->(tier, baseline_key)."""
    if baseline not in BASELINES and baseline not in ("area",):
        baseline = "area"
    from collections import Counter, defaultdict
    groups = defaultdict(list)
    for inc in incidents:
        key = _baseline_key(inc, baseline)
        groups[key].append(inc)
    result = {}
    for key, items in groups.items():
        total = len(items)
        type_counts = Counter(i.get("incident_type") for i in items)
        for inc in items:
            t = inc.get("incident_type")
            c = type_counts.get(t, 1)
            tier = compute_tier(c, total)
            result[inc.get("id")] = (tier, key)
    return result


TIER_SQL = (
    "CASE WHEN t.c <= 0 THEN 'common' WHEN r.c <= 1 THEN 'unique' "
    "WHEN r.c <= 3 OR CAST(r.c AS REAL) / t.c < 0.02 THEN 'rare' "
    "WHEN CAST(r.c AS REAL) / t.c < 0.15 THEN 'uncommon' ELSE 'common' END"
)


def apply_rarity_to_db(baseline="area"):
    """Recompute rarity tiers in SQL (scales to millions of rows)."""
    import db
    if baseline not in BASELINES:
        baseline = "area"
    conn = db.get_conn()
    try:
        if baseline == "global":
            total = conn.execute("SELECT COUNT(*) FROM incidents").fetchone()[0]
            conn.execute("DROP TABLE IF EXISTS temp._rtot")
            conn.execute("CREATE TEMP TABLE _rtot AS SELECT incident_type t, COUNT(*) c FROM incidents GROUP BY incident_type")
            conn.execute("CREATE INDEX temp.idx_rtot ON _rtot(t)")
            conn.execute(
                "UPDATE incidents SET rarity_tier = ("
                "SELECT CASE WHEN _rtot.c <= 1 THEN 'unique' "
                "WHEN _rtot.c <= 3 OR CAST(_rtot.c AS REAL) / ? < 0.02 THEN 'rare' "
                "WHEN CAST(_rtot.c AS REAL) / ? < 0.15 THEN 'uncommon' ELSE 'common' END "
                "FROM _rtot WHERE _rtot.t IS incidents.incident_type), rarity_baseline = 'global'",
                (total, total),
            )
        else:
            col = baseline if baseline in ("area", "country", "region", "month", "incident_type") else "area"
            conn.execute("DROP TABLE IF EXISTS temp._rar")
            conn.execute("DROP TABLE IF EXISTS temp._rtot")
            conn.execute(
                f"CREATE TEMP TABLE _rar AS SELECT {col} b, incident_type t, COUNT(*) c "
                f"FROM incidents GROUP BY {col}, incident_type"
            )
            conn.execute(f"CREATE TEMP TABLE _rtot AS SELECT {col} b, COUNT(*) c FROM incidents GROUP BY {col}")
            conn.execute("CREATE INDEX temp.idx_rar ON _rar(b, t)")
            conn.execute("CREATE INDEX temp.idx_rtot ON _rtot(b)")
            conn.execute(
                f"UPDATE incidents SET "
                f"rarity_tier = (SELECT {TIER_SQL} FROM _rar r JOIN _rtot t ON r.b IS t.b "
                f"WHERE r.b IS incidents.{col} AND r.t IS incidents.incident_type), "
                f"rarity_baseline = (SELECT CASE WHEN r.b IS NULL OR r.b = '' THEN '{col}:global' "
                f"ELSE '{col}:' || r.b END FROM _rar r "
                f"WHERE r.b IS incidents.{col} AND r.t IS incidents.incident_type) "
                f"WHERE EXISTS (SELECT 1 FROM _rar r WHERE r.b IS incidents.{col} AND r.t IS incidents.incident_type)"
            )
        conn.commit()
        n = conn.execute("SELECT COUNT(*) FROM incidents").fetchone()[0]
    finally:
        conn.close()
    return n
