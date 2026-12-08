"""Sampled defrost losses and observed supply recovery; no causal claims."""
from math import isfinite

RECOVERY_LIMIT_S = 3600
RECOVERY_TOLERANCE_C = 0.3


def number(v):
    return type(v) in (int, float) and isfinite(v)


def negative_heat_kwh(a, b, seconds):
    """Integrate negative power under piecewise-linear interpolation."""
    if not all(number(v) for v in (a, b, seconds)) or seconds <= 0:
        return None
    if a <= 0 and b <= 0:
        return -(a+b)/2*seconds/3600000
    if a >= 0 and b >= 0:
        return 0.0
    negative = min(a,b)
    return negative**2/(2*abs(b-a))*seconds/3600000


def start_recovery(event, sample):
    target = event.get("pre_defrost_supply_c")
    supply = sample.get("supply_c")
    if not number(target) or not number(supply):
        return None, {"recovery_status":"missing_reference", "recovery_s":None}
    pending = {"event":event, "timestamp":sample["timestamp"], "target":target,
               "last_energy":sample.get("electric_kwh"), "start_energy":sample.get("electric_kwh"),
               "energy_valid":sample.get("electric_confirmed") is True and number(sample.get("electric_kwh"))}
    if supply >= target-RECOVERY_TOLERANCE_C:
        return None, {"recovery_status":"recovered", "recovery_s":0.0,
                      "recovery_electric_kwh":0.0 if pending["energy_valid"] else None}
    return pending, {"recovery_status":"pending", "recovery_s":None}


def advance_recovery(pending, sample, *, max_gap=90):
    """Return next pending state and optional amendment. No data across gaps."""
    t = sample.get("timestamp")
    active = sample.get("active")
    supply = sample.get("supply_c")
    if (not number(t) or not 0 < t-pending["timestamp"] <= max_gap
            or type(active) is not bool or not number(supply)):
        return None, {"recovery_status":"interrupted", "recovery_s":None}
    if active:
        return None, {"recovery_status":"next_defrost", "recovery_s":None}
    elapsed = t-pending["event"]["end"]
    if elapsed > RECOVERY_LIMIT_S:
        return None, {"recovery_status":"timeout", "recovery_s":None}
    energy = sample.get("electric_kwh")
    valid = (pending["energy_valid"] and sample.get("electric_confirmed") is True
             and number(energy) and number(pending["last_energy"]) and energy >= pending["last_energy"])
    if supply >= pending["target"]-RECOVERY_TOLERANCE_C:
        return None, {"recovery_status":"recovered", "recovery_s":elapsed,
                      "recovery_electric_kwh":energy-pending["start_energy"] if valid else None}
    return {**pending,"timestamp":t,"last_energy":energy,"energy_valid":valid}, None


def summarize(events):
    result = {"count":len(events)}
    for key in ("duration_s","electric_kwh","thermal_extracted_kwh","recovery_s","recovery_electric_kwh"):
        values = [e[key] for e in events if number(e.get(key)) and e[key]>=0]
        result[key] = sum(values) if values else None
        result[key+"_count"] = len(values)
    result["recovered_count"] = sum(e.get("recovery_status")=="recovered" for e in events)
    return result
