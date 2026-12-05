"""Read-only local learning sensor; no networking or service calls."""
from datetime import timedelta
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


class LearningSensor(SensorEntity):
    _attr_name = "Controller PDC Învățare locală"
    _attr_should_poll = False
    _attr_icon = "mdi:chart-timeline-variant"
    _unrecorded_attributes = frozenset({"insights", "trend", "system_insights"})

    def __init__(self, entry):
        self.entry = entry
        self._attr_unique_id = f"{entry.entry_id}_learning"
        self.prefix = entry.data["prefix"]
        self.source_options = dict(entry.options)
        self.last_analysis = 0

    def eid(self, domain, suffix):
        return f"{domain}.{self.prefix}_{suffix}"

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.store = Store(self.hass, 1, f"hyundai_controller.{self.entry.entry_id}.learning", private=True)
        history = await self.store.async_load() or {}
        self.model = LocalModel(history)
        self.hybrid = HybridModel(history.get("system"))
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
        self.async_on_remove(async_track_state_change_event(self.hass, transitions, self.transition))
        self.async_on_remove(async_track_time_interval(self.hass, self.tick, timedelta(minutes=1)))
        self.update_model(False)

    async def async_will_remove_from_hass(self):
        await self.store.async_save(self.snapshot())
        await super().async_will_remove_from_hass()

    @callback
    def transition(self, event):
        self.update_model(False)
        self.async_write_ha_state()

    @callback
    def tick(self, now):
        self.update_model(True)
        self.async_write_ha_state()

    def sample(self):
        now=time()
        def read(domain,suffix):
            return self.hass.states.get(self.eid(domain,suffix))
        def raw(domain,suffix):
            state=read(domain,suffix)
            return state.state if state else None
        def numeric(state, max_age=None, temp=False):
            if not state or (max_age and now-state.last_reported.timestamp()>max_age):
                return None
            try:
                value=float(state.state)
                if temp:
                    value=TemperatureConverter.convert(value,state.attributes["unit_of_measurement"],UnitOfTemperature.CELSIUS)
                return value if isfinite(value) else None
            except (TypeError,ValueError,KeyError):
                return None
        def sensor(suffix,temp=False):
            return numeric(read("sensor",suffix),900,temp)
        flags=[raw("binary_sensor",s) for s in ("compressor_running","status_bit_1_defrosting","load_output_auxiliary_heat_source")]
        outdoor=sensor("outdoor_ambient_temperature",True)
        flow=sensor("water_outlet_temperature",True)
        water=sensor("water_flow")
        hz=sensor("compressor_operating_frequency")
        weather=raw("switch","weather_compensation_zone_1")
        target=(sensor("climate_curve_t1s_calculated_value_1",True) if weather=="on" else
                numeric(read("number","set_water_temperature_t1s_zone_1"),temp=True) if weather=="off" else None)
        meter=self.source_options.get("meter") or self.eid("sensor","electricity_consumption")
        energy=self.hass.states.get(meter)
        kwh=numeric(energy)
        factor=({"Wh":0.001,"kWh":1,"MWh":1000}.get(energy.attributes.get("unit_of_measurement")) if energy else None)
        room_values=[]
        contributors=[]
        for entity in sorted(self.source_options.get("temperatures",{})):
            state=self.hass.states.get(entity)
            if not state or state.state in ("unknown","unavailable") or now-state.last_reported.timestamp()>7200:
                continue
            if entity.startswith("climate."):
                try:
                    value=TemperatureConverter.convert(float(state.attributes["current_temperature"]), self.hass.config.units.temperature_unit,UnitOfTemperature.CELSIUS)
                except (KeyError,TypeError,ValueError):
                    continue
            else:
                value=numeric(state,temp=True)
            if value is not None and isfinite(value):
                contributors.append(entity)
                room_values.append(value)
        key=sha256("|".join([self.prefix,meter,*contributors]).encode()).hexdigest()[:16]
        curve="Manual" if weather=="off" else "Curba "+str(raw("number","weather_compensation_curve_zone_1"))
        if weather=="on" and numeric(read("number","weather_compensation_curve_zone_1"))==9:
            curve+=" ("+", ".join(str(raw("number",s)) for s in ("t4h1","t1seth1","t4h2","t1seth2"))+")"
        return dict(t=now,valid=all(v is not None for v in (outdoor,flow,water,hz)) and all(f in ("on","off") for f in flags),
            key=key,curve=curve,mode=raw("select","operational_mode"),outside=outdoor,flow=flow,back=sensor("water_inlet_temperature",True),hz=hz,water=water,
            compressor=flags[0]=="on",defrost=flags[1]=="on",ahs=flags[2]=="on",
            target=target if target is not None and 5<=target<=70 else None,
            energy=kwh*factor if kwh is not None and factor is not None else None,
            room=sum(room_values)/len(room_values) if room_values else None)

    def snapshot(self):
        return {**self.model.snapshot(), "system": self.hybrid.snapshot()}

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
            if not s or now - s.last_reported.timestamp() > 420 or s.state in ("unknown", "unavailable"):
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
        elif not p["ahs"] and (not root or flame=="off"):
            result.update(source="PDC", active=p["compressor"], flow=p["flow"],
                          back=p.get("back"), target=p["target"], regime=p["curve"])
        return result

    @callback
    def update_model(self, minute):
        sample=self.sample()
        self.model.observe(sample,minute,self.source_options.get("comfort",22.0))
        system = self.system_sample(sample)
        self.hybrid.observe(system, minute)
        self._attr_native_value = "Observare" if sample["valid"] else "Date incomplete"
        self._attr_extra_state_attributes = {
            **(getattr(self, "_attr_extra_state_attributes", None) or {}),
            "last_sample": int(sample["t"]),
        }
        if not minute or sample["t"]-self.last_analysis>=295:
            self.last_analysis=sample["t"]
            self._attr_extra_state_attributes.update({"insights":self.model.insights(sample,self.source_options.get("comfort",22.0)),
                                               "trend": list(self.model.trend)})
            self._attr_extra_state_attributes["system_insights"] = self.hybrid.insights(system)
            self.store.async_delay_save(self.snapshot,10)
