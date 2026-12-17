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
from . import auxiliary_history, tariff_scenarios

_LOGGER=logging.getLogger(__name__)
RUNTIME="hyundai_controller_source_observations"


def signal(hass,topology,source,now):
    sid=source["id"]
    eid=source.get("hub_source",{}).get("activity_entity")
    if not eid:
        role={"heat_pump":"compressor","gas":"burner"}.get(source["source_type"])
        eid=next((x["entity_id"] for x in topology.get("telemetry",[]) if x["group"]=="sources" and x["owner_id"]==sid and x["role"]==role),None)
    state=hass.states.get(eid) if eid else None
    if state is None or state.state in ("unknown","unavailable"): return eid,None,None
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
        self.auxiliary={}
        self.counters={}
        self.activity_days={}
        self.source_costs={}
        self.external_meters={}
        self.cancel=None
        self.lock=asyncio.Lock()
        self.closed=False
        self.healthy=False
        self._saved_digest=None

    async def start(self):
        try:
            self.store,raw=await load_checked(self.hass,f"hyundai_controller.{self.owner.entry_id}.source_observations")
            if raw is not None and (not isinstance(raw,dict) or not isinstance(raw.get("records"),dict)):
                raise ValueError("invalid_activity_store")
            self.records=deepcopy(raw["records"]) if raw else {}
            self.auxiliary=deepcopy(raw.get("auxiliary",{})) if raw else {}
            self.counters=deepcopy(raw.get("counters",{})) if raw else {}
            self.activity_days=deepcopy(raw.get("activity_days",{})) if raw else {}
            self.source_costs=deepcopy(raw.get("source_costs",{})) if raw else {}
            self.external_meters=deepcopy(raw.get("external_meters",{})) if raw else {}
            for row in self.external_meters.values():row["previous"]=None
            for row in self.source_costs.values():row["previous"]=None
            for row in self.auxiliary.values():row.update(last_at=None,last_value=None,last_changed=None)
            for row in self.counters.values():row["previous"]=None
            # Never bridge a restart.
            for row in self.records.values():
                row.update(last_at=None,last_value=None,last_changed=None)
            self.healthy=True
            self.cancel=async_track_time_interval(self.hass,self.sample,timedelta(seconds=30))
        except Exception:
            _LOGGER.exception("Source activity history unavailable; old store retained")

    def _payload(self):
        return {"records":deepcopy(self.records),"auxiliary":deepcopy(self.auxiliary),"counters":deepcopy(self.counters),"activity_days":deepcopy(self.activity_days),"source_costs":deepcopy(self.source_costs),"external_meters":deepcopy(self.external_meters)}

    @staticmethod
    def _digest(payload):
        """Digest of the durable content only.

        Volatile runtime fields (last_at/last_value/last_changed and counter
        "previous" baselines) are reset on every start anyway, so a sample
        that only moved those does not need a disk write. This turns the
        unconditional 30-second save into a save-on-change without losing
        durable data: anything that survives a restart changes the digest.
        """
        from hashlib import sha256
        from json import dumps
        durable=deepcopy(payload)
        for section in ("records","auxiliary"):
            for row in durable.get(section,{}).values():
                if isinstance(row,dict):
                    for key in ("last_at","last_value","last_changed"):
                        row.pop(key,None)
        for section in ("counters","source_costs","external_meters"):
            for row in durable.get(section,{}).values():
                if isinstance(row,dict):
                    row.pop("previous",None)
        return sha256(dumps(durable,sort_keys=True,default=str).encode()).hexdigest()

    async def _save_if_changed(self):
        payload=self._payload()
        digest=self._digest(payload)
        if digest==self._saved_digest:
            return
        await self.store.async_save(payload)
        self._saved_digest=digest

    async def sample(self,_now):
        async with self.lock:
            if self.closed or not self.healthy: return
            topo=self.owner.options.get(OPTION,{}).get("options",{}).get("topology",{})
            now=dt_util.utcnow().timestamp()
            day=dt_util.now().date().isoformat()
            for s in topo.get("sources",[]):
                eid,value,changed=signal(self.hass,topo,s,now)
                auxiliary_history.archive_activity(self.activity_days,"source:"+s["id"],day,self.records.get(s["id"]))
                update_activity(self.records,s["id"],eid,value,changed,now,day)
            tz=dt_util.get_time_zone(self.hass.config.time_zone)
            if tz and topo.get("sources") is not None:
                counts=auxiliary_history.meter_counts(topo)
                sources={s["id"]:s for s in topo["sources"]}
                active_meters={s["hub_external_meter"]["activation"] for s in topo["sources"] if s.get("hub_external_meter")}
                for activation,row in self.external_meters.items():
                    if activation not in active_meters:
                        row.setdefault("ended_at",now);row["previous"]=None
                for source in topo["sources"]:
                    sid=source["id"]
                    meter=next((b["entity_id"] for b in topo.get("telemetry",[]) if b["group"]=="sources" and b["owner_id"]==sid and b["role"]=="electrical_energy"),None)
                    sample=auxiliary_history.counter_sample(self.hass,meter,now) if meter and counts[meter]==1 and source.get("energy_boundary_confirmed") is True else None
                    key=auxiliary_history.source_counter_key(sid,meter,sample["unit"],tz) if sample else None
                    auxiliary_history.select_counter(self.source_costs,sid,key)
                    if key:
                        rate=tariff_scenarios.interval_rate(self.hass,source,sample["stamp"])
                        auxiliary_history.update_counter(self.source_costs,key,sample,tz,rate)
                    cfg=source.get("hub_external_meter")
                    if cfg:
                        from .external_meter import advance
                        row=self.external_meters.setdefault(cfg["activation"],{})
                        row.update(source_id=sid,source_name=source["name"],entity_id=cfg["entity_id"])
                        ext_sample=sample if meter==cfg["entity_id"] else None
                        rate=tariff_scenarios.interval_rate(self.hass,source,ext_sample["stamp"]) if ext_sample else None
                        advance(row,ext_sample,now,tz,rate)
                for device in topo.get("hub_devices",[]):
                    if device["kind"] not in ("heater_stage","dhw_tank","circulator","actuator","mixing_valve","three_way_valve"):continue
                    identifier=device["id"];bindings=device["bindings"]
                    eid=bindings.get("activity")
                    state=self.hass.states.get(eid) if eid else None
                    valid=state is not None and 0<=now-(getattr(state,"last_reported",None) or state.last_updated).timestamp()<=90
                    value={"on":True,"off":False}.get(state.state) if valid else None
                    auxiliary_history.archive_activity(self.activity_days,"device:"+identifier,day,self.auxiliary.get(identifier))
                    update_activity(self.auxiliary,identifier,eid,value,state.last_changed.timestamp() if valid else None,now,day)
                    meter=bindings.get("energy")
                    sample=auxiliary_history.counter_sample(self.hass,meter,now) if meter and counts[meter]==1 else None
                    parent=sources.get(device.get("source_id"),{})
                    rate=tariff_scenarios.interval_rate(self.hass,parent,sample["stamp"]) if sample else None
                    auxiliary_history.update_counter(self.counters,identifier,sample,tz,rate)
            try:
                await self._save_if_changed()
            except Exception:
                self.healthy=False
                _LOGGER.exception("Source activity save failed")

    async def stop(self):
        self.closed=True
        if self.cancel: self.cancel();self.cancel=None
        async with self.lock:
            # Flush any durable change not yet saved (save-on-change above).
            if self.healthy and self.store is not None:
                try:
                    await self._save_if_changed()
                except Exception:
                    _LOGGER.exception("Source activity final save failed")

    def auxiliary_overview(self,topology):
        day=dt_util.now().date().isoformat();counts=auxiliary_history.meter_counts(topology);out={}
        for d in topology.get("hub_devices",[]):
            if d["kind"] not in ("heater_stage","dhw_tank","circulator","actuator","mixing_valve","three_way_valve"):continue
            row=self.auxiliary.get(d["id"],{});eid=d["bindings"].get("activity");meter=d["bindings"].get("energy")
            valid=self.healthy and row.get("day")==day and row.get("entity_id")==eid
            out[d["id"]]={"on_seconds":row.get("on_seconds") if valid else None,"observed_starts":row.get("observed_starts") if valid else None,"observed_seconds":row.get("observed_seconds") if valid else None,"energy":auxiliary_history.summary(self.counters,d["id"],day) if self.healthy and meter and counts[meter]==1 else None,"shared_meter":bool(meter and counts[meter]>1)}
            past=self.activity_days.get("device:"+d["id"],{});out[d["id"]]["activity_recent"]=[{"date":date,**past[date]} for date in sorted(past)[-14:]]
        return out

    def cost_overview(self,topology):
        if not self.healthy:return {}
        counts=auxiliary_history.meter_counts(topology);out={}
        for s in topology["sources"]:
            meter=next((b["entity_id"] for b in topology.get("telemetry",[]) if b["group"]=="sources" and b["owner_id"]==s["id"] and b["role"]=="electrical_energy"),None)
            if meter and counts[meter]==1 and s.get("energy_boundary_confirmed") is True:
                state=self.hass.states.get(meter);tz=dt_util.get_time_zone(self.hass.config.time_zone)
                if state is not None and tz:
                    key=auxiliary_history.source_counter_key(s["id"],meter,state.attributes.get("unit_of_measurement"),tz)
                    out[s["id"]]=auxiliary_history.periods(self.source_costs,key,dt_util.now().date())
        return out

    def overview(self,topology):
        day=dt_util.now().date().isoformat()
        result={}
        for s in topology["sources"]:
            eid,value,_=signal(self.hass,topology,s,dt_util.utcnow().timestamp())
            row=self.records.get(s["id"],{})
            valid=self.healthy and row.get("entity_id")==eid and row.get("day")==day
            state=self.hass.states.get(eid) if eid else None
            stamp=(getattr(state,"last_reported",None) or state.last_updated).timestamp() if state is not None and type(value) is bool else None
            result[s["id"]]={"active":value,"entity_id":eid,"timestamp":stamp,"history_available":self.healthy,
                "observed_starts":row["observed_starts"] if valid else None,
                "on_seconds":row["on_seconds"] if valid else None,
                "observed_seconds":row["observed_seconds"] if valid else None,
                "activity_recent":[{"date":d,**v} for d,v in sorted(self.activity_days.get("source:"+s["id"],{}).items())[-14:]]}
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
        leaders=[s for s in sources if s.get("hub_source",{}).get("cascade_role")=="leader"]
        leader=leaders[0] if len(leaders)==1 else None
        row={"members":ids,"leader_id":leader["id"] if leader else None,"strategy":leader.get("hub_source",{}).get("cascade_strategy","unknown") if leader else "unknown","control":"monitoring_only","active":sum(x is True for x in states),"unknown":sum(x is None for x in states),
             "electrical_w":None,"thermal_w":None,"instant_ratio":None,"daily_electric_kwh":None,"daily_cost":None,"daily_heating_cop":None,"daily_heating_kwh":None}
        if all(s.get("power_boundary_confirmed") is True for s in sources):
            for role,key in (("electrical_power","electrical_w"),("thermal_power","thermal_w")):
                values=[measured(s,role) for s in sources]
                if all(v is not None for v in values): row[key]=sum(values)
            if row["electrical_w"] is not None and row["electrical_w"]>0 and row["thermal_w"] is not None:
                stamps=[by[(s["id"],r)].get("timestamp") for s in sources for r in ("electrical_power","thermal_power")]
                if all(type(t) in (float,int) for t in stamps) and max(stamps)-min(stamps)<=5:
                    row["instant_ratio"]=row["thermal_w"]/row["electrical_w"]
        daily=[energy.get(i,{}).get("daily",{}) for i in ids]
        daily_meters=[by.get((i,"electrical_energy"),{}).get("entity_id") for i in ids]
        if all(daily_meters) and len(set(daily_meters))==len(daily_meters) and all(counts[m]==1 for m in daily_meters) and all(s.get("energy_boundary_confirmed") is True for s in sources) and all(
            d.get("status")=="complete" and type(d.get("electric_kwh")) in (int,float) and isfinite(d["electric_kwh"])
            for d in daily):
            row["daily_electric_kwh"]=sum(d["electric_kwh"] for d in daily)
            costs=[d.get("current_tariff_cost") for d in daily]
            if all(c and type(c.get("amount")) in (int,float) and c.get("currency") for c in costs) and len({c["currency"] for c in costs})==1:
                row["daily_cost"]={"amount":sum(c["amount"] for c in costs),"currency":costs[0]["currency"]}
        # A complete shared calendar window is necessary because per-source
        # ledgers do not expose the individual paired slots in this overview.
        # Full heating coverage for every member proves the same slot window.
        meters=[by.get((sid,role),{}).get("entity_id") for sid in ids for role in ("electrical_energy","electrical_power","thermal_power")]
        expected=[d.get("expected_seconds") for d in daily]
        heating=[d.get("modes",{}).get("heating",{}) for d in daily]
        if (row["daily_electric_kwh"] is not None
                and all(s.get("power_boundary_confirmed") is True for s in sources)
                and all(meters) and len(set(meters))==len(meters) and all(counts[m]==1 for m in meters)
                and all(type(v) in (int,float) and isfinite(v) and v>0 for v in expected)
                and len(set(expected))==1
                and all(m.get("seconds")==expected[0] and m.get("coverage")==1
                        and type(m.get("thermal_kwh")) in (int,float) and isfinite(m["thermal_kwh"])
                        and type(m.get("electric_kwh")) in (int,float) and isfinite(m["electric_kwh"])
                        and m["electric_kwh"]>=0 and m["electric_kwh"]==d["electric_kwh"]
                        for m,d in zip(heating,daily))):
            total=sum(m["electric_kwh"] for m in heating)
            if total>0:
                row["daily_heating_kwh"]=sum(m["thermal_kwh"] for m in heating)
                row["daily_heating_cop"]=row["daily_heating_kwh"]/total
        # Do not call a ratio from non-overlapping heating intervals a cascade COP.
        result[group]=row
    return result


def simultaneous_activity(a,b):
    if not a.get("entity_id") or not b.get("entity_id") or a["entity_id"]==b["entity_id"]:return None
    stamps=[a.get("timestamp"),b.get("timestamp")]
    if not all(type(t) in (float,int) and isfinite(t) for t in stamps) or abs(stamps[0]-stamps[1])>5:return None
    values=[a.get("active"),b.get("active")]
    return all(values) if all(type(v) is bool for v in values) else None


def overview(hass,entry,topology):
    monitor=hass.data.get(RUNTIME,{}).get(entry.owner_id)
    activity=monitor.overview(topology) if monitor else {}
    runtime=hass.data.get(EMBEDDED,{})
    energy_monitor=runtime.get("energy_monitors",{}).get(entry.entry_id)
    telemetry=read_telemetry(hass,topology)
    energy=energy_monitor.overview(topology,telemetry) if energy_monitor else {}
    for source in topology["sources"]:
        if source.get("hub_tariff"):
            # Never report an old fixed-tariff estimate when a variable plan exists.
            for period in energy.get(source["id"],{}).values():
                period["current_tariff_cost"]=None
                if "estimated_cost" in period:period["estimated_cost"]=None
    # Compare independently reported actual states, not AHS/IBH requests.
    heaters={}
    for s in topology["sources"]:
        if s["source_type"]!="electric":continue
        parent=s.get("hub_source",{}).get("parent_id")
        if not parent:continue
        heaters[s["id"]]={"parent_id":parent,"simultaneous":simultaneous_activity(activity.get(s["id"],{}),activity.get(parent,{}))}
    from .external_meter import overview as external_overview
    tz=dt_util.get_time_zone(hass.config.time_zone)
    external=external_overview(monitor.external_meters,topology,tz,dt_util.utcnow().timestamp()) if monitor and monitor.healthy and tz else {}
    return {"external_meters":external,"activity":activity,"interval_costs":monitor.cost_overview(topology) if monitor else {},"auxiliary_history":monitor.auxiliary_overview(topology) if monitor else {},"energy":energy,"cascades":cascade_totals(topology,telemetry,energy,activity),"heaters":heaters}
