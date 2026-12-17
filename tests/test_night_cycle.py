import unittest
from datetime import datetime, timezone
from tools.night_cycle import cycle_anchor, review_window, HOUR, SLOT, MAX_SECONDS

BASE = int(datetime(2026, 12, 1, tzinfo=timezone.utc).timestamp())


def reading(key, hours, phase, flows, previous=None, marked=None, mid="m"):
    return {"id": key, "timestamp": datetime.fromtimestamp(BASE + hours * HOUR, timezone.utc).isoformat(),
            "phase": phase, "manifold_id": mid, "flows_lmin": flows,
            "previous_id": previous, "adjusted_circuit_ids": marked or []}


class NightCycleTest(unittest.TestCase):
    def test_hourly_cumulative_not_rolling(self):
        self.assertEqual(review_window(BASE + 47 * HOUR, BASE, BASE)["status"], "collecting")
        for h in (48, 49, 50, 120, 335):
            window = review_window(BASE + h * HOUR + 1200, BASE, BASE)
            self.assertEqual((window["status"], window["hours"], window["window_start"]), ("active", h, BASE))

    def test_no_expiry_continuous_monitoring(self):
        # Specificația Mirel: după 48 h monitorizarea continuă fără expirare,
        # cu reevaluare orară; fereastra de evidență alunecă, capată la 336 h.
        for delay in (0, 60, HOUR - 1, 30 * 24 * HOUR):
            row = review_window(BASE + MAX_SECONDS + delay, BASE, BASE)
            self.assertEqual(row["status"], "active")
            self.assertFalse(row["expires"])
            self.assertTrue(row["continuous_monitoring"])
            self.assertLessEqual(row["hours"], 336)

    def test_fractional_adjustment_does_not_include_prior_slot(self):
        at = BASE + 17
        row = review_window(at + 49 * HOUR, at, at)
        self.assertEqual(row["window_start"], BASE + SLOT)
        final = review_window(at + MAX_SECONDS, at, at)
        self.assertLessEqual(final["window_end"], at + MAX_SECONDS)
        self.assertLessEqual(final["hours"], 336)

    def test_epoch_limits_evidence_not_deadline(self):
        row = review_window(BASE + 80 * HOUR, BASE, BASE + 40 * HOUR)
        self.assertEqual(row["status"], "collecting")
        row = review_window(BASE + 90 * HOUR, BASE, BASE + 40 * HOUR)
        self.assertEqual((row["hours"], row["deadline_at"]), (50, None))
        self.assertEqual(review_window(BASE + MAX_SECONDS, BASE, BASE + 320 * HOUR)["status"], "collecting")

    def test_observations_and_unpaired_before_do_not_reset(self):
        rows = [reading("a", 0, "before", {"c": 1}),
                reading("b", 10, "observation", {"c": 2}),
                reading("c", 20, "before", {"c": 2})]
        result = cycle_anchor(rows, {"m": {"c"}})
        self.assertEqual((result["anchor_at"], result["anchor_kind"]), (BASE, "initial_reference"))
        rows.append(reading("d", 30, "adjustment", {"c": 3}, "c", ["c"]))
        result = cycle_anchor(rows, {"m": {"c"}})
        self.assertEqual((result["anchor_at"], result["anchor_kind"]), (BASE + 30 * HOUR, "confirmed_adjustment"))

    def test_unconfirmed_intervention_blocks_without_reset(self):
        rows = [reading("a", 0, "before", {"c": 1, "d": 1}),
                reading("b", 10, "adjustment", {"c": 2}, "a", ["c"])]
        self.assertEqual(cycle_anchor(rows, {"m": {"c", "d"}})["status"], "unconfirmed_intervention")
        rows.append(reading("c", 20, "adjustment", {"c": 2, "d": 1}, "a", ["c"]))
        self.assertEqual(cycle_anchor(rows, {"m": {"c", "d"}})["anchor_at"], BASE + 20 * HOUR)

    def test_legacy_after_and_multiple_manifolds(self):
        rows = [reading("a", 0, "before", {"c": 1}),
                reading("b", 12, "before", {"d": 1}, mid="other"),
                reading("c", 20, "after", {"c": 2}, "a")]
        self.assertEqual(cycle_anchor(rows, {"m": {"c"}, "other": {"d"}})["anchor_at"], BASE + 20 * HOUR)
        self.assertEqual(cycle_anchor(rows[:1], {"m": {"c"}, "other": {"d"}})["status"], "initial_reference_required")


if __name__ == "__main__":
    unittest.main()
