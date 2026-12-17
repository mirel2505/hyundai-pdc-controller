"""Conservative independent auxiliary counter histories; never sum with parent."""
from math import isfinite
from datetime import datetime,timedelta
from copy import deepcopy
from collections import Counter

def finite(v):return type(v) in (float,int) and isfinite(v)

def counter_sample(hass,eid,now):
    state=hass.states.get(eid) if eid else None
    if state is None or state.attributes.get("state_class") not in ("total","total_increasing"):return None
    unit=state.attributes.get("unit_of_measurement")
    factor={"Wh":.001,"kWh":1,"MWh":1000}.get(unit)
    if factor is None:return None
    stamp=(getattr(state,"last_reported",None) or state.last_updated).timestamp()
    try:value=float(state.state)*factor
    except (ValueError,TypeError,OverflowError):return None
    if not finite(value) or value<0 or not 0<=now-stamp<=90:return None
    return {"entity_id":eid,"unit":unit,"value":value,"stamp":stamp}

def update_counter(records,key,sample,tz,rate=None):
    if sample is None:
        if key in records:records[key]["previous"]=None
        return
    row=records.setdefault(key,{"days":{},"previous":None})
    before=row.get("previous")
    after={**sample,"rate":deepcopy(rate)}
    if before and before["stamp"]==after["stamp"]:return
    row["previous"]=after
    if not before or before["entity_id"]!=after["entity_id"] or before["unit"]!=after["unit"]:return
    gap=after["stamp"]-before["stamp"]
    delta=after["value"]-before["value"]
    if not 0<gap<=90 or not finite(delta) or delta<0:return
    # Plausibility ceiling: 100 kW implied average power over the reporting
    # interval (generous for any single source/device meter). An absurd jump
    # is a marked discontinuity, excluded from the ledger; the new reading
    # already became the baseline above, so later deltas stay clean.
    if delta>max(100*gap/3600,1.0):
        row["discontinuities"]=row.get("discontinuities",0)+1
        row["excluded_kwh"]=row.get("excluded_kwh",0)+delta
        return
    day=datetime.fromtimestamp(before["stamp"],tz).date().isoformat()
    if datetime.fromtimestamp(after["stamp"],tz).date().isoformat()!=day:return
    daily=row["days"].setdefault(day,{"kwh":0.0,"seconds":0.0,"costs":{},"priced_kwh":0.0,"priced_seconds":0.0})
    daily["kwh"]+=delta;daily["seconds"]+=gap
    # Caller supplies a proof of an unchanged tariff across the entire interval.
    if rate and before.get("rate")==rate and finite(rate.get("price")) and rate.get("currency"):
        cur=rate["currency"];daily["costs"][cur]=daily["costs"].get(cur,0)+delta*rate["price"]
        daily["priced_kwh"]+=delta;daily["priced_seconds"]+=gap
    for d in sorted(row["days"])[:-366]:row["days"].pop(d,None)

def summary(records,key,day):
    row=records.get(key,{})
    days=row.get("days",{})
    return {"today":deepcopy(days.get(day)),"recent":[{"date":d,**deepcopy(days[d])} for d in sorted(days)[-14:]],"basis":"observed_counter_deltas_only","discontinuities":row.get("discontinuities",0),"excluded_kwh":round(row.get("excluded_kwh",0),3)}

def meter_counts(topology):
    result=Counter(b["entity_id"] for b in topology.get("telemetry",[]) if b["role"] in ("electrical_energy","thermal_energy"))
    for s in topology["sources"]:
        for eid in (s.get("fuel",{}).get("meter_entity"),s.get("raw_fuel_meter",{}).get("entity_id")):
            if eid:result[eid]+=1
    for d in topology.get("hub_devices",[]):
        for role,eid in d["bindings"].items():
            if role.endswith("energy"):result[eid]+=1
    return result


def periods(records,key,today):
    days=records.get(key,{}).get("days",{})
    out={}
    for name,start in (("daily",today),("weekly",today-timedelta(days=today.weekday())),("monthly",today.replace(day=1)),("annual",today.replace(month=1,day=1))):
        selected=[v for d,v in days.items() if start.isoformat()<=d<=today.isoformat()]
        if not selected:out[name]=None;continue
        row={"kwh":sum(v["kwh"] for v in selected),"seconds":sum(v["seconds"] for v in selected),"priced_kwh":sum(v["priced_kwh"] for v in selected),"priced_seconds":sum(v["priced_seconds"] for v in selected),"costs":{}}
        for v in selected:
            for currency,amount in v["costs"].items():row["costs"][currency]=row["costs"].get(currency,0)+amount
        row["coverage_of_observed"]=row["priced_seconds"]/row["seconds"] if row["seconds"] else None
        out[name]=row
    return out

def archive_activity(records,key,day,row):
    if not row or not row.get("day") or row["day"]==day:return
    days=records.setdefault(key,{})
    days[row["day"]]={k:row.get(k) for k in ("entity_id","observed_seconds","on_seconds","observed_starts")}
    for d in sorted(days)[:-366]:days.pop(d,None)


def source_counter_key(sid,meter,unit,tz):
    from hashlib import sha256
    from json import dumps
    return sid+":"+sha256(dumps([meter,unit,str(tz)],separators=(",",":")).encode()).hexdigest()

def select_counter(records,sid,key):
    # Old streams remain stored but are not attributed to the newly selected meter.
    for existing,row in records.items():
        if existing.startswith(sid+":") and existing!=key:row["previous"]=None
