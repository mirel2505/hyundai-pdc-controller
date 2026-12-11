"""RC3: observational room response, conditioned on source and hydraulic evidence.

No physical control, causal attribution, extrapolation or manufacturer defaults.
"""
from collections import Counter
from math import isfinite
from statistics import median, mean
from .equipment_reference import heating_flow_review, controller_context
from .capacity_reference import capacity_at
from .calculations import thermal_power_w
from .topology import temperature_conflicts

HOUR=3600
SLOT=300
EXPECTED=12
MIN_WINDOWS=6
RESPONSE_HOURS=3

def finite(v):
    return type(v) in (int,float) and isfinite(v)

def sample(row,sid,role):
    return row.get("telemetry",{}).get("sources:"+sid+":"+role,{})

def value(row,sid,role,stamp,unit):
    v=sample(row,sid,role)
    t=v.get("timestamp")
    return v.get("value") if v.get("status")=="reported" and v.get("unit")==unit and finite(t) and finite(stamp) and 0<=stamp-t<=900 else None

def regime(row,source,bindings,stamp):
    sid=source["id"]
    m=row.get("modes",{}).get(sid,{})
    mode=m.get("mode") if m.get("status")=="reported" else None
    if "defrost" in bindings:
        d=sample(row,sid,"defrost")
        ts=d.get("timestamp")
        if d.get("status")!="reported" or not finite(ts) or not 0<=stamp-ts<=900 or type(d.get("value")) is not bool:
            return "unknown"
        if d["value"]:
            return "defrost"
        if mode=="defrost":
            return "unknown"
    if mode=="heating" and source.get("source_type")=="heat_pump" and "defrost" not in bindings and "defrost" not in source.get("mode_binding",{}).get("mapping",{}).values():
        return "heating_defrost_unverified"
    return mode if mode in ("heating","cooling","dhw","defrost","standby","off") else "unknown"

def matched_hydraulic(row,sid,stamp):
    roles=("supply_temperature","return_temperature","flow")
    values=[value(row,sid,k,stamp,u) for k,u in zip(roles,("°C","°C","m³/h"))]
    if not all(finite(v) for v in values) or values[2]<=0:
        return None
    times=[sample(row,sid,k)["timestamp"] for k in roles]
    if max(times)-min(times)>300:
        return None
    supply,ret,flow=values
    if supply<=ret:
        return None
    return {"supply_c":supply,"return_c":ret,"delta_t_c":supply-ret,"flow_m3h":flow}

def capture_time(row,slot):
    """Use actual capture time in the slot; old rows cannot prove freshness."""
    at=row.get("captured_at")
    return at if finite(at) and slot<=at<slot+SLOT else None

def observed_hour(topology,rows,start,*,changed=False):
    """Use only actually observed slot snapshots, not hourly marginal averages."""
    slots=list(range(start,start+HOUR,SLOT))
    sources={s["id"]:s for s in topology.get("sources",[])}
    roles={sid:{b["role"] for b in topology.get("telemetry",[]) if b["group"]=="sources" and b["owner_id"]==sid} for sid in sources}
    regimes={sid:Counter() for sid in sources}
    matched={sid:[] for sid in sources}
    for t in slots:
        row=rows.get(str(t),{})
        at=capture_time(row,t)
        for sid,source in sources.items():
            state=regime(row,source,roles[sid],at) if at is not None else "unknown"
            regimes[sid][state]+=1
            hydraulic=matched_hydraulic(row,sid,at) if state=="heating" else None
            if hydraulic:
                matched[sid].append(hydraulic)
    result={"version":1,"sources":{sid:{"name":s.get("name",sid),"regimes":dict(regimes[sid]),
        "matched_heating_slots":len(matched[sid]),
        "hydraulics":{k:{"mean":mean(v[k] for v in matched[sid]),"min":min(v[k] for v in matched[sid]),"max":max(v[k] for v in matched[sid])}
                      for k in ("supply_c","return_c","delta_t_c","flow_m3h")} if matched[sid] else {}} for sid,s in sources.items()},"rooms":{}}
    daylight=[rows.get(str(t),{}).get("daylight") if capture_time(rows.get(str(t),{}),t) is not None else None for t in slots]
    result["daylight"]=daylight[0] if daylight[0] in ("day","night") and all(v==daylight[0] for v in daylight) else None
    for sid,source in sources.items():
        powers=[thermal_power_w(v["flow_m3h"],v["supply_c"],v["return_c"],source.get("density_kg_m3"),source.get("cp_j_kgk")) for v in matched[sid]]
        if len(powers)==EXPECTED and all(finite(v) and v>0 for v in powers):
            result["sources"][sid]["aligned_calculated_heat_w"]=mean(powers)
        # Independent paired measured power only, on a confirmed measurement boundary.
        bindings=[b for b in topology.get("telemetry",[]) if b.get("group")=="sources" and b.get("owner_id")==sid and b.get("role") in ("thermal_power","electrical_power")]
        ids=[b.get("entity_id") for b in bindings]
        all_bindings=topology.get("telemetry",[])
        if source.get("power_boundary_confirmed") is True and len(ids)==2 and len(set(ids))==2 and all(isinstance(e,str) and sum(b.get("entity_id")==e for b in all_bindings)==1 for e in ids):
            paired=[]
            expected={b["role"]:b["entity_id"] for b in bindings}
            for stamp in slots:
                row=rows.get(str(stamp),{});at=capture_time(row,stamp)
                if at is None or regime(row,source,roles[sid],at)!="heating":continue
                if any(sample(row,sid,role).get("entity_id")!=entity for role,entity in expected.items()):continue
                q=value(row,sid,"thermal_power",at,"W");e=value(row,sid,"electrical_power",at,"W")
                if finite(q) and finite(e) and q>0 and e>0 and abs(sample(row,sid,"thermal_power")["timestamp"]-sample(row,sid,"electrical_power")["timestamp"])<=300:
                    paired.append((q,e))
            if len(paired)==EXPECTED:
                result["sources"][sid]["aligned_measured_heating"]={"thermal_w":mean(q for q,e in paired),"electric_w":mean(e for q,e in paired),"slots":EXPECTED}
        # Keep actuator telemetry separate from a proven cause. Requested and actual
        # frequency, target and actual supply must be fresh and time-aligned.
        comparisons={"target_supply_gap_c":[],"frequency_gap_hz":[],"pump_pwm_pct":[]}
        aux=Counter()
        pwm_pairs={}
        for stamp in slots:
            row=rows.get(str(stamp),{})
            at=capture_time(row,stamp)
            if at is None:
                continue
            if regime(row,source,roles[sid],at)=="heating":
                for name,pair,unit in (
                        ("target_supply_gap_c",("target_supply_temperature","supply_temperature"),"°C"),
                        ("frequency_gap_hz",("requested_compressor_frequency","compressor_frequency"),"Hz")):
                    values=[value(row,sid,k,at,unit) for k in pair]
                    if all(finite(v) for v in values) and abs(sample(row,sid,pair[0])["timestamp"]-sample(row,sid,pair[1])["timestamp"])<=300:
                        comparisons[name].append(values[0]-values[1])
                pwm=value(row,sid,"pump_pwm",at,"%")
                if finite(pwm) and 0<=pwm<=100:
                    comparisons["pump_pwm_pct"].append(pwm)
                    flow=value(row,sid,"flow",at,"m³/h")
                    if finite(flow) and flow>0 and abs(sample(row,sid,"pump_pwm")["timestamp"]-sample(row,sid,"flow")["timestamp"])<=300:
                        band=min(90,int(pwm//10)*10)
                        pwm_pairs.setdefault(band,[]).append(flow)
            request=sample(row,sid,"auxiliary_heat_request")
            ts=request.get("timestamp")
            if request.get("status")=="reported" and finite(ts) and 0<=at-ts<=900 and type(request.get("value")) is bool:
                aux["requested" if request["value"] else "not_requested"]+=1
        outdoor=[rows.get(str(stamp),{}).get("rooms",{}).get("__outdoor__") for stamp in slots]
        outdoor=[v for v in outdoor if finite(v)]
        context=controller_context(source,mean(outdoor) if len(outdoor)>=11 else None)
        if context is not None:
            result["sources"][sid]["controller_context"]=context
        # Compare reference grid at the observed mean supply and outdoor only
        # for a complete aligned heating hour. Never infer actual thermal power.
        if len(outdoor)>=11 and len(matched[sid])==EXPECTED:
            cap=capacity_at(source,mean(outdoor),mean(v["supply_c"] for v in matched[sid]))
            if cap is not None:
                result["sources"][sid]["capacity_context"]=cap
        result["sources"][sid]["controller_observations"]={
            "heating":{k:{"count":len(v),"mean":mean(v),"min":min(v),"max":max(v)} for k,v in comparisons.items() if v},
            "auxiliary_request_samples":dict(aux),
            "pwm_flow_bands":{str(k):{"count":len(v),"mean_flow_m3h":mean(v),"min":min(v),"max":max(v)} for k,v in pwm_pairs.items()},
        }
        review=heating_flow_review(source,[v["flow_m3h"] for v in matched[sid]])
        if review is not None:
            result["sources"][sid]["equipment_flow_review"]=review
    conflicts=temperature_conflicts(topology)
    mids={m["id"]:m.get("zone_id") for m in topology.get("manifolds",[])}
    for room in topology.get("rooms",[]):
        rid=room["id"]
        sensors=[b["entity_id"] for b in topology.get("bindings",[]) if b["room_id"]==rid]
        zones={mids.get(c["manifold_id"]) for c in topology.get("circuits",[]) if c.get("room_id")==rid}
        terminal_zone=room.get("hub_terminal",{}).get("zone_id")
        if terminal_zone in {z["id"] for z in topology["zones"]}:zones.add(terminal_zone)
        relevant=[sid for sid,s in sources.items() if zones & set(s.get("zone_ids",[]))]
        readings={}
        for sensor in sorted(set(sensors)):
            timestamps=sorted({v for t in slots if (at:=capture_time(rows.get(str(t),{}),t)) is not None
                               and finite(v:=rows.get(str(t),{}).get("room_report_times",{}).get(rid,{}).get(sensor))
                               and 0<=at-v<=7200})
            readings[sensor]={"reports":timestamps}
        temps=[rows.get(str(t),{}).get("rooms",{}).get(rid) for t in slots]
        outdoor=[rows.get(str(t),{}).get("rooms",{}).get("__outdoor__") for t in slots]
        fresh=bool(sensors) and len(set(sensors))==len(sensors) and all(any(start<=v<start+HOUR for v in x["reports"]) for x in readings.values())
        r={"name":room.get("name",rid),"report_times":readings,"status":"insufficient_evidence","sensor_conflict":rid in conflicts}
        result["rooms"][rid]=r
        if changed or rid in conflicts or not fresh or sum(finite(v) for v in temps)<11 or sum(finite(v) for v in outdoor)<11 or not relevant or None in zones or len(zones)!=1:
            continue
        # Unknown source assignment or overlapping source topology cannot prove isolation.
        if any(not s.get("zone_ids") for s in sources.values()):
            continue
        active=[sid for sid in relevant if regimes[sid]["heating"]==EXPECTED and len(matched[sid])==EXPECTED]
        off=[sid for sid in relevant if regimes[sid]["off"]==EXPECTED and all(value(rows.get(str(t),{}),sid,"flow",capture_time(rows.get(str(t),{}),t),"m³/h")==0 for t in slots)]
        if len(active)==1 and set(active+off)==set(relevant):
            sid=active[0]
            r.update(status="observed_heating",source_id=sid,hydraulics={k:mean(v[k] for v in matched[sid]) for k in matched[sid][0]})
            context=controller_context(sources[sid],mean(v for v in outdoor if finite(v)))
            if context is not None:
                r["controller_context"]=context
        elif not active and set(off)==set(relevant):
            r.update(status="observed_off",source_id=None)
        else:
            continue
        r.update(temperature_c=mean(v for v in temps if finite(v)),outdoor_c=mean(v for v in outdoor if finite(v)))
    return result

def response_summary(reports):
    """Non-overlapping 3-hour observed changes, never cross epochs or logged events.

    Each estimate uses four hourly room means. It is not a thermal time constant,
    a causal model or a prediction. No retrospective data is manufactured.
    """
    sources={}
    cadence={}
    rooms={}
    windows={}
    last_used={}
    previous={}
    ordered=sorted(reports,key=lambda r:r["start"])
    for report in ordered:
        epoch=report.get("epoch")
        observation=report.get("thermal_observation",{})
        if observation.get("version")!=1 or report.get("configuration_changed"):
            previous.clear()
            continue
        for sid,v in observation.get("sources",{}).items():
            entry=sources.setdefault((epoch,sid),{"name":v["name"],"regimes":Counter(),"matched_heating_slots":0})
            entry["regimes"].update(v["regimes"])
            entry["matched_heating_slots"]+=v["matched_heating_slots"]
            if v.get("controller_context") is not None:
                entry["latest_controller_context"]=v["controller_context"]
            if v.get("capacity_context") is not None:
                entry["latest_capacity_context"]=v["capacity_context"]
                entry["latest_capacity_at"]=report["start"]
            control=v.get("controller_observations",{})
            observed=entry.setdefault("controller_observations",{"heating":{},"auxiliary_request_samples":Counter()})
            observed["auxiliary_request_samples"].update(control.get("auxiliary_request_samples",{}))
            for k,x in control.get("pwm_flow_bands",{}).items():
                b=observed.setdefault("pwm_flow_bands",{}).setdefault(k,{"count":0,"sum":0.0,"min":x["min"],"max":x["max"]})
                b["count"]+=x["count"]
                b["sum"]+=x["mean_flow_m3h"]*x["count"]
                b["min"]=min(b["min"],x["min"])
                b["max"]=max(b["max"],x["max"])
            for k,x in control.get("heating",{}).items():
                metric=observed["heating"].setdefault(k,{"count":0,"sum":0.0,"min":x["min"],"max":x["max"]})
                metric["count"]+=x["count"]
                metric["sum"]+=x["mean"]*x["count"]
                metric["min"]=min(metric["min"],x["min"])
                metric["max"]=max(metric["max"],x["max"])
            q=v.get("equipment_flow_review")
            if q:
                eq=entry.setdefault("equipment_flow_review",{"model":q["model"],"range_m3h":q["range_m3h"],"matched_slots":0,"below":0,"above":0,"within":0})
                for k in ("matched_slots","below","above","within"):
                    eq[k]+=q[k]
        has_event=any(v.get("events") or v.get("observed_changes") for v in report.get("hydraulics",{}).values())
        flagged={rid for a in report.get("diagnostics",{}).values() for rid in a.get("sensor_quality",{})}
        for rid,v in observation.get("rooms",{}).items():
            key=(epoch,rid)
            for entity,record in v.get("report_times",{}).items():
                c=cadence.setdefault((epoch,rid,entity),{"room":v["name"],"entity_id":entity,"reports":set()})
                c["reports"].update(t for t in record.get("reports",[]) if finite(t))
            if has_event or rid in flagged or v.get("status") not in ("observed_heating","observed_off"):
                previous.pop(key,None)
                continue
            context=(v["status"],v.get("source_id"))
            seq=previous.setdefault(key,[])
            if seq and (seq[-1][0]+HOUR!=report["start"] or seq[-1][1]!=context):
                seq.clear()
            seq.append((report["start"],context,v))
            if len(seq)<RESPONSE_HOURS+1:
                continue
            seq[:]=seq[-(RESPONSE_HOURS+1):]
            first=seq[0][0]
            if first<=last_used.get(key,-1):
                continue
            # Keep exposure contexts separate; no claim that circuit settings
            # or unobserved gains remained constant.
            obs=[x[2] for x in seq]
            out=mean(x["outdoor_c"] for x in obs[:-1])
            supply=mean(x["hydraulics"]["supply_c"] for x in obs[:-1]) if context[0]=="observed_heating" else None
            flow=mean(x["hydraulics"]["flow_m3h"] for x in obs[:-1]) if supply is not None else None
            # Require stable exposure across each three-hour interval.
            if max(x["outdoor_c"] for x in obs)-min(x["outdoor_c"] for x in obs)>2:
                continue
            if supply is not None and (max(x["hydraulics"]["supply_c"] for x in obs)-min(x["hydraulics"]["supply_c"] for x in obs)>2 or max(x["hydraulics"]["flow_m3h"] for x in obs)-min(x["hydraulics"]["flow_m3h"] for x in obs)>.25):
                continue
            bucket=(epoch,rid,*context,5*int(out//5),5*int(supply//5) if supply is not None else None,int(flow//.25)*.25 if flow is not None else None)
            entry=windows.setdefault(bucket,{"room":v["name"],"room_id":rid,"epoch":epoch,"regime":context[0],"source_id":context[1],"outdoor_band_start_c":bucket[-3],"supply_band_start_c":bucket[-2],"flow_band_start_m3h":bucket[-1],"rates":[]})
            entry["rates"].append((obs[-1]["temperature_c"]-obs[0]["temperature_c"])/RESPONSE_HOURS)
            last_used[key]=seq[-1][0]
    for v in windows.values():
        rates=v.pop("rates")
        v.update(windows=len(rates),median_rate_c_h=median(rates),min_rate_c_h=min(rates),max_rate_c_h=max(rates),status="observed_pattern" if len(rates)>=MIN_WINDOWS else "collecting",advisory_only=True)
    for v in cadence.values():
        times=sorted(v.pop("reports"))
        gaps=[b-a for a,b in zip(times,times[1:]) if 0<b-a<=86400]
        v.update(distinct_reports=len(times),observed_gap_count=len(gaps),median_observed_gap_min=median(gaps)/60 if len(gaps)>=5 else None)
    for source in sources.values():
        for b in source.get("controller_observations",{}).get("pwm_flow_bands",{}).values():
            b["mean_flow_m3h"]=b.pop("sum")/b["count"]
        for metric in source.get("controller_observations",{}).get("heating",{}).values():
            metric["mean"]=metric.pop("sum")/metric["count"]
    return {"sources":list(sources.values()),"room_responses":list(windows.values()),"sensor_cadence":list(cadence.values()),"advisory_only":True}
