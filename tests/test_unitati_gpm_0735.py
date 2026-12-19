"""0.7.35: dual-scale meters l/min + GPM, float sinks (19 Dec 2026).

Mirel's physical meters carry 1-6 l/min on one side and 0.25-1.5 US
GPM on the other (180 degrees around the tube). He must be able to
enter each loop in whichever unit he read, see the manifold total in
both units, and the illustrated float must behave like the real one:
scale reads top to bottom, small flow at the top, and opening the
valve makes the float sink.
"""
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for _name in ("custom_components", "custom_components.hyundai_controller",
              "custom_components.hyundai_controller.thermelyvo_engine"):
    if _name not in sys.modules:
        _mod = types.ModuleType(_name)
        _mod.__path__ = [str(ROOT / _name.replace(".", "/"))]
        sys.modules[_name] = _mod

from custom_components.hyundai_controller.thermelyvo_engine.journal import (  # noqa: E402
    GPM_TO_LMIN, entered_to_lmin, lmin_to_gpm, make_snapshot)

PANEL_JS = (ROOT / "custom_components/hyundai_controller"
            / "thermelyvo_engine/frontend/panel.js").read_text()


def topology():
    return {
        "manifolds": [{"id": "m1", "zone_id": "z1"}],
        "circuits": [{"id": f"c{i}", "manifold_id": "m1", "position": i}
                     for i in (1, 2, 3)],
    }


class ConversionTest(unittest.TestCase):
    def test_scales_correspond(self):
        # The two printed scales describe the same physical range.
        self.assertAlmostEqual(entered_to_lmin(0.25, "gpm"), 0.95, places=2)
        self.assertAlmostEqual(entered_to_lmin(1.5, "gpm"), 5.68, places=2)

    def test_round_trip(self):
        for gpm in (0.25, 0.5, 0.75, 1.0, 1.5):
            self.assertAlmostEqual(
                lmin_to_gpm(entered_to_lmin(gpm, "gpm")), gpm, places=9)
        for lmin in (0.9, 1.2, 2.2, 6.0):
            self.assertAlmostEqual(
                entered_to_lmin(lmin_to_gpm(lmin), "gpm"), lmin, places=9)
        self.assertEqual(entered_to_lmin(1.2, "l/min"), 1.2)
        self.assertEqual(GPM_TO_LMIN, 3.78541)

    def test_unknown_unit_rejected(self):
        with self.assertRaises(ValueError):
            entered_to_lmin(1.0, "gal/h")


class SnapshotTest(unittest.TestCase):
    def test_mixed_units_per_loop_total_both(self):
        # c1 read in GPM, c2/c3 in l/min: storage stays l/min, the
        # physically read value+unit are kept, total exists in both.
        readings = {"c1": entered_to_lmin(0.5, "gpm"), "c2": 0.9, "c3": 1.0}
        entered = {"c1": {"value": 0.5, "unit": "gpm"},
                   "c2": {"value": 0.9, "unit": "l/min"},
                   "c3": {"value": 1.0, "unit": "l/min"}}
        snap = make_snapshot(topology(), "m1", readings,
                             entered_readings=entered)
        self.assertAlmostEqual(snap["flows_lmin"]["c1"], 1.892705)
        self.assertEqual(snap["entered_readings"], entered)
        self.assertAlmostEqual(snap["manifold_total_lmin"],
                               1.892705 + 0.9 + 1.0)
        self.assertAlmostEqual(snap["manifold_total_gpm"],
                               snap["manifold_total_lmin"] / GPM_TO_LMIN)

    def test_mismatch_between_entered_and_stored_rejected(self):
        with self.assertRaises(ValueError):
            make_snapshot(topology(), "m1", {"c1": 0.5, "c2": 0.9, "c3": 1.0},
                          entered_readings={"c1": {"value": 0.5,
                                                   "unit": "gpm"}})

    def test_legacy_snapshot_without_entered_still_works(self):
        snap = make_snapshot(topology(), "m1",
                             {"c1": 2.0, "c2": 0.9, "c3": 1.0})
        self.assertEqual(snap["entered_readings"], {})
        self.assertAlmostEqual(snap["manifold_total_gpm"], 3.9 / GPM_TO_LMIN)


class FrontendTest(unittest.TestCase):
    def test_unit_selector_per_loop_and_total_both_units(self):
        self.assertIn('new Option("GPM","gpm")', PANEL_JS)
        self.assertIn("draft.units[circuit.id]", PANEL_JS)
        self.assertIn("entered_readings:enteredReadings", PANEL_JS)
        self.assertIn('sum.total.toFixed(2)+" l/min · "+sum.totalGpm.toFixed(2)+" GPM"',
                      PANEL_JS)

    def test_dual_scales_with_units_and_beautified_meter(self):
        # Left of the tube: l/min 1-6 top to bottom, unit above the
        # scale; right of the tube: GPM 0,25-1,5, unit above. Pink/
        # violet tube, red float, red cap below, like the real meter.
        self.assertIn('"meter-scale meter-scale-lmin"', PANEL_JS)
        self.assertIn('"meter-scale meter-scale-gpm"', PANEL_JS)
        self.assertIn('this.node("span","l/min","meter-scale-unit")', PANEL_JS)
        self.assertIn('this.node("span","GPM","meter-scale-unit")', PANEL_JS)
        self.assertIn('for(const mark of [1,2,3,4,5,6])marksLmin.append', PANEL_JS)
        self.assertIn('["0,25","0,5","0,75","1","1,25","1,5"]', PANEL_JS)
        self.assertIn("meterWrap.append(scaleLmin,meter,scaleGpm)", PANEL_JS)
        self.assertIn('"meter-cap"', PANEL_JS)
        self.assertIn("rgba(210,80,180", PANEL_JS)  # pink/violet tube
        self.assertIn("background:#e23b2e", PANEL_JS)  # red float
        self.assertIn("#d64533", PANEL_JS)  # red cap

    def test_live_total_card_on_the_left(self):
        # Modest live total display in m3/h (with l/min equivalent),
        # updated in place every second without re-rendering the form.
        self.assertIn('"manifold-board"', PANEL_JS)
        self.assertIn('"live-total-card"', PANEL_JS)
        self.assertIn("board.append(liveCard)", PANEL_JS)
        self.assertIn("board.append(loops)", PANEL_JS)
        self.assertIn('liveM3h.dataset.liveM3h=""', PANEL_JS)
        self.assertIn('el.querySelector("[data-live-m3h]")', PANEL_JS)
        self.assertIn('el.querySelector("[data-live-lmin]")', PANEL_JS)
        self.assertIn('"m³/h"', PANEL_JS)

    def test_live_effect_proportional_all_loops(self):
        # Mirel's example: total 1.5 -> 1.0 m3/h, a loop at 2 l/min
        # (share 2/25 of a 25 l/min manual sum) drops proportionally
        # to 2/3, and its float rises (smaller flow = higher float).
        def estimate(share, m3h):
            return share * m3h * 1000 / 60
        share = 2.0 / 25.0
        self.assertAlmostEqual(estimate(share, 1.5), 2.0)
        self.assertAlmostEqual(estimate(share, 1.0), 2.0 * 2 / 3)
        # Every loop gets its share tagged, whatever the loop count,
        # and the per-second update only touches the tagged elements.
        self.assertIn("loop.dataset.liveShare=String(reading.value/manualSum)",
                      PANEL_JS)
        self.assertIn("liveEstimate(share, liveM3h)", PANEL_JS)
        self.assertIn("const estimated=this.liveEstimate(share,live.m3h)",
                      PANEL_JS)
        self.assertIn("this.liveEstimate(reading.value/manualSum,live.m3h)",
                      PANEL_JS)
        self.assertIn("setInterval(() => { if (!document.hidden) "
                      "this.updateLiveFlowmeters(); }, 1000)", PANEL_JS)

    def test_float_sinks_with_flow_scale_top_to_bottom(self):
        # Position is % from the TOP: small flow near the top (1),
        # large flow near the bottom (6). No bottom-anchored float left.
        self.assertIn("floatTopPercent(flowLmin)", PANEL_JS)
        self.assertIn('float.style.top="calc("+this.floatTopPercent(shown)',
                      PANEL_JS)
        self.assertIn('float.style.top="calc("+this.floatTopPercent(estimated)',
                      PANEL_JS)
        self.assertNotIn("float.style.bottom", PANEL_JS)
        self.assertIn("for(const mark of [1,2,3,4,5,6])", PANEL_JS)
        self.assertIn("transition:top .8s ease", PANEL_JS)


if __name__ == "__main__":
    unittest.main()
