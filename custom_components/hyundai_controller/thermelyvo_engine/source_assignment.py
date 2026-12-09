"""Shared equipment selection for thermal analysis; no hardware commands."""
from copy import deepcopy
from .topology import TopologyError

STRATEGIES = {"unknown", "single", "alternate", "parallel", "cascade", "manual"}


def configure_assignment(topology, zone_id, strategy, primary, auxiliaries):
    data = deepcopy(topology)
    zone = next((z for z in data["zones"] if z["id"] == zone_id), None)
    if zone is None or strategy not in STRATEGIES or not isinstance(auxiliaries, list):
        raise TopologyError("invalid_reference")
    if primary is not None and not isinstance(primary, str):
        raise TopologyError("invalid_reference")
    if not all(isinstance(s, str) for s in auxiliaries):
        raise TopologyError("invalid_reference")
    ids = ([primary] if primary else []) + auxiliaries
    sources = {s["id"]: s for s in data["sources"]}
    if len(set(ids)) != len(ids) or not set(ids) <= sources.keys():
        raise TopologyError("invalid_reference")
    if not ids:
        if strategy != "unknown" or primary is not None:
            raise TopologyError("invalid_source_strategy")
    elif not primary or strategy == "unknown":
        raise TopologyError("invalid_source_strategy")
    if strategy == "single" and len(ids) != 1:
        raise TopologyError("invalid_source_strategy")
    if strategy in ("alternate", "parallel", "cascade") and len(ids) < 2:
        raise TopologyError("invalid_source_strategy")
    if strategy == "cascade" and (sources[primary]["source_type"] != "heat_pump" or
                                  sum(sources[i]["source_type"] == "heat_pump" for i in ids) < 2):
        raise TopologyError("invalid_cascade")
    # Keep physical catalog identities, telemetry, controls and other zones.
    for source in data["sources"]:
        zones = [z for z in source.get("zone_ids", []) if z != zone_id]
        if source["id"] in ids:
            zones.append(zone_id)
        source["zone_ids"] = zones
    zone["source_strategy"] = strategy
    if primary:
        zone["hub_primary_source_id"] = primary
    else:
        zone.pop("hub_primary_source_id", None)
    if strategy != "alternate":
        zone.pop("declared_switch_c", None)
    return data


def unlink_source(topology, source_id):
    """Remove a source from analysis, never delete physical equipment."""
    data = deepcopy(topology)
    source = next((s for s in data["sources"] if s["id"] == source_id), None)
    if source is None:
        raise TopologyError("invalid_reference")
    affected = set(source.get("zone_ids", []))
    source["zone_ids"] = []
    for z in data["zones"]:
        if z["id"] not in affected and z.get("hub_primary_source_id") != source_id:
            continue
        remaining = [s for s in data["sources"] if z["id"] in s.get("zone_ids", [])]
        if z.get("hub_primary_source_id") == source_id:
            z.pop("hub_primary_source_id", None)
        # No implicit promotion of another physical source. Require explicit review.
        z["source_strategy"] = "unknown"
        z.pop("declared_switch_c", None)
    return data
