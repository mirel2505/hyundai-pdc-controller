"""Conditional comfort forecasts and tariff comparisons, never device commands.

The weather model predicts unchanged observed behavior, not a counterfactual
temperature after changing a setpoint. MAE is a descriptive error, not a
confidence interval. A cheaper hour is not a recommendation to stop heating.
"""
from .climate_context import forecast_identity
from datetime import datetime, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from math import isfinite
from .thermelyvo_engine.temperature import comfort_bounds, error_within
from .thermelyvo_engine.temperature_reader import read_rooms
from .thermelyvo_engine.topology import temperature_conflicts
from .thermelyvo_engine.universal_emitters import membership
from .thermelyvo_engine.const import DOMAIN
from . import tariff_scenarios
from homeassistant.util import dt as dt_util

HOUR=3600

def finite(v):
    return type(v) in (int,float) and isfinite(v)

def assess(topology, rooms, forecasts, epoch, now):
    """Filter current-epoch held-out predictions and screen each linked room."""
    conflicts=temperature_conflicts(topology)
    current_hour=int(now)//HOUR*HOUR
    forecast_entity=forecast_identity(topology)
    rows={}
    for room in topology["rooms"]:
        rid=room["id"];target=room.get("heating_target_c")
        if not finite(target):continue
        row=rows[rid]={"status":"collecting","room":room["name"],"target_c":target,"advisory_only":True,"horizons":[]}
        live=rooms.get(rid,{});readings=live.get("readings",[])
        if rid in conflicts or not readings or any(x.get("status")!="reported" or not finite(x.get("age_seconds")) or not 0<=x["age_seconds"]<=900 for x in readings):
            row["status"]="room_data_missing";continue
        current=live.get("heating",{}).get("temperature_c")
        if not finite(current):
            row["status"]="room_data_missing";continue
        row["current_c"]=current
        if not forecast_entity:
            row["status"]="configure_forecast";continue
        lower,upper=comfort_bounds(room)
        row["current_outside_target"]=not error_within(current-target,(lower,upper))
        for f in forecasts:
            if f.get("room_id")!=rid or f.get("epoch")!=epoch or f.get("weather_entity")!=forecast_entity or f.get("status")!="holdout_passed":continue
            h=f.get("horizon_h");at=f.get("target_hour_start");issued=f.get("issued_from_hour")
            err=f.get("test",{}).get("mae_c");pred=f.get("conditional_temperature_c")
            if type(h) is not int or h not in (1,3,6,12,24) or issued!=current_hour-HOUR or at!=issued+h*HOUR or at<current_hour or not finite(err) or not 0<=err<=.3 or not finite(pred):continue
            # One MAE margin is a sensitivity screen only, not a probability.
            lo,hi=pred-err,pred+err
            status=("cold_risk" if lo<target+lower-1e-9 else "warm_risk" if hi>target+upper+1e-9 else "within_screen")
            if lo<target+lower-1e-9 and hi>target+upper+1e-9:status="both_risks"
            row["horizons"].append({"horizon_h":h,"at":at,"temperature_c":pred,"test_mae_c":err,"status":status})
        if row["horizons"]:
            row["horizons"].sort(key=lambda x:x["horizon_h"])
            row["status"]="screened"
    return rows

def tariff_hours(hass,source,now):
    """Cost of an identical hypothetical 1 kWh spread evenly over each hour.

    Use UTC minutes and HA local time for DST-safe day/night prices.
    Dynamic current-only sensors do not supply a future price schedule.
    """
    plan=source.get("hub_tariff",{})
    if plan.get("mode")=="dynamic":return {"status":"future_tariff_unavailable","hours":[]}
    start=(int(now.timestamp())//HOUR+1)*HOUR
    try:
        if not plan:
            rate=tariff_scenarios.current(hass,source,now)
            if rate["status"]!="current":raise ValueError("unconfigured")
            args=("fixed",rate["currency"],rate["price"],rate["price"],0,0,"UTC")
        else:
            if plan.get("mode")!="day_night" or source.get("tariff") is not None:raise ValueError("conflict")
            day=tariff_scenarios.minute(plan["day_start"]);night=tariff_scenarios.minute(plan["night_start"])
            if day==night:raise ValueError("invalid_schedule")
            args=("day_night",tariff_scenarios.currency(plan["currency"]),tariff_scenarios.price(plan["day_price"]),tariff_scenarios.price(plan["night_price"]),day,night,hass.config.time_zone)
        hours=_schedule(start,*args)
    except (ValueError,TypeError,KeyError,OverflowError,ZoneInfoNotFoundError):
        return {"status":"tariff_not_configured","hours":[]}
    cheapest=min(r[1] for r in hours)
    return {"status":"scheduled_scenario","hours":[{"start":at,"amount":amount,"currency":cur} for at,amount,cur in hours],
            "cheapest_starts":[r[0] for r in hours if abs(r[1]-cheapest)<1e-9],
            "difference_per_kwh":max(r[1] for r in hours)-cheapest,"basis":"same_electrical_energy_not_same_heat"}

@lru_cache(maxsize=128)
def _schedule(start,mode,cur,day_price,night_price,day,night,tzname):
    tz=ZoneInfo(tzname)
    rows=[]
    for h in range(24):
        at=start+h*HOUR
        if mode=="fixed":amount=day_price
        else:
            count=0
            for m in range(60):
                dt=datetime.fromtimestamp(at+m*60,timezone.utc).astimezone(tz)
                minute=dt.hour*60+dt.minute
                count+=day<=minute<night if day<night else minute>=day or minute<night
            amount=(day_price*count+night_price*(60-count))/60
        rows.append((at,amount,cur))
    return tuple(rows)

def snapshot(hass,entry,topology,solar=None):
    """Use only the last analyzed current-epoch forecast, never fit on a WS poll."""
    runtime=hass.data.get(DOMAIN,{})
    history=runtime.get("histories",{}).get(entry.entry_id)
    monitor=runtime.get("intelligence_monitors",{}).get(entry.entry_id)
    now=dt_util.utcnow()
    epoch=None
    if history and not history.save_failed and history.configuration_hash==history.fingerprint(topology) and finite(history.configuration_since):
        epoch=f"{history.configuration_hash}:{history.configuration_since}"
    cached=getattr(monitor,"hub_forecast_cache",None) if monitor and not monitor.save_failed else None
    current_hour=int(now.timestamp())//HOUR*HOUR
    forecasts=cached["forecasts"] if epoch and cached and cached.get("epoch")==epoch and cached.get("hour")==current_hour else []
    rooms=assess(topology,read_rooms(hass,topology),forecasts,epoch,now.timestamp())
    members=membership(topology)
    sources={}
    for source in topology["sources"]:
        if source["source_type"] not in ("heat_pump","electric"):continue
        zones=set(source.get("zone_ids",[]))
        served=[rid for rid,assigned in members.items() if assigned&zones]
        mids={m["id"] for m in topology["manifolds"] if m["zone_id"] in zones}
        missing=not served or any(rid not in rooms or len(members[rid])!=1 or not members[rid]<=zones for rid in served) or any(not members.get(rid) for rid in rooms) or any(not c.get("room_id") for c in topology["circuits"] if c["manifold_id"] in mids)
        served=[rid for rid in served if rid in rooms]
        data=[rooms[rid] for rid in served]
        # Forecasts do not establish safe heat shifting, even if all are within screen.
        status="room_mapping_incomplete" if missing else "forecast_incomplete" if any(r["status"]!="screened" for r in data) else "comfort_risk" if any(r.get("current_outside_target") for r in data) or any(h["status"]!="within_screen" for r in data for h in r["horizons"]) else "no_risk_in_available_horizons"
        sources[source["id"]]={"status":status,"rooms":served,"advisory_only":True,"shift_authorized":False,"tariff_schedule":tariff_hours(hass,source,now)}
    from copy import deepcopy
    from .supply_optimizer import compare
    from .thermelyvo_engine.telemetry_reader import read_telemetry
    from .thermelyvo_engine.hybrid_evidence import read_modes
    supply_cache=getattr(monitor,"hub_supply_cache",None) if monitor and not monitor.save_failed else None
    optimization={}
    if supply_cache and epoch and supply_cache.get("epoch")==epoch and supply_cache.get("hour")==current_hour:
        telemetry=read_telemetry(hass,topology,max_age=300);modes=read_modes(hass,topology,now.timestamp())
        for s in topology["sources"]:
            sid=s["id"];raw=supply_cache["sources"].get(sid)
            if not raw:continue
            row=deepcopy(raw)
            if row["status"]=="validated_association":
                obs={q["role"]:q for q in telemetry if q["group"]=="sources" and q["owner_id"]==sid and q["status"]=="reported"}
                actual=obs.get("supply_temperature",{}).get("value");flow=obs.get("flow",{}).get("value")
                mode=modes.get(sid,{})
                live_ok=all(rid in rooms and finite(rooms[rid].get("current_c")) and abs(rooms[rid]["current_c"]-temp)<=.3 for rid,temp in row["initial_rooms"].items())
                for other in row.get("competing_ids",[]):
                    mode_other=modes.get(other,{})
                    flows=[q for q in telemetry if q["group"]=="sources" and q["owner_id"]==other and q["role"]=="flow"]
                    if mode_other.get("status")!="reported" or mode_other.get("mode")!="off" or len(flows)!=1 or flows[0].get("status")!="reported" or flows[0].get("value")!=0:live_ok=False
                if (not live_ok or mode.get("status")!="reported" or mode.get("mode")!="heating" or not finite(actual) or abs(actual-row["baseline_supply_c"])>1 or not finite(flow) or abs(flow-row["baseline_flow_m3h"])>.1*row["baseline_flow_m3h"] or obs.get("defrost",{}).get("value") is True or (s["source_type"]=="heat_pump" and "defrost" not in obs and "defrost" not in s.get("mode_binding",{}).get("mapping",{}).values())):
                    row.update(status="current_regime_changed",scenarios=[],alternatives=[])
                else:
                    # Forecast exposure begins at the current hour, not next hour.
                    # Use exact local minute pricing, reject dynamic future prices.
                    rates=None
                    if s["source_type"]=="heat_pump" and s.get("hub_tariff",{}).get("mode")!="dynamic":
                        scheduled=tariff_hours(hass,s,datetime.fromtimestamp(current_hour-HOUR,timezone.utc))
                        if scheduled["status"]=="scheduled_scenario":rates=scheduled["hours"][:3]
                    row=compare(row,rates,(solar or {}).get(sid),s.get("hub_export_price"))
            row.pop("alternatives",None)
            optimization[sid]=row
    from . import cooling_optimizer,joint_optimizer
    cache=getattr(monitor,"hub_extended_cache",None) if monitor and not monitor.save_failed else None
    if not epoch or not cache or cache.get("epoch")!=epoch or cache.get("hour")!=current_hour:cache={}
    cooling=cooling_optimizer.live(hass,topology,deepcopy(cache.get("cooling",{})),now.timestamp())
    joint=joint_optimizer.live(hass,topology,deepcopy(cache.get("joint",{})),now.timestamp())
    for sid,row in cooling.items():
        source=next(s for s in topology["sources"] if s["id"]==sid)
        if row["status"]!="validated_association":continue
        rates=tariff_hours(hass,source,datetime.fromtimestamp(current_hour-HOUR,timezone.utc))
        # Use the same three-hour comparison only with validated electrical model.
        if rates["status"]=="scheduled_scenario":
            rates=rates["hours"][:3]
            for sc in row["scenarios"]:
                e=sc.get("kwh_by_hour")
                if e and len(e)==3:sc.update(cost=sum(k*r["amount"] for k,r in zip(e,rates)),currency=rates[0]["currency"])
            base=next(q for q in row["scenarios"] if q["name"]=="baseline")
            eligible=[q for q in row["scenarios"] if q["all_comfort"] and "cost" in q and (not finite(base.get("target_mae_c")) or finite(q.get("target_mae_c")) and q["target_mae_c"]<=base["target_mae_c"]+.05) and all(abs(v["temperature_c"]-base["steps"][-1]["rooms"][rid]["temperature_c"])<=.1 for rid,v in q["steps"][-1]["rooms"].items())]
            margin=row.get("power_margin_w")
            if eligible and base["all_comfort"] and "cost" in base and finite(margin):
                best=min(eligible,key=lambda q:q["cost"])
                if base["cost"]-best["cost"]>2*margin/1000*sum(abs(r["amount"]) for r in rates):row["economic_candidate"]=best["name"]
        constant=[q for q in row["scenarios"] if q["all_comfort"] and len({h["supply_c"] for h in q["steps"]})==1]
        if constant:row["highest_supported_cooling_supply_c"]=max(q["steps"][0]["supply_c"] for q in constant)
    for row in joint.values():
        if row["status"]!="validated_association" or any(k not in ("electric","heat_pump") for k in row["types"]):continue
        rates=[]
        for sid in row["source_ids"]:
            source=next(s for s in topology["sources"] if s["id"]==sid)
            schedule=tariff_hours(hass,source,datetime.fromtimestamp(current_hour-HOUR,timezone.utc))
            if schedule["status"]!="scheduled_scenario":break
            rates.append(schedule["hours"][:3])
        if len(rates)!=len(row["source_ids"]) or len({r["currency"] for seq in rates for r in seq})!=1:continue
        for q in row["scenarios"]:
            if not q.get("electrical_kwh_by_hour"):continue
            q["cost"]=sum(w*rates[i][h]["amount"] for h,step in enumerate(q["electrical_kwh_by_hour"]) for i,w in enumerate(step))
            q["cost_margin"]=sum(w*abs(rates[i][h]["amount"]) for h,step in enumerate(q["electrical_margin_by_hour"]) for i,w in enumerate(step))
            q["currency"]=rates[0][0]["currency"]
        base=next(q for q in row["scenarios"] if q["name"]=="baseline")
        eligible=[q for q in row["scenarios"] if q["all_comfort"] and "cost" in q and (not finite(base.get("target_mae_c")) or finite(q.get("target_mae_c")) and q["target_mae_c"]<=base["target_mae_c"]+.05) and all(abs(v["temperature_c"]-base["steps"][-1]["rooms"][rid]["temperature_c"])<=.1 for rid,v in q["steps"][-1]["rooms"].items())]
        if eligible and base["all_comfort"] and "cost" in base:
            best=min(eligible,key=lambda q:q["cost"])
            if base["cost"]-best["cost"]>base["cost_margin"]+best["cost_margin"]:row["economic_candidate"]=best["name"]
    return {"rooms":rooms,"sources":sources,"forecast_available":bool(forecasts),"supply_optimization":optimization,"cooling_optimization":cooling,"joint_optimization":joint,"advisory_only":True}
