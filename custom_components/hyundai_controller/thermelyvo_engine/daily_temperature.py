"""Bounded daily summaries, independent of recommendation history."""
from copy import deepcopy
from math import ceil, isfinite
DAY = 86400
DAYS = 365
SLOT = 300

def archive_days(archive, series, epoch_hash, since, timestamp):
    """Finalize completed UTC days within the last committed configuration."""
    end = int(timestamp)//DAY*DAY
    first = end-DAYS*DAY
    result = {rid:{k:deepcopy(v) for k,v in days.items() if first <= int(k) < end}
              for rid,days in archive.items()}
    if not isinstance(epoch_hash,str) or type(since) not in (int,float) or not isfinite(since):
        return {rid:days for rid,days in result.items() if days}
    start = max(first,ceil(since/DAY)*DAY)
    for rid,samples in series.items():
        if rid.startswith("__") and rid != "__outdoor__":
            continue
        grouped = {}
        existing = result.setdefault(rid,{})
        for stamp,value in samples.items():
            stamp = int(stamp)
            day = stamp//DAY*DAY
            if (start <= day < end and str(day) not in existing and stamp%SLOT==0
                    and type(value) in (float,int) and isfinite(value) and -60 <= value <= 100):
                grouped.setdefault(day,[]).append(value)
        for day,values in grouped.items():
            existing[str(day)] = {"mean_c":sum(values)/len(values),"min_c":min(values),
                                  "max_c":max(values),"count":len(values),"expected":DAY//SLOT,
                                  "configuration_hash":epoch_hash}
    return {rid:days for rid,days in result.items() if days}

def chart(topology, archive, room_id, hours, now, current_hash):
    if hours not in (720,8760) or not any(r["id"]==room_id for r in topology["rooms"]):
        raise ValueError("invalid_chart")
    end = int(now)//DAY*DAY
    start = end-hours*3600
    indoor = archive.get(room_id,{})
    outdoor = archive.get("__outdoor__",{})
    stamps = range(start,end,DAY)
    points = [[s,indoor.get(str(s),{}).get("mean_c"),outdoor.get(str(s),{}).get("mean_c")] for s in stamps]
    def coverage(rows):
        return sum(rows.get(str(s),{}).get("count",0) for s in stamps)/(len(stamps)*(DAY//SLOT))
    return {"start":start,"end":end,"step_seconds":DAY,"points":points,
            "room_coverage":coverage(indoor),"outdoor_coverage":coverage(outdoor),
            "target_c":None,"daily_archive":True,
            "historical_configuration_days":sum(indoor.get(str(s),{}).get("configuration_hash") not in (None,current_hash) for s in stamps)}
