"""Robustness fixes B10-B14: counter jumps, unknown flame, 48 h notice,
AHS threshold mismatch warning. Pure logic only, HA is stubbed."""
import ast
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).parents[1]
COMPONENT = ROOT / "custom_components/hyundai_controller"


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_functions(path, names, namespace=None):
    """Exec only the named top-level functions/constants from a HA module."""
    tree = ast.parse(Path(path).read_text())
    keep = [node for node in tree.body
            if (isinstance(node, ast.FunctionDef) and node.name in names)
            or (isinstance(node, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id in names
                        for t in node.targets))]
    namespace = dict(namespace or {})
    exec(compile(ast.Module(body=keep, type_ignores=[]), str(path), "exec"),
         namespace)
    return namespace


observations = load("observations_robust", COMPONENT / "observations.py")
auxiliary = load("auxiliary_history_robust",
                 COMPONENT / "auxiliary_history.py")
# external_meter imports from the engine package; load its pure advance()
# with the two names it needs stubbed.
external_ns = load_functions(
    COMPONENT / "external_meter.py", {"advance"},
    {"deepcopy": __import__("copy").deepcopy,
     "finite": auxiliary.finite,
     "datetime": __import__("datetime").datetime})


def sample(t, **changes):
    base = dict(t=t, mode="Heat", key="house", meter_key="meter",
                regime="Manual", boiler_regime="Manual", outside=2.0,
                room=20.0, flow=35.0, back=30.0, target=36.0, hz=40.0,
                water=1.5, thermal=5.0, compressor=True, defrost=False,
                ahs=False, flame=False, ch_request=False, boiler_flow=40.0,
                boiler_back=35.0, boiler_target=45.0,
                electric=t / 3600, produced=4 * t / 3600, gas=0.0,
                boiler_electric=0.0)
    base.update(changes)
    return base


class CounterJumpTests(unittest.TestCase):
    def test_absurd_jump_excluded_and_marked(self):
        o = observations.Observations()
        for i in range(10):
            o.observe(sample(i * 60))
        # +1000 kWh electric and +1000 kWh produced in one minute.
        o.observe(sample(600, electric=1000 + 600 / 3600,
                         produced=1000 + 4 * 600 / 3600))
        for i in range(11, 20):
            o.observe(sample(i * 60, electric=1000 + i * 60 / 3600,
                             produced=1000 + 4 * i * 60 / 3600))
        report = o.report(sample(1200), 22)
        # Only the plausible deltas are in the totals (19 minutes at 1/4 kW).
        self.assertAlmostEqual(report["pdc"]["electric"], 18 / 60, places=3)
        self.assertAlmostEqual(report["pdc"]["produced"], 18 * 4 / 60, places=3)
        self.assertEqual(report["missing"]["electric_jump"], 1)
        self.assertEqual(report["missing"]["produced_jump"], 1)
        self.assertAlmostEqual(
            report["counter_discontinuities"]["electric"], 1000.0, delta=0.1)
        self.assertTrue(any("discontinuitate" in advice
                            for advice in report["user"]["advice"]))

    def test_jump_does_not_poison_cop_or_later_deltas(self):
        o = observations.Observations()
        for i in range(70):
            jump = 500.0 if i >= 35 else 0.0
            o.observe(sample(i * 60, electric=jump + i * 60 / 3600,
                             produced=4 * i * 60 / 3600))
        report = o.report(sample(70 * 60), 22)
        # COP from paired plausible minutes only: still 4.
        self.assertEqual(report["pdc"]["cop"], 4)
        self.assertEqual(report["missing"]["electric_jump"], 1)

    def test_hourly_bunched_counter_accepted_via_stamps(self):
        # Counter reports hourly: value flat, then +2 kWh with the stamp
        # advancing one hour. Judged over its own interval this is 2 kW.
        o = observations.Observations()
        for i in range(10):
            o.observe(sample(i * 60, electric=10.0, electric_stamp=0.0))
        o.observe(sample(600, electric=12.0, electric_stamp=3600.0))
        report = o.report(sample(660), 22)
        self.assertAlmostEqual(report["pdc"]["electric"], 2.0, places=3)
        self.assertNotIn("electric_jump", report["missing"])

    def test_same_bunch_without_stamps_is_a_jump(self):
        o = observations.Observations()
        for i in range(10):
            o.observe(sample(i * 60, electric=10.0))
        o.observe(sample(600, electric=12.0))
        report = o.report(sample(660), 22)
        self.assertEqual(report["missing"]["electric_jump"], 1)

    def test_whole_kwh_resolution_step_accepted(self):
        # A meter reporting whole kWh legitimately steps by 1 in a minute.
        o = observations.Observations()
        o.observe(sample(0, electric=10.0))
        o.observe(sample(60, electric=11.0))
        report = o.report(sample(120), 22)
        self.assertEqual(report["pdc"]["electric"], 1.0)
        self.assertNotIn("electric_jump", report["missing"])

    def test_auxiliary_counter_jump_excluded(self):
        from datetime import timezone
        records = {}
        auxiliary.update_counter(
            records, "k", {"entity_id": "sensor.x", "unit": "kWh",
                           "value": 10.0, "stamp": 1000.0}, timezone.utc)
        auxiliary.update_counter(
            records, "k", {"entity_id": "sensor.x", "unit": "kWh",
                           "value": 1010.0, "stamp": 1030.0}, timezone.utc)
        auxiliary.update_counter(
            records, "k", {"entity_id": "sensor.x", "unit": "kWh",
                           "value": 1010.01, "stamp": 1060.0}, timezone.utc)
        summary = auxiliary.summary(records, "k", "1970-01-01")
        self.assertEqual(summary["discontinuities"], 1)
        self.assertAlmostEqual(summary["excluded_kwh"], 1000.0)
        self.assertAlmostEqual(summary["today"]["kwh"], 0.01)

    def test_external_meter_jump_excluded(self):
        from datetime import timezone
        record = {}
        advance = external_ns["advance"]
        advance(record, {"entity_id": "sensor.x", "unit": "kWh",
                         "value": 10.0, "stamp": 1000.0}, 1000.0,
                timezone.utc, None)
        advance(record, {"entity_id": "sensor.x", "unit": "kWh",
                         "value": 1010.0, "stamp": 1030.0}, 1030.0,
                timezone.utc, None)
        self.assertEqual(record["discontinuities"], 1)
        self.assertAlmostEqual(record["excluded_kwh"], 1000.0)
        self.assertEqual(record["days"], {})


class UnknownFlameTests(unittest.TestCase):
    def test_unknown_flame_is_not_pdc_or_idle(self):
        # Compressor running but flame unknown: not confirmed pure PDC.
        self.assertEqual(observations.source(sample(0, flame=None)),
                         "transition")
        # Everything off but flame unknown: not confirmed idle.
        self.assertEqual(
            observations.source(sample(0, compressor=False, flame=None)),
            "unknown")
        # Known flame off keeps the old classifications.
        self.assertEqual(observations.source(sample(0, flame=False)), "PDC")
        self.assertEqual(
            observations.source(sample(0, compressor=False, flame=False)),
            "idle")

    def test_learning_never_forces_flame_off(self):
        # Guard against regressing to flame=False when no boiler is found.
        text = (COMPONENT / "learning.py").read_text()
        self.assertNotIn("if root else False", text)
        self.assertNotIn("not root or flame", text)
        self.assertIn("if root else None", text)


class AhsThresholdWarningTests(unittest.TestCase):
    def setUp(self):
        ns = load_functions(COMPONENT / "__init__.py",
                            {"_ahs_threshold_mismatch"})
        self.mismatch = ns["_ahs_threshold_mismatch"]

    def hass(self, values):
        states = {f"number.p_{suffix}": SimpleNamespace(state=value)
                  for suffix, value in values.items()}
        return SimpleNamespace(states=SimpleNamespace(get=states.get))

    def test_equal_thresholds_no_warning(self):
        hass = self.hass({"t4hmin": "-5", "ambient_temperature_trigger_for_ahs": "-5"})
        self.assertIsNone(self.mismatch(hass, "p"))
        hass = self.hass({"t4hmin": "10.0", "ambient_temperature_trigger_for_ahs": "10"})
        self.assertIsNone(self.mismatch(hass, "p"))

    def test_different_thresholds_warn(self):
        hass = self.hass({"t4hmin": "-10", "ambient_temperature_trigger_for_ahs": "-5"})
        self.assertEqual(self.mismatch(hass, "p"), (-10.0, -5.0))

    def test_unreadable_thresholds_no_warning(self):
        for values in ({}, {"t4hmin": "unavailable",
                            "ambient_temperature_trigger_for_ahs": "-5"},
                       {"t4hmin": "-5"},
                       {"t4hmin": "abc",
                        "ambient_temperature_trigger_for_ahs": "-5"}):
            self.assertIsNone(self.mismatch(self.hass(values), "p"), values)


class Ready48hTests(unittest.TestCase):
    def setUp(self):
        ns = load_functions(COMPONENT / "sensor.py",
                            {"due_48h_notifications", "READY_48H_MAX_AGE"})
        self.due = ns["due_48h_notifications"]
        self.now = 1_000_000.0

    def zone(self, ready, name="Etaj"):
        return {"name": name, "earliest_review_at": ready}

    def test_due_once_per_cycle(self):
        zones = [self.zone(self.now - 3600)]
        due = self.due(zones, self.now, set())
        self.assertEqual(len(due), 1)
        key, name, ready = due[0]
        self.assertEqual(name, "Etaj")
        # Same cycle again: not due twice.
        self.assertEqual(self.due(zones, self.now, {key}), [])
        # A new cycle (later ready moment) is due again.
        zones = [self.zone(self.now - 60)]
        self.assertEqual(len(self.due(zones, self.now, {key})), 1)

    def test_not_due_before_ready_or_long_after(self):
        self.assertEqual(self.due([self.zone(self.now + 3600)], self.now, set()), [])
        self.assertEqual(
            self.due([self.zone(self.now - 8 * 86400)], self.now, set()), [])
        self.assertEqual(len(self.due(
            [self.zone(self.now - 6 * 86400)], self.now, set())), 1)

    def test_garbage_rows_ignored(self):
        zones = [None, {}, {"name": "x"}, {"earliest_review_at": "soon"},
                 {"earliest_review_at": True}, self.zone(self.now - 10)]
        self.assertEqual(len(self.due(zones, self.now, set())), 1)
        self.assertEqual(self.due(None, self.now, set()), [])


if __name__ == "__main__":
    unittest.main()
