"""Run the real learning class against a minimal HA lifecycle double."""
import asyncio
import importlib
from pathlib import Path
from datetime import datetime, timezone
from types import ModuleType, SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch
import sys

ROOT=Path(__file__).parents[1]/"custom_components/hyundai_controller"

class Sensor:
    # Match the read-only property of Home Assistant Entity, inherited by SensorEntity.
    @property
    def enabled(self): return True
    async def async_added_to_hass(self): pass
    async def async_will_remove_from_hass(self): pass
    def async_on_remove(self,fn): pass
    def async_write_ha_state(self): self.writes=getattr(self,"writes",0)+1

class Store:
    def __init__(self,*args,**kwargs):
        self.raw={}
        self.saved=[]
    async def async_load(self):
        if isinstance(self.raw,Exception): raise self.raw
        return self.raw
    def async_delay_save(self,fn,delay): self.saved.append(fn())
    async def async_save(self,value): self.saved.append(value)

class HAError(Exception): pass

class Converter:
    @staticmethod
    def convert(value,src,dst):
        if src!="°C" or dst!="°C": raise HAError("unit")
        return value

def stub(name,**values):
    module=ModuleType(name)
    module.__dict__.update(values)
    return module

class States(dict):
    def async_entity_ids(self,domain): return [x for x in self if x.startswith(domain+".")]

class LifecycleTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        pkg=stub("learning_test_pkg",__path__=[str(ROOT)])
        mods={
          "learning_test_pkg":pkg,
          "homeassistant":stub("homeassistant",__path__=[]),
          "homeassistant.components":stub("homeassistant.components",__path__=[]),
          "homeassistant.components.sensor":stub("homeassistant.components.sensor",SensorEntity=Sensor),
          "homeassistant.const":stub("homeassistant.const",UnitOfTemperature=SimpleNamespace(CELSIUS="°C")),
          "homeassistant.core":stub("homeassistant.core",callback=lambda f:f),
          "homeassistant.exceptions":stub("homeassistant.exceptions",HomeAssistantError=HAError),
          "homeassistant.helpers":stub("homeassistant.helpers",__path__=[]),
          "homeassistant.helpers.event":stub("homeassistant.helpers.event",async_track_state_change_event=lambda *a:lambda:None,async_track_time_interval=lambda *a:lambda:None),
          "homeassistant.helpers.storage":stub("homeassistant.helpers.storage",Store=Store),
          "homeassistant.util":stub("homeassistant.util",__path__=[]),
          "homeassistant.util.unit_conversion":stub("homeassistant.util.unit_conversion",TemperatureConverter=Converter),
        }
        self.modules=patch.dict(sys.modules,mods)
        self.modules.start()
        self.m=importlib.import_module("learning_test_pkg.learning")
        self.addCleanup(self.modules.stop)
        self.now=200000
        self.clock=patch.object(self.m,"time",lambda:self.now)
        self.clock.start()
        self.addCleanup(self.clock.stop)

    def engine(self,enabled=True):
        entry=SimpleNamespace(entry_id="fake",data={"prefix":"mock"},options={"learning":enabled,"temperatures":{"sensor.room":"Room"},"comfort":22})
        e=self.m.LearningSensor(entry)
        states=States()
        def add(id,val,unit=None,age=0):
            states[id]=SimpleNamespace(state=str(val),attributes={"unit_of_measurement":unit},last_reported=datetime.fromtimestamp(self.now-age,timezone.utc))
        add("sensor.room",21,"°C",3600)
        for k,v,u,a in [
            ("outdoor_ambient_temperature",-2,"°C",3600),
            ("water_outlet_temperature",35,"°C",2400),
            ("water_inlet_temperature",30,"°C",2600),
            ("water_flow",1.55,"m3/h",10),
            ("compressor_operating_frequency",75,"Hz",10),
            ("climate_curve_t1s_calculated_value_1",35,"°C",100000),
            ("electricity_consumption",1188,"kWh",3600),
            ("power_output",7566,"kWh",3600),
            ("ability_of_hydraulic_module",8,"kW",10),
        ]: add("sensor.mock_"+k,v,u,a)
        for k,v in [("compressor_running","on"),("status_bit_1_defrosting","off"),("load_output_auxiliary_heat_source","off")]:add("binary_sensor.mock_"+k,v)
        add("select.mock_operational_mode","Heat")
        add("switch.mock_weather_compensation_zone_1","on")
        add("number.mock_weather_compensation_curve_zone_1",1)
        add("sensor.synthetic_ariston_ch_flow_temp",40,"°C")
        add("sensor.synthetic_ariston_ch_return_temp",35,"°C")
        add("switch.synthetic_ariston_automatic_thermoregulation","off")
        add("number.synthetic_ariston_heating_flow_temperature_1",45)
        add("binary_sensor.synthetic_ariston_is_flame_on","off")
        e.hass=SimpleNamespace(states=states,config=SimpleNamespace(units=SimpleNamespace(temperature_unit="°C")))
        return e

    async def test_hourly_values_and_initialization(self):
        e=self.engine()
        await e.async_added_to_hass()
        self.assertTrue(e.ready)
        self.assertEqual(e._attr_native_value,"Observare")
        self.assertEqual(e.sample()["room"],21)
        self.assertEqual(e.sample()["target"],35)
        self.assertEqual(e.observation_sample(e.sample())["boiler_target"],45)
        self.assertEqual(e._attr_extra_state_attributes["observations"]["version"],2)
        await e.tick(None)
        self.assertEqual(e.writes,1)

    async def test_pause_does_not_save_or_delete_history(self):
        e=self.engine(False)
        await e.async_added_to_hass()
        self.assertEqual(e._attr_native_value,"Pauză")
        await e.tick(None)
        await e.async_will_remove_from_hass()
        self.assertFalse(e.store.saved)

    async def test_failed_restore_retries_without_overwriting(self):
        e=self.engine()
        e.store=Store()
        e.store.raw=ValueError("broken storage")
        await e.restore_models()
        self.assertFalse(e.ready)
        self.assertEqual(e._attr_native_value,"Eroare istoric")
        self.assertFalse(e.store.saved)
        e.store.raw={}
        await e.tick(None)
        self.assertTrue(e.ready)
        self.assertNotIn("storage_load",e.errors)

    async def test_one_model_failure_is_isolated(self):
        e=self.engine()
        await e.async_added_to_hass()
        def broken(*args): raise RuntimeError("legacy failure")
        e.model.observe=broken
        self.now+=60
        await e.tick(None)
        self.assertEqual(e._attr_native_value,"Observare parțială")
        self.assertIn("legacy",e.errors)
        self.assertEqual(e.observations.current["samples"],1)
        self.assertEqual(e.writes,1)

    async def test_learning_preference_does_not_override_registry_enabled(self):
        for enabled in (True,False):
            e=self.engine(enabled)
            self.assertTrue(e.enabled)
            self.assertEqual(e._learning_enabled,enabled)
            with self.assertRaises(AttributeError):
                e.enabled=False
            await e.async_added_to_hass()
            self.assertEqual(e._attr_extra_state_attributes["learning_enabled"],enabled)


    async def test_unlabelled_ariston_temperature_and_unknown_units(self):
        e=self.engine()
        await e.async_added_to_hass()
        self.assertEqual(e.observation_sample(e.sample())["boiler_target"],45)
        e.hass.states["sensor.synthetic_ariston_ch_flow_temp"].attributes["unit_of_measurement"]="bad"
        self.now+=60
        await e.tick(None)
        self.assertNotIn("observations",e.errors)
        self.assertEqual(e._attr_extra_state_attributes["observations"]["samples"],1)
        self.assertIsNone(e.observation_sample(e.sample())["boiler_flow"])

    async def test_held_frequency_requires_live_bridge_and_heating(self):
        e=self.engine()
        hz=e.hass.states["sensor.mock_compressor_operating_frequency"]
        hz.last_reported=datetime.fromtimestamp(self.now-3000,timezone.utc)
        self.assertEqual(e.sample()["hz"],75)
        self.assertTrue(e.sample()["hz_held"])
        e.hass.states["binary_sensor.mock_status_bit_1_defrosting"].state="on"
        self.assertIsNone(e.sample()["hz"])

    async def test_thermal_model_collects_rooms_and_persists(self):
        e=self.engine()
        await e.async_added_to_hass()
        self.assertIn("thermal_model",e._attr_extra_state_attributes)
        self.assertEqual(e._attr_extra_state_attributes["thermal_model"]["configured"],1)
        await e.tick(None)
        self.assertEqual(e.thermal_model.current["n"],1)
        self.assertIn("thermal_v1",e.snapshot())
        self.assertFalse(e.errors)

    async def test_recorder_disabled_does_not_break_live_model(self):
        e=self.engine()
        await e.async_added_to_hass()
        await e.tick(None)
        self.assertEqual(e._attr_extra_state_attributes["thermal_archive"]["status"],"recorder_unavailable")
        self.assertEqual(e._attr_native_value,"Observare")
        self.assertIn("thermal_archive_v1",e.snapshot())

    async def test_recorder_batch_does_not_replay_live_observations(self):
        e=self.engine()
        e.hass.config.components={"recorder"}
        async def fake_read(hass,plan,start,end,unit):
            self.assertIn("room:sensor.room",plan)
            self.assertEqual(end-start,21600)
            self.assertEqual(unit,"°C")
            return dict(windows=[],rows=25,rejected={"telemetry":2})
        await e.async_added_to_hass()
        with patch.object(self.m,"read_batch",fake_read):
            self.now+=60
            await e.tick(None)
        self.assertEqual(e.archive.report()["imported_rows"],25)
        self.assertEqual(e.observations.current["samples"],1)
        self.assertEqual(e.thermal_model.current["n"],1)
        self.assertEqual(e._attr_extra_state_attributes["thermal_archive"]["batches"],1)
        self.assertFalse(e.errors)
