"""Explicit requests to documented auxiliary controllers, never raw relay sequencing."""
from copy import deepcopy
from math import ceil,floor
import asyncio
from homeassistant.util import dt as dt_util
from .cascade_control import state_for
from .source_control import control_entities,finite,validate_value

ROLES={"dhw_tank":{"target":"number","priority":"select"},"circulator":{"speed_request":"number","mode":"select"},"mixing_valve":{"target":"number","mode":"select"},"three_way_valve":{"mode":"select"},"actuator":{"mode":"select"},"heater_stage":{"mode":"select"}}

def conflicts(t,identifier,bindings):
    targets=set(bindings.values())
    for s in t["sources"]:
        if targets.intersection(control_entities(s).values()) or targets.intersection(s.get("hub_source",{}).get("cascade_controller",{}).get("bindings",{}).values()):return True
    return any(d["id"]!=identifier and targets.intersection(d.get("controller",{}).get("bindings",{}).values()) for d in t.get("hub_devices",[]))

def configure(hass,t,d,p):
    if p is None:d.pop("controller",None);return
    if not isinstance(p,dict) or set(p)!={"reference","enabled","bindings","options","limits"}:raise ValueError("invalid_auxiliary_controller")
    reference=p["reference"]
    if not isinstance(reference,str) or not reference.strip() or len(reference)>300 or type(p["enabled"]) is not bool:raise ValueError("documented_controller_required")
    roles=ROLES.get(d["kind"],{});bindings=p["bindings"];options=p["options"];limits=p["limits"]
    if not isinstance(bindings,dict) or not bindings or not set(bindings)<=set(roles) or len(set(bindings.values()))!=len(bindings):raise ValueError("invalid_auxiliary_binding")
    if not isinstance(options,dict) or not isinstance(limits,dict) or set(options)!={r for r in bindings if roles[r]=="select"} or set(limits)!={r for r in bindings if roles[r]=="number"}:raise ValueError("explicit_limits_required")
    if conflicts(t,d["id"],bindings):raise ValueError("shared_auxiliary_control")
    for role,eid in bindings.items():
        if not isinstance(eid,str) or not eid.startswith(roles[role]+"."):raise ValueError("invalid_auxiliary_entity")
        state=state_for(hass,eid)
        if state is None:raise ValueError("auxiliary_entity_unavailable")
        if roles[role]=="select":
            vals=options[role]
            if not isinstance(vals,list) or not vals or any(not isinstance(v,str) or v not in state.attributes.get("options",[]) for v in vals) or len(set(vals))!=len(vals):raise ValueError("invalid_native_options")
        else:
            lim=limits[role]
            if not isinstance(lim,dict) or set(lim)!={"minimum","maximum","unit"}:raise ValueError("invalid_auxiliary_limits")
            lo,hi=lim["minimum"],lim["maximum"]
            if type(lo) not in (int,float) or type(hi) not in (int,float) or finite(lo) is None or finite(hi) is None or hi<lo:raise ValueError("invalid_auxiliary_limits")
            unit=lim["unit"]
            if unit!=state.attributes.get("unit_of_measurement") or unit not in (("%",) if role=="speed_request" else ("°C","°F","K")):raise ValueError("invalid_auxiliary_unit")
            if role=="speed_request" and not 0<=lo<=hi<=100:raise ValueError("invalid_auxiliary_limits")
    d["controller"]={"reference":reference.strip(),"enabled":p["enabled"],"bindings":deepcopy(bindings),"options":deepcopy(options),"limits":deepcopy(limits)}

def capabilities(hass,t,d):
    config=d.get("controller",{})
    if config.get("enabled") is not True or conflicts(t,d["id"],config.get("bindings",{})):return {}
    roles=ROLES.get(d["kind"],{});out={}
    for role,eid in config.get("bindings",{}).items():
        if roles.get(role)!=eid.split(".")[0]:continue
        state=state_for(hass,eid)
        if state is None or state.state in ("unknown","unavailable"):continue
        if not 0<=dt_util.utcnow().timestamp()-(getattr(state,"last_reported",None) or state.last_updated).timestamp()<=900:continue
        cap={"entity_id":eid,"kind":roles[role],"value":state.state,"reason":None}
        if roles[role]=="select":
            cap["options"]=[v for v in config["options"][role] if v in state.attributes.get("options",[])]
            if not cap["options"]:continue
        else:
            a=state.attributes;lim=config["limits"][role]
            lo,hi,step,value=(finite(a.get("min")),finite(a.get("max")),finite(a.get("step")),finite(state.state))
            if None in (lo,hi,step,value) or step<=0 or a.get("unit_of_measurement")!=lim["unit"]:continue
            minimum=lo+ceil((max(lo,lim["minimum"])-lo)/step-1e-9)*step
            maximum=lo+floor((min(hi,lim["maximum"])-lo)/step+1e-9)*step
            if minimum>maximum:continue
            cap.update(value=value,minimum=minimum,maximum=maximum,step=step,unit=lim["unit"])
        out[role]=cap
    return out

async def execute(hass,t,d,role,value,expected,timeout=20):
    cap=capabilities(hass,t,d).get(role)
    if not cap:raise ValueError("unsupported_auxiliary_control")
    validate_value(cap,value)
    if cap["value"]!=expected:raise ValueError("state_changed")
    if cap["value"]==value:return {"confirmed":True,"changed":False,"value":value}
    domain=cap["kind"];eid=cap["entity_id"]
    service,params=("set_value",{"value":value}) if domain=="number" else ("select_option",{"option":value})
    if not hass.services.has_service(domain,service):raise ValueError("service_unavailable")
    await asyncio.wait_for(hass.services.async_call(domain,service,{"entity_id":eid,**params},blocking=True),timeout=timeout)
    end=asyncio.get_running_loop().time()+timeout
    while True:
        state=state_for(hass,eid);actual=finite(state.state) if state and domain=="number" else state.state if state else None
        if actual==value:return {"confirmed":True,"changed":True,"value":actual}
        if asyncio.get_running_loop().time()>=end:return {"confirmed":False,"changed":None,"value":actual}
        await asyncio.sleep(.25)
