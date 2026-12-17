"""Observed moving room-temperature reference, separate from desired comfort."""
from math import ceil
from statistics import mean
from .curve_gate import group_inputs
from .weather_history import valid, DAY, SLOT

def attach_balance_reference(topology,series,now,journal,since,advice,groups):
    if not valid(since):return
    end=int(now)//SLOT*SLOT
    for zid,row in advice.items():
        rooms,last=group_inputs(topology,zid,journal)
        if not rooms or not valid(last):continue
        targets={r["target_c"] for r in rooms}
        if len(targets)!=1:
            row["balance_reference"]={"mode":"individual_targets"}
            continue
        start=max(end-2*DAY,ceil(max(since,last)/SLOT)*SLOT)
        # Match the 24-hour source gate when it has validated balance.
        if row.get("balance_hours")==24:start=max(start,end-DAY)
        if end-start<3600:continue
        ids=[r["id"] for r in rooms]
        keys=[str(k) for k in range(start,end,SLOT)
              if valid(series.get("__outdoor__",{}).get(str(k))) and all(valid(series.get(i,{}).get(str(k))) for i in ids)]
        if len(keys)<.9*((end-start)//SLOT):continue
        areas=[r.get("area_m2") for r in rooms]
        weighted=all(valid(a) and a>0 for a in areas)
        weights=areas if weighted else [1]*len(ids)
        means={i:mean(series[i][k] for k in keys) for i in ids}
        ref=sum(means[i]*w for i,w in zip(ids,weights))/sum(weights)
        count=sum(abs(v-ref)<=.5+1e-9 for v in means.values())
        status="balanced" if row.get("balance_hours")==24 and not row.get("quality_limited") else "within_band" if count==len(ids) else "balancing"
        row["balance_reference"]={"mode":"common_temperature","reference_c":ref,
            "lower_c":ref-.5,"upper_c":ref+.5,"comfort_target_c":next(iter(targets)),
            "hours":(end-start)/3600,"coverage":len(keys)/((end-start)//SLOT),
            "weighting":"area" if weighted else "equal_references","references":len(ids),
            "within_count":count,"spread_c":max(means.values())-min(means.values()),
            "status":status,"room_means_c":means}
        for rep,value in means.items():
            for rid in groups.get(rep,[rep]):
                if rid in row.get("rooms",{}):
                    row["rooms"][rid]["balance_reference_delta_c"]=value-ref
