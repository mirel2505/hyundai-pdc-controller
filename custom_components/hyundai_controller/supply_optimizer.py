"""Learn conditional supply-response models from isolated observed heating.

A fitted association is not a causal intervention guarantee. Never issue writes.
Train on hourly measured exposures; validate chronological three-hour rollouts
using archived forecasts, measured future supply as the hypothetical input, and
no future measured room temperatures as features. Reject extrapolation.
"""
from .climate_context import forecast_identity
from itertools import product
from math import isfinite,sqrt
from statistics import mean
from .thermelyvo_engine.forecast_model import _fit,predict,observations
from .thermelyvo_engine.universal_emitters import membership
from .thermelyvo_engine.temperature import comfort_bounds, error_within
HOUR=3600
HORIZON=3

def finite(v):return type(v) in (float,int) and isfinite(v)

def source_rooms(t,s):
    zones=set(s.get("zone_ids",[]));members=membership(t)
    if not zones or any(not x.get("zone_ids") for x in t["sources"]):return []
    mids={m["id"] for m in t["manifolds"] if m["zone_id"] in zones}
    if any(not c.get("room_id") for c in t["circuits"] if c["manifold_id"] in mids):return []
    rooms=[r for r in t["rooms"] if members[r["id"]]&zones]
    if not rooms or any(not members[r["id"]] or not members[r["id"]]<=zones or len(members[r["id"]])!=1 or not finite(r.get("heating_target_c")) or set(r.get("hub_emitters",[]) or ["floor_water"])-{"floor_water","radiator","fan_coil","wall_radiant","ceiling_radiant"} for r in rooms):return []
    if any(finite(r.get("heating_target_c")) and not members[r["id"]] for r in t["rooms"]):return []
    return rooms

def exposure(report,sid,rooms,competing=False):
    if report.get("configuration_changed") or report.get("sample_count")!=12:return None
    good=observations(report)
    o=report.get("thermal_observation",{});s=o.get("sources",{}).get(sid,{})
    if s.get("regimes",{}).get("heating")!=12 or s.get("matched_heating_slots")!=12:return None
    hyd=s.get("hydraulics",{})
    supply=hyd.get("supply_c",{});flow=hyd.get("flow_m3h",{})
    if not all(finite(x) for x in (supply.get("mean"),supply.get("min"),supply.get("max"),flow.get("mean"),flow.get("min"),flow.get("max"))) or supply["max"]-supply["min"]>2 or flow["mean"]<=0 or flow["max"]-flow["min"]>.15*flow["mean"]:return None
    outdoor=report.get("outdoor",{})
    if outdoor.get("count",0)<11 or not finite(outdoor.get("mean")):return None
    temps={}
    for r in rooms:
        rid=r["id"]
        if rid not in good:return None
        # The room may be linked explicitly without floor circuits. For rooms
        # with isolation observations, reject any incompatible reported source.
        obs=o.get("rooms",{}).get(rid,{})
        if obs.get("status")=="observed_heating" and obs.get("source_id")!=sid:return None
        if competing and (obs.get("status")!="observed_heating" or obs.get("source_id")!=sid):return None
        if good[rid]["target"]!=r["heating_target_c"]:return None
        temps[rid]=good[rid]["temp"]
    paired=s.get("aligned_measured_heating",{})
    power=paired.get("electric_w") if paired.get("slots")==12 and finite(paired.get("electric_w")) and paired["electric_w"]>0 else None
    return {"start":report["start"],"supply":supply["mean"],"flow":flow["mean"],"outdoor":outdoor["mean"],"temps":temps,"power":power,"forecast":report.get("weather_forecast")}

def competing_sources(t,source):
    zones=set(source.get("zone_ids",[]))
    return [s for s in t["sources"] if s["id"]!=source["id"] and zones&set(s.get("zone_ids",[]))]

def isolated_bindings(t,sources):
    ids=[]
    for source in sources:
        mode=source.get("mode_binding",{}).get("entity_id")
        flows=[b["entity_id"] for b in t.get("telemetry",[]) if b["group"]=="sources" and b["owner_id"]==source["id"] and b["role"]=="flow"]
        if not mode or len(flows)!=1:return False
        ids.extend([mode,flows[0]])
    return len(ids)==len(set(ids))

def features(temp,target,out,supply,previous):
    return [temp-target,out-temp,supply-temp,previous-temp]

def power_features(out,supply,previous):
    return [out,supply,previous]

def within_support(x,examples,scale):
    # At least three nearby observed combinations, not just marginal min/max.
    return sum(all(abs(a-b)<=d for a,b,d in zip(x,r[1],scale)) for r in examples)>=3

def fit_room(rows,rid,target):
    examples=[]
    for a,b in zip(rows,rows[1:]):
        if b["start"]!=a["start"]+HOUR:continue
        x=features(a["temps"][rid],target,b["outdoor"],b["supply"],a["supply"])
        examples.append((b["start"],x,b["temps"][rid]-a["temps"][rid],0))
    if len(examples)<120 or examples[-1][0]-examples[0][0]<7*24*HOUR:return None
    n=len(examples);b1=examples[int(.6*n)][0];b2=examples[int(.8*n)][0]
    train=[q for q in examples if q[0]<b1-HOUR]
    if len(train)<60:return None
    # Demand independent supply excitation rather than merely fitting the
    # weather-compensation correlation. Residual supply variation is required.
    reduced=[(q[0],q[1][:2],q[1][2],0) for q in train]
    nuisance=_fit(reduced)
    residual=[q[2]-p for q in reduced if (p:=predict(nuisance,q[1])) is not None]
    if len(residual)<60 or sqrt(mean(v*v for v in residual))<.35:return None
    model=_fit(train)
    if model is None:return None
    _,sd,_,beta,_=model
    if beta[2]/sd[2]<=.005 or (beta[2]/sd[2]+beta[3]/sd[3])<=.01:return None
    # Require improvement over a model without water temperatures.
    baseline=_fit([(q[0],q[1][:2],q[2],0) for q in train])
    by={r["start"]:r for r in rows}
    def score(lo,hi):
        errors=[];plain=[];persistent=[];possible=0
        for start,a in sorted(by.items()):
            if start<lo or start+3*HOUR>=hi or start% (3*HOUR)!=0:continue
            future=[by.get(start+i*HOUR) for i in range(1,4)]
            f=a.get("forecast")
            if any(r is None for r in future) or not isinstance(f,dict) or not finite(f.get("issued_at")) or not start<=f["issued_at"]<start+HOUR:continue
            weather=[f.get("points",{}).get(str(start+i*HOUR)) for i in range(1,4)]
            if not all(finite(x) for x in weather):continue
            possible+=1;temp=base=a["temps"][rid];prev=a["supply"];local=[]
            for b,out in zip(future,weather):
                x=features(temp,target,out,b["supply"],prev)
                d=predict(model,x);bd=predict(baseline,features(base,target,out,b["supply"],prev)[:2])
                if d is None or bd is None or not within_support(x,train,(.6,2,1.5,1.5)):break
                temp+=d;base+=bd;prev=b["supply"];actual=b["temps"][rid]
                local.append((abs(temp-actual),abs(base-actual),abs(a["temps"][rid]-actual)))
            if len(local)==3:
                errors.extend(q[0] for q in local);plain.extend(q[1] for q in local);persistent.extend(q[2] for q in local)
        if len(errors)<18 or len(errors)<.75*possible*3:return None
        mae=mean(errors);benchmark=min(mean(plain),mean(persistent))
        if mae>.3 or benchmark<=.02 or mae>.9*benchmark:return None
        return {"mae_c":mae,"max_error_c":max(errors),"count":len(errors),"baseline_mae_c":benchmark}
    valid=score(b1,b2);test=score(b2,examples[-1][0]+HOUR)
    if not valid or not test:return None
    return {"model":model,"examples":train,"validation":valid,"test":test,"margin":max(valid["max_error_c"],test["max_error_c"])}

def fit_power(rows):
    q=[]
    for a,b in zip(rows,rows[1:]):
        if b["start"]==a["start"]+HOUR and finite(b["power"]):q.append((b["start"],power_features(b["outdoor"],b["supply"],a["supply"]),b["power"],0))
    if len(q)<120:return None
    n=len(q);train=q[:int(.6*n)-1];model=_fit(train);baseline=mean(x[2] for x in train)
    def score(part):
        errors=[];plain=[];actual=[]
        for r in part:
            p=predict(model,r[1])
            if p is None or p<=0 or not within_support(r[1],train,(2,1.5,1.5)):continue
            errors.append(abs(p-r[2]));plain.append(abs(baseline-r[2]));actual.append(r[2])
        if len(errors)<max(16,.8*len(part)) or mean(errors)>.15*mean(actual) or mean(errors)>.9*mean(plain):return None
        return max(errors)
    a=score(q[int(.6*n):int(.8*n)]);b=score(q[int(.8*n):])
    return {"model":model,"examples":train,"margin_w":max(a,b)} if a is not None and b is not None else None

def simulate(models,rooms,latest,weather,supplies,power=None):
    temps=dict(latest["temps"]);previous=latest["supply"];steps=[];energy=[]
    for out,supply in zip(weather,supplies):
        next_t={};bounds={}
        for room in rooms:
            rid=room["id"];m=models[rid];target=room["heating_target_c"]
            x=features(temps[rid],target,out,supply,previous)
            delta=predict(m["model"],x)
            if delta is None or abs(delta)>1.5 or not within_support(x,m["examples"],(.6,2,1.5,1.5)):return None
            value=temps[rid]+delta;margin=m["margin"]
            next_t[rid]=value;bounds[rid]={"temperature_c":value,"target_error_c":abs(value-target),"margin_c":margin,"within":error_within(value-target,comfort_bounds(room),margin)}
        if power:
            x=power_features(out,supply,previous);w=predict(power["model"],x)
            if w is None or w<=0 or not within_support(x,power["examples"],(2,1.5,1.5)):power=None;energy=[]
            else:energy.append(w/1000)
        steps.append({"supply_c":supply,"outdoor_c":out,"rooms":bounds});temps=next_t;previous=supply
    first_comfort={r["id"]:next((i+1 for i,h in enumerate(steps) if h["rooms"][r["id"]]["within"]),None) for r in rooms}
    return {"steps":steps,"target_mae_c":mean(v["target_error_c"] for h in steps for v in h["rooms"].values()),"first_comfort_hour":first_comfort,"all_comfort":all(v["within"] for h in steps for v in h["rooms"].values()),"kwh_by_hour":energy if power else None}

def curve_points(models,rooms,rows):
    """Local reference envelope only, at observed weather/supply combinations.
    Start all rooms at their own targets and hold actual supply for three hours.
    Do not fit or extrapolate a factory curve or write controller registers.
    """
    from math import ceil,floor
    lo,hi=min(x["outdoor"] for x in rows),max(x["outdoor"] for x in rows)
    first,last=ceil(lo/2)*2,floor(hi/2)*2
    supply_lo,supply_hi=ceil(min(x["supply"] for x in rows)),floor(max(x["supply"] for x in rows))
    if first>last or supply_lo>supply_hi:return []
    temps={r["id"]:r["heating_target_c"] for r in rooms}
    result=[]
    for outdoor in range(first,last+1,2):
        if len(result)>=24:break
        for supply in range(supply_lo,supply_hi+1):
            # Require direct historical weather/supply support even before rollout.
            if sum(abs(r["outdoor"]-outdoor)<=1 and abs(r["supply"]-supply)<=.5 for r in rows)<3:continue
            scenario=simulate(models,rooms,{"temps":temps,"supply":supply},[outdoor]*3,[supply]*3)
            if scenario and scenario["all_comfort"]:
                result.append({"outdoor_c":outdoor,"supply_c":supply,"basis":"three_hour_at_targets_observed_domain"});break
    return result

def evaluate(topology,reports,epoch,now,thermal_only=False):
    """Fit bounded models once per completed hour. Result is JSON serializable."""
    end=int(now)//HOUR*HOUR;reports=[r for r in reports[-720:] if r.get("epoch")==epoch and r.get("start",0)<end]
    result={}
    for source in topology["sources"]:
        sid=source["id"]
        if source["source_type"] not in ("heat_pump","gas","biomass","district"):continue
        row=result[sid]={"status":"collecting","advisory_only":True,"scenarios":[]}
        rooms=source_rooms(topology,source)
        if not rooms:row["status"]="unsupported_topology";continue
        if not forecast_identity(topology):row["status"]="configure_forecast";continue
        # No model from unresolved auxiliary electric stages on this source.
        if any(s.get("hub_source",{}).get("parent_id")==sid for s in topology["sources"]):row["status"]="unsupported_topology";continue
        competing=competing_sources(topology,source)
        if competing and not isolated_bindings(topology,[source,*competing]):row["status"]="isolation_sensors_missing";continue
        raw=[e for r in reports if (e:=exposure(r,sid,rooms,bool(competing))) is not None
             and isinstance(e.get("forecast"),dict) and e["forecast"].get("entity_id")==forecast_identity(topology)]
        if thermal_only:
            for e in raw:e["power"]=None
        row["eligible_hours"]=len(raw)
        if not raw or raw[-1]["start"]!=end-HOUR:row["status"]="current_regime_missing";continue
        latest=raw[-1]
        rows=[r for r in raw if abs(r["flow"]-latest["flow"])<=.1*latest["flow"]]
        f=latest.get("forecast")
        if not isinstance(f,dict) or f.get("entity_id")!=forecast_identity(topology) or not finite(f.get("issued_at")) or not latest["start"]<=f["issued_at"]<end:row["status"]="forecast_missing";continue
        weather=[f.get("points",{}).get(str(end+i*HOUR)) for i in range(3)]
        if not all(finite(x) for x in weather):row["status"]="forecast_missing";continue
        models={r["id"]:fit_room(rows,r["id"],r["heating_target_c"]) for r in rooms}
        if any(m is None for m in models.values()):row["status"]="model_not_validated";continue
        power=fit_power(rows) if not thermal_only and source["source_type"]=="heat_pump" and source.get("power_boundary_confirmed") is True else None
        row.update(status="validated_association",competing_ids=[s["id"] for s in competing],baseline_supply_c=latest["supply"],baseline_flow_m3h=latest["flow"],initial_rooms=latest["temps"],issued_hour=end,room_tests={k:m["test"] for k,m in models.items()},power_margin_w=power["margin_w"] if power else None)
        base=latest["supply"]
        named={ (0,0,0):"baseline",(-1,-1,-1):"lower",(1,1,1):"higher",(1,-1,-1):"preheat",(-1,1,0):"defer"}
        row["alternatives"]=[]
        for offsets in product((-1,0,1),repeat=3):
            s=simulate(models,rooms,latest,weather,[base+i for i in offsets],power)
            if not s:continue
            if offsets in named:row["scenarios"].append({"name":named[offsets],**s})
            else:row["alternatives"].append({"name":"grid_"+str(offsets),**s})
        row["curve_points"]=curve_points(models,rooms,rows)
        if not any(s["name"]=="baseline" for s in row["scenarios"]):row["status"]="outside_observed_domain";row["scenarios"]=[];row["alternatives"]=[]
    return result

def compare(row,rates,solar=None,export=None):
    """Rank supported alternatives; costs are scenarios, not invoices."""
    baseline=next((x for x in row.get("scenarios",[]) if x["name"]=="baseline"),None)
    if not baseline:return row
    all_scenarios=row["scenarios"]+row.pop("alternatives",[])
    row["supported_scenario_count"]=len(all_scenarios)
    if rates and len(rates)==3 and len({r["currency"] for r in rates})==1:
        for s in all_scenarios:
            energy=s.get("kwh_by_hour")
            if energy and len(energy)==3:
                s["cost"]=sum(e*r["amount"] for e,r in zip(energy,rates))
                s["currency"]=rates[0]["currency"]
        # Hypothetical available export maintained for the first hour only.
        # Apply compensation solely to additional consumption over baseline.
        if solar and solar.get("status")=="opportunity" and export and export.get("currency")==rates[0]["currency"] and finite(export.get("price")) and export["price"]<rates[0]["amount"] and baseline.get("kwh_by_hour"):
            for s in all_scenarios:
                e=s.get("kwh_by_hour")
                if not e or "cost" not in s:continue
                extra=e[0]-baseline["kwh_by_hour"][0]
                if extra>0 and extra*1000<=min(solar["available_w"],solar["requested_w"]):
                    s["pv_scenario_cost"]=s["cost"]-extra*(rates[0]["amount"]-export["price"])
        row["cost_basis"]="conditional_measured_power_model; excludes unobserved loads and future PV"
    # All rooms screened at every step and similar terminal comfort, no
    # ranking that saves money by simply leaving the home colder.
    eligible=[s for s in all_scenarios if s["all_comfort"] and all(abs(v["temperature_c"]-baseline["steps"][-1]["rooms"][rid]["temperature_c"])<=.1 for rid,v in s["steps"][-1]["rooms"].items())]
    constant=[s for s in row["scenarios"] if s["all_comfort"] and s["name"] in ("baseline","lower","higher")]
    if constant:row["minimum_supported_supply_c"]=min(s["steps"][0]["supply_c"] for s in constant)
    # Retain named reference scenarios plus any selected optimization result.
    def select(s,key):
        if s not in row["scenarios"]:
            s["name"]="optimized_"+key
            row["scenarios"].append(s)
        row[key]=s["name"]
    feasible=[s for s in all_scenarios if s["all_comfort"]]
    if feasible:
        best=min(feasible,key=lambda s:(s.get("target_mae_c",float("inf")),sum(h["supply_c"] for h in s["steps"])))
        if not baseline["all_comfort"] or (finite(best.get("target_mae_c")) and finite(baseline.get("target_mae_c")) and best["target_mae_c"]+.1<baseline["target_mae_c"]):
            select(best,"comfort_candidate")
    # Economic selection must not worsen target tracking merely because a
    # wider band is configured. Keep the existing final-temperature guard.
    if finite(baseline.get("target_mae_c")):
        eligible=[s for s in eligible if finite(s.get("target_mae_c")) and s["target_mae_c"]<=baseline["target_mae_c"]+.05]
    if eligible and baseline["all_comfort"]:
        if "cost" in baseline:
            costed=[s for s in eligible if "cost" in s]
            # Conservative screen: cost saving exceeds both power error margins.
            if costed and finite(row.get("power_margin_w")):
                best=min(costed,key=lambda s:s["cost"])
                threshold=2*row["power_margin_w"]/1000*sum(abs(r["amount"]) for r in rates)
                if baseline["cost"]-best["cost"]>threshold:select(best,"economic_candidate")
        if "cost" in baseline and rates and finite(row.get("power_margin_w")):
            pv=[s for s in eligible if "pv_scenario_cost" in s]
            if pv:
                best=min(pv,key=lambda s:s["pv_scenario_cost"])
                threshold=2*row["power_margin_w"]/1000*sum(abs(r["amount"]) for r in rates)
                if baseline["cost"]-best["pv_scenario_cost"]>threshold:select(best,"pv_candidate")
    return row
