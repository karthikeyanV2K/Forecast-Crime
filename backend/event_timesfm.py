"""Optional local TimesFM 2.5 benchmark, not a production dependency.

Only a user-provisioned, reviewed 2.5 checkpoint is accepted. No downloads,
no personal inputs, no model selection based on the later evaluation outcomes.
"""
from pathlib import Path
import os
from .event_replay import (instant, next_period, prev_period, floor_period, training,
                           timeline, verify, MAX_TARGETS)
from statistics import mean
import math

MODEL = "google/timesfm-2.5-200m-pytorch"
CONTEXT = 2048
HORIZON = 1024


def load_local(checkpoint):
    directory=Path(checkpoint)
    if not directory.is_dir() or not (directory/"model.safetensors").is_file() or not (directory/"config.json").is_file():
        raise ValueError("provide reviewed local TimesFM 2.5 checkpoint with config and weights")
    # Do not download anything on benchmark runner, even on an incomplete directory.
    os.environ["HF_HUB_OFFLINE"]="1"
    os.environ["TRANSFORMERS_OFFLINE"]="1"
    try:
        import timesfm
    except ImportError as exc:
        raise RuntimeError("optional TimesFM 2.5 runtime is not installed") from exc
    model=timesfm.TimesFM_2p5_200M_torch.from_pretrained(str(directory.resolve()),local_files_only=True)
    model.compile(timesfm.ForecastConfig(max_context=CONTEXT,max_horizon=HORIZON,normalize_inputs=True,
                                          use_continuous_quantile_head=True,fix_quantile_crossing=True))
    return model


def forecast_candidate(conn,series,origin,targets,model):
    """Account for publication delay: the model output starts after the last
    known count, not after the issuance time. Never interpolate missing counts.
    """
    origin=instant(origin);targets=[instant(t) for t in targets]
    if not targets or len(targets)>MAX_TARGETS or targets!=sorted(set(targets)):
        raise ValueError("bounded ordered distinct forecast targets required")
    if any(t<origin or t!=floor_period(t,series.period) for t in targets):
        raise ValueError("targets must be aligned and at/after issuance")
    rows,coverage=training(conn,series,origin)
    if not rows or coverage<.8:
        return {"state":"withheld_missing_history","predictions":None}
    contiguous=[rows[-1]]
    for r in reversed(rows[:-1]):
        if instant(r["start"]) != prev_period(instant(contiguous[-1]["start"]),series.period):
            break
        contiguous.append(r)
        if len(contiguous)>=CONTEXT:
            break
    contiguous.reverse()
    if len(contiguous)<(48 if series.period=="hour" else 12):
        return {"state":"withheld_short_contiguous_history","predictions":None}
    t=instant(contiguous[-1]["end"])
    steps={}
    for i in range(HORIZON):
        if t in targets:steps[t]=i
        if t>=targets[-1]:break
        t=next_period(t,series.period)
    if len(steps)!=len(targets):
        return {"state":"withheld_bridge_exceeds_model_horizon","predictions":None}
    horizon=1+max(steps.values())
    points,_=model.forecast(horizon=horizon,inputs=[[float(r["count"]) for r in contiguous]])
    raw=list(points[0])
    if len(raw)<horizon or any(not math.isfinite(float(x)) for x in raw[:horizon]):
        return {"state":"withheld_invalid_model_output","predictions":None}
    return {"state":"experimental","model":MODEL,"context_count":len(contiguous),
            "last_known_end":contiguous[-1]["end"],"bridge_steps":steps[targets[0]],
            "predictions":[round(max(0,float(raw[steps[t]])),4) for t in targets]}


def benchmark(conn,series,origins,evaluation_time,horizon,model):
    """Offline comparison of TimesFM candidate, frozen existing baseline and
    as-of-selected model on exactly the same matched windows; no promotion.
    """
    end=instant(evaluation_time); origins=sorted(set(instant(x) for x in origins))
    if not origins or len(origins)>60 or any(o>end for o in origins):
        raise ValueError("benchmark requires 1–60 past origins")
    records=[]; withheld=0
    for o in origins:
        forecasts=timeline(conn,series,o,horizon)
        if any(p["state"]!="issued" for p in forecasts):
            withheld+=len(forecasts);continue
        candidate=forecast_candidate(conn,series,o,[p["target"] for p in forecasts],model)
        if candidate["state"]!="experimental":
            withheld+=len(forecasts);continue
        for p,pred in zip(forecasts,candidate["predictions"]):
            v=verify(conn,series,p,end)
            if v["state"]!="matched_reported_count":continue
            records.append({"issue_id":p["id"],"observed":v["observed"],
                            "timesfm_expected":pred,"timesfm_error":abs(pred-v["observed"]),
                            "baseline_error":v["baseline_error"],"selected_model_error":v["absolute_error"]})
    return {"state":"experimental_benchmark","model":MODEL,"matched":len(records),"withheld":withheld,
            "unmatched":len(origins)*horizon-withheld-len(records),
            "timesfm_mae":mean(r["timesfm_error"] for r in records) if records else None,
            "baseline_mae":mean(r["baseline_error"] for r in records) if records else None,
            "selected_model_mae":mean(r["selected_model_error"] for r in records) if records else None,
            "records":records,"note":"Historical as-of experiment, not a live alert or prospective validation."}
