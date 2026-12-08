"""Persist user-reviewed effects; descriptive evidence, not causal calibration."""
from copy import deepcopy
from hashlib import sha256
import json
from statistics import median
from .weather_history import valid

DECISIONS = ("keep", "consider_revert", "uncertain")


def effect_token(effect):
    return sha256(json.dumps(effect, sort_keys=True, separators=(",", ":"),
                             allow_nan=False).encode()).hexdigest()


def make_review(effect, *, token, decision, confirmed, epoch, now):
    if (effect.get("status") != "observed_effect" or confirmed is not True
            or decision not in DECISIONS or not valid(epoch) or not valid(now)
            or now < effect.get("after_end", float("inf"))
            or token != effect_token(effect)):
        raise ValueError("invalid_effect_review")
    return {"snapshot_id": effect["snapshot_id"], "room_id": effect["room_id"],
            "circuit_id": effect["circuit_id"], "epoch": epoch, "reviewed_at": now,
            "decision": decision, "effect": deepcopy(effect),
            "manual_review": True, "automatic_restore": False}


def enrich_effect(effect, reviews, epoch):
    matching = [r for r in reviews if r.get("snapshot_id") == effect.get("snapshot_id")
                and r.get("epoch") == epoch and r.get("manual_review") is True]
    if not matching or effect.get("status") not in ("observed_effect", "insufficient_effect_history"):
        return effect
    saved = matching[-1]
    if effect.get("evaluation_basis")=="relative_to_other_rooms" and saved["effect"].get("evaluation_basis")!="relative_to_other_rooms":
        # Old absolute-error review remains historical; the relative rule may be reviewed anew.
        return effect
    if effect["status"]=="insufficient_effect_history" and saved["effect"].get("evaluation_basis")!="relative_to_other_rooms":
        return {**effect,"legacy_review":True}
    if effect["status"] == "observed_effect" and effect_token(effect) != effect_token(saved["effect"]):
        # A corrected/recomputed observation is not the same evidence.
        return {**effect, "status": "review_evidence_changed"}
    return {**deepcopy(saved["effect"]), "saved_review": {
        "decision": saved["decision"], "reviewed_at": saved["reviewed_at"]}}


def learning_summary(reviews, epoch, circuit_id, direction, outdoor_c, *, relative_only=False):
    if direction not in ("increase", "decrease") or not valid(outdoor_c):
        return None
    candidates = [r for r in reviews if r.get("epoch") == epoch
                  and r.get("circuit_id") == circuit_id and r.get("manual_review") is True
                  and r.get("effect", {}).get("flow_direction") == direction
                  and (not relative_only or r["effect"].get("evaluation_basis")=="relative_to_other_rooms")
                  and valid(r["effect"].get("outdoor_after_c"))
                  and abs(r["effect"]["outdoor_after_c"] - outdoor_c) <= 1.5]
    if not candidates:
        return None
    steps = [abs(r["effect"]["flow"]["difference_lmin"]) for r in candidates
             if r.get("decision") == "keep" and r["effect"].get("outcome") == "improved"
             and valid(r["effect"].get("flow", {}).get("difference_lmin"))]
    return {"reviewed_count": len(candidates), "improved_kept_count": len(steps),
            "median_observed_step_lmin": median(steps) if len(steps) >= 2 else None,
            "consistent": len(steps) >= 2 and len(steps) == len(candidates),
            "not_a_recommendation": True}
