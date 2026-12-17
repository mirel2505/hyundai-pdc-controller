"""Suppress new actionable advice during a user-declared physical adjustment.

A session forgotten open must not block advice forever: after
SESSION_MAX_AGE_SECONDS it is treated as abandoned, advice flows again, and
the expiry is reported visibly in the advice data so the user can complete
or cancel the stale session. The session record itself is not deleted here.
"""
import time
from datetime import datetime

SESSION_MAX_AGE_SECONDS = 7 * 24 * 3600


def _started_at(session):
    try:
        value = datetime.fromisoformat(session["started_at"])
        return value.timestamp() if value.utcoffset() is not None else None
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return None


def session_status(session, now=None):
    """Describe a session's age/expiry without mutating anything."""
    if not session:
        return None
    now = time.time() if now is None else now
    started = _started_at(session)
    if started is None:
        # Unknown age cannot prove the session is fresh; do not let it
        # block advice indefinitely, but say so explicitly.
        return {"stage": session.get("stage"), "started_at": session.get("started_at"),
                "age_hours": None, "expires_at": None, "expired": True,
                "expiry_reason": "started_at_unknown"}
    age = max(0.0, now - started)
    return {"stage": session.get("stage"), "started_at": session.get("started_at"),
            "age_hours": age / 3600,
            "expires_at": started + SESSION_MAX_AGE_SECONDS,
            "expired": age > SESSION_MAX_AGE_SECONDS,
            "expiry_reason": "max_age_exceeded" if age > SESSION_MAX_AGE_SECONDS else None}


def session_advice(advice, session, now=None):
    if session is None:
        return advice
    info = session_status(session, now)
    if info["expired"]:
        # Unblock with a visible warning instead of suppressing advice.
        return {z: {**a,
                    "adjustment_session_expired": True,
                    "adjustment_session": info,
                    "warnings": [*(a.get("warnings") or []), {
                        "type": "adjustment_session_expired",
                        "age_hours": info["age_hours"],
                        "action_required": "complete_or_cancel_session"}],
                    "actionability": {**(a.get("actionability") or {}),
                                      "session_expired": True,
                                      "what_user_can_do_now": [
                                          *((a.get("actionability") or {}).get(
                                              "what_user_can_do_now") or []),
                                          "complete_or_cancel_expired_session"]}}
                for z, a in advice.items()}
    return {z: {**a, "status": "adjustment_in_progress", "rooms": {},
                "common_direction": None, "curve_gate": "adjustment_review_required",
                "adjustment_session": info,
                "actionability": {
                    "status": "blocked", "can_act_now": False,
                    "missing": ["adjustment_session_open"],
                    "collecting_since": a.get("collection_started_at") or a.get("last_adjustment_at"),
                    "earliest_review_at": a.get("earliest_review_at"),
                    "session_expires_at": info["expires_at"],
                    "what_user_can_do_now": ["complete_adjustment_session",
                                             "cancel_adjustment_session"]}}
            for z, a in advice.items()}
