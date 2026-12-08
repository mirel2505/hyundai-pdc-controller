"""Optional raw fuel counters, independent of calorific value and billing."""
from copy import deepcopy
from .fuel_economics import UNIT_ALIASES, finite
from .reported_counter import MAX_REPORT_GAP

FUEL_UNITS = {"natural_gas": ("kWh", "m3"), "lpg": ("kWh", "m3", "L", "kg")}


def meter_unit(attributes):
    if attributes.get("state_class") not in ("total", "total_increasing"):
        return None
    return UNIT_ALIASES.get(attributes.get("unit_of_measurement"))


def configure_raw_meter(topology, source_id, kind, entity_id, unit):
    data = deepcopy(topology)
    source = next((s for s in data["sources"] if s["id"] == source_id), None)
    if source is None or source["source_type"] not in ("gas", "other", "hybrid", "unintegrated"):
        raise ValueError("invalid_source")
    if entity_id is None:
        source.pop("raw_fuel_meter", None)
        return data
    if (kind not in FUEL_UNITS or unit not in FUEL_UNITS[kind]
            or not isinstance(entity_id, str) or not entity_id.startswith("sensor.") or len(entity_id) <= 7):
        raise ValueError("invalid_meter")
    if source.get("fuel", {}).get("meter_entity"):
        raise ValueError("existing_fuel_meter")
    used = {b["entity_id"] for b in data.get("telemetry", [])
            if b["group"] == "sources" and b["role"] in ("electrical_energy", "thermal_energy")}
    for s in data["sources"]:
        used.add(s.get("fuel", {}).get("meter_entity"))
        if s["id"] != source_id:
            used.add(s.get("raw_fuel_meter", {}).get("entity_id"))
    if entity_id in used:
        raise ValueError("shared_meter")
    source["raw_fuel_meter"] = {"kind": kind, "entity_id": entity_id, "unit": unit}
    return data


def raw_sample(state, config, now):
    result = {"entity_id": config["entity_id"], "status": "unavailable", "value": None,
              "timestamp": None, "report_deltas": True,
              "signature_extra": ["raw_fuel", config["kind"], config["unit"], "report_delta_v1"]}
    if state is None:
        return result
    reported = getattr(state, "last_reported", None) or state.last_updated
    stamp = reported.timestamp()
    result["timestamp"] = stamp
    try:
        value = float(state.state)
    except (ValueError, TypeError, OverflowError):
        return result
    if meter_unit(state.attributes) == config["unit"] and finite(value) and 0 <= now-stamp <= MAX_REPORT_GAP:
        result.update(status="reported", value=value)
    return result
