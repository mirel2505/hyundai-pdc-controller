"""0.7.31: persistent mode, retroactive flow evidence, exact cause, retention."""
import importlib.util
import sys
import types
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from tools.night_activation import build_actionability
from tools.night_balance import review_nights, night_date, SLOT
from tools.night_cycle import review_window, HOUR, MAX_SECONDS
from tools.night_operation import FLOW_EVIDENCE_MIN_M3H, FLOW_PREFIX, PREFIX

ROOT = Path(__file__).parents[1]
ENGINE = ROOT / "custom_components/hyundai_controller/thermelyvo_engine"
TZ = ZoneInfo("Europe/Bucharest")
ROOMS = [{"id": "living", "target_c": 22}, {"id": "other", "target_c": 22}]


def fixture(mode=-1, gas=0, flow=1.5, days=3):
    """Nights as collected during the bug: temperatures perfect, mode
    unknown (-1), stored flow present."""
    first = datetime(2026, 12, 1, 8, tzinfo=TZ)
    start, end = int(first.timestamp()), int((first + timedelta(days=days)).timestamp())
    series = {i: {} for i in ("living", "other", "__outdoor__",
                              PREFIX + "hp", PREFIX + "gas", FLOW_PREFIX + "hp")}
    for stamp in range(start, end, SLOT):
        key = str(stamp)
        night = night_date(datetime.fromtimestamp(stamp, TZ), 18, 8)
        series["living"][key] = 20 if night else 24
        series["other"][key] = 22
        series["__outdoor__"][key] = 2
        series[PREFIX + "hp"][key] = mode
        series[PREFIX + "gas"][key] = gas
        if flow is not None:
            series[FLOW_PREFIX + "hp"][key] = flow
    return series, start, end


def review(series, start, end):
    return review_nights(ROOMS, series, start, end, tz=TZ, source_id="hp",
                         other_source_ids=("gas",))


class FlowEvidenceTest(unittest.TestCase):
    def test_collected_nights_validated_retroactively_by_flow(self):
        series, start, end = fixture()
        result = review(series, start, end)
        self.assertEqual(result["status"], "observed")
        self.assertEqual(result["valid_nights"], 3)
        self.assertEqual(result["comparable_nights"], 3)
        self.assertEqual(result["evidence_basis"], "flow")
        self.assertEqual(result["flow_validated_nights"], 3)
        self.assertEqual(result["flow_evidence_threshold_m3h"], FLOW_EVIDENCE_MIN_M3H)
        self.assertIsNone(result["reason"])
        for night in result["nights"]:
            self.assertEqual(night["status"], "valid")
            self.assertEqual(night["evidence_basis"], "flow")
            self.assertGreater(night["flow_evidence_slots"], 0)
            self.assertEqual(night["mode_evidence_slots"], 0)
        row = result["rooms"]["living"]
        self.assertEqual(row["direction"], "increase")

    def test_flow_confidence_below_mode_confidence(self):
        flow_result = review(*fixture())
        mode_result = review(*fixture(mode=1, flow=None))
        self.assertEqual(mode_result["evidence_basis"], "mode")
        self.assertLess(flow_result["rooms"]["living"]["confidence"],
                        mode_result["rooms"]["living"]["confidence"])

    def test_low_or_missing_flow_names_exact_cause(self):
        for flow in (None, -1, 0.0, FLOW_EVIDENCE_MIN_M3H - 0.01):
            result = review(*fixture(flow=flow))
            self.assertEqual(result["status"], "insufficient_data", flow)
            self.assertEqual(result["valid_nights"], 0, flow)
            # Exact cause, not generic insufficient coverage.
            self.assertEqual(result["reason"], "operating_evidence_missing", flow)
            self.assertEqual(result["nights_by_reason"],
                             {"operating_evidence_missing": 3}, flow)
            night = result["nights"][0]
            self.assertEqual(night["temperature_coverage"], 1)
            self.assertEqual(night["flow_evidence_slots"], 0)

    def test_flow_never_overrides_known_mode_or_conflict(self):
        # Known off/standby with circulation is not heating evidence.
        result = review(*fixture(mode=0, flow=1.5))
        self.assertEqual(result["valid_nights"], 0)
        self.assertTrue(all(n["status"] == "low_heating_load"
                            for n in result["nights"]))
        # Other source heating disqualifies the night even with flow.
        result = review(*fixture(gas=1, flow=1.5))
        self.assertEqual(result["valid_nights"], 0)
        self.assertEqual(result["reason"], "conflicting_operation")
        # Cooling/DHW on the primary source is a conflict, flow or not.
        result = review(*fixture(mode=-2, flow=1.5))
        self.assertEqual(result["valid_nights"], 0)

    def test_mixed_mode_and_flow_evidence_marked(self):
        series, start, end = fixture()
        # First night gets a known mode; the rest stay flow-validated.
        for key in series[PREFIX + "hp"]:
            local = datetime.fromtimestamp(int(key), TZ)
            night = night_date(local, 18, 8)
            if night and night.day == 1:
                series[PREFIX + "hp"][key] = 1
        result = review(series, start, end)
        self.assertEqual(result["valid_nights"], 3)
        self.assertEqual(result["evidence_basis"], "mixed")
        self.assertEqual(result["flow_validated_nights"], 2)


def load_engine_module(name):
    spec = importlib.util.spec_from_file_location(name, ENGINE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class PersistentClassifyTest(unittest.TestCase):
    def test_old_unchanged_mode_is_still_reported(self):
        operation_mode = load_engine_module("operation_mode")
        binding = {"entity_id": "sensor.unit_operating_mode",
                   "mapping": {"Heating": "heating", "Off": "off"}}
        now = 1_000_000
        old = operation_mode.classify_mode(binding, "Heating", now - 86400, now)
        self.assertEqual((old["status"], old["mode"]), ("reported", "heating"))
        self.assertTrue(old["persistent"])
        self.assertEqual(operation_mode.classify_mode(
            binding, "unavailable", now, now)["status"], "unavailable")
        self.assertEqual(operation_mode.classify_mode(
            binding, "Heating", now + 60, now)["status"], "stale")
        self.assertEqual(operation_mode.classify_mode(
            binding, "SomethingElse", now, now)["status"], "unmapped")


class PersistentTelemetryTest(unittest.TestCase):
    def test_compressor_defrost_persistent_numeric_still_gated(self):
        # Stub Home Assistant: only dt_util is used by the reader.
        ha = types.ModuleType("homeassistant")
        util = types.ModuleType("homeassistant.util")
        dt = types.ModuleType("homeassistant.util.dt")
        dt.utcnow = lambda: datetime(2026, 12, 18, tzinfo=TZ)
        util.dt = dt
        ha.util = util
        saved = {k: sys.modules.get(k) for k in
                 ("homeassistant", "homeassistant.util", "homeassistant.util.dt")}
        sys.modules.update({"homeassistant": ha, "homeassistant.util": util,
                            "homeassistant.util.dt": dt})
        try:
            package = types.ModuleType("engine_stub")
            package.__path__ = [str(ENGINE)]
            sys.modules["engine_stub"] = package
            reader = importlib.import_module("engine_stub.telemetry_reader")
        finally:
            for key, value in saved.items():
                if value is None:
                    sys.modules.pop(key, None)
                else:
                    sys.modules[key] = value
            sys.modules.pop("engine_stub", None)
            sys.modules.pop("engine_stub.telemetry_reader", None)
            sys.modules.pop("engine_stub.telemetry", None)

        now = datetime(2026, 12, 18, 12, tzinfo=TZ)
        old = now - timedelta(hours=6)

        class State:
            def __init__(self, state, stamp, unit=None):
                self.state = state
                self.last_reported = stamp
                self.last_updated = stamp
                self.attributes = {"unit_of_measurement": unit} if unit else {}

        class Hass:
            class states:
                _data = {
                    "binary_sensor.unit_compressor_running": State("on", old),
                    "binary_sensor.unit_defrosting": State("off", old),
                    "sensor.unit_water_flow": State("1.5", old, "m³/h"),
                    "binary_sensor.boiler_flame": State("off", old),
                }

                @classmethod
                def get(cls, entity_id):
                    return cls._data.get(entity_id)

        topology = {"telemetry": [
            {"group": "sources", "owner_id": "hp", "role": "compressor",
             "entity_id": "binary_sensor.unit_compressor_running"},
            {"group": "sources", "owner_id": "hp", "role": "defrost",
             "entity_id": "binary_sensor.unit_defrosting"},
            {"group": "sources", "owner_id": "hp", "role": "flow",
             "entity_id": "sensor.unit_water_flow"},
            {"group": "sources", "owner_id": "gas", "role": "burner",
             "entity_id": "binary_sensor.boiler_flame"},
        ]}
        rows = {r["role"]: r for r in reader.read_telemetry(Hass, topology, now=now)}
        self.assertEqual((rows["compressor"]["status"], rows["compressor"]["value"]),
                         ("reported", True))
        self.assertEqual((rows["defrost"]["status"], rows["defrost"]["value"]),
                         ("reported", False))
        # Moving numeric sensors and the gas burner keep the age gate.
        self.assertEqual(rows["flow"]["status"], "stale")
        self.assertEqual(rows["burner"]["status"], "stale")
        restricted = {r["role"]: r for r in reader.restrict_age(list(rows.values()))}
        self.assertEqual(restricted["compressor"]["status"], "reported")


class RetentionGuardTest(unittest.TestCase):
    BASE = int(datetime(2026, 12, 1, tzinfo=TZ).timestamp())

    def test_warning_before_history_leaves_retention(self):
        early = review_window(self.BASE + 50 * HOUR, self.BASE, self.BASE)
        self.assertFalse(early["retention"]["warning"])
        self.assertFalse(early["retention"]["truncated"])
        self.assertEqual(early["retention"]["retention_days"], 14)
        # 48 h before the cycle start slides out: clear warning, no loss yet.
        warn = review_window(self.BASE + MAX_SECONDS - 24 * HOUR,
                             self.BASE, self.BASE)
        self.assertTrue(warn["retention"]["warning"])
        self.assertFalse(warn["retention"]["truncated"])
        self.assertEqual(warn["retention"]["truncates_at"],
                         self.BASE + MAX_SECONDS)
        # After the span: truncated is explicit, cycle still active.
        late = review_window(self.BASE + MAX_SECONDS + 24 * HOUR,
                             self.BASE, self.BASE)
        self.assertEqual(late["status"], "active")
        self.assertTrue(late["retention"]["truncated"])
        self.assertGreater(late["window_start"], self.BASE)

    def test_actionability_carries_exact_cause_and_retention(self):
        night = {"reason": "operating_evidence_missing",
                 "comparable_nights": 0, "valid_nights": 0,
                 "comparable_nights_needed": 2, "evidence_basis": None,
                 "flow_validated_nights": 0,
                 "nights_by_reason": {"operating_evidence_missing": 3}}
        cycle = review_window(self.BASE + MAX_SECONDS - HOUR,
                              self.BASE, self.BASE)
        row = {"status": "insufficient_data", "rooms": {}}
        action = build_actionability(row, night, cycle)
        self.assertIn("operating_evidence_missing", action["missing"])
        self.assertIn("check_operating_mode_and_flow_sensors",
                      action["what_user_can_do_now"])
        self.assertTrue(action["retention"]["warning"])


class PanelAndSyncTest(unittest.TestCase):
    def test_panel_names_exact_cause_and_marks_flow_evidence(self):
        panel = (ENGINE / "frontend/panel.js").read_text()
        self.assertIn("lipsește dovada regimului pompei", panel)
        self.assertIn("validate retroactiv cu debitul stocat", panel)
        self.assertIn("Avertisment istoric", panel)
        self.assertIn("nightBlockerText", panel)

    def test_flow_prefix_and_copies_in_sync(self):
        primary = (ENGINE / "primary_relative_review.py").read_text()
        self.assertIn(f'FLOW_PREFIX="{FLOW_PREFIX}"', primary)
        for name in ("night_operation.py", "night_balance.py",
                     "night_cycle.py", "night_activation.py"):
            self.assertEqual((ROOT / "tools" / name).read_text(),
                             (ENGINE / name).read_text(), name)


if __name__ == "__main__":
    unittest.main()
