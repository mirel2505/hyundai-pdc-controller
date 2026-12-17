"""Validated review settings and a bounded, non-actionable last-cycle snapshot."""
from copy import deepcopy


def hours(value=None):
    if value is None:
        return {"start": 18, "end": 8}
    if (not isinstance(value, dict) or set(value) != {"start", "end"}
            or any(type(v) is not int or not 0 <= v < 24 for v in value.values())
            or value["start"] == value["end"]):
        raise ValueError("invalid_night_hours")
    return dict(value)


def identity(cycle, settings, epoch):
    if not isinstance(epoch, str) or "anchor_at" not in cycle:
        return None
    if not isinstance(settings, dict) or not isinstance(settings.get("timezone"), str):
        return None
    return {"anchor_at": cycle["anchor_at"], "epoch": epoch, "settings": deepcopy(settings)}


def remember(previous, report, zone_ids):
    """Store only the latest analyzed snapshot per existing zone, atomically with reports."""
    result = {z: deepcopy(v) for z, v in previous.items() if z in zone_ids}
    for zid, row in report.get("diagnostics", {}).items():
        cycle, evidence = row.get("night_cycle", {}), row.get("night_review", {})
        key = identity(cycle, row.get("night_settings"), report.get("epoch"))
        if zid not in zone_ids or key is None or cycle.get("status") not in ("active", "final") or evidence.get("status") != "observed":
            continue
        old = result.get(zid, {})
        if old.get("identity") == key and old.get("report_end", 0) >= report["end"]:
            continue
        result[zid] = {"identity": key, "report_end": report["end"],
                       "final": cycle["status"] == "final", "cycle": deepcopy(cycle),
                       "review": deepcopy(evidence),
                       "rooms": {rid: {"name": r.get("name", rid),
                                       "evidence": deepcopy(r.get("night_evidence", {})),
                                       "direction": r.get("review_candidate", {}).get("direction") or r.get("direction")}
                                 for rid, r in row.get("rooms", {}).items()},
                       "historical_only": True}
    return result


def attach_previous(advice, saved, epoch, now):
    """Retain the last valid manual direction for the same completed cycle."""
    for zid, row in advice.items():
        cycle = row.get("night_cycle", {})
        old = saved.get(zid, {})
        key = identity(cycle, row.get("night_settings"), epoch)
        if (cycle.get("status") == "expired" and key is not None and old.get("identity") == key
                and old.get("report_end", now + 1) <= now):
            row["night_previous"] = deepcopy(old)
            if row.get("retained_advice_blocked", True) or row.get("status") not in ("night_cycle_expired", None):
                continue
            for rid, r in row.get("rooms", {}).items():
                prior = old.get("rooms", {}).get(rid, {})
                direction = prior.get("direction")
                if direction in ("increase", "decrease", "hold"):
                    r["night_evidence"] = deepcopy(prior.get("evidence", {}))
                    r["relative_error_c"] = r["night_evidence"].get("night_relative_c")
                    if r.get("effect_guard") or r.get("persistence_guard"):
                        continue
                    r["review_candidate"] = {"direction": direction, "basis": "retained_night", "report_end": old["report_end"]}
            if any(r.get("review_candidate") for r in row.get("rooms", {}).values()):
                row["status"] = "review_conditions"
                row["retained_advice"] = True
    return advice
