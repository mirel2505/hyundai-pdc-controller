"""Read-only evidence for persistent supply deficit, curve fit and hybrid scenarios.

No automatic switching, manufacturer-limit inference or claim of optimality.
"""
from collections import defaultdict
from copy import deepcopy
import hashlib
import json
from datetime import datetime
from math import isfinite
from statistics import mean
from .weather_reference import factory_curve
from .equipment_reference import selected_curve_reference
from .capacity_reference import capacity_at
from .room_physics import inventory
from .fuel_economics import modeled_cost

HOUR=3600
def finite(v):
    return type(v) in (float,int) and isfinite(v)

def served_rooms(topology,source):
    zones=set(source.get("zone_ids",[]))
    mids={m["id"] for m in topology.get("manifolds",[]) if m.get("zone_id") in zones}
    circuits=[c for c in topology.get("circuits",[]) if c.get("manifold_id") in mids]
    if not zones or not circuits or {c["manifold_id"] for c in circuits}!=mids or any(not c.get("room_id") for c in circuits):
        return []
    ids={c["room_id"] for c in circuits}
    rooms=[r for r in topology.get("rooms",[]) if r["id"] in ids]
    if {r["id"] for r in rooms}!=ids or any(not finite(r.get("heating_target_c")) for r in rooms):
        return []
    if any(c.get("room_id") in ids and c.get("manifold_id") not in mids for c in topology.get("circuits",[])):
        return []
    return rooms

def hourly_review(topology,observation,physics,diagnostics,context,start,hydraulics=None,*,thermal_only=False):
    result={}
    for s in topology.get("sources",[]):
        sid=s["id"]
        v=observation.get("sources",{}).get(sid,{})
        if not v: continue
        r={"name":s.get("name",sid),"regimes":v.get("regimes",{}),"matched_slots":v.get("matched_heating_slots",0)}
        result[sid]=r
        c=v.get("controller_observations",{}).get("heating",{})
        gap=c.get("target_supply_gap_c",{})
        freq=c.get("frequency_gap_hz",{})
        if gap.get("count",0)>=10 and finite(gap.get("mean")):
            r["target_gap_c"]=gap["mean"]
        if freq.get("count",0)>=10 and finite(freq.get("mean")):
            r["frequency_gap_hz"]=freq["mean"]
        if v.get("matched_heating_slots")==12:
            r["flow_m3h"]=v["hydraulics"]["flow_m3h"]["mean"]
            r["supply_c"]=v["hydraulics"]["supply_c"]["mean"]
            r["delta_t_c"]=v["hydraulics"]["delta_t_c"]["mean"]
            if finite(v.get("aligned_calculated_heat_w")):
                r["heat_kw"]=v["aligned_calculated_heat_w"]/1000
            cap=v.get("capacity_context",{}).get("modes",{}).get("maximum",{})
            if finite(cap.get("thermal_kw")) and cap["thermal_kw"]>0 and finite(r.get("heat_kw")):
                r["lab_capacity_ratio"]=r["heat_kw"]/cap["thermal_kw"]
        r["flow_reference"]=v.get("equipment_flow_review")
        rooms=served_rooms(topology,s)
        if not rooms: continue
        room_ids={q["id"] for q in rooms}
        values=[observation.get("rooms",{}).get(q["id"],{}) for q in rooms]
        if all(x.get("status")=="observed_heating" and x.get("source_id")==sid and finite(x.get("temperature_c")) and finite(x.get("outdoor_c")) for x in values):
            r["room_errors_c"]={q["id"]:x["temperature_c"]-q["heating_target_c"] for q,x in zip(rooms,values)}
            r["outdoor_c"]=mean(x["outdoor_c"] for x in values)
            # Use only already-balanced hours, no pending trial or suspect reading.
            zs=set(s["zone_ids"])
            gate=all(z in diagnostics and diagnostics[z].get("curve_gate")=="near_targets" and not diagnostics[z].get("supply_pending_adjustment") and not diagnostics[z].get("sensor_quality") for z in zs)
            regime={0:"low",1:"high"}.get(s.get("controller_reference",{}).get("curve_regime"))
            if gate and regime and s.get("equipment_profile")=="hyundai_r32_mono_6_be30" and finite(r.get("supply_c")) and all(abs(x)<=.3+1e-9 for x in r["room_errors_c"].values()):
                if not any(context.get(rid,{}).get("window_open",{}).get("open_observed") for rid in room_ids):
                    r["curve_fit_errors"]={str(n):factory_curve(regime,n,r["outdoor_c"])-r["supply_c"] for n in range(1,9) if factory_curve(regime,n,r["outdoor_c"]) is not None}
                    trial=None if thermal_only else curve_trial(topology,s,v,hydraulics or {},start,r["outdoor_c"])
                    if trial:r["curve_trial"]=trial
        # Declared no-gains steady heat-loss scenario, not measured demand.
        inv=[inventory(topology,q) for q in rooms]
        if not all(x and x.get("complete_envelope") for x in inv): continue
        table=s.get("capacity_reference")
        if s.get("source_type")!="heat_pump" or not table: continue
        fuel_costs=[]
        for other in topology.get("sources",[]):
            if other.get("source_type")!="gas" or not set(s["zone_ids"])<=set(other.get("zone_ids",[])): continue
            cost=modeled_cost(other)
            if cost and cost.get("complete") and cost.get("currency")==s.get("currency") and finite(cost.get("amount")) and cost["amount"]>0:
                fuel_costs.append({"source_id":other["id"],"name":other.get("name",other["id"]),"per_kwh":cost["amount"]})
        tariff=None if thermal_only else s.get("tariff")
        if thermal_only:fuel_costs=[]
        grid=[]
        for outdoor in table.get("outdoor_c",[]):
            supply=selected_curve_reference(s,outdoor)
            if supply is None: continue
            cap=capacity_at(s,outdoor,supply)
            if not cap or "maximum" not in cap["modes"] or "normal" not in cap["modes"]: continue
            demand=sum(max(0,x["outdoor_h_w_k"]*(q["heating_target_c"]-outdoor)+(x["ground_h_w_k"]*(q["heating_target_c"]-x["ground_temperature_c"]) if x["ground_h_w_k"] else 0)) for q,x in zip(rooms,inv))/1000
            normal,maximum=cap["modes"]["normal"],cap["modes"]["maximum"]
            hp_cost=tariff/normal["cop"] if finite(tariff) and tariff>=0 else None
            grid.append({"outdoor_c":outdoor,"curve_supply_c":supply,"loss_kw":demand,"max_lab_kw":maximum["thermal_kw"],
                         "margin_kw":maximum["thermal_kw"]-demand,"normal_lab_cop":normal["cop"],
                         "hp_cost":hp_cost,"fuel_costs":fuel_costs})
        if grid:
            r["hybrid_scenario"]={"rows":grid,"currency":s.get("currency"),
                "basis":"declared_steady_loss_and_lab_capacity_no_gains_or_defrost_derating"}
    return result

def curve_trial(topology,source,observation,hydraulics,start,outdoor):
    """Compare only manually declared curves with unchanged other declarations.
    Require complete recent manual circuit profiles and independent measured power.
    """
    number=source.get("controller_reference",{}).get("declared_curve")
    if type(number) is not int or not 1<=number<=8:return None
    measured=observation.get("aligned_measured_heating",{})
    if measured.get("slots")!=12 or not all(finite(measured.get(k)) and measured[k]>0 for k in ("thermal_w","electric_w")):return None
    zones=set(source.get("zone_ids",[]));mids={m["id"] for m in topology.get("manifolds",[]) if m.get("zone_id") in zones}
    if not mids:return None
    flows={}
    for mid in sorted(mids):
        h=hydraulics.get(mid,{})
        snap=h.get("last_manual") or {}
        if snap.get("complete") is not True or h.get("events") or h.get("observed_changes"):return None
        try:
            t=datetime.fromisoformat(snap["timestamp"])
            age=start-t.timestamp() if t.utcoffset() is not None else -1
        except (ValueError,TypeError,KeyError,OverflowError):return None
        if not 0<age<=48*HOUR or snap.get("phase") not in ("observation","after","adjustment"):return None
        if not all(finite(v) and v>=0 for v in snap["flows_lmin"].values()):return None
        flows[mid]=snap["flows_lmin"]
    cfg=deepcopy(topology)
    for s in cfg.get("sources",[]):
        if s["id"]==source["id"]:s.get("controller_reference",{}).pop("declared_curve",None)
    fingerprint=hashlib.sha256(json.dumps([cfg,flows],sort_keys=True,separators=(",",":")).encode()).hexdigest()
    return {"fingerprint":fingerprint,"curve":number,"outdoor_band_start_c":2*int(outdoor//2),**measured}

def compare_trials(rows):
    groups=defaultdict(list)
    for t,v in rows:
        q=v.get("curve_trial")
        if q:groups[q["curve"],q["outdoor_band_start_c"]].append((t,q))
    curves={n for n,b in groups}
    if len(curves)<2:return None
    # Compare only the same weather bands with adequate evidence in every curve.
    bands=sorted({b for n,b in groups if all((c,b) in groups and len(groups[c,b])>=6 and len({t//86400 for t,_ in groups[c,b]})>=2 for c in curves)})
    if len(bands)<2:return None
    scores=[]
    for c in sorted(curves):
        chosen=[(t,q) for b in bands for t,q in groups[c,b]]
        if len(chosen)<24 or len({t//86400 for t,_ in chosen})<3:return None
        ratios=[]
        for b in bands:
            loads=[mean(q["thermal_w"] for _,q in groups[n,b]) for n in curves]
            if min(loads)<=0 or max(loads)>1.15*min(loads):return None
            x=groups[c,b];ratios.append(sum(q["electric_w"] for _,q in x)/sum(q["thermal_w"] for _,q in x))
        scores.append({"curve":c,"sampled_electric_per_heat":mean(ratios),"hours":len(chosen)})
    scores.sort(key=lambda q:q["sampled_electric_per_heat"])
    return {"scores":scores,"weather_bands_c":bands,"best_observed":scores[0] if scores[0]["sampled_electric_per_heat"]<=.95*scores[1]["sampled_electric_per_heat"] else None,
            "basis":"matched_heating_samples_not_full_period_energy_or_proven_optimum"}

def summarize(reports,*,thermal_only=False):
    by=defaultdict(list)
    trials=defaultdict(list)
    for r in sorted(reports,key=lambda r:r["start"]):
        if r.get("configuration_changed") or any(x.get("events") or x.get("observed_changes") for x in r.get("hydraulics",{}).values()):
            continue
        for sid,v in r.get("source_optimization",{}).items():
            by[(r.get("epoch"),sid)].append((r["start"],v))
            if v.get("curve_trial"):trials[(sid,v["curve_trial"]["fingerprint"])].append((r["start"],v))
    results=[]
    for (epoch,sid),rows in by.items():
        t,last=rows[-1]
        item={"epoch":epoch,"source_id":sid,"source":last["name"],"last_hour":t,"findings":[],"advisory_only":True}
        tail=rows[-3:]
        if len(tail)==3 and tail[2][0]-tail[0][0]==2*HOUR and all(x.get("regimes",{}).get("heating")==12 and finite(x.get("target_gap_c")) and x["target_gap_c"]>=2 for _,x in tail):
            item["findings"].append("persistent_supply_deficit")
            item["mean_gap_c"]=mean(x["target_gap_c"] for _,x in tail)
            if all(finite(x.get("frequency_gap_hz")) and x["frequency_gap_hz"]>=5 for _,x in tail):
                item["findings"].append("requested_frequency_not_reached")
            if all(finite(x.get("lab_capacity_ratio")) and x["lab_capacity_ratio"]>=.9 for _,x in tail):
                item["findings"].append("near_or_above_lab_capacity_reference")
            if all((x.get("flow_reference") or {}).get("below",0)>=10 for _,x in tail):
                item["findings"].append("flow_below_documented_reference")
            if all((x.get("flow_reference") or {}).get("above",0)>=10 for _,x in tail):
                item["findings"].append("flow_above_documented_reference")
        fit=[(a,v) for a,v in rows if len(v.get("curve_fit_errors",{}))==8]
        if len(fit)>=24 and len({a//86400 for a,_ in fit})>=3 and max(v["outdoor_c"] for _,v in fit)-min(v["outdoor_c"] for _,v in fit)>=5:
            scores=[]
            for n in range(1,9):
                errors=[v["curve_fit_errors"][str(n)] for _,v in fit]
                scores.append({"curve":n,"mae_c":mean(abs(e) for e in errors),"min_error_c":min(errors)})
            safe=[s for s in scores if s["min_error_c"]>=-.5 and s["mae_c"]<=1]
            item["curve_reference"]={"hours":len(fit),"scores":scores,
                "closest_reference":min(safe,key=lambda s:(s["mae_c"],s["curve"])) if safe else None,
                "basis":"match_previously_balanced_supply_not_proven_optimum"}
        if not thermal_only and last.get("curve_trial"):
            trial=compare_trials(trials[(sid,last["curve_trial"]["fingerprint"])])
            if trial:item["curve_trial_comparison"]=trial
        grid=last.get("hybrid_scenario")
        if grid:
            def brackets(values):
                out=[]
                for (a,x),(b,y) in zip(values,values[1:]):
                    # Only adjacent documented temperature intervals up to 5 C.
                    if 0<b-a<=5 and x*y<=0 and x!=y:
                        out.append([a,b])
                return out
            g=grid["rows"]
            thermal=brackets([(x["outdoor_c"],x["margin_kw"]) for x in g])
            economics=[]
            for fuel in g[0]["fuel_costs"]:
                vals=[(x["outdoor_c"],x["hp_cost"]-fuel["per_kwh"]) for x in g if finite(x["hp_cost"])]
                economics.append({**fuel,"crossing_bands_c":brackets(vals)})
            item["hybrid_scenario"]={**grid,"thermal_crossing_bands_c":thermal,"economic_crossings":[] if thermal_only else economics}
            if thermal_only:
                item["hybrid_scenario"]["rows"]=[{**r,"hp_cost":None,"fuel_costs":[]} for r in grid["rows"]]
        results.append(item)
    return results
