"""Conservative learning from the latest isolated manual heating adjustment.

Derived from committed journal and retained history; not a causal model.
No writes, no automatic valve action, no invented flow increments.
"""
from datetime import datetime
from statistics import mean

from .curve_gate import coupled_zones
from .shared_thermal_groups import project, shared_members, unresolved_conflicts
from .flow_observations import intervention_events
from .journal import compare_snapshots
from .hybrid_evidence import window_source
from .weather_history import DAY, SLOT, valid
from .sensor_quality import quality_flags

SETTLE = 2 * DAY
MIN_COVERAGE = .9
MAX_MEAN_WEATHER_DELTA = 1.5
MAX_BLOCK_WEATHER_DELTA = 2.0
MIN_EFFECT_C = .2
EPS = 1e-9


def _stamp(row):
    try:
        stamp = datetime.fromisoformat(row["timestamp"])
        return stamp.timestamp() if stamp.utcoffset() is not None else None
    except (KeyError, ValueError, TypeError, OverflowError):
        return None


def _window(series, ids, start):
    """Matched indoor/outdoor samples with coverage in each six-hour block."""
    outdoor = series.get("__outdoor__", {})
    blocks, all_keys = [], []
    for offset in range(0, DAY, DAY // 4):
        keys = [str(s) for s in range(start + offset, start + offset + DAY // 4, SLOT)
                if valid(outdoor.get(str(s))) and all(
                    valid(series.get(rid, {}).get(str(s))) for rid in ids)]
        if len(keys) < MIN_COVERAGE * (DAY // 4 // SLOT):
            return None
        blocks.append(mean(outdoor[k] for k in keys))
        all_keys.extend(keys)
    return {"outdoor_c": mean(outdoor[k] for k in all_keys), "blocks": blocks,
            "rooms": {rid: mean(series[rid][k] for k in all_keys) for rid in ids},
            "coverage": len(all_keys) / (DAY // SLOT)}


def _blocking_quality(series, targets, start, end, overrides):
    """Quality flags that really block: flat 24 h values are normal and a
    user-confirmed sensor is trusted; only other flags block."""
    flags = quality_flags(series, targets, start, end)
    blocking = {}
    for rid, q in flags.items():
        override = (overrides or {}).get(rid)
        if isinstance(override, dict):
            override = override.get("decision") or override.get("status")
        if override == "confirmed_ok":
            continue
        if set(q.get("flags", [])) == {"flat_with_changing_peers"}:
            continue
        blocking[rid] = q
    return blocking


def _journal_fields(info, adjusted_ids, before_id=None):
    """Before/after journal data for the measured 48-72 h effect (B15)."""
    return {"before_snapshot_id": before_id or info.get("before_snapshot_id"),
            "after_snapshot_id": info.get("snapshot_id"),
            "adjusted_circuit_ids": list(adjusted_ids or []),
            "settle_hours": SETTLE // 3600,
            "measurement_window_hours": 24,
            "evaluation_due_at": info.get("after_end"),
            "before_window": [info.get("before_start"), info.get("before_end")],
            "after_window": [info.get("after_start"), info.get("after_end")]}


def _multiple_effect(topology, series, now, journal, since, zone_id, rooms,
                     after, at, context, adjusted, overrides):
    """Journal before/after for a multi-circuit adjustment (the usual case
    when warm circuits are closed for a saturated one). Status stays
    "multiple_or_unknown_circuits" for existing consumers; the measured
    per-circuit effect after 48 h settle + 24 h measurement is attached."""
    def result(status, **extra):
        return {"status": status, "review_required": True, "advisory_only": True, **extra}
    refs = [row for row in journal
            if row.get("id") == after.get("previous_id") and row.get("id")]
    if len(refs) != 1 or not adjusted:
        return result("multiple_or_unknown_circuits", **context,
                      journal=_journal_fields(context, adjusted))
    before = refs[0]
    bt = _stamp(before)
    if bt is None:
        return result("multiple_or_unknown_circuits", **context,
                      journal=_journal_fields(context, adjusted, before.get("id")))
    pre_end = int(bt) // SLOT * SLOT
    post_start = (int(at) // SLOT + 1) * SLOT + SETTLE
    info = {**context, "before_start": pre_end - DAY, "before_end": pre_end,
            "after_start": post_start, "after_end": post_start + DAY,
            "adjusted_circuit_ids": list(adjusted)}
    info["journal"] = _journal_fields(info, adjusted, before.get("id"))
    if now < post_start + DAY or pre_end - DAY < since:
        return result("multiple_or_unknown_circuits", **info,
                      effect_state="awaiting_measurement"
                      if now < post_start + DAY else "insufficient_history")
    circuits = {c["id"]: c for c in topology["circuits"]
                if c["manifold_id"] == after["manifold_id"]}
    targets = {r["id"]: r.get("heating_target_c") for r in topology["rooms"]}
    room_ids = {c.get("room_id") for c in circuits.values()}
    targets = {i: targets[i] for i in room_ids if i in targets and valid(targets[i])}
    if len(targets) < 2:
        return result("multiple_or_unknown_circuits", **info,
                      effect_state="insufficient_history")
    if (_blocking_quality(series, targets, pre_end - DAY, pre_end, overrides)
            or _blocking_quality(series, targets, post_start, post_start + DAY, overrides)):
        return result("multiple_or_unknown_circuits", **info,
                      effect_state="sensor_quality_review")
    pre = _window(series, targets, pre_end - DAY)
    post = _window(series, targets, post_start)
    if not pre or not post:
        return result("multiple_or_unknown_circuits", **info,
                      effect_state="insufficient_history")
    measured = {}
    for cid in adjusted:
        rid = circuits.get(cid, {}).get("room_id")
        if rid not in targets:
            continue
        def residual(window, rid=rid):
            others = [window["rooms"][i] - targets[i] for i in targets if i != rid]
            return (window["rooms"][rid] - targets[rid]
                    - (mean(others) if others else 0))
        r0, r1 = residual(pre), residual(post)
        measured[cid] = {"room_id": rid, "before_relative_error_c": r0,
                         "after_relative_error_c": r1,
                         "measured_effect_c": r1 - r0,
                         "flow_before_lmin": before.get("flows_lmin", {}).get(cid),
                         "flow_after_lmin": after.get("flows_lmin", {}).get(cid)}
    journal = {**info["journal"], "measured_effects": measured,
               "measured_at": post_start + DAY,
               "outdoor_before_c": pre["outdoor_c"],
               "outdoor_after_c": post["outdoor_c"]}
    return result("multiple_or_unknown_circuits", **{**info, "journal": journal},
                  effect_state="measured", measured_effects=measured,
                  measured_at=post_start + DAY)


def latest_effect(topology, series, now, journal, since, zone_id, rooms,
                  room_quality_overrides=None):
    """Compare an isolated one-circuit change, with strictly bounded evidence."""
    def result(status, **extra):
        return {"status": status, "review_required": True, "advisory_only": True, **extra}

    if not valid(now) or not valid(since) or not rooms:
        return result("unavailable")
    topology,series,groups=project(topology,series)
    zones = coupled_zones(topology, zone_id)
    mids = {m["id"]: m["zone_id"] for m in topology["manifolds"]}
    relevant = [(row, _stamp(row)) for row in journal
                if mids.get(row.get("manifold_id")) in zones]
    if any(stamp is None or stamp > now for _, stamp in relevant):
        return result("invalid_journal")
    # A first complete initial baseline is a settling reference, not an
    # unfinished physical adjustment. Keep later 'before' records guarded.
    first_by_manifold={}
    for record,stamp in sorted(relevant,key=lambda pair:pair[1]):
        first_by_manifold.setdefault(record["manifold_id"],record)
    baseline_ids=set()
    for mid,record in first_by_manifold.items():
        ids={c["id"] for c in topology["circuits"] if c["manifold_id"]==mid}
        flows=record.get("flows_lmin",{})
        if (record.get("phase")=="before" and record.get("previous_id") is None
                and ids and set(flows)==ids and all(valid(v) and v>=0 for v in flows.values())):
            baseline_ids.add(id(record))
    events = sorted(((row,_stamp(row)) for row in intervention_events([r for r,_ in relevant])
                     if id(row) not in baseline_ids),key=lambda pair: pair[1])
    if not events:
        return result("no_adjustment")
    after, at = events[-1]
    pending_until = (int(at)//SLOT+1)*SLOT + SETTLE + DAY
    context = {"snapshot_id": after.get("id"), "pending_until": pending_until,
               "group_pending": now < pending_until}
    if after.get("phase")=="unconfirmed_flow_change":
        return result("unconfirmed_flow_change", **context)
    if after.get("phase") not in ("after", "adjustment"):
        return result("unfinished_adjustment", **context)
    if mids.get(after["manifold_id"]) != zone_id:
        return result("other_zone_adjustment", **context)
    adjusted = after.get("adjusted_circuit_ids", [])
    if len(adjusted) != 1:
        return _multiple_effect(topology, series, now, journal, since, zone_id,
                                rooms, after, at, context, adjusted,
                                room_quality_overrides)
    cid = adjusted[0]
    circuits = [c for c in topology["circuits"] if c["manifold_id"] == after["manifold_id"]]
    circuit = next((c for c in circuits if c["id"] == cid), None)
    if not circuit:
        return result("configuration_changed", **context)
    rid = circuit.get("room_id")
    context.update(room_id=rid, circuit_id=cid)
    reference_id=next((rep for rep,members in groups.items() if rid in members),rid)
    if reference_id in groups:
        context.update(shared_room_ids=groups[reference_id],measurement_room_id=reference_id)
    if reference_id not in rooms and rid not in rooms:
        return result("configuration_changed", **context)
    refs = [(row, stamp) for row, stamp in relevant
            if row.get("id") == after.get("previous_id") and row.get("id")]
    if len(refs) != 1:
        return result("missing_reference", **context)
    before, bt = refs[0]
    if (before["manifold_id"] != after["manifold_id"] or not 0 <= at - bt <= 1800
            or before.get("phase") not in ("before", "observation")):
        return result("invalid_reference", **context)
    pre_end = int(bt) // SLOT * SLOT
    pre_start = pre_end - DAY
    post_start = (int(at) // SLOT + 1) * SLOT + SETTLE
    post_end = post_start + DAY
    info = {**context, "snapshot_id": after["id"],
            "before_start": pre_start, "before_end": pre_end,
            "after_start": post_start, "after_end": post_end}
    info["journal"] = _journal_fields(info, adjusted, before.get("id"))
    if pre_start < since:
        return result("configuration_or_history_changed", **info)
    if any(pre_start <= stamp <= post_end and row is not before and row is not after
           for row, stamp in events):
        return result("overlapping_adjustments", **info)
    # Do not accept incomplete manifold readings or an inconsistent denominator.
    ids = {c["id"] for c in circuits}
    for row in (before, after):
        flows = row.get("flows_lmin", {})
        total = row.get("manifold_total_lmin")
        if (set(flows) != ids or not all(valid(v) and v >= 0 for v in flows.values())
                or not valid(total) or total <= 0
                or abs(sum(flows.values()) - total) > 1e-6):
            return result("incomplete_flows", **info)
    normalized = compare_snapshots(before, after, comparable=True)
    if not normalized or cid not in normalized:
        return result("incompatible_flows", **info)
    flow = normalized[cid]
    delta = flow["difference_lmin"]
    if abs(delta) < .05 - EPS:
        return result("small_normalized_change", **info)
    info.update(flow=flow, normalized_changes=normalized,
                flow_direction="increase" if delta > 0 else "decrease")
    if now < post_end:
        return result("awaiting_effect", **info)
    # Include all configured rooms in the coupled source group; otherwise
    # a common supply change could masquerade as a local valve response.
    group_rooms = {c.get("room_id") for c in topology["circuits"]
                   if mids.get(c["manifold_id"]) in zones}
    targets = {r["id"]: r.get("heating_target_c") for r in topology["rooms"]
               if r["id"] in group_rooms}
    if (None in group_rooms or set(targets) != group_rooms
            or len(targets) < 2 or not all(valid(v) for v in targets.values())):
        return result("configuration_changed", **info)
    from .topology import temperature_conflicts
    if set(targets) & unresolved_conflicts(topology,groups):
        return result("configuration_changed", **info)
    aliases=shared_members(groups)-set(groups)
    targets={i:v for i,v in targets.items() if i not in aliases}
    if len(targets)<2 or reference_id not in targets:
        return result("configuration_changed", **info)
    def _decision(value):
        if isinstance(value, dict):
            return value.get("decision") or value.get("status")
        return value
    excluded = {rid for rid, v in (room_quality_overrides or {}).items()
                if _decision(v) == "excluded"}
    if excluded - {reference_id} and len(targets) - len(excluded - {reference_id}) >= 2:
        targets = {i: v for i, v in targets.items()
                   if i not in excluded or i == reference_id}
    if (_blocking_quality(series, targets, pre_start, pre_end, room_quality_overrides)
            or _blocking_quality(series, targets, post_start, post_end, room_quality_overrides)):
        return result("sensor_quality_review", **info)
    pre = _window(series, targets, pre_start)
    post = _window(series, targets, post_start)
    if not pre or not post:
        return result("insufficient_effect_history", **info)
    if len(topology.get("sources", [])) > 1:
        source_id = window_source(topology, series, pre_start, post_end)
        if source_id is None:
            return result("hybrid_source_not_comparable", **info)
        info["source_id"] = source_id
    info.update(outdoor_before_c=pre["outdoor_c"], outdoor_after_c=post["outdoor_c"],
                coverage=min(pre["coverage"], post["coverage"]))
    if (abs(pre["outdoor_c"] - post["outdoor_c"]) > MAX_MEAN_WEATHER_DELTA
            or any(abs(a-b) > MAX_BLOCK_WEATHER_DELTA for a,b in zip(pre["blocks"], post["blocks"]))
            or max(pre["outdoor_c"], post["outdoor_c"]) >= min(targets.values()) - 3):
        return result("effect_weather_not_comparable", **info)
    # Relative response versus the other rooms reduces common-mode bias but
    # does not remove solar gains, supply changes or coupled hydraulic effects.
    def error(window):
        return window["rooms"][reference_id] - targets[reference_id]
    def residual(window):
        return error(window) - mean(window["rooms"][i] - targets[i] for i in targets if i != reference_id)
    e0, e1 = error(pre), error(post)
    r0, r1 = residual(pre), residual(post)
    response = r1-r0
    expected = response if delta > 0 else -response
    improvement = abs(r0)-abs(r1)
    if expected >= MIN_EFFECT_C - EPS and improvement >= MIN_EFFECT_C - EPS and r0*r1 >= 0:
        outcome = "improved"
    elif expected <= -MIN_EFFECT_C + EPS or improvement <= -MIN_EFFECT_C + EPS:
        outcome = "worsened"
    elif r0*r1 < 0:
        outcome = "overshot"
    else:
        outcome = "inconclusive"
    journal = {**info["journal"],
               "flow_before_lmin": flow.get("before_lmin"),
               "flow_after_lmin": flow.get("after_lmin"),
               "flow_difference_lmin": delta,
               "measured_effect_c": response,
               "before_relative_error_c": r0, "after_relative_error_c": r1,
               "outcome": outcome, "measured_at": post_end}
    return result("observed_effect", **{**info, "journal": journal}, outcome=outcome,
                  before_error_c=e0, after_error_c=e1, relative_response_c=response,
                  measured_effect_c=response, measured_at=post_end,
                  before_relative_error_c=r0, after_relative_error_c=r1,
                  evaluation_basis="shared_reference_response" if reference_id in groups else "relative_to_other_rooms")


def apply_effect_guard(row, effect):
    """Never repeat or reverse an unconfirmed ineffective isolated change."""
    row["adjustment_effect"] = effect
    rooms = row.get("rooms", {})
    if effect.get("group_pending") or effect.get("status") == "awaiting_effect":
        for room in rooms.values():
            if room.get("direction") in ("increase", "decrease"):
                room["original_direction"] = room["direction"]
                room["direction"] = "observe"
                room["effect_guard"] = True
        return
    room = rooms.get(effect.get("measurement_room_id",effect.get("room_id")))
    if not room or room.get("direction") not in ("increase", "decrease"):
        return
    status = effect["status"]
    if status == "observed_effect":
        if (effect["outcome"] == "improved" and room["direction"] == effect["flow_direction"]
                and effect.get("saved_review", {}).get("decision") == "keep"):
            return
    elif status == "no_adjustment":
        return
    room["original_direction"] = room["direction"]
    room["direction"] = "observe"
    room["effect_guard"] = True
