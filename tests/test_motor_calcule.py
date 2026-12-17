"""Pure engine calculations: calculations, thermal_balance, room_physics.

These modules had no direct fast-test coverage. Values below are computed
independently (by hand / known physics), not copied from the implementation.
"""
import importlib.util
from pathlib import Path
import unittest

ENGINE = Path(__file__).parents[1] / "custom_components/hyundai_controller/thermelyvo_engine"


def load(name):
    spec = importlib.util.spec_from_file_location(name, ENGINE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


calc = load("calculations")
balance = load("thermal_balance")
physics = load("room_physics")


class CalculationsTests(unittest.TestCase):
    def test_balancing_capability(self):
        self.assertEqual(calc.balancing_capability("weather", "manual"),
                         "weather_compensation")
        self.assertEqual(calc.balancing_capability("fixed", "open"),
                         "fixed_supply")
        # Unknown mode or non-adjustable circuits: monitor only.
        self.assertEqual(calc.balancing_capability("weather", "thermostatic"),
                         "monitor_only")
        self.assertEqual(calc.balancing_capability("cooling", "manual"),
                         "monitor_only")
        self.assertEqual(calc.balancing_capability(None, None), "monitor_only")

    def test_normalize_flow_scales_by_total(self):
        # Circuit is 1/4 of the total; at a 20 L/min reference it is 5.
        self.assertEqual(calc.normalize_flow(2.0, 8.0, 20.0), 5.0)
        self.assertEqual(calc.normalize_flow(0.0, 8.0, 20.0), 0.0)
        self.assertEqual(calc.normalize_flow(8.0, 8.0, 20.0), 20.0)

    def test_normalize_flow_rejects_invalid(self):
        for args in [(None, 8.0, 20.0), (2.0, None, 20.0), (2.0, 8.0, None),
                     (2.0, 0.0, 20.0), (2.0, 8.0, 0.0), (2.0, -8.0, 20.0),
                     (-1.0, 8.0, 20.0), (9.0, 8.0, 20.0),
                     (True, 8.0, 20.0), (float("nan"), 8.0, 20.0),
                     (2.0, float("inf"), 20.0)]:
            self.assertIsNone(calc.normalize_flow(*args), args)

    def test_thermal_power_water(self):
        # 1 m3/h of water, dT=5 K: 1000*4186*(1/3600)*5 = 5813.9 W.
        power = calc.thermal_power_w(1.0, 35.0, 30.0, 1000.0, 4186.0)
        self.assertAlmostEqual(power, 5813.888, places=2)
        # Cooling direction is signed, zero flow is zero power.
        self.assertAlmostEqual(
            calc.thermal_power_w(1.0, 30.0, 35.0, 1000.0, 4186.0),
            -5813.888, places=2)
        self.assertEqual(calc.thermal_power_w(0.0, 35.0, 30.0, 1000.0, 4186.0), 0.0)

    def test_thermal_power_rejects_invalid(self):
        for args in [(None, 35, 30, 1000, 4186), (-1, 35, 30, 1000, 4186),
                     (1, 35, 30, 0, 4186), (1, 35, 30, 1000, 0),
                     (1, 35, 30, -1000, 4186), (1, float("nan"), 30, 1000, 4186)]:
            self.assertIsNone(calc.thermal_power_w(*args), args)

    def test_period_cop(self):
        self.assertEqual(calc.period_cop(12.0, 3.0), 4.0)
        self.assertEqual(calc.period_cop(0.0, 3.0), 0.0)
        for args in [(12.0, 0.0), (12.0, -1.0), (None, 3.0), (12.0, None),
                     (float("inf"), 3.0)]:
            self.assertIsNone(calc.period_cop(*args), args)

    def test_dew_point_known_values(self):
        # At 100% humidity the dew point equals the temperature.
        self.assertAlmostEqual(calc.dew_point_c(20.0, 100.0), 20.0, places=6)
        self.assertAlmostEqual(calc.dew_point_c(0.0, 100.0), 0.0, places=6)
        # 20 C / 50% RH -> about 9.3 C (standard psychrometric value).
        self.assertAlmostEqual(calc.dew_point_c(20.0, 50.0), 9.27, delta=0.1)
        # Drier air, lower dew point; warmer air at same RH, higher dew point.
        self.assertLess(calc.dew_point_c(20.0, 30.0), calc.dew_point_c(20.0, 60.0))
        self.assertLess(calc.dew_point_c(10.0, 50.0), calc.dew_point_c(25.0, 50.0))

    def test_dew_point_rejects_out_of_range(self):
        for args in [(-1.0, 50.0), (51.0, 50.0), (20.0, 0.0), (20.0, 101.0),
                     (None, 50.0), (20.0, None), (20.0, float("nan"))]:
            self.assertIsNone(calc.dew_point_c(*args), args)


def series_for(rooms_values, start=0, hours=48):
    """Constant-temperature 5-minute series per room id."""
    return {rid: {str(t): value for t in range(start, start + hours * 3600, 300)}
            for rid, value in rooms_values.items()}


class ThermalBalanceTests(unittest.TestCase):
    ROOMS = [{"id": "a", "target_c": 22.0, "area_m2": 20.0},
             {"id": "b", "target_c": 22.0, "area_m2": 10.0}]

    def test_near_targets(self):
        result = balance.analyze_zone(
            self.ROOMS, series_for({"a": 22.1, "b": 21.9}),
            0, 48 * 3600, eligible=True)
        self.assertEqual(result["status"], "observed")
        self.assertEqual(result["pattern"], "near_targets")
        self.assertEqual(result["coverage"], 1.0)
        # Area-weighted common error: (0.1*20 + -0.1*10)/30 = 0.0333.
        self.assertAlmostEqual(result["common_error_c"], 1 / 30, places=6)
        self.assertEqual(result["weighting"], "area")
        self.assertAlmostEqual(result["rooms"]["a"]["residual_c"],
                               0.1 - 1 / 30, places=6)
        self.assertEqual(result["rooms"]["a"]["within_fraction"], 1.0)

    def test_distribution_pattern(self):
        # One room hot, one cold, mean on target: distribution problem.
        result = balance.analyze_zone(
            self.ROOMS, series_for({"a": 23.0, "b": 20.0}),
            0, 48 * 3600, eligible=True)
        self.assertEqual(result["pattern"], "distribution")
        self.assertGreater(result["rooms"]["a"]["residual_c"], 0.3)
        self.assertLess(result["rooms"]["b"]["residual_c"], -0.3)
        self.assertEqual(result["rooms"]["a"]["within_fraction"], 0.0)

    def test_common_pattern(self):
        # Both rooms equally below target: common (supply) problem.
        result = balance.analyze_zone(
            self.ROOMS, series_for({"a": 21.0, "b": 21.0}),
            0, 48 * 3600, eligible=True)
        self.assertEqual(result["pattern"], "common")
        self.assertAlmostEqual(result["common_error_c"], -1.0)

    def test_not_eligible_and_settling(self):
        series = series_for({"a": 22.0, "b": 22.0})
        result = balance.analyze_zone(self.ROOMS, series, 0, 48 * 3600,
                                      eligible=False)
        self.assertEqual(result["status"], "monitor_only")
        result = balance.analyze_zone(self.ROOMS, series, 0, 48 * 3600,
                                      eligible=True, last_adjustment=3600)
        self.assertEqual(result["status"], "settling")

    def test_insufficient_data_guards(self):
        series = series_for({"a": 22.0, "b": 22.0})
        # Window shorter than 24 h.
        self.assertEqual(balance.analyze_zone(
            self.ROOMS, series, 0, 12 * 3600, eligible=True)["status"],
            "insufficient_data")
        # Unaligned slot boundary.
        self.assertEqual(balance.analyze_zone(
            self.ROOMS, series, 60, 48 * 3600 + 60, eligible=True)["status"],
            "insufficient_data")
        # Duplicate room ids.
        dup = [dict(self.ROOMS[0]), dict(self.ROOMS[0])]
        self.assertEqual(balance.analyze_zone(
            dup, series, 0, 48 * 3600, eligible=True)["status"],
            "insufficient_data")
        # Missing target.
        no_target = [{"id": "a"}, {"id": "b", "target_c": 22.0}]
        self.assertEqual(balance.analyze_zone(
            no_target, series, 0, 48 * 3600, eligible=True)["status"],
            "insufficient_data")
        # Coverage below 90%: drop half of room b.
        sparse = series_for({"a": 22.0, "b": 22.0})
        sparse["b"] = {k: v for i, (k, v) in enumerate(sparse["b"].items())
                       if i % 2 == 0}
        result = balance.analyze_zone(self.ROOMS, sparse, 0, 48 * 3600,
                                      eligible=True)
        self.assertEqual(result["status"], "insufficient_data")
        self.assertAlmostEqual(result["coverage"], 0.5, delta=0.01)

    def test_unweighted_without_areas(self):
        rooms = [{"id": "a", "target_c": 22.0}, {"id": "b", "target_c": 22.0}]
        result = balance.analyze_zone(
            rooms, series_for({"a": 22.4, "b": 21.6}), 0, 48 * 3600,
            eligible=True)
        self.assertEqual(result["weighting"], "equal_rooms")
        self.assertAlmostEqual(result["common_error_c"], 0.0, places=6)


class RoomPhysicsTests(unittest.TestCase):
    TOPOLOGY = {"rooms": [{"id": "r1", "area_m2": 20.0}],
                "circuits": [{"id": "c1", "room_id": "r1", "length_m": 80.0},
                             {"id": "c2", "room_id": "r1", "length_m": 60.0}],
                "building_details": {}}

    def test_configure_room_validates(self):
        data = physics.configure_room(self.TOPOLOGY, "r1",
                                      {"height_m": 2.6, "envelope_confirmed": True})
        self.assertEqual(data["rooms"][0]["room_physics"],
                         {"height_m": 2.6, "envelope_confirmed": True})
        # Original topology is not mutated.
        self.assertNotIn("room_physics", self.TOPOLOGY["rooms"][0])
        # Clearing all fields removes the declaration.
        data = physics.configure_room(data, "r1", {"height_m": None})
        self.assertNotIn("room_physics", data["rooms"][0])
        for bad in ({"unknown_field": 1}, {"height_m": 0.5},
                    {"height_m": 25}, {"height_m": "2.6"},
                    {"envelope_confirmed": "yes"},
                    {"heated_floor_m2": 21.0},
                    {"wall_mass_area_m2": 10.0, "wall_external_area_m2": 11.0}):
            with self.assertRaises(ValueError, msg=str(bad)):
                physics.configure_room(self.TOPOLOGY, "r1", bad)
        with self.assertRaises(ValueError):
            physics.configure_room(self.TOPOLOGY, "missing", {"height_m": 2.6})

    def test_inventory_air_and_screed_capacity(self):
        topology = physics.configure_room(self.TOPOLOGY, "r1", {
            "height_m": 2.5, "heated_floor_m2": 20.0, "screed_cm": 6.0,
            "screed_density": 2000.0, "screed_cp": 840.0, "screed_lambda": 1.4})
        inv = physics.inventory(topology, topology["rooms"][0])
        self.assertEqual(inv["volume_m3"], 50.0)
        # Air: 50 m3 * 1.0 kg/m3 * 1000 J/kgK / 3600 = 13.889 Wh/K.
        self.assertAlmostEqual(inv["capacity_wh_k"]["air"], 50 * 1000 / 3600)
        # Screed: 20 m2 * 0.06 m * 2000 * 840 / 3600 = 560 Wh/K.
        self.assertAlmostEqual(inv["capacity_wh_k"]["screed"], 560.0)
        self.assertAlmostEqual(inv["known_solid_storage_wh_k"], 560.0)
        # No wall declared: total storage stays unknown, envelope incomplete.
        self.assertIsNone(inv["declared_storage_wh_k"])
        self.assertFalse(inv["complete_envelope"])
        self.assertIsNone(inv["outdoor_h_w_k"])
        # Screed resistance: 0.06/1.4 m2K/W.
        self.assertAlmostEqual(inv["screed_r_m2k_w"], 0.06 / 1.4)
        self.assertEqual(inv["circuit_count"], 2)
        self.assertEqual(inv["pipe_length_m"], 140.0)
        self.assertTrue(inv["advisory_only"])

    def test_inventory_none_without_declaration(self):
        self.assertIsNone(physics.inventory(self.TOPOLOGY,
                                            self.TOPOLOGY["rooms"][0]))

    def test_inventory_complete_envelope(self):
        fields = {
            "height_m": 2.5, "heated_floor_m2": 20.0, "screed_cm": 6.0,
            "screed_density": 2000.0, "screed_cp": 840.0, "screed_lambda": 1.4,
            "wall_mass_area_m2": 30.0, "wall_external_area_m2": 30.0,
            "wall_cm": 25.0, "wall_density": 1800.0, "wall_cp": 880.0,
            "wall_lambda": 0.77, "wall_insulation_cm": 10.0,
            "wall_insulation_lambda": 0.04,
            "ceiling_area_m2": 20.0, "ceiling_u": 0.2,
            "window_area_m2": 4.0, "window_u": 1.1,
            "ground_area_m2": 20.0, "ground_u": 0.3,
            "ground_temperature_c": 10.0, "air_changes_h": 0.5,
            "other_outdoor_h_w_k": 2.0, "envelope_confirmed": True}
        topology = physics.configure_room(self.TOPOLOGY, "r1", fields)
        inv = physics.inventory(topology, topology["rooms"][0])
        self.assertTrue(inv["complete_envelope"])
        # Wall R = 0.13+0.04 + 0.25/0.77 + 0.10/0.04; H = 30/R.
        wall_h = 30.0 / (0.17 + 0.25 / 0.77 + 0.10 / 0.04)
        self.assertAlmostEqual(inv["conductance_w_k"]["wall"], wall_h)
        self.assertAlmostEqual(inv["conductance_w_k"]["ceiling"], 4.0)
        self.assertAlmostEqual(inv["conductance_w_k"]["window"], 4.4)
        # Ventilation: 50 m3 * 0.5/h * 1000 / 3600 = 6.944 W/K.
        self.assertAlmostEqual(inv["conductance_w_k"]["ventilation"],
                               50 * 0.5 * 1000 / 3600)
        expected_outdoor = wall_h + 4.0 + 4.4 + 50 * 0.5 * 1000 / 3600 + 2.0
        self.assertAlmostEqual(inv["outdoor_h_w_k"], expected_outdoor)
        self.assertAlmostEqual(inv["ground_h_w_k"], 6.0)
        # Wall capacity: 30 * 0.25 * 1800 * 880 / 3600 = 3300 Wh/K.
        self.assertAlmostEqual(inv["capacity_wh_k"]["wall"], 3300.0)
        self.assertAlmostEqual(inv["declared_storage_wh_k"],
                               50 * 1000 / 3600 + 560.0 + 3300.0)


if __name__ == "__main__":
    unittest.main()
