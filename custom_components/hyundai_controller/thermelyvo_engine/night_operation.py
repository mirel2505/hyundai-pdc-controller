"""Observed operating context for relative night advice, not hydraulic isolation.

Operating mode is a persistent state, not a periodic report: a Modbus
``operating_mode`` sensor that stays on "Heating" only reports on change,
so an unchanged value is still the current mode while the entity is
available. Freshness is therefore proven by the moving sensors on the
same communication link (flow, compressor frequency, supply/return
temperature). If those are frozen or missing, communication is treated
as dead and the mode becomes unknown again -- an old state is never
accepted blindly.
"""
from math import isfinite

PREFIX = "__night_mode__:"
LEGACY_PREFIX = "__review_mode__:"
# Stored source-flow series (m3/h), written by primary_relative_review.
# The prefix string must stay in sync with that module.
FLOW_PREFIX = "__review_flow__:"
# Retroactive flow evidence threshold, in m3/h. A modulating circulator
# heating a floor system moves roughly 0.5-2.5 m3/h; 0.30 m3/h (5 L/min
# total) is far above zero/noise and far below real heating circulation,
# so a stored flow at or above it proves the circuit was circulating.
FLOW_EVIDENCE_MIN_M3H = 0.30
# Moving sensors that prove the Modbus link is alive, and how old their
# last report may be (three missed five-minute samples). Matches the
# telemetry reader's default max age.
COMM_ROLES = ("flow", "compressor_frequency",
              "supply_temperature", "return_temperature")
COMM_MAX_AGE_SECONDS = 900
# Fallback freshness window when no moving sensor is bound at all: the
# pre-0.7.31 behaviour, where a recently reported state proves the link.
FALLBACK_MAX_AGE_SECONDS = 300

_NATIVE_MODES = {"heating": "heating", "cooling": "cooling", "dhw": "dhw",
                 "off": "off", "standby": "standby", "defrost": "defrost"}
_EXPLICIT_VALUES = {"heating": 1, "off": 0, "standby": 0, "defrost": 0,
                    "cooling": -2, "dhw": -2}


def valid(v):
    return type(v) in (float, int) and isfinite(v)


def mode_at(series, source_id, key):
    """Use legacy explicit observations only where no newer observation exists."""
    if not source_id:
        return -1
    current = series.get(PREFIX + source_id, {})
    v = current[key] if key in current else series.get(LEGACY_PREFIX + source_id, {}).get(key)
    return v if valid(v) and v in (-2, -1, 0, 1) else -1


def flow_at(series, source_id, key):
    """Stored source flow (m3/h) for one slot, or None when not stored.

    The stored sentinel for "no fresh flow reading" is -1; it is not a
    measurement and never counts as evidence.
    """
    if not source_id:
        return None
    v = series.get(FLOW_PREFIX + source_id, {}).get(key)
    return v if valid(v) and v >= 0 else None


def _fresh(stamp, now, max_age):
    return valid(stamp) and valid(now) and 0 <= now - stamp <= max_age


def communication_alive(rows, now, fallback_stamps=()):
    """Prove the heat pump link is alive from its moving sensors.

    When any moving sensor is bound, at least one must have reported a
    numeric value recently; frozen/missing moving sensors mean the mode
    state cannot be trusted, however plausible it looks. Only when no
    moving sensor is bound at all does a recently reported state
    (mode/compressor/defrost) prove the link, as before 0.7.31.
    """
    moving = [r for r in rows if r.get("role") in COMM_ROLES]
    if moving:
        return any(r.get("status") == "reported" and valid(r.get("value"))
                   and _fresh(r.get("timestamp"), now, COMM_MAX_AGE_SECONDS)
                   for r in moving)
    return any(_fresh(stamp, now, FALLBACK_MAX_AGE_SECONDS)
               for stamp in fallback_stamps)


def mode_samples(topology, modes, telemetry, native_states, now):
    """Persistent reported modes, gated by live communication evidence.

    A mapped gas burner that is off is evidence of no observed combustion,
    not of zero flow. Unknown and conflicting modes never imply heating.
    """
    values = {}
    for source in topology.get("sources", []):
        sid = source["id"]
        rows = [r for r in telemetry if r.get("group") == "sources" and r.get("owner_id") == sid]

        def binary(role, persistent=False):
            selected = [r for r in rows if r.get("role") == role]
            if len(selected) != 1:
                return None
            r = selected[0]
            stamp = r.get("timestamp")
            if r.get("status") != "reported" or not valid(stamp) or not valid(now):
                return None
            # Compressor/defrost are persistent states like the mode: an
            # unchanged on/off is still current while communication lives
            # (checked by the caller). The gas burner keeps the strict
            # freshness gate: unknown flame is never read as off.
            if persistent:
                if stamp > now:
                    return None
            elif not 0 <= now - stamp <= FALLBACK_MAX_AGE_SECONDS:
                return None
            return r["value"] if type(r.get("value")) is bool else None

        binary_stamps = tuple(r.get("timestamp") for r in rows
                              if r.get("role") in ("compressor", "defrost"))
        explicit = modes.get(sid, {})
        value = -1
        if explicit.get("status") == "reported":
            value = _EXPLICIT_VALUES.get(explicit.get("mode"), -1)
            if source.get("source_type") == "heat_pump":
                age = explicit.get("report_age_seconds")
                stamp = now - age if valid(age) and valid(now) else None
                if not communication_alive(rows, now, (stamp,) + binary_stamps):
                    value = -1
        elif not source.get("mode_binding"):
            meta = source.get("hub_source", {})
            if source.get("source_type") == "heat_pump" and meta.get("profile") == "midea" and meta.get("prefix"):
                sensor = native_states.get(sid, {})
                stamp = sensor.get("timestamp")
                # Actual operating-mode sensor, not the writable mode selector.
                # The state is persistent: no report-age gate on the mode
                # itself, only proof that communication is alive.
                state = sensor.get("state")
                mode = _NATIVE_MODES.get(state.strip().lower()) if isinstance(state, str) else None
                if (sensor.get("entity_id") == "sensor." + meta["prefix"] + "_operating_mode"
                        and mode is not None and valid(stamp) and valid(now) and stamp <= now
                        and communication_alive(rows, now, (stamp,) + binary_stamps)):
                    if mode in ("cooling", "dhw"):
                        value = -2
                    elif mode in ("off", "standby", "defrost"):
                        # A running compressor contradicts a reported off.
                        if binary("compressor", persistent=True) is not True:
                            value = 0
                    else:  # heating
                        compressor = binary("compressor", persistent=True)
                        defrost = binary("defrost", persistent=True)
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
        if state is not None and state.state not in ("unknown", "unavailable"):
            stamp = getattr(state, "last_reported", None) or state.last_updated
            result[s["id"]] = {"entity_id": eid, "state": state.state, "timestamp": stamp.timestamp()}
    return result
