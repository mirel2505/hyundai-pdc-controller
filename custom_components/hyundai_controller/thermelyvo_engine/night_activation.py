"""Night evidence is the sole source of new loop directions; no control writes."""
from copy import deepcopy


def build_actionability(row, night, cycle):
    """Always-actionable summary for the UI, whatever the verdict state.

    Codes, not prose: the panel translates them. Says what is missing, since
    when data is collecting, when a decision is earliest possible, and what
    the user can do right now.
    """
    rooms = row.get("rooms", {})
    actions = []
    for rid, room in rooms.items():
        direction = room.get("direction")
        candidate = room.get("review_candidate", {}).get("direction")
        for circuit in room.get("circuits", []):
            cdir = circuit.get("feasible_direction") or circuit.get("direction") or direction
            if cdir in ("increase", "decrease", "hold"):
                actions.append({"room_id": rid, "circuit_id": circuit.get("id"),
                                "direction": cdir,
                                "reason": circuit.get("reason") or room.get("reason"),
                                "gradual": bool(circuit.get("gradual") or room.get("gradual")),
                                "confidence": circuit.get("confidence", room.get("confidence")),
                                "comparable_nights": room.get("comparable_nights")})
        if direction == "observe" and candidate in ("increase", "decrease"):
            actions.append({"room_id": rid, "circuit_id": None,
                            "direction": candidate, "candidate": True,
                            "reason": room.get("review_candidate", {}).get("reason"),
                            "confidence": room.get("confidence"),
                            "comparable_nights": room.get("comparable_nights")})
    missing = []
    status = row.get("status")
    if status == "settling":
        missing.append("minimum_48h_collection")
    elif status == "initial_flow_reference_required":
        missing.append("initial_flow_reference")
    elif status in ("configure_operation", "configure_rooms", "configure_outdoor",
                    "collection_blocked", "shared_reference_incompatible"):
        missing.append(status)
    elif status == "insufficient_data":
        if night.get("reason"):
            missing.append(night["reason"])
        if night.get("comparable_nights_needed"):
            missing.append("comparable_nights")
        if not missing:
            missing.append("night_evidence")
    if row.get("current_sensor_missing"):
        missing.append("current_sensor_missing")
    comparable = [r["comparable_nights"] for r in rooms.values()
                  if isinstance(r.get("comparable_nights"), int)]
    # A candidate direction (prior adjustment effect not yet reviewed)
    # is still the actionable recommendation beside the meter: a small
    # gradual step, with the unreviewed effect named, never silence.
    can_act = any(a["direction"] in ("increase", "decrease") for a in actions)
    do_now = []
    if can_act:
        do_now = ["adjust_circuits_gradually", "record_new_flows_after_adjustment"]
        if any(a.get("candidate") for a in actions):
            do_now.append("review_prior_effect")
    elif status == "settling":
        do_now = ["wait_until_earliest_review"]
    elif status == "initial_flow_reference_required":
        do_now = ["record_initial_flows"]
    elif status == "review_conditions" and actions and all(
            a["direction"] == "hold" for a in actions):
        do_now = ["no_change_needed"]
    elif status == "insufficient_data" and night.get("reason") == "operating_evidence_missing":
        # Temperatures are collected; the missing piece is specifically
        # the operating-mode/flow evidence, not generic coverage.
        do_now = ["check_operating_mode_and_flow_sensors", "keep_collecting"]
    elif status == "insufficient_data":
        do_now = ["keep_collecting", "check_sensor_coverage"]
    observe_rooms = [{"room_id": rid, "reason": room.get("observe_reason")}
                     for rid, room in rooms.items()
                     if room.get("direction") == "observe"
                     and not room.get("review_candidate")]
    if observe_rooms and status == "review_conditions" and not can_act:
        do_now = do_now or ["keep_collecting"]
    if row.get("single_change_warning"):
        do_now.append("wait_48h_between_changes")
    return {"status": "ready" if can_act else status,
            "can_act_now": can_act,
            "missing": missing,
            "collecting_since": cycle.get("collecting_since") or cycle.get("evidence_start")
                                or row.get("collection_started_at") or cycle.get("anchor_at"),
            "last_adjustment_at": row.get("last_adjustment_at"),
            "earliest_review_at": row.get("earliest_review_at") or cycle.get("earliest_review_at"),
            "next_update_at": cycle.get("next_review_at"),
            "continuous_monitoring": True, "expires": False,
            "comparable_nights": min(comparable) if comparable else night.get("comparable_nights"),
            "valid_nights": night.get("valid_nights"),
            "comparable_nights_needed": night.get("comparable_nights_needed"),
            "evidence_basis": night.get("evidence_basis"),
            "flow_validated_nights": night.get("flow_validated_nights"),
            "nights_by_reason": night.get("nights_by_reason"),
            "retention": cycle.get("retention"),
            "recommended_actions": actions,
            "observe_rooms": observe_rooms,
            "what_user_can_do_now": do_now}

BLOCKED = {"configure_operation", "configure_rooms", "configure_outdoor",
           "collection_blocked", "shared_reference_incompatible",
           "initial_flow_reference_required", "adjustment_in_progress"}
UNSAFE_EFFECTS = {"invalid_journal", "unconfirmed_flow_change", "unfinished_adjustment",
                  "missing_reference", "incomplete_flows", "incompatible_flows", "unavailable"}


def apply_directions(row, physical, quality, effect, *, current_missing=(), sensor_changes=()):
    """Replace day-based directions, retaining a diagnostic legacy comparison.

    Physical is the zone's room inventory, mapped to independent references.
    Quality is evaluated over the new evidence window, not the old 48 h slice.
    """
    old_status = row.get("status")
    row["legacy_advice"] = {"status": old_status, "rooms": {
        rid: {"direction": r.get("direction"), "candidate": r.get("review_candidate", {}).get("direction")}
        for rid, r in row.get("rooms", {}).items()}}
    old_gate = row.get("curve_gate")
    cycle = row.get("night_cycle", {})
    night = row.get("night_review", {})
    night["shadow"] = False
    if night:
        row["night_review"] = night
    row["advice_basis"] = "night_relative"
    row["rooms"] = {}
    for key in ("relative_observations", "adaptive_review", "directional_reassessment", "sensor_quality",
                "quality_limited", "balance_reference", "collection_progress", "primary_review",
                "weather_diagnostics", "observation_gaps"):
        row.pop(key, None)
    if quality:
        row["sensor_quality"] = quality
        # A flat 24 h value is normal and non-blocking; only genuinely
        # suspect rooms limit quality, and only for themselves.
        row["quality_limited"] = any(
            q.get("blocking", q.get("directional_status") == "excluded")
            for q in quality.values())
    if effect:
        row["adjustment_effect"] = effect
    status = cycle.get("status")
    row["remaining_hours"] = 0
    if "anchor_at" in cycle:
        row["last_adjustment_at"] = cycle["anchor_at"]
        row["elapsed_hours"] = cycle.get("elapsed_hours", 0)
        row["earliest_review_at"] = cycle.get("earliest_review_at")
        row["remaining_hours"] = max(0, (cycle.get("earliest_review_at") or 0) -
                                      (cycle["anchor_at"] + 3600 * cycle.get("elapsed_hours", 0))) / 3600
    if "window_start" in cycle:
        for key in ("window_start", "window_end", "hours"):
            row[key] = cycle[key]
    valid_nights = [n for n in night.get("nights", []) if n.get("status") == "valid"]
    row["outdoor_means_c"] = [n["outdoor_c"] for n in valid_nights]
    row["coverage"] = min((n["coverage"] for n in valid_nights), default=0)
    # Graceful degradation: a currently-missing or quality-excluded room
    # loses only its own direction; the rest of the house keeps its verdict
    # from complete nights. Outdoor missing right now is a staleness
    # warning, not a cancellation of past-night evidence.
    if isinstance(current_missing, (set, list, tuple)):
        missing_ids = set(current_missing)
    else:
        missing_ids = {"__all__"} if current_missing else set()
    if missing_ids:
        row["current_sensor_missing"] = sorted(missing_ids)
        row.setdefault("warnings", []).append(
            {"type": "current_sensor_missing", "room_ids": sorted(missing_ids)})
    blocking_quality = {rid for rid, q in quality.items()
                        if q.get("blocking", q.get("directional_status") == "excluded")}
    if old_status in BLOCKED:
        row["status"] = old_status
    elif status == "collecting":
        row["status"] = "settling"
    elif status == "initial_reference_required":
        row["status"] = "initial_flow_reference_required"
    elif status not in ("active", "final", "expired") or night.get("status") != "observed":
        # "expired"/"final" only appear in legacy saved cycles; the cycle
        # itself no longer expires, so they never block a valid verdict.
        row["status"] = "insufficient_data"
    else:
        row["status"] = "review_conditions"
    for rid, item in physical.items():
        rep = item["reference"]
        evidence = deepcopy(night.get("rooms", {}).get(rep, {}))
        room_blocked = (rep in blocking_quality or rid in blocking_quality
                        or rep in missing_ids or rid in missing_ids
                        or "__all__" in missing_ids)
        if night.get("status") != "observed" or row["status"] != "review_conditions" or room_blocked:
            evidence.update(status="insufficient_data", direction="observe")
        q = quality.get(rep, {})
        r = row["rooms"][rid] = {"name": item["name"], "circuits": deepcopy(item["circuits"]),
                                 "direction": "observe", "night_evidence": evidence,
                                 "mean_error_c": None, "relative_error_c": evidence.get("night_relative_c"),
                                 "comparable_nights": evidence.get("comparable_nights"),
                                 "confidence": evidence.get("confidence"),
                                 "confidence_level": evidence.get("confidence_level")}
        if room_blocked:
            r["confidence"] = None
            r["confidence_level"] = None
            r["blocked_reason"] = ("sensor_quality_excluded" if rep in blocking_quality
                                   or rid in blocking_quality else "current_sensor_missing")
        # A swapped sensor keeps the cycle and the verdict; only this
        # room's confidence drops until new nights confirm the instrument.
        change = next((c for c in sensor_changes
                       if c.get("room_id") in (rep, rid)), None)
        if change is not None:
            r["sensor_changed_at"] = change.get("observed_at")
            r["sensor_change_note"] = "sensor_swapped_confidence_reduced"
            if isinstance(r.get("confidence"), (int, float)):
                r["confidence"] = round(r["confidence"] * 0.7, 3)
                from .night_balance import _confidence_level
                r["confidence_level"] = _confidence_level(r["confidence"])
        if item.get("shared_room_ids"):
            r["shared_room_ids"] = item["shared_room_ids"]
            r["hydraulic_status"] = "shared_reference_direction"
        if q:
            r["sensor_quality_status"] = q["directional_status"]
            if q.get("flat_only") and not q.get("blocking"):
                # Constant 24 h value: normal, informative only.
                r["sensor_quality_note"] = "flat_value_normal"
        if evidence.get("status") != "observed" or room_blocked or not effect:
            continue
        direction = evidence.get("direction")
        effect_status = effect.get("status")
        if not effect_status or effect_status in UNSAFE_EFFECTS:
            r["effect_guard"] = True
            continue
        if direction == "hold":
            r["direction"] = "hold"
            continue
        if direction not in ("increase", "decrease"):
            continue
        affected = effect.get("measurement_room_id", effect.get("room_id")) in (rep, rid)
        if affected and (effect.get("outcome") in ("worsened", "overshot") or
                         effect.get("saved_review", {}).get("decision") in ("consider_revert", "uncertain")):
            r["effect_guard"] = True
            continue
        if effect_status == "no_adjustment":
            r["direction"] = direction
        else:
            r["review_candidate"] = {"direction": direction, "basis": "night_relative",
                                     "prior_effect_unresolved": True,
                                     "confidence": evidence.get("confidence"),
                                     "comparable_nights": evidence.get("comparable_nights", 0)}
    for r in row["rooms"].values():
        if r.get("direction") != "observe" or r.get("review_candidate"):
            continue
        # Never a vague "continue analysis": name exactly why this room
        # has no direction yet, so the panel can say what is missing and
        # when it can become actionable.
        if r.get("blocked_reason"):
            r["observe_reason"] = r["blocked_reason"]
        elif r.get("effect_guard"):
            r["observe_reason"] = "prior_effect_review"
        elif r.get("night_evidence", {}).get("status") == "observed":
            r["observe_reason"] = "nights_disagree_around_tolerance"
        else:
            r["observe_reason"] = "insufficient_night_evidence"
    # Never infer source-level balance from daytime evidence alone. The older
    # stricter curve gate still applies, even when all nighttime references agree.
    balanced = bool(row["rooms"]) and all(r["direction"] == "hold" for r in row["rooms"].values())
    if not balanced or blocking_quality or effect.get("group_pending") or effect.get("status") != "no_adjustment":
        for key in ("balance_hours", "supply_candidate", "supply_pending_adjustment",
                    "common_direction", "common_supply_direction"):
            row.pop(key, None)
        row["curve_gate"] = "balance_required" if row["status"] == "review_conditions" else "balance_data_required"
    else:
        row["curve_gate"] = old_gate
    if cycle.get("single_change_warning"):
        row["single_change_warning"] = True
        row.setdefault("warnings", []).append({
            "type": "single_change_too_soon",
            "hours_since_previous_anchor": cycle.get("hours_since_previous_anchor"),
            "recommended_wait_hours": 48})
    row["actionability"] = build_actionability(row, night, cycle)


def activate(topology, series, now, journal, since, reviews, advice, *, tz,
             valve_positions=None, start_hour=18, end_hour=8, current_missing=(), cache=None,
             room_quality_overrides=None, sensor_changes=()):
    from .night_review_runtime import attach_night_review
    from .curve_gate import group_inputs
    from .shared_thermal_groups import project
    from .directional_quality import directional_quality
    from .night_cache import cached
    from .adjustment_effect import latest_effect
    from .adjustment_memory import enrich_effect, effect_token
    from .valve_limits import apply_valve_limits

    attach_night_review(topology, series, now, journal, since, advice, tz=tz,
                        start_hour=start_hour, end_hour=end_hour, cache=cache)
    _, observations, groups = project(topology, series)
    aliases = {rid: rep for rep, ids in groups.items() for rid in ids}
    mids = {m["id"]: m["zone_id"] for m in topology["manifolds"]}
    names = {r["id"]: r["name"] for r in topology["rooms"]}
    for zid, row in advice.items():
        physical = {}
        for c in topology["circuits"]:
            rid = c.get("room_id")
            if rid not in names or mids.get(c["manifold_id"]) != zid:
                continue
            rep = aliases.get(rid, rid)
            item = physical.setdefault(rid, {"name": names[rid], "reference": rep,
                                             "shared_room_ids": groups.get(rep), "circuits": []})
            item["circuits"].append({k: c[k] for k in ("id", "position", "manifold_id")})
        cycle = row.get("night_cycle", {})
        quality = {}
        effect = {}
        missing = set()
        if cycle.get("status") in ("active", "final", "expired"):
            rooms, _ = group_inputs(topology, zid, journal)
            if rooms:
                key = (since, cycle["window_start"], cycle["window_end"],
                       tuple(tuple(sorted(r.items())) for r in rooms),
                       str(sorted((room_quality_overrides or {}).items(),
                                  key=lambda item: item[0])))
                quality = cached(cache, ("quality", zid), key, lambda: directional_quality(
                    observations, rooms, cycle["window_start"], cycle["window_end"],
                    complete_window=False, user_overrides=room_quality_overrides))
                refs = {r["id"] for r in rooms}
                # Per-room degradation only; outdoor missing now does not
                # cancel verdicts from complete nights.
                missing = {aliases.get(r, r) for r in current_missing
                           if r != "__outdoor__" and aliases.get(r, r) in refs}
                effect = enrich_effect(latest_effect(
                    topology, series, now, journal, since, zid,
                    {r: {} for r in physical},
                    room_quality_overrides=room_quality_overrides), reviews, since)
                if effect.get("status") == "observed_effect" and "saved_review" not in effect:
                    effect = {**effect, "review_token": effect_token(effect)}
        apply_directions(row, physical, quality, effect, current_missing=missing,
                         sensor_changes=sensor_changes)
    apply_valve_limits(topology, advice, valve_positions or {})
    for row in advice.values():
        if "actionability" in row:
            row["actionability"] = build_actionability(
                row, row.get("night_review", {}), row.get("night_cycle", {}))
    return advice
