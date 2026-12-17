"""Night evidence is the sole source of new loop directions; no control writes."""
from copy import deepcopy

BLOCKED = {"configure_operation", "configure_rooms", "configure_outdoor",
           "collection_blocked", "shared_reference_incompatible",
           "initial_flow_reference_required", "adjustment_in_progress"}
UNSAFE_EFFECTS = {"invalid_journal", "unconfirmed_flow_change", "unfinished_adjustment",
                  "missing_reference", "incomplete_flows", "incompatible_flows", "unavailable"}


def apply_directions(row, physical, quality, effect, *, current_missing=()):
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
        row["quality_limited"] = True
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
    bad_reference = any(q.get("directional_status") == "excluded" for q in quality.values())
    if current_missing or bad_reference:
        night.update(status="insufficient_data", reason="current_sensor_missing" if current_missing else "reference_quality_excluded")
        for evidence in night.get("rooms", {}).values():
            evidence.update(status="insufficient_data", direction="observe")
    if old_status in BLOCKED:
        row["status"] = old_status
    elif status == "expired":
        row["status"] = "night_cycle_expired"
    elif status == "collecting":
        row["status"] = "settling"
    elif status == "initial_reference_required":
        row["status"] = "initial_flow_reference_required"
    elif status not in ("active", "final") or night.get("status") != "observed":
        row["status"] = "insufficient_data"
    else:
        row["status"] = "review_conditions"
    for rid, item in physical.items():
        rep = item["reference"]
        evidence = deepcopy(night.get("rooms", {}).get(rep, {}))
        if night.get("status") != "observed" or row["status"] != "review_conditions":
            evidence.update(status="insufficient_data", direction="observe")
        q = quality.get(rep, {})
        r = row["rooms"][rid] = {"name": item["name"], "circuits": deepcopy(item["circuits"]),
                                 "direction": "observe", "night_evidence": evidence,
                                 "mean_error_c": None, "relative_error_c": evidence.get("night_relative_c")}
        if item.get("shared_room_ids"):
            r["shared_room_ids"] = item["shared_room_ids"]
            r["hydraulic_status"] = "shared_reference_direction"
        if q:
            r["sensor_quality_status"] = q["directional_status"]
        if evidence.get("status") != "observed" or q.get("directional_status") == "excluded" or not effect:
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
        if effect_status == "no_adjustment" and evidence.get("evidence_basis") != "thermal_only" and not q:
            r["direction"] = direction
        else:
            r["review_candidate"] = {"direction": direction, "basis": "night_relative",
                                     "prior_effect_unresolved": True,
                                     "comparable_nights": evidence.get("comparable_nights", 0)}
    # Never infer source-level balance from daytime evidence alone. The older
    # stricter curve gate still applies, even when all nighttime references agree.
    balanced = bool(row["rooms"]) and all(r["direction"] == "hold" for r in row["rooms"].values())
    if not balanced or quality or effect.get("group_pending") or effect.get("status") != "no_adjustment":
        for key in ("balance_hours", "supply_candidate", "supply_pending_adjustment",
                    "common_direction", "common_supply_direction"):
            row.pop(key, None)
        row["curve_gate"] = "balance_required" if row["status"] == "review_conditions" else "balance_data_required"
    else:
        row["curve_gate"] = old_gate


def activate(topology, series, now, journal, since, reviews, advice, *, tz,
             valve_positions=None, start_hour=18, end_hour=8, current_missing=(), cache=None):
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
        missing = False
        if cycle.get("status") in ("active", "final", "expired"):
            rooms, _ = group_inputs(topology, zid, journal)
            if rooms and cycle.get("status") == "expired":
                refs = {r["id"] for r in rooms}
                missing = "__outdoor__" in current_missing or any(aliases.get(r, r) in refs for r in current_missing)
                effect = latest_effect(topology, series, now, journal, since, zid, {r: {} for r in physical})
                row["retained_advice_blocked"] = bool(row.get("status") in BLOCKED or missing or effect.get("status") in UNSAFE_EFFECTS or not effect.get("status") or effect.get("outcome") in ("worsened", "overshot"))
            elif rooms:
                key = (since, cycle["window_start"], cycle["window_end"],
                       tuple(tuple(sorted(r.items())) for r in rooms))
                quality = cached(cache, ("quality", zid), key, lambda: directional_quality(
                    observations, rooms, cycle["window_start"], cycle["window_end"], complete_window=False))
                refs = {r["id"] for r in rooms}
                missing = "__outdoor__" in current_missing or any(aliases.get(r, r) in refs for r in current_missing)
                effect = enrich_effect(latest_effect(topology, series, now, journal, since, zid,
                                                       {r: {} for r in physical}), reviews, since)
                if effect.get("status") == "observed_effect" and "saved_review" not in effect:
                    effect = {**effect, "review_token": effect_token(effect)}
        apply_directions(row, physical, quality, effect, current_missing=missing)
    apply_valve_limits(topology, advice, valve_positions or {})
    return advice
