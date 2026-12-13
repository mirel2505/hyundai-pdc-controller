"""Directional screening is separate from strict whole-house quality gates."""
from .sensor_quality import quality_flags
from .weather_history import valid, DAY, SLOT

def directional_quality(series,rooms,start,end,*,complete_window):
    flags=quality_flags(series,[r["id"] for r in rooms],start,end)
    if complete_window:
        for day in (start,start+DAY):
            keys=[str(k) for k in range(day,day+DAY,SLOT)
                  if valid(series.get("__outdoor__",{}).get(str(k)))]
            # Do not relabel an exterior data gap or whole-house outage as
            # independent room failures; common coverage is still checked.
            if len(keys)<.9*(DAY//SLOT):continue
            for r in rooms:
                rid=r["id"]
                if sum(valid(series.get(rid,{}).get(k)) for k in keys)<.9*(DAY//SLOT):
                    q=flags.setdefault(rid,{"flags":[],"spike_count":0,"first_spike_at":None})
                    if "insufficient_room_coverage" not in q["flags"]:
                        q["flags"].append("insufficient_room_coverage")
    return {rid:{**q,"directional_status":"warning" if set(q["flags"])=={"flat_with_changing_peers"} else "excluded"}
            for rid,q in flags.items()}

def append_excluded_rooms(row,excluded,circuits):
    for rid in sorted(excluded):
        row["rooms"][rid]={"direction":"observe","sensor_quality_status":"excluded",
            "mean_error_c":None,"relative_error_c":None,
            "circuits":[dict(id=c["id"],position=c["position"],manifold_id=c["manifold_id"])
                        for c in circuits if c.get("room_id")==rid]}
