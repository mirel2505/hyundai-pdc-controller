"""Advisory cooling supply-response and condensation screening.

Magnus coefficients over liquid water: WMO Guide to Instruments and Methods
of Observation, annex 4.B (17.62, 243.12 C). The 2 K margin is a conservative
software screening default, not a manufacturer limit or physical interlock.
"""
from .climate_context import forecast_identity
from math import log
from statistics import mean
from itertools import product
from .supply_optimizer import finite,fit_room,fit_power,simulate,source_rooms,competing_sources,isolated_bindings,compare,HOUR
from .thermelyvo_engine.forecast_model import observations
from .thermelyvo_engine.temperature import comfort_bounds
from .thermelyvo_engine.thermal_response import value,regime,capture_time
from .thermelyvo_engine.topology import temperature_conflicts
from .thermelyvo_engine.condensation import configured_margin

MARGIN=2.0
SLOT=300
RADIANT={"floor_water","wall_radiant","ceiling_radiant"}
SUPPORTED=RADIANT|{"fan_coil","radiator"}

def dew_point(t,rh):
    if not finite(t) or not finite(rh) or not 0<=t<=45 or not 0<rh<=100:return None
    a=log(rh/100)+17.62*t/(243.12+t)
    return 243.12*a/(17.62-a)

def _fresh(q,at):
    return q.get("status","reported")=="reported" and finite(q.get("timestamp")) and 0<=at-q["timestamp"]<=900 and finite(q.get("value"))

def room_screen(room,temp,humidity,surfaces,supply):
    dp=dew_point(temp,humidity)
    if dp is None:return {"status":"humidity_missing"}
    margin=configured_margin(room);limit=dp+margin
    result={"dew_point_c":dp,"minimum_screen_supply_c":limit,"margin_c":margin,"status":"screen_clear"}
    if not finite(supply) or not surfaces or any(not finite(v) for v in surfaces):
        result["status"]="surface_or_supply_missing"
    elif min([supply,*surfaces])<limit:
        result["status"]="condensation_risk"
    return result

def _room_bindings(t,r):
    rid=r["id"]
    h=[q for q in t.get("telemetry",[]) if q["group"]=="rooms" and q["owner_id"]==rid and q["role"]=="humidity"]
    surface=[q for q in t.get("telemetry",[]) if q["group"]=="rooms" and q["owner_id"]==rid and q["role"]=="surface_temperature"]
    context=r.get("advanced_context",{})
    types=set(r.get("hub_emitters",[]) or ["floor_water"])
    # Mixed terminals need a distinct local surface for each type. The common
    # room surface is sufficient only for a single declared emitter type.
    local=r.get("hub_terminal",{}).get("profiles",{})
    ids=[local.get(k,{}).get("surface") for k in types]
    if len(types)==1 and surface:ids=[surface[0]["entity_id"]]
    if len(types)>1 and (not all(ids) or len(set(ids))!=len(ids)):ids=[]
    return context.get("humidity") or (h[0]["entity_id"] if len(h)==1 else None),[x for x in ids if x],types

def cooling_rooms(t,s):
    from .thermelyvo_engine.universal_emitters import membership
    m=membership(t);zs=set(s.get("zone_ids",[]));rooms=[r for r in t["rooms"] if m[r["id"]]&zs]
    if not zs or not rooms or any(not x.get("zone_ids") for x in t["sources"]):return []
    if any(not finite(r.get("cooling_target_c")) or not m[r["id"]]<=zs or len(m[r["id"]])!=1 or set(r.get("hub_emitters",[]) or ["floor_water"])-SUPPORTED for r in rooms):return []
    if any(finite(r.get("cooling_target_c")) and not m[r["id"]] for r in t["rooms"]):return []
    mids={m["id"] for m in t["manifolds"] if m["zone_id"] in zs}
    if any(not c.get("room_id") for c in t["circuits"] if c["manifold_id"] in mids):return []
    return rooms

def capture(hass,t,at):
    """Sample explicitly configured room humidity/surfaces without device writes."""
    from .thermelyvo_engine.temperature import temperature_c
    result={}
    for room in t["rooms"]:
        rh,ids,types=_room_bindings(t,room)
        data={}
        for eid in [rh,*ids]:
            if not eid:continue
            state=hass.states.get(eid)
            if state is None:continue
            stamp=(getattr(state,"last_reported",None) or state.last_updated).timestamp()
            if not 0<=at-stamp<=900:continue
            unit=state.attributes.get("unit_of_measurement")
            if eid==rh:
                try:v=float(state.state) if unit=="%" else None
                except (TypeError,ValueError,OverflowError):v=None
                if not finite(v) or not 0<v<=100:continue
            else:v=temperature_c(state.state,unit)
            if finite(v):data[eid]={"value":v,"timestamp":stamp}
        result[room["id"]]=data
    return result

def slot_inputs(t,s,row,at,rooms,thermal_only=False):
    sid=s["id"];bindings={b["role"] for b in t.get("telemetry",[]) if b["group"]=="sources" and b["owner_id"]==sid}
    if regime(row,s,bindings,at)!="cooling":return None
    supply=value(row,sid,"supply_temperature",at,"°C");ret=value(row,sid,"return_temperature",at,"°C");flow=value(row,sid,"flow",at,"m³/h")
    if not all(finite(v) for v in (supply,ret,flow)) or not 0<supply<ret or flow<=0:return None
    for other in competing_sources(t,s):
        roles={b["role"] for b in t["telemetry"] if b["group"]=="sources" and b["owner_id"]==other["id"]}
        if regime(row,other,roles,at)!="off" or value(row,other["id"],"flow",at,"m³/h")!=0:return None
    screens={}
    for r in rooms:
        rid=r["id"];h,ss,kinds=_room_bindings(t,r);data=row.get("hub_cooling_context",{}).get(rid,{})
        humidity=data.get(h,{})
        if not h or h in ss or not _fresh(humidity,at) or not ss or not all(_fresh(data.get(e,{}),at) for e in ss):return None
        air_times=row.get("room_report_times",{}).get(rid,{})
        expected={b["entity_id"] for b in t["bindings"] if b["room_id"]==rid}
        if not expected or set(air_times)!=expected or any(not finite(v) or not 0<=at-v<=900 for v in air_times.values()):return None
        stamps=[*air_times.values(),humidity["timestamp"],*[data[e]["timestamp"] for e in ss]]
        if max(stamps)-min(stamps)>300:return None
        # The air value is associated with a new report from each sensor during the hour.
        troom=row.get("rooms",{}).get(rid)
        screen=room_screen(r,troom,humidity["value"],[data[e]["value"] for e in ss],supply)
        if screen["status"]!="screen_clear":return None
        screens[rid]=screen
    power=value(row,sid,"electrical_power",at,"W") if not thermal_only and s.get("power_boundary_confirmed") is True else None
    return {"supply":supply,"flow":flow,"power":power,"dew":max(v["minimum_screen_supply_c"] for v in screens.values())}

def hour(t,samples,start,thermal_only=False):
    result={}
    for s in t["sources"]:
        if s["source_type"]!="heat_pump":continue
        rooms=cooling_rooms(t,s)
        if not rooms or (competing_sources(t,s) and not isolated_bindings(t,[s,*competing_sources(t,s)])):continue
        values=[]
        for stamp in range(start,start+HOUR,SLOT):
            row=samples.get(str(stamp),{});at=capture_time(row,stamp)
            if at is None:break
            v=slot_inputs(t,s,row,at,rooms,thermal_only)
            if v is None:break
            values.append(v)
        if len(values)!=12:continue
        flow=mean(v["flow"] for v in values)
        if max(v["flow"] for v in values)-min(v["flow"] for v in values)>.15*flow or max(v["supply"] for v in values)-min(v["supply"] for v in values)>2:continue
        power_ids=[b["entity_id"] for b in t["telemetry"] if b["group"]=="sources" and b["owner_id"]==s["id"] and b["role"]=="electrical_power"]
        power=mean(v["power"] for v in values) if len(power_ids)==1 and sum(b["entity_id"]==power_ids[0] for b in t["telemetry"])==1 and all(finite(v["power"]) and v["power"]>0 for v in values) else None
        result[s["id"]]={"supply":mean(v["supply"] for v in values),"flow":flow,"power":power,"dew":max(v["dew"] for v in values)}
    return result

def evaluate(t,reports,epoch,now,thermal_only=False):
    end=int(now)//HOUR*HOUR;reports=[r for r in reports[-720:] if r.get("epoch")==epoch and r.get("start",0)<end];out={}
    for s in t["sources"]:
        if s["source_type"]!="heat_pump":continue
        sid=s["id"];rooms=cooling_rooms(t,s)
        if not rooms:continue
        row=out[sid]={"status":"collecting","scenarios":[],"advisory_only":True}
        forecast_id=forecast_identity(t)
        if not forecast_id:row["status"]="configure_forecast";continue
        if any(not all(_room_bindings(t,r)[:2]) for r in rooms):row["status"]="configure_humidity_surface";continue
        if set(r["id"] for r in rooms)&temperature_conflicts(t):row["status"]="room_data_missing";continue
        # Sign reversal reuses the validated heating regression, while keeping
        # all public temperatures and water-temperature limits in real Celsius.
        signed=[{**r,"heating_target_c":-r["cooling_target_c"],"comfort_lower_c":-comfort_bounds(r)[1],"comfort_upper_c":-comfort_bounds(r)[0]} for r in rooms]
        raw=[]
        for report in reports:
            x=report.get("hub_extended",{}).get("cooling",{}).get(sid)
            if not x or report.get("configuration_changed") or any(v.get("events") or v.get("observed_changes") for v in report.get("hydraulics",{}).values()):continue
            temp={}
            for r in rooms:
                rid=r["id"];obs=report.get("thermal_observation",{}).get("rooms",{}).get(rid,{})
                st=report.get("rooms",{}).get(rid,{}).get("cooling",{})
                if obs.get("sensor_conflict") or not obs.get("report_times") or not all(any(report["start"]<=v<report["start"]+HOUR for v in q.get("reports",[])) for q in obs["report_times"].values()) or st.get("count",0)<11 or not finite(st.get("mean")) or st.get("target_c")!=r["cooling_target_c"] or report.get("advanced_context",{}).get(rid,{}).get("window_open",{}).get("open_observed") is True:break
                temp[rid]=-st["mean"]
            if len(temp)!=len(rooms):continue
            weather=report.get("weather_forecast");outside=report.get("outdoor",{})
            if outside.get("count",0)<11 or not finite(outside.get("mean")):continue
            if not isinstance(weather,dict) or weather.get("entity_id")!=forecast_id:continue
            raw.append({"start":report["start"],"supply":-x["supply"],"flow":x["flow"],"power":x["power"],"dew":x["dew"],"outdoor":-outside["mean"],"temps":temp,"forecast":{**weather,"points":{k:-v for k,v in weather.get("points",{}).items() if finite(v)}}})
        row["eligible_hours"]=len(raw)
        if not raw or raw[-1]["start"]!=end-HOUR:row["status"]="current_cooling_missing";continue
        latest=raw[-1];rows=[r for r in raw if abs(r["flow"]-latest["flow"])<=.1*latest["flow"]]
        f=latest["forecast"];weather=[f["points"].get(str(end+i*HOUR)) for i in range(3)]
        if not all(finite(v) for v in weather) or not finite(f.get("issued_at")) or not latest["start"]<=f["issued_at"]<end:row["status"]="forecast_missing";continue
        models={r["id"]:fit_room(rows,r["id"],r["heating_target_c"]) for r in signed}
        if any(v is None for v in models.values()):row["status"]="model_not_validated";continue
        power=None if thermal_only else fit_power(rows);recent=[r["dew"] for r in raw if r["start"]>=end-48*HOUR]
        # Historical screening bound, not a forecast of humidity.
        floor=max(recent)
        row.update(status="validated_association",minimum_screen_supply_c=floor,baseline_supply_c=-latest["supply"],baseline_flow_m3h=latest["flow"],initial_rooms={k:-v for k,v in latest["temps"].items()},power_margin_w=power["margin_w"] if power else None,room_tests={k:v["test"] for k,v in models.items()})
        base=latest["supply"]
        for offsets in product((-1,0,1),repeat=3):
            supplies=[base+i for i in offsets]
            if any(-v<floor for v in supplies):continue
            sc=simulate(models,signed,latest,weather,supplies,power)
            if sc is None:continue
            for step in sc["steps"]:
                step["supply_c"]=-step["supply_c"];step["outdoor_c"]=-step["outdoor_c"]
                for v in step["rooms"].values():v["temperature_c"]=-v["temperature_c"]
            name="baseline" if offsets==(0,0,0) else "cool_"+str(offsets)
            row["scenarios"].append({"name":name,**sc})
        if not any(x["name"]=="baseline" for x in row["scenarios"]):row.update(status="outside_observed_domain",scenarios=[])
    return out

def live(hass,t,cache,now):
    from .thermelyvo_engine.temperature_reader import read_rooms
    from .thermelyvo_engine.telemetry_reader import read_telemetry
    from .thermelyvo_engine.hybrid_evidence import read_modes
    rooms=read_rooms(hass,t);context=capture(hass,t,now)
    tele=read_telemetry(hass,t,max_age=900);modes=read_modes(hass,t,now)
    def reading(sid,role):
        q=[x for x in tele if x["group"]=="sources" and x["owner_id"]==sid and x["role"]==role and x["status"]=="reported"]
        return q[0]["value"] if len(q)==1 else None
    result={}
    for s in t["sources"]:
        if s["source_type"]!="heat_pump":continue
        sid=s["id"];rs=cooling_rooms(t,s)
        if not rs:continue
        mode=modes.get(sid,{});active=mode.get("status")=="reported" and mode.get("mode")=="cooling"
        supply=reading(sid,"supply_temperature");flow=reading(sid,"flow")
        screens={}
        for r in rs:
            rid=r["id"];h,ss,_=_room_bindings(t,r);data=context.get(rid,{});room=rooms[rid]
            temp=room["cooling"]["temperature_c"] if room["readings"] and all(q["status"]=="reported" and q.get("age_seconds",9999)<=900 for q in room["readings"]) else None
            from datetime import datetime
            try:stamps=[datetime.fromisoformat(x["reported_at"]).timestamp() for x in room["readings"]]+[data[e]["timestamp"] for e in [h,*ss]]
            except (TypeError,ValueError,KeyError):stamps=[]
            if not stamps or max(stamps)-min(stamps)>300 or h in ss:temp=None
            screens[rid]=room_screen(r,temp,data.get(h,{}).get("value"),[data.get(e,{}).get("value") for e in ss],supply)
        row=cache.get(sid,{"status":"collecting","scenarios":[],"advisory_only":True})
        row={**row,"condensation":screens,"active_cooling":active}
        if not active:row.update(status="cooling_inactive",scenarios=[])
        elif any(q["status"]!="screen_clear" for q in screens.values()):row.update(status="condensation_screen_blocked",scenarios=[])
        elif row["status"]=="validated_association":
            bound=max(row["minimum_screen_supply_c"],max(q["minimum_screen_supply_c"] for q in screens.values()))
            changed=not finite(supply) or abs(supply-row["baseline_supply_c"])>1 or not finite(flow) or abs(flow-row["baseline_flow_m3h"])>.1*row["baseline_flow_m3h"]
            for other in competing_sources(t,s):
                m=modes.get(other["id"],{})
                if m.get("status")!="reported" or m.get("mode")!="off" or reading(other["id"],"flow")!=0:changed=True
            if any(not finite(rooms[rid]["cooling"]["temperature_c"]) or abs(rooms[rid]["cooling"]["temperature_c"]-v)>.3 for rid,v in row["initial_rooms"].items()):changed=True
            if changed:row.update(status="current_regime_changed",scenarios=[])
            else:
                row["minimum_screen_supply_c"]=bound
                row["scenarios"]=[q for q in row["scenarios"] if all(h["supply_c"]>=bound for h in q["steps"])]
                if not any(q["name"]=="baseline" for q in row["scenarios"]):row.update(status="condensation_screen_blocked",scenarios=[])
        result[sid]=row
    return result
