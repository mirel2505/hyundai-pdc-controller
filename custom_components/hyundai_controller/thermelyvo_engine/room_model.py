"""Conservative retrospective lag selection and one-hour conditional forecasts.

Only completed RC3 hourly observations. Features are associations, not physical
heat-loss or inertia constants. No future inputs or automatic equipment writes.
"""
from collections import defaultdict
from math import isfinite, sqrt
from statistics import mean, median

HOUR=3600
MAX_LAG=6
MAX_HOURS=720

def finite(v):
    return type(v) in (float,int) and isfinite(v)

def usable(report):
    if report.get("configuration_changed") or any(v.get("events") or v.get("observed_changes") for v in report.get("hydraulics",{}).values()):
        return {}
    obs=report.get("thermal_observation",{})
    if obs.get("version")!=1:
        return {}
    flagged={rid for a in report.get("diagnostics",{}).values() for rid in a.get("sensor_quality",{})}
    out={}
    for rid,v in obs.get("rooms",{}).items():
        if rid in flagged or v.get("status")!="observed_heating" or not v.get("source_id"):
            continue
        h=v.get("hydraulics",{})
        if not all(finite(x) for x in (v.get("temperature_c"),v.get("outdoor_c"),h.get("flow_m3h"),h.get("delta_t_c"),h.get("supply_c"))) or h["flow_m3h"]<=0 or h["delta_t_c"]<=0:
            continue
        out[rid]=v
    return out

def _fit(rows,lag):
    x=[r["x"][lag] for r in rows]
    y=[r["y"] for r in rows]
    mu=[mean(v[k] for v in x) for k in (0,1)]
    scale=[sqrt(mean((v[k]-mu[k])**2 for v in x)) for k in (0,1)]
    # A constant exposure is not evidence for a thermal response model.
    if min(scale)<1e-4 or max(y)-min(y)<.05:
        return None
    z=[[(v[k]-mu[k])/scale[k] for k in (0,1)] for v in x]
    ym=mean(y)
    a=mean(v[0]**2 for v in z)+.01
    d=mean(v[1]**2 for v in z)+.01
    b=mean(v[0]*v[1] for v in z)
    u=mean(v[0]*(yy-ym) for v,yy in zip(z,y))
    w=mean(v[1]*(yy-ym) for v,yy in zip(z,y))
    det=a*d-b*b
    if det<=1e-9:
        return None
    return {"mu":mu,"scale":scale,"intercept":ym,"coeff":[(d*u-b*w)/det,(a*w-b*u)/det],
            "min":[min(v[k] for v in x) for k in (0,1)],"max":[max(v[k] for v in x) for k in (0,1)]}

def _predict(model,x):
    if model is None or any(x[k]<model["min"][k]-1e-9 or x[k]>model["max"][k]+1e-9 for k in (0,1)):
        return None
    return model["intercept"]+sum(model["coeff"][k]*(x[k]-model["mu"][k])/model["scale"][k] for k in (0,1))

def _score(model,rows,lag):
    pairs=[(r,p) for r in rows if (p:=_predict(model,r["x"][lag])) is not None]
    if len(pairs)<16 or len(pairs)<.8*len(rows):
        return None
    return {"count":len(pairs),"mae_c":mean(abs(r["y"]-p) for r,p in pairs),
            "persistence_mae_c":mean(abs(r["y"]) for r,p in pairs),
            "trend_mae_c":mean(abs(r["y"]-r["trend"]) for r,p in pairs)}

def _features(seq):
    current=seq[-1][1]
    # Source-wide flow × deltaT is a heat-delivery proxy, not room power.
    return [[current["outdoor_c"]-current["temperature_c"],
            seq[-1-lag][1]["hydraulics"]["flow_m3h"]*seq[-1-lag][1]["hydraulics"]["delta_t_c"]]
            for lag in range(MAX_LAG+1)]

def analyze(reports,now):
    rows=sorted(reports,key=lambda r:r["start"])[-MAX_HOURS:]
    seqs={}
    samples=defaultdict(list)
    names={}
    daynight=defaultdict(lambda:{"day":[],"night":[]})
    previous=None
    for report in rows:
        t=report["start"]
        obs=usable(report)
        epoch=report.get("epoch")
        keys={(epoch,rid,v["source_id"]) for rid,v in obs.items()}
        for key in list(seqs):
            if key not in keys or seqs[key][-1][0]!=t-HOUR:
                seqs.pop(key)
        for rid,v in obs.items():
            key=(epoch,rid,v["source_id"])
            names[key]=v.get("name",rid)
            seq=seqs.setdefault(key,[])
            if len(seq)==MAX_LAG+1:
                last=seq[-1][1]
                samples[key].append({"start":t,"x":_features(seq),
                    "y":v["temperature_c"]-last["temperature_c"],
                    "trend":last["temperature_c"]-seq[-2][1]["temperature_c"]})
            seq.append((t,v))
            seq[:]=seq[-(MAX_LAG+1):]
        daylight=report.get("thermal_observation",{}).get("daylight")
        if previous is not None:
            pt,pe,pl,po=previous
            if pt+HOUR==t and pe==epoch and pl==daylight and daylight in ("day","night"):
                for rid,v in obs.items():
                    old=po.get(rid)
                    if old is None or old["source_id"]!=v["source_id"]:
                        continue
                    h,prevh=v["hydraulics"],old["hydraulics"]
                    if abs(v["outdoor_c"]-old["outdoor_c"])>2 or abs(h["supply_c"]-prevh["supply_c"])>2 or abs(h["flow_m3h"]-prevh["flow_m3h"])>.25:
                        continue
                    peer_rates=[p["temperature_c"]-po[i]["temperature_c"] for i,p in obs.items()
                        if i!=rid and i in po and p["source_id"]==v["source_id"] and po[i]["source_id"]==v["source_id"]]
                    if len(peer_rates)<2:
                        continue
                    key=(epoch,rid,v["source_id"],5*int(old["outdoor_c"]//5),5*int(prevh["supply_c"]//5),.25*int(prevh["flow_m3h"]//.25))
                    daynight[key][daylight].append((pt,v["temperature_c"]-old["temperature_c"]-median(peer_rates)))
        previous=(t,epoch,daylight,obs)
    result=[]
    for key,records in samples.items():
        epoch,rid,sid=key
        item={"epoch":epoch,"room_id":rid,"room":names[key],"source_id":sid,"eligible_examples":len(records),"status":"collecting","advisory_only":True}
        result.append(item)
        if len(records)<120 or records[-1]["start"]-records[0]["start"]<7*24*HOUR:
            continue
        n=len(records)
        boundary1,boundary2=records[int(n*.6)]["start"],records[int(n*.8)]["start"]
        # Embargo at least the feature window across temporal split boundaries.
        train=[r for r in records if r["start"]<boundary1]
        valid=[r for r in records if boundary1+(MAX_LAG+1)*HOUR<=r["start"]<boundary2]
        test=[r for r in records if r["start"]>=boundary2+(MAX_LAG+1)*HOUR]
        if len(train)<48 or len(valid)<16 or len(test)<16:
            continue
        candidates=[]
        for lag in range(MAX_LAG+1):
            model=_fit(train,lag)
            score=_score(model,valid,lag)
            if score is not None:
                candidates.append((score["mae_c"],lag,model))
        if not candidates:
            item["status"]="insufficient_variation"
            continue
        _,lag,model=min(candidates,key=lambda x:(x[0],x[1]))
        score=_score(model,test,lag)
        item.update(candidate_lag_h=lag,training_count=len(train),validation_count=len(valid),test_count=len(test))
        if score is None:
            item["status"]="out_of_domain"
            continue
        item["test"]=score
        # Independently held-out test must improve on both simple baselines.
        baseline=min(score["persistence_mae_c"],score["trend_mae_c"])
        if baseline<=.02 or score["mae_c"]>.3 or score["mae_c"]>.9*baseline:
            item["status"]="not_validated"
            continue
        item["status"]="holdout_passed"
        seq=seqs.get(key,[])
        current=int(now)//HOUR*HOUR
        if len(seq)==MAX_LAG+1 and seq[-1][0]==current-HOUR:
            p=_predict(model,_features(seq)[lag])
            if p is not None and abs(p)<=2:
                item["conditional_next_hour"]={"start":current,"end":current+HOUR,
                    "mean_temperature_c":seq[-1][1]["temperature_c"]+p,
                    "test_mae_c":score["mae_c"]}
    solar=[]
    for key,v in daynight.items():
        day,night=v["day"],v["night"]
        if min(len(day),len(night))<6 or min(len({t//86400 for t,_ in day}),len({t//86400 for t,_ in night}))<3:
            continue
        d,n=median(x for _,x in day),median(x for _,x in night)
        if d-n>=.2:
            epoch,rid,sid,*bands=key
            solar.append({"epoch":epoch,"room":names[(epoch,rid,sid)],"room_id":rid,"source_id":sid,
                          "day_count":len(day),"night_count":len(night),"difference_c_h":d-n,
                          "outdoor_band_start_c":bands[0],"supply_band_start_c":bands[1],
                          "flow_band_start_m3h":bands[2],"status":"daylight_association_only","advisory_only":True})
    return {"models":result,"daylight_associations":solar,"max_hours":MAX_HOURS,"advisory_only":True}
