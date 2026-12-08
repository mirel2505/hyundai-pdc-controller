"""Source operation observations and conservative cascade totals.
No estimated energy from nameplate rating and no inference across data gaps.
"""
from collections import Counter
from copy import deepcopy
from datetime import timedelta
from math import isfinite
import asyncio
import logging
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from .thermelyvo_bridge import EMBEDDED, OPTION, load_checked
from .thermelyvo_engine.telemetry_reader import read_telemetry

_LOGGER=logging.getLogger(__name__)
RUNTIME="hyundai_controller_source_observations"


def signal(hass,topology,source,now):
    sid=source["id"]
    eid=source.get("hub_source",{}).get("activity_entity")
    if not eid:
        role={"heat_pump":"compressor","gas":"burner"}.get(source["source_type"])
        eid=next((x["entity_id"] for x in topology.get("telemetry",[]) if x["group"]=="sources" and x["owner_id"]==sid and x["role"]==role),None)
    state=hass.states.get(eid) if eid else None
    if state is None: return eid,None,None
    stamp=(getattr(state,"last_reported",None) or state.last_updated).timestamp()
    changed=state.last_changed.timestamp()
    if not 0<=now-stamp<=900: return eid,None,None
    if eid.startswith("climate."):
        raw=state.attributes.get("hvac_action")
        # Climate state is the selected mode, not the actual activity.
        value=True if raw in ("heating","cooling","drying") else False if raw in ("off","idle") else None
        # Attribute-only transitions cannot use state.last_changed reliably.
        return eid,value,None
    return eid,{"on":True,"off":False}.get(state.state),changed


def update_activity(records,sid,eid,value,changed,now,day):
    if not eid: return
    row=records.get(sid)
    if row is None or row.get("day")!=day or row.get("entity_id")!=eid:
        row=records[sid]={"day":day,"entity_id":eid,"observed_seconds":0.0,"on_seconds":0.0,
                          "observed_starts":0,"last_at":None,"last_value":None,"last_changed":None}
    previous=row.get("last_at")
    prior=row.get("last_value")
    gap=now-previous if previous is not None else 0
    if 0<gap<=90 and type(value) is bool and type(prior) is bool:
        # Count only a measured transition between consecutive valid observations.
        if not prior and value: row["observed_starts"]+=1
        # Binary state timestamps can establish continuity. For climate action
        # attributes only count matching sampled endpoints, labelled estimated.
        if prior==value and (changed is None or changed==row.get("last_changed")):
            row["observed_seconds"]+=gap
            if value: row["on_seconds"]+=gap
    row.update(last_at=now,last_value=value,last_changed=changed)


class SourceObservations:
    def __init__(self,hass,owner):
        self.hass=hass
        self.owner=owner
        self.store=None
        self.records={}
        self.cancel=None
        self.lock=asyncio.Lock()
        self.closed=False
        self.healthy=False

    async def start(self):
        try:
            self.store,raw=await load_checked(self.hass,f"hyundai_controller.{self.owner.entry_id}.source_observations")
            if raw is not None and (not isinstance(raw,dict) or not isinstance(raw.get("records"),dict)):
                raise ValueError("invalid_activity_store")
            self.records=deepcopy(raw["records"]) if raw else {}
            # Never bridge a restart.
            for row in self.records.values():
                row.update(last_at=None,last_value=None,last_changed=None)
            self.healthy=True
            self.cancel=async_track_time_interval(self.hass,self.sample,timedelta(seconds=30))
        except Exception:
            _LOGGER.exception("Source activity history unavailable; old store retained")

    async def sample(self,_now):
        async with self.lock:
            if self.closed or not self.healthy: return
            topo=self.owner.options.get(OPTION,{}).get("options",{}).get("topology",{})
            now=dt_util.utcnow().timestamp()
            day=dt_util.now().date().isoformat()
            for s in topo.get("sources",[]):
                eid,value,changed=signal(self.hass,topo,s,now)
                update_activity(self.records,s["id"],eid,value,changed,now,day)
            try:
                await self.store.async_save({"records":deepcopy(self.records)})
            except Exception:
                self.healthy=False
                _LOGGER.exception("Source activity save failed")

    async def stop(self):
        self.closed=True
        if self.cancel: self.cancel();self.cancel=None
        async with self.lock:
            pass

    def overview(self,topology):
        day=dt_util.now().date().isoformat()
        result={}
        for s in topology["sources"]:
            eid,value,_=signal(self.hass,topology,s,dt_util.utcnow().timestamp())
            row=self.records.get(s["id"],{})
            valid=self.healthy and row.get("entity_id")==eid and row.get("day")==day
            result[s["id"]]={"active":value,"entity_id":eid,"history_available":self.healthy,
                "observed_starts":row["observed_starts"] if valid else None,
                "on_seconds":row["on_seconds"] if valid else None,
                "observed_seconds":row["observed_seconds"] if valid else None}
        return result


def cascade_totals(topology,telemetry,energy,activity):
    """Only independent confirmed power readings and complete period totals."""
    groups={}
    for s in topology["sources"]:
        name=s.get("hub_source",{}).get("cascade_group")
        if s["source_type"]=="heat_pump" and name: groups.setdefault(name,[]).append(s)
    counts=Counter(b["entity_id"] for b in telemetry if b["group"]=="sources" and b["role"] in ("electrical_power","thermal_power","electrical_energy","thermal_energy"))
    by={(b["owner_id"],b["role"]):b for b in telemetry if b["group"]=="sources"}
    def measured(s,role):
        b=by.get((s["id"],role),{})
        v=b.get("value")
        if b.get("status")!="reported" or counts[b.get("entity_id")]!=1 or type(v) not in (int,float) or not isfinite(v): return None
        return v
    result={}
    for group,sources in groups.items():
        ids=[s["id"] for s in sources]
        states=[activity.get(i,{}).get("active") for i in ids]
        row={"members":ids,"active":sum(x is True for x in states),"unknown":sum(x is None for x in states),
             "electrical_w":None,"thermal_w":None,"instant_ratio":None,"daily_electric_kwh":None,"daily_cost":None}
        if all(s.get("power_boundary_confirmed") is True for s in sources):
            for role,key in (("electrical_power","electrical_w"),("thermal_power","thermal_w")):
                values=[measured(s,role) for s in sources]
                if all(v is not None for v in values): row[key]=sum(values)
            if row["electrical_w"] is not None and row["electrical_w"]>0 and row["thermal_w"] is not None:
                stamps=[by[(s["id"],r)].get("timestamp") for s in sources for r in ("electrical_power","thermal_power")]
                if all(type(t) in (float,int) for t in stamps) and max(stamps)-min(stamps)<=5:
                    row["instant_ratio"]=row["thermal_w"]/row["electrical_w"]
        daily=[energy.get(i,{}).get("daily",{}) for i in ids]
        if all(s.get("energy_boundary_confirmed") is True for s in sources) and all(
            d.get("status")=="complete" and type(d.get("electric_kwh")) in (int,float) and isfinite(d["electric_kwh"])
            for d in daily):
            row["daily_electric_kwh"]=sum(d["electric_kwh"] for d in daily)
            costs=[d.get("current_tariff_cost") for d in daily]
            if all(c and type(c.get("amount")) in (int,float) and c.get("currency") for c in costs) and len({c["currency"] for c in costs})==1:
                row["daily_cost"]={"amount":sum(c["amount"] for c in costs),"currency":costs[0]["currency"]}
        # Do not call a ratio from non-overlapping heating intervals a cascade COP.
        result[group]=row
    return result


def overview(hass,entry,topology):
    monitor=hass.data.get(RUNTIME,{}).get(entry.owner_id)
    activity=monitor.overview(topology) if monitor else {}
    runtime=hass.data.get(EMBEDDED,{})
    energy_monitor=runtime.get("energy_monitors",{}).get(entry.entry_id)
    telemetry=read_telemetry(hass,topology)
    energy=energy_monitor.overview(topology,telemetry) if energy_monitor else {}
    return {"activity":activity,"energy":energy,"cascades":cascade_totals(topology,telemetry,energy,activity)}
