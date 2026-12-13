"""Pure temperature validation and room summaries, without HA dependencies."""
from __future__ import annotations

import math
from statistics import mean


def temperature_c(value, unit):
    """Convert a finite temperature reading; unknown units are unavailable."""
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(result):
        return None
    if unit in ("°F", "F"):
        result = (result - 32) * 5 / 9
    elif unit in ("K",):
        result -= 273.15
    elif unit not in ("°C", "C"):
        return None
    return result if -60 <= result <= 100 else None


def summarize_room(readings, target_c=None, tolerance_c=0.3):
    """Use the arithmetic mean of valid distinct bindings for this preview.

    No persistent-balance or hardware-control conclusion is made here.
    """
    values = {}
    for reading in readings:
        value = reading.get("temperature_c")
        if value is not None and math.isfinite(value):
            values[reading["entity_id"]] = value
    current = mean(values.values()) if values else None
    deviation = current - target_c if current is not None and target_c is not None else None
    status = "unknown"
    if deviation is not None:
        if error_within(deviation, tolerance_c):
            status = "within"
        else:
            status = "warm" if deviation > 0 else "cold"
    return {"temperature_c": current, "target_c": target_c, "deviation_c": deviation,
            "status": status, "valid_count": len(values), "configured_count": len(readings)}


def calibrated_temperature(raw, offset_c=0):
    """Apply a declared local correction only to an existing valid reading."""
    if raw is None or type(offset_c) not in (int,float) or not math.isfinite(offset_c) or not -5 <= offset_c <= 5:
        return None
    corrected = raw + offset_c
    return corrected if -60 <= corrected <= 100 else None


def comfort_tolerance(room):
    value = room.get("comfort_tolerance_c", .3)
    return value if type(value) in (int,float) and math.isfinite(value) and .1 <= value <= 2 else .3


def valid_bounds(lower, upper):
    return (type(lower) in (int, float) and type(upper) in (int, float)
            and math.isfinite(lower) and math.isfinite(upper)
            and -3 <= lower <= 0 <= upper <= 3
            and abs(lower*10-round(lower*10)) < 1e-8
            and abs(upper*10-round(upper*10)) < 1e-8)


def comfort_bounds(room):
    lower, upper = room.get("comfort_lower_c"), room.get("comfort_upper_c")
    if valid_bounds(lower, upper):
        return float(lower), float(upper)
    value = comfort_tolerance(room)
    return -value, value


def error_within(error, tolerance, margin=0):
    """Bounds constrain comfort, never change the target or safety margins."""
    lo, hi = tolerance if isinstance(tolerance, (tuple, list)) else (-tolerance, tolerance)
    return lo - 1e-9 <= error-margin and error+margin <= hi + 1e-9
