"""Hourly observations and retained-period summaries, independent of HA."""
from collections import Counter
from datetime import datetime
from math import isfinite
from statistics import mean
from copy import deepcopy
from .temperature import comfort_bounds, error_within
from .thermal_response import observed_hour, response_summary
from .room_model import analyze as analyze_room_model
from .room_physics import hourly_context, summarize as summarize_physics
from .adaptive_evidence import hourly_reports, flow_distribution, summarize as summarize_adaptive
from .advanced_context import hourly_context as context_hour, summarize as summarize_context
from .forecast_model import analyze as analyze_forecast
from .source_optimization import hourly_review, summarize as summarize_optimization
from .dynamic_room import hourly as dynamic_hour, summarize as summarize_dynamic

HOUR=3600
SLOT=300
RETENTION=90*24
PERIODS={"24h":24,"7d":168,"30d":720,"all":RETENTION}

def finite(v):
    return type(v) in (int,float) and isfinite(v)

def stats(values, target=None, tolerance=None):
    numbers=[v for v in values if finite(v)]
    result={"count":len(numbers),"expected":12,"mean":mean(numbers) if numbers else None,
            "min":min(numbers) if numbers else None,"max":max(numbers) if numbers else None}
    if finite(target) and (finite(tolerance) or isinstance(tolerance, (tuple,list))):
        lo,hi = tolerance if isinstance(tolerance,(tuple,list)) else (-tolerance,tolerance)
        result.update(target_c=target,tolerance_c=hi if lo==-hi else None,
            comfort_lower_c=lo,comfort_upper_c=hi,
            within=sum(error_within(v-target,tolerance) for v in numbers))
    return result

def stamp(row):
    try:
        dt=datetime.fromisoformat(row["timestamp"])
        return dt.timestamp() if dt.utcoffset() is not None else None
    except (ValueError,TypeError,KeyError,OverflowError):
        return None

def hydraulic_snapshot(topology,journal,start,end):
    """Last manual observation, not an assertion that the valves are unchanged."""
    result={}
    for m in topology.get("manifolds",[]):
        mid=m["id"]
        rows=sorted((r for r in journal if r.get("manifold_id")==mid and stamp(r) is not None and stamp(r)<end),
                    key=stamp)
        if not rows:
            result[mid]={"name":m["name"],"last_manual":None,"events":[]}
            continue
        latest=rows[-1]
        earlier=next((r for r in reversed(rows[:-1]) if stamp(r)<start),None)
        ids={c["id"] for c in topology.get("circuits",[]) if c["manifold_id"]==mid}
        flows={i:latest.get("flows_lmin",{}).get(i) for i in sorted(ids)}
        events=[{"id":r.get("id"),"phase":r["phase"],"timestamp":r["timestamp"],
                 "adjusted_circuit_ids":r.get("adjusted_circuit_ids",[])} for r in rows if stamp(r)>=start]
        changed={}
        if earlier and stamp(latest)>=start:
            for i,v in flows.items():
                old=earlier.get("flows_lmin",{}).get(i)
                if finite(v) and finite(old) and abs(v-old)>1e-9:
                    changed[i]={"before_lmin":old,"after_lmin":v}
        result[mid]={"name":m["name"],"last_manual":{"id":latest.get("id"),"timestamp":latest["timestamp"],
                     "phase":latest["phase"],"flows_lmin":flows,"complete":bool(ids) and all(finite(v) for v in flows.values())},
                     "events":events,"observed_changes":changed}
    return result

def make_report(topology,epoch,start,samples,journal,advice,*,configuration_changed=False):
    """Only samples of this hour/configuration; no interpolation or cumulative-meter sums."""
    end=start+HOUR
    rows=[v for k,v in sorted(samples.items(),key=lambda item:int(item[0])) if start<=int(k)<end]
    rooms={}
    for r in topology.get("rooms",[]):
        rid=r["id"]
        values=[x["rooms"].get(rid) for x in rows]
        rooms[rid]={"name":r["name"],"heating":stats(values,r.get("heating_target_c"),comfort_bounds(r)),
                    "cooling":stats(values,r.get("cooling_target_c"),comfort_bounds(r))}
    owners={r["id"]:r["name"] for key in ("rooms","sources","manifolds") for r in topology.get(key,[])}
    telemetry=[]
    for b in topology.get("telemetry",[]):
        key=":".join(b[k] for k in ("group","owner_id","role"))
        readings=[x["telemetry"].get(key,{}) for x in rows]
        # Never mix two informational meter identities after a non-thermal edit.
        if b["role"] in ("electrical_power","electrical_energy"):
            readings=[r if r.get("entity_id")==b["entity_id"] else {} for r in readings]
        values=[r.get("value") for r in readings if r.get("status")=="reported"]
        telemetry.append({"group":b["group"],"owner_id":b["owner_id"],"owner":owners.get(b["owner_id"],""),
             "role":b["role"],"entity_id":b["entity_id"],"unit":next((r["unit"] for r in readings if r.get("unit")),None),
             "numeric":stats(values),"on":sum(v is True for v in values),"off":sum(v is False for v in values),
             "statuses":dict(Counter(r.get("status","unavailable") for r in readings))})
    modes={s["id"]:{"name":s["name"],"samples":dict(Counter(
        x["modes"].get(s["id"],{}).get("mode") or "unknown" for x in rows))}
        for s in topology.get("sources",[])}
    metrics={}
    for s in topology.get("sources",[]):
        sid=s["id"]
        # Electrical metrics remain informational and cannot mix meter identities
        # inside an otherwise unchanged thermal epoch.
        expected={b["role"]:b["entity_id"] for b in topology.get("telemetry",[])
                  if b["group"]=="sources" and b["owner_id"]==sid}
        def matches(row, role):
            return role in expected and row.get("telemetry",{}).get("sources:"+sid+":"+role,{}).get("entity_id")==expected[role]
        def metric(row,k):
            if k in ("electrical_w","signed_power_ratio") and not matches(row,"electrical_power"):return None
            if k=="signed_power_ratio" and (s.get("power_boundary_confirmed") is not True or not matches(row,"thermal_power")):return None
            return row["metrics"].get(sid,{}).get(k)
        metrics[sid]={"name":s["name"],"electrical_entity_id":expected.get("electrical_power"),
                      **{k:stats([metric(x,k) for x in rows])
            for k in ("delta_t_c","thermal_measured_w","thermal_calculated_w","electrical_w","signed_power_ratio")}}
    diagnostics={}
    for zid,a in advice.items():
        diagnostics[zid]={"name":a["name"],"status":a["status"],"curve_gate":a.get("curve_gate"),
             "coverage":a.get("coverage"),"window_start":a.get("window_start"),"window_end":a.get("window_end"),
             **{k:deepcopy(a[k]) for k in ("weather_diagnostics","relative_observations","adaptive_review","advice_basis","sensor_quality","primary_review","observation_gaps","night_cycle","night_review","legacy_advice","night_settings") if k in a},
             "common_errors_c":a.get("common_errors_c",[]),"outdoor_means_c":a.get("outdoor_means_c",[]),
             "supply_direction":a.get("common_supply_direction") or a.get("supply_candidate"),"supply_pending_adjustment":a.get("supply_pending_adjustment",False),"balance_hours":a.get("balance_hours"),
             "rooms":{rid:{k:deepcopy(v[k]) for k in ("name","direction","mean_error_c","relative_error_c","learning","effect_guard","persistence_guard","supporting_blocks_per_day","night_evidence","review_candidate") if k in v}
                      for rid,v in a.get("rooms",{}).items()},
             "adjustment_effect":{k:deepcopy(v) for k,v in a.get("adjustment_effect",{}).items()
                  if k in ("status","snapshot_id","outcome","room_id","circuit_id","before_error_c","after_error_c","before_relative_error_c","after_relative_error_c","saved_review")}}
    observation=observed_hour(topology,samples,start,changed=configuration_changed)
    hydraulics=hydraulic_snapshot(topology,journal,start,end)
    forecasts=[x["weather_forecast"] for x in rows if isinstance(x.get("weather_forecast"),dict) and finite(x["weather_forecast"].get("issued_at")) and start<=x["weather_forecast"]["issued_at"]<end]
    from ..climate_context import forecast_identity
    forecasts=[f for f in forecasts if f.get("entity_id")==forecast_identity(topology)]
    forecast=max(forecasts,key=lambda x:x["issued_at"]) if forecasts and not configuration_changed else None
    context=context_hour(samples,start) if not configuration_changed else {}
    from ..climate_context import capture_hour
    climate=capture_hour(rows,start) if not configuration_changed else None
    physics=hourly_context(topology,observation,hydraulics,start) if not configuration_changed else {}
    distribution_review={}
    distribution=flow_distribution(topology,journal,observation,start,epoch,review=distribution_review) if not configuration_changed else {}
    from .. import cooling_optimizer,joint_optimizer
    extended={} if configuration_changed else {"cooling":cooling_optimizer.hour(topology,samples,start,thermal_only=True),"joint":joint_optimizer.hour(topology,samples,start,thermal_only=True)}
    return {"start":start,"end":end,"epoch":epoch,"sample_count":len(rows),"expected":12,"hub_extended":extended,"hub_climate":climate,
            "thermal_observation":observation,
            "adaptive_reports":hourly_reports(samples,start) if not configuration_changed else {},
            "advanced_context":context,
            "source_optimization":hourly_review(topology,observation,physics,diagnostics,context,start,hydraulics,thermal_only=True) if not configuration_changed else {},
            "weather_forecast":forecast,
            "adaptive_distribution":distribution,
            "adaptive_distribution_review":distribution_review,
            "dynamic_rooms":dynamic_hour(topology,observation,physics,context,distribution) if not configuration_changed else {},
            "room_physics":physics,
            "configuration_changed":configuration_changed,"rooms":rooms,
            "outdoor":stats([x["rooms"].get("__outdoor__") for x in rows]),
            "telemetry":telemetry,"source_modes":modes,"source_metrics":metrics,
            "hydraulics":hydraulics,"diagnostics":diagnostics,
            "advisory_only":True}

def append_report(reports,report):
    if reports and report["start"]<=reports[-1]["start"]:
        return reports
    cutoff=report["end"]-RETENTION*HOUR
    return [r for r in reports if r["start"]>=cutoff]+[report]

def summary(reports,now):
    end=int(now)//HOUR*HOUR
    result={}
    for key,n in PERIODS.items():
        first=end-n*HOUR
        rows=[r for r in reports if first<=r["start"]<end]
        rooms={}
        statuses=Counter()
        recommendations={}
        telemetry={}
        modes={}
        effects={}
        for r in rows:
            for t in r["telemetry"]:
                k=(r["epoch"],t["group"],t["owner_id"],t["role"],t["unit"],t.get("entity_id"))
                v=telemetry.setdefault(k,{"owner":t["owner"],"role":t["role"],"unit":t["unit"],
                    "count":0,"sum":0.0,"min":None,"max":None,"on":0,"off":0,"expected":0})
                n=t["numeric"]
                v["expected"]+=12
                v["count"]+=n["count"]
                v["sum"]+=(n["mean"] or 0)*n["count"]
                if n["count"]:
                    v["min"]=n["min"] if v["min"] is None else min(v["min"],n["min"])
                    v["max"]=n["max"] if v["max"] is None else max(v["max"],n["max"])
                v["on"]+=t["on"];v["off"]+=t["off"]
            for sid,mode in r["source_modes"].items():
                v=modes.setdefault((r["epoch"],sid),{"name":mode["name"],"samples":Counter()})
                v["samples"].update(mode["samples"])
            for rid,v in r["rooms"].items():
                # Do not mix different targets or sensor configurations.
                for mode in ("heating","cooling"):
                    m=v[mode]
                    k=(rid,mode,r["epoch"])
                    out=rooms.setdefault(k,{"id":rid,"name":v["name"],"mode":mode,
                         "target_c":m.get("target_c"),"tolerance_c":m.get("tolerance_c"),"comfort_lower_c":m.get("comfort_lower_c"),"comfort_upper_c":m.get("comfort_upper_c"),
                         "count":0,"expected":0,"within":0,"sum":0.0,
                         "first":r["start"],"last":r["start"]})
                    out["last"]=r["start"]
                    out["count"]+=m["count"]
                    out["expected"]+=m["expected"]
                    out["within"]+=m.get("within",0)
                    out["sum"]+=(m["mean"] or 0)*m["count"]
            for zid,a in r["diagnostics"].items():
                statuses[a["status"]]+=1
                e=a.get("adjustment_effect",{})
                if e.get("snapshot_id") and e.get("status")=="observed_effect":
                    effects[(r["epoch"],e["snapshot_id"])]=dict(e,zone=a["name"],room=r["rooms"].get(e.get("room_id"),{}).get("name"))
                items=[(rid,v["direction"]) for rid,v in a["rooms"].items() if v["direction"] in ("increase","decrease")]
                if a["supply_direction"]:
                    items.append(("",a["supply_direction"]+("_pending" if a.get("supply_pending_adjustment") else "")))
                for rid,direction in items:
                    basis=a.get("advice_basis","standard")
                    k=(zid,rid,direction,r["epoch"],basis)
                    v=recommendations.setdefault(k,{"zone":a["name"],"room":r["rooms"].get(rid,{}).get("name"),
                        "direction":direction,"basis":basis,"first":r["start"],"last":r["start"],"hours":0})
                    v["last"]=r["start"];v["hours"]+=1
        for v in rooms.values():
            total=v.pop("sum")
            v["mean_c"]=total/v["count"] if v["count"] else None
            v["within_fraction"]=v["within"]/v["count"] if v["count"] and v["target_c"] is not None else None
            v["coverage"]=v["count"]/v["expected"] if v["expected"] else None
        for v in telemetry.values():
            total=v.pop("sum")
            v["mean"]=total/v["count"] if v["count"] else None
        result[key]={"hours":len(rows),"expected_hours":n if key!="all" else (
                        (end-rows[0]["start"])//HOUR if rows else 0),
                     "sample_count":sum(r["sample_count"] for r in rows),"rooms":list(rooms.values()),
                     "diagnostic_statuses":dict(statuses),"recommendations":list(recommendations.values()),
                     "telemetry":list(telemetry.values()),"source_modes":list(modes.values()),
                     "adjustment_effects":list(effects.values()),
                     "manual_events":sum(len(m["events"]) for r in rows for m in r["hydraulics"].values()),
                     "thermal_response":response_summary(rows),
                     "room_model":analyze_room_model(rows,now),
                     "room_physics":summarize_physics(rows,now),
                     "adaptive_evidence":summarize_adaptive(rows),
                     "advanced_context":summarize_context(rows),
                     "weather_predictions":analyze_forecast(rows,now) if key in ("30d","all") else [],
                     "source_optimization":summarize_optimization(rows,thermal_only=True),
                     "dynamic_rooms":summarize_dynamic(rows,now) if key in ("30d","all") else []}
    return result


def hydraulic_history(topology,journal):
    """Compare every logged snapshot with the last one, without imputing flows."""
    result=[]
    for m in topology.get("manifolds",[]):
        mid=m["id"]
        rows=sorted((r for r in journal if r.get("manifold_id")==mid and stamp(r) is not None),key=stamp)
        ids={c["id"]:c for c in topology.get("circuits",[]) if c["manifold_id"]==mid}
        if not rows:
            continue
        latest=rows[-1]
        comparisons=[]
        for r in rows[:-1]:
            values=[]
            for cid,c in ids.items():
                old=r.get("flows_lmin",{}).get(cid)
                now=latest.get("flows_lmin",{}).get(cid)
                values.append({"id":cid,"position":c["position"],"before":old,"current":now,
                               "difference":now-old if finite(now) and finite(old) else None})
            comparisons.append({"id":r.get("id"),"timestamp":r["timestamp"],"phase":r["phase"],"circuits":values,
                                "confirmed_adjustment":r["phase"] in ("after","adjustment")})
        result.append({"name":m["name"],"id":mid,"current_at":latest["timestamp"],"current_phase":latest["phase"],
                       "current":[{"position":c["position"],"value":latest.get("flows_lmin",{}).get(cid)}
                                  for cid,c in ids.items()],
                       "total_previous":len(comparisons),"comparisons":comparisons})
    return result
