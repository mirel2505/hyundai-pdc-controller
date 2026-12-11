"""Three-node hourly thermal network; conditionally estimated inputs.

Separate air, slab, wall states, passive conductance and neighbor coupling.
No automatic control; no inference that surface temperature equals mass core.
Declared parameters, no hidden default capacities or gains.
"""
from collections import defaultdict
from math import isfinite
from statistics import mean,median
from .forecast_model import solve

HOUR=3600
def finite(v):
    return type(v) in (float,int) and isfinite(v)

def series_conductance(equivalent,inner):
    if equivalent==0: return 0.
    if not finite(equivalent) or not finite(inner) or not 0<equivalent<inner:
        return None
    return 1/(1/equivalent-1/inner)

def network(inv,settings):
    caps=inv.get("capacity_wh_k",{})
    if not inv.get("complete_envelope") or not all(finite(caps.get(k)) and caps[k]>0 for k in ("air","screed","wall")):
        return None
    keys=("slab_air_h_w_k","wall_air_h_w_k","slab_capacity_fraction","wall_capacity_fraction","solar_to_slab_fraction")
    if not all(finite(settings.get(k)) for k in keys): return None
    hs,hw,fs,fw,solar=(settings[k] for k in keys)
    if not (hs>0 and hw>0 and 0<fs<=1 and 0<fw<=1 and 0<=solar<=1): return None
    wall=inv["conductance_w_k"]["wall"]
    wo=series_conductance(wall,hw)
    sg=series_conductance(inv["ground_h_w_k"],hs)
    if wo is None or sg is None: return None
    direct=inv["outdoor_h_w_k"]-wall
    if direct<0: return None
    return {"capacity":[caps["air"],caps["screed"]*fs,caps["wall"]*fw],
            "slab_air":hs,"wall_air":hw,"wall_outdoor":wo,"slab_ground":sg,
            "direct_outdoor":direct,"solar_to_slab":solar}

def step(net,states,inputs,*,dt=1/12):
    """Implicit Euler, SI W and Wh, stable for small air thermal mass."""
    if len(states)!=3 or not all(finite(x) for x in states) or not finite(dt) or dt<=0:
        return None
    a,s,w=net["capacity"]
    hs,hw,wo,sg,ho=(net[k] for k in ("slab_air","wall_air","wall_outdoor","slab_ground","direct_outdoor"))
    o,g,heat,internal,solar=(inputs[k] for k in ("outdoor_c","ground_c","heat_w","internal_w","solar_w"))
    peers=inputs.get("neighbors",[])
    if not all(finite(x) for x in (o,g,heat,internal,solar)) or not all(finite(h) and h>=0 and finite(t) for h,t in peers): return None
    peer_h=sum(h for h,t in peers)
    frac=net["solar_to_slab"]
    mat=[[a/dt+hs+hw+ho+peer_h,-hs,-hw],[-hs,s/dt+hs+sg,0],[-hw,0,w/dt+hw+wo]]
    rhs=[a/dt*states[0]+ho*o+internal+solar*(1-frac)+sum(h*t for h,t in peers),
         s/dt*states[1]+sg*g+heat+solar*frac,w/dt*states[2]+wo*o]
    return solve(mat,rhs)

def simulate_hour(net,states,inputs):
    for _ in range(12):
        states=step(net,states,inputs)
        if states is None or any(not -40<=x<=100 for x in states):
            return None
    return states

def neighbors(topology,rid):
    links={}
    valid={r["id"] for r in topology.get("rooms",[])}
    room=next(r for r in topology["rooms"] if r["id"]==rid)
    for k,v in room.get("advanced_context",{}).get("neighbors",{}).items():
        if k not in valid or k==rid or not finite(v) or v<=0: return None
        links[k]=v
    for other in topology["rooms"]:
        v=other.get("advanced_context",{}).get("neighbors",{}).get(rid)
        if v is not None:
            if other["id"] in links and links[other["id"]]!=v: return None
            if other["id"]==rid or not finite(v) or v<=0: return None
            links[other["id"]]=v
    return links

def hourly(topology,observation,physics,context,distribution):
    # The existing slab model is not a universal emitter model.
    excluded={r["id"] for r in topology.get("rooms",[]) if set(r.get("hub_emitters",[]))-{"floor_water"}}
    physics={k:v for k,v in physics.items() if k not in excluded}
    out={}
    for room in topology.get("rooms",[]):
        rid=room["id"]; v=physics.get(rid); p=room.get("advanced_context",{})
        if not v: continue
        row={"name":room["name"],"status":"insufficient_evidence"}
        out[rid]=row
        inv=v["inventory"]
        obs=observation.get("rooms",{}).get(rid,{})
        if obs.get("status") not in ("observed_heating","observed_off") or not all(finite(obs.get(k)) for k in ("temperature_c","outdoor_c")):
            continue
        temp=obs["temperature_c"];outdoor=obs["outdoor_c"]
        row.update(temperature_c=temp,outdoor_c=outdoor,target_c=room.get("heating_target_c"))
        own=context.get(rid,{})
        def measured(owner,key):
            s=owner.get(key,{})
            return s.get("mean") if s.get("slots",0)>=11 and s.get("distinct_reports",0)>=1 and finite(s.get("mean")) else None
        # A known open window invalidates model input; no extrapolated air changes.
        if own.get("window_open",{}).get("open_observed") is True:
            row["status"]="open_window_observed";continue
        if p.get("window_open") and own.get("window_open",{}).get("slots",0)<11:
            continue
        heat=None;basis=None
        if v.get("status")=="observed_off":
            heat=0.;basis="observed_off"
        elif v.get("status")=="estimated_room_heat" and finite(v.get("allocated_heat_w")):
            heat=v["allocated_heat_w"];basis="recent_manual_allocation"
        elif p.get("use_adaptive_distribution") is True and inv.get("allocation_confirmed"):
            sid=obs.get("source_id");d=distribution.get(sid,{});q=d.get("rooms",{}).get(rid,{})
            source=observation.get("sources",{}).get(sid,{})
            f=q.get("estimated_lmin");total=d.get("source_flow_m3h");power=source.get("aligned_calculated_heat_w")
            if all(finite(x) for x in (f,total,power)) and total>0 and power>0:
                heat=power*f*.06/total;basis="conditional_historical_distribution"
                row["distribution_age_h"]=d["age_h"]
                row["distribution_spread_lmin"]=q["share_spread_lmin"]
        if heat is not None:
            row.update(heat_w=heat,heat_basis=basis,source_id=obs.get("source_id"))
        # Explicit zero-gain scenario if no gain sensor is configured, not a
        # claim that no occupants/solar gains exist. Declared model is evaluated.
        gains={}
        for role in ("internal_gain","solar_gain"):
            x=measured(own,role)
            if x is None and not p.get(role) and p.get("zero_gain_scenario") is True: x=0.
            if x is not None: gains[role]=x
        # Do not train associations using a declared zero for an unmeasured gain.
        for role,x in gains.items():
            if p.get(role): row[role+"_w"]=x
        if len(gains)==2:
            row["gain_basis"]="declared_zero_where_unmeasured" if not p.get("internal_gain") or not p.get("solar_gain") else "reported_gains"
        for k in ("wind_speed","outdoor_humidity","solar_irradiance","ground_temperature"):
            x=measured(context.get("site",{}),k)
            if x is not None: row[k]=x
        humidity=measured(own,"humidity")
        if humidity is not None: row["humidity"]=humidity
        ground=row.get("ground_temperature",inv.get("ground_temperature_c"))
        if inv.get("complete_envelope") and (inv["ground_h_w_k"]==0 or finite(ground)):
            if not finite(ground): ground=outdoor
            row["target_loss_w"]=max(0,inv["outdoor_h_w_k"]*(room["heating_target_c"]-outdoor)+inv["ground_h_w_k"]*(room["heating_target_c"]-ground)) if finite(room.get("heating_target_c")) else None
        links=neighbors(topology,rid)
        if links is None: continue
        peer=[]
        for k,h in links.items():
            n=observation.get("rooms",{}).get(k,{})
            if n.get("status") not in ("observed_heating","observed_off") or not finite(n.get("temperature_c")): break
            peer.append([h,n["temperature_c"]])
        else:
            row["neighbor_exchange_w"]=sum(h*(t-temp) for h,t in peer)
            net=network(inv,p)
            if net is None or heat is None or len(gains)!=2 or not finite(ground): continue
            row["network"]=net
            row["inputs"]={"outdoor_c":outdoor,"ground_c":ground,"heat_w":heat,
                           "internal_w":gains["internal_gain"],"solar_w":gains["solar_gain"],"neighbors":peer}
            row["status"]="dynamic_inputs"
            # Optional sensors explicitly declared as representative mass
            # temperature; otherwise latent nodes are initialized from room air.
            for k in ("slab_temperature","wall_temperature"):
                x=measured(own,k)
                if x is not None: row[k]=x
    return out

def summarize(reports,now):
    rows=sorted(reports,key=lambda r:r["start"])[-720:]
    data=defaultdict(list)
    for r in rows:
        flagged={rid for a in r.get("diagnostics",{}).values() for rid in a.get("sensor_quality",{})}
        if r.get("configuration_changed") or any(x.get("events") or x.get("observed_changes") for x in r.get("hydraulics",{}).values()): continue
        for rid,v in r.get("dynamic_rooms",{}).items():
            if rid not in flagged: data[(r.get("epoch"),rid)].append((r["start"],v))
    result=[]
    for (epoch,rid),series in data.items():
        last_t,last=series[-1]
        item={"epoch":epoch,"room_id":rid,"room":last["name"],"last_hour":last_t,
              "last_observation":{k:v for k,v in last.items() if k not in ("inputs","network")},"status":"collecting","advisory_only":True}
        result.append(item)
        # Observed near-steady allocated heat by outdoor band. Conditional
        # input, not a measurement of room heat loss or a design load.
        stable=defaultdict(list)
        for i in range(5,len(series)):
            seq=series[i-5:i+1]
            vs=[v for _,v in seq]
            if seq[-1][0]-seq[0][0]!=5*HOUR or any(not all(finite(v.get(k)) for k in ("temperature_c","target_c","outdoor_c","heat_w")) for v in vs): continue
            if any(abs(v["temperature_c"]-v["target_c"])>.3 or v["heat_w"]<=0 or v.get("status")=="open_window_observed" for v in vs): continue
            if max(v["temperature_c"] for v in vs)-min(v["temperature_c"] for v in vs)>.3 or max(v["outdoor_c"] for v in vs)-min(v["outdoor_c"] for v in vs)>2: continue
            if len({(v.get("heat_basis"),v.get("source_id")) for v in vs})!=1: continue
            if i>=6 and seq[-1][0]//HOUR%6!=0: continue
            key=(5*int(mean(v["outdoor_c"] for v in vs)//5),vs[-1]["heat_basis"])
            stable[key].append(mean(v["heat_w"] for v in vs))
        item["environment_associations"]=environment_associations(series)
        item["load_observations"]=[{"outdoor_band_start_c":k[0],"basis":k[1],"windows":len(v),"median_heat_w":median(v),"min_heat_w":min(v),"max_heat_w":max(v)} for k,v in stable.items() if len(v)>=3]
        # Fixed declared network, no test-set parameter search. Simulate
        # sequentially with measured inputs, 24h warm-up of latent nodes.
        examples=[]
        states=None;prev=None;run=0;prior_delta=None
        for t,v in series:
            if v.get("status")!="dynamic_inputs" or prev is None or t-prev[0]!=HOUR or v["network"]!=prev[1].get("network"):
                states=None;run=0;prior_delta=None
            if v.get("status")!="dynamic_inputs":
                prev=None;continue
            if states is None:
                states=[v["temperature_c"],v.get("slab_temperature",v["temperature_c"]),v.get("wall_temperature",v["temperature_c"])]
                prev=(t,v);continue
            old=prev[1]
            predicted=simulate_hour(old["network"],states,old["inputs"])
            if predicted is None:
                states=None;prev=None;run=0;prior_delta=None;continue
            run+=1
            delta=v["temperature_c"]-old["temperature_c"]
            if run>=24 and prior_delta is not None:
                examples.append((t,abs(predicted[0]-v["temperature_c"]),abs(delta),abs(delta-prior_delta)))
            prior_delta=delta
            # The next step is initialized from observed air only; latent
            # masses evolve, optional measured mass readings anchor them.
            states=[v["temperature_c"],v.get("slab_temperature",predicted[1]),v.get("wall_temperature",predicted[2])]
            prev=(t,v)
        item["eligible_examples"]=len(examples)
        if len(examples)<120 or examples[-1][0]-examples[0][0]<7*24*HOUR:
            continue
        n=len(examples);test=examples[int(n*.8):]
        if len(test)<24: continue
        error=mean(e for _,e,_,_ in test);persistence=mean(b for _,_,b,_ in test)
        trend=mean(b for _,_,_,b in test);baseline=min(persistence,trend)
        item["test"]={"mae_c":error,"persistence_mae_c":persistence,"trend_mae_c":trend,"count":len(test)}
        if baseline<=.02 or error>.3 or error>.9*baseline:
            item["status"]="not_validated";continue
        item["status"]="holdout_passed"
        # Conditional one-hour scenario only; no forecast without fresh state.
        if states is not None and prev and prev[0]==last_t==int(now)//HOUR*HOUR-HOUR and last.get("status")=="dynamic_inputs":
            prediction=simulate_hour(last["network"],states,last["inputs"])
            if prediction is not None and abs(prediction[0]-last["temperature_c"])<=2:
                item["next_hour"]={"air_c":prediction[0],"slab_c":prediction[1],"wall_c":prediction[2],
                                  "basis":"constant_latest_inputs_conditional"}
    return result

def environment_associations(series):
    """Matched descriptive rate contrasts; not causal coefficients."""
    fields={"wind_speed":(2,5),"humidity":(40,60),"outdoor_humidity":(50,80),
            "solar_irradiance":(50,200),"solar_gain_w":(20,200),"internal_gain_w":(20,200),
            "ground_temperature":(5,12)}
    buckets=defaultdict(lambda:{"low":[],"high":[]})
    for (t,a),(u,b) in zip(series,series[1:]):
        if u-t!=HOUR or any(v.get("status")=="open_window_observed" for v in (a,b)):
            continue
        if not all(finite(v.get(k)) for v in (a,b) for k in ("temperature_c","outdoor_c","heat_w")):
            continue
        if abs(a["outdoor_c"]-b["outdoor_c"])>2 or abs(a["heat_w"]-b["heat_w"])>150 or a.get("heat_basis")!=b.get("heat_basis") or a.get("source_id")!=b.get("source_id"):
            continue
        rate=b["temperature_c"]-a["temperature_c"]
        if abs(rate)>1:continue
        for key,(low,high) in fields.items():
            value=a.get(key)
            if not finite(value):continue
            category="low" if value<=low else "high" if value>=high else None
            if category:
                group=(key,2*int(a["outdoor_c"]//2),200*int(a["heat_w"]//200),int(a["temperature_c"]),a.get("heat_basis"),a.get("source_id"))
                buckets[group][category].append((t,rate))
    out=[]
    for group,v in buckets.items():
        lo,hi=v["low"],v["high"]
        if min(len(lo),len(hi))<6 or min(len({t//86400 for t,_ in lo}),len({t//86400 for t,_ in hi}))<3:
            continue
        diff=median(x for _,x in hi)-median(x for _,x in lo)
        if abs(diff)<.1:continue
        key,outdoor,heat,temp,basis,sid=group
        out.append({"role":key,"low_threshold":fields[key][0],"high_threshold":fields[key][1],
                    "outdoor_band_start_c":outdoor,"heat_band_start_w":heat,"indoor_band_start_c":temp,
                    "low_count":len(lo),"high_count":len(hi),"rate_difference_c_h":diff,
                    "heat_basis":basis,"source_id":sid,"basis":"matched_association_not_causation"})
    return sorted(out,key=lambda x:abs(x["rate_difference_c_h"]),reverse=True)[:12]
