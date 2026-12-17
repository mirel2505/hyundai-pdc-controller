"""Aligned local-night evidence for advisory-only hydraulic balancing."""
from datetime import datetime, timedelta
from math import isfinite
from statistics import mean
from .night_operation import mode_at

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


def review_nights(rooms, series, start, end, *, tz, source_id,
                  other_source_ids=(), start_hour=18, end_hour=8,
                  min_coverage=.9, tolerance=.5, weather_delta=2., duty_delta=.25):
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
        if date is None:
            if sample is not None:
                day.append(sample)
        else:
            key = str(stamp)
            primary = mode_at(series, source_id, key)
            others = [mode_at(series, i, key) for i in other_source_ids]
            conflict = primary == -2 or any(v in (1, -2) for v in others)
            mode = primary if primary in (0, 1) and all(v == 0 for v in others) else None
            grouped.setdefault(date, []).append((sample, mode, conflict, local.hour))
    used, comfort, thermal = [], [], []
    for date, samples in sorted(grouped.items()):
        begin = datetime(date.year, date.month, date.day, start_hour, tzinfo=tz)
        finish_date = date + timedelta(days=int(start_hour > end_hour))
        finish = datetime(finish_date.year, finish_date.month, finish_date.day, end_hour, tzinfo=tz)
        a, b = int(begin.timestamp()), int(finish.timestamp())
        if b <= start or a >= end or b <= a:
            continue
        expected = (min(b, end) - max(a, start)) // SLOT
        if expected < 6 * 3600 // SLOT:
            continue
        temperatures = [s for s, _, _, _ in samples if s is not None]
        observed = [(s, m, h) for s, m, _, h in samples if s is not None and m is not None]
        row = {"date": date.isoformat(), "coverage": min(1., len(observed) / expected),
               "temperature_coverage": min(1., len(temperatures) / expected), "status": "insufficient_data"}
        result["nights"].append(row)
        if row["temperature_coverage"] < min_coverage or not temperatures:
            row["reason"] = "temperature_coverage"
            continue
        comfort.append(temperatures)
        if any(conflict for _, _, conflict, _ in samples):
            row.update(status="other_operation", reason="conflicting_operation")
            continue
        if row["coverage"] < min_coverage or not observed:
            row["reason"] = "operating_evidence_missing"
            outside = mean(s[2] for s in temperatures)
            if outside < min(targets.values()) - 3 and not (observed and all(m == 0 for _, m, _ in observed)):
                thermal.append((outside, temperatures))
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
    thermal_matched = {i for i, (a, _) in enumerate(thermal) for j, (b, _) in enumerate(thermal)
                       if i != j and abs(a - b) <= weather_delta}
    latest = read(int(end) - SLOT)
    result["reason"] = ("latest_common_sample_missing" if latest is None else
                        "insufficient_comparable_nights" if len(matched) < 2 else None)
    for rid in ids:
        evidence = [used[i][1] for i in sorted(matched)]
        basis = "confirmed_operation"
        if len(evidence) < 2 and len(thermal_matched) >= 2:
            evidence = [thermal[i][1] for i in sorted(thermal_matched)]
            basis = "thermal_only"
        residuals = [mean(s[1][rid] for s in night) for night in evidence]
        night_mean = mean(mean(s[0][rid] for s in night) for night in comfort) if comfort else None
        day_mean = mean(s[0][rid] for s in day) if day else None
        day_relative = mean(s[1][rid] for s in day) if day else None
        row = {"status": "insufficient_data", "direction": "observe", "valid_nights": len(used),
               "comparable_nights": len(evidence), "evidence_basis": basis, "comfort_nights": len(comfort),
               "night_mean_c": night_mean, "day_mean_c": day_mean,
               "day_minus_night_c": day_mean - night_mean if day_mean is not None and night_mean is not None else None,
               "day_relative_c": day_relative, "night_relative_c": mean(residuals) if residuals else None}
        if latest is not None and len(residuals) >= 2:
            row["status"] = "observed"
            if all(v < -tolerance for v in residuals):
                row["direction"] = "increase"
            elif all(v > tolerance for v in residuals):
                row["direction"] = "decrease"
            elif all(abs(v) <= tolerance for v in residuals):
                row["direction"] = "hold"
            # Daytime is secondary corroboration only; it cannot change direction.
            if day_relative is not None and row["direction"] in ("increase", "decrease"):
                row["day_supports_night"] = (day_relative < -tolerance if row["direction"] == "increase" else day_relative > tolerance)
        result["rooms"][rid] = row
    if any(r["status"] == "observed" for r in result["rooms"].values()):
        result["status"] = "observed"
        result["reason"] = None
    return result
