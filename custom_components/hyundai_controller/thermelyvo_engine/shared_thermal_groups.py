"""Independent observation selection for rooms with identical temperature references.

Physical room IDs, circuits, journal, storage and configuration are never changed.
Shared readings are one observation, not independent evidence about each room.
"""
from .temperature import comfort_bounds
from .weather_history import valid


def project(topology, series=None):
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
    # Only observations are normalized. The physical topology is never
    # projected, copied with altered ownership, or merged.
    if series is None:return topology,None,groups
    s=dict(series)
    for rep,ids in groups.items():
        s[rep]={k:v for k,v in series.get(rep,{}).items() if valid(v)
                and all(valid(series.get(i,{}).get(k)) and abs(series[i][k]-v)<=.05+1e-9 for i in ids)}
    return topology,s,groups


def shared_members(groups):
    return {i for ids in groups.values() for i in ids}


def unresolved_conflicts(topology, groups):
    from .topology import temperature_conflicts
    return temperature_conflicts(topology)-shared_members(groups)


def reference_rooms(rooms, groups):
    """Deduplicate statistical observations, not the physical room inventory."""
    aliases={i for rep,ids in groups.items() for i in ids if i!=rep}
    by_id={r["id"]:r for r in rooms}
    result=[]
    for r in rooms:
        rid=r["id"]
        if rid in aliases:continue
        row=dict(r)
        if rid in groups:
            areas=[by_id[i].get("area_m2") for i in groups[rid] if i in by_id]
            row["area_m2"]=sum(areas) if len(areas)==len(groups[rid]) and all(valid(a) and a>0 for a in areas) else None
        result.append(row)
    return result
