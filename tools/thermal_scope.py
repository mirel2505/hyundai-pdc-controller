"""Thermal/hydraulic identity and independent comfort observations."""
from copy import deepcopy
from hashlib import sha256
from json import dumps
from math import isfinite
from .temperature import comfort_bounds

ELECTRIC_ROLES={"electrical_power","electrical_energy"}
SOURCE_INFORMATION={"tariff","currency","fuel","raw_fuel_meter","hub_tariff",
                    "hub_external_meter","hub_export_price","hub_solar","hub_solar_plan","hub_scenario_cop","scenario_cop","energy_boundary_confirmed",
                    "power_boundary_confirmed","defrost_signed_power_entity"}

def finite(x):
    return type(x) in (float,int) and isfinite(x)

def legacy_fingerprint(topology):
    return sha256(dumps(topology,sort_keys=True,separators=(",",":")).encode()).hexdigest()

def thermal_configuration(topology, *, legacy_auxiliary=False):
    t=deepcopy(topology)
    t.pop("hub_climate",None)
    context=t.get("advanced_context")
    if isinstance(context,dict):
        context.pop("forecast_entity",None)
        if not context:t.pop("advanced_context",None)
    for group in ("floors","zones","rooms","manifolds","circuits","sources","bindings","telemetry","hub_devices"):
        if group not in t:continue
        rows=[]
        for row in t[group]:
            if group=="telemetry" and row.get("role") in ELECTRIC_ROLES:continue
            if group=="hub_devices" and row.get("kind") in ("pv","solar","battery","grid_meter","electric_meter","electricity_meter"):continue
            row.pop("name",None)
            if group=="hub_devices" and not legacy_auxiliary:
                kind=row.get("kind")
                if kind=="grid":continue
                if kind in ("circulator","meter","dhw_tank","heater_stage","other"):
                    # Device IDs rotate when any binding changes, to isolate
                    # informational history. Physical association and non-electric
                    # bindings, not that bookkeeping ID, define thermal identity.
                    row.pop("id",None)
                    bindings=row.get("bindings",{})
                    if isinstance(bindings,dict):
                        row["bindings"]={k:v for k,v in bindings.items()
                                         if k not in ("power","energy")}
                    if isinstance(row.get("controller"),dict):
                        # Permission can be disabled by an accounting-only edit.
                        row["controller"].pop("enabled",None)
            if group=="hub_devices" and row.get("kind")=="meter":
                bindings=row.get("bindings",{})
                if isinstance(bindings,dict) and not bindings.get("flow"):continue
            if group=="sources":
                for key in SOURCE_INFORMATION:row.pop(key,None)
                meta=row.get("hub_source",{})
                for key in ("controls","control_enabled","manufacturer","model"):meta.pop(key,None)
            rows.append(row)
        if group in ("telemetry","hub_devices") and not rows:t.pop(group,None)
        else:t[group]=sorted(rows,key=lambda r:dumps(r,sort_keys=True,separators=(",",":")))
    return t

def fingerprint(topology):
    return "thermal-v1:"+legacy_fingerprint(thermal_configuration(topology))


def v0719_fingerprint(topology):
    """Previous projection, solely for exact-equivalence migration."""
    return "thermal-v1:"+legacy_fingerprint(thermal_configuration(topology,legacy_auxiliary=True))

def room_reference_summary(topology,values,mode="heating"):
    """Merge identical temperature signatures statistically, never physically.
    Ambiguous overlapping observations are excluded from aggregate evidence.
    """
    rooms=topology.get("rooms",[])
    bindings={}
    owners={}
    for b in topology.get("bindings",[]):
        rid=b["room_id"];eid=b["entity_id"]
        bindings.setdefault(rid,[]).append((eid,b.get("attribute") or "",b.get("offset_c",0)))
        owners.setdefault(eid,set()).add(rid)
    groups={}
    for r in rooms:
        rid=r["id"]
        sig=tuple(sorted(bindings.get(rid,[])))
        key=("sensors",sig) if sig else ("room",rid)
        groups.setdefault(key,[]).append(r)
    refs=[];conflicts=set();valid_rooms=0
    for key,rs in groups.items():
        ids={r["id"] for r in rs}
        samples=[values.get(r["id"],{}).get(mode,{}) for r in rs]
        valid=[v for v in samples if finite(v.get("temperature_c")) and v.get("valid_count",0)>0 and v.get("valid_count")==v.get("configured_count")]
        valid_rooms+=len(valid)
        signature=key[1] if key[0]=="sensors" else ()
        overlap=any(owners[eid]-ids or eid==topology.get("outdoor_entity_id") for eid,_,_ in signature)
        consistent=len(valid)==len(rs) and max((v["temperature_c"] for v in valid),default=0)-min((v["temperature_c"] for v in valid),default=0)<=.05+1e-9
        if overlap or (len(valid)==len(rs) and not consistent):
            conflicts.update(ids)
            continue
        temperature=valid[0]["temperature_c"] if consistent and valid else None
        areas=[r.get("area_m2") for r in rs]
        area=sum(areas) if all(finite(a) and a>0 for a in areas) else None
        targets=[(r.get(mode+"_target_c"),comfort_bounds(r)) for r in rs]
        comparable=all(x==targets[0] for x in targets) and finite(targets[0][0])
        if len(rs)>1 and not comparable:conflicts.update(ids)
        refs.append({"room_ids":sorted(ids),"temperature_c":temperature,"area_m2":area,
                     "target_known":comparable and temperature is not None,
                     "within":comparable and temperature is not None and all(v.get("status")=="within" for v in valid)})
    known=[r for r in refs if r["temperature_c"] is not None]
    weighted=bool(refs) and not conflicts and len(known)==len(refs) and len({i for r in refs for i in r["room_ids"]})==len(rooms) and all(finite(r["area_m2"]) for r in known)
    weights=[r["area_m2"] if weighted else 1 for r in known]
    average=sum(r["temperature_c"]*w for r,w in zip(known,weights))/sum(weights) if weights else None
    targets=[r for r in known if r["target_known"]]
    return {"temperature_c":average,"valid_sources":len(known),"configured_sources":len(groups),
            "valid_rooms":valid_rooms,"configured_rooms":len(rooms),
            "target_count":len(targets),"within_count":sum(r["within"] for r in targets),
            "basis":"area_weighted" if weighted else "equal_references" if len(groups)!=len(rooms) or conflicts else "equal_rooms",
            "conflicting_room_ids":sorted(conflicts),"source":"Termoreglare"}

def hydraulic_fingerprint(topology):
    t=thermal_configuration(topology)
    keep={"schema_version":t.get("schema_version"),"zones":[{"id":z["id"],"circuit_control":z.get("circuit_control"),"source_strategy":z.get("source_strategy")} for z in t.get("zones",[])],
          "sources":[{k:s.get(k) for k in ("id","source_type","zone_ids","fluid_type","density_kg_m3","cp_j_kgk","hub_source")} for s in t.get("sources",[])],
          "manifolds":t.get("manifolds",[]),"circuits":t.get("circuits",[]),
          "telemetry":[b for b in t.get("telemetry",[]) if b.get("role") in ("flow","pressure","pump","pump_pwm")]}
    return "hydraulic-v1:"+legacy_fingerprint(keep)

def binding_map(topology):
    """Room -> sorted temperature-sensor identity tuples (entity, attribute, offset)."""
    result = {}
    for b in topology.get("bindings", []) if isinstance(topology, dict) else []:
        if not isinstance(b, dict) or not b.get("room_id"):
            continue
        result.setdefault(b["room_id"], []).append(
            [b.get("entity_id"), b.get("attribute") or "", b.get("offset_c", 0)])
    return {rid: sorted(rows) for rid, rows in sorted(result.items())}

def fingerprint_without_sensor_identity(topology):
    """Thermal identity ignoring which physical sensor measures a room.

    Swapping a room temperature sensor (or the outdoor sensor) changes the
    measuring instrument, not the house, circuits or flows. The balancing
    cycle and its validated nights must survive such a swap; only the
    affected room's confidence is reduced and the swap is marked.
    """
    t = thermal_configuration(topology)
    t.pop("outdoor_entity_id", None)
    for row in t.get("bindings", []):
        for key in ("entity_id", "attribute", "offset_c"):
            row.pop(key, None)
    if isinstance(t.get("bindings"), list):
        t["bindings"] = sorted(t["bindings"],
                               key=lambda r: dumps(r, sort_keys=True,
                                                   separators=(",", ":")))
    return "thermal-nosensor-v1:" + legacy_fingerprint(t)
