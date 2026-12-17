"""Explicit commands to a documented native cascade master, never unit sequencing."""
import asyncio
from copy import deepcopy
from math import isfinite,ceil,floor
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from .source_control import control_entities,finite,validate_value

KEY="cascade_controller"
ROLES={"strategy":"select","enable":"switch","requested_units":"number"}
STRATEGIES={"single","alternate","parallel","cascade","manual"}

def members(topology,leader):
    group=leader.get("hub_source",{}).get("cascade_group")
    if not group:return []
    return [s for s in topology["sources"] if s["source_type"]=="heat_pump" and s.get("hub_source",{}).get("cascade_group")==group]

def state_for(hass,eid):
    reg=er.async_get(hass).async_get(eid)
    if reg is not None and reg.disabled_by is not None:return None
    return hass.states.get(eid)

def conflicts(topology,sid,bindings):
    targets=set(bindings.values())
    for s in topology["sources"]:
        if targets.intersection(control_entities(s).values()):return True
        if s["id"]!=sid and targets.intersection(s.get("hub_source",{}).get(KEY,{}).get("bindings",{}).values()):return True
    return any(targets.intersection(d.get("controller",{}).get("bindings",{}).values()) for d in topology.get("hub_devices",[]))

def configure(hass,topology,sid,payload):
    t=deepcopy(topology);leader=next(s for s in t["sources"] if s["id"]==sid)
    meta=leader["hub_source"]
    if payload is None:meta.pop(KEY,None);return t
    if leader["source_type"]!="heat_pump" or not meta.get("cascade_group") or meta.get("cascade_role")!="leader":raise ValueError("cascade_leader_required")
    if not isinstance(payload,dict) or set(payload)!={"reference","enabled","bindings","strategy_options"}:raise ValueError("invalid_cascade_controller")
    reference=payload["reference"]
    if not isinstance(reference,str) or not reference.strip() or len(reference)>300 or type(payload["enabled"]) is not bool:raise ValueError("documented_controller_required")
    bindings=payload["bindings"];options=payload["strategy_options"]
    if not isinstance(bindings,dict) or not bindings or not set(bindings)<=set(ROLES) or len(set(bindings.values()))!=len(bindings):raise ValueError("invalid_cascade_binding")
    for role,eid in bindings.items():
        if not isinstance(eid,str) or not eid.startswith(ROLES[role]+".") or (state_for(hass,eid) is None and er.async_get(hass).async_get(eid) is None):raise ValueError("invalid_cascade_entity")
    if conflicts(t,sid,bindings):raise ValueError("shared_cascade_control")
    if not isinstance(options,dict) or not set(options)<=STRATEGIES or len(set(options.values()))!=len(options) or any(not isinstance(v,str) or not v or len(v)>120 for v in options.values()):raise ValueError("invalid_cascade_strategy_mapping")
    if ("strategy" in bindings)!=bool(options):raise ValueError("invalid_cascade_strategy_mapping")
    if "strategy" in bindings:
        state=state_for(hass,bindings["strategy"])
        if state and state.state not in ("unknown","unavailable") and not set(options.values())<=set(state.attributes.get("options",[])):raise ValueError("invalid_native_cascade_option")
    meta[KEY]={"reference":reference.strip(),"enabled":payload["enabled"],"bindings":deepcopy(bindings),"strategy_options":deepcopy(options)}
    return t

def capabilities(hass,topology,leader):
    meta=leader.get("hub_source",{});config=meta.get(KEY,{})
    units=members(topology,leader)
    if not config or config.get("enabled") is not True or meta.get("cascade_role")!="leader" or len(units)<2 or sum(s.get("hub_source",{}).get("cascade_role")=="leader" for s in units)!=1:return {}
    bindings=config.get("bindings",{})
    if conflicts(topology,leader["id"],bindings):return {}
    result={}
    now=dt_util.utcnow().timestamp()
    for role,eid in bindings.items():
        if role not in ROLES or not eid.startswith(ROLES[role]+"."):continue
        state=state_for(hass,eid)
        if state is None:continue
        stamp=(getattr(state,"last_reported",None) or state.last_updated).timestamp()
        if not 0<=now-stamp<=900 or state.state in ("unknown","unavailable"):continue
        cap={"entity_id":eid,"kind":ROLES[role],"value":state.state,"reason":None}
        if role=="strategy":
            native=state.attributes.get("options",[])
            cap["options"]=[x for x in config["strategy_options"].values() if x in native]
            if not cap["options"]:continue
        elif role=="enable":cap["options"]=["on","off"]
        else:
            lo,hi,step,value=(finite(state.attributes.get("min")),finite(state.attributes.get("max")),finite(state.attributes.get("step")),finite(state.state))
            if any(v is None or not v.is_integer() for v in (lo,hi,step,value)) or step<=0 or hi<lo:continue
            minimum=lo+ceil((max(0,lo)-lo)/step)*step
            maximum=lo+floor((min(len(units),hi)-lo)/step)*step
            if minimum>maximum:continue
            cap.update(value=value,minimum=minimum,maximum=maximum,step=step)
        result[role]=cap
    return result

async def execute(hass,topology,leader,role,value,expected,timeout=20):
    cap=capabilities(hass,topology,leader).get(role)
    if not cap:raise ValueError("unsupported_cascade_control")
    validate_value(cap,value)
    if cap["value"]!=expected:raise ValueError("state_changed")
    if cap["value"]==value:return {"confirmed":True,"changed":False,"value":value}
    domain=cap["kind"];eid=cap["entity_id"]
    if role=="strategy":service,params="select_option",{"option":value}
    elif role=="enable":service,params=("turn_on" if value=="on" else "turn_off"),{}
    else:service,params="set_value",{"value":value}
    if not hass.services.has_service(domain,service):raise ValueError("service_unavailable")
    await asyncio.wait_for(hass.services.async_call(domain,service,{"entity_id":eid,**params},blocking=True),timeout=timeout)
    end=asyncio.get_running_loop().time()+timeout
    while True:
        state=state_for(hass,eid)
        actual=finite(state.state) if state and role=="requested_units" else state.state if state else None
        if actual==value:return {"confirmed":True,"changed":True,"value":actual}
        if asyncio.get_running_loop().time()>=end:return {"confirmed":False,"changed":None,"value":actual}
        await asyncio.sleep(.25)

def overview(hass,topology):
    result={}
    for source in topology["sources"]:
        meta=source.get("hub_source",{})
        if meta.get("cascade_role")!="leader" or not meta.get("cascade_group"):continue
        config=meta.get(KEY)
        result[source["id"]]={"reference":config.get("reference") if config else None,"capabilities":capabilities(hass,topology,source)}
    return result
