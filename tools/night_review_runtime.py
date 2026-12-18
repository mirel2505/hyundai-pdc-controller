"""Attach a shadow night review to the existing hourly intelligence report.

This stage does not replace legacy directions or relax any existing guard.
"""
from .curve_gate import coupled_zones, group_inputs
from .shared_thermal_groups import project
from .primary_relative_review import primary_source
from .night_cycle import cycle_anchor, review_window
from .night_balance import review_nights, valid, SLOT
from .night_cache import cached


def attach_night_review(topology, series, now, journal, since, advice, *, tz,
                        start_hour=18, end_hour=8, cache=None):
    _, observations, groups = project(topology, series)
    mids = {m["id"]: m["zone_id"] for m in topology["manifolds"]}
    for zid, row in advice.items():
        zones = coupled_zones(topology, zid)
        expected = {}
        for circuit in topology["circuits"]:
            mid = circuit["manifold_id"]
            if mids.get(mid) in zones:
                expected.setdefault(mid, set()).add(circuit["id"])
        anchor = cycle_anchor(journal, expected)
        row["night_cycle"] = anchor
        if anchor["status"] != "ready":
            continue
        window = review_window(now, anchor["anchor_at"], since)
        row["night_cycle"] = {**anchor, **window}
        if window["status"] not in ("active", "final"):
            continue
        rooms, _ = group_inputs(topology, zid, journal)
        if tz is None or not rooms:
            row["night_review"] = {"status": "insufficient_data", "reason": "configuration_unconfirmed", "shadow": True}
            continue
        source = primary_source(topology, zones)
        sid = source["id"] if source else None
        other_ids = [s["id"] for s in topology.get("sources", [])
                     if s["id"] != sid and set(s.get("zone_ids", [])) & zones]
        key = (since, window["window_start"], window["window_end"], str(tz), start_hour, end_hour,
               tuple(tuple(sorted(r.items())) for r in rooms), sid, tuple(other_ids))
        result = cached(cache, ("evidence", zid), key, lambda: review_nights(
            rooms, observations, window["window_start"], window["window_end"],
            tz=tz, source_id=sid, other_source_ids=other_ids,
            start_hour=start_hour, end_hour=end_hour))
        result["shadow"] = True
        result["primary_source_confirmed"] = source is not None
        # The clock window can end before this report's most recent slot.
        # Never present a fresh candidate when the current shared reference is missing.
        latest = int(now) // SLOT * SLOT - SLOT
        # Sampling runs every five minutes from an arbitrary offset, so
        # the exact latest slot is routinely not written yet. One missing
        # current sample must not cancel a verdict drawn from complete
        # nights (Mirel, 18 Dec 2026: all loops fell back to "continue
        # analysis" at 18:06 because the 18:00 sample was not stored
        # yet). A room only loses its direction when it has produced no
        # valid sample for over half an hour; within that grace the
        # staleness is reported, the night verdict stands.
        grace_slots = 6
        def recent(identifier):
            series = observations.get(identifier, {})
            return any(valid(series.get(str(latest - i * SLOT)))
                       for i in range(grace_slots + 1))
        stale = [r["id"] for r in rooms
                 if not valid(observations.get(r["id"], {}).get(str(latest)))]
        missing = [rid for rid in stale if not recent(rid)]
        outdoor_stale = not valid(observations.get("__outdoor__", {}).get(str(latest)))
        outdoor_missing = outdoor_stale and not recent("__outdoor__")
        if stale or outdoor_stale:
            result.update(current_data_stale=True, missing_room_ids=missing,
                          stale_room_ids=stale,
                          outdoor_current_missing=outdoor_missing)
            for rid in missing:
                evidence = result["rooms"].get(rid)
                if evidence is not None:
                    evidence.update(status="insufficient_data", direction="observe",
                                    current_data_stale=True)
        result["measurement_groups"] = {r["id"]: groups.get(r["id"], [r["id"]]) for r in rooms}
        row["night_review"] = result
