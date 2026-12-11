"""Read-only quality of sampled HA state evidence; not physical continuity."""
from math import isfinite


def finite(value):
    return type(value) in (float,int) and isfinite(value)


def binary_quality(previous_quality, previous, observed, continuity, state, stamp, cycle):
    old=previous_quality or {}
    interrupted=previous is not None and continuity is None
    reported=getattr(state,"last_reported",None) if state is not None else None
    updated=getattr(state,"last_updated",None) if state is not None else None
    report=reported or updated
    age=stamp-report.timestamp() if report is not None else None
    return {"sampled_at":stamp,
            "status":"interrupted" if interrupted else "observed_ha_state" if observed else "unavailable",
            "active":observed["active"] if observed else None,
            "cycle_start_observed":bool(cycle and cycle.get("start")),
            "previous_sample_consistent":continuity is not None,
            "interruptions_since_monitor_start":old.get("interruptions_since_monitor_start",0)+int(interrupted),
            "report_age_seconds":age if finite(age) else None,
            "report_basis":"ha_last_reported" if reported else "ha_last_updated" if updated else None,
            "physical_continuity_confirmed":False}
