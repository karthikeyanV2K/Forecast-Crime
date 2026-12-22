"""Lag-aware city-hour candidate selection; no prospective accuracy is inferred.

Fixed candidates, separate selection and holdout days, no data with occurrence
dates newer than the simulated publication cutoff. Expensive candidates run
only on city vectors (not thousands of sparse cells).
"""
from datetime import timedelta
from threading import Lock
import numpy as np
from threadpoolctl import threadpool_limits
from scipy.optimize import minimize
from sklearn.linear_model import PoissonRegressor
from sklearn.ensemble import HistGradientBoostingRegressor

VERSION = "lagged-city-hour-count-v3"
CANDIDATES = ("mean", "weekday", "recency", "poisson", "negative_binomial", "gradient_boosted_poisson")
MIN_TRAIN, MAX_TRAIN = 42, 180
_MODEL_LOCK = Lock()
VALIDATION_DAYS, HOLDOUT_DAYS = 7, 7


def features(days, origin):
    # Calendar-only features available at issuance; dates may be nonconsecutive.
    return np.asarray([[int(h == j) for j in range(24)] +
                       [int(d.weekday() == j) for j in range(7)] +
                       [(d-origin).days/180] for d in days for h in range(24)], dtype=float)


def predictions(train, targets, vector, candidates=CANDIDATES):
    y = np.asarray([vector(d) for d in train], dtype=float)
    baseline = y.mean(axis=0)
    if y.shape != (len(train),24) or not np.isfinite(y).all() or (y < 0).any():
        raise ValueError("invalid complete count vectors")
    answer = {}
    if "mean" in candidates:
        answer["mean"] = np.tile(baseline, (len(targets),1))
    if "weekday" in candidates:
        answer["weekday"] = np.array([y[[d.weekday()==t.weekday() for d in train]].mean(axis=0) if any(d.weekday()==t.weekday() for d in train) else baseline for t in targets])
    if "recency" in candidates:
        answer["recency"] = np.tile(np.average(y,axis=0,weights=[2**(-(train[-1]-d).days/28) for d in train]),(len(targets),1))
    if not any(y.ravel()):
        return {c:np.zeros((len(targets),24)) for c in candidates}
    advanced = set(candidates) & {"poisson","negative_binomial","gradient_boosted_poisson"}
    if not advanced:
        return answer
    x, xp = features(train,train[0]), features(targets,train[0])
    flat = y.ravel()
    with _MODEL_LOCK, threadpool_limits(limits=1):
        if advanced & {"poisson","negative_binomial"}:
            poisson = PoissonRegressor(alpha=.05,max_iter=100).fit(x,flat)
            if "poisson" in candidates:
                answer["poisson"] = poisson.predict(xp).reshape((-1,24))
            if "negative_binomial" in candidates:
                mu = poisson.predict(x)
                # Training-only method-of-moments overdispersion; fixed alpha.
                dispersion = max(.001,min(10.,float(np.sum((flat-mu)**2-mu)/max(1e-9,np.sum(mu**2)))))
                xx, zz = np.column_stack((np.ones(len(x)), x)), np.column_stack((np.ones(len(xp)),xp))
                def objective(beta):
                    raw=xx@beta; eta=np.clip(raw,-15,15); m=np.exp(eta)
                    loss=np.mean((flat+1/dispersion)*np.log1p(dispersion*m)-flat*eta)+.025*np.sum(beta[1:]**2)
                    grad=xx.T@(((m-flat)/(1+dispersion*m))*(abs(raw)<15))/len(flat)
                    grad[1:]+=.05*beta[1:]
                    return loss,grad
                opt=minimize(objective,np.r_[poisson.intercept_,poisson.coef_],jac=True,method="L-BFGS-B",
                             bounds=[(-10,10)]*xx.shape[1], options={"maxiter":80})
                if opt.success:
                    answer["negative_binomial"]=np.exp(np.clip(zz@opt.x,-15,15)).reshape((-1,24))
        if "gradient_boosted_poisson" in candidates:
            model=HistGradientBoostingRegressor(loss="poisson",max_iter=35,max_leaf_nodes=12,
                                               min_samples_leaf=20,early_stopping=False,random_state=0)
            answer["gradient_boosted_poisson"]=model.fit(x,flat).predict(xp).reshape((-1,24))
    return {k:v for k,v in answer.items() if np.isfinite(v).all() and (v>=0).all()}


def benchmark(days,target,vector,lag,predictor=predictions):
    days=sorted(set(days))
    if len(days)<MIN_TRAIN+2*lag+VALIDATION_DAYS+HOLDOUT_DAYS+2:
        raise ValueError("insufficient lag-matched selection and holdout history")
    holdout=days[-HOLDOUT_DAYS:]
    # The outcomes used for selection must themselves have been available
    # under the assumed lag before the first holdout target was issued.
    selection=[d for d in days if d<holdout[0]-timedelta(days=lag+1)][-VALIDATION_DAYS:]
    if len(selection)!=VALIDATION_DAYS:raise ValueError("short validation block")
    def block(ts,candidates):
        # One frozen fit per seven-day block, conservative oldest-target cutoff.
        train=[d for d in days if d<ts[0]-timedelta(days=lag+1)][-MAX_TRAIN:]
        if len(train)<MIN_TRAIN:raise ValueError("short training block")
        preds=predictor(train,ts,vector,candidates)
        actual=np.asarray([vector(d) for d in ts],dtype=float)
        errors={k:float(np.mean(abs(v-actual))) for k,v in preds.items()}
        return preds,actual,errors,len(train)
    _,_,validation,_=block(selection,CANDIDATES)
    chosen=min(validation,key=lambda k:(validation[k],CANDIDATES.index(k)))
    held,actual,holdout_scores,_=block(holdout,tuple(dict.fromkeys(("mean",chosen))))
    # Selection stays frozen even if holdout underperforms; report that result.
    train=[d for d in days if d<target-timedelta(days=lag+1)][-MAX_TRAIN:]
    if len(train)<MIN_TRAIN:raise ValueError("short final training")
    final=predictor(train,[target],vector,tuple(dict.fromkeys(("mean",chosen))))
    if chosen not in final or chosen not in held:
        raise ValueError("selected candidate could not be fitted")
    def rounded(a):return [round(float(x),3) for x in a]
    return {"expected":rounded(final[chosen][0]),"baseline":rounded(final["mean"][0]),
            "selected":chosen,"model":VERSION,"training_days":len(train),
            "validation_mae":{k:round(v,4) for k,v in validation.items()},
            "holdout_mae":{k:round(v,4) for k,v in holdout_scores.items()},
            "validation_days":len(selection),"holdout_days":len(holdout),
            "selection_through":selection[-1].isoformat(),"holdout_through":holdout[-1].isoformat(),
            "replay":[{"target":f"{d.isoformat()}T{h:02d}:00:00","expected":round(float(held[chosen][i,h]),3),"observed":int(actual[i,h])}
                      for i,d in enumerate(holdout) for h in range(24)]}
