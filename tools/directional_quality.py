"""Directional screening is separate from strict whole-house quality gates.

A constant value for 24 h (``flat_with_changing_peers``) is normal behaviour
for a well-behaved room/sensor (verified by Mirel in his sensor history):
it is reported as information and must never block the numeric calculation
or the whole-house adjustment. Only genuinely suspect evidence excludes a
room, and only that room (graceful degradation), never the rest of the house.

The user may override per room, because he can feel the real temperature:
``user_overrides`` maps room_id -> "confirmed_ok" (sensor is fine, use it)
or "excluded" (leave this room out of the calculation). Overrides are plain
data so the panel only has to persist and pass them through.
"""
from .sensor_quality import quality_flags
from .weather_history import valid, DAY, SLOT

FLAT_FLAG = "flat_with_changing_peers"
OVERRIDE_CONFIRMED_OK = "confirmed_ok"
OVERRIDE_EXCLUDED = "excluded"


def _override(user_overrides, rid):
    value = (user_overrides or {}).get(rid)
    if isinstance(value, dict):
        value = value.get("decision") or value.get("status")
    return value if value in (OVERRIDE_CONFIRMED_OK, OVERRIDE_EXCLUDED) else None


def directional_quality(series, rooms, start, end, *, complete_window,
                        user_overrides=None):
    flags = quality_flags(series, [r["id"] for r in rooms], start, end)
    if complete_window:
        for day in (start, start + DAY):
            keys = [str(k) for k in range(day, day + DAY, SLOT)
                  if valid(series.get("__outdoor__", {}).get(str(k)))]
            # Do not relabel an exterior data gap or whole-house outage as
            # independent room failures; common coverage is still checked.
            if len(keys) < .9 * (DAY // SLOT):
                continue
            for r in rooms:
                rid = r["id"]
                if sum(valid(series.get(rid, {}).get(k)) for k in keys) < .9 * (DAY // SLOT):
                    q = flags.setdefault(rid, {"flags": [], "spike_count": 0, "first_spike_at": None})
                    if "insufficient_room_coverage" not in q["flags"]:
                        q["flags"].append("insufficient_room_coverage")
    result = {}
    for rid, q in flags.items():
        override = _override(user_overrides, rid)
        flat_only = set(q["flags"]) == {FLAT_FLAG}
        if override == OVERRIDE_CONFIRMED_OK:
            status, blocking = "user_confirmed", False
        elif override == OVERRIDE_EXCLUDED:
            status, blocking = "excluded", True
        elif flat_only:
            # Constant 24 h value: normal, informative only, never blocking.
            status, blocking = "warning", False
        else:
            status, blocking = "excluded", True
        result[rid] = {**q, "directional_status": status, "blocking": blocking,
                       "flat_only": flat_only, "user_override": override}
    # An excluded room with otherwise clean data still leaves the calculation.
    for r in rooms:
        rid = r["id"]
        if rid not in result and _override(user_overrides, rid) == OVERRIDE_EXCLUDED:
            result[rid] = {"flags": [], "spike_count": 0, "first_spike_at": None,
                           "directional_status": "excluded", "blocking": True,
                           "flat_only": False, "user_override": OVERRIDE_EXCLUDED}
    return result


def blocking_rooms(quality):
    """Rooms whose quality evidence actually blocks their own direction."""
    return {rid for rid, q in (quality or {}).items()
            if q.get("blocking", q.get("directional_status") == "excluded")}


def append_excluded_rooms(row, excluded, circuits):
    for rid in sorted(excluded):
        row["rooms"][rid] = {"direction": "observe", "sensor_quality_status": "excluded",
            "mean_error_c": None, "relative_error_c": None,
            "confidence": None, "confidence_level": None,
            "circuits": [dict(id=c["id"], position=c["position"], manifold_id=c["manifold_id"])
                        for c in circuits if c.get("room_id") == rid]}
