"""Analysis-only projection of rooms with identical temperature references.

Physical room IDs, circuits, journal, storage and configuration are never changed.
Shared readings are one observation, not independent evidence about each room.
"""
from copy import deepcopy
from .temperature import comfort_bounds
from .weather_history import valid


def project(topology, series=None):
    if "_hub_shared_groups" in topology:
        return topology,series,topology["_hub_shared_groups"]
    bindings={}
    owners={}
    for b in topology["bindings"]:
        rid=b["room_id"];eid=b["entity_id"]
        bindings.setdefault(rid,[]).append((eid,b.get("attribute") or "",b.get("offset_c",0)))
        owners.setdefault(eid,set()).add(rid)
    shared={rid for ids in owners.values() if len(ids)>1 for rid in ids}
    if not shared:return topology,series,{}
    mids={m["id"]:m["zone_id"] for m in topology["manifolds"]}
    zones={}
    for c in topology["circuits"]:
        zones.setdefault(c.get("room_id"),set()).add(mids.get(c["manifold_id"]))
    rooms={r["id"]:r for r in topology["rooms"]}
    groups={}
    for rid in sorted(shared):
        if rid not in rooms or not bindings.get(rid):continue
        signature=tuple(sorted(bindings[rid]))
        peers=sorted({i for eid,_,_ in signature for i in owners[eid]})
        if len(peers)<2 or rid!=peers[0]:continue
        # Identical complete sensor sets and calibrations, same physical zone,
        # target and comfort bounds. Partial overlaps are not equivalent.
        if any(i not in rooms or tuple(sorted(bindings.get(i,[])))!=signature
               or zones.get(i)!=zones.get(rid) or len(zones.get(i,set()))!=1
               or not valid(rooms[i].get("heating_target_c"))
               or rooms[i]["heating_target_c"]!=rooms[rid]["heating_target_c"]
               or comfort_bounds(rooms[i])!=comfort_bounds(rooms[rid])
               or rooms[i].get("hub_emitters",[])!=rooms[rid].get("hub_emitters",[])
               for i in peers):continue
        if topology.get("outdoor_entity_id") in {e for e,_,_ in signature}:continue
        groups[rid]=peers
    if not groups:return topology,series,{}
    t=deepcopy(topology)
    representative={rid:rep for rep,ids in groups.items() for rid in ids}
    t["_hub_shared_groups"]=groups
    t["rooms"]=[r for r in t["rooms"] if representative.get(r["id"],r["id"])==r["id"]]
    for r in t["rooms"]:
        ids=groups.get(r["id"])
        if ids:
            areas=[rooms[i].get("area_m2") for i in ids]
            r["area_m2"]=sum(areas) if all(valid(a) and a>0 for a in areas) else None
    t["bindings"]=[b for b in t["bindings"] if representative.get(b["room_id"],b["room_id"])==b["room_id"]]
    for c in t["circuits"]:
        rid=c.get("room_id")
        if rid in representative:c["room_id"]=representative[rid]
    if series is None:return t,None,groups
    s=dict(series)
    for rep,ids in groups.items():
        # Require matching valid samples for all aliases in the same slot.
        # Old, asynchronous or conflicting history is not used as group evidence.
        s[rep]={k:v for k,v in series.get(rep,{}).items() if valid(v)
                and all(valid(series.get(i,{}).get(k)) and abs(series[i][k]-v)<=.05+1e-9 for i in ids)}
        for rid in ids:
            if rid!=rep:s.pop(rid,None)
    return t,s,groups
