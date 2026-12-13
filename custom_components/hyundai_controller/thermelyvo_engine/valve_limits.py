"""User-declared mechanical end stops; never inferred from measured flow."""
from copy import deepcopy
from datetime import datetime,timezone

def full_ids(topology,mid,positions):
    return {c["id"] for c in topology["circuits"] if c["manifold_id"]==mid
            and positions.get(c["id"],{}).get("fully_open") is True
            and positions.get(c["id"],{}).get("manifold_id")==mid}

def update_positions(topology,mid,positions,fully_open_ids):
    ids={c["id"] for c in topology["circuits"] if c["manifold_id"]==mid}
    if not ids or not isinstance(fully_open_ids,list) or len(set(fully_open_ids))!=len(fully_open_ids) or not set(fully_open_ids)<=ids:
        raise ValueError("invalid_valve_positions")
    updated=deepcopy(positions)
    for cid in ids:updated.pop(cid,None)
    stamp=datetime.now(timezone.utc).isoformat()
    for cid in fully_open_ids:updated[cid]={"manifold_id":mid,"fully_open":True,"declared_at":stamp}
    return updated

def apply_valve_limits(topology,advice,positions):
    """Preserve thermal need; distinguish it from feasible physical direction."""
    full=set().union(*(full_ids(topology,m["id"],positions) for m in topology["manifolds"]))
    if not full:return
    for row in advice.values():
        for r in row.get("rooms",{}).values():
            direction=(r.get("review_candidate",{}).get("direction") or r.get("direction")) if not r.get("effect_guard") else "observe"
            for c in r.get("circuits",[]):
                if c["id"] not in full:continue
                c["fully_open"]=True
                if direction=="increase":
                    c["direction_limit"]="fully_open"
                    c["feasible_direction"]="observe"
            if r.get("circuits") and all(c.get("direction_limit")=="fully_open" for c in r["circuits"]):
                r["hydraulic_limit"]="fully_open"

def positions_at(positions,end):
    """Do not backdate newly declared positions into an earlier report."""
    result={}
    for cid,position in positions.items():
        try:
            if datetime.fromisoformat(position["declared_at"]).timestamp()<=end:
                result[cid]=position
        except (ValueError,TypeError,KeyError,OverflowError):
            continue
    return result
