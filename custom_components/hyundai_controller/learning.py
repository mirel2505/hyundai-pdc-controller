"""Read-only local learning sensor; no networking or service calls."""
from datetime import timedelta
import logging
from hashlib import sha256
from math import isfinite
from time import time

from homeassistant.components.sensor import SensorEntity
from homeassistant.const import UnitOfTemperature
from homeassistant.core import callback
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util.unit_conversion import TemperatureConverter

from .model import LocalModel
from .hybrid import HybridModel
from .observations import Observations, source as observed_source
from .thermal_model import ThermalModel
from .thermal_archive import ThermalArchive, read_batch, live_windows
from .technical_reference import diagnostic as technical_diagnostic
from homeassistant.exceptions import HomeAssistantError
from traceback import extract_tb
from .freshness import age_seconds, usable_state, ROOM_MAX, THERMAL_MAX, BOILER_MAX, DYNAMIC_MAX, ENERGY_MAX

_LOGGER = logging.getLogger(__name__)


class LearningSensor(SensorEntity):
    _attr_name = "Controller PDC Învățare locală"
    _attr_should_poll = False
    _attr_icon = "mdi:chart-timeline-variant"
    _unrecorded_attributes = frozenset({"insights", "trend", "system_insights", "observations", "signals", "learning_errors", "learning_error_details", "technical_reference", "thermal_model", "thermal_archive", "last_attempt"})

    def __init__(self, entry):
        self.entry = entry
        self._attr_unique_id = f"{entry.entry_id}_learning"
        self.prefix = entry.data["prefix"]
        self.source_options = dict(entry.options)
        self.last_analysis = 0
        self.ready = False
        self.restoring = False
        self.archive_busy=False
        self.archive_removed=False
        self.archive_retry_at=0
        self.errors = {}
        self.error_details = {}
        self._learning_enabled = entry.options.get("learning", True)
        self._attr_native_value = "Inițializare" if self._learning_enabled else "Pauză"
        self._attr_extra_state_attributes = {"learning_enabled":self._learning_enabled}

    def eid(self, domain, suffix):
        return f"{domain}.{self.prefix}_{suffix}"

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.store = Store(self.hass, 1, f"hyundai_controller.{self.entry.entry_id}.learning", private=True, atomic_writes=True)
        await self.restore_models()
        transitions = [self.eid("binary_sensor", s) for s in (
            "status_bit_1_defrosting","compressor_running","load_output_auxiliary_heat_source")]
        transitions += [self.eid("switch","weather_compensation_zone_1"),self.eid("select","operational_mode"),
                        self.eid("number","weather_compensation_curve_zone_1")]
        root = self.boiler_root()
        if root:
            transitions += [eid for eid in (
                self.boiler_id(root, "binary_sensor", "is_flame_on"),
                self.boiler_id(root, "switch", "automatic_thermoregulation"),
                self.boiler_id(root, "sensor", "ch_flow_setpoint_temp"),
            ) if eid]
        self.async_on_remove(async_track_time_interval(self.hass, self.tick, timedelta(minutes=1)))
        try:
            self.async_on_remove(async_track_state_change_event(self.hass, transitions, self.transition))
        except Exception as error:
            self.failure("events",error)
        if self.ready and self._learning_enabled:
            self.update_model(False)

    def failure(self, stage, error):
        detail=f"{type(error).__name__}: {error}"
        if self.errors.get(stage)!=detail:
            _LOGGER.error("AHS Control learning [%s]: %s",stage,detail,exc_info=True)
        self.errors[stage]=detail
        frames=extract_tb(error.__traceback__)
        self.error_details[stage]={"type":type(error).__name__,"line":frames[-1].lineno if frames else None}
        self._attr_extra_state_attributes["learning_errors"]=dict(self.errors)
        self._attr_extra_state_attributes["learning_error_details"]=dict(self.error_details)

    def recovered(self, stage):
        self.errors.pop(stage,None)
        self.error_details.pop(stage,None)
        self._attr_extra_state_attributes["learning_errors"]=dict(self.errors)
        self._attr_extra_state_attributes["learning_error_details"]=dict(self.error_details)

    async def restore_models(self):
        if self.ready or self.restoring or not self._learning_enabled:
            return
        self.restoring=True
        try:
            raw=await self.store.async_load()
            if raw is not None and not isinstance(raw,dict):
                raise ValueError("Format istoric necunoscut; fișierul este păstrat.")
            history=raw if raw is not None else {}
            for key in ("system","observations_v2","thermal_v1","thermal_archive_v1"):
                if key in history and not isinstance(history[key],dict):
                    raise ValueError("Istoric incompatibil: "+key)
            self.model=LocalModel(history)
            self.hybrid=HybridModel(history.get("system"))
            self.observations=Observations(history.get("observations_v2"))
            self.thermal_model=ThermalModel(history.get("thermal_v1"))
            self.archive=ThermalArchive(history.get("thermal_archive_v1"))
            self.ready=True
            self._attr_extra_state_attributes["thermal_archive"]=self.archive.report()
            self.recovered("storage_load")
        except Exception as error:
            self.failure("storage_load",error)
            self._attr_native_value="Eroare istoric"
        finally:
            self.restoring=False

    async def async_will_remove_from_hass(self):
        self.archive_removed=True
        if self.ready and self._learning_enabled and not (set(self.errors)-{"events","storage_save"}):
            try:
                await self.store.async_save(self.snapshot())
            except Exception:
                _LOGGER.exception("AHS Control: salvare istoric la descărcare eșuată")
        await super().async_will_remove_from_hass()

    @callback
    def transition(self, event):
        if self.ready and self._learning_enabled:
            self.update_model(False)
            self.async_write_ha_state()

    async def tick(self, now):
        if not self._learning_enabled:
            return
        if not self.ready:
            await self.restore_models()
        if self.ready:
            self.update_model(True)
        self.async_write_ha_state()
        if self.ready and self._learning_enabled and not self.entry.options.get('thermelyvo_embedded'):
            await self.import_history()

    def archive_plan(self):
        plan={f"room:{eid}":(eid,"room") for eid in self.source_options.get("temperatures",{})}
        for key,domain,suffix,kind in (
            ("outside","sensor","outdoor_ambient_temperature","temperature"),
            ("thermal","sensor","ability_of_hydraulic_module","power"),
            ("heartbeat","sensor","water_flow","raw"),
            ("compressor","binary_sensor","compressor_running","raw"),
            ("defrost","binary_sensor","status_bit_1_defrosting","raw"),
            ("ahs","binary_sensor","load_output_auxiliary_heat_source","raw"),
            ("mode","select","operational_mode","raw"),
            ("weather","switch","weather_compensation_zone_1","raw"),
            ("curve","number","weather_compensation_curve_zone_1","raw"),
            ("manual","number","set_water_temperature_t1s_zone_1","raw"),
        ):
            eid=self.eid(domain,suffix)
            if key not in ("curve","manual") or self.hass.states.get(eid) is not None:
                plan[key]=(eid,kind)
        root=self.boiler_root()
        if root:
            eid=self.boiler_id(root,"binary_sensor","is_flame_on")
            if eid:plan["flame"]=(eid,"raw")
        if self.hass.states.get("sun.sun") is not None:plan["sun"]=("sun.sun","raw")
        return plan

    def archive_report(self):
        windows=live_windows(self.thermal_model,list(self.source_options.get("temperatures",{})),time())
        return self.archive.report(windows)

    async def import_history(self):
        if self.archive_busy or self.archive_removed or time()<self.archive_retry_at:
            return
        attrs=self._attr_extra_state_attributes
        # Recorder is optional: never break live collection if disabled.
        if "recorder" not in getattr(self.hass.config,"components",set()):
            self.archive.status="recorder_unavailable"
            attrs["thermal_archive"]=self.archive_report()
            return
        if not self.source_options.get("temperatures"):
            self.archive.status="no_rooms"
            attrs["thermal_archive"]=self.archive_report()
            return
        self.archive_busy=True
        try:
            plan=self.archive_plan()
            unit=self.hass.config.units.temperature_unit
            batch=self.archive.prepare(plan,time(),unit)
            if batch:
                key=self.archive.key
                start,end=batch
                result=await read_batch(self.hass,plan,start,end,unit)
                if self.archive_removed:return
                self.archive.accept(key,start,end,result,time())
                # Persist accepted batches even if no live analysis was due.
                if not (set(self.errors)-{"events","storage_save"}):
                    self.store.async_delay_save(self.snapshot,10)
            attrs["thermal_archive"]=self.archive_report()
        except Exception as error:
            self.archive.status="error"
            self.archive.error=type(error).__name__
            self.archive_retry_at=time()+300
            attrs["thermal_archive"]=self.archive_report()
            _LOGGER.warning("AHS Control Recorder import: %s",error)
        finally:
            self.archive_busy=False
        if not self.archive_removed:self.async_write_ha_state()

    def sample(self):
        now=time()
        def read(domain,suffix):
            return self.hass.states.get(self.eid(domain,suffix))
        def raw(domain,suffix):
            state=read(domain,suffix)
            return state.state if state else None
        def numeric(state, max_age=None, temp=False):
            if not usable_state(state,now,max_age):
                return None
            try:
                value=float(state.state)
                if temp:
                    value=TemperatureConverter.convert(value,state.attributes["unit_of_measurement"],UnitOfTemperature.CELSIUS)
                return value if isfinite(value) and (not temp or -60<=value<=100) else None
            except (TypeError,ValueError,KeyError,HomeAssistantError):
                return None
        def sensor(suffix,temp=False,age=THERMAL_MAX):
            return numeric(read("sensor",suffix),age,temp)
        flags=[raw("binary_sensor",s) for s in ("compressor_running","status_bit_1_defrosting","load_output_auxiliary_heat_source")]
        outdoor=sensor("outdoor_ambient_temperature",True)
        flow=sensor("water_outlet_temperature",True)
        water=sensor("water_flow",age=DYNAMIC_MAX)
        hz=sensor("compressor_operating_frequency",age=DYNAMIC_MAX)
        hz_held=False
        # A live hydraulic-module reading corroborates bridge activity, not the frequency itself.
        heartbeat=sensor("ability_of_hydraulic_module",age=300)
        if hz is None and (water is not None or heartbeat is not None) and flags==["on","off","off"]:
            hz=sensor("compressor_operating_frequency",age=THERMAL_MAX)
            hz_held=hz is not None and hz>0
            if not hz_held:
                hz=None
        weather=raw("switch","weather_compensation_zone_1")
        target=(numeric(read("sensor","climate_curve_t1s_calculated_value_1"),temp=True) if weather=="on" else
                numeric(read("number","set_water_temperature_t1s_zone_1"),temp=True) if weather=="off" else None)
        meter=self.source_options.get("meter") or self.eid("sensor","electricity_consumption")
        energy=self.hass.states.get(meter)
        kwh=numeric(energy,ENERGY_MAX)
        factor=({"Wh":0.001,"kWh":1,"MWh":1000}.get(energy.attributes.get("unit_of_measurement")) if energy else None)
        room_values=[]
        contributors=[]
        room_reports=[]
        room_details={}
        room_config=self.source_options.get("room_config",{})
        comfort=self.source_options.get("comfort",22.0)
        for entity,name in sorted(self.source_options.get("temperatures",{}).items()):
            cfg=room_config.get(entity,{})
            room_details[entity]={"name":name,"target":cfg.get("target",comfort),"circuits":cfg.get("circuits",{}),"temp":None,"stamp":None}
            state=self.hass.states.get(entity)
            if not usable_state(state,now,ROOM_MAX):
                continue
            if entity.startswith("climate."):
                try:
                    value=TemperatureConverter.convert(float(state.attributes["current_temperature"]), self.hass.config.units.temperature_unit,UnitOfTemperature.CELSIUS)
                except (KeyError,TypeError,ValueError,HomeAssistantError):
                    continue
            else:
                value=numeric(state,temp=True)
            if value is not None and isfinite(value):
                contributors.append(entity)
                room_values.append(value)
                stamp=now-age_seconds(state,now)
                room_reports.append(stamp)
                room_details[entity].update(temp=value,stamp=stamp)
        key=sha256("|".join([self.prefix,meter,*contributors]).encode()).hexdigest()[:16]
        curve="Manual" if weather=="off" else "Curba "+str(raw("number","weather_compensation_curve_zone_1"))
        if weather=="on" and numeric(read("number","weather_compensation_curve_zone_1"))==9:
            curve+=" ("+", ".join(str(raw("number",s)) for s in ("t4h1","t1seth1","t4h2","t1seth2"))+")"
        return dict(t=now,valid=all(v is not None for v in (outdoor,flow,water,hz)) and all(f in ("on","off") for f in flags),
            key=key,curve=curve,mode=raw("select","operational_mode"),outside=outdoor,flow=flow,back=sensor("water_inlet_temperature",True),hz=hz,water=water,hz_held=hz_held,
            compressor=flags[0]=="on",defrost=flags[1]=="on",ahs=flags[2]=="on",
            target=target if target is not None and 5<=target<=70 else None,
            energy=kwh*factor if kwh is not None and factor is not None else None,
            room=sum(room_values)/len(room_values) if room_values else None,
            room_stamp=min(room_reports) if room_reports else None,room_sources=len(contributors),room_details=room_details)

    def snapshot(self):
        return {**self.model.snapshot(), "system": self.hybrid.snapshot(), "observations_v2": self.observations.snapshot(), "thermal_v1":self.thermal_model.snapshot(), "thermal_archive_v1":self.archive.snapshot()}

    def boiler_root(self):
        ids = [eid for eid in self.hass.states.async_entity_ids("sensor") if eid.endswith("_ariston_ch_flow_temp")]
        return ids[0].split(".", 1)[1].removesuffix("_ch_flow_temp") if len(ids) == 1 else None

    def boiler_id(self, root, domain, suffix):
        if not root:
            return None
        direct = f"{domain}.{root}_{suffix}"
        if self.hass.states.get(direct):
            return direct
        ids = [eid for eid in self.hass.states.async_entity_ids(domain) if eid.endswith(f"{root}_{suffix}")]
        return ids[0] if len(ids) == 1 else None

    def system_sample(self, p):
        root = self.boiler_root()
        now = p["t"]

        def state(domain, suffix):
            eid = self.boiler_id(root, domain, suffix)
            s = self.hass.states.get(eid) if eid else None
            if not usable_state(s,now,BOILER_MAX if domain=="sensor" else None):
                return None
            return s.state

        def temp(suffix):
            try:
                value = float(state("sensor", suffix))
                return value if isfinite(value) and -60 <= value <= 100 else None
            except (TypeError, ValueError):
                return None

        key = sha256(f"{p['key']}|{root or ''}".encode()).hexdigest()[:16]
        result = {"t": now, "key": key, "source": None, "outside": p["outside"], "room": p["room"]}
        flame = state("binary_sensor", "is_flame_on")
        if not p["valid"] or p["defrost"] or p["mode"] != "Heat":
            return result
        if p["ahs"] and not p["compressor"] and flame in ("on", "off"):
            weather = state("switch", "automatic_thermoregulation")
            result.update(source="AHS", active=flame=="on", flow=temp("ch_flow_temp"),
                          back=temp("ch_return_temp"), target=temp("ch_flow_setpoint_temp"),
                          regime=("Manual" if weather=="off" else "Meteo (curbă neexpusă)" if weather=="on" else None))
        elif not p["ahs"] and flame=="off":
            # Unknown flame (missing boiler or unavailable flag) stays
            # unknown: it must not be learned as "boiler off" / pure PDC.
            result.update(source="PDC", active=p["compressor"], flow=p["flow"],
                          back=p.get("back"), target=p["target"], regime=p["curve"])
        return result

    def observation_sample(self, p):
        # Validate each signal independently, preserving stable configuration values.
        now=p["t"]
        def get(domain,suffix):
            return self.hass.states.get(self.eid(domain,suffix))
        def val(state, kind, age=None):
            if not usable_state(state,now,age):
                return None
            try:
                v=float(state.state)
                unit=state.attributes.get("unit_of_measurement")
                if kind=="temperature":
                    if unit not in ("°C","°F","K"):
                        return None
                    v=TemperatureConverter.convert(v,unit,UnitOfTemperature.CELSIUS)
                    return v if isfinite(v) and -60<=v<=100 else None
                if kind=="energy":
                    factor={"Wh":.001,"kWh":1,"MWh":1000}.get(unit)
                    return v*factor if factor and isfinite(v) and v>=0 else None
                if kind=="power":
                    factor={"W":.001,"kW":1}.get(unit)
                    return v*factor if factor and isfinite(v) and 0<=v*factor<=100 else None
                return v if isfinite(v) and v>=0 else None
            except (ValueError,TypeError,KeyError,HomeAssistantError):
                return None
        def flag(state):
            return {"on":True,"off":False}.get(state.state) if state else None
        def temp(suffix,age=THERMAL_MAX):
            return val(get("sensor",suffix),"temperature",age)
        root=self.boiler_root()
        def boiler(domain,suffix):
            eid=self.boiler_id(root,domain,suffix)
            return self.hass.states.get(eid) if eid else None
        def bt(suffix,age=BOILER_MAX):
            return val(boiler("sensor",suffix),"temperature",age)
        bw=flag(boiler("switch","automatic_thermoregulation"))
        # Binary flags may remain unchanged for hours. They describe the last reported
        # HA state, not independent proof of a fresh cloud request. Thermal readings
        # retain age checks; unavailable flags are never treated as OFF.
        meter_id=self.source_options.get("meter") or self.eid("sensor","electricity_consumption")
        manual_state=boiler("number","heating_flow_temperature_1")
        manual=val(manual_state,"temperature")
        if manual is None and usable_state(manual_state,now) and not manual_state.attributes.get("unit_of_measurement"):
            try:
                candidate=float(manual_state.state)
                manual=candidate if isfinite(candidate) and 5<=candidate<=90 else None
            except (TypeError,ValueError):
                pass
        effective=bt("ch_flow_setpoint_temp")
        target=manual if bw is False else effective if bw is True else None
        # A native Ariston CH request is optional; do not infer CH from DHW flame.
        ch=flag(boiler("binary_sensor","ch_heat_request_1"))
        def stamp(state):
            # Counter reporting time, so jump plausibility is judged over the
            # counter's own interval, not the one-minute sample interval.
            try:
                return (getattr(state,"last_reported",None) or state.last_updated).timestamp()
            except (AttributeError,TypeError,ValueError,OverflowError):
                return None
        counter_states={"electric":self.hass.states.get(meter_id),
                        "produced":get("sensor","power_output"),
                        "gas":boiler("sensor","central_heating_gas_consumption"),
                        "boiler_electric":boiler("sensor","central_heating_electricity_consumption")}
        counters={"electric":val(counter_states["electric"],"energy",ENERGY_MAX),
                  "produced":val(counter_states["produced"],"energy",ENERGY_MAX),
                  "gas":val(counter_states["gas"],"energy",ENERGY_MAX),
                  "boiler_electric":val(counter_states["boiler_electric"],"energy",ENERGY_MAX)}
        return dict(t=now,key=p["key"],meter_key=meter_id+"|"+str(root),mode=p["mode"],regime=p["curve"],
            outside=p["outside"],room=p["room"],room_stamp=p["room_stamp"],flow=p["flow"],back=p.get("back"),target=p["target"],hz=p["hz"],water=p["water"],
            compressor=flag(get("binary_sensor","compressor_running")),defrost=flag(get("binary_sensor","status_bit_1_defrosting")),
            ahs=flag(get("binary_sensor","load_output_auxiliary_heat_source")),flame=flag(boiler("binary_sensor","is_flame_on")) if root else None,ch_request=ch,
            boiler_regime=("Manual" if bw is False else "Meteo" if bw is True else None),
            boiler_flow=bt("ch_flow_temp"),boiler_back=bt("ch_return_temp"),boiler_target=target if target is not None and 5<=target<=90 else None,
            thermal=val(get("sensor","ability_of_hydraulic_module"),"power",DYNAMIC_MAX),
            electric=counters["electric"],electric_stamp=stamp(counter_states["electric"]) if counters["electric"] is not None else None,
            produced=counters["produced"],produced_stamp=stamp(counter_states["produced"]) if counters["produced"] is not None else None,
            gas=counters["gas"],gas_stamp=stamp(counter_states["gas"]) if counters["gas"] is not None else None,
            boiler_electric=counters["boiler_electric"],boiler_electric_stamp=stamp(counter_states["boiler_electric"]) if counters["boiler_electric"] is not None else None)

    def signal_diagnostics(self,sample):
        now=sample["t"]
        signals={}
        for key,domain,suffix,limit in (
            ("outside","sensor","outdoor_ambient_temperature",THERMAL_MAX),
            ("flow","sensor","water_outlet_temperature",THERMAL_MAX),
            ("back","sensor","water_inlet_temperature",THERMAL_MAX),
            ("water","sensor","water_flow",DYNAMIC_MAX),
            ("hz","sensor","compressor_operating_frequency",DYNAMIC_MAX),
        ):
            state=self.hass.states.get(self.eid(domain,suffix))
            age=age_seconds(state,now)
            signals[key]={"age_seconds":round(age) if age is not None else None,"limit_seconds":limit,
                          "valid":sample.get(key) is not None,"held":key=="hz" and sample.get("hz_held",False)}
        signals["room"]={"age_seconds":round(now-sample["room_stamp"]) if sample["room_stamp"] is not None else None,
                         "limit_seconds":ROOM_MAX,"valid":sample["room"] is not None,
                         "sources":sample["room_sources"],"configured":len(self.source_options.get("temperatures",{}))}
        return signals

    @callback
    def update_model(self,minute):
        attrs=self._attr_extra_state_attributes
        attrs["last_attempt"]=int(time())
        try:
            sample=self.sample()
            attrs["last_sample"]=int(sample["t"])
            attrs["signals"]=self.signal_diagnostics(sample)
            attrs["learning_error_details"]=dict(self.error_details)
            self.recovered("sample")
        except Exception as error:
            self.failure("sample",error)
            self._attr_native_value="Eroare citire"
            return
        comfort=self.source_options.get("comfort",22.0)
        analyze=(not minute or sample["t"]-self.last_analysis>=295 or bool(self.errors)
                 or not (attrs.get("observations") or {}).get("samples",0))
        if analyze:
            self.last_analysis=sample["t"]
        embedded = bool(self.entry.options.get("thermelyvo_embedded"))
        stages = ("legacy", "hybrid", "observations") if embedded else ("legacy", "hybrid", "observations", "thermal")
        if embedded:
            self.recovered("thermal")
            # Keep source models and counters, not a second dwelling-learning pipeline.
            sample = {**sample, "room": None, "room_stamp": None}
            attrs["signals"].pop("room", None)
        for stage in stages:
            try:
                if stage=="legacy":
                    self.model.observe(sample,minute,comfort)
                    if analyze:
                        attrs["insights"]=self.model.insights(sample,comfort)
                        attrs["trend"]=list(self.model.trend)
                elif stage=="hybrid":
                    system=self.system_sample(sample)
                    self.hybrid.observe(system,minute)
                    if analyze:
                        attrs["system_insights"]=self.hybrid.insights(system)
                elif stage=="observations":
                    observed=self.observation_sample(sample)
                    if embedded:
                        # Source analysis must not continue learning room response.
                        observed = {**observed, "room": None, "room_stamp": None}
                    self.observations.observe(observed,minute)
                    if analyze:
                        attrs["observations"]=self.observations.report(observed,comfort,len(self.model.cycles))
                        def meta(suffix):
                            state=self.hass.states.get(self.eid("sensor",suffix))
                            return state.state if state else None
                        try:
                            capacity=float(meta("unit_capacity"))
                        except (TypeError,ValueError):
                            capacity=None
                        attrs["technical_reference"]=technical_diagnostic(observed,capacity,meta("home_appliance_sub_type"),meta("home_appliance_type"))
                else:
                    observed=self.observation_sample(sample)
                    observed["phase"]=observed_source(observed)
                    sun=self.hass.states.get("sun.sun")
                    observed["night"]=bool(sun and sun.state=="below_horizon")
                    # Live calibration may accept held interior values only while their
                    # report age is bounded; hydraulic and thermal power are checked separately.
                    observed["physical_fresh"]=(sample.get("water") is not None
                        and observed.get("thermal") is not None
                        and sample.get("outside") is not None)
                    power_id=self.source_options.get("thermal_power_sensor")
                    power=self.hass.states.get(power_id) if power_id else None
                    observed["electric_kw"]=None
                    if usable_state(power,observed["t"],DYNAMIC_MAX):
                        factor={"W":.001,"kW":1}.get(power.attributes.get("unit_of_measurement"))
                        try:
                            value=float(power.state)
                            if factor and isfinite(value) and 0<=value*factor<=100:
                                observed["electric_kw"]=value*factor
                        except (TypeError,ValueError):
                            pass
                    # Compare intentional settings, never reset the baseline for changing weather targets.
                    def setting(domain,suffix):
                        state=self.hass.states.get(self.eid(domain,suffix))
                        return state.state if state and state.state not in ("unknown","unavailable") else None
                    root=self.boiler_root()
                    def boiler_setting(domain,suffix):
                        eid=self.boiler_id(root,domain,suffix)
                        state=self.hass.states.get(eid) if eid else None
                        return state.state if state and state.state not in ("unknown","unavailable") else None
                    weather=setting("switch","weather_compensation_zone_1")
                    selected_curve=setting("number","weather_compensation_curve_zone_1")
                    ready=(sample["mode"] in ("Heat","Cool","Auto") and weather in ("on","off")
                           and (weather!="on" or selected_curve is not None)
                           and (weather!="off" or setting("number","set_water_temperature_t1s_zone_1") is not None))
                    if weather=="on" and selected_curve in ("9","9.0"):
                        ready=ready and all(setting("number",k) is not None for k in ("t4h1","t1seth1","t4h2","t1seth2"))
                    settings={"_ready":ready,"prefix":self.prefix,"curve":sample["curve"],"mode":sample["mode"],
                              "manual":setting("number","set_water_temperature_t1s_zone_1") if sample["curve"]=="Manual" else None,
                              "ahs_min":setting("number","t4hmin"),"ahs_trigger":setting("number","ambient_temperature_trigger_for_ahs"),
                              "boiler_weather":boiler_setting("switch","automatic_thermoregulation"),
                              "boiler_manual":boiler_setting("number","heating_flow_temperature_1") if boiler_setting("switch","automatic_thermoregulation")=="off" else None,
                              "boiler_offset":boiler_setting("number","heating_flow_offset_1"),
                              "rooms":{k:{"target":v["target"],"circuits":v["circuits"]} for k,v in sample["room_details"].items()},
                              "revision":self.source_options.get("thermal_revision",""),"power_sensor":power_id}
                    self.thermal_model.observe(observed,sample["room_details"],settings,minute)
                    if minute or analyze or not attrs.get("thermal_model"):
                        attrs["thermal_model"]=self.thermal_model.report(observed,sample["room_details"])
                    if analyze:
                        attrs["thermal_archive"]=self.archive_report()
                self.recovered(stage)
            except Exception as error:
                self.failure(stage,error)
        if not (set(self.errors)-{"storage_save","events"}) and analyze:
            try:
                self.store.async_delay_save(self.snapshot,10)
                self.recovered("storage_save")
            except Exception as error:
                self.failure("storage_save",error)
        self._attr_native_value=("Observare parțială" if self.errors else
                                 "Observare" if sample["valid"] else "Date incomplete")
        attrs["learning_enabled"]=True
