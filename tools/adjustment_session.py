"""Suppress new actionable advice during a user-declared physical adjustment."""
def session_advice(advice,session):
    if session is None:return advice
    return {z:{**a,"status":"adjustment_in_progress","rooms":{},
        "common_direction":None,"curve_gate":"adjustment_review_required"}
        for z,a in advice.items()}
