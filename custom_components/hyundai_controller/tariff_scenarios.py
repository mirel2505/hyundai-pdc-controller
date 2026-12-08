"""Read-only current tariff scenarios; no retroactive or automatic billing."""
from copy import deepcopy
from math import isfinite
import re
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from .thermelyvo_engine.fuel_economics import currency, modeled_cost

KEY="hub_tariff"
MAX_PRICE=100000

def price(value,negative=False):
    if type(value) not in (int,float) or not isfinite(value) or not (-MAX_PRICE if negative else 0)<=value<=MAX_PRICE:
        raise ValueError("invalid_price")
    return float(value)

def minute(value):
    if not isinstance(value,str) or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]",value):
        raise ValueError("invalid_time")
    h,m=map(int,value.split(":"))
    return h*60+m

def configure(hass,topology,sid,payload):
    if not isinstance(payload,dict):raise ValueError("invalid_tariff_plan")
    t=deepcopy(topology)
    source=next(s for s in t["sources"] if s["id"]==sid)
    mode=payload.get("mode")
    if mode=="fixed":
        if set(payload)!={"mode"}:raise ValueError("invalid_tariff_plan")
        source.pop(KEY,None)
        return t
    cur=currency(payload.get("currency"))
    plan={"mode":mode,"currency":cur}
    if mode=="day_night":
        if set(payload)!={"mode","currency","day_start","night_start","day_price","night_price"}:raise ValueError("invalid_tariff_plan")
        if minute(payload["day_start"])==minute(payload["night_start"]):raise ValueError("invalid_time")
        plan.update(day_start=payload["day_start"],night_start=payload["night_start"],day_price=price(payload["day_price"]),night_price=price(payload["night_price"]))
    elif mode=="dynamic":
        if set(payload)!={"mode","currency","entity_id"}:raise ValueError("invalid_tariff_plan")
        entity=payload["entity_id"]
        if not isinstance(entity,str) or not entity.startswith("sensor.") or not (hass.states.get(entity) or er.async_get(hass).async_get(entity)):raise ValueError("invalid_price_entity")
        state=hass.states.get(entity)
        if state and state.attributes.get("unit_of_measurement") not in (cur+"/kWh",cur+"/MWh"):raise ValueError("invalid_price_unit")
        plan["entity_id"]=entity
    else:raise ValueError("invalid_tariff_plan")
    # Native analysis must not multiply old consumption by the current variable tariff.
    source.update(tariff=None,currency=None)
    source[KEY]=plan
    return t

def current(hass,source,now=None):
    now=now or dt_util.utcnow()
    plan=source.get(KEY)
    result={"mode":plan.get("mode") if plan else "fixed","price":None,"currency":None,"status":"not_configured","advisory_only":True}
    try:
        if not plan:
            if source.get("tariff") is not None:
                result.update(price=price(source["tariff"]),currency=currency(source.get("currency")),status="current")
            return result
        cur=currency(plan["currency"])
        result["currency"]=cur
        if source.get("tariff") is not None:
            result["status"]="conflicting_fixed_tariff"
            return result
        if plan["mode"]=="day_night":
            tz=dt_util.get_time_zone(hass.config.time_zone)
            if tz is None:return result
            local=now.astimezone(tz);m=local.hour*60+local.minute
            start,end=minute(plan["day_start"]),minute(plan["night_start"])
            if start==end:return result
            day=start<=m<end if start<end else m>=start or m<end
            result.update(price=price(plan["day_price"] if day else plan["night_price"]),status="current",band="day" if day else "night")
        elif plan["mode"]=="dynamic":
            state=hass.states.get(plan["entity_id"])
            if state is None or state.state in ("unknown","unavailable"):result["status"]="unavailable";return result
            report=getattr(state,"last_reported",None) or state.last_updated
            # Explicitly current-only; do not extend stale readings to a later hour.
            if not 0<=(now-report).total_seconds()<=900:result["status"]="stale";return result
            unit=state.attributes.get("unit_of_measurement")
            if unit not in (cur+"/kWh",cur+"/MWh"):result["status"]="invalid_unit";return result
            result.update(price=price(float(state.state)/(1000 if unit.endswith("/MWh") else 1),negative=True),status="current",timestamp=report.timestamp())
    except (ValueError,TypeError,KeyError,OverflowError):
        result.update(price=None,status="invalid")
    return result

def configure_export(topology,sid,payload):
    if not isinstance(payload,dict) or set(payload)!={"price","currency"}:raise ValueError("invalid_export_price")
    t=deepcopy(topology)
    source=next(s for s in t["sources"] if s["id"]==sid)
    if payload["price"] is None:
        source.pop("hub_export_price",None)
        return t
    source["hub_export_price"]={"price":price(payload["price"],negative=True),"currency":currency(payload["currency"])}
    return t


def export_scenarios(topology,tariffs,installation_summary):
    """Marginal scenario per kWh, not allocation, guaranteed savings or control."""
    grid=installation_summary.get("grid",{})
    if grid.get("status")!="measured" or not isinstance(grid.get("export_w"),(int,float)) or grid["export_w"]<=0 or grid.get("import_w")!=0:
        return {}
    result={}
    for source in topology["sources"]:
        if source["source_type"] not in ("heat_pump","electric"):continue
        rate=tariffs.get(source["id"],{})
        sale=source.get("hub_export_price")
        if not sale or rate.get("status")!="current" or sale.get("currency")!=rate.get("currency"):continue
        try:
            avoided=price(rate["price"],negative=True)
            opportunity=price(sale["price"],negative=True)
        except (ValueError,TypeError,KeyError):continue
        result[source["id"]]={"export_w":grid["export_w"],"grid_import_price":avoided,
            "foregone_export_price":opportunity,"difference_per_kwh":avoided-opportunity,
            "currency":rate["currency"],"advisory_only":True,"basis":"hypothetical_diversion_of_measured_export"}
    return result


def overview(hass,topology,installation_summary=None):
    now=dt_util.utcnow()
    tariffs={s["id"]:current(hass,s,now) for s in topology["sources"]}
    costs={}
    for s in topology["sources"]:
        rate=tariffs[s["id"]]
        candidate={**s,"tariff":rate["price"],"currency":rate["currency"]}
        # Negative dynamic tariffs are reported but not passed to the existing
        # non-negative scenario model; no implicit change of its semantics.
        cost=modeled_cost(candidate)
        if cost and cost.get("complete") and (rate["status"]=="current" or (s.get("fuel",{}).get("auxiliary_kwh_per_heat_kwh")==0)):
            costs[s["id"]]=cost
    comparisons=[]
    for zone in topology.get("zones",[]):
        eligible=[s for s in topology["sources"] if zone["id"] in s.get("zone_ids",[]) and s["id"] in costs]
        if len(eligible)<2 or len({costs[s["id"]]["currency"] for s in eligible})!=1:continue
        order=sorted(eligible,key=lambda s:costs[s["id"]]["amount"])
        comparisons.append({"zone_id":zone["id"],"zone_name":zone["name"],"sources":[{"id":s["id"],"name":s["name"],**costs[s["id"]]} for s in order],"advisory_only":True,"basis":"declared_performance_current_price"})
    return {"tariffs":tariffs,"costs":costs,"comparisons":comparisons,"export_scenarios":export_scenarios(topology,tariffs,installation_summary or {})}


def interval_rate(hass,source,sample_stamp,now=None):
    """Price signature for observed counter endpoints, not a billing record.
    Reject changed dynamic price metadata, day/night boundary and missing rates.
    """
    from datetime import datetime,timezone
    from .thermelyvo_engine.configuration_backup import canonical
    now=now or dt_util.utcnow()
    if type(sample_stamp) not in (int,float) or not isfinite(sample_stamp) or not 0<=now.timestamp()-sample_stamp<=90:return None
    sampled=datetime.fromtimestamp(sample_stamp,timezone.utc)
    rate=current(hass,source,sampled)
    if rate["status"]!="current":return None
    plan=source.get(KEY)
    proof={"price":rate["price"],"currency":rate["currency"],"mode":rate["mode"]}
    if not plan:return proof
    proof["plan"]=canonical(plan)
    if plan["mode"]=="dynamic":
        state=hass.states.get(plan["entity_id"])
        if state is None:return None
        updated=state.last_updated.timestamp()
        if updated>sample_stamp:return None
        proof["updated"]=updated
    elif plan["mode"]=="day_night":
        tz=dt_util.get_time_zone(hass.config.time_zone)
        if tz is None:return None
        local=sampled.astimezone(tz)
        proof.update(band=rate["band"],date=local.date().isoformat(),offset=local.utcoffset().total_seconds())
        # A complete alternate band can fit inside 90 seconds only when it
        # lasts one minute. Require both endpoints in the same contiguous band.
        day,night=minute(plan["day_start"]),minute(plan["night_start"])
        m=local.hour*60+local.minute
        start=day if rate["band"]=="day" else night
        proof["segment"]="after_start" if m>=start else "before_start"
    return proof
