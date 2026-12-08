"""RC5 descriptive slow-sensor and manual-distribution evidence.

Do not weaken live, isolation, balancing, heat-meter or RC4 validation gates.
A report is a HA report, not a physical sensor sample. No fabricated history.
"""
from collections import defaultdict
from datetime import datetime
from math import isfinite, ceil
from statistics import median, mean

HOUR=3600
DAY=24*HOUR
SLOT=300
NUMERIC_ROLES={"supply_temperature","return_temperature","flow","electrical_power","thermal_power","target_supply_temperature","compressor_frequency","requested_compressor_frequency","pump_pwm","humidity","surface_temperature","pressure"}
def finite(x):
    return type(x) in (int,float) and isfinite(x)

def timestamp(row):
    try:
        x=datetime.fromisoformat(row["timestamp"])
        return x.timestamp() if x.utcoffset() is not None else None
    except (ValueError,TypeError,KeyError,OverflowError):
        return None

def cadence(times):
    times=sorted(set(t for t in times if finite(t)))
    gaps=[b-a for a,b in zip(times,times[1:]) if 0<b-a<=6*HOUR]
    if len(gaps)<6:
        return {"distinct_reports":len(times),"gap_count":len(gaps),"status":"collecting","review_age_s":900}
    q=sorted(gaps)[ceil(.9*len(gaps))-1]
    return {"distinct_reports":len(times),"gap_count":len(gaps),"median_gap_s":median(gaps),"p90_gap_s":q,
            "review_age_s":min(7200,max(900,1.5*q)),"status":"observed_cadence"}

def hourly_reports(samples,start):
    """Retain distinct values/timestamps separately from strict five-minute data."""
    records={}
    for stamp in range(start,start+HOUR,SLOT):
        row=samples.get(str(stamp),{})
        at=row.get("captured_at")
        if not finite(at) or not stamp<=at<stamp+SLOT:
            continue
        for key,v in row.get("slow_telemetry",{}).items():
            ts=v.get("timestamp")
            if v.get("status")!="reported" or not finite(ts) or not 0<=at-ts<=7200 or not finite(v.get("value")):
                continue
            r=records.setdefault(key,{"unit":v.get("unit"),"entity_id":v.get("entity_id"),"points":{}})
            if r["unit"]!=v.get("unit") or r["entity_id"]!=v.get("entity_id"):
                continue
            r["points"][str(ts)]=v["value"]
    return records

def flow_distribution(topology,journal,observation,start,epoch=None,*,review=None):
    """Estimate current shares from stable manual history, never from future readings.
    Range is observed share spread, not a statistical confidence interval.
    """
    result={}
    review=review if review is not None else {}
    try:
        since=float(epoch.rsplit(":",1)[1]) if isinstance(epoch,str) and ":" in epoch else start-30*DAY
    except (ValueError,TypeError):
        return result
    if not finite(since) or since>start:
        return result
    for source in topology.get("sources",[]):
        sid=source["id"]
        state=review.setdefault(sid,{"name":source.get("name",sid),"status":"insufficient_evidence"})
        zones=set(source.get("zone_ids",[]))
        src=observation.get("sources",{}).get(sid,{})
        if not zones or src.get("matched_heating_slots")!=12:
            state["status"]="source_topology_or_strict_heating_missing"
            continue
        if not zones<={z["id"] for z in topology.get("zones",[]) if z.get("circuit_control") in ("manual","open")}:
            state["status"]="variable_or_unknown_circuit_control"
            continue
        mids={m["id"] for m in topology.get("manifolds",[]) if m.get("zone_id") in zones}
        circuits=[c for c in topology.get("circuits",[]) if c.get("manifold_id") in mids]
        if not circuits or {c["manifold_id"] for c in circuits}!=mids or any(not c.get("room_id") for c in circuits):
            state["status"]="incomplete_circuit_mapping"
            continue
        rooms={c["room_id"] for c in circuits}
        if any(observation.get("rooms",{}).get(r,{}).get("status")!="observed_heating" or observation["rooms"][r].get("source_id")!=sid for r in rooms):
            state["status"]="source_isolation_or_room_data_missing"
            continue
        current=src.get("hydraulics",{}).get("flow_m3h",{}).get("mean")
        if not finite(current) or current<=0:
            continue
        rows=sorted((timestamp(r),i,r) for i,r in enumerate(journal) if r.get("manifold_id") in mids and timestamp(r) is not None and max(start-30*DAY,since)<=timestamp(r)<start+HOUR)
        # Last adjustment, partial reading, or before snapshot invalidates earlier evidence.
        if any(t>=start for t,_,r in rows):
            state["status"]="manual_observation_this_hour"
            continue
        cutoff=max((t for t,_,r in rows if r.get("phase")!="observation" or not r.get("flows_lmin")),default=start-30*DAY)
        eligible=[(t,r) for t,_,r in rows if t>cutoff and t<start]
        batches=[]
        for t,r in eligible:
            if not batches or t-batches[-1][0]>900:
                batches.append((t,{}))
            batches[-1][1][r["manifold_id"]]=(t,r)
        profiles=[]
        for t,batch in batches:
            if set(batch)!=mids:
                continue
            flows={}
            totals=[]
            for mid,(ts,r) in batch.items():
                ids={c["id"] for c in circuits if c["manifold_id"]==mid}
                f=r.get("flows_lmin",{})
                if not ids<=f.keys() or any(not finite(f[c]) or f[c]<0 for c in ids):
                    break
                flows.update({c:f[c] for c in ids})
                declared=r.get("source_total_m3h")
                if not finite(declared) or declared<=0:
                    break
                totals.append(declared)
            else:
                total=sum(flows.values())
                if total<=0 or max(totals)-min(totals)>.1*mean(totals) or abs(total*.06-mean(totals))>.15*mean(totals):
                    state.update(status="manual_total_mismatch",manual_sum_m3h=total*.06,reported_source_reference_m3h=mean(totals))
                    continue
                profiles.append((t,mean(totals),{c:f/total for c,f in flows.items()}))
        if len(profiles)<2:
            if state["status"]=="insufficient_evidence":state["status"]="need_two_complete_profiles_with_source_total"
            continue
        # A partial/new incompatible observation must not silently reuse old profiles.
        if profiles[-1][0]!=batches[-1][0] or start-profiles[-1][0]>30*DAY:
            state["status"]="latest_manual_profile_incomplete_or_incompatible"
            continue
        recent=profiles[-6:]
        if recent[-1][0]-recent[0][0]<HOUR:
            state["status"]="profiles_too_close"
            continue
        if not min(p[1] for p in recent)*.9<=current<=max(p[1] for p in recent)*1.1:
            state["status"]="current_source_flow_outside_observed_band"
            continue
        shares={c["id"]:[v[c["id"]] for _,_,v in recent] for c in circuits}
        if any(max(v)-min(v)>.05 for v in shares.values()):
            state["status"]="manual_shares_not_stable"
            continue
        dist={}
        for room in sorted(rooms):
            ids=[c["id"] for c in circuits if c["room_id"]==room]
            xs=[sum(v[c] for c in ids) for _,_,v in recent]
            dist[room]={"estimated_lmin":current/.06*mean(xs),"observed_share_min":min(xs),"observed_share_max":max(xs),
                        "share_spread_lmin":current/.06*(max(xs)-min(xs)),
                        "observed_share_range_lmin":[current/.06*min(xs),current/.06*max(xs)]}
        state["status"]="conditional_distribution"
        result[sid]={"status":"conditional_distribution","profiles":len(recent),"last_snapshot":recent[-1][0],
                     "room_names":{r["id"]:r["name"] for r in topology.get("rooms",[]) if r["id"] in rooms},
                     "age_h":(start-recent[-1][0])/HOUR,"source_flow_m3h":current,"rooms":dist,
                     "basis":"manual_share_stability_not_live_measurement","advisory_only":True}
    return result

def summarize(reports):
    reports=sorted(reports,key=lambda r:r["start"])[-168:]
    samples=defaultdict(dict)
    last={}
    distribution={}
    review={}
    for r in reports:
        if r.get("configuration_changed"):
            continue
        epoch=r.get("epoch")
        for key,row in r.get("adaptive_reports",{}).items():
            k=(epoch,key,row.get("entity_id"),row.get("unit"))
            for t,v in row.get("points",{}).items():
                try: ts=float(t)
                except (ValueError,TypeError): continue
                if finite(ts) and finite(v):
                    samples[k][ts]=v
        for sid,v in r.get("adaptive_distribution_review",{}).items():
            review[(epoch,sid)]={**v,"hour":r["start"],"source_id":sid}
        for sid,v in r.get("adaptive_distribution",{}).items():
            distribution[(epoch,sid)]={**v,"source_id":sid,"epoch":epoch,"hour":r["start"]}
        for sid in r.get("thermal_observation",{}).get("sources",{}):
            last[(epoch,sid)]=r["start"]
    end=reports[-1]["start"]+HOUR if reports else 0
    out=[]
    for (epoch,key,entity,unit),points in samples.items():
        if not points: continue
        c=cadence(points)
        ts=max(points)
        out.append({"epoch":epoch,"role_key":key,"entity_id":entity,"unit":unit,
                    "last_report_at":ts,"last_value":points[ts],"age_s":max(0,end-ts),
                    "within_review_age":0<=end-ts<=c["review_age_s"],**c})
    # Independent paired descriptive reports, never power or COP calculations.
    index={(v["epoch"],v["role_key"]):v for v in out}
    comparisons=[]
    for (epoch,key),a in index.items():
        if not key.startswith("sources:") or not key.endswith(":target_supply_temperature"):
            continue
        b=index.get((epoch,key.rsplit(":",1)[0]+":supply_temperature"))
        if b and a["within_review_age"] and b["within_review_age"] and a["unit"]==b["unit"]=="°C" and abs(a["last_report_at"]-b["last_report_at"])<=900 and a["entity_id"]!=b["entity_id"]:
            comparisons.append({"source_id":key.split(":")[1],"epoch":epoch,"target_c":a["last_value"],"supply_c":b["last_value"],"gap_c":a["last_value"]-b["last_value"],"separation_s":abs(a["last_report_at"]-b["last_report_at"]),"basis":"descriptive_report_pair_not_strict_measurement"})
    return {"cadence":out,"comparisons":comparisons,"distribution_review":[v for v in review.values() if v["hour"]==end-HOUR],"distribution":[v for k,v in distribution.items() if v["hour"]==last.get(k)==end-HOUR],
            "advisory_only":True}
