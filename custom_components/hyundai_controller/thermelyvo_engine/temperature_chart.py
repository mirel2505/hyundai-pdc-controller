"""Bounded visualization of committed room samples, never interpolate gaps."""
from math import ceil, isfinite
from .history import SAMPLE_SECONDS, bucket
from .history_persistence import valid_timestamp

HOURS = (24, 48, 72, 168)
OUTDOOR_KEY = "__outdoor__"


def _temperature(value):
    return value if type(value) in (int, float) and isfinite(value) else None


def room_chart(topology, data, room_id, hours, mode, now, since, matches):
    if type(hours) is not int or hours not in HOURS or mode not in ("heating", "cooling"):
        raise ValueError("invalid_chart")
    room = next((r for r in topology["rooms"] if r["id"] == room_id), None)
    if room is None or not valid_timestamp(now):
        raise ValueError("invalid_reference")
    # Include completed slots only; the transition slot is ambiguous.
    end = bucket(now)
    start = end - hours*3600
    first = ceil(since/SAMPLE_SECONDS)*SAMPLE_SECONDS if matches and valid_timestamp(since) else end
    room_data, outdoor = data.get(room_id, {}), data.get(OUTDOOR_KEY, {})
    points = []
    for stamp in range(start, end, SAMPLE_SECONDS):
        eligible = stamp >= first
        points.append([stamp, _temperature(room_data.get(str(stamp))) if eligible else None,
                       _temperature(outdoor.get(str(stamp))) if eligible and topology.get("outdoor_entity_id") else None])
    return {"start": start, "end": end, "step_seconds": SAMPLE_SECONDS,
            "points": points, "target_c": _temperature(room.get(mode+"_target_c")),
            "mode": mode, "target_basis": "current_configuration",
            "room_coverage": sum(p[1] is not None for p in points)/len(points),
            "outdoor_coverage": sum(p[2] is not None for p in points)/len(points),
            "current_configuration": matches and valid_timestamp(since)}
