"""User-declared mechanical end stops; never inferred from measured flow.

Saturated circuit (fully open, Mirel's circuit 8): if its room is still cold
it cannot open further, so the extra flow must come from gradually closing
the warm circuits. That need is therefore transformed into active
``decrease`` recommendations on the warm circuits, with an explicit reason,
instead of a dead-end "observe" on the saturated one. If the saturated room
becomes too warm, closing it gradually is explicitly feasible.
"""
from copy import deepcopy
from datetime import datetime, timezone

# Relative error (degC above the house common mode) above which a room counts
# as "warm" enough to give up flow for a saturated cold circuit.
WARM_RELATIVE_C = 0.3


def full_ids(topology, mid, positions):
    return {c["id"] for c in topology["circuits"] if c["manifold_id"] == mid
            and positions.get(c["id"], {}).get("fully_open") is True
            and positions.get(c["id"], {}).get("manifold_id") == mid}


def update_positions(topology, mid, positions, fully_open_ids):
    ids = {c["id"] for c in topology["circuits"] if c["manifold_id"] == mid}
    if not ids or not isinstance(fully_open_ids, list) or len(set(fully_open_ids)) != len(fully_open_ids) or not set(fully_open_ids) <= ids:
        raise ValueError("invalid_valve_positions")
    updated = deepcopy(positions)
    for cid in ids:
        updated.pop(cid, None)
    stamp = datetime.now(timezone.utc).isoformat()
    for cid in fully_open_ids:
        updated[cid] = {"manifold_id": mid, "fully_open": True, "declared_at": stamp}
    return updated


def _room_direction(room):
    if room.get("effect_guard"):
        return "observe", None
    candidate = room.get("review_candidate", {}).get("direction")
    return room.get("direction") or "observe", candidate


def apply_valve_limits(topology, advice, positions):
    """Annotate every circuit with an explicit, feasible direction.

    Thermal need (room direction) is preserved; each circuit also gets
    ``direction``/``feasible_direction``/``reason`` so the UI can show
    increase / decrease / do-not-change per flow meter without guessing.
    """
    full = set()
    for manifold in topology["manifolds"]:
        full |= full_ids(topology, manifold["id"], positions or {})
    for row in advice.values():
        rooms = row.get("rooms", {})
        # First pass: explicit per-circuit direction + saturated markers.
        saturated_cold = {}   # room_id -> "active" | "candidate"
        for rid, room in rooms.items():
            direction, candidate = _room_direction(room)
            circuits = room.get("circuits", [])
            for circuit in circuits:
                circuit["direction"] = direction
                circuit["feasible_direction"] = direction
                if candidate and candidate != direction:
                    circuit["candidate_direction"] = candidate
                if room.get("confidence") is not None:
                    circuit.setdefault("confidence", room["confidence"])
                if circuit["id"] in full:
                    circuit["fully_open"] = True
                    if direction == "increase" or candidate == "increase":
                        circuit["direction_limit"] = "fully_open"
                        circuit["feasible_direction"] = "observe"
                        circuit["feasible_action"] = "close_warm_circuits_gradually"
                        circuit["reason"] = "saturated_fully_open_needs_redistribution"
                    elif direction == "decrease":
                        # Saturated but too warm: closing it gradually is
                        # explicitly allowed and recommended.
                        circuit["feasible_direction"] = "decrease"
                        circuit["gradual"] = True
                        circuit["reason"] = "saturated_room_too_warm_close_gradually"
            if circuits and all(c["id"] in full for c in circuits):
                if direction == "increase":
                    room["hydraulic_limit"] = "fully_open"
                    room["redistribution_required"] = True
                    saturated_cold[rid] = "active"
                elif candidate == "increase":
                    room["hydraulic_limit"] = "fully_open"
                    room["redistribution_required"] = True
                    saturated_cold[rid] = "candidate"
                elif direction == "decrease":
                    room["gradual"] = True
                    room.setdefault("reason", "saturated_room_too_warm_close_gradually")
        if not saturated_cold:
            continue
        saturated_circuits = [c["id"] for rid in saturated_cold
                              for c in rooms[rid].get("circuits", [])]
        active = any(v == "active" for v in saturated_cold.values())
        # Second pass: turn the saturated need into closing the warm rooms.
        for rid, room in rooms.items():
            if rid in saturated_cold or room.get("effect_guard"):
                continue
            direction, candidate = _room_direction(room)
            relative = room.get("relative_error_c")
            warm = direction == "decrease" or (
                isinstance(relative, (int, float)) and relative > WARM_RELATIVE_C)
            if not warm:
                continue
            room["redistribution_for_room_ids"] = sorted(saturated_cold)
            if direction == "decrease":
                room.setdefault("reason", "saturated_redistribution")
                room["gradual"] = True
            elif active and direction in ("hold", "observe"):
                # Active recommendation, not just a hint: this warm circuit
                # gives up flow so the saturated cold circuit can get more.
                room["direction"] = "decrease"
                room["reason"] = "saturated_redistribution"
                room["gradual"] = True
                confidences = [rooms[r].get("confidence") for r in saturated_cold]
                confidences = [c for c in confidences if c is not None]
                if confidences and room.get("confidence") is not None:
                    room["confidence"] = min(room["confidence"], min(confidences))
            elif not active and candidate != "decrease":
                room.setdefault("review_candidate", {
                    "direction": "decrease", "basis": "saturated_redistribution",
                    "reason": "saturated_redistribution", "gradual": True,
                    "redistribution_for_room_ids": sorted(saturated_cold)})
                continue
            else:
                continue
            for circuit in room.get("circuits", []):
                if circuit.get("fully_open") and room["direction"] == "decrease":
                    circuit["feasible_direction"] = "decrease"
                circuit["direction"] = room["direction"]
                circuit["feasible_direction"] = room["direction"]
                circuit["reason"] = "saturated_redistribution"
                circuit["gradual"] = True
                circuit["redistribute_to_circuit_ids"] = saturated_circuits
                if room.get("confidence") is not None:
                    circuit["confidence"] = room["confidence"]


def positions_at(positions, end):
    """Do not backdate newly declared positions into an earlier report."""
    result = {}
    for cid, position in positions.items():
        try:
            if datetime.fromisoformat(position["declared_at"]).timestamp() <= end:
                result[cid] = position
        except (ValueError, TypeError, KeyError, OverflowError):
            continue
    return result
