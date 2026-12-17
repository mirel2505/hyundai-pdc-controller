"""Report-dated cumulative differences, with no interpolation or COP pairing."""
from datetime import datetime
from .energy_history import finite, meter_delta

MAX_REPORT_GAP = 86400
MAX_NEW_AGE = 300


def advance(ledger, old, sample, signature, now, timezone):
    """Keep a runtime-only baseline; never bridge restart, invalid state or reset.

    An unchanged previously accepted report is not a new measurement. Attribute
    each accepted difference to the date of the closing report, not to the
    calendar interval in which the energy was physically consumed.
    """
    t, v = sample.get("timestamp"), sample.get("value")
    if (sample.get("status") != "reported" or not finite(t) or not finite(v)
            or v < 0 or not 0 <= now-t <= MAX_REPORT_GAP):
        return None
    if old and old["signature"] == signature:
        if t == old["timestamp"]:
            return old if v == old["value"] else None
        if t < old["timestamp"]:
            return None
    if now-t > MAX_NEW_AGE:
        return None
    baseline = {"signature": signature, "timestamp": t, "value": v}
    if not old or old["signature"] != signature or t-old["timestamp"] > MAX_REPORT_GAP:
        return baseline
    delta = meter_delta(old["value"], v)
    if delta is None or t <= ledger.get("last_report", -1):
        return baseline
    # Plausibility ceiling: 100 kW implied average power over the reporting
    # interval. An absurd jump is a marked discontinuity, excluded from the
    # ledger; the returned baseline still advances to the new reading.
    if delta > max(100*(t-old["timestamp"])/3600, 1.0):
        ledger["discontinuities"] = ledger.get("discontinuities", 0)+1
        ledger["excluded_kwh"] = ledger.get("excluded_kwh", 0)+delta
        return baseline
    closing = datetime.fromtimestamp(t, timezone).date().isoformat()
    opening = datetime.fromtimestamp(old["timestamp"], timezone).date().isoformat()
    row = ledger.setdefault("days", {}).setdefault(closing, {
        "quantity": 0.0, "report_count": 0, "cross_date_count": 0})
    row["quantity"] += delta
    row["report_count"] += 1
    row["cross_date_count"] += int(opening != closing)
    ledger["last_report"] = t
    return baseline


def summarize_reports(ledger, first, stop, now):
    if ledger.get("last_report", now) > now:
        raise ValueError("ledger_after_cutoff")
    rows = [r for d,r in ledger.get("days", {}).items()
            if first.isoformat() <= d < stop.isoformat()]
    count = sum(r["report_count"] for r in rows)
    return {"quantity": sum(r["quantity"] for r in rows) if count else None,
            "report_count": count,
            "cross_date_count": sum(r["cross_date_count"] for r in rows),
            "basis": "closing_report_date"}
