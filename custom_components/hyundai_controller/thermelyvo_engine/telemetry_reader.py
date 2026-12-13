"""Read-only Home Assistant telemetry adapter."""
from homeassistant.util import dt as dt_util

from .telemetry import convert


def read_telemetry(hass, topology, max_age=900, *, now=None):
    """Expose report age and normalized values; reject stale/future reports."""
    now = dt_util.utcnow() if now is None else now
    result = []
    states = {}
    for binding in topology.get("telemetry", []):
        sample = {**binding, "value": None, "unit": None,
                  "timestamp": None, "age_seconds": None, "status": "unavailable"}
        entity_id = binding["entity_id"]
        if entity_id not in states:
            states[entity_id] = hass.states.get(entity_id)
        state = states[entity_id]
        sample["report_basis"] = None
        sample["availability_reason"] = "missing" if state is None else "unavailable"
        if state is not None and state.state not in ("unknown", "unavailable"):
            last_reported = getattr(state, "last_reported", None)
            reported = last_reported or state.last_updated
            sample["report_basis"] = "ha_last_reported" if last_reported else "ha_last_updated"
            age = (now - reported).total_seconds()
            value, unit = convert(binding["role"], state.state, state.attributes.get("unit_of_measurement"))
            sample.update(unit=unit, timestamp=reported.timestamp(), age_seconds=age)
            sample["availability_reason"] = None
            if not 0 <= age <= max_age:
                sample["status"] = "stale"
            elif value is None:
                sample["status"] = "invalid"
            else:
                sample.update(value=value, status="reported")
        result.append(sample)
    return result


def restrict_age(rows, max_age=900):
    """Apply the strict age gate to a slower snapshot without re-reading HA."""
    result = []
    for row in rows:
        item = dict(row)
        age = item.get("age_seconds")
        if age is not None and not 0 <= age <= max_age:
            item.update(value=None, status="stale")
        result.append(item)
    return result
