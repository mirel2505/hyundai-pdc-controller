"""Server-side measurement windows, no equipment writes."""
from datetime import timedelta
from hashlib import sha256
from json import dumps
from uuid import uuid4

from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util

from .hydraulic_workflow import calibrated_estimates, current_reference, total_live_flow, window_quality
from .telemetry_reader import read_telemetry
from .thermal_scope import hydraulic_fingerprint, legacy_fingerprint


def topology_signature(topology):
    return hydraulic_fingerprint(topology)


def read_flow(hass, entity):
    sample=read_telemetry(hass,{"telemetry":[{"group":"sources","owner_id":"journal","role":"flow","entity_id":entity}]},max_age=90)[0]
    return sample["value"] if sample["status"]=="reported" else None


def cancel_window(journal,mid):
    previous=getattr(journal,"hub_windows",{}).pop(mid,None)
    if previous:
        previous["cancel"]()


def close_windows(journal):
    for mid in list(getattr(journal,"hub_windows",{})):
        cancel_window(journal,mid)


def start_window(hass,journal,topology,mid,entity):
    if not any(m["id"]==mid for m in topology["manifolds"]) or not entity.startswith("sensor."):
        raise ValueError("invalid_reference")
    if journal.closed:
        raise ValueError("journal_closed")
    value=read_flow(hass,entity)
    if value is None or value<=0:
        raise ValueError("unavailable_source_flow")
    if not hasattr(journal,"hub_windows"):
        journal.hub_windows={}
    cancel_window(journal,mid)
    start=dt_util.utcnow().timestamp()
    row={"token":uuid4().hex,"start":start,"entity":entity,"signature":topology_signature(topology),"samples":[(start,value)]}
    def tick(_now):
        stamp=dt_util.utcnow().timestamp()
        if stamp-start>1200:
            cancel_window(journal,mid)
            return
        row["samples"].append((stamp,read_flow(hass,entity)))
    row["cancel"]=async_track_time_interval(hass,tick,timedelta(seconds=10))
    journal.hub_windows[mid]=row
    return {"token":row["token"],"started_at":start,"value_m3h":value}


def finish_window(hass,journal,topology,mid,entity,token):
    row=getattr(journal,"hub_windows",{}).get(mid)
    if not row or row["token"]!=token or row["entity"]!=entity or row["signature"]!=topology_signature(topology):
        raise ValueError("measurement_window_changed")
    end=dt_util.utcnow().timestamp()
    result=window_quality([*row["samples"],(end,read_flow(hass,entity))],row["start"],end)
    if result["status"]!="stable":
        raise ValueError("source_flow_"+result["status"])
    return result,row["signature"]


def overview(hass,topology,journal):
    out={}
    for m in topology["manifolds"]:
        mid=m["id"]
        ref=current_reference(topology,mid,journal.entries)
        info=(ref or {}).get("context",{}).get("source_flow",{})
        eid=info.get("entity_id")
        live=read_flow(hass,eid) if eid else None
        # The calibration is invalid after topology edits, even if IDs survive.
        model=calibrated_estimates(topology,mid,journal.entries,live) if info.get("topology_signature") in (topology_signature(topology),legacy_fingerprint(topology)) else {"status":"calibration_required","estimated_lmin":{}}
        total=total_live_flow(topology,mid,lambda eid: read_flow(hass,eid))
        out[mid]={"reference":ref,"source_live_m3h":live,"model":model,**total}
    return out
