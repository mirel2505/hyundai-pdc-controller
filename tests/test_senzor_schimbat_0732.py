"""0.7.32: swapping a room temperature sensor keeps cycle and advice.

Mirel, 18 Dec 2026: Dressing got its own sensor (it had shared the
Vestibul sensor) and the recommendations vanished into "collecting"
because the configuration fingerprint changed and the evidence epoch
reset to the swap moment. The instrument changed, not the house.
"""
import asyncio
import copy
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]
ENGINE = ROOT / "custom_components/hyundai_controller/thermelyvo_engine"
sys.path.insert(0, str(ROOT))

import importlib
_pkg = types.ModuleType("engine_pkg")
_pkg.__path__ = [str(ENGINE)]
sys.modules.setdefault("engine_pkg", _pkg)
_epoch = importlib.import_module("engine_pkg.epoch_audit")
next_audit, recovered_epoch = _epoch.next_audit, _epoch.recovered_epoch
apply_directions = importlib.import_module(
    "engine_pkg.night_activation").apply_directions
_cycle = importlib.import_module("engine_pkg.night_cycle")
review_window, HOUR = _cycle.review_window, _cycle.HOUR
_scope = importlib.import_module("engine_pkg.thermal_scope")
binding_map = _scope.binding_map
fingerprint = _scope.fingerprint
fingerprint_without_sensor_identity = _scope.fingerprint_without_sensor_identity


def topology(dressing_entity="sensor.vestibul"):
    return {
        "schema_version": 1,
        "outdoor_entity_id": "sensor.outdoor",
        "floors": [], "zones": [{"id": "z1", "circuit_control": "manual"}],
        "rooms": [{"id": "dressing", "name": "Dressing", "heating_target_c": 22},
                  {"id": "vestibul", "name": "Vestibul", "heating_target_c": 22},
                  {"id": "living", "name": "Living", "heating_target_c": 22}],
        "manifolds": [{"id": "m1", "zone_id": "z1"}],
        "circuits": [{"id": "c1", "manifold_id": "m1", "room_id": "dressing", "position": 1},
                     {"id": "c2", "manifold_id": "m1", "room_id": "vestibul", "position": 2},
                     {"id": "c3", "manifold_id": "m1", "room_id": "living", "position": 3}],
        "sources": [], "telemetry": [], "hub_devices": [],
        "bindings": [
            {"id": "b1", "room_id": "dressing", "entity_id": dressing_entity},
            {"id": "b2", "room_id": "vestibul", "entity_id": "sensor.vestibul"},
            {"id": "b3", "room_id": "living", "entity_id": "sensor.living"}],
    }


SINCE = 1_700_000_000.0
SWAP = SINCE + 100 * HOUR


def seeded_audit(topo=None):
    topo = topo or topology()
    audit = next_audit({}, fingerprint(topo), SINCE, topo, SINCE)
    # Second sample with identical configuration seeds sensor bookkeeping.
    return next_audit(audit, fingerprint(topo), SINCE, topo, SINCE + 300)


class SensorSwapAuditTest(unittest.TestCase):
    def test_sensor_swap_preserves_epoch_and_is_marked(self):
        before, after = topology(), topology("sensor.dressing_new")
        self.assertNotEqual(fingerprint(before), fingerprint(after))
        self.assertEqual(fingerprint_without_sensor_identity(before),
                         fingerprint_without_sensor_identity(after))
        audit = next_audit(seeded_audit(before), fingerprint(before), SINCE, after, SWAP)
        self.assertTrue(audit["preserve_epoch"])
        self.assertEqual(audit["transitions"][-1]["reason"], "sensor_changed")
        self.assertEqual(len(audit["sensor_changes"]), 1)
        change = audit["sensor_changes"][0]
        self.assertEqual(change["room_id"], "dressing")
        self.assertEqual(change["observed_at"], SWAP)
        self.assertEqual(change["old_sensors"], [["sensor.vestibul", "", 0]])
        self.assertEqual(change["new_sensors"], [["sensor.dressing_new", "", 0]])
        # The review window stays active: no new 48 h collection.
        window = review_window(SWAP + HOUR, SINCE, SINCE)
        self.assertEqual(window["status"], "active")

    def test_real_configuration_change_still_resets(self):
        before = topology()
        after = topology("sensor.dressing_new")
        after["rooms"][0]["heating_target_c"] = 20
        audit = next_audit(seeded_audit(before), fingerprint(before), SINCE, after, SWAP)
        self.assertFalse(audit["preserve_epoch"])
        self.assertEqual(audit["transitions"][-1]["reason"],
                         "thermal_configuration_changed")
        self.assertEqual(audit["sensor_changes"], [])

    def test_recovery_of_already_reset_epoch(self):
        # Store as left by <=0.7.31 after Mirel's swap: epoch start moved
        # to the swap sample, transition changed only sensor fields.
        audit = {"transitions": [{
            "sample_revision": 7, "observed_at": SWAP,
            "reason": "thermal_configuration_changed",
            "changed_fields": ["bindings", "bindings.entity_id"],
            "hydraulic_identity_changed": False}]}
        data = {"dressing": {str(int(SINCE)): 20.7, str(int(SWAP)): 21.4},
                "living": {str(int(SINCE + 300)): 21.6}}
        self.assertEqual(recovered_epoch(audit, SWAP + 120, data), SINCE)
        # Window from the recovered epoch is active again immediately.
        window = review_window(SWAP + HOUR, SINCE, SINCE)
        self.assertEqual(window["status"], "active")
        # A non-sensor transition is never "recovered".
        audit["transitions"][0]["changed_fields"] = ["rooms", "rooms.heating_target_c"]
        self.assertIsNone(recovered_epoch(audit, SWAP + 120, data))

    def test_binding_map(self):
        self.assertEqual(binding_map(topology())["dressing"],
                         [["sensor.vestibul", "", 0]])


class SaveSamplePreserveTest(unittest.TestCase):
    def test_save_sample_keeps_since_and_epoch_on_sensor_swap(self):
        # history_persistence imports engine siblings relatively; load it
        # as part of a synthetic package pointing at the engine folder.
        persistence = importlib.import_module("engine_pkg.history_persistence")

        saved = {}

        class Store:
            async def async_save(self, value):
                saved.update(value)

        data = {"dressing": {str(int(SINCE)): 20.7}}
        result = asyncio.run(persistence.save_sample(
            Store(), data, "old-hash", SINCE, "new-hash", SWAP,
            {"dressing": 21.4}, epoch_hash="epoch-original",
            preserve_epoch=True))
        self.assertEqual(result["configuration_since"], SINCE)
        self.assertEqual(result["configuration_epoch_hash"], "epoch-original")
        self.assertEqual(result["configuration_hash"], "new-hash")
        # History is continued, not discarded.
        self.assertIn(str(int(SINCE)), result["rooms"]["dressing"])
        # Without the flag the old reset behaviour remains for real changes.
        result = asyncio.run(persistence.save_sample(
            Store(), data, "old-hash", SINCE, "new-hash", SWAP,
            {"dressing": 21.4}, epoch_hash="epoch-original"))
        self.assertEqual(result["configuration_since"], SWAP)


class ConfidenceTest(unittest.TestCase):
    def test_only_swapped_room_confidence_drops(self):
        rooms = {}
        for rid in ("dressing", "living"):
            rooms[rid] = {"status": "observed", "direction": "increase",
                          "night_relative_c": -1.0, "comparable_nights": 3,
                          "confidence": 0.9, "confidence_level": "high"}
        row = {"status": "insufficient_data",
               "night_cycle": {"status": "active", "anchor_at": SINCE,
                               "elapsed_hours": 100, "earliest_review_at": SINCE,
                               "window_start": SINCE, "window_end": SWAP,
                               "hours": 100},
               "night_review": {"status": "observed", "rooms": copy.deepcopy(rooms),
                                "nights": [], "valid_nights": 4,
                                "comparable_nights": 3},
               "rooms": {}}
        physical = {rid: {"name": rid.title(), "reference": rid,
                          "circuits": [{"id": "c-" + rid, "position": 1,
                                        "manifold_id": "m1"}]}
                    for rid in rooms}
        apply_directions(row, physical, {}, {"status": "no_adjustment"},
                         sensor_changes=[{"room_id": "dressing",
                                          "observed_at": SWAP}])
        self.assertEqual(row["status"], "review_conditions")
        self.assertEqual(row["rooms"]["dressing"]["direction"], "increase")
        self.assertEqual(row["rooms"]["living"]["direction"], "increase")
        self.assertAlmostEqual(row["rooms"]["dressing"]["confidence"], 0.63)
        self.assertEqual(row["rooms"]["living"]["confidence"], 0.9)
        self.assertEqual(row["rooms"]["dressing"]["sensor_changed_at"], SWAP)
        self.assertNotIn("sensor_changed_at", row["rooms"]["living"])


if __name__ == "__main__":
    unittest.main()
