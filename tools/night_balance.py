"""Aligned local-night evidence for advisory-only hydraulic balancing."""
from datetime import datetime, timedelta
from math import isfinite
from statistics import mean
from .night_operation import FLOW_EVIDENCE_MIN_M3H, flow_at, mode_at

SLOT = 300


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
    "observe" verdict (nights disagree) is capped low on purpose.
    """
    nights = len(residuals)
    if nights < 2:
        return None
    nights_factor = min(1.0, 0.55 + 0.15 * (nights - 2))
    if direction in ("increase", "decrease"):
        margin = min(abs(v) for v in residuals) - tolerance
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
    """Use synchronized evidence, with day comfort separate from advice."""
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
    weights = areas if all(valid(a) and a > 0 for a in areas) else [1] * len(ids)
    targets = {r["id"]: r["target_c"] for r in rooms}
    grouped = {}
    day = []
    day_slots = 0
    last_common_sample_at = None

    def read(stamp):
        key = str(stamp)
        temps = {i: series.get(i, {}).get(key) for i in ids}
        outside = series.get("__outdoor__", {}).get(key)
        if not all(valid(v) for v in temps.values()) or not valid(outside):
            return None
        errors = {i: temps[i] - targets[i] for i in ids}
        common = sum(errors[i] * w for i, w in zip(ids, weights)) / sum(weights)
        return temps, {i: errors[i] - common for i in ids}, outside

    for stamp in range(int(start), int(end), SLOT):
        local = datetime.fromtimestamp(stamp, tz)
        date = night_date(local, start_hour, end_hour)
        sample = read(stamp)
        if sample is not None:
            last_common_sample_at = stamp
        if date is None:
            day_slots += 1
            if sample is not None:
                day.append(sample)
        else:
            key = str(stamp)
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
            grouped.setdefault(date, []).append((sample, mode, conflict, local.hour, basis))
    used, comfort = [], []
    for date, samples in sorted(grouped.items()):
        begin = datetime(date.year, date.month, date.day, start_hour, tzinfo=tz)
        finish_date = date + timedelta(days=int(start_hour > end_hour))
        finish = datetime(finish_date.year, finish_date.month, finish_date.day, end_hour, tzinfo=tz)
        a, b = int(begin.timestamp()), int(finish.timestamp())
        if a < start or b > end or b <= a:
            continue
        expected = (b - a) // SLOT
        temperatures = [s for s, _, _, _, _ in samples if s is not None]
        observed = [(s, m, h) for s, m, _, h, _ in samples if s is not None and m is not None]
        mode_slots = sum(1 for s, m, _, _, b in samples if s is not None and m is not None and b == "mode")
        flow_slots = sum(1 for s, m, _, _, b in samples if s is not None and m is not None and b == "flow")
        row = {"date": date.isoformat(), "coverage": min(1., len(observed) / expected),
               "temperature_coverage": min(1., len(temperatures) / expected), "status": "insufficient_data",
               "expected_slots": expected,
               "mode_evidence_slots": mode_slots,
               "flow_evidence_slots": flow_slots,
               "evidence_basis": ("mixed" if mode_slots and flow_slots else
                                  "flow" if flow_slots else
                                  "mode" if mode_slots else None)}
        if flow_slots:
            row["flow_evidence_threshold_m3h"] = FLOW_EVIDENCE_MIN_M3H
        result["nights"].append(row)
        if row["temperature_coverage"] < min_coverage or not temperatures:
            row["reason"] = "temperature_coverage"
            continue
        comfort.append(temperatures)
        if any(conflict for _, _, conflict, _, _ in samples):
            row.update(status="other_operation", reason="conflicting_operation")
            continue
        if row["coverage"] < min_coverage or not observed:
            row["reason"] = "operating_evidence_missing"
            continue
        outside = mean(s[2] for s, _, _ in observed)
        duty = mean(m for _, m, _ in observed)
        schedule = {}
        for _, m, h in observed:
            schedule.setdefault(h, []).append(m)
        schedule = {h: mean(v) for h, v in schedule.items()}
        row.update(outdoor_c=outside, heating_fraction=duty)
        if duty < .1 or outside >= min(targets.values()) - 3:
            row["status"] = "low_heating_load"
            continue
        row["status"] = "valid"
        used.append((row, [s for s, _, _ in observed], schedule))
    matched = {i for i, (a, _, sa) in enumerate(used) for j, (b, _, sb) in enumerate(used)
               if i != j and abs(a["outdoor_c"] - b["outdoor_c"]) <= weather_delta
               and abs(a["heating_fraction"] - b["heating_fraction"]) <= duty_delta
               and comparable_schedule(sa, sb, duty_delta)}
    latest = read(int(end) - SLOT)
    # A missing latest five-minute sample must not cancel a verdict drawn
    # from complete nights: recommendations stay visible at any hour, with
    # the staleness reported instead of silently dropping the advice.
    result["latest_common_sample_at"] = last_common_sample_at
    result["latest_sample_age_seconds"] = (
        int(end) - SLOT - last_common_sample_at
        if last_common_sample_at is not None else None)
    result["current_data_stale"] = latest is None
    result["comparable_nights"] = len(matched)
    result["valid_nights"] = len(used)
    result["comparable_nights_needed"] = max(0, 2 - len(matched))
    # Transparent evidence accounting: which nights were validated by the
    # reported mode and which retroactively by the stored flow.
    result["flow_validated_nights"] = sum(
        1 for row, _, _ in used if row.get("flow_evidence_slots"))
    result["flow_evidence_threshold_m3h"] = FLOW_EVIDENCE_MIN_M3H
    matched_bases = {used[i][0].get("evidence_basis") for i in matched}
    result["evidence_basis"] = (
        "mixed" if "mixed" in matched_bases or {"mode", "flow"} <= matched_bases else
        "flow" if matched_bases == {"flow"} else
        "mode" if matched_bases == {"mode"} else None)
    reasons = {}
    for row in result["nights"]:
        if row.get("reason"):
            reasons[row["reason"]] = reasons.get(row["reason"], 0) + 1
    result["nights_by_reason"] = reasons
    # Daytime figures are informative only and need minimum coverage of the
    # daytime slots inside the window before any day mean is reported.
    day_coverage = len(day) / day_slots if day_slots else None
    result["day_coverage"] = day_coverage
    result["day_basis"] = "informative_only"
    day_usable = bool(day) and day_coverage is not None and day_coverage >= day_min_coverage
    # Name the exact blocker instead of a generic "insufficient
    # coverage": when temperatures are there but the operating-mode
    # evidence is missing, say so.
    if len(matched) >= 2:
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
    else:
        result["reason"] = "insufficient_comparable_nights"
    for rid in ids:
        evidence = [used[i][1] for i in sorted(matched)]
        residuals = [mean(s[1][rid] for s in night) for night in evidence]
        night_mean = mean(mean(s[0][rid] for s in night) for night in comfort) if comfort else None
        day_mean = mean(s[0][rid] for s in day) if day_usable else None
        day_relative = mean(s[1][rid] for s in day) if day_usable else None
        row = {"status": "insufficient_data", "direction": "observe", "valid_nights": len(used),
               "comparable_nights": len(evidence), "comfort_nights": len(comfort),
               "night_mean_c": night_mean, "day_mean_c": day_mean,
               "day_minus_night_c": day_mean - night_mean if day_mean is not None and night_mean is not None else None,
               "day_relative_c": day_relative, "day_coverage": day_coverage,
               "day_basis": "informative_only",
               "night_relative_c": mean(residuals) if residuals else None,
               "night_residuals_c": residuals,
               "confidence": None, "confidence_level": None}
        if len(residuals) >= 2:
            row["status"] = "observed"
            if all(v < -tolerance for v in residuals):
                row["direction"] = "increase"
            elif all(v > tolerance for v in residuals):
                row["direction"] = "decrease"
            elif all(abs(v) <= tolerance for v in residuals):
                row["direction"] = "hold"
            # Daytime is secondary corroboration only; it cannot change,
            # confirm away or cancel the night verdict.
            if day_relative is not None and row["direction"] in ("increase", "decrease"):
                row["day_supports_night"] = (day_relative < -tolerance if row["direction"] == "increase" else day_relative > tolerance)
            # Flow evidence proves circulation, not the compressor duty
            # cycle, so a verdict resting on it carries less confidence
            # than one resting on the reported mode.
            evidence_factor = 0.85 if result["evidence_basis"] in ("flow", "mixed") else 1.0
            row["confidence"] = _confidence(residuals, row["direction"], tolerance,
                                            [used[i][0]["coverage"] for i in sorted(matched)],
                                            evidence_factor)
            row["confidence_level"] = _confidence_level(row["confidence"])
        result["rooms"][rid] = row
    if any(r["status"] == "observed" for r in result["rooms"].values()):
        result["status"] = "observed"
    return result
