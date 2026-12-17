"""Conservative PV/battery heating opportunity advisory; no dispatch or setpoint writes."""
from copy import deepcopy
from math import isfinite
from homeassistant.util import dt as dt_util
from .thermelyvo_engine.temperature_reader import read_rooms
from .thermelyvo_engine.topology import temperature_conflicts

KEY="hub_solar_plan"

def finite(v):return type(v) in (int,float) and isfinite(v)

def configure(t,sid,p):
    t=deepcopy(t);source=next(s for s in t["sources"] if s["id"]==sid)
    if p is None:source.pop(KEY,None);return t
    if source["source_type"] not in ("heat_pump","electric") or not isinstance(p,dict) or set(p)!={"additional_w","reserve_w","min_soc"}:raise ValueError("invalid_solar_plan")
    if not finite(p["additional_w"]) or not 0<p["additional_w"]<=100000 or not finite(p["reserve_w"]) or not 0<=p["reserve_w"]<=100000 or not finite(p["min_soc"]) or not 0<=p["min_soc"]<=100:raise ValueError("invalid_solar_limits")
    source[KEY]=deepcopy(p)
    return t

def aligned_value(d,role,now):
    row=d.get("readings",{}).get(role,{})
    v,stamp,eid=row.get("value"),row.get("timestamp"),row.get("entity_id")
    if not finite(v) or not finite(stamp) or not eid or not 0<=now-stamp<=90:return None
    if role=="soc":
        if row.get("unit")!="%" or not 0<=v<=100:return None
    elif row.get("unit")=="kW":v*=1000
    elif row.get("unit")!="W":return None
    if v<0:return None
    return v,stamp,eid

def assess(t,source,devices,rooms,economics,now):
    p=source.get(KEY)
    if not p:return None
    def result(status,**fields):return {"status":status,"advisory_only":True,**fields}
    if not source.get("zone_ids"):return result("zone_not_configured")
    zones=set(source["zone_ids"])
    mids={m["id"]:m["zone_id"] for m in t["manifolds"]}
    loops=[c for c in t["circuits"] if mids.get(c["manifold_id"]) in zones]
    from .thermelyvo_engine.universal_emitters import membership as terminal_membership
    membership=terminal_membership(t)
    ids={c.get("room_id") for c in loops}|{rid for rid,assigned in membership.items() if assigned&zones}
    if not ids or None in ids or ids&temperature_conflicts(t):return result("room_mapping_incomplete")
    # Refuse to silently exclude an unassigned heated room or coupled zone.
    if any(finite(r.get("heating_target_c")) and not membership[r["id"]] for r in t["rooms"]):return result("room_mapping_incomplete")
    if any(not membership[i]<=zones for i in ids):return result("coupled_zone_unresolved")
    rows=[rooms.get(i,{}) for i in ids]
    if any(not r.get("readings") or any(s.get("status")!="reported" or not finite(s.get("age_seconds")) or not 0<=s["age_seconds"]<=900 for s in r["readings"]) or r.get("heating",{}).get("status") not in ("cold","within","warm") for r in rows):return result("room_data_missing")
    if any(r["heating"]["status"]=="warm" for r in rows):return result("comfort_limit")
    if not any(r["heating"]["status"]=="cold" for r in rows):return result("no_heating_demand")
    # The current mode must be an observed heating mode, not a selected mode.
    if source.get("mode_binding") is None:return result("heating_mode_unconfirmed")
    grids=[d for d in devices if d["kind"]=="grid"];pv=[d for d in devices if d["kind"]=="pv"];batteries=[d for d in devices if d["kind"]=="battery"]
    if len(grids)!=1 or len(pv)!=1 or len(batteries)>1:return result("energy_boundary_unconfirmed")
    values=[aligned_value(grids[0],"import_power",now),aligned_value(grids[0],"export_power",now),aligned_value(pv[0],"power",now)]
    if batteries:values.extend([aligned_value(batteries[0],"soc",now),aligned_value(batteries[0],"discharge_power",now)])
    if any(v is None for v in values) or len({v[2] for v in values})!=len(values) or max(v[1] for v in values)-min(v[1] for v in values)>5:return result("energy_data_missing")
    imp,exp,generation=[v[0] for v in values[:3]]
    if imp>0 or generation<=0:return result("no_measured_export")
    if batteries and (values[3][0]<p["min_soc"] or values[4][0]>0):return result("battery_protection")
    available=max(0,min(exp,generation)-p["reserve_w"])
    if available<p["additional_w"]:return result("insufficient_export",available_w=available)
    opportunity=economics.get("export_scenarios",{}).get(source["id"],{})
    difference=opportunity.get("difference_per_kwh")
    if not finite(difference) or difference<=0:return result("economic_advantage_unconfirmed",available_w=available)
    return result("opportunity",available_w=available,requested_w=p["additional_w"],difference_per_kwh=difference,currency=opportunity["currency"])

def overview(hass,t,devices,economics):
    from .thermelyvo_engine.operation_mode import classify_mode
    now=dt_util.utcnow().timestamp();rooms=read_rooms(hass,t);out={}
    for s in t["sources"]:
        if KEY not in s:continue
        row=assess(t,s,devices,rooms,economics,now)
        b=s.get("mode_binding");state=hass.states.get(b["entity_id"]) if b else None
        mode=classify_mode(b,state.state,(getattr(state,"last_reported",None) or state.last_updated).timestamp(),now) if state else {}
        if row["status"]=="opportunity" and mode.get("mode")!="heating":row={"status":"heating_mode_unconfirmed","advisory_only":True}
        out[s["id"]]=row
    return out
