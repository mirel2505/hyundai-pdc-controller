"""Conservative directional heating advice, based on two synchronized days.

No valve commands or calculated flow changes. Operating conditions must still
be reviewed by the user; thresholds are provisional, not commissioning norms.
"""
from datetime import datetime
from statistics import mean
from math import ceil

from .calculations import balancing_capability
from .adjustment_effect import latest_effect, apply_effect_guard
from .adjustment_memory import effect_token, enrich_effect, learning_summary
from .curve_gate import gate, coupled_zones, floor_compatible, group_inputs
from .hydraulic_workflow import missing_references
from .temperature import comfort_bounds, error_within
from .weather_history import daily_observations
from .flow_observations import intervention_events
from .thermal_balance import analyze_zone
from .topology import temperature_conflicts
from .shared_thermal_groups import project, shared_members, unresolved_conflicts
from .weather_history import valid
from .sensor_quality import quality_flags
from .directional_quality import directional_quality, append_excluded_rooms, blocking_rooms
from .hybrid_evidence import window_source
from .primary_relative_review import review as review_primary, gap_summary
from .directional_candidates import review_candidates
from .directional_reassessment import completed_reassessment
from .advice_persistence import blocks, comparable_weather, directional_evidence, weather_diagnostics, relative_observations, adaptive_directions

DAY = 86400
SLOT = 300
TOLERANCE = 0.3
MAX_WEATHER_CHANGE = 2.0


def collection_progress(series, rooms, now, since, last):
    """Count complete common five-minute slots within the current 48 h window.
    The timer is a lower bound, not a promise of adequate evidence."""
    if not valid(since) or not valid(last) or not rooms:
        return None
    boundary=ceil(max(since,last)/SLOT)*SLOT
    end=int(now)//SLOT*SLOT
    start=max(boundary,end-2*DAY)
    keys=[str(s) for s in range(start,end,SLOT)]
    ids=[r["id"] for r in rooms]
    count=sum(valid(series.get("__outdoor__",{}).get(k)) and all(valid(series.get(i,{}).get(k)) for i in ids) for k in keys)
    expected=2*DAY//SLOT
    return {"start":start,"end":end,"earliest_review_at":boundary+2*DAY,
            "observed_slots":count,"elapsed_slots":len(keys),"required_slots":expected,
            "fraction":count/expected,"elapsed_coverage":count/len(keys) if keys else None,
            "missing_elapsed_slots":len(keys)-count,"references":len(ids)}


def pending_supply_review(topology, series, now, journal, since, zone_id, group_rooms, reviews=()):
    """Shared guard for Home and Expert, including a different coupled zone."""
    topology,series,_=project(topology,series)
    zones=coupled_zones(topology,zone_id)
    mids={m["id"]:m["zone_id"] for m in topology["manifolds"]}
    events=intervention_events([r for r in journal if mids.get(r["manifold_id"]) in zones])
    if not events:
        return False
    last=max(events,key=lambda r:datetime.fromisoformat(r["timestamp"]).timestamp())
    at=datetime.fromisoformat(last["timestamp"]).timestamp()
    if now < (int(at)//SLOT+1)*SLOT+3*DAY:
        return True
    owner=mids[last["manifold_id"]]
    effect=enrich_effect(latest_effect(topology,series,now,journal,since,owner,{r["id"]:{} for r in group_rooms}),reviews,since)
    return effect["status"]=="review_evidence_changed" or (effect["status"]=="observed_effect" and not effect.get("saved_review"))


def recommendations(topology, series, now, journal, since, reviews=(), *, valve_positions=None,
                    room_quality_overrides=None):
    _,observations,groups=project(topology,series)
    result=_recommendations(topology,observations,now,journal,since,reviews,
                            room_quality_overrides=room_quality_overrides)
    mids={m["id"]:m["zone_id"] for m in topology["manifolds"]}
    for zid,row in result.items():
        zones=coupled_zones(topology,zid)
        row["measurement_groups"]={rep:ids for rep,ids in groups.items()
            if any(c.get("room_id") in ids and mids.get(c["manifold_id"]) in zones for c in topology["circuits"])}
        for rep,ids in row["measurement_groups"].items():
            evidence=row["rooms"].get(rep)
            if evidence is None:continue
            # Deduplicate the observation, not the physical directions.
            for rid in ids:
                circuits=[dict(id=c["id"],position=c["position"],manifold_id=c["manifold_id"])
                          for c in topology["circuits"] if c.get("room_id")==rid and mids.get(c["manifold_id"])==zid]
                if not circuits:continue
                item={**evidence,"shared_room_ids":ids,
                      "hydraulic_status":"shared_reference_direction","circuits":circuits}
                item.pop("learning",None)
                row["rooms"][rid]=item
        if row.get("status")=="configure_rooms" and unresolved_conflicts(topology,groups):
            row["status"]="shared_reference_incompatible"
    from .valve_limits import apply_valve_limits
    from .balance_reference import attach_balance_reference
    attach_balance_reference(topology,observations,now,journal,since,result,groups)
    apply_valve_limits(topology,result,valve_positions or {})
    from .night_activation import build_actionability
    for row in result.values():
        row["actionability"]=build_actionability(row,row.get("night_review",{}),
                                                 row.get("night_cycle",{}))
    return result


def _recommendations(topology, series, now, journal, since, reviews=(), *, room_quality_overrides=None):
    """Return reasons to wait or a directional hypothesis for each heating zone."""
    _,_,groups=project(topology)
    end = int(now) // SLOT * SLOT
    start = end - 2 * DAY
    result = {}
    membership = {}
    mids = {m["id"]: m["zone_id"] for m in topology["manifolds"]}
    for c in topology["circuits"]:
        if c.get("room_id") and c["manifold_id"] in mids:
            membership.setdefault(c["room_id"], set()).add(mids[c["manifold_id"]])
    for zone in topology["zones"]:
        zid = zone["id"]
        row = result[zid] = {"status": "collecting", "name": zone["name"], "rooms": {},
                             "coverage": 0, "hours": 48, "outdoor_means_c": [],
                             "advisory_only": True, "review_required": True,
                             "continuous_monitoring": True, "expires": False,
                             "window_start": start, "window_end": end}
        # A physical change on a shared source may alter all connected loops.
        group = coupled_zones(topology, zid)
        observations = [x for x in journal if mids.get(x["manifold_id"]) in group]
        interventions = intervention_events(observations)
        changes = [datetime.fromisoformat(x["timestamp"]).timestamp() for x in interventions]
        # First recorded setting per distributor starts a baseline; subsequent
        # ordinary readings do not reset the adjustment window.
        for mid in {x["manifold_id"] for x in observations}:
            changes.append(min(datetime.fromisoformat(x["timestamp"]).timestamp()
                               for x in observations if x["manifold_id"] == mid))
        if changes:
            last = max(changes)
            row["last_adjustment_at"] = last
            # Both physical intervention and thermal configuration constrain
            # the first complete window. Never round a fractional slot down.
            if valid(since):
                boundary=ceil(max(last,since)/SLOT)*SLOT
                ready=boundary+2*DAY
                row["collection_started_at"]=boundary
                row["collecting_since"]=boundary
                row["earliest_review_at"]=ready
                row["elapsed_hours"]=max(0,(now-boundary)/3600)
                row["remaining_hours"]=max(0,(ready-now)/3600)
        if not floor_compatible(topology,zid) or balancing_capability(zone["operating_mode"], zone["circuit_control"]) == "monitor_only":
            row["status"] = "configure_operation"
            continue
        circuits = [c for c in topology["circuits"] if mids.get(c["manifold_id"]) == zid]
        rooms = [dict(id=r["id"], area_m2=r.get("area_m2"), target_c=r.get("heating_target_c"))
                 for r in topology["rooms"] if zid in membership.get(r["id"], set())]
        ids = {r["id"] for r in rooms}
        bound = {b["room_id"] for b in topology["bindings"]}
        if (not rooms or any(not c.get("room_id") for c in circuits)
                or any(membership[rid] != {zid} for rid in ids)
                or ids & unresolved_conflicts(topology,groups)
                or not ids <= bound or not all(valid(r["target_c"]) for r in rooms)):
            row["status"] = "configure_rooms"
            continue
        if not topology.get("outdoor_entity_id"):
            row["status"] = "configure_outdoor"
            continue
        missing=missing_references(topology,group,journal)
        if missing:
            row.update(status="initial_flow_reference_required",curve_gate="initial_flow_reference_required",missing_manifolds=missing)
            continue
        gate_status, sign, group_rooms, _ = gate(topology, series, journal, zid, now, since)
        row["curve_gate"] = gate_status
        if group_rooms is None:
            issues=[]
            group_inputs(topology,zid,journal,issues=issues)
            row["collection_blockers"]=issues or [{"reason":"thermal_configuration_unconfirmed","room_ids":[],"circuit_ids":[]}]
            # Expose an actual configuration blocker even before the 48 h
            # window completes. Keep all existing eligibility conditions.
            row["status"]="collection_blocked"
            continue
        progress=collection_progress(series,group_rooms,now,since,row.get("last_adjustment_at"))
        if progress is not None:row["collection_progress"]=progress
        if group_rooms is not None:
            ids &= {r["id"] for r in group_rooms}
        excluded=set()
        quality={}
        if valid(since):
            boundary=max(start,int(ceil(max(since,row.get("last_adjustment_at",since))/SLOT))*SLOT)
            quality=directional_quality(series,group_rooms,boundary,end,complete_window=boundary==start,
                                        user_overrides=room_quality_overrides)
            if quality:
                row["sensor_quality"]=quality
                # A constant 24 h value is normal: informative only, never
                # blocks the calculation or the whole-house adjustment.
                # Genuinely suspect rooms are excluded only themselves.
                excluded=blocking_rooms(quality)
                row["quality_limited"]=bool(excluded)
                if excluded:
                    gate_status="balance_data_required"
                    row["curve_gate"]=gate_status
                if len(group_rooms)-len(excluded)<2:
                    row["status"]="sensor_quality_review"
                    continue
        if gate_status in ("eligible","near_targets"):
            row["balance_hours"] = 24
            if gate_status=="eligible":
                row["supply_candidate"]="lower" if sign>0 else "raise"
                row["supply_pending_adjustment"]=pending_supply_review(topology,series,now,journal,since,zid,group_rooms,reviews)
        common_balanced_pending=gate_status=="common_not_persistent" and len({r["target_c"] for r in group_rooms})==1
        if gate_status in ("eligible", "near_targets") or common_balanced_pending:
            day = daily_observations(group_rooms, series, series.get("__outdoor__",{}), end,
                                     since=since, days=1)[0]
            row.update(status="review_conditions", hours=24, window_start=end-DAY, balance_hours=24,
                       coverage=day["coverage"], outdoor_means_c=[day["outdoor_c"]],
                       common_errors_c=[day["common_error_c"]])
            for rid in ids:
                error=day["room_errors_c"][rid]
                row["rooms"][rid]={"direction":"hold" if gate_status=="near_targets" or common_balanced_pending else "observe",
                    "mean_error_c":error,"relative_error_c":error-day["common_error_c"],
                    "circuits":[dict(id=c["id"],position=c["position"],manifold_id=c["manifold_id"])
                                for c in circuits if c["room_id"]==rid]}
            effect=enrich_effect(latest_effect(topology,series,now,journal,since,zid,row["rooms"],room_quality_overrides=room_quality_overrides),reviews,since)
            if effect["status"]=="observed_effect" and "saved_review" not in effect:
                effect={**effect,"review_token":effect_token(effect)}
            apply_effect_guard(row,effect)
            if row.get("supply_pending_adjustment"):
                row["curve_gate"]="adjustment_review_required"
            elif gate_status == "eligible":
                row["common_direction"] = "review_supply"
                row["common_supply_direction"] = "lower" if sign > 0 else "raise"
            continue
        if not valid(since) or since > start:
            continue
        if row.get("earliest_review_at", 0) > end:
            row["status"] = "settling"
            continue
        local_ids = ids-excluded
        rooms = [r for r in group_rooms if r["id"] not in excluded]
        if not local_ids:
            row["status"]="sensor_quality_review"
            continue
        ids = {r["id"] for r in rooms}
        outdoor = series.get("__outdoor__", {})
        gaps=gap_summary(rooms,series,start,end)
        row["observation_gaps"]=gaps
        days = []
        for begin in (start, start + DAY):
            keys = [str(s) for s in range(begin, begin + DAY, SLOT)
                    if valid(outdoor.get(str(s))) and all(valid(series.get(i, {}).get(str(s))) for i in ids)]
            if len(keys) / (DAY // SLOT) < .9:
                break
            filtered = {i: {k: series[i][k] for k in keys} for i in ids}
            obs = analyze_zone(rooms, filtered, begin, begin + DAY, eligible=True)
            if obs["status"] != "observed":
                break
            days.append(obs)
            row["outdoor_means_c"].append(mean(outdoor[k] for k in keys))
        if len(days) != 2:
            row["status"] = "insufficient_data"
            continue
        row["coverage"] = min(d["coverage"] for d in days)
        # Preserve the RC1 eligibility gate, but report exactly which condition
        # failed and expose non-actionable relative observations even then.
        evidence = blocks(rooms, series, start)
        diagnostic = weather_diagnostics(row["outdoor_means_c"], evidence,
                                         min(r["target_c"] for r in rooms) - 3,
                                         MAX_WEATHER_CHANGE)
        row["weather_diagnostics"] = diagnostic
        adaptive = {}
        primary_review = {}
        candidates={}
        weather_changed = bool(diagnostic["reasons"])
        fallback_needed=weather_changed or evidence is None or gaps["recovery_required"]
        if fallback_needed:
            row["relative_observations"] = relative_observations(evidence, local_ids)
            weather_mode = all(z["operating_mode"]=="weather" for z in topology["zones"] if z["id"] in group)
            if weather_mode:
                primary_review=review_primary(topology,group,rooms,series,start,end,local_ids)
            else:
                primary_review={"status":"blocked","reason":"weather_mode_required","directions":{}}
            row["primary_review"]={k:v for k,v in primary_review.items() if k not in ("directions","candidates")}
            candidates=primary_review.get("candidates",{})
            adaptive={rid:v["direction"] for rid,v in primary_review.get("directions",{}).items()}
            # Preserve strict legacy fully isolated path if primary undeclared.
            # Do not bypass recovery or the declared primary.
            if not adaptive and primary_review.get("reason")=="primary_source_unconfigured" and weather_changed and not gaps["recovery_required"]:
                sources=[s for s in topology.get("sources",[]) if set(s.get("zone_ids",[])) & group]
                known_source=bool(sources) and all(group <= set(s.get("zone_ids",[])) and s.get("source_type") not in (None,"other","hybrid","unintegrated") for s in sources)
                source_ok=known_source and (len(topology.get("sources",[]))==1 or window_source(topology,series,start,end) in {s["id"] for s in sources})
                if weather_mode and source_ok:
                    adaptive=adaptive_directions(evidence,diagnostic,local_ids)
            row["adaptive_review"]={"status":"eligible" if adaptive or candidates else "blocked",
                "reason":"stable_relative_evidence" if adaptive else "manual_candidates" if candidates else primary_review.get("reason","evidence_not_robust"),
                "max_weather_change_c":6.0,"max_residual_range_c":.6}
            if not adaptive and not candidates:
                row["status"]="weather_not_comparable" if weather_changed else "insufficient_block_data"
                continue
            row["advice_basis"]="adaptive_relative"
            weather_changed=True
        if evidence is None and not (primary_review.get("directions") or candidates):
            row["status"] = "insufficient_block_data"
            continue
        row["block_min_coverage"] = min(b["coverage"] for b in evidence) if evidence is not None else min(b["coverage"] for b in primary_review["blocks"] if b["status"]=="used")
        if not weather_changed:
            candidates=review_candidates(evidence,rooms,local_ids)
        row["common_errors_c"] = [d["common_error_c"] for d in days]
        row["status"] = "review_conditions"
        for rid in local_ids:
            errors = [d["rooms"][rid]["mean_error_c"] for d in days]
            residuals = [d["rooms"][rid]["residual_c"] for d in days]
            # Relative deviations govern balancing, even when every room is cold or warm.
            if all(r > TOLERANCE + 1e-9 for r in residuals):
                direction = "decrease"
            elif all(r < -TOLERANCE - 1e-9 for r in residuals):
                direction = "increase"
            elif all(error_within(e,comfort_bounds(next(r for r in rooms if r["id"]==rid))) for e in errors):
                direction = "hold"
            else:
                direction = "observe"
            if weather_changed:
                direction = adaptive.get(rid, "observe")
                if rid in primary_review.get("directions",{}):
                    q=primary_review["directions"][rid]
                    errors=[q["mean_error_c"]];residuals=[q["relative_error_c"]]
            row["rooms"][rid] = {"direction": direction, "mean_error_c": mean(errors),
                                 "relative_error_c": mean(residuals),
                                 "circuits": [dict(id=c["id"], position=c["position"],
                                                  manifold_id=c["manifold_id"])
                                              for c in circuits if c["room_id"] == rid]}
        for rid, room in row["rooms"].items():
            direction = room["direction"]
            if direction in ("increase", "decrease"):
                q=primary_review.get("directions",{}).get(rid)
                persistent, counts = (True,q["supporting_blocks_per_day"]) if q else directional_evidence(evidence, rid, direction)
                room["supporting_blocks_per_day"] = counts
                if not persistent:
                    room["direction"] = "observe"
                    room["persistence_guard"] = True
            elif direction == "hold" and any(abs(b["residuals"][rid]) > TOLERANCE + 1e-9 or not error_within(b["errors"][rid],comfort_bounds(next(r for r in rooms if r["id"]==rid))) for b in (evidence or [])):
                room["direction"] = "observe"
                room["persistence_guard"] = True
        effect = latest_effect(topology, series, now, journal, since, zid, row["rooms"], room_quality_overrides=room_quality_overrides)
        effect = enrich_effect(effect, reviews, since)
        if effect["status"] == "observed_effect" and "saved_review" not in effect:
            effect = {**effect, "review_token": effect_token(effect)}
        # Current 48 h directional evidence is distinct from attribution of a
        # previous change. Keep the 72 h learning review and all numeric gates.
        fresh_directions={rid:dict(room) for rid,room in row["rooms"].items()}
        apply_effect_guard(row, effect)
        if weather_changed and effect["status"] != "no_adjustment" and not (
                effect["status"]=="observed_effect" and effect.get("saved_review",{}).get("decision")=="keep"):
            for room in row["rooms"].values():
                if room["direction"] in ("increase","decrease"):
                    room["direction"]="observe"
                    room["effect_guard"]=True
        effect_ready=effect["status"]=="no_adjustment" or (effect["status"]=="observed_effect" and effect.get("saved_review",{}).get("decision")=="keep")
        if effect_ready:
            for rid,room in row["rooms"].items():
                candidate=candidates.get(rid)
                if room["direction"]=="observe" and not room.get("effect_guard") and candidate:
                    room["review_candidate"]=candidate
        elif completed_reassessment(topology,group,journal,since,start,end):
            # A completed, fully recorded adjustment has a new valid 48 h
            # window even if its isolated response cannot be learned.
            row["directional_reassessment"]={"status":"manual_review","effect_status":effect["status"],
                "learning_pending_until":effect.get("pending_until"),"window_hours":48}
            for rid,room in row["rooms"].items():
                fresh=fresh_directions[rid]
                candidate=None
                if fresh["direction"] in ("increase","decrease") and not fresh.get("persistence_guard"):
                    candidate={k:fresh[k] for k in ("direction","mean_error_c","relative_error_c","supporting_blocks_per_day") if k in fresh}
                    candidate["basis"]="relative"
                elif fresh["direction"]=="observe":
                    candidate=candidates.get(rid)
                if not candidate:continue
                if (effect["status"]=="observed_effect"
                        and effect.get("measurement_room_id",effect.get("room_id"))==rid
                        and effect.get("outcome") in ("worsened","overshot")
                        and candidate["direction"]==effect.get("flow_direction")):
                    continue
                room["direction"]="observe"
                room.pop("effect_guard",None)
                room["review_candidate"]={**candidate,"prior_effect_unresolved":True}
        for room in row["rooms"].values():
            if not weather_changed and not quality and len(room["circuits"]) == 1:
                summary = learning_summary(reviews, since, room["circuits"][0]["id"],
                                           room["direction"], row["outdoor_means_c"][-1], relative_only=True)
                if summary:
                    room["learning"] = summary
        for room in row["rooms"].values():
            relative=room.get("relative_error_c")
            if room["direction"] in ("increase","decrease") and valid(relative):
                margin=max(0.0,abs(relative)-TOLERANCE)
                room["confidence"]=round(min(0.85,0.55+0.6*margin),3)
            elif room["direction"]=="hold":
                room["confidence"]=0.6
            else:
                room.setdefault("confidence",None)
            room["confidence_level"]=("high" if (room.get("confidence") or 0)>=0.75 else
                                      "medium" if (room.get("confidence") or 0)>=0.5 else
                                      "low" if room.get("confidence") is not None else None)
            room.setdefault("comparable_nights",None)
        gate_status, sign, _, _ = gate(topology, series, journal, zid, now, since)
        if row.get("directional_reassessment") or effect.get("group_pending") or effect["status"] == "awaiting_effect" or (effect["status"]=="observed_effect" and not effect.get("saved_review")) or any(r.get("effect_guard") for r in row["rooms"].values()):
            gate_status = "adjustment_review_required"
            if row.get("supply_candidate"):
                row["supply_pending_adjustment"]=True
        if quality:
            if excluded:
                gate_status="balance_data_required"
            for rid,room in row["rooms"].items():
                if rid not in quality:continue
                room["sensor_quality_status"]=quality[rid]["directional_status"]
                if quality[rid].get("flat_only") and not quality[rid].get("blocking"):
                    room["sensor_quality_note"]="flat_value_normal"
                    continue
                if rid not in excluded:
                    continue
                if room["direction"] in ("increase","decrease"):
                    room["review_candidate"]={k:room[k] for k in ("direction","mean_error_c","relative_error_c","supporting_blocks_per_day") if k in room}
                    room["review_candidate"]["basis"]="relative"
                    room["direction"]="observe"
                if room.get("review_candidate"):
                    room["review_candidate"]["sensor_confirmation_recommended"]=True
            append_excluded_rooms(row,excluded & {c.get("room_id") for c in circuits},circuits)
        row["curve_gate"] = gate_status
        if gate_status in ("eligible","near_targets"):
            row["balance_hours"] = 24
            for room in row["rooms"].values():
                room.pop("review_candidate",None)
                if room["direction"] in ("increase","decrease"):
                    room["direction"] = "observe"
        if gate_status == "eligible":
            row["common_direction"] = "review_supply"
            row["common_supply_direction"] = "lower" if sign > 0 else "raise"
    return result
