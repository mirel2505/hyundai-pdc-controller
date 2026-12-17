"""Explicit external meter mapping, calendar ledger and independent history."""
from copy import deepcopy
from datetime import date, datetime, timedelta
from math import isfinite
from uuid import uuid4

from .thermelyvo_engine.telemetry import set_binding
from .auxiliary_history import meter_counts, counter_sample, finite


def configure(hass, topology, sid, entity):
    """External meter supersedes (does not add to) the existing electrical role."""
    t=deepcopy(topology)
    source=next((s for s in t["sources"] if s["id"]==sid),None)
    if source is None:raise ValueError("invalid_reference")
    current=next((b["entity_id"] for b in t.get("telemetry",[]) if b["group"]=="sources" and b["owner_id"]==sid and b["role"]=="electrical_energy"),None)
    previous=source.get("hub_external_meter",{})
    if entity is None:
        if not previous:return t
        internal=previous.get("internal_entity")
        if internal and meter_counts(t)[internal]-(current==internal)>0:raise ValueError("shared_meter")
        t=set_binding(t,"sources",sid,"electrical_energy",previous.get("internal_entity"))
        source=next(s for s in t["sources"] if s["id"]==sid)
        source.pop("hub_external_meter",None)
        return t
    if not isinstance(entity,str) or not entity.startswith("sensor."):raise ValueError("invalid_meter")
    state=hass.states.get(entity)
    if state is None or state.attributes.get("state_class") not in ("total","total_increasing") or state.attributes.get("unit_of_measurement") not in ("Wh","kWh","MWh"):
        raise ValueError("invalid_meter")
    if entity==previous.get("entity_id") and current==entity:
        source["energy_boundary_confirmed"]=True
        return t
    if meter_counts(t)[entity]-(current==entity)>0:raise ValueError("shared_meter")
    # Keep one selected meter; do not silently fall back during outages.
    t=set_binding(t,"sources",sid,"electrical_energy",entity)
    source=next(s for s in t["sources"] if s["id"]==sid)
    source["energy_boundary_confirmed"]=True
    source["hub_external_meter"]={"entity_id":entity,"internal_entity":previous.get("internal_entity",current),"activation":uuid4().hex}
    return t


def advance(record, sample, now, timezone, rate):
    """Persist measured deltas, no interpolation across local midnight/reset.

    Start at the first valid index after explicit mapping. A long gap may hide
    a reset; never infer consumption across an unknown interval.
    """
    if sample is None:
        if record.get("previous") is not None:
            record["discontinuities"]=record.get("discontinuities",0)+1
        record["previous"]=None
        return
    stamp=sample["stamp"]
    if not finite(stamp) or not finite(sample["value"]) or sample["value"]<0:return
    if "started_at" not in record:
        record.update(started_at=now,initial_index_kwh=sample["value"],initial_report_at=stamp,days={})
    old=record.get("previous")
    after={**sample,"rate":deepcopy(rate)}
    if old and stamp==old["stamp"] and sample["value"]==old["value"]:return
    record["previous"]=after
    if old is None:return
    gap=stamp-old["stamp"]
    delta=sample["value"]-old["value"]
    day=datetime.fromtimestamp(old["stamp"],timezone).date().isoformat()
    endday=datetime.fromtimestamp(stamp,timezone).date().isoformat()
    # Plausibility ceiling: 100 kW implied average power over the reporting
    # interval. An absurd jump is a marked discontinuity, excluded from the
    # ledger; the new reading already became the baseline above.
    if not 0<gap<=90 or not finite(delta) or delta<0 or delta>max(100*gap/3600,1.0) or sample["unit"]!=old["unit"] or sample.get("entity_id")!=old.get("entity_id"):
        record["discontinuities"]=record.get("discontinuities",0)+1
        if finite(delta) and delta>0:
            record["excluded_kwh"]=record.get("excluded_kwh",0)+delta
        return
    # A verified counter delta across midnight is real consumption, but the
    # split between the two dates is unknown. Retain the exact interval total
    # and allocate it only to calendar periods containing both endpoints.
    if day!=endday:
        row=record.setdefault("boundary_intervals",{}).setdefault(day+"|"+endday,{"kwh":0.0,"seconds":0.0,"costs":{},"priced_kwh":0.0})
    else:
        row=record["days"].setdefault(day,{"kwh":0.0,"seconds":0.0,"costs":{},"priced_kwh":0.0})
    row["kwh"]+=delta;row["seconds"]+=gap
    if rate and old.get("rate")==rate and finite(rate.get("price")) and rate.get("currency"):
        cur=rate["currency"];row["costs"][cur]=row["costs"].get(cur,0)+delta*rate["price"];row["priced_kwh"]+=delta


def period_key(key, period):
    d=date.fromisoformat(key)
    return (d if period=="daily" else d-timedelta(days=d.weekday()) if period=="weekly" else d.replace(day=1) if period=="monthly" else d.replace(month=1,day=1)).isoformat()


def group_days(days, period, boundaries=None):
    result={}
    def add(k,value):
        row=result.setdefault(k,{"period":k,"kwh":0.0,"seconds":0.0,"costs":{},"priced_kwh":0.0,"unallocated_boundary_kwh":0.0})
        for field in ("kwh","seconds","priced_kwh"):row[field]+=value[field]
        for c,v in value["costs"].items():row["costs"][c]=row["costs"].get(c,0)+v
    for key,value in sorted(days.items()):
        add(period_key(key,period),value)
    for key,value in (boundaries or {}).items():
        a,b=(period_key(d,period) for d in key.split("|"))
        if a==b:add(a,value)
        else:
            # Expose possible attribution to each endpoint, not as measured
            # period consumption. Do not sum these uncertainty markers.
            for k in (a,b):
                row=result.setdefault(k,{"period":k,"kwh":0.0,"seconds":0.0,"costs":{},"priced_kwh":0.0,"unallocated_boundary_kwh":0.0})
                row["unallocated_boundary_kwh"]+=value["kwh"]
    return [result[k] for k in sorted(result)]


def overview(records, topology, timezone, now):
    today=datetime.fromtimestamp(now,timezone).date()
    result={}
    active=set()
    def summarize(row,entity,name,archived):
        days=row.get("days",{})
        histories={p:group_days(days,p,row.get("boundary_intervals",{})) for p in ("daily","weekly","monthly","annual")}
        current={}
        for p,start in (("daily",today),("weekly",today-timedelta(days=today.weekday())),("monthly",today.replace(day=1)),("annual",today.replace(month=1,day=1))):
            current[p]=next((v for v in reversed(histories[p]) if v["period"]==start.isoformat()),None)
        return {"entity_id":entity,"source_name":name,"archived":archived,
                "started_at":row.get("started_at"),"ended_at":row.get("ended_at"),
                "initial_index_kwh":row.get("initial_index_kwh"),
                "initial_report_at":row.get("initial_report_at"),"discontinuities":row.get("discontinuities",0),
                "current":current,"history":histories,"basis":"observed_deltas_only","timezone":str(timezone),
                "boundary_kwh":sum(v["kwh"] for v in row.get("boundary_intervals",{}).values())}
    for source in topology["sources"]:
        cfg=source.get("hub_external_meter")
        if not cfg:continue
        active.add(cfg["activation"])
        result[source["id"]]=summarize(records.get(cfg["activation"],{}),cfg["entity_id"],source["name"],False)
    for activation,row in records.items():
        if activation in active or not row.get("entity_id") or not row.get("started_at"):continue
        result["archive:"+activation]=summarize(row,row["entity_id"],row.get("source_name",row["entity_id"]),True)
    return result
