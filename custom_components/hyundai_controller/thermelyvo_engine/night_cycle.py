"""Bounded review clock, independent of incidental readings or restarts."""
from datetime import datetime
from math import ceil, floor, isfinite

SLOT = 300
HOUR = 3600
MIN_SECONDS = 48 * HOUR
MAX_SECONDS = 14 * 24 * HOUR
# The hourly report can finalize the fixed deadline up to one hour later.
# This is a storage allowance, never an extension of the analysis window.
RETENTION_GRACE_SECONDS = HOUR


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
    """
    expected = {mid: set(ids) for mid, ids in expected_by_manifold.items() if ids}
    anchors, previous, blocked = {}, {}, set()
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
            blocked.discard(mid)
        elif phase in ("adjustment", "after"):
            blocked.add(mid)
        elif mid not in anchors and complete(row, ids):
            anchors[mid] = (at, "initial_reference")
        if isinstance(row.get("id"), str):
            previous[row["id"]] = row
    if blocked:
        return {"status": "unconfirmed_intervention", "manifolds": sorted(blocked)}
    missing = set(expected) - set(anchors)
    if not expected or missing:
        return {"status": "initial_reference_required", "manifolds": sorted(missing)}
    at, kind = max(anchors.values())
    return {"status": "ready", "anchor_at": at, "anchor_kind": kind}


def review_window(now, anchor, epoch):
    """Return the latest completed cumulative hourly window, capped at 14 days.

    A configuration epoch limits usable evidence, never moves the physical
    deadline. Whole five-minute slots avoid mixing pre-adjustment readings.
    After the deadline only the final fixed window may be finalized once by
    the hourly report; after the grace period return no new review window.
    """
    if not all(valid(v) for v in (now, anchor, epoch)) or anchor > now or epoch > now:
        return {"status": "insufficient_data", "max_hours": MAX_SECONDS // HOUR}
    first = ceil(anchor / SLOT) * SLOT
    start = max(first, ceil(epoch / SLOT) * SLOT)
    deadline = anchor + MAX_SECONDS
    cap = floor(deadline / SLOT) * SLOT
    result = {"status": "collecting", "anchor_at": anchor, "evidence_start": start,
              "deadline_at": deadline, "max_hours": MAX_SECONDS // HOUR,
              "elapsed_hours": min(MAX_SECONDS, now - anchor) / HOUR,
              "earliest_review_at": start + MIN_SECONDS}
    if now >= deadline + RETENTION_GRACE_SECONDS:
        return {**result, "status": "expired", "window_end": cap}
    end = cap if now >= deadline else min(cap, first + floor((now - first) / HOUR) * HOUR)
    if end < start + MIN_SECONDS:
        if now >= deadline:
            result["status"] = "insufficient_data"
        return result
    return {**result, "status": "final" if now >= deadline else "active",
            "window_start": start, "window_end": end, "hours": (end - start) / HOUR}
