"""Native monthly crime-statistics series from the French Ministry of the Interior (SSMSI).

The publisher's adjusted (CVS-CJO) indicators are statistical estimates, not
raw counts. Never spread monthly values across days, hours or map cells.
"""
import csv
import io
import json
import re
from datetime import date, datetime, timezone
from statistics import mean
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from forecast_intervals import band
from forecast_learning import scores

SLUG = "service-statistique-ministeriel-de-la-securite-interieure-base-des-series-chronologiques"
PAGE = "https://www.data.gouv.fr/datasets/" + SLUG
API = "https://www.data.gouv.fr/api/1/datasets/" + SLUG + "/"
CSV_ID = "631cff69-f0da-4890-b4fc-97aeada1476f"
LICENSE = "Licence Ouverte / Open Licence 2.0 (lov2)"
MAX_BYTES = 24_000_000
MAX_ROWS = 100_000
MAX_HORIZON = 6
TRAIN = 36
GATE = 12
CAL = 28
MODEL = "monthly-lagged-baseline-gate-v1"

# Exact provider series title, detail, unit, and adjustment state. No implicit
# joining or aggregation of indicators with different denominators.
SERIES = {
    "fr-monthly-burglary": ("Residential burglary", "Cambriolages de logement (résidences principales et secondaires) enregistrés par les services de sécurité (Données mensuelles - CVS-CJO)", "Série CVS-CJO", "Infractions", True),
    "fr-monthly-property-damage": ("Property damage", "Destructions et dégradations volontaires (ensemble) enregistrées par les services de sécurité (Données mensuelles - CVS-CJO)", "Série CVS-CJO", "Infractions", True),
    "fr-monthly-vehicle-theft": ("Vehicle theft", "Vols de véhicule enregistrés par les services de sécurité (Données mensuelles - CVS-CJO)", "Série CVS-CJO", "Véhicules", True),
    "fr-monthly-nonviolent-theft": ("Nonviolent theft", "Vols sans violence enregistrés par les services de sécurité (Données mensuelles - CVS-CJO)", "Série CVS-CJO", "Victimes", True),
    "fr-monthly-fraud": ("Fraud and payment fraud", "Escroqueries et les fraudes aux moyens de paiements enregistrées par les services de sécurité (Données mensuelles - CVS-CJO)", "Série CVS-CJO", "Victimes", True),
    "fr-monthly-domestic-violence": ("Domestic physical violence", "Violences physiques enregistrées par les services de sécurité (Données mensuelles - CVS-CJO)", "Violences physiques intrafamiliales", "Victimes", True),
    "fr-monthly-other-violence": ("Physical violence outside family", "Violences physiques enregistrées par les services de sécurité (Données mensuelles - CVS-CJO)", "Violences physiques hors du cadre familial", "Victimes", True),
    "fr-monthly-homicide": ("Homicide", "Homicides enregistrés par les services de sécurité", "Non Renseigné", "Victimes", False),
}
_UNIT_EN = {"Infractions":"offences", "Véhicules":"vehicles", "Victimes":"victims"}
_REQUIRED = {"Valeurs","Unite_temps","Titre","SourceGraphique","Zone_geographique",
             "Champ","Periodicite","Unite_de_compte","Detail_complementaire","Statistique",
             "Nomenclature","Declinaison","Ordonnees"}

def _get(url, limit, media):
    with urlopen(Request(url, headers={"Accept":media,"User-Agent":"Forecast-Crime/1.0"}), timeout=45) as r:
        data=r.read(limit+1)
    if not data or len(data)>limit:
        raise ValueError("SSMSI download cap")
    return data

def download():
    info=json.loads(_get(API,750_000,"application/json"))
    if info.get("license")!="lov2":
        raise ValueError("SSMSI licence changed")
    resources=[r for r in info.get("resources",[]) if r.get("id")==CSV_ID and r.get("format")=="csv"]
    if len(resources)!=1:
        raise ValueError("SSMSI CSV resource identity changed")
    url=resources[0].get("url","")
    split=urlsplit(url)
    if split.scheme!="https" or split.netloc!="static.data.gouv.fr" or not split.path.startswith("/resources/"+SLUG+"/"+CSV_ID+"/"):
        raise ValueError("SSMSI source URL changed")
    if not isinstance(resources[0].get("filesize"),int) or not 0<resources[0]["filesize"]<=MAX_BYTES:
        raise ValueError("SSMSI advertised source size invalid")
    raw=_get(url,MAX_BYTES,"text/csv")
    if len(raw)!=resources[0]["filesize"]:
        raise ValueError("SSMSI size does not match published metadata")
    return raw

def month_idx(d):
    return d.year*12+d.month-1

def month_date(idx):
    y,m=divmod(idx,12)
    return date(y,m+1,1)

def parse(raw):
    if not raw or len(raw)>MAX_BYTES:
        raise ValueError("SSMSI row source cap")
    try:
        text=raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text=raw.decode("cp1252")
    reader=csv.DictReader(io.StringIO(text), delimiter=";")
    if not _REQUIRED.issubset(reader.fieldnames or []):
        raise ValueError("SSMSI headers changed")
    matching={(v[1],v[2],v[3]):k for k,v in SERIES.items()}
    data={key:{} for key in SERIES}
    for i,row in enumerate(reader):
        if i>=MAX_ROWS:
            raise ValueError("SSMSI row cap")
        if (row.get("Periodicite")!="Mensuelle" or row.get("Zone_geographique")!="France" or row.get("Champ")!="France"
            or row.get("Statistique")!="Nombre" or row.get("Nomenclature")!="Non Renseigné"
            or row.get("Declinaison")!="Non Renseigné" or not row.get("SourceGraphique","").startswith("SSMSI,")):
            continue
        key=matching.get((row.get("Titre"),row.get("Detail_complementaire"),row.get("Unite_de_compte")))
        if key is None:continue
        expected_order={"Infractions":"Nombre d'infractions","Véhicules":"Nombre de véhicules","Victimes":"Nombre de victimes"}[SERIES[key][3]]
        if row.get("Ordonnees")!=expected_order:raise ValueError("SSMSI source unit changed")
        match=re.fullmatch(r"(\d{4})M(0[1-9]|1[0-2])",row.get("Unite_temps",""))
        if not match: raise ValueError("invalid SSMSI month")
        d=date(int(match[1]),int(match[2]),1)
        if d in data[key]: raise ValueError("duplicate SSMSI monthly observation")
        value=row.get("Valeurs","")
        if not re.fullmatch(r"\d{1,10}",value):
            raise ValueError("non-integer or unknown selected SSMSI count")
        data[key][d]=int(value)
    if any(not rows for rows in data.values()):
        raise ValueError("SSMSI expected series absent")
    return data

def fetch():
    return parse(download())

def _track(train,target):
    baseline=next(v for d,v in train if d==month_date(month_idx(target)-12))
    return {"seasonal_naive":baseline,"lagged_mean3":mean(v for _,v in train[-3:]),"lagged_mean12":mean(v for _,v in train[-12:])}

def fit(counts,target):
    last=max(counts)
    horizon=month_idx(target)-month_idx(last)
    if not 1<=horizon<=MAX_HORIZON:
        raise ValueError("SSMSI monthly coverage stale")
    gap=horizon-1
    # A contiguous trailing series is required; no fill for missing months.
    ds=[last]
    while month_date(month_idx(ds[0])-1) in counts:
        ds.insert(0,month_date(month_idx(ds[0])-1))
    if len(ds)<TRAIN+gap+2*GATE:
        raise ValueError("SSMSI monthly history too short")
    rows=[(d,counts[d]) for d in ds]
    replays=[]
    for i in range(TRAIN+gap,len(rows)):
        d,observed=rows[i]
        replays.append((d,observed,_track(rows[i-gap-TRAIN:i-gap],d)))
    # Distinct selection and promotion gates, with a gap before calibration
    # to avoid using unavailable observations for the gate at issuance.
    calibration=replays[-CAL:] if len(replays)>=2*GATE+CAL+gap else []
    gate=replays[-2*GATE-CAL-gap:-CAL-gap] if calibration else replays[-2*GATE:]
    selection,holdout=gate[:GATE],gate[GATE:]
    def mae(observations,key):
        return mean(abs(a-p[key]) for _,a,p in observations)
    candidate=min(("lagged_mean3","lagged_mean12"),key=lambda k:mae(selection,k))
    baseline_mae=mae(holdout,"seasonal_naive")
    candidate_mae=mae(holdout,candidate)
    chosen=candidate if candidate_mae<baseline_mae else "seasonal_naive"
    values=_track(rows[-TRAIN:],target)
    raw=values["seasonal_naive"]
    prediction=values[chosen]
    interval=band([abs(a-p[chosen]) for _,a,p in calibration],"monthly_abs_residual")
    if interval:
        interval["calibration_months"]=interval.pop("calibration_days")
        interval["qualification"]="retrospective monthly lag-matched residual band; prospective coverage and historical revision vintages unverified"
    return {"model":MODEL,"selected_model":chosen,"candidate_model":candidate,
            "raw_expected":round(raw,2),"expected":round(prediction,2),"correction":round(prediction-raw,2),
            "training_months":TRAIN,"backtest_months":len(holdout),"selection_months":len(selection),
            "assumed_horizon_months":horizon,"baseline_mae":round(baseline_mae,2),
            "candidate_mae":round(candidate_mae,2),
            "recent_backtest":[{"target":d.isoformat(),"expected":round(p[chosen],2),"observed":a,"error":round(a-p[chosen],2)} for d,a,p in holdout],
            **({"interval":interval} if interval else {}),
            "comparison_kind":"monthly lag-matched retrospective gate; reported-series revision vintages unverified; prospective scoring separate"}

def _prospective(issued):
    result=scores(issued,daily=True,minimum_days=12)
    for k,new in (("matched_days","matched_months"),("interval_matched_days","interval_matched_months"),
                  ("interval_covered_days","interval_covered_months"),("interval_day_coverage","interval_month_coverage")):
        if k in result:result[new]=result.pop(k)
    result["comparison_kind"]="prospective issued monthly estimates vs later published monthly indicators; revisions possible"
    return result

def update(key,old,now,counts):
    category,_,_,unit,adjusted=SERIES[key]
    base={"name":"France","country":"France","country_code":"FR","frequency":"monthly",
          "timezone":"Europe/Paris","category":category,"source_url":PAGE,"source_release_frequency":"monthly",
          "dataset":SLUG,"source_license":LICENSE,"count_unit":_UNIT_EN[unit]+" — seasonally/calendar-adjusted indicator" if adjusted else "reported "+_UNIT_EN[unit],
          "source_note":"Source: SSMSI (France), monthly series. "+("CVS-CJO adjusted values, not raw incident counts; " if adjusted else "")+"Not day, hour, or location-level data."}
    try:
        if counts is None: raise ValueError("SSMSI monthly source unavailable")
        this_month=now.astimezone(ZoneInfo("Europe/Paris")).date().replace(day=1)
        target=month_date(month_idx(this_month)+1)
        counts={d:v for d,v in counts.items() if d<this_month}
        metrics=fit(counts,target)
        issued=[dict(i) for i in old.get("issued",[])]
        for i in issued:
            d=date.fromisoformat(i["target"])
            if d in counts:
                i["observed"]=counts[d]
                i["error"]=round(counts[d]-i["expected"],2)
        if not any(i["target"]==target.isoformat() for i in issued):
            issued.append({"target":target.isoformat(),"expected":metrics["expected"],"raw_expected":metrics["raw_expected"],
                           "correction":metrics["correction"],"issued_at":now.isoformat(),"model":MODEL,
                           "selected_model":metrics["selected_model"],"observed":None,"error":None,
                           **({"interval":metrics["interval"]} if "interval" in metrics else {})})
        current=next(i for i in issued if i["target"]==target.isoformat())
        return {**base,"state":"forecast_available","through":max(counts).isoformat(),"trained_at":now.isoformat(),
                "source_history_start":min(counts).isoformat(),"source_history_end":max(counts).isoformat(),"source_observations":len(counts),
                "target":target.isoformat(),"forecast":current,"metrics":metrics,"issued":issued[-36:],
                "prospective":_prospective(issued[-36:])}
    except (ValueError,KeyError,TypeError,OverflowError):
        retained={k:v for k,v in old.items() if k in ("through","trained_at","target","forecast","metrics","issued","prospective","source_history_start","source_history_end","source_observations")}
        return {**base,**retained,"state":"retained_after_error" if retained.get("forecast") else "insufficient_or_unavailable",
                "reason":"Official monthly series unavailable, stale or incomplete; no new forecast issued"}

def refresh(old,now=None,fetch=fetch):
    now=now or datetime.now(timezone.utc)
    try:
        data=fetch()
    except (ValueError,KeyError,TypeError,OverflowError,OSError,TimeoutError):
        data={}
    return {key:update(key,old.get(key,{}),now,data.get(key)) for key in SERIES}
