"""Bounded manual trial candidates from reviewed observations, not valve control.

The total-flow scenario assumes all other loops remain unchanged; this is not
a hydraulic model or a guarantee of minimum equipment flow.
"""
from datetime import datetime
from math import floor
from .weather_history import valid, SLOT
from .hybrid_evidence import isolation_samples, current_source, window_source

MAX_AGE = 900
STEP_RESOLUTION = .05
EPS = 1e-9


def trial_candidate(topology, advice, reviews, epoch, journal, telemetry, now,
                    zone_id, room_id, *, source_min, source_max, loop_min, loop_max,
                    confirmed=False, series=None, modes=None, selected_source_id=None):
    def blocked(reason):
        return {"status": reason, "advisory_only": True}
    if confirmed is not True:
        return blocked("review_required")
    if not all(valid(x) for x in (epoch, now, source_min, source_max, loop_min, loop_max)):
        return blocked("limits_required")
    if not (0 < source_min < source_max and 0 < loop_min < loop_max):
        return blocked("invalid_limits")
    # Only a direct single-manifold network, including proven alternate sources.
    sources = topology.get("sources", [])
    manifolds = topology.get("manifolds", [])
    zones = topology.get("zones", [])
    if (not sources or len(manifolds) != 1 or len(zones) != 1
            or zones[0]["id"] != zone_id or manifolds[0]["zone_id"] != zone_id
            or any(s.get("zone_ids") != [zone_id] or s.get("source_type") in
                   ("hybrid", "unintegrated", "other", None) for s in sources)):
        return blocked("unsupported_boundary")
    hybrid = len(sources) > 1
    if hybrid:
        if selected_source_id is None:
            return blocked("unsupported_boundary")
        active = current_source(topology, isolation_samples(topology, modes or {}, telemetry, now))
        if active is None or active != selected_source_id:
            return blocked("source_isolation_required")
        end = int(now)//SLOT*SLOT
        if window_source(topology, series or {}, end-2*86400, end) != active:
            return blocked("source_history_required")
        source = next(s for s in sources if s["id"] == active)
    else:
        source = sources[0]
        if selected_source_id is not None and selected_source_id != source["id"]:
            return blocked("unsupported_boundary")
    manifold = manifolds[0]
    row = advice.get(zone_id, {})
    room = row.get("rooms", {}).get(room_id, {})
    direction = room.get("direction")
    effect = row.get("adjustment_effect", {})
    # A flat 24 h value is normal/non-blocking; only blocking quality
    # evidence (or a quality-limited row) stops a manual trial.
    blocking_quality = any(
        q.get("blocking", q.get("directional_status") == "excluded")
        for q in (row.get("sensor_quality") or {}).values())
    if (row.get("status") != "review_conditions" or row.get("common_direction")
            or row.get("quality_limited") or blocking_quality
            or row.get("advice_basis") in ("adaptive_relative", "night_relative")
            or room.get("shared_room_ids") or effect.get("evaluation_basis")=="shared_reference_response"
            or direction not in ("increase", "decrease") or len(room.get("circuits", [])) != 1
            or effect.get("status") != "observed_effect"
            or effect.get("saved_review", {}).get("decision") != "keep"
            or effect.get("outcome") != "improved"
            or (hybrid and effect.get("source_id") != source["id"])):
        return blocked("advice_not_ready")
    if direction=="increase" and room["circuits"][0].get("fully_open"):
        return blocked("valve_fully_open")
    cid = room["circuits"][0]["id"]
    ids = {c["id"] for c in topology.get("circuits", []) if c["manifold_id"] == manifold["id"]}
    if cid not in ids:
        return blocked("configuration_changed")
    records = [r for r in journal if r.get("manifold_id") == manifold["id"]]
    if not records:
        return blocked("fresh_readings_required")
    try:
        latest = records[-1]
        timestamp = datetime.fromisoformat(latest["timestamp"])
        stamp = timestamp.timestamp() if timestamp.utcoffset() is not None else None
    except (ValueError, TypeError, KeyError, OverflowError):
        return blocked("fresh_readings_required")
    flows = latest.get("flows_lmin", {})
    total = latest.get("manifold_total_lmin")
    if (not valid(stamp) or not 0 <= now-stamp <= MAX_AGE or stamp < epoch
            or latest.get("phase") != "observation"
            or set(flows) != ids or not all(valid(v) and v >= 0 for v in flows.values())
            or not valid(total) or total <= 0 or abs(sum(flows.values())-total) > 1e-6):
        return blocked("fresh_readings_required")
    samples = [s for s in telemetry if s.get("group") == "sources"
               and s.get("owner_id") == source["id"] and s.get("role") == "flow"]
    if len(samples) != 1:
        return blocked("source_flow_required")
    s = samples[0]
    if (s.get("status") != "reported" or s.get("unit") != "m³/h"
            or not valid(s.get("value")) or not valid(s.get("timestamp"))
            or not 0 <= now-s["timestamp"] <= MAX_AGE
            or abs(s["timestamp"]-stamp) > 300 or s["value"] <= 0):
        return blocked("source_flow_required")
    source_flow = s["value"]*1000/60
    if abs(source_flow-total) > .1*source_flow:
        return blocked("flow_boundary_mismatch")
    current = flows[cid]
    # User-supplied limits refer to manufacturer/source and circuit constraints.
    reserve = max(.5, source_min*.1)
    # Account for disagreement between the two observed totals; neither is a prediction.
    low_flow, high_flow = min(source_flow, total), max(source_flow, total)
    if not (source_min+reserve <= low_flow <= high_flow <= source_max-reserve
            and loop_min <= current <= loop_max):
        return blocked("outside_limits")
    outdoor = row.get("outdoor_means_c", [])
    error = room.get("relative_error_c")
    if not outdoor or not valid(outdoor[-1]) or not valid(error):
        return blocked("advice_not_ready")
    comparable = []
    seen = set()
    windows = []
    for review in reviews:
        e = review.get("effect", {})
        if (review.get("epoch") != epoch or review.get("circuit_id") != cid
                or review.get("manual_review") is not True or e.get("flow_direction") != direction
                or e.get("evaluation_basis")!="relative_to_other_rooms"
                or not valid(e.get("outdoor_after_c")) or abs(e["outdoor_after_c"]-outdoor[-1]) > 1.5):
            continue
        if hybrid and e.get("source_id") != source["id"]:
            continue
        f = e.get("flow", {})
        n = e.get("normalized_changes", {})
        before_values = [v.get("before_lmin") for v in n.values()]
        if set(n) != ids or not all(valid(v) and v >= 0 for v in before_values):
            continue
        prior_total = sum(before_values)
        if (not valid(f.get("before_lmin")) or abs(f["before_lmin"]-current) > .2*current
                or abs(prior_total-total) > .1*total):
            continue
        if review.get("decision") != "keep" or e.get("outcome") != "improved":
            return blocked("conflicting_history")
        delta, response = f.get("difference_lmin"), e.get("relative_response_c")
        if (not valid(delta) or not valid(response) or abs(delta) < .05-EPS
                or response*delta <= 0 or (delta > 0) != (direction == "increase")):
            return blocked("conflicting_history")
        sid = e.get("snapshot_id")
        start, stop = e.get("before_start"), e.get("after_end")
        if (not isinstance(sid, str) or not sid or sid in seen
                or not valid(start) or not valid(stop) or not epoch <= start < stop <= now
                or any(start < b and a < stop for a, b in windows)):
            return blocked("nonindependent_history")
        seen.add(sid)
        windows.append((start, stop))
        comparable.append((abs(delta), abs(response/delta)))
    if len(comparable) < 2:
        return blocked("learning_required")
    # Do not extrapolate beyond the smallest successful observed step.
    # Half the remaining relative error outside 0.3 C, using largest observed
    # response/flow, is a conservative heuristic, not a causal prediction.
    sign = 1 if direction == "increase" else -1
    if sign*error >= -.3:
        return blocked("advice_not_ready")
    room_headroom = loop_max-current if sign > 0 else current-loop_min
    source_headroom = source_max-reserve-high_flow if sign > 0 else low_flow-source_min-reserve
    cap = min(min(x[0] for x in comparable), .2, .1*current,
              (abs(error)-.3)/2/max(x[1] for x in comparable),
              room_headroom, source_headroom)
    step = floor((cap+EPS)/STEP_RESOLUTION)*STEP_RESOLUTION
    if step < STEP_RESOLUTION-EPS:
        return blocked("step_too_small")
    change = round(sign*step, 2)
    return {"status": "manual_trial", "advisory_only": True, "automatic_control": False,
            "circuit_id": cid, "snapshot_id": latest["id"], "comparable_count": len(comparable),
            "source_id": source["id"], "alternate_source_evidence": hybrid,
            "current_lmin": current, "change_lmin": change,
            "trial_lmin": round(current+change, 3),
            "source_flow_lmin": source_flow,
            "source_scenario_lmin": source_flow+change,
            "source_min_lmin": source_min, "source_max_lmin": source_max,
            "source_reserve_lmin": reserve,
            "confidence": round(min(0.9, 0.5 + 0.1 * len(comparable)), 3),
            "requires_remeasurement": True, "source_scenario_not_prediction": True}
