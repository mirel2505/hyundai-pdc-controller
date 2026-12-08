"""Read-only auxiliary installation devices with explicit typed sensor roles."""
from copy import deepcopy
from math import isfinite
from uuid import uuid4
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

DEVICE_TYPES={
    "dhw_tank":("temperature","target_temperature","activity","power","energy"),
    "buffer":("top_temperature","bottom_temperature","temperature","pressure"),
    "hydraulic_separator":("supply_temperature","return_temperature","secondary_supply","secondary_return"),
    "circulator":("activity","flow","power","energy","speed","pressure"),
    "mixing_valve":("activity","position","supply_temperature","return_temperature"),
    "three_way_valve":("activity","position","supply_temperature"),
    "actuator":("activity","position"),
    "pv":("power","energy"),
    "battery":("soc","power","energy"),
    "grid":("import_power","export_power","import_energy","export_energy"),
    "meter":("power","energy","flow"),
    "other":("temperature","activity","power","energy"),
}
TEMPS=("temperature","target_temperature","top_temperature","bottom_temperature","supply_temperature","return_temperature","secondary_supply","secondary_return")
def units(role):
    if role in TEMPS:return ("°C","°F","K","C","F")
    if role.endswith("power") or role=="power":return ("W","kW")
    if role.endswith("energy") or role=="energy":return ("Wh","kWh","MWh")
    if role in ("speed","position","soc"):return ("%",)
    if role=="flow":return ("m³/h","m3/h","L/min","l/min","L/h","l/h")
    if role=="pressure":return ("bar","kPa","Pa","MPa")
    return ()


def eligible(hass,role,eid):
    if not isinstance(eid,str):return False
    state=hass.states.get(eid)
    if state is None and er.async_get(hass).async_get(eid) is None:return False
    if role=="activity":return eid.startswith("binary_sensor.")
    if not eid.startswith("sensor."):return False
    return state is None or state.state in ("unknown","unavailable") or state.attributes.get("unit_of_measurement") in units(role)


def apply(hass,topology,payload):
    t=deepcopy(topology)
    items=t.setdefault("hub_devices",[])
    identifier=payload.get("id")
    old=next((x for x in items if x["id"]==identifier),None)
    if identifier and old is None:raise ValueError("invalid_reference")
    if payload.get("remove") is True:
        if old is None or payload.get("confirmed") is not True:raise ValueError("confirmation_required")
        t["hub_devices"]=[x for x in items if x["id"]!=identifier]
        return t
    kind=payload.get("kind")
    if kind not in DEVICE_TYPES or old and old["kind"]!=kind:raise ValueError("invalid_device_type")
    name=payload.get("name")
    if not isinstance(name,str) or not name.strip() or len(name.strip())>120:raise ValueError("invalid_name")
    source=payload.get("source_id") or None
    zone=payload.get("zone_id") or None
    room=payload.get("room_id") or None
    for value,group in ((source,"sources"),(zone,"zones"),(room,"rooms")):
        if value is not None and value not in {x["id"] for x in t[group]}:raise ValueError("invalid_reference")
    bindings=payload.get("bindings",{})
    if not isinstance(bindings,dict) or not set(bindings)<=set(DEVICE_TYPES[kind]):raise ValueError("invalid_role")
    if any(not eligible(hass,r,eid) for r,eid in bindings.items() if eid is not None):raise ValueError("invalid_entity")
    record={"id":identifier or uuid4().hex,"kind":kind,"name":name.strip(),"source_id":source,
            "zone_id":zone,"room_id":room,"bindings":{r:e for r,e in bindings.items() if e is not None}}
    if old:items[items.index(old)]=record
    else:items.append(record)
    return t


def readings(hass,topology):
    result=[]
    now=dt_util.utcnow().timestamp()
    for device in topology.get("hub_devices",[]):
        values={}
        for role,eid in device["bindings"].items():
            state=hass.states.get(eid)
            value=None
            unit=None
            if state is not None and state.state not in ("unknown","unavailable"):
                at=(getattr(state,"last_reported",None) or state.last_updated).timestamp()
                unit=state.attributes.get("unit_of_measurement")
                if 0<=now-at<=900:
                    if role=="activity":value={"on":"ON","off":"OFF"}.get(state.state)
                    elif unit in units(role):
                        try:
                            number=float(state.state)
                            if isfinite(number) and (role not in ("soc","speed","position") or 0<=number<=100):value=number
                        except (ValueError,TypeError):pass
            values[role]={"entity_id":eid,"value":value,"unit":unit}
        result.append({**device,"readings":values})
    return result
