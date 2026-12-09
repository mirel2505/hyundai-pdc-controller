"""Identify significant changes in measured distribution, not hidden valve actions."""
from datetime import datetime
from .weather_history import valid

def timestamp(row):
    try:
        dt=datetime.fromisoformat(row["timestamp"])
        return dt.timestamp() if dt.utcoffset() is not None else None
    except (ValueError,TypeError,KeyError,OverflowError):
        return None

def changed_observations(journal):
    """Compare complete consecutive manual flow vectors after normalization.

    An ordinary measurement that differs is evidence of a changed observed
    distribution only. It is not proof of manual valve movement.
    """
    prior={}
    for row in sorted((r for r in journal if timestamp(r) is not None),key=timestamp):
        mid=row.get("manifold_id")
        old=prior.get(mid)
        prior[mid]=row
        if row.get("phase")!="observation" or not old or row.get("context",{}).get("source_flow",{}).get("unchanged_valves") is True:
            continue
        before=old.get("flows_lmin",{})
        after=row.get("flows_lmin",{})
        if not before or set(before)!=set(after) or not all(valid(v) and v>=0 for v in [*before.values(),*after.values()]):
            continue
        total0,total1=sum(before.values()),sum(after.values())
        if total0<=0 or total1<=0:
            continue
        if any(abs(after[k]*total0/total1-before[k])>=.05-1e-9 for k in before):
            yield {**row,"phase":"unconfirmed_flow_change"}

def intervention_events(journal):
    return [r for r in journal if r.get("phase") in ("before","after","adjustment")]+list(changed_observations(journal))
