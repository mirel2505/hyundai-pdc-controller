"""Direct multi-horizon conditional forecasts with archived weather inputs.

Prediction of hourly room means under historical operating behavior, not a
simulation of changed equipment settings. No future realized weather features.
"""
from collections import defaultdict
from math import isfinite,sqrt
from statistics import mean
from .climate_features import select as select_climate

HOUR=3600
HORIZONS=(1,3,6,12,24)
MAX_HOURS=720

def finite(x):
    return type(x) in (int,float) and isfinite(x)

def solve(a,b):
    """Small dense linear system, partial pivoting."""
    n=len(b)
    m=[list(row)+[v] for row,v in zip(a,b)]
    for i in range(n):
        k=max(range(i,n),key=lambda j:abs(m[j][i]))
        if abs(m[k][i])<1e-12:
            return None
        m[i],m[k]=m[k],m[i]
        p=m[i][i]
        m[i]=[x/p for x in m[i]]
        for j in range(n):
            if j==i: continue
            p=m[j][i]
            m[j]=[x-p*y for x,y in zip(m[j],m[i])]
    v=[r[-1] for r in m]
    return v if all(finite(x) for x in v) else None

def _fit(rows):
    x=[r[1] for r in rows];y=[r[2] for r in rows]
    n=len(x[0])
    mu=[mean(v[k] for v in x) for k in range(n)]
    sd=[max(.001,sqrt(mean((v[k]-mu[k])**2 for v in x))) for k in range(n)]
    z=[[(v[k]-mu[k])/sd[k] for k in range(n)] for v in x]
    ym=mean(y)
    a=[[mean(v[i]*v[j] for v in z)+(.05 if i==j else 0) for j in range(n)] for i in range(n)]
    b=[mean(v[i]*(t-ym) for v,t in zip(z,y)) for i in range(n)]
    beta=solve(a,b)
    return (mu,sd,ym,beta,[(min(v[k] for v in x),max(v[k] for v in x)) for k in range(n)]) if beta else None

def predict(model,x):
    if model is None: return None
    mu,sd,ym,beta,bounds=model
    if any(not finite(v) or not lo-1e-9<=v<=hi+1e-9 for v,(lo,hi) in zip(x,bounds)):
        return None
    v=ym+sum(b*(t-m)/s for b,t,m,s in zip(beta,x,mu,sd))
    return v if finite(v) else None

def _score(model,rows):
    values=[(r,p) for r in rows if (p:=predict(model,r[1])) is not None]
    if len(values)<max(16,.8*len(rows)):
        return None
    return {"count":len(values),"mae_c":mean(abs(r[2]-p) for r,p in values),
            "persistence_mae_c":mean(abs(r[2]) for r,_ in values),
            "trend_mae_c":mean(abs(r[2]-r[3]) for r,_ in values)}

def observations(report):
    """Use a new report from every configured room sensor, not a repeated value.
    Hourly held-state mean is a descriptive target, not a physical sensor average.
    """
    if report.get("configuration_changed") or any(v.get("events") or v.get("observed_changes") for v in report.get("hydraulics",{}).values()):
        return {}
    obs=report.get("thermal_observation",{})
    if obs.get("version")!=1:
        return {}
    flagged={rid for a in report.get("diagnostics",{}).values() for rid in a.get("sensor_quality",{})}
    start=report["start"]
    result={}
    for rid,v in obs.get("rooms",{}).items():
        if rid in flagged or v.get("sensor_conflict"): continue
        reports=v.get("report_times",{})
        if not reports or not all(any(finite(t) and start<=t<start+HOUR for t in s.get("reports",[])) for s in reports.values()):
            continue
        room=report.get("rooms",{}).get(rid,{})
        stats=room.get("heating",{})
        if stats.get("count",0)<11 or not finite(stats.get("mean")) or not finite(stats.get("target_c")):
            continue
        context=report.get("advanced_context",{}).get(rid,{})
        if context.get("window_open",{}).get("open_observed") is True:
            continue
        result[rid]={"temp":stats["mean"],"target":stats["target_c"],"name":room.get("name",rid)}
    return result

def analyze(reports,now):
    rows=sorted(reports,key=lambda r:r["start"])[-MAX_HOURS:]
    by_time={r["start"]:r for r in rows}
    obs={t:observations(r) for t,r in by_time.items()}
    keys=defaultdict(list)
    candidates={}
    for t,r in by_time.items():
        epoch=r.get("epoch")
        f=r.get("weather_forecast")
        if not isinstance(f,dict) or not finite(f.get("issued_at")) or not t<=f["issued_at"]<t+HOUR:
            continue
        points=f.get("points",{})
        for rid,v in obs[t].items():
            old=obs.get(t-3*HOUR,{}).get(rid)
            if old is None or any(by_time.get(t-i*HOUR,{}).get("epoch")!=epoch or rid not in obs.get(t-i*HOUR,{}) for i in (1,2,3)):
                continue
            trend=(v["temp"]-old["temp"])/3
            # Explicitly forecast the behavior seen under unchanged configuration,
            # not the effect of a proposed change.
            for h in HORIZONS:
                future=[points.get(str(t+i*HOUR)) for i in range(1,h+1)]
                if not all(finite(x) for x in future):
                    continue
                x=[v["temp"]-v["target"],trend,mean(future)-v["temp"]]
                key=(epoch,rid,f.get("entity_id"),h)
                candidates[key]=(t,x,v)
                # All future measured targets are labels only, not features.
                seq=[obs.get(t+i*HOUR,{}).get(rid) for i in range(1,h+1)]
                if any(q is None for q in seq) or any(by_time.get(t+i*HOUR,{}).get("epoch")!=epoch for i in range(1,h+1)):
                    continue
                y=seq[-1]["temp"]-v["temp"]
                keys[key].append((t,x,y,trend*h))
    out=[]
    latest=int(now)//HOUR*HOUR-HOUR
    for key,(t,x,v) in candidates.items():
        if t!=latest: continue
        epoch,rid,eid,h=key
        records=keys.get(key,[])
        item={"room":v["name"],"room_id":rid,"epoch":epoch,"weather_entity":eid,"horizon_h":h,"eligible_examples":len(records),"status":"collecting","advisory_only":True}
        out.append(item)
        if len(records)<120 or records[-1][0]-records[0][0]<7*24*HOUR:
            continue
        n=len(records)
        b1,b2=records[int(.6*n)][0],records[int(.8*n)][0]
        # Labels in train/validation must end before subsequent split starts.
        train=[q for q in records if q[0]+h*HOUR<b1-3*HOUR]
        valid=[q for q in records if q[0]>=b1 and q[0]+h*HOUR<b2-3*HOUR]
        test=[q for q in records if q[0]>=b2]
        if len(train)<48 or len(valid)<16 or len(test)<16: continue
        model=_fit(train)
        vs,ts=_score(model,valid),_score(model,test)
        selected=select_climate(by_time,train,valid,test,t,x,model,_fit,predict)
        if selected:
            model,x=selected["model"],selected["x"]
            vs,ts=selected["validation"],selected["test"]
            item["climate_features"]={"group":selected["group"],"fields":selected["features"],
                                      "validation":vs,"test":ts}
        else:
            item["climate_features"]={"status":"not_validated_or_unavailable"}
        if not vs or not ts:
            item["status"]="out_of_domain";continue
        item["test"]=ts
        def passes(s):
            b=min(s["persistence_mae_c"],s["trend_mae_c"])
            return b>.02 and s["mae_c"]<=.3 and s["mae_c"]<=.9*b
        if not passes(vs) or not passes(ts):
            item["status"]="not_validated";continue
        item["status"]="holdout_passed"
        delta=predict(model,x)
        if delta is not None and abs(delta)<=max(2,.5*h):
            item["conditional_temperature_c"]=v["temp"]+delta
            item["target_hour_start"]=t+h*HOUR
            item["issued_from_hour"]=t
    return out
