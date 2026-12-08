"""Conservative six-hour evidence checks for two-day heating advice.

Thresholds are provisional. A daily mean alone can hide a reversed or
short-lived error caused by gains, ventilation or changing weather.
"""
from statistics import mean, median
from .weather_history import valid

SLOT=300
BLOCK=21600
DAY=86400
TOLERANCE=.3
EPS=1e-9

def blocks(rooms, series, start):
    """Eight aligned six-hour blocks; all rooms and outdoors, no interpolation."""
    ids=[r["id"] for r in rooms]
    if not ids or not all(valid(r.get("target_c")) for r in rooms):
        return None
    areas=[r.get("area_m2") for r in rooms]
    weights=areas if all(valid(a) and a>0 for a in areas) else [1]*len(ids)
    outdoor=series.get("__outdoor__",{})
    result=[]
    for begin in range(start,start+2*DAY,BLOCK):
        keys=[str(s) for s in range(begin,begin+BLOCK,SLOT)
              if valid(outdoor.get(str(s))) and all(valid(series.get(i,{}).get(str(s))) for i in ids)]
        coverage=len(keys)/(BLOCK//SLOT)
        if coverage<.9:
            return None
        errors={r["id"]:mean(series[r["id"]][k]-r["target_c"] for k in keys) for r in rooms}
        common=sum(errors[i]*w for i,w in zip(ids,weights))/sum(weights)
        result.append({"coverage":coverage,"outdoor_c":mean(outdoor[k] for k in keys),
                       "errors":errors,"residuals":{i:errors[i]-common for i in ids}})
    return result

def comparable_weather(rows):
    return rows is not None and all(abs(rows[i]["outdoor_c"]-rows[i+4]["outdoor_c"])<=2+EPS for i in range(4))

def directional_evidence(rows,rid,direction):
    """Require 3/4 blocks per day in direction; no strong reversal in any block."""
    if rows is None or direction not in ("increase","decrease"):
        return False,[]
    sign=-1 if direction=="increase" else 1
    counts=[]
    reversal=False
    for start in (0,4):
        day=rows[start:start+4]
        counts.append(sum(sign*b["residuals"][rid]>TOLERANCE+EPS for b in day))
        reversal |= any(sign*b["residuals"][rid]<-TOLERANCE-EPS for b in day)
    return min(counts)>=3 and not reversal,counts

def common_persistent(rows,sign):
    if rows is None or not comparable_weather(rows) or sign not in (-1,1):
        return False
    for start in (0,4):
        day=rows[start:start+4]
        if sum(all(sign*e>TOLERANCE+EPS for e in b["errors"].values()) for b in day)<3:
            return False
        if any(sign*e<-TOLERANCE-EPS for b in day for e in b["errors"].values()):
            return False
    return True


def weather_diagnostics(daily_outdoor, evidence, heating_limit_c, max_change_c=2.0):
    """Explain RC1 gates without changing their thresholds or eligibility."""
    delta = abs(daily_outdoor[0] - daily_outdoor[1])
    reasons = []
    if delta > max_change_c:
        reasons.append("daily_weather_change")
    if max(daily_outdoor) >= heating_limit_c:
        reasons.append("low_heating_load")
    pairs = []
    if evidence is not None:
        for i in range(4):
            first, second = evidence[i], evidence[i+4]
            change = abs(first["outdoor_c"] - second["outdoor_c"])
            pairs.append({"index": i, "first_c": first["outdoor_c"],
                          "second_c": second["outdoor_c"], "difference_c": change,
                          "exceeds_limit": change > max_change_c + EPS})
        if any(p["exceeds_limit"] for p in pairs):
            reasons.append("block_weather_change")
    return {"reasons": reasons, "daily_means_c": list(daily_outdoor),
            "daily_difference_c": delta, "max_change_c": max_change_c,
            "heating_limit_c": heating_limit_c, "blocks_complete": evidence is not None,
            "block_pairs": pairs}


def relative_observations(rows, room_ids):
    """Descriptive evidence only. Never return a valve/supply direction.
    The median of synchronized block residuals limits the effect of one extreme
    block; the existing persistence check rejects reversals. Neither metric
    proves the cause of the temperature differences.
    """
    if rows is None:
        return {}
    result = {}
    for rid in sorted(room_ids):
        warm, warm_counts = directional_evidence(rows, rid, "decrease")
        cold, cold_counts = directional_evidence(rows, rid, "increase")
        residuals = [b["residuals"][rid] for b in rows]
        result[rid] = {"median_relative_error_c": median(residuals),
                       "status": "persistently_above" if warm else "persistently_below" if cold else "not_persistent",
                       "above_blocks_per_day": warm_counts, "below_blocks_per_day": cold_counts,
                       "min_coverage": min(b["coverage"] for b in rows)}
    return result


def adaptive_directions(rows, diagnostic, room_ids):
    """Experimental manual review only; require eight stable relative blocks."""
    if rows is None or "low_heating_load" in diagnostic["reasons"]:
        return {}
    if (diagnostic["daily_difference_c"]>6+EPS
            or any(p["difference_c"]>6+EPS for p in diagnostic["block_pairs"])
            or any(b["outdoor_c"]>=diagnostic["heating_limit_c"] for b in rows)):
        return {}
    result={}
    for rid in sorted(room_ids):
        values=[b["residuals"][rid] for b in rows]
        if max(values)-min(values)>.6+EPS:
            continue
        if all(v>TOLERANCE+EPS for v in values): result[rid]="decrease"
        elif all(v<-TOLERANCE-EPS for v in values): result[rid]="increase"
    return result
