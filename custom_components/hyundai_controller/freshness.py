"""Freshness policies for reported measurements, not timestamps of state changes."""
ROOM_MAX=5400
THERMAL_MAX=5400
BOILER_MAX=900
DYNAMIC_MAX=120
ENERGY_MAX=7200

def age_seconds(state,now):
    if state is None:
        return None
    stamp=getattr(state,"last_reported",None) or getattr(state,"last_updated",None)
    try:
        age=now-stamp.timestamp()
        return max(0,age) if age>=-60 else None
    except (AttributeError,TypeError,ValueError,OverflowError):
        return None

def usable_state(state,now,limit=None):
    if state is None or state.state in ("unknown","unavailable",""):
        return False
    if limit is None:
        return True
    age=age_seconds(state,now)
    return age is not None and age<=limit
