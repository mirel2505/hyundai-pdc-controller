"""Emitter-specific observations and declared reference scenarios; no equipment writes."""
from copy import deepcopy
from math import isfinite
from statistics import mean
from homeassistant.util import dt as dt_util
from .curve_gate import coupled_zones
from .sensor_quality import quality_flags
from .temperature import temperature_c,comfort_bounds,error_within
from .topology import temperature_conflicts

KEY="hub_terminal"
TYPES={"floor_water","radiator","fan_coil","wall_radiant","ceiling_radiant","floor_electric","other"}
FIELDS={
    "floor_water":{},
    "radiator":{"rated_w":(1,100000),"rated_delta_c":(1,100),"exponent":(.5,3)},
    "fan_coil":{"low_delta_c":(1,100),"high_delta_c":(1,100),"low_w":(1,100000),"high_w":(1,100000)},
    "wall_radiant":{"area_m2":(.1,10000),"coefficient_w_m2k":(.1,100)},
    "ceiling_radiant":{"area_m2":(.1,10000),"coefficient_w_m2k":(.1,100)},
    "floor_electric":{"rated_w":(1,100000)},
    "other":{},
}
SENSORS={
    "floor_water":(),"radiator":("supply","return"),
    "fan_coil":("supply","return","fan_state"),
    "wall_radiant":("surface",),"ceiling_radiant":("surface",),
    "floor_electric":("electric_power",),"other":(),
}
GUIDANCE={"floor_water":"review_floor_balance","radiator":"review_radiator_valve_and_delivery","fan_coil":"review_fan_stage_filter_and_delivery","wall_radiant":"review_wall_circuit_and_surface","ceiling_radiant":"review_ceiling_circuit_and_surface","floor_electric":"review_thermostat_and_floor_limit","other":"review_documented_terminal"}
DAY=86400
SLOT=300

def finite(v):return type(v) in (int,float) and isfinite(v)

def configure(hass,t,rid,payload):
    out=deepcopy(t);room=next((r for r in out["rooms"] if r["id"]==rid),None)
    if room is None:raise ValueError("invalid_reference")
    if payload is None:room.pop(KEY,None);return out
    if not isinstance(payload,dict) or set(payload)!={"zone_id","profiles","reference"}:raise ValueError("invalid_terminal_configuration")
    zone=payload["zone_id"]
    if zone not in {z["id"] for z in out["zones"]}:raise ValueError("invalid_zone")
    profiles=payload["profiles"];reference=payload["reference"]
    if not isinstance(profiles,dict) or not profiles or not set(profiles)<=set(room.get("hub_emitters",[])) or not isinstance(reference,str) or len(reference)>300:raise ValueError("invalid_terminal_profile")
    normalized={}
    for kind,p in profiles.items():
        if kind not in TYPES or not isinstance(p,dict) or not set(p)<=set(FIELDS[kind])|set(SENSORS[kind])|({"fan_setting"} if kind=="fan_coil" else set()):raise ValueError("invalid_terminal_profile")
        q={}
        for field,v in p.items():
            if v is None or v=="":continue
            if field in FIELDS[kind]:
                lo,hi=FIELDS[kind][field]
                if not finite(v) or not lo<=v<=hi:raise ValueError("invalid_reference_value")
            elif field=="fan_setting":
                if not isinstance(v,str) or len(v)>120:raise ValueError("invalid_fan_setting")
            else:
                if not isinstance(v,str) or not v.startswith(("sensor.","select.") if field=="fan_state" else ("sensor.",)):raise ValueError("invalid_terminal_entity")
                state=hass.states.get(v)
                from homeassistant.helpers import entity_registry as er
                reg=er.async_get(hass).async_get(v)
                if (state is None and reg is None) or (reg is not None and reg.disabled_by is not None):raise ValueError("invalid_terminal_entity")
                if state and state.state not in ("unknown","unavailable") and field!="fan_state":
                    allowed=("W","kW") if field=="electric_power" else ("°C","°F","K","C","F")
                    if state.attributes.get("unit_of_measurement") not in allowed:raise ValueError("invalid_terminal_unit")
            q[field]=v
        if kind=="fan_coil" and all(k in q for k in FIELDS[kind]) and not (q["low_delta_c"]<q["high_delta_c"] and q["low_w"]<=q["high_w"]):raise ValueError("invalid_fan_coil_reference")
        if kind in ("wall_radiant","ceiling_radiant") and q.get("area_m2",0)>10000:raise ValueError("invalid_reference_value")
        if q.get("supply") and q.get("supply")==q.get("return"):raise ValueError("shared_terminal_sensor")
        if any(k in q for k in FIELDS[kind]) and not reference.strip():raise ValueError("terminal_reference_required")
        normalized[kind]=q
    room[KEY]={"zone_id":zone,"profiles":normalized,"reference":reference.strip()}
    return out

def membership(t):
    mids={m["id"]:m["zone_id"] for m in t["manifolds"]}
    result={r["id"]:set() for r in t["rooms"]}
    for c in t["circuits"]:
        if c.get("room_id") in result and c["manifold_id"] in mids:result[c["room_id"]].add(mids[c["manifold_id"]])
    for r in t["rooms"]:
        if r.get(KEY,{}).get("zone_id"):result[r["id"]].add(r[KEY]["zone_id"])
    return result

def _room_window(rooms,series,start,end,mode):
    ids=[r["id"] for r in rooms]
    outdoor=series.get("__outdoor__",{})
    keys=[str(ts) for ts in range(start,end,SLOT) if finite(outdoor.get(str(ts))) and all(finite(series.get(i,{}).get(str(ts))) for i in ids)]
    expected=(end-start)//SLOT
    if len(keys)<.9*expected:return None
    target={r["id"]:r[mode+"_target_c"] for r in rooms}
    areas=[r.get("area_m2") for r in rooms]
    weights=areas if all(finite(a) and a>0 for a in areas) else [1]*len(rooms)
    errors={i:[] for i in ids};residual={i:[] for i in ids}
    for key in keys:
        v=[series[i][key]-target[i] for i in ids]
        common=sum(e*w for e,w in zip(v,weights))/sum(weights)
        for i,e in zip(ids,v):errors[i].append(e);residual[i].append(e-common)
    return {"coverage":len(keys)/expected,"outdoor_c":mean(outdoor[k] for k in keys),"errors":errors,"residual":residual}

def analyze(t,series,now,since,mode="heating",journal=()):
    """48h terminal imbalance, 24h relative balance; hypotheses require review."""
    result={}
    if mode not in ("heating","cooling"):return result
    members=membership(t);zones={z["id"] for z in t["zones"]}
    candidates=[r for r in t["rooms"] if r.get(KEY) or set(r.get("hub_emitters",[]))-{"floor_water"}]
    for room in candidates:
        rid=room["id"];terminal=room.get(KEY,{});z=terminal.get("zone_id")
        row=result[rid]={"status":"configure_terminal","direction":None,"coverage":0,"advisory_only":True,"review_required":True,"types":list(room.get("hub_emitters",[])),"guidance":[GUIDANCE[k] for k in room.get("hub_emitters",[]) if k in GUIDANCE]}
        if z not in zones or members[rid]!={z} or set(terminal.get("profiles",{}))!=set(room.get("hub_emitters",[])):continue
        group=coupled_zones(t,z)
        all_targets=[r for r in t["rooms"] if finite(r.get(mode+"_target_c"))]
        if any(not members[r["id"]] or not members[r["id"]]<=zones for r in all_targets):row["status"]="configure_rooms";continue
        rooms=[r for r in all_targets if members[r["id"]]&group]
        if not rooms or rid not in {r["id"] for r in rooms} or any(not members[r["id"]]<=group or len(members[r["id"]])!=1 for r in rooms):row["status"]="configure_rooms";continue
        ids={r["id"] for r in rooms};bound={b["room_id"] for b in t["bindings"]}
        if not ids<=bound or ids&temperature_conflicts(t) or not t.get("outdoor_entity_id"):row["status"]="configure_rooms";continue
        end=int(now)//SLOT*SLOT
        # A manual flow intervention in any coupled zone invalidates the window.
        from datetime import datetime
        from .flow_observations import intervention_events
        mids={m["id"] for m in t["manifolds"] if m["zone_id"] in group}
        relevant=[j for j in journal if j.get("manifold_id") in mids]
        changes=intervention_events(relevant)
        local_since=since
        if finite(since):
            try:
                stamps=[datetime.fromisoformat(j["timestamp"]).timestamp() for j in changes]
                if stamps:local_since=max(since,max(stamps))
            except (TypeError,ValueError,KeyError):local_since=None
        if not finite(local_since) or local_since>end-DAY:row["status"]="collecting";continue
        if quality_flags(series,ids,max(end-2*DAY,int((local_since+SLOT-1)//SLOT)*SLOT),end):row["status"]="sensor_quality_review";continue
        # The 24-hour gate checks every aligned sample of every hour, not a daily mean.
        hours=[_room_window(rooms,series,a,a+3600,mode) for a in range(end-DAY,end,3600)]
        if any(h is None for h in hours):row["status"]="insufficient_data";continue
        balanced=all(all(abs(e)<=.3+1e-9 for e in h["residual"][r["id"]]) for h in hours for r in rooms)
        row["coverage"]=min(h["coverage"] for h in hours);row["balance_hours"]=24 if balanced else 0
        row["mean_error_c"]=mean(e for h in hours for e in h["errors"][rid])
        row["within_configured_comfort"]=all(all(error_within(e,comfort_bounds(r)) for e in h["errors"][r["id"]]) for h in hours for r in rooms)
        if balanced:
            if all(all(abs(e)<=.3+1e-9 for e in h["errors"][r["id"]]) for h in hours for r in rooms):
                row["status"]="near_targets";continue
            # Cooling never receives a supply-direction recommendation here;
            # condensation and terminal-specific limits require separate review.
            if mode=="cooling":row["status"]="review_cooling_and_condensation";continue
            cold=all(all(e < -.3 for e in h["errors"][r["id"]]) for h in hours for r in rooms)
            warm=all(all(e > .3 for e in h["errors"][r["id"]]) for h in hours for r in rooms)
            comparable=all(h["outdoor_c"]<min(r["heating_target_c"] for r in rooms)-3 for h in hours)
            hydronic=all(set(r.get("hub_emitters",[]) or ["floor_water"])<={"floor_water","radiator","fan_coil","wall_radiant","ceiling_radiant"} for r in rooms)
            sources=[s for s in t["sources"] if set(s.get("zone_ids",[]))&group]
            single_source=len(sources)==1 and group<=set(sources[0].get("zone_ids",[])) and sources[0].get("source_type") in ("heat_pump","gas","biomass","district")
            if comparable and (cold or warm):
                row.update(status="review_common_delivery",direction="raise" if cold else "lower",common_supply_candidate=bool(hydronic and single_source))
            else:row["status"]="common_not_persistent"
            continue
        if local_since>end-2*DAY:row["status"]="collecting_48h";continue
        days=[_room_window(rooms,series,a,a+DAY,mode) for a in (end-2*DAY,end-DAY)]
        if any(d is None for d in days):row["status"]="insufficient_data";continue
        row["coverage"]=min(d["coverage"] for d in days)
        if abs(days[0]["outdoor_c"]-days[1]["outdoor_c"])>2:row["status"]="weather_not_comparable";continue
        residual=[mean(d["residual"][rid]) for d in days];row["relative_error_c"]=residual
        tol=.3
        def persistent(sign):return all(sum(sign*e>tol for e in d["residual"][rid])/len(d["residual"][rid])>=.9 for d in days)
        if mode=="cooling":row["status"]="review_cooling_and_condensation";continue
        if persistent(-1) or persistent(1):
            row.update(status="review_local_delivery",direction="increase" if persistent(-1) else "decrease")
        else:row["status"]="imbalance_not_persistent"
    return result

def _sample(hass,eid,kind,now):
    if not eid:return None
    s=hass.states.get(eid)
    if s is None or s.state in ("unknown","unavailable"):return None
    stamp=(getattr(s,"last_reported",None) or s.last_updated).timestamp()
    if not 0<=now-stamp<=300:return None
    unit=s.attributes.get("unit_of_measurement")
    if kind=="temperature":v=temperature_c(s.state,unit)
    elif kind=="raw":v=s.state
    else:
        try:v=float(s.state)*({"W":1,"kW":1000}[unit])
        except (ValueError,TypeError,KeyError,OverflowError):return None
        if not finite(v) or v<0:return None
    return (v,stamp,eid) if v is not None else None

def reference_output(kind,profile,room_c,samples):
    """User-declared manufacturer scenario; not calibrated actual delivered heat."""
    if not finite(room_c):return None
    def val(k):
        x=samples.get(k);return x[0] if x else None
    if kind in ("radiator","fan_coil"):
        a,b=samples.get("supply"),samples.get("return")
        if not a or not b or a[2]==b[2] or abs(a[1]-b[1])>5 or a[0]<b[0] or b[0]<=room_c:return None
        delta=(a[0]+b[0])/2-room_c
        if kind=="radiator" and all(finite(profile.get(k)) for k in FIELDS[kind]):
            return {"reference_w":profile["rated_w"]*(delta/profile["rated_delta_c"])**profile["exponent"],"basis":"declared_radiator_power_law"}
        if kind=="fan_coil" and all(finite(profile.get(k)) for k in FIELDS[kind]):
            low,high=profile["low_delta_c"],profile["high_delta_c"]
            if not low<=delta<=high or not profile.get("fan_setting") or val("fan_state")!=profile["fan_setting"]:return None
            if abs(samples["fan_state"][1]-a[1])>5:return None
            return {"reference_w":profile["low_w"]+(delta-low)/(high-low)*(profile["high_w"]-profile["low_w"]),"basis":"declared_fan_coil_interpolation"}
    if kind in ("wall_radiant","ceiling_radiant") and finite(val("surface")) and val("surface")>=room_c and all(finite(profile.get(k)) for k in FIELDS[kind]):
        return {"reference_w":profile["area_m2"]*profile["coefficient_w_m2k"]*(val("surface")-room_c),"basis":"declared_surface_exchange"}
    if kind=="floor_electric" and finite(val("electric_power")):
        return {"electric_w":val("electric_power"),"rated_w":profile.get("rated_w"),"basis":"measured_electric_input_not_room_heat"}
    return None

def overview(hass,t,history,rooms,journal=()):
    now=dt_util.utcnow().timestamp()
    since=history.configuration_since if history and not history.save_failed and history.configuration_hash==history.fingerprint(t) else None
    series=history.data if history else {}
    result={mode:analyze(t,series,now,since,mode,journal) for mode in ("heating","cooling")}
    for room in t["rooms"]:
        rid=room["id"];terminal=room.get(KEY,{})
        live=rooms.get(rid,{})
        # All configured room readings must be fresh before reference scenarios.
        readings=live.get("readings",[])
        if not readings or any(r.get("status")!="reported" or not finite(r.get("age_seconds")) or not 0<=r["age_seconds"]<=300 for r in readings):continue
        value=live.get("heating",{}).get("temperature_c")
        row=result["heating"].get(rid)
        if row is None:continue
        outputs={}
        for kind,p in terminal.get("profiles",{}).items():
            samples={k:_sample(hass,p.get(k),"raw" if k=="fan_state" else "power" if k=="electric_power" else "temperature",now) for k in SENSORS[kind]}
            if samples and any(x is None for x in samples.values()):continue
            if samples:
                from datetime import datetime
                stamps=[datetime.fromisoformat(r["reported_at"]).timestamp() for r in readings if r.get("reported_at")]
                if len(stamps)!=len(readings) or max(stamps+[x[1] for x in samples.values()])-min(stamps+[x[1] for x in samples.values()])>5:continue
            estimate=reference_output(kind,p,value,samples)
            if estimate:outputs[kind]=estimate
        row["references"]=outputs
    return result
