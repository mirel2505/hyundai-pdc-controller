"""Review clock: 48 h minimum, then continuous monitoring without expiry.

Per Mirel's specification (17 Dec 2026): after the last complete adjustment
the first recommendation is due after 48 h; if the physical adjustment cannot
be done then, monitoring continues indefinitely and recommendations are
refreshed hourly. There is no 14-day expiry of advice. MAX_SECONDS only caps
how much evidence one review window spans (matching the retained history),
so computation and storage stay bounded while the cycle itself never ends.
"""
from datetime import datetime
from math import ceil, floor, isfinite

SLOT = 300
HOUR = 3600
MIN_SECONDS = 48 * HOUR
# Evidence span cap per review window / history retention. NOT a deadline:
# the cycle does not expire when this much time has passed since the anchor.
# Raw five-minute history is retained for exactly this span (plus the
# grace hour below, so the sliding window never reads already-pruned
# slots); storage stays bounded at 14 days of samples per series.
MAX_SECONDS = 14 * 24 * HOUR
RETENTION_GRACE_SECONDS = HOUR
# Warn in the panel this long before the start of the current cycle
# slides out of the retained window, so evidence loss is never silent.
RETENTION_WARNING_SECONDS = 48 * HOUR
REVIEW_INTERVAL_SECONDS = HOUR


def valid(value):
    return type(value) in (int, float) and isfinite(value)


def timestamp(row):
    try:
        value = datetime.fromisoformat(row["timestamp"])
        return value.timestamp() if value.utcoffset() is not None else None
    except (ValueError, TypeError, KeyError, OverflowError):
        return None


def complete(row, ids):
    flows = row.get("flows_lmin", {})
    return bool(ids) and isinstance(flows, dict) and set(flows) == set(ids) and all(
        valid(v) and v >= 0 for v in flows.values())


def cycle_anchor(journal, expected_by_manifold):
    """Use initial complete references and explicitly recorded interventions.

    A routine observation, even with a changed vector, is not a manual reset.
    An incomplete/unverified declared intervention blocks advice until a new
    complete confirmed intervention is available; it cannot start a cycle.
    Also reports the gap before the latest anchor so the UI can warn when a
    new adjustment was recorded less than 48 h after the previous one
    (one change at a time; a warning, never a hard block).
    """
    expected = {mid: set(ids) for mid, ids in expected_by_manifold.items() if ids}
    anchors, previous, blocked = {}, {}, set()
    anchor_history = {}
    rows = sorted((r for r in journal if timestamp(r) is not None), key=timestamp)
    for row in rows:
        mid = row.get("manifold_id")
        if mid not in expected:
            continue
        ids = expected[mid]
        at = timestamp(row)
        phase = row.get("phase")
        old = previous.get(row.get("previous_id"))
        marked = row.get("adjusted_circuit_ids", [])
        marked_ok = isinstance(marked, list) and bool(marked) and all(i in ids for i in marked)
        paired = old is not None and old.get("manifold_id") == mid and complete(old, ids)
        # Legacy explicit before/after pair without marked valves is accepted
        # only when a complete recorded vector actually differs.
        changed = paired and complete(row, ids) and any(
            abs(row["flows_lmin"][i] - old["flows_lmin"][i]) > 1e-9 for i in ids)
        confirmed = complete(row, ids) and paired and (
            (phase == "adjustment" and marked_ok) or
            (phase == "after" and old.get("phase") == "before" and (marked_ok or changed)))
        if confirmed:
            anchors[mid] = (at, "confirmed_adjustment")
            anchor_history.setdefault(mid, []).append(at)
            blocked.discard(mid)
        elif phase in ("adjustment", "after"):
            blocked.add(mid)
        elif mid not in anchors and complete(row, ids):
            anchors[mid] = (at, "initial_reference")
            anchor_history.setdefault(mid, []).append(at)
        if isinstance(row.get("id"), str):
            previous[row["id"]] = row
    if blocked:
        return {"status": "unconfirmed_intervention", "manifolds": sorted(blocked)}
    missing = set(expected) - set(anchors)
    if not expected or missing:
        return {"status": "initial_reference_required", "manifolds": sorted(missing)}
    mid, (at, kind) = max(anchors.items(), key=lambda item: item[1][0])
    history = anchor_history.get(mid, [])
    previous_at = history[-2] if len(history) >= 2 else None
    gap_hours = (at - previous_at) / HOUR if previous_at is not None else None
    return {"status": "ready", "anchor_at": at, "anchor_kind": kind,
            "previous_anchor_at": previous_at,
            "hours_since_previous_anchor": gap_hours,
            "single_change_warning": bool(
                kind == "confirmed_adjustment" and gap_hours is not None
                and gap_hours < MIN_SECONDS / HOUR)}


def review_window(now, anchor, epoch):
    """Return the latest completed hourly review window; it never expires.

    A configuration epoch limits usable evidence, never moves the physical
    anchor. Whole five-minute slots avoid mixing pre-adjustment readings.
    Before 48 h of evidence the status is "collecting"; from then on it is
    "active" forever, refreshed every hour. The evidence span is capped at
    MAX_SECONDS (the retained history) by sliding the window start forward,
    which bounds computation without ever ending the cycle.
    """
    if not all(valid(v) for v in (now, anchor, epoch)) or anchor > now or epoch > now:
        return {"status": "insufficient_data", "max_hours": None,
                "continuous_monitoring": True, "expires": False,
                "window_hours_cap": MAX_SECONDS // HOUR}
    first = ceil(anchor / SLOT) * SLOT
    start = max(first, ceil(epoch / SLOT) * SLOT)
    end = first + floor((now - first) / HOUR) * HOUR
    result = {"status": "collecting", "anchor_at": anchor, "evidence_start": start,
              "collecting_since": start,
              # No deadline any more; kept as explicit None so old consumers
              # reading the key see "no expiry" instead of a stale timestamp.
              "deadline_at": None, "max_hours": None,
              "continuous_monitoring": True, "expires": False,
              "window_hours_cap": MAX_SECONDS // HOUR,
              "review_interval_hours": REVIEW_INTERVAL_SECONDS // HOUR,
              "elapsed_hours": (now - anchor) / HOUR,
              "earliest_review_at": start + MIN_SECONDS,
              "next_review_at": end + REVIEW_INTERVAL_SECONDS}
    # Retention guard: the retained history/window spans MAX_SECONDS.
    # Once the cycle is older than that, its earliest evidence slides
    # out and the verdict rests on recent nights only. That must be
    # announced before it happens, never discovered after the fact.
    truncates_at = start + MAX_SECONDS
    result["retention"] = {
        "retention_days": MAX_SECONDS // (24 * HOUR),
        "evidence_from": start,
        "truncates_at": truncates_at,
        "warning": now >= truncates_at - RETENTION_WARNING_SECONDS,
        "truncated": end - MAX_SECONDS > start,
        "hours_until_truncation": max(0.0, (truncates_at - now) / HOUR),
    }
    if end < start + MIN_SECONDS:
        result["remaining_hours"] = max(0.0, (start + MIN_SECONDS - now) / HOUR)
        return result
    window_start = max(start, end - MAX_SECONDS)
    return {**result, "status": "active", "remaining_hours": 0.0,
            "window_start": window_start, "window_end": end,
            "hours": (end - window_start) / HOUR}
