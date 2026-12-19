"""Server-side measurement windows, no equipment writes.

The Modbus flow sensor reports on change: a stable, correct flow can
keep the same value for minutes, so its last report ages while the
value is still current -- the same pattern as the operating mode in
0.7.31. An unchanged flow is therefore accepted as the current flow
while the entity is available and communication on the same link is
proven by the moving sensors (supply/return temperature, compressor
frequency). If every moving sensor is frozen too, communication is
treated as dead and the old value is rejected, never accepted blindly.
"""
from datetime import timedelta
from hashlib import sha256
from json import dumps
from uuid import uuid4

from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util

from .hydraulic_workflow import calibrated_estimates, current_reference, total_live_flow, window_quality
from .night_operation import COMM_MAX_AGE_SECONDS, COMM_ROLES
from .telemetry_reader import read_telemetry
from .thermal_scope import hydraulic_fingerprint, legacy_fingerprint

# A flow reported this recently is fresh on its own. Older than this it
# needs the communication proof below instead of being rejected.
FLOW_FRESH_SECONDS = 90


def topology_signature(topology):
    return hydraulic_fingerprint(topology)


def _communication_alive(hass, topology, entity, now):
    """At least one moving sensor on the flow's source reported lately."""
    bindings = (topology or {}).get("telemetry", [])
    owners = {b.get("owner_id") for b in bindings
              if b.get("entity_id") == entity and b.get("role") == "flow"}
    rows = [b for b in bindings
            if b.get("owner_id") in owners and b.get("role") in COMM_ROLES
            and b.get("entity_id") != entity]
    if not rows:
        return False
    for sample in read_telemetry(hass, {"telemetry": rows},
                                 max_age=COMM_MAX_AGE_SECONDS, now=now):
        if sample["status"] == "reported" and sample["value"] is not None:
            return True
    return False


def flow_sample(hass, entity, topology=None, *, now=None):
    """Fresh re-read of the source flow at the moment it is needed.

    Returns the current value with its report age and how freshness was
    proven: ``fresh_report`` (reported within FLOW_FRESH_SECONDS) or
    ``persistent_value`` (unchanged value, entity available,
    communication proven). ``value`` is None when neither holds.
    """
    now = dt_util.utcnow() if now is None else now
    sample = read_telemetry(
        hass, {"telemetry": [{"group": "sources", "owner_id": "journal",
                              "role": "flow", "entity_id": entity}]},
        max_age=10 ** 9, now=now)[0]
    result = {"value": None, "age_seconds": sample["age_seconds"],
              "timestamp": sample["timestamp"], "basis": None}
    age = sample["age_seconds"]
    if sample["value"] is None or age is None or age < 0:
        return result
    if age <= FLOW_FRESH_SECONDS:
        result.update(value=sample["value"], basis="fresh_report")
    elif _communication_alive(hass, topology, entity, now):
        result.update(value=sample["value"], basis="persistent_value")
    return result


def read_flow(hass, entity, topology=None):
    return flow_sample(hass, entity, topology)["value"]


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
    value=read_flow(hass,entity,topology)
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
        row["samples"].append((stamp,read_flow(hass,entity,topology)))
    # Sample every second during adjustments: the flow must be
    # live while the user turns the valves, not a 10 s-old snapshot.
    row["cancel"]=async_track_time_interval(hass,tick,timedelta(seconds=1))
    journal.hub_windows[mid]=row
    return {"token":row["token"],"started_at":start,"value_m3h":value}


def finish_window(hass,journal,topology,mid,entity,token):
    row=getattr(journal,"hub_windows",{}).get(mid)
    if not row or row["token"]!=token or row["entity"]!=entity or row["signature"]!=topology_signature(topology):
        raise ValueError("measurement_window_changed")
    end=dt_util.utcnow().timestamp()
    # Fresh re-read at the moment of saving, never a cached value.
    result=window_quality([*row["samples"],(end,read_flow(hass,entity,topology))],row["start"],end)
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
        live=read_flow(hass,eid,topology) if eid else None
        # The calibration is invalid after topology edits, even if IDs survive.
        model=calibrated_estimates(topology,mid,journal.entries,live) if info.get("topology_signature") in (topology_signature(topology),legacy_fingerprint(topology)) else {"status":"calibration_required","estimated_lmin":{}}
        total=total_live_flow(topology,mid,lambda eid: read_flow(hass,eid,topology))
        out[mid]={"reference":ref,"source_live_m3h":live,"model":model,**total}
    return out
