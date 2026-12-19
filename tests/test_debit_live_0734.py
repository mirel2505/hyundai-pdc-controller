"""0.7.34: live Modbus flow + saving a physical adjustment (19 Dec 2026).

Mirel adjusted the flow meters, entered all 11 readings (Bucătărie
0.9/0.8 l/min etc.) and "Finalizează reglajele" failed with the generic
``mark_directly_adjusted_valves`` / ``invalid_observation``. The panel
also called the Modbus source flow "too old": the measurement window
rejected a correct, unchanged flow value whose last report was older
than 90 s, the same report-on-change pattern fixed for the operating
mode in 0.7.31.
"""
import asyncio
import sys
import types
import unittest
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for _name in ("custom_components", "custom_components.hyundai_controller",
              "custom_components.hyundai_controller.thermelyvo_engine"):
    if _name not in sys.modules:
        _mod = types.ModuleType(_name)
        _mod.__path__ = [str(ROOT / _name.replace(".", "/"))]
        sys.modules[_name] = _mod
for _name in ("homeassistant", "homeassistant.helpers",
              "homeassistant.helpers.event", "homeassistant.util",
              "homeassistant.util.dt"):
    if _name not in sys.modules:
        _mod = types.ModuleType(_name)
        _mod.__path__ = []
        sys.modules[_name] = _mod

NOW = datetime(2026, 12, 19, 14, 15, tzinfo=timezone.utc)
sys.modules["homeassistant.helpers.event"].async_track_time_interval = (
    lambda *a, **k: (lambda: None))
_dt = sys.modules["homeassistant.util.dt"]
_dt.utcnow = lambda: NOW
sys.modules["homeassistant.util"].dt = _dt

from custom_components.hyundai_controller.thermelyvo_engine import (  # noqa: E402
    hydraulic_runtime)
from custom_components.hyundai_controller.thermelyvo_engine.journal_store import (  # noqa: E402
    HydraulicJournal)

ROOMS = ["Dormitor Copii", "Dressing", "Dormitor Oaspeți", "Vestibul",
         "Vestibul", "Living", "Living", "Baie Adulți", "Bucătărie",
         "Bucătărie", "Dormitor Matrimonial"]
REFERENCE_FLOWS = [2.0, 2.9, 2.0, 3.0, 3.1, 2.2, 2.8, 2.8, 1.1, 1.0, 2.1]


def topology():
    return {
        "floors": [{"id": "f1", "name": "Etaj"}],
        "zones": [{"id": "z1", "name": "Încălzire", "circuit_control": "manual"}],
        "manifolds": [{"id": "m1", "name": "Distribuitor", "zone_id": "z1",
                       "floor_id": "f1"}],
        "rooms": [{"id": f"r{i}", "name": name, "floor_id": "f1"}
                  for i, name in enumerate(ROOMS, 1)],
        "circuits": [{"id": f"c{i}", "manifold_id": "m1", "position": i,
                      "name": f"Pas {i}", "room_id": f"r{i}"}
                     for i in range(1, 12)],
        "sources": [{"id": "hp", "zone_ids": ["z1"]}],
        "telemetry": [
            {"group": "sources", "owner_id": "hp", "role": "flow",
             "entity_id": "sensor.hp_water_flow"},
            {"group": "sources", "owner_id": "hp",
             "role": "supply_temperature",
             "entity_id": "sensor.hp_supply"},
            {"group": "sources", "owner_id": "hp",
             "role": "compressor_frequency",
             "entity_id": "sensor.hp_frequency"},
        ],
    }


class Store:
    def __init__(self, data):
        self.data = deepcopy(data)

    async def async_load(self):
        return deepcopy(self.data)

    async def async_save(self, data):
        self.data = deepcopy(data)


def journal_with_reference():
    flows = {f"c{i}": v for i, v in enumerate(REFERENCE_FLOWS, 1)}
    entry = {"id": "ref1", "phase": "adjustment", "manifold_id": "m1",
             "timestamp": "2026-12-13T19:33:54+00:00",
             "flows_lmin": flows, "adjusted_circuit_ids": list(flows),
             "context": {"source_flow": {"entity_id": "sensor.hp_water_flow"}}}
    store = Store({
        "entries": [entry], "reviews": [],
        "valve_positions": {
            "c3": {"manifold_id": "m1", "fully_open": True},
            "c8": {"manifold_id": "m1", "fully_open": True}},
    })
    journal = HydraulicJournal(store)
    return journal


class State:
    def __init__(self, state, age_seconds, unit=None):
        self.state = state
        stamp = NOW - timedelta(seconds=age_seconds)
        self.last_reported = stamp
        self.last_updated = stamp
        self.attributes = {"unit_of_measurement": unit} if unit else {}


class Hass:
    def __init__(self, states):
        self._states = states

    @property
    def states(self):
        outer = self

        class _States:
            @staticmethod
            def get(entity_id):
                return outer._states.get(entity_id)
        return _States()


class FullyOpenChangeMessageTest(unittest.TestCase):
    def test_error_names_the_circuit_and_save_succeeds_after_tick(self):
        async def run():
            journal = journal_with_reference()
            await journal.async_load()
            topo = topology()
            advice = {"rooms": {
                "r9": {"direction": "observe", "confidence": 0.35,
                       "review_candidate": {"direction": "decrease"},
                       "circuits": [{"id": "c9", "manifold_id": "m1",
                                     "position": 9},
                                    {"id": "c10", "manifold_id": "m1",
                                     "position": 10}]},
                "r8": {"direction": "observe", "confidence": 0.716,
                       "review_candidate": {"direction": "increase"},
                       "circuits": [{"id": "c8", "manifold_id": "m1",
                                     "position": 8,
                                     "direction_limit": "fully_open"}]}}}
            session = await journal.async_session_action(
                topo, "m1", "start", advice=advice)
            await journal.async_session_action(
                topo, "m1", "ready", token=session["token"], confirmed=True)
            readings = {f"c{i}": v for i, v in
                        enumerate(REFERENCE_FLOWS, 1)}
            readings.update({"c9": 0.9, "c10": 0.8, "c11": 1.8})
            # "Deschis complet" was unticked for circuit 3, but circuit 3
            # is not ticked "Reglat fizic": the error must say exactly
            # which circuit, not a generic validation failure.
            with self.assertRaises(ValueError) as ctx:
                await journal.async_append(
                    topo, "m1", readings, phase="adjustment",
                    previous_id="ref1", hub_workflow=True,
                    session_token=session["token"], source_total_m3h=1.03,
                    adjusted_circuit_ids=["c9", "c10", "c11"],
                    fully_open_ids=["c8"])
            message = str(ctx.exception)
            self.assertIn("mark_directly_adjusted_valves", message)
            self.assertIn("3", message)
            self.assertIn("Dormitor Oaspeți", message)
            # Nothing was saved by the failed attempt.
            self.assertEqual(len(journal.entries), 1)
            # Ticking "Reglat fizic" for circuit 3 lets the very same
            # readings save: the entered values are not lost.
            saved = await journal.async_append(
                topo, "m1", readings, phase="adjustment",
                previous_id="ref1", hub_workflow=True,
                session_token=session["token"], source_total_m3h=1.03,
                adjusted_circuit_ids=["c3", "c9", "c10", "c11"],
                fully_open_ids=["c8"])
            self.assertEqual(saved["flows_lmin"]["c9"], 0.9)
            self.assertEqual(saved["flows_lmin"]["c10"], 0.8)
            self.assertEqual(saved["fully_open_circuit_ids"], ["c8"])
            # The frozen recommendation is saved with the observation:
            # what the algorithm said vs what he physically did.
            rec = saved["recommended_directions"]
            self.assertEqual(rec["c9"]["candidate_direction"], "decrease")
            self.assertEqual(rec["c10"]["candidate_direction"], "decrease")
            self.assertEqual(rec["c8"]["candidate_direction"], "increase")
            self.assertEqual(rec["c8"]["direction_limit"], "fully_open")
            self.assertAlmostEqual(rec["c8"]["confidence"], 0.716)
            self.assertIsNone(journal.adjustment_session)
        asyncio.run(run())


class PersistentFlowTest(unittest.TestCase):
    def test_unchanged_flow_with_live_communication_is_current(self):
        # Flow value unchanged for an hour (report-on-change Modbus),
        # but supply temperature reported a minute ago: the link is
        # alive, so 1.03 m3/h is the current flow, not "too old".
        hass = Hass({
            "sensor.hp_water_flow": State("1.03", 3600, "m3/h"),
            "sensor.hp_supply": State("34", 60, "°C"),
            "sensor.hp_frequency": State("35", 3600, "Hz"),
        })
        self.assertEqual(
            hydraulic_runtime.read_flow(
                hass, "sensor.hp_water_flow", topology()),
            1.03)

    def test_dead_communication_still_rejects_old_flow(self):
        hass = Hass({
            "sensor.hp_water_flow": State("1.03", 3600, "m3/h"),
            "sensor.hp_supply": State("34", 3600, "°C"),
            "sensor.hp_frequency": State("35", 3600, "Hz"),
        })
        self.assertIsNone(
            hydraulic_runtime.read_flow(
                hass, "sensor.hp_water_flow", topology()))

    def test_unavailable_flow_is_rejected(self):
        hass = Hass({
            "sensor.hp_water_flow": State("unavailable", 10, "m3/h"),
            "sensor.hp_supply": State("34", 60, "°C"),
        })
        self.assertIsNone(
            hydraulic_runtime.read_flow(
                hass, "sensor.hp_water_flow", topology()))

    def test_fresh_flow_needs_no_communication_proof(self):
        hass = Hass({"sensor.hp_water_flow": State("1.53", 9, "m3/h")})
        self.assertEqual(
            hydraulic_runtime.read_flow(
                hass, "sensor.hp_water_flow", topology()),
            1.53)


class FrontendLiveFlowTest(unittest.TestCase):
    def test_panel_updates_live_flow_every_second_from_ha_states(self):
        frontend = (ROOT / "custom_components/hyundai_controller"
                    / "thermelyvo_engine/frontend/panel.js").read_text()
        # Live total is computed from the pushed HA states (not only
        # from the 30 s overview refresh) and the floats are updated
        # in place once a second.
        self.assertTrue("liveTotalFromStates" in frontend)
        self.assertTrue("updateLiveFlowmeters" in frontend)
        self.assertTrue("1000" in frontend)
        # Restarting the measurement window must not erase the
        # readings already entered.
        self.assertTrue("clearReadings()" not in frontend)
        # Recommendation beside every circuit in the adjustment form.
        self.assertTrue("circuitRecommendation" in frontend)
        self.assertTrue("Recomandare la începerea reglajului" in frontend)


if __name__ == "__main__":
    unittest.main()
