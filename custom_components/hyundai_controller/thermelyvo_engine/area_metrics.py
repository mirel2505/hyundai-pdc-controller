"""Normalize observed source metrics by explicitly mapped current floor area."""
from math import isfinite

def finite(v):
    return type(v) in (float,int) and isfinite(v)

def source_area(topology, source):
    zones=set(source.get("zone_ids",[]))
    mids={m["id"]:m["zone_id"] for m in topology["manifolds"]}
    circuits=[c for c in topology["circuits"] if mids.get(c["manifold_id"]) in zones]
    if not zones or not circuits or any(not c.get("room_id") for c in circuits):
        return None
    ids={c["room_id"] for c in circuits}
    # A room spanning a different zone cannot be allocated proportionally.
    if any(c.get("room_id") in ids and mids.get(c["manifold_id"]) not in zones for c in topology["circuits"]):
        return None
    rooms=[r for r in topology["rooms"] if r["id"] in ids]
    if len(rooms)!=len(ids) or any(not finite(r.get("area_m2")) or r["area_m2"]<=0 for r in rooms):
        return None
    return sum(r["area_m2"] for r in rooms)

def overview(topology, energy, live):
    result={}
    for source in topology["sources"]:
        sid=source["id"]
        area=source_area(topology,source)
        if area is None:
            result[sid]={"area_m2":None}
            continue
        row={"area_m2":area,"periods":{}}
        q=live.get("sources",{}).get(sid,{})
        for key in ("thermal_measured_w","thermal_calculated_w","electrical_w"):
            v=q.get(key)
            row[key+"_m2"]=v/area if finite(v) else None
        for period,values in energy.get(sid,{}).items():
            e=values.get("electric_kwh")
            row["periods"][period]={"electric_kwh_m2":e/area if finite(e) and e>=0 and values.get("status")!="shared_meter" else None,
                                    "coverage":values.get("coverage")}
        result[sid]=row
    return result
