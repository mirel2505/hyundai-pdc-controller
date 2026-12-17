"""Explicit, per-source control adapter. Never issue automatic equipment commands."""
import asyncio
from math import isfinite, isclose
import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from .thermelyvo_bridge import DOMAIN, EMBEDDED, owner_for, lock, status, catalog_ready
from .thermelyvo_engine.embedded_entry import EntryView
from .thermelyvo_engine.dashboard_config import revision

# Stable roles. No installer/safety register overrides or direct writes to Modbus.
NATIVE = {
    "mode": ("select", "operational_mode"),
    "heating": ("switch", "water_flow_temperature_control_zone_1"),
    "weather": ("switch", "weather_compensation_zone_1"),
    "target": ("number", "set_water_temperature_t1s_zone_1"),
    "curve": ("number", "weather_compensation_curve_zone_1"),
    "zone2_heating": ("switch", "water_flow_temperature_control_zone_2"),
    "zone2_weather": ("switch", "weather_compensation_zone_2"),
    "zone2_target": ("number", "set_water_temperature_t1s_zone_2"),
    "zone2_curve": ("number", "weather_compensation_curve_zone_2"),
    "dhw": ("switch", "power_dhw_t5s"),
    "dhw_target": ("number", "set_dhw_tank_temperature_t5s"),
}
GENERIC = {
    "mode": ("select","climate"), "heating": ("switch",),
    "weather": ("switch",), "target": ("number",),
    "curve": ("number","select"), "dhw": ("switch",),
    "zone2_heating": ("switch",), "zone2_weather": ("switch",),
    "zone2_target": ("number",), "zone2_curve": ("number","select"),
    "room_target": ("climate",), "dhw_target": ("number",),
}
TEMP_ROLES = ("target","zone2_target","room_target","dhw_target")
CURVE_ROLES = ("curve","zone2_curve")


def validate_mapping(hass, topology, source_id, mapping):
    if not isinstance(mapping,dict) or not set(mapping)<=set(GENERIC):
        raise ValueError("invalid_control_mapping")
    result={}
    for role,eid in mapping.items():
        if eid is None:
            continue
        if not isinstance(eid,str) or eid.split(".",1)[0] not in GENERIC[role]:
            raise ValueError("invalid_control_entity")
        reg=er.async_get(hass).async_get(eid)
        if reg is not None and reg.disabled_by is not None or not hass.states.get(eid) and reg is None:
            raise ValueError("invalid_control_entity")
        state=hass.states.get(eid)
        if role in ("target","zone2_target","dhw_target") and state and state.attributes.get("unit_of_measurement") not in ("°C","°F","K"):
            raise ValueError("invalid_temperature_unit")
        if any(s["id"]!=source_id and eid in s.get("hub_source",{}).get("controls",{}).values() for s in topology["sources"]):
            raise ValueError("shared_control")
        result[role]=eid
    if len(set(result.values()))!=len(result) and not (result.get("mode")==result.get("room_target") and len(set(result.values()))==len(result)-1):
        raise ValueError("duplicate_control")
    return result


def control_entities(source):
    meta=source.get("hub_source",{})
    if meta.get("profile")=="midea" and meta.get("prefix"):
        return {r:f"{domain}.{meta['prefix']}_{suffix}" for r,(domain,suffix) in NATIVE.items()}
    return {r:e for r,e in meta.get("controls",{}).items() if r in GENERIC and isinstance(e,str) and e.split(".",1)[0] in GENERIC[r]}


def finite(value):
    try:
        if isinstance(value,bool): return None
        n=float(value)
        return n if isfinite(n) else None
    except (TypeError,ValueError,OverflowError):
        return None


def current_value(state,role):
    if state is None or state.state in ("unknown","unavailable",""):
        return None
    if role=="room_target":
        return finite(state.attributes.get("temperature"))
    if state.domain=="number":
        return finite(state.state)
    return state.state


def describe(hass,source):
    out={}
    meta=source.get("hub_source",{})
    if source.get("source_type")=="unintegrated" or meta.get("control_enabled") is not True:
        return out
    for role,eid in control_entities(source).items():
        state=hass.states.get(eid)
        reg=er.async_get(hass).async_get(eid)
        if state is None or reg is not None and reg.disabled_by is not None: continue
        value=current_value(state,role)
        a=state.attributes
        d={"entity_id":eid,"value":value,"kind":state.domain,"unit":a.get("unit_of_measurement")}
        if role=="room_target":
            if not (int(a.get("supported_features",0)) & 1): continue
            d.update(kind="number",minimum=finite(a.get("min_temp")),maximum=finite(a.get("max_temp")),step=finite(a.get("target_temp_step",.5)))
        elif state.domain=="number":
            d.update(minimum=finite(a.get("min")),maximum=finite(a.get("max")),step=finite(a.get("step")))
        elif state.domain=="select":
            d["options"]=[x for x in a.get("options",[]) if isinstance(x,str)]
        elif state.domain=="climate":
            d["options"]=[x for x in a.get("hvac_modes",[]) if isinstance(x,str)]
        elif state.domain=="switch":
            d["options"]=["on","off"]
        else: continue
        if d["kind"]=="number":
            lo,hi,step=d["minimum"],d["maximum"],d["step"]
            d["step_origin"]=lo
            if lo is None or hi is None or step is None or step<=0 or hi<lo: continue
            if role in ("target","zone2_target","dhw_target"):
                if a.get("unit_of_measurement") not in ("°C","°F","K"): continue
        reason=None
        if value is None: reason="unavailable"
        if meta.get("profile")=="midea":
            prefix=meta["prefix"]
            active=hass.states.get(f"binary_sensor.{prefix}_status_bit_1_defrosting")
            if active is not None and active.state=="on": reason="defrost"
            if role in ("target","curve","zone2_target","zone2_curve"):
                w=control_entities(source).get("zone2_weather" if role.startswith("zone2") else "weather")
                ws=hass.states.get(w) if w else None
                mode=hass.states.get(f"select.{prefix}_operational_mode")
                if not mode or mode.state not in ("Heat","Cool"): reason="explicit_heat_or_cool_mode_required"
                elif not ws or ws.state!=("on" if role in CURVE_ROLES else "off"): reason="weather_mode_required"
                elif role in ("target","zone2_target"):
                    zone=2 if role=="zone2_target" else 1
                    regime="heating" if mode.state=="Heat" else "cooling"
                    lo=hass.states.get(f"sensor.{prefix}_temperature_lower_limit_of_t1s_{regime}_zone_{zone}")
                    hi=hass.states.get(f"sensor.{prefix}_temperature_upper_limit_of_t1s_{regime}_zone_{zone}")
                    low=finite(lo.state) if lo else None
                    high=finite(hi.state) if hi else None
                    if low is None or high is None or a.get("unit_of_measurement")!="°C": reason="missing_water_limits"
                    else:
                        from math import ceil, floor
                        origin=d["step_origin"];step=d["step"]
                        d["minimum"]=origin+ceil((max(d["minimum"],low)-origin)/step-1e-9)*step
                        d["maximum"]=origin+floor((min(d["maximum"],high)-origin)/step+1e-9)*step
                        if d["maximum"]<d["minimum"]: reason="invalid_water_limits"
                elif role in CURVE_ROLES and mode.state!="Heat":
                    reason="heating_curve_only"
        if meta.get("profile")=="generic" and role in TEMP_ROLES+CURVE_ROLES and role not in ("room_target","dhw_target"):
            w=control_entities(source).get("zone2_weather" if role.startswith("zone2") else "weather")
            if w:
                ws=hass.states.get(w)
                if not ws or ws.state!=("on" if role in CURVE_ROLES else "off"): reason="weather_mode_required"
        d["reason"]=reason
        out[role]=d
    return out


def validate_value(cap,value):
    if cap.get("reason"): raise ValueError(cap["reason"])
    if cap["kind"]=="number":
        if type(value) not in (int,float) or not isfinite(value):
            raise ValueError("invalid_number")
        lo,hi,step=cap["minimum"],cap["maximum"],cap["step"]
        if not lo<=value<=hi or not isclose((value-lo)/step,round((value-lo)/step),abs_tol=1e-6,rel_tol=0):
            raise ValueError("invalid_range_or_step")
    elif not isinstance(value,str) or value not in cap.get("options",[]):
        raise ValueError("invalid_option")


async def execute(hass,source,role,value,expected,timeout=20):
    cap=describe(hass,source).get(role)
    if cap is None: raise ValueError("unsupported_control")
    validate_value(cap,value)
    if cap["value"]!=expected: raise ValueError("state_changed")
    if cap["value"]==value: return {"confirmed":True,"value":value,"changed":False}
    eid=cap["entity_id"];domain=eid.split(".",1)[0]
    if domain=="number": service,data="set_value",{"value":value}
    elif domain=="select": service,data="select_option",{"option":value}
    elif domain=="switch": service,data=("turn_on" if value=="on" else "turn_off"),{}
    elif domain=="climate" and role=="room_target": service,data="set_temperature",{"temperature":value}
    elif domain=="climate": service,data="set_hvac_mode",{"hvac_mode":value}
    else: raise ValueError("unsupported_control")
    if not hass.services.has_service(domain,service): raise ValueError("service_unavailable")
    await asyncio.wait_for(hass.services.async_call(domain,service,{"entity_id":eid,**data},blocking=True),timeout=timeout)
    end=asyncio.get_running_loop().time()+timeout
    while True:
        actual=current_value(hass.states.get(eid),role)
        if actual==value or (type(actual) in (int,float) and type(value) in (int,float) and isclose(actual,value,abs_tol=1e-6,rel_tol=0)):
            return {"confirmed":True,"value":actual,"changed":True}
        if asyncio.get_running_loop().time()>=end:
            # Never retry automatically or roll back an unconfirmed physical write.
            return {"confirmed":False,"value":actual,"changed":None}
        await asyncio.sleep(.25)


@websocket_api.websocket_command({
    vol.Required("type"):f"{DOMAIN}/source_command",
    vol.Required("entry_id"):str,vol.Required("source_id"):str,
    vol.Required("revision"):str,vol.Required("role"):str,
    vol.Required("value"):object,vol.Required("expected"):object,
    vol.Required("confirmed"):vol.In((True,)),
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_command(hass,connection,msg):
    owner=owner_for(hass,msg["entry_id"])
    if owner is None:
        connection.send_error(msg["id"],"invalid_reference","Unknown installation")
        return
    async with lock(hass,owner):
        try:
            if not catalog_ready(hass,owner): raise ValueError("configuration_unavailable")
            view=EntryView(hass,owner.entry_id)
            async with hass.data.setdefault(EMBEDDED,{}).setdefault("draft_locks",{}).setdefault(view.entry_id,asyncio.Lock()):
                if revision(view)!=msg["revision"]: raise ValueError("configuration_changed")
                source=next((x for x in view.options["topology"]["sources"] if x["id"]==msg["source_id"]),None)
                if source is None: raise ValueError("invalid_reference")
                if owner.data.get("prefix") and source.get("hub_source",{}).get("prefix")==owner.data["prefix"]:
                    raise ValueError("use_existing_primary_controls")
                result=await execute(hass,source,msg["role"],msg["value"],msg["expected"])
                connection.send_result(msg["id"],result)
        except Exception as exc:
            connection.send_error(msg["id"],"command_unconfirmed",str(exc) or type(exc).__name__)


def async_register_api(hass):
    if not hass.data.get("hyundai_controller_source_command_registered"):
        websocket_api.async_register_command(hass,ws_command)
        hass.data["hyundai_controller_source_command_registered"]=True
