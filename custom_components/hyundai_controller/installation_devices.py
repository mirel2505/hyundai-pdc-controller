"""Read-only auxiliary installation devices with explicit typed sensor roles."""
from copy import deepcopy
from math import isfinite
from uuid import uuid4
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

DEVICE_TYPES={
    "dhw_tank":("temperature","target_temperature","activity","power","energy","priority_status"),
    "heater_stage":("activity","power","energy"),
    "buffer":("top_temperature","bottom_temperature","temperature","pressure"),
    "hydraulic_separator":("supply_temperature","return_temperature","secondary_supply","secondary_return"),
    "circulator":("activity","flow","power","energy","speed","pressure"),
    "mixing_valve":("activity","position","supply_temperature","return_temperature"),
    "three_way_valve":("activity","position","supply_temperature"),
    "actuator":("activity","position"),
    "pv":("power","energy"),
    "battery":("soc","power","energy","charge_power","discharge_power"),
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
    if role=="priority_status":return eid.startswith(("sensor.","binary_sensor."))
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
    nominal=payload.get("nominal_kw",old.get("nominal_kw") if old else None)
    if nominal is not None and (kind!="heater_stage" or type(nominal) not in (int,float) or not isfinite(nominal) or not 0<nominal<=10000):raise ValueError("invalid_nominal_power")
    if kind=="heater_stage" and source and not any(s["id"]==source and s["source_type"]=="electric" for s in t["sources"]):raise ValueError("heater_stage_requires_electric_source")
    record={"id":identifier or uuid4().hex,"kind":kind,"name":name.strip(),"source_id":source,
            "zone_id":zone,"room_id":room,"bindings":{r:e for r,e in bindings.items() if e is not None}}
    if nominal is not None:record["nominal_kw"]=nominal
    if old and (old["bindings"]!=record["bindings"] or old.get("source_id")!=source):record["id"]=uuid4().hex
    from . import auxiliary_control
    controller=payload.get("controller",old.get("controller") if old else None)
    if controller is not None:
        controller=deepcopy(controller)
        if old and (old["id"]!=record["id"] or old.get("controller",{}).get("bindings")!=controller.get("bindings")) and "controller" not in payload:controller["enabled"]=False
        check={**t,"hub_devices":[x for x in items if not old or x["id"]!=old["id"]]}
        auxiliary_control.configure(hass,check,record,controller)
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
            at=None
            if state is not None and state.state not in ("unknown","unavailable"):
                at=(getattr(state,"last_reported",None) or state.last_updated).timestamp()
                unit=state.attributes.get("unit_of_measurement")
                if 0<=now-at<=900:
                    if role=="activity":value={"on":"ON","off":"OFF"}.get(state.state)
                    elif role=="priority_status":value=str(state.state)[:120]
                    elif unit in units(role):
                        try:
                            number=float(state.state)
                            if isfinite(number) and (role not in ("soc","speed","position") or 0<=number<=100):value=number
                        except (ValueError,TypeError):pass
            values[role]={"entity_id":eid,"value":value,"unit":unit,"timestamp":at if value is not None else None}
        result.append({**device,"readings":values})
    return result


def summary(topology,devices):
    """Read-only hydraulic/energy context; never assume a topology or issue a command."""
    def sample(device,role):
        row=device.get("readings",{}).get(role,{})
        value=row.get("value")
        at=row.get("timestamp")
        if type(value) not in (int,float) or not isfinite(value) or type(at) not in (int,float) or not isfinite(at):
            return None
        unit=row.get("unit")
        if role.endswith("power") or role=="power":
            if unit not in ("W","kW"):return None
            value*=1000 if unit=="kW" else 1
        elif role in TEMPS:
            if unit in ("°F","F"):value=(value-32)*5/9
            elif unit=="K":value-=273.15
            elif unit not in ("°C","C"):return None
        return value,at,row.get("entity_id")
    def delta(device,a,b):
        x,y=sample(device,a),sample(device,b)
        if not x or not y or not x[2] or x[2]==y[2] or abs(x[1]-y[1])>5:return None
        return x[0]-y[0]
    hydraulic={}
    for d in devices:
        if d["kind"]=="buffer":
            hydraulic[d["id"]]={"stratification_c":delta(d,"top_temperature","bottom_temperature")}
        elif d["kind"]=="hydraulic_separator":
            hydraulic[d["id"]]={"primary_delta_c":delta(d,"supply_temperature","return_temperature"),
                                "secondary_delta_c":delta(d,"secondary_supply","secondary_return")}
        elif d["kind"]=="dhw_tank":
            hydraulic[d["id"]]={"target_gap_c":delta(d,"target_temperature","temperature")}
    # Exactly one configured grid measurement; multiple boundaries cannot be
    # combined without evidence. Export is measured, not inferred PV surplus.
    grids=[d for d in devices if d["kind"]=="grid"]
    grid={"export_w":None,"import_w":None,"status":"insufficient_data","advisory_only":True}
    if len(grids)==1:
        imp,exp=sample(grids[0],"import_power"),sample(grids[0],"export_power")
        if imp and exp and imp[2] and exp[2] and imp[2]!=exp[2] and abs(imp[1]-exp[1])<=5 and imp[0]>=0 and exp[0]>=0:
            grid.update(import_w=imp[0],export_w=exp[0],status="measured")
    # PV and battery are contextual independent readings; no sign convention
    # for battery power is assumed and no aggregate is inferred.
    pv=[d for d in devices if d["kind"]=="pv"]
    batteries=[d for d in devices if d["kind"]=="battery"]
    solar=sample(pv[0],"power") if len(pv)==1 else None
    soc=sample(batteries[0],"soc") if len(batteries)==1 else None
    context={"pv_w":solar[0] if solar and solar[0]>=0 else None,"battery_soc":soc[0] if soc and 0<=soc[0]<=100 else None}
    return {"hydraulic":hydraulic,"grid":grid,"energy_context":context}
