"""0.7.33: sensor-confirmation buttons work; directions stay visible.

Mirel, 18 Dec 2026, after 0.7.32:
1. "Senzorul e bun, asta e temperatura" failed with
   "Comandă ThermelYVO nepermisă" -- the room_quality_override command
   was missing from the main panel allowlist.
2. The panel claimed recommendations from 3 comparable nights, but every
   loop only said "Continuă analiza" with a delta. Cause: the exact
   latest five-minute sample was not stored yet, and the night runtime
   downgraded every room to insufficient_data/observe, cancelling the
   complete-night verdict.
"""
import importlib
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from test_night_balance import fixture, ROOMS, TZ
from tools.night_activation import apply_directions, build_actionability
from tools.night_cycle import SLOT

ROOT = Path(__file__).parents[1]
COMPONENT = ROOT / "custom_components/hyundai_controller"


def attach_with(series, start, end):
    """Run attach_night_review from tools/ with HA topology substitutes."""
    source = ROOT / "tools"
    with tempfile.TemporaryDirectory() as directory:
        package = Path(directory) / "fixture_0733"
        package.mkdir()
        (package / "__init__.py").touch()
        for name in ("night_cycle.py", "night_balance.py",
                     "night_review_runtime.py", "night_operation.py",
                     "night_cache.py"):
            shutil.copy2(source / name, package / name)
        (package / "curve_gate.py").write_text(
            'def coupled_zones(topology, zid): return {zid}\n'
            'def group_inputs(topology, zid, journal):'
            ' return topology["test_rooms"], None\n')
        (package / "shared_thermal_groups.py").write_text(
            'def project(topology, series): return topology, series, {}\n')
        (package / "primary_relative_review.py").write_text(
            'def primary_source(topology, zones):'
            ' return topology["sources"][0]\n')
        sys.path.insert(0, directory)
        try:
            attach = importlib.import_module(
                "fixture_0733.night_review_runtime").attach_night_review
            topology = {"test_rooms": ROOMS,
                        "manifolds": [{"id": "m", "zone_id": "z"}],
                        "circuits": [{"id": "c", "manifold_id": "m"}],
                        "sources": [{"id": "hp", "zone_ids": ["z"]}]}
            journal = [{"id": "a", "manifold_id": "m", "phase": "before",
                        "timestamp": datetime.fromtimestamp(
                            start, timezone.utc).isoformat(),
                        "flows_lmin": {"c": 1}}]
            advice = {"z": {"rooms": {}}}
            attach(topology, series, end, journal, start, advice, tz=TZ)
            return advice["z"]["night_review"]
        finally:
            sys.path.remove(directory)
            for name in list(sys.modules):
                if name == "fixture_0733" or name.startswith("fixture_0733."):
                    del sys.modules[name]


class SensorConfirmationAllowlistTest(unittest.TestCase):
    def test_room_quality_override_is_allowed_and_admin_checked(self):
        panel = (COMPONENT / "panel.js").read_text()
        commands = panel.split("THERMELYVO_COMMANDS=new Set(")[1].split(")")[0]
        self.assertIn("room_quality_override", commands)
        errors = panel.split("THERMAL_ACTION_ERRORS=new Set(")[1].split(")")[0]
        self.assertIn("room_quality_override", errors)
        backend = (COMPONENT / "thermelyvo_engine/panel.py").read_text()
        handler = backend.split("async def ws_room_quality_override")[0]
        self.assertIn("@websocket_api.require_admin", handler[-400:])
        frontend = (COMPONENT / "thermelyvo_engine/frontend/panel.js").read_text()
        self.assertIn('save("confirmed_ok")', frontend)
        self.assertIn('save("excluded")', frontend)


class LatestSampleGraceTest(unittest.TestCase):
    def test_one_missing_current_sample_keeps_night_direction(self):
        series, start, end = fixture()
        del series["living"][str(end - SLOT)]
        review = attach_with(series, start, end)
        self.assertTrue(review["current_data_stale"])
        self.assertEqual(review["missing_room_ids"], [])
        row = review["rooms"]["living"]
        self.assertEqual((row["status"], row["direction"]),
                         ("observed", "increase"))

    def test_long_silence_still_degrades_only_that_room(self):
        series, start, end = fixture()
        for i in range(1, 9):  # over half an hour without a sample
            series["living"].pop(str(end - i * SLOT), None)
        review = attach_with(series, start, end)
        self.assertEqual(review["missing_room_ids"], ["living"])
        self.assertEqual(review["rooms"]["living"]["direction"], "observe")
        self.assertEqual(review["rooms"]["other"]["status"], "observed")


class ObserveReasonTest(unittest.TestCase):
    def _row(self, evidence, effect):
        row = {"status": "insufficient_data", "rooms": {},
               "night_cycle": {"status": "active", "anchor_at": 0,
                               "elapsed_hours": 100,
                               "earliest_review_at": 0},
               "night_review": {"status": "observed", "valid_nights": 4,
                                "comparable_nights": 3,
                                "rooms": {"living": evidence}}}
        physical = {"living": {"name": "Living", "reference": "living",
                               "circuits": [{"id": "c", "position": 1,
                                             "manifold_id": "m"}]}}
        apply_directions(row, physical, {}, effect)
        return row

    def test_mixed_nights_name_the_exact_reason(self):
        evidence = {"status": "observed", "direction": "observe",
                    "comparable_nights": 3, "confidence": 0.35,
                    "night_relative_c": -0.38,
                    "night_residuals_c": [-0.25, -0.64, -0.26]}
        row = self._row(evidence, {"status": "multiple_or_unknown_circuits"})
        room = row["rooms"]["living"]
        self.assertEqual(room["direction"], "observe")
        self.assertEqual(room["observe_reason"],
                         "nights_disagree_around_tolerance")
        self.assertEqual(row["actionability"]["observe_rooms"],
                         [{"room_id": "living",
                           "reason": "nights_disagree_around_tolerance"}])

    def test_candidate_direction_is_actionable(self):
        evidence = {"status": "observed", "direction": "decrease",
                    "comparable_nights": 3, "confidence": 0.46,
                    "night_relative_c": 0.88,
                    "night_residuals_c": [0.73, 1.17, 0.75]}
        row = self._row(evidence, {"status": "multiple_or_unknown_circuits"})
        room = row["rooms"]["living"]
        self.assertEqual(room["review_candidate"]["direction"], "decrease")
        actionability = row["actionability"]
        self.assertTrue(actionability["can_act_now"])
        self.assertIn("adjust_circuits_gradually",
                      actionability["what_user_can_do_now"])
        self.assertIn("review_prior_effect",
                      actionability["what_user_can_do_now"])


if __name__ == "__main__":
    unittest.main()
