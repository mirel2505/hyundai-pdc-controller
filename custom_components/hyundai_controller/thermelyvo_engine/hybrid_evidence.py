"""Conservative observed source isolation for direct, alternate-source heating.

Five-minute snapshots are evidence, not continuous physical proof. Missing,
simultaneous, switched or ambiguous operation cannot train quantitative trials.
"""
from .weather_history import valid, SLOT
from .operation_mode import classify_mode

PREFIX = "__source_isolation__:"
ACTIVE = 1
ISOLATED = 0
MAX_AGE = 300


def mode_key(source_id):
    return PREFIX + source_id


def isolation_samples(topology, modes, telemetry, now):
    """Return numeric evidence only with independent mode and flow sensors."""
    sources = topology.get("sources", [])
    if len(sources) < 2 or not valid(now):
        return {}
    modes_ids = [s.get("mode_binding", {}).get("entity_id") for s in sources]
    if not all(isinstance(i, str) and i for i in modes_ids) or len(set(modes_ids)) != len(sources):
        return {}
    samples = {}
    for source in sources:
        sid = source["id"]
        matching = [t for t in telemetry if t.get("group") == "sources"
                    and t.get("owner_id") == sid and t.get("role") == "flow"]
        if len(matching) != 1:
            return {}
        samples[sid] = matching[0]
    flow_ids = [s.get("entity_id") for s in samples.values()]
    if not all(isinstance(i, str) and i for i in flow_ids) or len(set(flow_ids + modes_ids)) != 2*len(sources):
        return {}
    values = {}
    for sid, s in samples.items():
        mode = modes.get(sid, {})
        if (mode.get("status") != "reported" or s.get("status") != "reported"
                or s.get("unit") != "m³/h" or not valid(s.get("value"))
                or not valid(s.get("timestamp")) or not 0 <= now-s["timestamp"] <= MAX_AGE):
            return {}
        if mode.get("mode") == "heating" and s["value"] > 0:
            values[mode_key(sid)] = ACTIVE
        elif mode.get("mode") == "off" and s["value"] == 0:
            values[mode_key(sid)] = ISOLATED
        else:
            return {}
    return values if list(values.values()).count(ACTIVE) == 1 else {}


def current_source(topology, values):
    sources = topology.get("sources", [])
    if len(sources) < 2:
        return None
    states = {s["id"]: values.get(mode_key(s["id"])) for s in sources}
    active = [sid for sid, value in states.items() if valid(value) and value == ACTIVE]
    if len(active) != 1 or any(not valid(v) or v not in (ACTIVE, ISOLATED) for v in states.values()):
        return None
    return active[0]


def window_source(topology, series, start, end):
    """Require complete evidence at every slot and no source switch."""
    if not all(valid(x) and int(x) == x and x % SLOT == 0 for x in (start, end)) or end <= start:
        return None
    found = None
    for stamp in range(int(start), int(end), SLOT):
        values = {mode_key(s["id"]): series.get(mode_key(s["id"]), {}).get(str(stamp))
                  for s in topology.get("sources", [])}
        active = current_source(topology, values)
        if active is None or (found is not None and active != found):
            return None
        found = active
    return found


def read_modes(hass, topology, now):
    """Read current mapped source state without issuing any equipment command."""
    result = {}
    for source in topology.get("sources", []):
        binding = source.get("mode_binding")
        if not binding:
            continue
        state = hass.states.get(binding["entity_id"])
        stamp = (getattr(state, "last_reported", None) or state.last_updated) if state else None
        row = classify_mode(binding, state.state if state else None,
                            stamp.timestamp() if stamp else None, now)
        row["report_age_seconds"]=now-stamp.timestamp() if stamp else None
        row["report_basis"]="ha_last_reported" if state and getattr(state,"last_reported",None) else "ha_last_updated" if stamp else None
        result[source["id"]]=row
    return result
