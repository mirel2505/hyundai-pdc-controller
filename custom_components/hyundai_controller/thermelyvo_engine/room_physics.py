"""Declared room construction and conservative physics-informed observations.

All areas and properties are explicit declarations, except labelled material
reference choices and the documented SAP air convention. No device writes.
A full-layer storage inventory is not an identified effective thermal mass.
"""
from copy import deepcopy
from math import isfinite, expm1
from statistics import mean, median
from datetime import datetime

HOUR=3600
FIELDS={
    "height_m":(1,20),"heated_floor_m2":(.1,10000),
    "screed_cm":(.1,100),"screed_density":(1,5000),"screed_cp":(1,10000),"screed_lambda":(.005,100),
    "wall_mass_area_m2":(0,10000),"wall_external_area_m2":(0,10000),
    "wall_cm":(.1,200),"wall_density":(1,5000),"wall_cp":(1,10000),"wall_lambda":(.005,100),
    "wall_insulation_cm":(0,200),"wall_insulation_lambda":(.005,10),
    "finish_r_m2k_w":(0,5),"finish_cm":(0,30),"finish_lambda":(.005,100),
    "ceiling_area_m2":(0,10000),"ceiling_u":(.01,20),
    "ceiling_insulation_cm":(0,200),"ceiling_insulation_lambda":(.005,10),
    "ceiling_other_r_m2k_w":(.01,100),
    "floor_insulation_cm":(0,200),"floor_insulation_lambda":(.005,10),
    "window_area_m2":(0,10000),"window_u":(.01,20),
    "ground_area_m2":(0,10000),"ground_u":(.01,20),"ground_temperature_c":(-20,40),
    "air_changes_h":(0,20),"other_outdoor_h_w_k":(0,100000),
}
FLAGS=("envelope_confirmed","allocation_confirmed")
# Reference only: published typical properties, not identification of installed materials.
MATERIALS={
    "screed_reference":{"density":2000,"cp":840,"lambda":1.4,
        "source":"https://doi.org/10.3390/su132413531"},
    "brick_reference":{"density":1800,"cp":880,"lambda":.77,
        "source":"https://www.mdpi.com/1996-1073/16/23/7698"},
}
AIR_RHO=1.0
AIR_CP=1000.0
AIR_SOURCE="https://files.bregroup.com/SAP/SAP%2010.2%20-%2011-04-2023.pdf"
def finite(v):
    return type(v) in (float,int) and isfinite(v)

def configure_room(topology,rid,fields):
    if not isinstance(fields,dict) or not set(fields)<=set(FIELDS)|set(FLAGS):
        raise ValueError("invalid_room_physics")
    data=deepcopy(topology)
    r=next((x for x in data.get("rooms",[]) if x["id"]==rid),None)
    if r is None:
        raise ValueError("invalid_reference")
    v={}
    for k,x in fields.items():
        if x is None:
            continue
        if k in FLAGS:
            if type(x) is not bool:
                raise ValueError("invalid_room_physics")
        elif not finite(x) or not FIELDS[k][0]<=x<=FIELDS[k][1]:
            raise ValueError("invalid_room_physics")
        v[k]=x
    if finite(r.get("area_m2")) and v.get("heated_floor_m2",0)>r["area_m2"]+1e-9:
        raise ValueError("heated_floor_exceeds_area")
    if v.get("wall_external_area_m2",0)>v.get("wall_mass_area_m2",float("inf")):
        raise ValueError("external_area_exceeds_wall_mass")
    if v:
        r["room_physics"]=v
    else:
        r.pop("room_physics",None)
    return data

def inventory(topology,room):
    p=room.get("room_physics",{})
    if not p:
        return None
    area=room.get("area_m2")
    height=p.get("height_m",topology.get("building_details",{}).get("ceiling_height_m"))
    def get(*keys):
        return all(finite(p.get(k)) for k in keys)
    volume=area*height if finite(area) and area>0 and finite(height) and height>0 else None
    caps={}
    if volume is not None:
        caps["air"]=volume*AIR_RHO*AIR_CP/3600
    if get("heated_floor_m2","screed_cm","screed_density","screed_cp") and (not finite(area) or p["heated_floor_m2"]<=area):
        caps["screed"]=p["heated_floor_m2"]*p["screed_cm"]/100*p["screed_density"]*p["screed_cp"]/3600
    if get("wall_mass_area_m2") and p["wall_mass_area_m2"]==0:
        caps["wall"]=0
    elif get("wall_mass_area_m2","wall_cm","wall_density","wall_cp"):
        caps["wall"]=p["wall_mass_area_m2"]*p["wall_cm"]/100*p["wall_density"]*p["wall_cp"]/3600
    conductance={}
    if get("wall_external_area_m2") and p["wall_external_area_m2"]==0:
        conductance["wall"]=0
    elif get("wall_external_area_m2","wall_cm","wall_lambda","wall_insulation_cm") and (p["wall_insulation_cm"]==0 or get("wall_insulation_lambda")):
        # Vertical plane, illustrative internal/external surface resistances.
        r=.13+.04+p["wall_cm"]/100/p["wall_lambda"]
        if p["wall_insulation_cm"]:
            r+=p["wall_insulation_cm"]/100/p["wall_insulation_lambda"]
        conductance["wall"]=p["wall_external_area_m2"]/r
    def layer_r(prefix):
        if get(prefix+"_cm") and p[prefix+"_cm"]==0:
            return 0.
        if get(prefix+"_cm",prefix+"_lambda"):
            return p[prefix+"_cm"]/100/p[prefix+"_lambda"]
        return None
    roof_r=layer_r("ceiling_insulation")
    floor_r=layer_r("floor_insulation")
    ceiling_u=p.get("ceiling_u")
    ceiling_u_basis="declared_equivalent_u" if finite(ceiling_u) else None
    if ceiling_u is None and roof_r is not None and get("ceiling_other_r_m2k_w"):
        ceiling_u=1/(roof_r+p["ceiling_other_r_m2k_w"])
        ceiling_u_basis="declared_layers_with_equivalent_remainder"
    for name in ("ceiling","window","ground"):
        u=ceiling_u if name=="ceiling" else p.get(name+"_u")
        if get(name+"_area_m2") and p[name+"_area_m2"]==0:
            conductance[name]=0
        elif get(name+"_area_m2") and finite(u):
            conductance[name]=p[name+"_area_m2"]*u
    if volume is not None and get("air_changes_h"):
        conductance["ventilation"]=volume*p["air_changes_h"]*AIR_RHO*AIR_CP/3600
    if get("other_outdoor_h_w_k"):
        conductance["other"]=p["other_outdoor_h_w_k"]
    # Outdoor-equivalent ceiling U and ground temperature must be explicitly declared.
    outdoor_keys=("wall","ceiling","window","ventilation","other")
    full= p.get("envelope_confirmed") is True and all(k in conductance for k in (*outdoor_keys,"ground")) and (
        conductance["ground"]==0 or get("ground_temperature_c"))
    outdoor_h=sum(conductance[k] for k in outdoor_keys) if full else None
    solid=sum(caps[k] for k in ("screed","wall") if k in caps)
    total=sum(caps.values()) if set(caps)=={"air","screed","wall"} else None
    finish_r=p.get("finish_r_m2k_w",layer_r("finish"))
    # Full screed thickness resistance is a construction reference, not pipe-to-air R.
    screed_r=p["screed_cm"]/100/p["screed_lambda"] if get("screed_cm","screed_lambda") else None
    # Full-layer diffusion scale d²/alpha is not a measured response delay.
    diffusion_h=p["screed_density"]*p["screed_cp"]*(p["screed_cm"]/100)**2/p["screed_lambda"]/3600 if get("screed_density","screed_cp","screed_cm","screed_lambda") else None
    finish_rc_h=caps["screed"]*finish_r/p["heated_floor_m2"] if "screed" in caps and finite(finish_r) else None
    circuits=[c for c in topology.get("circuits",[]) if c.get("room_id")==room["id"]]
    return {"volume_m3":volume,"capacity_wh_k":caps,"declared_storage_wh_k":total,
            "known_solid_storage_wh_k":solid,"conductance_w_k":conductance,
            "outdoor_h_w_k":outdoor_h,"ground_h_w_k":conductance["ground"] if full else None,
            "ground_temperature_c":p.get("ground_temperature_c"),
            "finish_r_m2k_w":finish_r,"screed_r_m2k_w":screed_r,
            "ceiling_insulation_r_m2k_w":roof_r,"floor_insulation_r_m2k_w":floor_r,
            "ceiling_u":ceiling_u,"ceiling_u_basis":ceiling_u_basis,
            "screed_diffusion_scale_h":diffusion_h,"finish_lumped_scale_h":finish_rc_h,
            "circuit_count":len(circuits),"pipe_length_m":sum(c["length_m"] for c in circuits) if circuits and all(finite(c.get("length_m")) for c in circuits) else None,
            "complete_envelope":bool(full),"allocation_confirmed":p.get("allocation_confirmed") is True,
            "advisory_only":True}

def _stamp(value):
    try:
        dt=datetime.fromisoformat(value)
        return dt.timestamp() if dt.utcoffset() is not None else None
    except (ValueError,TypeError,OverflowError):
        return None

def allocation(topology,observation,hydraulics,start,sid):
    """Approximate source heat split by recently observed manual flow proportions.
    Equal circuit delta-T and unchanged flow proportions are assumptions, not facts.
    """
    s=next((s for s in topology.get("sources",[]) if s["id"]==sid),None)
    if not s or not s.get("zone_ids"):
        return None
    zones=set(s["zone_ids"])
    from .curve_gate import floor_compatible
    if any(not floor_compatible(topology,z) for z in zones):return None
    if any(z.get("circuit_control") not in ("manual","open") for z in topology.get("zones",[]) if z["id"] in zones):
        return None
    if not zones<={z["id"] for z in topology.get("zones",[])}:
        return None
    mids={m["id"] for m in topology.get("manifolds",[]) if m.get("zone_id") in zones}
    if not mids:
        return None
    circuits=[c for c in topology.get("circuits",[]) if c["manifold_id"] in mids]
    if not circuits or any(not c.get("room_id") for c in circuits) or {c["manifold_id"] for c in circuits}!=mids:
        return None
    # Every served room must have isolated evidence for this same source.
    room_ids={c["room_id"] for c in circuits}
    if any(observation.get("rooms",{}).get(r,{}).get("status")!="observed_heating" or observation["rooms"][r].get("source_id")!=sid for r in room_ids):
        return None
    stamps=[]
    room_flows={}
    for mid in mids:
        h=hydraulics.get(mid,{})
        snap=h.get("last_manual") or {}
        ts=_stamp(snap.get("timestamp"))
        if h.get("events") or h.get("observed_changes") or snap.get("complete") is not True or ts is None or not 0<start-ts<=48*HOUR or snap.get("phase") not in ("observation","after","adjustment"):
            return None
        stamps.append(ts)
        for c in circuits:
            if c["manifold_id"]!=mid:
                continue
            f=snap.get("flows_lmin",{}).get(c["id"])
            if not finite(f) or f<0:
                return None
            rid=c["room_id"]
            room_flows[rid]=room_flows.get(rid,0)+f
    if max(stamps)-min(stamps)>900:
        return None
    total=sum(room_flows.values())
    src=observation.get("sources",{}).get(sid,{})
    # Require fully aligned heating-hour hydraulics.
    h=src.get("hydraulics",{})
    if src.get("matched_heating_slots")!=12 or not all(k in h and finite(h[k].get("mean")) for k in ("flow_m3h","delta_t_c","supply_c","return_c")):
        return None
    flow=h["flow_m3h"]["mean"]
    if total<=0 or flow<=0 or abs(total*.06-flow)>.15*flow:
        return None
    # Product of hourly means is not an aligned mean of products. Use per-slot
    # heat calculation retained by the observation (not the marginal means).
    power=src.get("aligned_calculated_heat_w")
    if not finite(power) or power<=0:
        return None
    return {"room_flows_lmin":room_flows,"total_lmin":total,"source_flow_m3h":flow,
            "source_calculated_heat_w":power,"snapshot_at":min(stamps)}

def hourly_context(topology,observation,hydraulics,start):
    out={}
    allocations={}
    for room in topology.get("rooms",[]):
        rid=room["id"]
        inv=inventory(topology,room)
        if inv is None:
            continue
        v=observation.get("rooms",{}).get(rid,{})
        context={"name":room["name"],"inventory":inv,"status":"insufficient_evidence"}
        out[rid]=context
        if v.get("status") not in ("observed_heating","observed_off") or not all(finite(v.get(k)) for k in ("temperature_c","outdoor_c")):
            continue
        context.update(temperature_c=v["temperature_c"],outdoor_c=v["outdoor_c"],regime=v["status"],source_id=v.get("source_id"))
        if inv["complete_envelope"]:
            loss=inv["outdoor_h_w_k"]*(v["temperature_c"]-v["outdoor_c"])
            if inv["ground_h_w_k"]:
                loss+=inv["ground_h_w_k"]*(v["temperature_c"]-inv["ground_temperature_c"])
            context["declared_loss_w"]=loss
        if v["status"]=="observed_off":
            context["status"]="observed_off"
            continue
        sid=v["source_id"]
        if sid not in allocations:
            allocations[sid]=allocation(topology,observation,hydraulics,start,sid)
        a=allocations[sid]
        if a and inv["allocation_confirmed"] and rid in a["room_flows_lmin"]:
            f=a["room_flows_lmin"][rid]
            context.update(status="estimated_room_heat",manual_flow_lmin=f,
                           source_flow_m3h=a["source_flow_m3h"],snapshot_at=a["snapshot_at"],
                           allocated_heat_w=a["source_calculated_heat_w"]*f/a["total_lmin"])
    return out

def _predict(row,fraction,loss_factor):
    """One-hour exact first-order step with constant heat/outdoor/ground.
    Calibrated factors are empirical and not identifiable physical properties.
    """
    inv=row["inventory"]
    c=inv["capacity_wh_k"]["air"]+fraction*inv["known_solid_storage_wh_k"]
    h=loss_factor*(inv["outdoor_h_w_k"]+inv["ground_h_w_k"])
    if c<=0:
        return None
    q=row["allocated_heat_w"]-loss_factor*row["declared_loss_w"]
    return q/c if h<=1e-9 else (q/h)*(-expm1(-h/c))

def _score(rows,f,l):
    return mean(abs(y-_predict(v,f,l)) for v,y in rows)

def summarize(reports,now):
    """Independent holdout for physically constrained candidate; RC3 unchanged."""
    reports=sorted(reports,key=lambda r:r["start"])[-720:]
    last={}
    trends={}
    examples={}
    cooling={}
    off={}
    latest={}
    for report in reports:
        start=report["start"]
        epoch=report.get("epoch")
        flagged={rid for a in report.get("diagnostics",{}).values() for rid in a.get("sensor_quality",{})}
        bad=report.get("configuration_changed") or any(h.get("events") or h.get("observed_changes") for h in report.get("hydraulics",{}).values())
        contexts=report.get("room_physics",{})
        keys={(epoch,rid) for rid in contexts if not bad and rid not in flagged}
        for key in list(last):
            if key not in keys or last[key][0]!=start-HOUR:
                last.pop(key,None)
                off.pop(key,None)
                trends.pop(key,None)
        for rid,v in contexts.items():
            key=(epoch,rid)
            latest[key]=(start,v if key in keys else {k:value for k,value in {**v,"status":"excluded_quality_or_change"}.items() if k not in ("allocated_heat_w","declared_loss_w","manual_flow_lmin","source_flow_m3h","snapshot_at")})
            if key not in keys or v.get("status") not in ("estimated_room_heat","observed_off"):
                last.pop(key,None)
                off.pop(key,None)
                trends.pop(key,None)
                continue
            prev=last.get(key)
            last[key]=(start,v)
            if v["status"]=="observed_off":
                trends.pop(key,None)
                run=off.get(key,0)+1
                off[key]=run
                if run>=7 and prev and prev[1]["status"]=="observed_off":
                    old=prev[1]; gap=(old["temperature_c"]+v["temperature_c"]-old["outdoor_c"]-v["outdoor_c"])/2
                    drop=old["temperature_c"]-v["temperature_c"]
                    if gap>=3 and drop>0 and abs(v["outdoor_c"]-old["outdoor_c"])<=2:
                        cooling.setdefault(key,[]).append(drop/gap)
                continue
            off.pop(key,None)
            if not prev or prev[1]["status"]!="estimated_room_heat" or prev[1].get("source_id")!=v.get("source_id"):
                trends.pop(key,None)
                continue
            old=prev[1]
            # Never train across a newly observed manual distribution snapshot.
            if old.get("snapshot_at")!=v.get("snapshot_at"):
                trends.pop(key,None)
                continue
            trend=trends.get(key)
            delta=v["temperature_c"]-old["temperature_c"]
            trends[key]=delta
            inv=old["inventory"]
            if not inv.get("complete_envelope") or not finite(inv.get("declared_storage_wh_k")) or inv["known_solid_storage_wh_k"]<=0 or not finite(old.get("declared_loss_w")):
                continue
            if trend is not None:
                examples.setdefault((epoch,rid,v["source_id"]),[]).append((start,old,delta,trend))
    result=[]
    for (epoch,rid),(at,v) in latest.items():
        item={"epoch":epoch,"room_id":rid,"room":v["name"],"inventory":v["inventory"],"last_hour":at,
              "last_observation":{k:v[k] for k in ("status","regime","source_id","manual_flow_lmin","source_flow_m3h","snapshot_at","allocated_heat_w","declared_loss_w") if k in v},"advisory_only":True}
        rates=cooling.get((epoch,rid),[])
        if len(rates)>=6:
            item["natural_decay"]={"count":len(rates),"median_normalized_per_h":median(rates),
                "apparent_time_h":1/median(rates),"basis":"observed_after_six_hours_off_not_physical_tau"}
        models=[]
        for (e,r,sid),rows in examples.items():
            if (e,r)!=(epoch,rid):
                continue
            m={"source_id":sid,"eligible_examples":len(rows),"status":"collecting"}
            models.append(m)
            if len(rows)<120 or rows[-1][0]-rows[0][0]<7*24*HOUR:
                continue
            n=len(rows); b1=rows[int(.6*n)][0]; b2=rows[int(.8*n)][0]
            train=[(v,y) for t,v,y,_ in rows if t<b1]
            valid=[(v,y) for t,v,y,_ in rows if b1+7*HOUR<=t<b2]
            test_rows=[(v,y,tr) for t,v,y,tr in rows if t>=b2+7*HOUR]
            test=[(v,y) for v,y,_ in test_rows]
            if len(train)<48 or len(valid)<16 or len(test)<16:
                continue
            bounds={k:(min(q[k] for q,_ in train),max(q[k] for q,_ in train)) for k in ("allocated_heat_w","temperature_c","outdoor_c","declared_loss_w")}
            def in_domain(q):
                return all(lo-1e-9<=q[k]<=hi+1e-9 for k,(lo,hi) in bounds.items())
            original_valid,original_test=len(valid),len(test)
            valid=[(q,y) for q,y in valid if in_domain(q)]
            test_rows=[(q,y,tr) for q,y,tr in test_rows if in_domain(q)]
            test=[(q,y) for q,y,_ in test_rows]
            if len(valid)<max(16,.8*original_valid) or len(test)<max(16,.8*original_test):
                m["status"]="out_of_domain"
                continue
            # Fixed bounded grid, train first; validation selects among best
            # five training candidates, test is never used for selection.
            candidates=sorted((_score(train,f,l),f,l) for f in (.05,.1,.2,.4,.6,.8,1) for l in (.5,.75,1,1.5,2))
            _,f,l=min((_score(valid,f,l),f,l) for _,f,l in candidates[:5])
            mae=_score(test,f,l); persistence=mean(abs(y) for _,y in test)
            trend_mae=mean(abs(y-tr) for _,y,tr in test_rows)
            baseline=min(persistence,trend_mae)
            m.update(test_mae_c=mae,persistence_mae_c=persistence,trend_mae_c=trend_mae,test_count=len(test),
                     effective_storage_fraction_candidate=f,loss_multiplier_candidate=l,
                     status="holdout_passed" if baseline>.02 and mae<=.3 and mae<=.9*baseline else "not_validated")
            if m["status"]=="holdout_passed":
                inv=train[0][0]["inventory"]
                cap=inv["capacity_wh_k"]["air"]+f*inv["known_solid_storage_wh_k"]
                loss=l*(inv["outdoor_h_w_k"]+inv["ground_h_w_k"])
                m["calibrated_reference"]={"effective_storage_wh_k":cap,"effective_loss_w_k":loss,
                    "apparent_model_time_h":cap/loss if loss>0 else None,"basis":"conditional_fitted_model_not_measured"}
            if m["status"]=="holdout_passed" and at==int(now)//HOUR*HOUR-HOUR and v.get("status")=="estimated_room_heat" and v.get("source_id")==sid and finite(v.get("declared_loss_w")):
                # Refuse extrapolation beyond training heat and indoor/outdoor ranges.
                if (epoch,rid) in last and last[(epoch,rid)][0]==at and in_domain(v):
                    delta=_predict(v,f,l)
                    if abs(delta)<=2:
                        m["conditional_next_hour_c"]=v["temperature_c"]+delta
        item["models"]=models
        result.append(item)
    return result
