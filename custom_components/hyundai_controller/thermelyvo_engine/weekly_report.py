"""Read-only rolling report of seven completed local calendar dates."""
from datetime import datetime, time, timedelta
from math import isfinite
from .history import SAMPLE_SECONDS
from .history_persistence import current_series
from .temperature import comfort_bounds, error_within

def finite(v):
    return type(v) in (int,float) and isfinite(v)

def period(now,tz):
    stop=datetime.fromtimestamp(now,tz).date()
    first=stop-timedelta(days=7)
    return first,stop,datetime.combine(first,time.min,tz).timestamp(),datetime.combine(stop,time.min,tz).timestamp()

def temperature_stats(series,start,end,target=None,tolerance=None):
    expected=int((end-start)/SAMPLE_SECONDS)
    values=[v for k,v in series.items() if start <= int(k) < end and finite(v)]
    result={"count":len(values),"expected":expected,"coverage":len(values)/expected if expected else None,
            "mean_c":sum(values)/len(values) if values else None,
            "min_c":min(values) if values else None,"max_c":max(values) if values else None,
            "target_c":target,"tolerance_c":tolerance,"within_observed":None}
    if values and finite(target) and (finite(tolerance) or isinstance(tolerance,(tuple,list))):
        lo,hi = tolerance if isinstance(tolerance,(tuple,list)) else (-tolerance,tolerance)
        result.update(tolerance_c=hi if lo==-hi else None,comfort_lower_c=lo,comfort_upper_c=hi)
        result["within_observed"]=sum(error_within(v-target,tolerance) for v in values)/len(values)
    return result

def comfort(topology,series,saved_hash,since,current_hash,now,tz,mode):
    if mode not in ("heating","cooling"):
        raise ValueError("invalid_mode")
    first,stop,start,end=period(now,tz)
    data=current_series(series,saved_hash,since,current_hash)
    rooms={r["id"]:temperature_stats(data.get(r["id"],{}),start,end,r.get(mode+"_target_c"),comfort_bounds(r))
           for r in topology["rooms"]}
    return {"first":first.isoformat(),"last":(stop-timedelta(days=1)).isoformat(),
            "timezone":str(tz),"mode":mode,"rooms":rooms,
            "outdoor":temperature_stats(data.get("__outdoor__",{}),start,end),
            "current_configuration_only":True}

def manual_records(rows,first,stop):
    # Entry date, not consumption period. Purchases, currencies and source
    # attribution remain separate; deliberately no combined ledger totals.
    return [{"id":r["id"],"date":r["date"],"kind":r["kind"],"fuel":r["fuel"],
             "quantity":r.get("quantity"),"unit":r.get("unit"),"cost":r.get("cost"),
             "currency":r.get("currency"),"period_start":r.get("period_start"),
             "period_end":r.get("period_end"),"source_name":r.get("source_name")}
            for r in rows if first.isoformat()<=r["date"]<stop.isoformat()]
