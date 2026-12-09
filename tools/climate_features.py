"""Optional climate covariates, selected on validation and checked once on holdout.

Use only context actually retrieved in the issuing hour. A factor being available
is not evidence that it is predictive or causal for an individual building.
"""
from math import isfinite, sin, cos, radians
from statistics import mean

HOUR=3600
GROUPS={
    "solar_cloud":("shortwave_radiation","cloud_cover"),
    "wind":("wind_speed_10m","wind_direction_10m"),
    "humidity_dew_point":("relative_humidity_2m","dew_point_2m"),
    "ground":("soil_temperature_6cm","soil_temperature_54cm","soil_moisture_9_to_27cm"),
    "ground_reported":("soil_temperature","soil_moisture"),
}


def finite(v):return type(v) in (float,int) and isfinite(v)


def context(report, group):
    c=report.get("hub_climate") or {}
    start=report.get("start")
    received=c.get("received_at");valid=c.get("valid_at")
    if (c.get("status")!="modeled" or not all(finite(v) for v in (start,received,valid))
            or not start<=received<start+HOUR or not received-2*HOUR<=valid<=received):
        return None
    d=c.get("modeled",{})
    values=[d.get(k) for k in GROUPS[group]]
    if not all(finite(v) for v in values):return None
    if group=="wind":
        speed,direction=values
        if speed<0 or not 0<=direction<=360:return None
        return [speed,speed*sin(radians(direction)),speed*cos(radians(direction))]
    return values


def compare_pair(base, augmented, base_model, extra_model, predict):
    pairs=[]
    for a,b in zip(base,augmented):
        if a[0]!=b[0] or a[2]!=b[2]:raise ValueError("unpaired_climate_examples")
        p=predict(base_model,a[1]);q=predict(extra_model,b[1])
        if p is not None and q is not None:pairs.append((a,p,q))
    if len(pairs)<max(16,.8*len(base)):return None
    return {"count":len(pairs),
            "baseline_mae_c":mean(abs(a[2]-p) for a,p,_ in pairs),
            "mae_c":mean(abs(a[2]-q) for a,_,q in pairs),
            "persistence_mae_c":mean(abs(a[2]) for a,_,_ in pairs),
            "trend_mae_c":mean(abs(a[2]-a[3]) for a,_,_ in pairs)}


def improved(s):
    if s is None:return False
    baseline=s["baseline_mae_c"]
    naive=min(s["persistence_mae_c"],s["trend_mae_c"])
    return (baseline>.02 and naive>.02 and s["mae_c"]<=.3 and
            s["mae_c"]<=.9*naive and baseline-s["mae_c"]>=max(.005,.05*baseline))


def select(by_time, train, validation, test, latest, x, base_model, fit, predict):
    """Select exactly one candidate using validation, then test it once.

    Do not use the test scores to select between candidate groups. The baseline
    and augmented predictions are compared on the identical examples.
    """
    if base_model is None:return None
    latest_report=by_time.get(latest,{})
    identity=(latest_report.get("hub_climate") or {}).get("identity")
    if not identity:return None
    def pairs(rows,group):
        base=[];extra=[]
        for r in rows:
            report=by_time.get(r[0],{})
            if (report.get("hub_climate") or {}).get("identity")!=identity:continue
            c=context(report,group)
            if c is not None:
                base.append(r);extra.append((r[0],r[1]+c,r[2],r[3]))
        return base,extra
    choices=[]
    for group in GROUPS:
        c=context(latest_report,group)
        if c is None:continue
        bt,et=pairs(train,group)
        bv,ev=pairs(validation,group)
        if len(et)<max(64,.8*len(train)) or len(ev)<max(16,.8*len(validation)):continue
        model=fit(et)
        if model is None or predict(model,x+c) is None:continue
        score=compare_pair(bv,ev,base_model,model,predict)
        if improved(score):
            choices.append((score["mae_c"],group,model,c,score))
    if not choices:return None
    _,group,model,c,valid=min(choices,key=lambda p:(p[0],p[1]))
    bt,et=pairs(test,group)
    if len(et)<max(16,.8*len(test)):return None
    result=compare_pair(bt,et,base_model,model,predict)
    if not improved(result):return None
    return {"group":group,"features":list(GROUPS[group]),"model":model,
            "x":x+c,"validation":valid,"test":result}
