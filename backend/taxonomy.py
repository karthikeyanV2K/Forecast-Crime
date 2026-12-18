"""Canonical crime/incident taxonomy based on UNODC ICCS (research-derived).

ICCS is the normative spine. NIBRS/national codes are crosswalks stored separately.
Cause/context/motive are ICCS disaggregating variables (non-mutually-exclusive).
Rarity and severity are analytical constructs, not official classes.
"""

# ICCS Level 1 sections (canonical crime categories)
ICCS_LEVEL1 = [
    ("C01", "Acts leading to death or intending to cause death"),
    ("C02", "Acts leading to harm or intending to cause harm (non-sexual)"),
    ("C03", "Injurious acts of a sexual nature"),
    ("C04", "Acts against property involving violence or threat (robbery)"),
    ("C05", "Acts against property only"),
    ("C06", "Acts involving controlled drugs or psychoactive substances"),
    ("C07", "Acts involving fraud, deception or corruption"),
    ("C08", "Acts against public order, authority and provisions of the State"),
    ("C09", "Acts against public safety and state security"),
    ("C10", "Acts against the natural environment"),
    ("C11", "Other criminal acts not elsewhere classified"),
]

ICCS_LABEL = {c: l for c, l in ICCS_LEVEL1}

# event types (not all are crimes)
EVENT_TYPES = ["crime", "protest", "strike", "riot", "civil_unrest", "assembly", "mixed"]

# cause primary labels (ICCS motive/context based)
CAUSE_PRIMARY = ["economic", "social", "political", "domestic", "organized", "environmental", "other", "unknown"]

# context tags (non-mutually-exclusive)
CONTEXT_TAGS = [
    "organized_crime", "gang", "corporate", "intimate_partner", "family",
    "terrorism", "civil_unrest", "cyber", "hate", "gender_based",
    "interpersonal", "illicit_gain", "political_agenda",
]

# motive labels
MOTIVES = ["illicit_gain", "hate", "gender_based", "interpersonal_conflict",
           "political_agenda", "other", "unknown", "not_applicable"]

# severity scale S0..S5
SEVERITY_LEVELS = ["S0", "S1", "S2", "S3", "S4", "S5"]
SEVERITY_SCORE = {"S0": 0, "S1": 1, "S2": 2, "S3": 3, "S4": 4, "S5": 5}
SEVERITY_LABEL = {
    "S0": "No harm / non-criminal",
    "S1": "Low",
    "S2": "Moderate",
    "S3": "Serious",
    "S4": "Severe",
    "S5": "Extreme / catastrophic",
}

# rarity tiers (analytical)
RARITY_TIERS = ["unique", "rare", "uncommon", "common"]

# keyword -> ICCS category mapping (best-effort; replace with code-level crosswalk in production)
KEYWORD_TO_ICCS = {
    "homicide": "C01", "murder": "C01", "manslaughter": "C01", "killing": "C01",
    "assault": "C02", "battery": "C02", "kidnap": "C02", "abduction": "C02",
    "intimidation": "C02", "threat": "C02",
    "rape": "C03", "sexual": "C03", "molestation": "C03", "exploitation": "C03",
    "robbery": "C04",
    "theft": "C05", "burglary": "C05", "larceny": "C05", "vandalism": "C05",
    "arson": "C05", "damage": "C05", "stolen": "C05", "motor vehicle theft": "C05",
    "drug": "C06", "narcotic": "C06", "substance": "C06",
    "fraud": "C07", "scam": "C07", "deception": "C07", "corruption": "C07",
    "bribery": "C07", "embezzlement": "C07", "forgery": "C07", "extortion": "C07",
    "money laundering": "C07",
    "weapon": "C08", "gun": "C08", "prostitution": "C08", "gambling": "C08",
    "public order": "C08", "disorderly": "C08",
    "espionage": "C09", "terrorism": "C09", "cyber": "C09", "sabotage": "C09",
    "national security": "C09",
    "environment": "C10", "wildlife": "C10", "pollution": "C10", "poaching": "C10",
    "protest": "C08", "demonstration": "C08", "riot": "C08", "strike": "C08",
    "civil unrest": "C09",
}

# cause keyword hints
CAUSE_HINTS = {
    "economic": ["theft", "robbery", "burglary", "fraud", "scam", "extortion", "embezzlement"],
    "social": ["assault", "hate", "gender", "interpersonal", "gang"],
    "political": ["protest", "riot", "strike", "terrorism", "civil unrest", "political"],
    "domestic": ["domestic", "family", "intimate", "partner"],
    "organized": ["organized", "gang", "cartel", "syndicate", "trafficking"],
    "environmental": ["environment", "wildlife", "pollution", "poaching"],
}


def classify_iccs(incident_type, text=""):
    t = (incident_type or "").lower() + " " + (text or "").lower()
    for kw, code in KEYWORD_TO_ICCS.items():
        if kw in t:
            return code
    return "C11"


def infer_cause(incident_type, context_tags=None):
    t = (incident_type or "").lower()
    tags = context_tags or []
    primary = "unknown"
    for cause, kws in CAUSE_HINTS.items():
        if any(k in t for k in kws):
            primary = cause
            break
    # context overrides
    if "terrorism" in tags or "political_agenda" in tags:
        primary = "political"
    if "organized_crime" in tags or "gang" in tags:
        primary = "organized"
    if "intimate_partner" in tags or "family" in tags:
        primary = "domestic"
    if "illicit_gain" in tags:
        primary = "economic"
    if primary == "unknown":
        primary = "other"
    return primary


def infer_context_tags(incident_type, text=""):
    t = (incident_type or "").lower() + " " + (text or "").lower()
    tags = []
    if any(k in t for k in ["organized", "gang", "cartel", "syndicate"]):
        tags.append("organized_crime")
    if "gang" in t:
        tags.append("gang")
    if any(k in t for k in ["corporate", "company", "business"]):
        tags.append("corporate")
    if any(k in t for k in ["domestic", "family", "partner", "spouse"]):
        tags.append("intimate_partner")
    if any(k in t for k in ["terror", "bomb", "attack"]):
        tags.append("terrorism")
    if any(k in t for k in ["protest", "riot", "unrest", "demonstration"]):
        tags.append("civil_unrest")
    if any(k in t for k in ["cyber", "hack", "online", "digital"]):
        tags.append("cyber")
    if any(k in t for k in ["hate", "bias", "racist", "religious"]):
        tags.append("hate")
    if any(k in t for k in ["gender", "sexual", "woman"]):
        tags.append("gender_based")
    if any(k in t for k in ["theft", "robbery", "fraud", "scam"]):
        tags.append("illicit_gain")
    if any(k in t for k in ["protest", "riot", "strike", "political"]):
        tags.append("political_agenda")
    return sorted(set(tags))


def infer_motive(incident_type, text=""):
    t = (incident_type or "").lower() + " " + (text or "").lower()
    if any(k in t for k in ["hate", "bias", "racist"]):
        return "hate"
    if any(k in t for k in ["gender", "sexual"]):
        return "gender_based"
    if any(k in t for k in ["theft", "robbery", "fraud", "scam", "extortion"]):
        return "illicit_gain"
    if any(k in t for k in ["protest", "riot", "strike", "political", "terror"]):
        return "political_agenda"
    if any(k in t for k in ["assault", "battery", "threat"]):
        return "interpersonal_conflict"
    return "unknown"


def severity_from_type(incident_type, deaths=0, injured=0):
    t = (incident_type or "").lower()
    if deaths and deaths >= 5:
        return "S5"
    if deaths and deaths >= 1:
        return "S4"
    if any(k in t for k in ["rape", "sexual assault", "child", "kidnap", "abduction"]):
        return "S4" if injured else "S3"
    if any(k in t for k in ["homicide", "murder", "manslaughter", "terrorism", "bomb"]):
        return "S4"
    if any(k in t for k in ["robbery", "assault", "arson", "weapon", "gun"]):
        return "S3" if injured else "S2"
    if any(k in t for k in ["theft", "burglary", "vandalism", "fraud", "drug"]):
        return "S2" if injured else "S1"
    if any(k in t for k in ["protest", "strike", "demonstration", "assembly"]):
        return "S1"
    return "S1"


def event_type_from_incident(incident_type):
    t = (incident_type or "").lower()
    if "strike" in t:
        return "strike"
    if "riot" in t:
        return "riot"
    if "protest" in t or "demonstration" in t or "assembly" in t or "march" in t:
        return "protest"
    if "civil unrest" in t or "unrest" in t:
        return "civil_unrest"
    return "crime"
