"""Local hourly journal, collected without opening the panel."""
from copy import deepcopy
import asyncio
from homeassistant.util import dt as dt_util
from datetime import datetime
from homeassistant.helpers.storage import Store
from .storage_identity import storage_key
from .const import DOMAIN
from .intelligence import HOUR,SLOT,RETENTION,append_report,make_report,summary,hydraulic_history,stamp as journal_stamp
from .hybrid_evidence import read_modes
from .telemetry_reader import read_telemetry, restrict_age
from .live_diagnostics import live_diagnostics
from .adaptive_evidence import NUMERIC_ROLES
from .advanced_context import read_context, forecast_points
from .. import climate_context

class IntelligenceMonitor:
    def __init__(self,hass,entry):
        self.hass=hass
        self.entry=entry
        self.store=Store(hass,1,storage_key(entry,"intelligence"))
        self.pending_store=Store(hass,1,storage_key(entry,"intelligence_pending"))
        self.reports=[]
        self.pending={}
        self.start=None
        self.topology=None
        self.epoch=None
        self.changed=False
        self.save_failed=False
        self.closed=False
        self.forecast_hour=None
        self.forecast_cache=None
        self.hub_climate_cache=None

    async def async_load(self):
        stored=await self.store.async_load()
        if stored is not None:
            rows=stored.get("reports") if isinstance(stored,dict) else None
            if not isinstance(rows,list) or any(not isinstance(r,dict) or not isinstance(r.get("start"),int) for r in rows):
                raise ValueError("invalid_intelligence_store")
            self.reports=rows[-RETENTION:]
        pending=await self.pending_store.async_load()
        if pending is not None:
            if (not isinstance(pending,dict) or not isinstance(pending.get("start"),int)
                    or not isinstance(pending.get("samples"),dict) or not isinstance(pending.get("topology"),dict)
                    or not isinstance(pending.get("epoch"),str)):
                raise ValueError("invalid_pending_intelligence")
            if not self.reports or pending["start"]>self.reports[-1]["start"]:
                self.start=pending["start"]
                self.pending=pending["samples"]
                self.topology=pending["topology"]
                self.epoch=pending["epoch"]
                self.changed=pending.get("changed") is True

    async def async_observe(self,topology,epoch,stamp,values,rooms,history,journal):
        if self.closed:
            return
        hour=int(stamp)//HOUR*HOUR
        if self.start is not None and hour<self.start:
            return
        if self.start is not None and hour>self.start:
            # Finalize only the observed hour. Never invent hours during downtime.
            same=self.epoch==epoch and not self.changed
            end=self.start+HOUR
            # Freeze recommendations at the completed hour boundary, not the next sample.
            entries=[r for r in journal.entries if journal_stamp(r) is not None and journal_stamp(r)<end]
            reviews=[r for r in journal.reviews if r.get("reviewed_at",float("inf"))<end]
            from .valve_limits import positions_at
            advice=history.advice(self.topology,entries,reviews,now=end,valve_positions=positions_at(getattr(journal,"valve_positions",{}),end)) if (
                same and hour==end and stamp-end<SLOT and not history.save_failed and journal.adjustment_session is None) else {}
            if advice:
                try:
                    from .night_review_runtime import attach_night_review
                    since=history.configuration_since if history.configuration_hash == history.fingerprint(self.topology) else None
                    attach_night_review(self.topology,history.data,end,entries,since,advice,
                                        tz=dt_util.get_time_zone(self.hass.config.time_zone))
                except Exception:
                    import logging
                    logging.getLogger(__name__).exception("Night review failed; preserving hourly report")
                    for row in advice.values():
                        row["night_review"]={"status":"analysis_error","shadow":True}
            report=make_report(self.topology,self.epoch,self.start,self.pending,journal.entries,advice,
                               configuration_changed=self.changed)
            updated=append_report(self.reports,report)
            try:
                await self.store.async_save({"reports":updated})
            except Exception:
                self.save_failed=True
                raise
            self.reports=updated
            self.save_failed=False
            # Fit only once per completed hour, off the HA event loop.
            self.hub_forecast_cache=None
            self.hub_supply_cache=None
            self.hub_extended_cache=None
            weather_identity=climate_context.forecast_identity(topology)
            if same and hour==end and stamp-end<SLOT and not history.save_failed:
                try:
                    from .. import cooling_optimizer,joint_optimizer
                    def calculate_extended():
                        return {"cooling":cooling_optimizer.evaluate(topology,updated,epoch,stamp,thermal_only=True),"joint":joint_optimizer.evaluate(topology,updated,epoch,stamp,thermal_only=True)}
                    result=await self.hass.async_add_executor_job(calculate_extended)
                    self.hub_extended_cache={"epoch":epoch,"hour":hour,"weather_identity":weather_identity,**result}
                except Exception:
                    self.hub_extended_cache=None
            if same and hour==end and stamp-end<SLOT and not history.save_failed:
                try:
                    from ..supply_optimizer import evaluate as evaluate_supply
                    result=await self.hass.async_add_executor_job(evaluate_supply,deepcopy(topology),updated[-720:],epoch,stamp,True)
                    self.hub_supply_cache={"epoch":epoch,"hour":hour,"weather_identity":weather_identity,"sources":result}
                except Exception:
                    self.hub_supply_cache=None
            if same and hour==end and stamp-end<SLOT and not history.save_failed:
                try:
                    from .forecast_model import analyze as analyze_forecast
                    forecasts=await self.hass.async_add_executor_job(analyze_forecast, [r for r in updated[-720:] if r.get("epoch")==epoch and (r.get("weather_forecast") or {}).get("entity_id")==weather_identity],stamp)
                    self.hub_forecast_cache={"epoch":epoch,"hour":hour,"weather_identity":weather_identity,"forecasts":forecasts}
                except Exception:
                    # Optional prediction failure never prevents observation storage.
                    self.hub_forecast_cache=None
            self.pending={}
            self.start=None
        if self.start is None or self.epoch!=epoch:
            self.changed=self.start==hour
            self.start=hour
            self.epoch=epoch
            self.topology=deepcopy(topology)
            self.pending={}
        self.topology=deepcopy(topology)
        snapshot_at=dt_util.utcnow()
        captured_at=snapshot_at.timestamp()
        slow_telemetry=read_telemetry(self.hass,topology,max_age=7200,now=snapshot_at)
        telemetry=restrict_age(slow_telemetry)
        modes=read_modes(self.hass,topology,captured_at)
        sun=self.hass.states.get("sun.sun")
        daylight=None
        if sun is not None and sun.state in ("above_horizon","below_horizon"):
            reported=getattr(sun,"last_reported",None) or sun.last_updated
            if 0<=captured_at-reported.timestamp()<=900:
                daylight="day" if sun.state=="above_horizon" else "night"
        report_times={}
        for rid,room in rooms.items():
            report_times[rid]={}
            for r in room.get("readings",[]):
                if r.get("status")!="reported" or not r.get("reported_at"):
                    continue
                try:
                    reported=datetime.fromisoformat(r["reported_at"])
                    if reported.utcoffset() is not None and 0<=captured_at-reported.timestamp()<=7200:
                        report_times[rid][r["entity_id"]]=reported.timestamp()
                except (TypeError,ValueError,OverflowError):
                    continue
        from ..cooling_optimizer import capture as capture_cooling
        self.pending[str(int(stamp)//SLOT*SLOT)]={
            "hub_cooling_context":capture_cooling(self.hass,topology,captured_at),
            "rooms":dict(values),
            "captured_at":captured_at,
            "daylight":daylight,
            "advanced_context":read_context(self.hass,topology,captured_at),
            "room_report_times":report_times,
            "telemetry":{":".join(s[k] for k in ("group","owner_id","role")):
                {k:s.get(k) for k in ("entity_id","value","unit","status","timestamp")} for s in telemetry},
            "slow_telemetry":{**{":".join(s[k] for k in ("group","owner_id","role")):
                {k:s.get(k) for k in ("entity_id","value","unit","status","timestamp")} for s in slow_telemetry if s["role"] in NUMERIC_ROLES},
                **{"rooms:"+rid+":temperature:"+r["entity_id"]:{"entity_id":r["entity_id"],"value":r.get("temperature_c"),"unit":"°C","status":"reported","timestamp":report_times[rid][r["entity_id"]]}
                    for rid,room in rooms.items() for r in room.get("readings",[]) if r["entity_id"] in report_times[rid]}},
            "modes":modes,
            "metrics":live_diagnostics(topology,telemetry,rooms,captured_at)["sources"]}
        # Explicitly selected weather entity only. Read-only forecast action, once/hour.
        eid=topology.get("advanced_context",{}).get("forecast_entity")
        weather_key=(hour,epoch,climate_context.forecast_identity(topology))
        if self.forecast_hour!=weather_key:
            if self.forecast_hour and self.forecast_hour[2]!=weather_key[2]:
                self.hub_forecast_cache=None
                self.hub_supply_cache=None
                self.hub_extended_cache=None
            self.forecast_hour=weather_key
            self.forecast_cache=None
            self.hub_climate_cache=await climate_context.fetch(self.hass,topology)
            if self.hub_climate_cache and self.hub_climate_cache.get("status")=="modeled":
                forecast=self.hub_climate_cache["forecast"]
                if forecast["issued_at"]<hour+HOUR and forecast["points"]:
                    self.forecast_cache=forecast
            if eid and not climate_context.modeled_identity(topology) and self.hass.services.has_service("weather","get_forecasts"):
                state=self.hass.states.get(eid)
                if state is not None:
                    try:
                        async with asyncio.timeout(8):
                            payload=await self.hass.services.async_call("weather","get_forecasts",{"entity_id":eid,"type":"hourly"},blocking=True,return_response=True)
                        issued=dt_util.utcnow().timestamp()
                        pts=forecast_points((payload or {}).get(eid,{}).get("forecast"),state.attributes.get("temperature_unit") or self.hass.config.units.temperature_unit,issued)
                        if issued<hour+HOUR and pts:
                            self.forecast_cache={"entity_id":eid,"issued_at":issued,"points":pts}
                    except Exception:
                        # Unsupported or unavailable forecast must not stop monitoring.
                        self.forecast_cache=None
        if self.hub_climate_cache is not None:
            self.pending[str(int(stamp)//SLOT*SLOT)]["hub_climate"]=self.hub_climate_cache
        if self.forecast_cache is not None:
            self.pending[str(int(stamp)//SLOT*SLOT)]["weather_forecast"]=self.forecast_cache
        try:
            await self.pending_store.async_save({"start":self.start,"samples":self.pending,
                "topology":self.topology,"epoch":self.epoch,"changed":self.changed})
        except Exception:
            self.save_failed=True
            raise
        self.save_failed=False

    def overview_snapshot(self,now,offset=0,limit=24,topology=None,journal=()):
        end=int(now)//HOUR*HOUR
        rows=[r for r in reversed(self.reports) if end-RETENTION*HOUR<=r["start"]<end]
        # Reports are immutable after append; the worker reads a stable list.
        return {"reports":deepcopy(rows[offset:offset+limit]),"total":len(rows),
                "next_offset":offset+limit if offset+limit<len(rows) else None,
                "retention_days":90,
                "save_failed":self.save_failed,"partial_hour_saved":self.start is not None and not self.save_failed,
                "flow_history":hydraulic_history(topology,journal) if topology is not None else []},rows[::-1]

    def overview(self,now,offset=0,limit=24,topology=None,journal=()):
        data,rows=self.overview_snapshot(now,offset,limit,topology,journal)
        data["summary"]=summary(rows,now)
        return data

    async def async_close(self):
        self.closed=True
