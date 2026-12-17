"""Specificația Mirel (17 dec 2026): algoritm echilibrare, puncte A1-A4,
A8-A9, B13, B15-B16. Importă motorul real din thermelyvo_engine (nu copiile
din tools/), cu pachete-părinte stub ca să nu ceară Home Assistant."""
import asyncio
import sys
import types
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
for _name in ("custom_components", "custom_components.hyundai_controller",
              "custom_components.hyundai_controller.thermelyvo_engine"):
    if _name not in sys.modules:
        _mod = types.ModuleType(_name)
        _mod.__path__ = [str(ROOT / _name.replace(".", "/"))]
        sys.modules[_name] = _mod

# Stub-uri minime Home Assistant pentru lanțurile de import ale motorului.
for _name in ("homeassistant", "homeassistant.helpers",
              "homeassistant.helpers.event", "homeassistant.util",
              "homeassistant.util.dt"):
    if _name not in sys.modules:
        _mod = types.ModuleType(_name)
        _mod.__path__ = []
        sys.modules[_name] = _mod
sys.modules["homeassistant.helpers.event"].async_track_time_interval = (
    lambda *a, **k: (lambda: None))
sys.modules["homeassistant.util"].dt = sys.modules["homeassistant.util.dt"]
from custom_components.hyundai_controller.thermelyvo_engine.night_cycle import (  # noqa: E402
    cycle_anchor, review_window, HOUR, MAX_SECONDS)
from custom_components.hyundai_controller.thermelyvo_engine.night_balance import (  # noqa: E402
    review_nights, night_date, SLOT)
from custom_components.hyundai_controller.thermelyvo_engine.night_activation import (  # noqa: E402
    apply_directions)
from custom_components.hyundai_controller.thermelyvo_engine.valve_limits import (  # noqa: E402
    apply_valve_limits)
from custom_components.hyundai_controller.thermelyvo_engine.directional_quality import (  # noqa: E402
    directional_quality, blocking_rooms)
from custom_components.hyundai_controller.thermelyvo_engine.adjustment_session import (  # noqa: E402
    session_advice, session_status, SESSION_MAX_AGE_SECONDS)
from custom_components.hyundai_controller.thermelyvo_engine.journal_store import (  # noqa: E402
    HydraulicJournal)
from custom_components.hyundai_controller.thermelyvo_engine.adjustment_effect import (  # noqa: E402
    latest_effect)

BASE = int(datetime(2026, 12, 1, tzinfo=timezone.utc).timestamp())
TZ = ZoneInfo("Europe/Bucharest")


class CycleNoExpiryTest(unittest.TestCase):
    def test_active_forever_after_48h(self):
        self.assertEqual(review_window(BASE + 47 * HOUR, BASE, BASE)["status"], "collecting")
        for hours in (48, 96, 336, 337, 24 * 60, 24 * 365):
            row = review_window(BASE + hours * HOUR + 1200, BASE, BASE)
            self.assertEqual(row["status"], "active", hours)
            self.assertFalse(row["expires"])
            self.assertIsNone(row["deadline_at"])
            self.assertEqual(row["elapsed_hours"], hours + 1200 / 3600)
            self.assertLessEqual(row["hours"], MAX_SECONDS / HOUR)
            self.assertEqual(row["earliest_review_at"], BASE + 48 * HOUR)

    def test_hourly_refresh_and_collecting_fields(self):
        row = review_window(BASE + 20 * HOUR, BASE, BASE)
        self.assertEqual(row["remaining_hours"], 28)
        self.assertEqual(row["collecting_since"], BASE)
        a = review_window(BASE + 100 * HOUR, BASE, BASE)
        b = review_window(BASE + 101 * HOUR, BASE, BASE)
        self.assertEqual(b["window_end"] - a["window_end"], HOUR)

    def test_epoch_restarts_evidence_not_cycle(self):
        row = review_window(BASE + 400 * HOUR, BASE, BASE + 380 * HOUR)
        self.assertEqual(row["status"], "collecting")
        self.assertEqual(row["earliest_review_at"], BASE + 428 * HOUR)
        row = review_window(BASE + 430 * HOUR, BASE, BASE + 380 * HOUR)
        self.assertEqual(row["status"], "active")

    def test_single_change_warning_in_anchor(self):
        def reading(key, hours, phase, flows, previous=None, marked=None):
            return {"id": key, "phase": phase, "manifold_id": "m",
                    "timestamp": datetime.fromtimestamp(
                        BASE + hours * HOUR, timezone.utc).isoformat(),
                    "flows_lmin": flows, "previous_id": previous,
                    "adjusted_circuit_ids": marked or []}
        rows = [reading("a", 0, "before", {"c": 1}),
                reading("b", 10, "adjustment", {"c": 2}, "a", ["c"])]
        result = cycle_anchor(rows, {"m": {"c"}})
        self.assertTrue(result["single_change_warning"])
        self.assertEqual(result["hours_since_previous_anchor"], 10)
        rows[1] = reading("b", 60, "adjustment", {"c": 2}, "a", ["c"])
        self.assertFalse(cycle_anchor(rows, {"m": {"c"}})["single_change_warning"])


def night_fixture(days=4):
    first = datetime(2026, 12, 1, 8, tzinfo=TZ)
    start = int(first.timestamp())
    end = int((first + timedelta(days=days)).timestamp())
    series = {i: {} for i in ("living", "other", "__outdoor__", "__review_mode__:hp")}
    for stamp in range(start, end, SLOT):
        k = str(stamp)
        night = night_date(datetime.fromtimestamp(stamp, TZ), 18, 8) is not None
        series["living"][k] = 20 if night else 27   # rece noaptea, cald ziua (soare)
        series["other"][k] = 22
        series["__outdoor__"][k] = 2
        series["__review_mode__:hp"][k] = 1
    return series, start, end


ROOMS = [{"id": "living", "target_c": 22, "area_m2": 20},
         {"id": "other", "target_c": 22, "area_m2": 20}]


class NightDecidesTest(unittest.TestCase):
    def review(self, series, start, end):
        return review_nights(ROOMS, series, start, end, tz=TZ, source_id="hp")

    def test_day_never_reverses_night_and_confidence(self):
        series, start, end = night_fixture()
        result = self.review(series, start, end)
        row = result["rooms"]["living"]
        self.assertEqual(row["direction"], "increase")
        self.assertFalse(row["day_supports_night"])
        self.assertEqual(row["day_basis"], "informative_only")
        self.assertGreaterEqual(row["comparable_nights"], 2)
        self.assertIsNotNone(row["confidence"])
        self.assertIn(row["confidence_level"], ("low", "medium", "high"))

    def test_missing_latest_sample_keeps_verdict(self):
        series, start, end = night_fixture()
        del series["living"][str(end - SLOT)]
        result = self.review(series, start, end)
        self.assertEqual(result["rooms"]["living"]["direction"], "increase")
        self.assertTrue(result["current_data_stale"])
        self.assertIsNotNone(result["latest_common_sample_at"])

    def test_day_mean_needs_minimum_coverage(self):
        series, start, end = night_fixture()
        # Șterge majoritatea eșantioanelor de zi pentru living.
        day_keys = [k for k in series["living"]
                    if night_date(datetime.fromtimestamp(int(k), TZ), 18, 8) is None]
        for i, k in enumerate(day_keys):
            if i % 3:
                del series["living"][k]
        result = self.review(series, start, end)
        self.assertLess(result["day_coverage"], 0.5 + 0.01)
        self.assertIsNone(result["rooms"]["living"]["day_mean_c"])
        self.assertNotIn("day_supports_night", result["rooms"]["living"])
        self.assertEqual(result["rooms"]["living"]["direction"], "increase")


def advice_row(direction="increase", cycle="active", comparable=3, confidence=0.7):
    return {"status": "review_conditions", "curve_gate": "eligible",
            "rooms": {"living": {"direction": "observe"}},
            "night_cycle": {"status": cycle, "anchor_at": BASE, "elapsed_hours": 96,
                            "earliest_review_at": BASE + 48 * HOUR,
                            "collecting_since": BASE, "next_review_at": BASE + 97 * HOUR},
            "night_review": {"status": "observed", "comparable_nights": comparable,
                             "valid_nights": comparable, "comparable_nights_needed": 0,
                             "rooms": {"living": {"status": "observed",
                                                  "direction": direction,
                                                  "night_relative_c": -1,
                                                  "comparable_nights": comparable,
                                                  "confidence": confidence,
                                                  "confidence_level": "medium"}}}}


PHYSICAL = {"living": {"name": "Living", "reference": "living",
                       "circuits": [{"id": "c8", "position": 8, "manifold_id": "m"}]},
            "warm": {"name": "Warm", "reference": "warm",
                     "circuits": [{"id": "c1", "position": 1, "manifold_id": "m"}]}}


class ActivationTest(unittest.TestCase):
    def apply(self, row, quality=None, missing=()):
        physical = {"living": PHYSICAL["living"]}
        apply_directions(row, physical, quality or {},
                         {"status": "no_adjustment"}, current_missing=missing)
        return row

    def test_flat_warning_does_not_block(self):
        row = self.apply(advice_row(), {"living": {
            "directional_status": "warning", "blocking": False, "flat_only": True,
            "flags": ["flat_with_changing_peers"]}})
        self.assertEqual(row["rooms"]["living"]["direction"], "increase")
        self.assertFalse(row["quality_limited"])
        self.assertEqual(row["rooms"]["living"]["sensor_quality_note"], "flat_value_normal")
        self.assertEqual(row["rooms"]["living"]["confidence"], 0.7)
        self.assertTrue(row["actionability"]["can_act_now"])
        self.assertEqual(row["actionability"]["comparable_nights"], 3)

    def test_excluded_room_degrades_only_itself(self):
        row = advice_row()
        row["night_review"]["rooms"]["warm"] = {
            "status": "observed", "direction": "decrease", "night_relative_c": 1,
            "comparable_nights": 3, "confidence": 0.7, "confidence_level": "medium"}
        apply_directions(row, PHYSICAL,
                         {"living": {"directional_status": "excluded", "blocking": True}},
                         {"status": "no_adjustment"})
        self.assertEqual(row["status"], "review_conditions")
        self.assertEqual(row["rooms"]["living"]["direction"], "observe")
        self.assertEqual(row["rooms"]["warm"]["direction"], "decrease")

    def test_current_missing_degrades_only_itself(self):
        row = advice_row()
        row["night_review"]["rooms"]["warm"] = {
            "status": "observed", "direction": "decrease", "night_relative_c": 1,
            "comparable_nights": 3, "confidence": 0.7, "confidence_level": "medium"}
        apply_directions(row, PHYSICAL, {}, {"status": "no_adjustment"},
                         current_missing={"living"})
        self.assertEqual(row["rooms"]["living"]["direction"], "observe")
        self.assertEqual(row["rooms"]["warm"]["direction"], "decrease")
        self.assertIn("current_sensor_missing", row["actionability"]["missing"])

    def test_collecting_actionability(self):
        row = advice_row(cycle="collecting")
        row["night_review"] = {"status": "insufficient_data", "rooms": {},
                               "comparable_nights_needed": 2}
        self.apply(row)
        act = row["actionability"]
        self.assertEqual(row["status"], "settling")
        self.assertFalse(act["can_act_now"])
        self.assertIn("minimum_48h_collection", act["missing"])
        self.assertEqual(act["earliest_review_at"], BASE + 48 * HOUR)
        self.assertIn("wait_until_earliest_review", act["what_user_can_do_now"])


class SaturatedCircuitTest(unittest.TestCase):
    TOPOLOGY = {"manifolds": [{"id": "m", "zone_id": "z"}],
                "circuits": [{"id": "c8", "manifold_id": "m"},
                             {"id": "c1", "manifold_id": "m"}]}
    POSITIONS = {"c8": {"manifold_id": "m", "fully_open": True,
                        "declared_at": "2026-12-01T00:00:00+00:00"}}

    def advice(self, cold_direction="increase", warm_direction="hold",
               warm_relative=0.8):
        return {"z": {"status": "review_conditions", "rooms": {
            "cold": {"direction": cold_direction, "confidence": 0.8,
                     "comparable_nights": 4, "relative_error_c": -1.0,
                     "circuits": [{"id": "c8", "position": 8, "manifold_id": "m"}]},
            "warm": {"direction": warm_direction, "confidence": 0.7,
                     "comparable_nights": 4, "relative_error_c": warm_relative,
                     "circuits": [{"id": "c1", "position": 1, "manifold_id": "m"}]}}}}

    def test_cold_saturated_closes_warm_gradually(self):
        advice = self.advice()
        apply_valve_limits(self.TOPOLOGY, advice, self.POSITIONS)
        cold = advice["z"]["rooms"]["cold"]
        warm = advice["z"]["rooms"]["warm"]
        self.assertTrue(cold["redistribution_required"])
        self.assertEqual(cold["circuits"][0]["feasible_action"],
                         "close_warm_circuits_gradually")
        self.assertEqual(warm["direction"], "decrease")
        self.assertEqual(warm["reason"], "saturated_redistribution")
        circuit = warm["circuits"][0]
        self.assertEqual((circuit["direction"], circuit["feasible_direction"]),
                         ("decrease", "decrease"))
        self.assertTrue(circuit["gradual"])
        self.assertEqual(circuit["redistribute_to_circuit_ids"], ["c8"])

    def test_warm_saturated_can_close_gradually(self):
        advice = self.advice(cold_direction="decrease", warm_direction="hold",
                             warm_relative=0.0)
        apply_valve_limits(self.TOPOLOGY, advice, self.POSITIONS)
        circuit = advice["z"]["rooms"]["cold"]["circuits"][0]
        self.assertEqual(circuit["feasible_direction"], "decrease")
        self.assertEqual(circuit["reason"],
                         "saturated_room_too_warm_close_gradually")
        self.assertTrue(circuit["gradual"])

    def test_explicit_circuit_direction_without_saturation(self):
        advice = self.advice()
        apply_valve_limits(self.TOPOLOGY, advice, {})
        self.assertEqual(advice["z"]["rooms"]["cold"]["circuits"][0]["direction"],
                         "increase")
        self.assertEqual(advice["z"]["rooms"]["warm"]["circuits"][0]["direction"],
                         "hold")


class FlatAndOverrideTest(unittest.TestCase):
    def series(self):
        start = BASE
        end = BASE + 2 * 86400
        series = {"living": {}, "other": {}, "__outdoor__": {}}
        for i, stamp in enumerate(range(start, end, SLOT)):
            series["living"][str(stamp)] = 22.0            # constant 24 h+
            series["other"][str(stamp)] = 21 + (i % 24) / 10
            series["__outdoor__"][str(stamp)] = -2 + (i % 48) / 5
        return series, start, end

    def test_flat_is_warning_not_blocking(self):
        series, start, end = self.series()
        quality = directional_quality(series, ROOMS, start, end,
                                      complete_window=False)
        self.assertEqual(quality["living"]["directional_status"], "warning")
        self.assertFalse(quality["living"]["blocking"])
        self.assertEqual(blocking_rooms(quality), set())

    def test_user_overrides(self):
        series, start, end = self.series()
        quality = directional_quality(series, ROOMS, start, end,
                                      complete_window=False,
                                      user_overrides={"living": "confirmed_ok",
                                                      "other": "excluded"})
        self.assertEqual(quality["living"]["directional_status"], "user_confirmed")
        self.assertFalse(quality["living"]["blocking"])
        self.assertEqual(quality["other"]["directional_status"], "excluded")
        self.assertEqual(blocking_rooms(quality), {"other"})


class SessionExpiryTest(unittest.TestCase):
    def session(self, age_seconds):
        started = datetime.fromtimestamp(BASE, timezone.utc).isoformat()
        return {"token": "t", "manifold_id": "m", "stage": "adjusting",
                "started_at": started}, BASE + age_seconds

    def test_fresh_session_blocks_with_expiry_info(self):
        session, now = self.session(3600)
        advice = session_advice({"z": {"status": "review_conditions", "rooms": {}}},
                                session, now=now)
        self.assertEqual(advice["z"]["status"], "adjustment_in_progress")
        self.assertEqual(advice["z"]["actionability"]["session_expires_at"],
                         BASE + SESSION_MAX_AGE_SECONDS)

    def test_forgotten_session_unblocks_with_warning(self):
        session, now = self.session(SESSION_MAX_AGE_SECONDS + 3600)
        self.assertTrue(session_status(session, now)["expired"])
        advice = session_advice({"z": {"status": "review_conditions",
                                       "rooms": {"living": {"direction": "increase"}}}},
                                session, now=now)
        self.assertEqual(advice["z"]["status"], "review_conditions")
        self.assertTrue(advice["z"]["adjustment_session_expired"])
        self.assertEqual(advice["z"]["warnings"][0]["type"],
                         "adjustment_session_expired")


class FakeStore:
    def __init__(self):
        self.data = None

    async def async_load(self):
        return self.data

    async def async_save(self, data):
        self.data = data


TOPOLOGY = {"manifolds": [{"id": "m", "zone_id": "z"}],
            "zones": [{"id": "z", "name": "Z", "operating_mode": "weather",
                       "circuit_control": "manual"}],
            "circuits": [{"id": "c1", "manifold_id": "m", "room_id": "living",
                          "position": 1},
                         {"id": "c2", "manifold_id": "m", "room_id": "other",
                          "position": 2}],
            "rooms": [{"id": "living", "name": "Living", "heating_target_c": 22},
                      {"id": "other", "name": "Other", "heating_target_c": 22}],
            "sources": [{"id": "hp", "zone_ids": ["z"], "source_type": "heat_pump"}],
            "bindings": [], "outdoor_entity_id": "sensor.out"}


class JournalTest(unittest.IsolatedAsyncioTestCase):
    async def test_override_persisted_and_single_change_warning(self):
        store = FakeStore()
        journal = HydraulicJournal(store)
        await journal.async_set_room_quality_override("living", "confirmed_ok",
                                                      confirmed=True)
        self.assertEqual(store.data["room_quality_overrides"],
                         {"living": "confirmed_ok"})
        reloaded = HydraulicJournal(store)
        await reloaded.async_load()
        self.assertEqual(reloaded.room_quality_overrides, {"living": "confirmed_ok"})

        t0 = datetime.fromtimestamp(BASE, timezone.utc)
        first = await journal.async_append(
            TOPOLOGY, "m", {"c1": 2.0, "c2": 2.0}, phase="before", now=t0)
        second = await journal.async_append(
            TOPOLOGY, "m", {"c1": 2.5, "c2": 1.5}, phase="adjustment",
            previous_id=first["id"], adjusted_circuit_ids=["c1", "c2"],
            now=t0 + timedelta(hours=10))
        # Avertisment, nu blocare: reglajul e înregistrat.
        self.assertEqual(second["warnings"][0]["type"], "single_change_too_soon")
        self.assertEqual(second["warnings"][0]["hours_since_previous_adjustment"], 10)


class AdjustmentEffectJournalTest(unittest.TestCase):
    def fixture(self, adjusted):
        # before la BASE, adjustment la BASE+1h; efect măsurat după 48+24 h.
        journal = [
            {"id": "b", "manifold_id": "m", "phase": "before", "previous_id": None,
             "timestamp": datetime.fromtimestamp(BASE, timezone.utc).isoformat(),
             "flows_lmin": {"c1": 2.0, "c2": 2.0}, "manifold_total_lmin": 4.0,
             "total_provenance": "sum_all_circuits", "adjusted_circuit_ids": []},
            {"id": "a", "manifold_id": "m", "phase": "adjustment", "previous_id": "b",
             "timestamp": datetime.fromtimestamp(BASE + 1800, timezone.utc).isoformat(),
             "flows_lmin": {"c1": 2.5, "c2": 1.5}, "manifold_total_lmin": 4.0,
             "total_provenance": "sum_all_circuits",
             "adjusted_circuit_ids": adjusted}]
        series = {"living": {}, "other": {}, "__outdoor__": {}}
        for stamp in range(BASE - 86400, BASE + 4 * 86400, SLOT):
            after = stamp >= BASE + 1800 + 48 * HOUR
            series["living"][str(stamp)] = 21.5 if after else 20.5
            series["other"][str(stamp)] = 22.0
            series["__outdoor__"][str(stamp)] = 2.0
        return journal, series

    def test_single_circuit_measured_effect_fields(self):
        journal, series = self.fixture(["c1"])
        effect = latest_effect(TOPOLOGY, series, BASE + 4 * 86400, journal,
                               BASE - 2 * 86400, "z", {"living": {}, "other": {}})
        self.assertEqual(effect["status"], "observed_effect")
        self.assertIn("measured_effect_c", effect)
        self.assertEqual(effect["journal"]["before_snapshot_id"], "b")
        self.assertEqual(effect["journal"]["after_snapshot_id"], "a")
        self.assertEqual(effect["journal"]["settle_hours"], 48)
        self.assertEqual(effect["journal"]["flow_before_lmin"], 2.0)

    def test_multi_circuit_measured_effects(self):
        journal, series = self.fixture(["c1", "c2"])
        effect = latest_effect(TOPOLOGY, series, BASE + 4 * 86400, journal,
                               BASE - 2 * 86400, "z", {"living": {}, "other": {}})
        self.assertEqual(effect["status"], "multiple_or_unknown_circuits")
        self.assertEqual(effect["effect_state"], "measured")
        self.assertIn("c1", effect["measured_effects"])
        self.assertEqual(effect["journal"]["adjusted_circuit_ids"], ["c1", "c2"])

    def test_awaiting_measurement_fields(self):
        journal, series = self.fixture(["c1", "c2"])
        effect = latest_effect(TOPOLOGY, series, BASE + 10 * HOUR, journal,
                               BASE - 2 * 86400, "z", {"living": {}, "other": {}})
        self.assertEqual(effect["effect_state"], "awaiting_measurement")
        self.assertIsNotNone(effect["journal"]["evaluation_due_at"])


if __name__ == "__main__":
    unittest.main()


class TotalLiveFlowTests(unittest.TestCase):
    """A5: in AHS the manifold total is pump + boiler, cumulative."""

    def topology(self):
        return {"manifolds": [{"id": "m1", "zone_id": "z1"}],
                "sources": [{"id": "pdc", "zone_ids": ["z1"]},
                            {"id": "ct", "zone_ids": ["z1"]}],
                "telemetry": [
                    {"group": "sources", "owner_id": "pdc", "role": "flow", "entity_id": "sensor.pdc_flow"},
                    {"group": "sources", "owner_id": "ct", "role": "flow", "entity_id": "sensor.ct_flow"}]}

    def test_cumulative_ahs_total(self):
        from custom_components.hyundai_controller.thermelyvo_engine.hydraulic_workflow import total_live_flow
        values = {"sensor.pdc_flow": 1.5, "sensor.ct_flow": 1.0}
        result = total_live_flow(self.topology(), "m1", values.get)
        self.assertEqual(result["total_live_m3h"], 2.5)
        self.assertEqual(result["basis"], "cumulative_sources")

    def test_missing_component_never_invents_partial_total(self):
        from custom_components.hyundai_controller.thermelyvo_engine.hydraulic_workflow import total_live_flow
        result = total_live_flow(self.topology(), "m1", {"sensor.pdc_flow": 1.5}.get)
        self.assertIsNone(result["total_live_m3h"])
        self.assertEqual(result["missing"], ["sensor.ct_flow"])
