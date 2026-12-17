"""Observed operating context for relative night advice, not hydraulic isolation."""
from math import isfinite

PREFIX = "__night_mode__:"
LEGACY_PREFIX = "__review_mode__:"


def valid(v):
    return type(v) in (float, int) and isfinite(v)


def mode_at(series, source_id, key):
    """Use legacy explicit observations only where no newer observation exists."""
    if not source_id:
        return -1
    current = series.get(PREFIX + source_id, {})
    v = current[key] if key in current else series.get(LEGACY_PREFIX + source_id, {}).get(key)
    return v if valid(v) and v in (-2, -1, 0, 1) else -1


def mode_samples(topology, modes, telemetry, native_states, now):
    """Keep fresh reported modes; use narrowly identified native observations.

    A mapped gas burner that is off is evidence of no observed combustion,
    not of zero flow. Unknown and conflicting modes never imply heating.
    """
    values = {}
    for source in topology.get("sources", []):
        sid = source["id"]
        rows = [r for r in telemetry if r.get("group") == "sources" and r.get("owner_id") == sid]

        def binary(role):
            selected = [r for r in rows if r.get("role") == role]
            if len(selected) != 1:
                return None
            r = selected[0]
            stamp = r.get("timestamp")
            if r.get("status") != "reported" or not valid(stamp) or not valid(now) or not 0 <= now - stamp <= 300:
                return None
            return r["value"] if type(r.get("value")) is bool else None

        explicit = modes.get(sid, {})
        value = -1
        if explicit.get("status") == "reported":
            value = {"heating": 1, "off": 0, "standby": 0, "defrost": 0,
                     "cooling": -2, "dhw": -2}.get(explicit.get("mode"), -1)
        elif not source.get("mode_binding"):
            meta = source.get("hub_source", {})
            if source.get("source_type") == "heat_pump" and meta.get("profile") == "midea" and meta.get("prefix"):
                sensor = native_states.get(sid, {})
                stamp = sensor.get("timestamp")
                # Actual operating-mode sensor, not the writable mode selector.
                if (sensor.get("entity_id") == "sensor." + meta["prefix"] + "_operating_mode"
                        and sensor.get("state") == "Heating" and valid(stamp) and valid(now)
                        and 0 <= now - stamp <= 300):
                    compressor, defrost = binary("compressor"), binary("defrost")
                    if defrost is True:
                        value = 0
                    elif defrost is False and compressor is not None:
                        value = int(compressor)
            elif source.get("source_type") == "gas":
                burner = binary("burner")
                if burner is not None:
                    value = -2 if burner else 0
        values[PREFIX + sid] = value
    return values


def read_native(hass, topology):
    """Read only the native operating-state sensor of a configured Midea source."""
    result = {}
    for s in topology.get("sources", []):
        meta = s.get("hub_source", {})
        if s.get("source_type") != "heat_pump" or meta.get("profile") != "midea" or not meta.get("prefix") or s.get("mode_binding"):
            continue
        eid = "sensor." + meta["prefix"] + "_operating_mode"
        state = hass.states.get(eid)
        if state is not None:
            stamp = getattr(state, "last_reported", None) or state.last_updated
            result[s["id"]] = {"entity_id": eid, "state": state.state, "timestamp": stamp.timestamp()}
    return result
