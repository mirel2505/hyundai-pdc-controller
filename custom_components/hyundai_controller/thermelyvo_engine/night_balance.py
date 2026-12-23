"""Aligned local-night evidence for advisory-only hydraulic balancing.

0.7.36: evidence is judged PER ROOM, not on the common intersection of
all rooms. The pre-0.7.36 rule built each night sample only from slots
where EVERY room (and the outdoor sensor) had a value at the same
five-minute slot, then demanded 90% of those common slots before any
night counted at all. One battery sensor reporting rarely therefore
cancelled the night for the whole house: on Mirel's real cycle of
19-23 Dec 2026 the common coverage was 100% / 46% / 18% / 0% and the
review stayed at "1 valid night, 0 comparable" for four nights, while
each room individually held hundreds of usable samples.

Now each room uses its own samples: a room's residual at a slot is its
error minus the weighted mean error of the rooms present at that slot.
A partial night counts proportionally -- its coverage lowers only that
room's confidence, gradually -- and a room with too little data is
"unclear" alone, without blocking the others. Safety guards stay:
another source heating disqualifies the whole night, a night with too
little heating load does not advise, and direction still needs two
comparable nights for that room.
"""
from datetime import datetime, timedelta
from math import isfinite
from statistics import mean
from .night_operation import FLOW_EVIDENCE_MIN_M3H, flow_at, mode_at

SLOT = 300
# A room-night needs at least an hour of residual slots to say anything
# at all; below that the room alone stays unclear for that night.
MIN_ROOM_SLOTS = 12


def valid(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value)


def night_date(local, start_hour, end_hour):
    if start_hour < end_hour:
        return local.date() if start_hour <= local.hour < end_hour else None
    if local.hour >= start_hour:
        return local.date()
    if local.hour < end_hour:
        return local.date() - timedelta(days=1)
    return None


def comparable_schedule(a, b, delta):
    common = set(a) & set(b)
    return bool(common) and len(common) >= .75 * len(set(a) | set(b)) and mean(abs(a[h] - b[h]) for h in common) <= delta


def _confidence(residuals, direction, tolerance, coverages, evidence_factor=1.0):
    """0..1 trust in a direction: comparable nights + clarity of the gap.

    Two comparable nights with a barely-over-tolerance gap stay near 0.35;
    five or more nights with a clear, consistent gap approach 1. An
    "observe" verdict (nights disagree) is capped low on purpose. The
    clarity margin uses the coverage-weighted mean residual, so a
    partial night pulls confidence down gradually instead of erasing
    the verdict at a hard coverage threshold.
    """
    nights = len(residuals)
    if nights < 2:
        return None
    nights_factor = min(1.0, 0.55 + 0.15 * (nights - 2))
    if direction in ("increase", "decrease"):
        if coverages and len(coverages) == nights and sum(coverages) > 0:
            centre = sum(r * c for r, c in zip(residuals, coverages)) / sum(coverages)
        else:
            centre = mean(residuals)
        margin = abs(centre) - tolerance
    elif direction == "hold":
        margin = tolerance - max(abs(v) for v in residuals)
    else:
        margin = -tolerance
    clarity_factor = 0.6 + 0.4 * min(1.0, max(0.0, margin) / 0.5)
    coverage_factor = mean(coverages) if coverages else 1.0
    value = nights_factor * clarity_factor * coverage_factor * evidence_factor
    if direction == "observe":
        value = min(value, 0.35)
    return round(max(0.0, min(1.0, value)), 3)


def _confidence_level(value):
    if value is None:
        return None
    return "high" if value >= 0.75 else "medium" if value >= 0.5 else "low"


def review_nights(rooms, series, start, end, *, tz, source_id,
                  other_source_ids=(), start_hour=18, end_hour=8,
                  min_coverage=.9, tolerance=.5, weather_delta=2., duty_delta=.25,
                  day_min_coverage=.5):
    """Use per-room night evidence, with day comfort separate from advice.

    ``min_coverage`` no longer gates a night for the whole house; it only
    marks a room-night as a full "comfort night" (used for the reported
    night mean). Usability per room-night is proportional: at least
    MIN_ROOM_SLOTS residual slots, weighted by coverage everywhere the
    night feeds a verdict or a confidence.
    """
    if (type(start_hour) is not int or type(end_hour) is not int or
            not 0 <= start_hour < 24 or not 0 <= end_hour < 24 or start_hour == end_hour):
        raise ValueError("invalid night interval")
    if not valid(start) or not valid(end) or start % SLOT or end % SLOT or end <= start:
        raise ValueError("invalid sample window")
    ids = [r["id"] for r in rooms]
    result = {"status": "insufficient_data", "start": start, "end": end,
              "start_hour": start_hour, "end_hour": end_hour, "rooms": {}, "nights": []}
    if len(ids) < 2 or len(set(ids)) != len(ids) or not all(valid(r.get("target_c")) for r in rooms):
        return result
    areas = [r.get("area_m2") for r in rooms]
    weights = {r["id"]: a for r, a in zip(rooms, areas)} \
        if all(valid(a) and a > 0 for a in areas) else {i: 1 for i in ids}
    targets = {r["id"]: r["target_c"] for r in rooms}

    grouped = {}
    day_temps = {i: [] for i in ids}
    day_rel = {i: [] for i in ids}
    day_slots = 0
    day_shared_slots = 0
    last_common_sample_at = None

    for stamp in range(int(start), int(end), SLOT):
        local = datetime.fromtimestamp(stamp, tz)
        date = night_date(local, start_hour, end_hour)
        key = str(stamp)
        temps = {i: series.get(i, {}).get(key) for i in ids}
        present = [i for i in ids if valid(temps[i])]
        outside = series.get("__outdoor__", {}).get(key)
        if len(present) >= 2 and valid(outside):
            last_common_sample_at = stamp
        residuals = {}
        if len(present) >= 2:
            errors = {i: temps[i] - targets[i] for i in present}
            common = sum(errors[i] * weights[i] for i in present) / sum(weights[i] for i in present)
            residuals = {i: errors[i] - common for i in present}
        if date is None:
            day_slots += 1
            if len(present) >= 2:
                day_shared_slots += 1
            for i in present:
                day_temps[i].append(temps[i])
                if i in residuals:
                    day_rel[i].append(residuals[i])
            continue
        primary = mode_at(series, source_id, key)
        others = [mode_at(series, i, key) for i in other_source_ids]
        conflict = primary == -2 or any(v in (1, -2) for v in others)
        mode = primary if primary in (0, 1) and all(v == 0 for v in others) else None
        basis = "mode" if mode is not None else None
        if mode is None and not conflict and primary in (-1, 1) \
                and all(v in (0, -1) for v in others):
            # Retroactive evidence: nights collected while the mode
            # sensor was wrongly rejected as stale still have the
            # stored source flow. A stored flow at/above the
            # documented threshold proves circulation/heating for
            # that slot. It never overrides a known mode (off,
            # cooling, other source heating) and is marked as flow
            # evidence, not mode evidence, everywhere it is used.
            flow = flow_at(series, source_id, key)
            if flow is not None and flow >= FLOW_EVIDENCE_MIN_M3H:
                mode, basis = 1, "flow"
        grouped.setdefault(date, []).append(
            {"temps": {i: temps[i] for i in present}, "residuals": residuals,
             "outside": outside if valid(outside) else None,
             "mode": mode, "basis": basis, "conflict": conflict,
             "hour": local.hour})

    night_info = {}
    for date, samples in sorted(grouped.items()):
        begin = datetime(date.year, date.month, date.day, start_hour, tzinfo=tz)
        finish_date = date + timedelta(days=int(start_hour > end_hour))
        finish = datetime(finish_date.year, finish_date.month, finish_date.day, end_hour, tzinfo=tz)
        a, b = int(begin.timestamp()), int(finish.timestamp())
        if a < start or b > end or b <= a:
            continue
        expected = (b - a) // SLOT
        conflict = any(s["conflict"] for s in samples)
        mode_slots = sum(1 for s in samples if s["mode"] is not None and s["basis"] == "mode" and s["temps"])
        flow_slots = sum(1 for s in samples if s["mode"] is not None and s["basis"] == "flow" and s["temps"])
        shared = [s for s in samples if s["mode"] is not None and len(s["residuals"]) >= 2]
        schedule = {}
        for s in shared:
            schedule.setdefault(s["hour"], []).append(s["mode"])
        schedule = {h: mean(v) for h, v in schedule.items()}
        row = {"date": date.isoformat(), "status": "insufficient_data",
               "expected_slots": expected,
               "mode_evidence_slots": mode_slots,
               "flow_evidence_slots": flow_slots,
               "evidence_basis": ("mixed" if mode_slots and flow_slots else
                                  "flow" if flow_slots else
                                  "mode" if mode_slots else None),
               "rooms": {}}
        if flow_slots:
            row["flow_evidence_threshold_m3h"] = FLOW_EVIDENCE_MIN_M3H
        info = {"row": row, "schedule": schedule, "rooms": {}}
        night_info[date] = info
        room_reasons = {}
        for rid in ids:
            temp_slots = [s for s in samples if rid in s["temps"]]
            temp_coverage = min(1., len(temp_slots) / expected)
            usable_slots = [s for s in samples
                            if rid in s["residuals"] and s["mode"] is not None]
            coverage = min(1., len(usable_slots) / expected)
            entry = {"temperature_coverage": temp_coverage, "coverage": coverage,
                     "samples": len(usable_slots), "usable": False,
                     "residual_c": None, "outdoor_c": None, "heating_fraction": None,
                     "night_mean_c": (mean(s["temps"][rid] for s in temp_slots)
                                      if temp_slots else None),
                     "comfort": temp_coverage >= min_coverage}
            info["rooms"][rid] = entry
            row["rooms"][rid] = {"temperature_coverage": temp_coverage,
                                 "coverage": coverage, "samples": len(usable_slots),
                                 "usable": False}
            if conflict:
                entry["reason"] = "conflicting_operation"
                continue
            if len(usable_slots) < MIN_ROOM_SLOTS:
                entry["reason"] = ("operating_evidence_missing"
                                   if temp_slots and coverage < temp_coverage
                                   else "temperature_coverage")
                room_reasons[entry["reason"]] = room_reasons.get(entry["reason"], 0) + 1
                continue
            entry["residual_c"] = mean(s["residuals"][rid] for s in usable_slots)
            outside_values = [s["outside"] for s in usable_slots if s["outside"] is not None]
            entry["outdoor_c"] = mean(outside_values) if outside_values else None
            entry["heating_fraction"] = mean(s["mode"] for s in usable_slots)
            if entry["heating_fraction"] < .1 or (
                    entry["outdoor_c"] is not None
                    and entry["outdoor_c"] >= min(targets.values()) - 3):
                entry["reason"] = "low_heating_load"
                room_reasons["low_heating_load"] = room_reasons.get("low_heating_load", 0) + 1
                continue
            entry["usable"] = True
            row["rooms"][rid]["usable"] = True
            row["rooms"][rid]["residual_c"] = entry["residual_c"]
        usable_rooms = [rid for rid in ids if info["rooms"][rid]["usable"]]
        row["temperature_coverage"] = mean(
            info["rooms"][rid]["temperature_coverage"] for rid in ids)
        row["coverage"] = (mean(info["rooms"][rid]["coverage"] for rid in usable_rooms)
                           if usable_rooms else
                           mean(info["rooms"][rid]["coverage"] for rid in ids))
        if shared:
            outside_values = [s["outside"] for s in shared if s["outside"] is not None]
            row["outdoor_c"] = mean(outside_values) if outside_values else None
            row["heating_fraction"] = mean(s["mode"] for s in shared)
        if conflict:
            row.update(status="other_operation", reason="conflicting_operation")
        elif usable_rooms:
            row["status"] = "valid"
        elif room_reasons.get("low_heating_load"):
            row["status"] = "low_heating_load"
            row["reason"] = "low_heating_load"
        elif room_reasons:
            row["reason"] = max(room_reasons, key=room_reasons.get)
        result["nights"].append(row)

    used_dates = [d for d, info in night_info.items()
                  if info["row"]["status"] == "valid"]
    # Comparability is judged per room, on that room's own usable
    # nights: another usable night of the SAME room with similar
    # outdoor temperature, similar heating duty and a similar hourly
    # operating schedule makes the pair comparable.
    comparable = {}
    for rid in ids:
        mine = [d for d in used_dates if night_info[d]["rooms"][rid]["usable"]]
        keep = []
        for d in mine:
            entry = night_info[d]["rooms"][rid]
            for other in mine:
                if other is d:
                    continue
                rival = night_info[other]["rooms"][rid]
                if entry["outdoor_c"] is None or rival["outdoor_c"] is None:
                    continue
                if abs(entry["outdoor_c"] - rival["outdoor_c"]) <= weather_delta \
                        and abs(entry["heating_fraction"] - rival["heating_fraction"]) <= duty_delta \
                        and comparable_schedule(night_info[d]["schedule"],
                                                night_info[other]["schedule"], duty_delta):
                    keep.append(d)
                    break
        comparable[rid] = keep

    result["valid_nights"] = len(used_dates)
    result["comparable_nights"] = max((len(v) for v in comparable.values()), default=0)
    result["comparable_nights_needed"] = max(0, 2 - result["comparable_nights"])
    result["flow_validated_nights"] = sum(
        1 for d in used_dates if night_info[d]["row"].get("flow_evidence_slots"))
    result["flow_evidence_threshold_m3h"] = FLOW_EVIDENCE_MIN_M3H
    comparable_dates = {d for v in comparable.values() for d in v}
    matched_bases = {night_info[d]["row"].get("evidence_basis") for d in comparable_dates}
    result["evidence_basis"] = (
        "mixed" if "mixed" in matched_bases or {"mode", "flow"} <= matched_bases else
        "flow" if matched_bases == {"flow"} else
        "mode" if matched_bases == {"mode"} else None)
    result["latest_common_sample_at"] = last_common_sample_at
    latest_stamp = int(end) - SLOT
    latest_key = str(latest_stamp)
    latest_present = [i for i in ids if valid(series.get(i, {}).get(latest_key))]
    result["latest_sample_age_seconds"] = (
        latest_stamp - last_common_sample_at
        if last_common_sample_at is not None else None)
    result["current_data_stale"] = not (
        len(latest_present) >= 2
        and valid(series.get("__outdoor__", {}).get(latest_key)))
    reasons = {}
    for row in result["nights"]:
        if row.get("reason"):
            reasons[row["reason"]] = reasons.get(row["reason"], 0) + 1
    result["nights_by_reason"] = reasons
    if result["comparable_nights"] >= 2:
        result["reason"] = None
    elif reasons.get("operating_evidence_missing") and \
            reasons["operating_evidence_missing"] >= reasons.get("temperature_coverage", 0) and \
            reasons["operating_evidence_missing"] >= reasons.get("conflicting_operation", 0):
        result["reason"] = "operating_evidence_missing"
    elif reasons.get("temperature_coverage") and \
            reasons["temperature_coverage"] >= reasons.get("conflicting_operation", 0):
        result["reason"] = "temperature_coverage"
    elif reasons.get("conflicting_operation"):
        result["reason"] = "conflicting_operation"
    elif reasons.get("low_heating_load"):
        result["reason"] = "low_heating_load"
    else:
        result["reason"] = "insufficient_comparable_nights"
    # Daytime figures are informative only and need minimum coverage of
    # the daytime slots inside the window before any day mean is reported.
    day_coverage = day_shared_slots / day_slots if day_slots else None
    result["day_coverage"] = day_coverage
    result["day_basis"] = "informative_only"
    day_usable = day_slots > 0 and day_coverage is not None and day_coverage >= day_min_coverage
    evidence_factor = 0.85 if result["evidence_basis"] in ("flow", "mixed") else 1.0
    for rid in ids:
        usable = [night_info[d]["rooms"][rid] for d in used_dates
                  if night_info[d]["rooms"][rid]["usable"]]
        keep = [night_info[d]["rooms"][rid] for d in comparable[rid]]
        residuals = [e["residual_c"] for e in keep]
        coverages = [e["coverage"] for e in keep]
        comfort = [night_info[d]["rooms"][rid] for d, info in night_info.items()
                   if info["rooms"][rid]["comfort"]]
        night_mean = mean(e["night_mean_c"] for e in comfort) if comfort else None
        day_mean = mean(day_temps[rid]) if day_usable and day_temps[rid] else None
        day_relative = mean(day_rel[rid]) if day_usable and day_rel[rid] else None
        row = {"status": "insufficient_data", "direction": "observe",
               "valid_nights": len(usable),
               "comparable_nights": len(keep), "comfort_nights": len(comfort),
               "night_mean_c": night_mean, "day_mean_c": day_mean,
               "day_minus_night_c": day_mean - night_mean if day_mean is not None and night_mean is not None else None,
               "day_relative_c": day_relative, "day_coverage": day_coverage,
               "day_basis": "informative_only",
               "night_relative_c": (sum(r * c for r, c in zip(residuals, coverages)) / sum(coverages)
                                    if residuals and sum(coverages) > 0 else None),
               "night_residuals_c": residuals, "night_coverages": coverages,
               "coverage": mean(coverages) if coverages else None,
               "confidence": None, "confidence_level": None}
        if len(residuals) >= 2:
            row["status"] = "observed"
            centre = row["night_relative_c"]
            strong_pos = any(v > tolerance for v in residuals)
            strong_neg = any(v < -tolerance for v in residuals)
            if strong_pos and strong_neg:
                row["direction"] = "observe"
            elif centre is not None and centre > tolerance:
                row["direction"] = "decrease"
            elif centre is not None and centre < -tolerance:
                row["direction"] = "increase"
            elif not strong_pos and not strong_neg:
                row["direction"] = "hold"
            # else: one strong night but the weighted centre stays in
            # the band -- genuinely unclear, stays "observe".
            # Daytime is secondary corroboration only; it cannot change,
            # confirm away or cancel the night verdict.
            if day_relative is not None and row["direction"] in ("increase", "decrease"):
                row["day_supports_night"] = (day_relative < -tolerance if row["direction"] == "increase" else day_relative > tolerance)
            # Flow evidence proves circulation, not the compressor duty
            # cycle, so a verdict resting on it carries less confidence
            # than one resting on the reported mode.
            row["confidence"] = _confidence(residuals, row["direction"], tolerance,
                                            coverages, evidence_factor)
            row["confidence_level"] = _confidence_level(row["confidence"])
        result["rooms"][rid] = row
    if any(r["status"] == "observed" for r in result["rooms"].values()):
        result["status"] = "observed"
    return result
