"""Primary-source, gap-aware directional review. No quantitative flow model."""
from statistics import mean, median
from .weather_history import valid
from .advice_persistence import SLOT, BLOCK, DAY, TOLERANCE, EPS
from .hybrid_evidence import mode_key
from .directional_candidates import review_candidates

MODE_PREFIX="__review_mode__:"
FLOW_PREFIX="__review_flow__:"


def primary_source(topology, group):
    zones=[z for z in topology["zones"] if z["id"] in group]
    linked=[s for s in topology.get("sources",[]) if set(s.get("zone_ids",[])) & group]
    if not zones or not linked or any(not group <= set(s.get("zone_ids",[])) for s in linked):
        return None
    if len(linked)==1:
        source=linked[0]
        if any(z.get("hub_primary_source_id") not in (None,source["id"]) for z in zones):return None
    else:
        ids={z.get("hub_primary_source_id") for z in zones}
        if len(ids)!=1 or None in ids or any(z.get("source_strategy") not in ("alternate","manual") for z in zones):return None
        source=next((s for s in linked if s["id"] in ids),None)
    return source if source and source.get("source_type") in ("heat_pump","gas","electric","biomass","district") else None


def source_samples(topology,modes,telemetry,now):
    """Separate mode and flow facts from strict hydraulic isolation evidence."""
    values={}
    for s in topology.get("sources",[]):
        sid=s["id"];m=modes.get(sid,{})
        mode=m.get("mode") if m.get("status")=="reported" else None
        values[MODE_PREFIX+sid]={"heating":1,"off":0,"standby":0,"defrost":0,"cooling":-2,"dhw":-2}.get(mode,-1)
        flows=[v for v in telemetry if v.get("group")=="sources" and v.get("owner_id")==sid and v.get("role")=="flow"]
        value=-1
        if len(flows)==1:
            f=flows[0]
            if f.get("status")=="reported" and f.get("unit")=="m³/h" and valid(f.get("value")) and f["value"]>=0 and valid(f.get("timestamp")) and 0<=now-f["timestamp"]<=300:
                value=f["value"]
        values[FLOW_PREFIX+sid]=value
    return values


def missing_runs(keys,start,end):
    runs=[];begin=None
    for stamp in range(start,end,SLOT):
        if str(stamp) not in keys:
            if begin is None:begin=stamp
        elif begin is not None:
            runs.append((begin,stamp));begin=None
    if begin is not None:runs.append((begin,end))
    return runs


def common_keys(rooms,series,start,end):
    ids=[r["id"] for r in rooms]
    return {str(s) for s in range(start,end,SLOT)
            if valid(series.get("__outdoor__",{}).get(str(s))) and all(valid(series.get(i,{}).get(str(s))) for i in ids)}


def gap_summary(rooms,series,start,end):
    keys=common_keys(rooms,series,start,end)
    runs=missing_runs(keys,start,end)
    return {"missing_slots":(end-start)//SLOT-len(keys),
            "longest_gap_minutes":max(((b-a)//60 for a,b in runs),default=0),
            "recovery_required":any((b-a)//SLOT>=3 for a,b in runs)}


def review(topology,group,rooms,series,start,end,room_ids):
    result={"status":"blocked","reason":"primary_source_unconfigured","directions":{},"blocks":[],"manual_source_confirmation":True}
    source=primary_source(topology,group)
    if source is None:return result
    sid=source["id"]
    result.update(primary_source_id=sid,primary_source_name=source.get("name",sid))
    linked=[s["id"] for s in topology.get("sources",[]) if set(s.get("zone_ids",[])) & group and s["id"]!=sid]
    keys=common_keys(rooms,series,start,end)
    runs=missing_runs(keys,start,end)
    excluded=set()
    for a,b in runs:
        n=(b-a)//SLOT
        if n>=3:
            recovery=72 if n>=12 else 6
            excluded.update(str(k) for k in range(b,min(end,b+recovery*SLOT),SLOT))
    result.update(missing_slots=(end-start)//SLOT-len(keys),
                  longest_gap_minutes=max(((b-a)//60 for a,b in runs),default=0),
                  recovery_excluded_slots=len(keys & excluded))
    if any(sum(str(s) in keys for s in range(d,d+DAY,SLOT))/(DAY//SLOT)<.9 for d in (start,start+DAY)):
        return {**result,"reason":"insufficient_daily_coverage"}
    ids=[r["id"] for r in rooms]
    areas=[r.get("area_m2") for r in rooms]
    weights=areas if all(valid(a) and a>0 for a in areas) else [1]*len(ids)
    heating_limit=min(r["target_c"] for r in rooms)-3
    rows=[];confirmed=0;unknown=0
    for i,begin in enumerate(range(start,end,BLOCK)):
        raw=[str(s) for s in range(begin,begin+BLOCK,SLOT) if str(s) in keys and str(s) not in excluded]
        def fact(prefix,source,k):return series.get(prefix+source,{}).get(k)
        # Exclude known alternative heating and primary cooling/DHW.
        conflict=any(fact(MODE_PREFIX,sid,k)==-2 or any(fact(MODE_PREFIX,o,k)==1 or series.get(mode_key(o),{}).get(k)==1 for o in linked) for k in raw)
        row={"index":i,"start":begin,"end":begin+BLOCK,"coverage":len(raw)/(BLOCK//SLOT)}
        if conflict:
            result["blocks"].append({**row,"status":"other_operation"});continue
        if row["coverage"]<.9:
            result["blocks"].append({**row,"status":"insufficient_or_recovery"});continue
        outdoor=mean(series["__outdoor__"][k] for k in raw)
        if outdoor>=heating_limit:
            result["blocks"].append({**row,"status":"low_heating_load","outdoor_c":outdoor});continue
        errors={r["id"]:mean(series[r["id"]][k]-r["target_c"] for k in raw) for r in rooms}
        common=sum(errors[i]*w for i,w in zip(ids,weights))/sum(weights)
        count=sum(series.get(mode_key(sid),{}).get(k)==1 or (fact(MODE_PREFIX,sid,k)==1 and valid(fact(FLOW_PREFIX,sid,k)) and fact(FLOW_PREFIX,sid,k)>0) for k in raw)
        confirmed+=count;unknown+=len(raw)-count
        row.update(status="used",outdoor_c=outdoor,errors=errors,residuals={i:errors[i]-common for i in ids})
        rows.append(row);result["blocks"].append({k:v for k,v in row.items() if k not in ("errors","residuals")})
    result.update(primary_heating_observed_slots=confirmed,primary_heating_unconfirmed_slots=unknown,
                  used_blocks_per_day=[sum(r["index"]//4==d for r in rows) for d in (0,1)])
    if runs and runs[-1][1]==end and (end-runs[-1][0])//SLOT>=3:
        return {**result,"reason":"awaiting_recovery"}
    if str(end-SLOT) in excluded:
        return {**result,"reason":"awaiting_recovery"}
    if min(result["used_blocks_per_day"])<3:
        return {**result,"reason":"insufficient_comparable_blocks"}
    # Compare overlapping weather across days, not only identical clock blocks.
    a=[r for r in rows if r["index"]<4];b=[r for r in rows if r["index"]>=4]
    pairs=[(x,y) for x in a for y in b if abs(x["outdoor_c"]-y["outdoor_c"])<=2+EPS]
    matched={x["index"] for p in pairs for x in p}
    overlap=len(matched & set(range(4)))>=2 and len(matched & set(range(4,8)))>=2
    span=max(r["outdoor_c"] for r in rows)-min(r["outdoor_c"] for r in rows)
    result.update(weather_matched_blocks=sorted(matched),outdoor_span_c=span)
    for rid in sorted(room_ids):
        for direction,sign in (("increase",-1),("decrease",1)):
            values=[r["residuals"][rid] for r in rows]
            counts=[sum(sign*r["residuals"][rid]>TOLERANCE+EPS for r in day) for day in (a,b)]
            if min(counts)<3 or any(sign*v<-TOLERANCE-EPS for v in values):continue
            med=[median(r["residuals"][rid] for r in day) for day in (a,b)]
            if abs(med[0]-med[1])>.3+EPS:continue
            stable=span<=6+EPS and max(values)-min(values)<=.6+EPS
            matched_support=overlap and all(sum(sign*r["residuals"][rid]>TOLERANCE+EPS for r in day if r["index"] in matched)>=2 for day in (a,b))
            if not (stable or matched_support):continue
            result["directions"][rid]={"direction":direction,"supporting_blocks_per_day":counts,
                "mean_error_c":mean(r["errors"][rid] for r in rows),"relative_error_c":mean(values),
                "basis":"weather_overlap" if matched_support else "stable_relative"}
            break
    result["candidates"]=review_candidates(rows,rooms,room_ids,matched=matched) if overlap else {}
    if result["directions"] or result["candidates"]:return {**result,"status":"eligible","reason":"primary_relative_review"}
    return {**result,"reason":"relative_error_not_persistent"}
