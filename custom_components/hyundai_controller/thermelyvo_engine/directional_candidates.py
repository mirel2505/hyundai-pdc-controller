"""Weaker manual inspection hypotheses, separate from validated relative advice."""
from statistics import mean, median
from .temperature import comfort_bounds
from .advice_persistence import TOLERANCE, EPS


def review_candidates(rows, rooms, room_ids, *, matched=None):
    """Both days must support a hypothesis, with no strong reversal.
    A target-only candidate is not evidence that a valve caused the deviation.
    Never use these candidates to calculate a numerical flow or control equipment.
    """
    if not rows:return {}
    days=[rows[:4],rows[4:]] if all("index" not in r for r in rows) else [
        [r for r in rows if r["index"]//4==d] for d in (0,1)]
    if min(map(len,days))<3:return {}
    if matched is not None and any(sum(r["index"] in matched for r in day)<2 for day in days):return {}
    by_id={r["id"]:r for r in rooms}
    common_target=len({r["target_c"] for r in rooms})==1
    result={}
    for rid in sorted(room_ids):
        room=by_id[rid]
        lo,hi=comfort_bounds(room)
        # A common cold/warm house is a source problem once balanced, not a
        # reason to open/close otherwise relatively balanced loops.
        for basis in (("relative",) if common_target else ("relative","comfort")):
            field="residuals" if basis=="relative" else "errors"
            values=[r[field][rid] for r in rows]
            for direction,sign in (("increase",-1),("decrease",1)):
                threshold=TOLERANCE if basis=="relative" else (-lo if sign<0 else hi)
                opposite=TOLERANCE if basis=="relative" else (hi if sign<0 else -lo)
                counts=[sum(sign*r[field][rid]>threshold+EPS for r in day) for day in days]
                if min(counts)<2 or any(sign*v<-opposite-EPS for v in values):continue
                if any(sign*median([r[field][rid] for r in day])<=threshold+EPS for day in days):continue
                if matched is not None and any(not any(r["index"] in matched and sign*r[field][rid]>threshold+EPS for r in day) for day in days):continue
                result[rid]={"direction":direction,"basis":basis,"supporting_blocks_per_day":counts,
                    "mean_error_c":mean(r["errors"][rid] for r in rows),
                    "relative_error_c":mean(r["residuals"][rid] for r in rows)}
                break
            if rid in result:break
    return result
