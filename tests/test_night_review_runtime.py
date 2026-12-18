import importlib
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from test_night_balance import fixture, ROOMS, TZ
from tools.night_cycle import HOUR, SLOT, MAX_SECONDS


class NightReviewRuntimeTest(unittest.TestCase):
    def test_shadow_only_and_missing_latest_sample(self):
        # Test the glue with small deterministic substitutes for HA topology helpers.
        source = Path(__file__).resolve().parents[1] / "tools"
        with tempfile.TemporaryDirectory() as directory:
            package = Path(directory) / "fixture_review"
            package.mkdir()
            (package / "__init__.py").touch()
            for name in ("night_cycle.py", "night_balance.py", "night_review_runtime.py", "night_operation.py", "night_cache.py"):
                shutil.copy2(source / name, package / name)
            (package / "curve_gate.py").write_text(
                'def coupled_zones(topology, zid): return {zid}\n'
                'def group_inputs(topology, zid, journal): return topology["test_rooms"], None\n')
            (package / "shared_thermal_groups.py").write_text('def project(topology, series): return topology, series, {}\n')
            (package / "primary_relative_review.py").write_text('def primary_source(topology, zones): return topology["sources"][0]\n')
            sys.path.insert(0, directory)
            try:
                attach = importlib.import_module("fixture_review.night_review_runtime").attach_night_review
                series, start, end = fixture()
                topology = {"test_rooms": ROOMS, "manifolds": [{"id": "m", "zone_id": "z"}],
                            "circuits": [{"id": "c", "manifold_id": "m"}],
                            "sources": [{"id": "hp", "zone_ids": ["z"]}]}
                journal = [{"id": "a", "manifold_id": "m", "phase": "before",
                            "timestamp": datetime.fromtimestamp(start, timezone.utc).isoformat(), "flows_lmin": {"c": 1}}]
                advice = {"z": {"rooms": {"living": {"direction": "decrease"}}}}
                attach(topology, series, end, journal, start, advice, tz=TZ)
                self.assertEqual(advice["z"]["night_cycle"]["hours"], 72)
                self.assertEqual(advice["z"]["night_review"]["rooms"]["living"]["direction"], "increase")
                self.assertEqual(advice["z"]["rooms"]["living"]["direction"], "decrease")
                del series["living"][str(end - SLOT)]
                attach(topology, series, end, journal, start, advice, tz=TZ)
                # Un singur eșantion curent lipsă (încă nesalvat) nu anulează
                # verdictul nopților complete; doar prospețimea se raportează.
                self.assertEqual(advice["z"]["night_review"]["status"], "observed")
                self.assertTrue(advice["z"]["night_review"]["current_data_stale"])
                self.assertEqual(advice["z"]["night_review"]["rooms"]["living"]["direction"], "increase")
                # Tăcere lungă (>30 min): degradare grațioasă, doar camera
                # fără eșantioane cade, restul casei își păstrează verdictul.
                for i in range(2, 9):
                    series["living"].pop(str(end - i * SLOT), None)
                attach(topology, series, end, journal, start, advice, tz=TZ)
                self.assertEqual(advice["z"]["night_review"]["rooms"]["living"]["direction"], "observe")
                fresh_advice = {"z": {}}
                attach(topology, series, start + MAX_SECONDS + HOUR, journal, start, fresh_advice, tz=TZ)
                self.assertEqual(fresh_advice["z"]["night_cycle"]["status"], "active")
                self.assertIn("night_review", fresh_advice["z"])
            finally:
                sys.path.remove(directory)
                for name in list(sys.modules):
                    if name == "fixture_review" or name.startswith("fixture_review."):
                        del sys.modules[name]


if __name__ == "__main__":
    unittest.main()
