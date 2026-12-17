"""Gate manual directional reassessment independently of isolated effect learning."""
from datetime import datetime
from math import ceil
from .weather_history import valid, DAY, SLOT
from .flow_observations import intervention_events
from .hydraulic_workflow import circuit_ids, complete


def _stamp(row):
    try:
        dt=datetime.fromisoformat(row["timestamp"])
        return dt.timestamp() if dt.utcoffset() is not None else None
    except (ValueError,TypeError,KeyError,OverflowError):
        return None


def completed_reassessment(topology,zones,journal,since,start,end):
    """The entire current 48 h window must follow a committed full adjustment.

    A finished multi-loop change is eligible for manual review, not isolated
    attribution. An unfinished or unconfirmed change is never treated as such.
    No stored effect, journal record, epoch or calibration is mutated.
    """
    if not valid(since) or since>start or end-start!=2*DAY:return False
    mids={m["id"] for m in topology["manifolds"] if m["zone_id"] in zones}
    relevant=[r for r in journal if r.get("manifold_id") in mids]
    if any(not valid(_stamp(r)) for r in relevant):return False
    events=intervention_events(relevant)
    adjusted=False
    for mid in mids:
        records=sorted([r for r in relevant if r["manifold_id"]==mid],key=_stamp)
        changes=sorted([r for r in events if r["manifold_id"]==mid],key=_stamp)
        if not changes:continue
        last=changes[-1]
        ids=circuit_ids(topology,mid)
        if last is records[0] and last.get("phase")=="before" and last.get("previous_id") is None and complete(last,ids):
            continue
        if last.get("phase") not in ("after","adjustment") or not complete(last,ids):return False
        if not sum(last["flows_lmin"].values())>0:return False
        selected=last.get("adjusted_circuit_ids",[])
        if not isinstance(selected,list) or not set(selected)<=ids or (last["phase"]=="adjustment" and not selected):return False
        previous=[r for r in records if r.get("id") and r["id"]==last.get("previous_id")]
        if len(previous)!=1 or not complete(previous[0],ids) or _stamp(previous[0])>_stamp(last):return False
        if ceil(max(since,_stamp(last))/SLOT)*SLOT>start:return False
        adjusted=True
    return adjusted
