"""Joint observed heating response to independently metered delivery.

Hydronic sources use measured thermal power; direct resistance uses measured
electrical input, never inferred thermal output. Source groups follow connected
zones. No equipment actuation or attribution from shared meters.
"""
from .climate_context import forecast_identity
from itertools import product
from math import sqrt
from statistics import mean
from .supply_optimizer import finite,within_support,HOUR
from .thermelyvo_engine.forecast_model import _fit,predict,observations
from .thermelyvo_engine.universal_emitters import membership
from .thermelyvo_engine.thermal_response import value,regime,capture_time,matched_hydraulic
from .thermelyvo_engine.calculations import thermal_power_w
from .thermelyvo_engine.temperature import comfort_bounds, error_within


SLOT=300
HYDRONIC={"heat_pump","gas","biomass","district"}
TYPES=HYDRONIC|{"electric"}

def groups(t):
    sources=t["sources"];members=membership(t);out=[];remaining={s["id"] for s in sources}
    while remaining:
        sid=min(remaining);ids={sid};zones=set(next(s for s in sources if s["id"]==sid).get("zone_ids",[]))
        changed=True
        while changed:
            changed=False
            for s in sources:
                parent=s.get("hub_source",{}).get("parent_id")
                if s["id"] not in ids and (zones&set(s.get("zone_ids",[])) or parent in ids or any(x.get("hub_source",{}).get("parent_id")==s["id"] for x in sources if x["id"] in ids)):
                    ids.add(s["id"]);zones.update(s.get("zone_ids",[]));changed=True
        remaining-=ids
        ss=sorted((s for s in sources if s["id"] in ids),key=lambda s:s["id"])
        rs=[r for r in t["rooms"] if zones&members[r["id"]]]
        # Include single direct heaters and all connected simultaneous groups.
        if len(ss)<2 and ss[0]["source_type"]!="electric":continue
        out.append((ss,rs,zones))
    return out

def binding(t,s,role):
    matches=[b["entity_id"] for b in t.get("telemetry",[]) if b["group"]=="sources" and b["owner_id"]==s["id"] and b["role"]==role]
    return matches[0] if len(matches)==1 else None

def check(t,ss,rs,zones,thermal_only=False):
    if not zones or not rs or len(ss)>8 or any(s["source_type"] not in TYPES or not s.get("zone_ids") for s in ss):return False
    if thermal_only:
        if any(s["source_type"] not in HYDRONIC or not all(finite(s.get(k)) and s[k]>0 for k in ("density_kg_m3","cp_j_kgk")) for s in ss):return False
    elif any(s.get("power_boundary_confirmed") is not True for s in ss):return False
    m=membership(t)
    if any(not finite(r.get("heating_target_c")) or not m[r["id"]]<=zones for r in rs) or any(finite(r.get("heating_target_c")) and not m[r["id"]] for r in t["rooms"]):return False
    mids={x["id"] for x in t["manifolds"] if x["zone_id"] in zones}
    if any(not c.get("room_id") for c in t["circuits"] if c["manifold_id"] in mids):return False
    if any(not s.get("zone_ids") for s in t["sources"]):return False
    if any(d["kind"]=="heater_stage" and d.get("source_id") not in {s["id"] for s in t["sources"]} for d in t.get("hub_devices",[])):return False
    ids=[]
    for s in ss:
        mode=s.get("mode_binding",{}).get("entity_id")
        if thermal_only:
            sensors=[binding(t,s,k) for k in ("supply_temperature","return_temperature","flow")]
            if not mode or not all(sensors):return False
            ids.extend([mode,*sensors])
        else:
            role="electrical_power" if s["source_type"]=="electric" else "thermal_power"
            eid=binding(t,s,role)
            if not eid or not mode:return False
            ids.extend([mode,eid])
            if s["source_type"] in HYDRONIC:
                flow=binding(t,s,"flow")
                if not flow:return False
                ids.append(flow)
    if len(ids)!=len(set(ids)):return False
    return all(sum(b["entity_id"]==eid for b in t.get("telemetry",[]) if not thermal_only or b.get("role") not in ("electrical_power","electrical_energy"))<=1 for eid in ids)

def hour(t,samples,start,thermal_only=False):
    result={}
    for ss,rs,zones in groups(t):
        if not check(t,ss,rs,zones,thermal_only):continue
        q={s["id"]:[] for s in ss};electric={s["id"]:[] for s in ss}
        for stamp in range(start,start+HOUR,SLOT):
            row=samples.get(str(stamp),{});at=capture_time(row,stamp)
            if at is None:break
            slot={};ep={}
            for s in ss:
                sid=s["id"];roles={b["role"] for b in t["telemetry"] if b["group"]=="sources" and b["owner_id"]==sid}
                m=regime(row,s,roles,at)
                role="electrical_power" if s["source_type"]=="electric" else "thermal_power"
                flow=value(row,sid,"flow",at,"m³/h") if s["source_type"] in HYDRONIC else None
                if thermal_only:
                    h=matched_hydraulic(row,sid,at) if m=="heating" else None
                    w=thermal_power_w(h["flow_m3h"],h["supply_c"],h["return_c"],s["density_kg_m3"],s["cp_j_kgk"]) if h else 0 if m in ("off","standby") and flow==0 else None
                else:w=value(row,sid,role,at,"W")
                if not finite(w) or w<0 or m not in ("heating","off","standby"):break
                if m=="heating" and (w<=0 or (s["source_type"] in HYDRONIC and (not finite(flow) or flow<=0))):break
                if m!="heating" and (w!=0 or (s["source_type"] in HYDRONIC and flow!=0)):break
                slot[sid]=w/1000
                ew=None if thermal_only else value(row,sid,"electrical_power",at,"W")
                ep[sid]=ew/1000 if finite(ew) and ew>=0 else None
            if len(slot)!=len(ss):break
            for sid,v in slot.items():q[sid].append(v);electric[sid].append(ep[sid])
        if any(len(v)!=12 for v in q.values()):continue
        # Require independent power data for economic models too.
        for s in ss:
            sid=s["id"];eid=binding(t,s,"electrical_power")
            if not eid or sum(b["entity_id"]==eid for b in t["telemetry"])!=1:electric[sid]=[None]
        result["|".join(s["id"] for s in ss)]={"inputs":{k:mean(v) for k,v in q.items()},"electric":{k:mean(v) if all(finite(x) for x in v) else None for k,v in electric.items()},"basis":"hydraulic_heat" if thermal_only else "metered_inputs"}
    return result

def feature(temp,target,out,inputs,previous):
    return [temp-target,out-temp,*inputs,*previous]

def fit(rows,rid,target):
    ninputs=len(rows[0]["inputs"]) if rows else 0
    q=[]
    for a,b in zip(rows,rows[1:]):
        if b["start"]==a["start"]+HOUR:
            q.append((b["start"],feature(a["temps"][rid],target,b["outdoor"],b["inputs"],a["inputs"]),b["temps"][rid]-a["temps"][rid],0))
    if not ninputs or len(q)<max(120,30*ninputs) or q[-1][0]-q[0][0]<7*24*HOUR:return None
    n=len(q);b1=q[int(.6*n)][0];b2=q[int(.8*n)][0];train=[x for x in q if x[0]<b1-HOUR]
    if len(train)<max(60,12*ninputs):return None
    scales=[.6,2]
    # Require each source's measured exposure to vary independently of the
    # other inputs; otherwise coefficients cannot distinguish simultaneous heat.
    for i in range(ninputs):
        k=2+i;others=[(x[0],x[1][:k]+x[1][k+1:2+ninputs],x[1][k],0) for x in train]
        nuisance=_fit(others);res=[x[2]-p for x in others if (p:=predict(nuisance,x[1])) is not None]
        if len(res)<60 or sqrt(mean(v*v for v in res))<max(.05,.15*sqrt(mean((v[2]-mean(x[2] for x in others))**2 for v in others))):return None
        spread=max(x[1][k] for x in train)-min(x[1][k] for x in train)
        scales.append(max(.1,.35*spread))
    scales+=scales[2:]
    model=_fit(train);baseline=_fit([(x[0],x[1][:2],x[2],0) for x in train])
    if model is None:return None
    _,sd,_,beta,_=model
    if any(beta[2+i]/sd[2+i]<=0 or beta[2+i]/sd[2+i]+beta[2+ninputs+i]/sd[2+ninputs+i]<=0 for i in range(ninputs)):return None
    by={r["start"]:r for r in rows}
    def score(lo,hi):
        err=[];plain=[];persistence=[];attempts=0
        for start,a in by.items():
            if start<lo or start+3*HOUR>=hi or start%(3*HOUR):continue
            future=[by.get(start+i*HOUR) for i in range(1,4)];f=a.get("forecast")
            if any(x is None for x in future) or not isinstance(f,dict) or not finite(f.get("issued_at")) or not start<=f["issued_at"]<start+HOUR:continue
            weather=[f.get("points",{}).get(str(start+i*HOUR)) for i in range(1,4)]
            if not all(finite(x) for x in weather):continue
            attempts+=1;temp=base=a["temps"][rid];previous=a["inputs"];local=[]
            for b,out in zip(future,weather):
                x=feature(temp,target,out,b["inputs"],previous)
                d=predict(model,x);p=predict(baseline,feature(base,target,out,b["inputs"],previous)[:2])
                if d is None or p is None or not within_support(x,train,scales):break
                temp+=d;base+=p;previous=b["inputs"]
                actual=b["temps"][rid];local.append((abs(temp-actual),abs(base-actual),abs(a["temps"][rid]-actual)))
            if len(local)==3:
                err.extend(x[0] for x in local);plain.extend(x[1] for x in local);persistence.extend(x[2] for x in local)
        if len(err)<18 or len(err)<.75*attempts*3:return None
        mae=mean(err);benchmark=min(mean(plain),mean(persistence))
        if mae>.3 or benchmark<=.02 or mae>.9*benchmark:return None
        return {"mae_c":mae,"max_error_c":max(err),"count":len(err)}
    a=score(b1,b2);b=score(b2,q[-1][0]+HOUR)
    if not a or not b:return None
    return {"model":model,"examples":train,"scale":scales,"margin":max(a["max_error_c"],b["max_error_c"]),"test":b}

def simulate(models,rooms,latest,weather,inputs):
    prev=latest["inputs"];temps=dict(latest["temps"]);steps=[]
    for out,ins in zip(weather,inputs):
        bounds={}
        for r in rooms:
            rid=r["id"];m=models[rid];target=r["heating_target_c"]
            x=feature(temps[rid],target,out,ins,prev);delta=predict(m["model"],x)
            if delta is None or abs(delta)>1.5 or not within_support(x,m["examples"],m["scale"]):return None
            temps[rid]+=delta
            bounds[rid]={"temperature_c":temps[rid],"target_error_c":abs(temps[rid]-target),"margin_c":m["margin"],"within":error_within(temps[rid]-target,comfort_bounds(r),m["margin"])}
        steps.append({"inputs_kw":list(ins),"rooms":bounds});prev=ins
    return {"steps":steps,"target_mae_c":mean(x["target_error_c"] for h in steps for x in h["rooms"].values()),"all_comfort":all(x["within"] for h in steps for x in h["rooms"].values())}

def fit_electric(rows,index):
    from .supply_optimizer import fit_power
    # Fit the single machine's input as a function of its measured delivered
    # heat, previous heat and weather; no aggregate/auxiliary fuel inference.
    samples=[{"start":r["start"],"outdoor":r["outdoor"],"supply":r["inputs"][index],
              "power":r["electric"][index]*1000 if finite(r["electric"][index]) else None} for r in rows]
    return fit_power(samples)

def evaluate(t,reports,epoch,now,thermal_only=False):
    end=int(now)//HOUR*HOUR;out={};reports=[r for r in reports[-720:] if r.get("epoch")==epoch and r.get("start",0)<end]
    for ss,rs,zones in groups(t):
        ids=[s["id"] for s in ss];key="|".join(ids)
        row=out[key]={"source_ids":ids,"names":[s["name"] for s in ss],"types":[s["source_type"] for s in ss],"status":"collecting","scenarios":[],"advisory_only":True}
        if not check(t,ss,rs,zones,thermal_only):row["status"]="thermal_hydraulic_evidence_missing" if thermal_only else "independent_meters_missing";continue
        forecast=forecast_identity(t)
        if not forecast:row["status"]="configure_forecast";continue
        raw=[]
        for report in reports:
            x=report.get("hub_extended",{}).get("joint",{}).get(key)
            if not x or (thermal_only and x.get("basis")!="hydraulic_heat"):continue
            good=observations(report);outside=report.get("outdoor",{});f=report.get("weather_forecast")
            if not all(r["id"] in good and good[r["id"]]["target"]==r["heating_target_c"] for r in rs) or outside.get("count",0)<11 or not finite(outside.get("mean")) or not isinstance(f,dict) or f.get("entity_id")!=forecast:continue
            raw.append({"start":report["start"],"inputs":[x["inputs"][i] for i in ids],"electric":[x.get("electric",{}).get(i) for i in ids],"temps":{r["id"]:good[r["id"]]["temp"] for r in rs},"outdoor":outside["mean"],"forecast":f})
        row["eligible_hours"]=len(raw)
        if not raw or raw[-1]["start"]!=end-HOUR:row["status"]="current_regime_missing";continue
        latest=raw[-1];f=latest["forecast"];weather=[f.get("points",{}).get(str(end+i*HOUR)) for i in range(3)]
        if not all(finite(x) for x in weather) or not finite(f.get("issued_at")) or not latest["start"]<=f["issued_at"]<end:row["status"]="forecast_missing";continue
        models={r["id"]:fit(raw,r["id"],r["heating_target_c"]) for r in rs}
        if any(v is None for v in models.values()):row["status"]="model_not_validated";continue
        row.update(status="validated_association",initial_rooms=latest["temps"],baseline_kw=latest["inputs"],room_tests={k:v["test"] for k,v in models.items()})
        electric={} if thermal_only else {i:fit_electric(raw,i) for i,s in enumerate(ss) if s["source_type"]=="heat_pump"}
        base=latest["inputs"];variants=[("baseline",base)]
        # Never propose an unobserved on/off transition or capacity.
        for i,b in enumerate(base):
            if b<=0:continue
            for factor in (.9,1.1):
                x=list(base);x[i]=b*factor;variants.append((f"source_{i}_{factor}",x))
        active=[i for i,b in enumerate(base) if b>0]
        if len(active)>1:
            for i,j in product(active,repeat=2):
                if i==j:continue
                x=list(base);x[i]*=.9;x[j]*=1.1;variants.append((f"redistribute_{i}_{j}",x))
        for name,x in variants:
            for kind,sequence in (("constant",[x]*3),("first_hour",[x,base,base])):
                if name=="baseline" and kind!="constant":continue
                sc=simulate(models,rs,latest,weather,sequence)
                if sc:
                    powers=[];previous=base;error=[]
                    for out,ins in ([] if thermal_only else zip(weather,sequence)):
                        e=[];margin=[]
                        for i,s in enumerate(ss):
                            if s["source_type"]=="electric":e.append(ins[i]);margin.append(0)
                            elif s["source_type"]=="heat_pump" and electric.get(i):
                                m=electric[i];features=[out,ins[i],previous[i]]
                                p=predict(m["model"],features)
                                if p is None or p<=0 or not within_support(features,m["examples"],(2,1.5,1.5)):break
                                e.append(p/1000);margin.append(m["margin_w"]/1000)
                            else:break
                        if len(e)!=len(ss):break
                        powers.append(e);error.append(margin);previous=ins
                    if len(powers)==3:sc.update(electrical_kwh_by_hour=powers,electrical_margin_by_hour=error)
                    row["scenarios"].append({"name":name if name=="baseline" else name+"_"+kind,**sc})
        if not any(s["name"]=="baseline" for s in row["scenarios"]):row.update(status="outside_observed_domain",scenarios=[])
    return out

def live(hass,t,cache,now,thermal_only=False):
    from .thermelyvo_engine.temperature_reader import read_rooms
    from .thermelyvo_engine.telemetry_reader import read_telemetry
    from .thermelyvo_engine.hybrid_evidence import read_modes
    rooms=read_rooms(hass,t);tele=read_telemetry(hass,t,max_age=300);modes=read_modes(hass,t,now)
    result={}
    def read(sid,role):
        q=[x for x in tele if x["group"]=="sources" and x["owner_id"]==sid and x["role"]==role and x["status"]=="reported"]
        return q[0]["value"] if len(q)==1 else None
    for ss,rs,zones in groups(t):
        ids=[s["id"] for s in ss];key="|".join(ids)
        row=cache.get(key,{"source_ids":ids,"names":[s["name"] for s in ss],"types":[s["source_type"] for s in ss],"status":"collecting" if check(t,ss,rs,zones,thermal_only) else ("thermal_hydraulic_evidence_missing" if thermal_only else "independent_meters_missing"),"scenarios":[],"advisory_only":True})
        row={**row}
        if row["status"]=="validated_association":
            ok=True
            for s,base in zip(ss,row["baseline_kw"]):
                sid=s["id"];m=modes.get(sid,{})
                if thermal_only:
                    flow=read(sid,"flow")
                    p=0 if m.get("mode") in ("off","standby") and flow==0 else thermal_power_w(flow,read(sid,"supply_temperature"),read(sid,"return_temperature"),s.get("density_kg_m3"),s.get("cp_j_kgk"))
                else:p=read(sid,"electrical_power" if s["source_type"]=="electric" else "thermal_power")
                if m.get("status")!="reported" or m.get("mode") not in ("heating","off","standby") or not finite(p) or p<0 or abs(p/1000-base)>max(.05,.1*base):ok=False
                if s["source_type"] in HYDRONIC:
                    flow=read(sid,"flow")
                    if not finite(p) or not finite(flow) or (p>0 and (flow<=0 or m.get("mode")!="heating")) or (p==0 and flow!=0):ok=False
                if s["source_type"]=="electric" and finite(p) and ((p>0 and m.get("mode")!="heating") or (p==0 and m.get("mode")=="heating")):ok=False
                if s["source_type"]=="heat_pump" and (read(sid,"defrost") is True or (binding(t,s,"defrost") and read(sid,"defrost") is not False)):ok=False
            for rid,temp in row["initial_rooms"].items():
                room=rooms[rid]
                if not room["readings"] or any(x["status"]!="reported" or x.get("age_seconds",9999)>900 for x in room["readings"]) or not finite(room["heating"]["temperature_c"]) or abs(room["heating"]["temperature_c"]-temp)>.3:ok=False
            if not ok:row.update(status="current_regime_changed",scenarios=[])
        result[key]=row
    return result
