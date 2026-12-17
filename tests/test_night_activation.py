import unittest
from tools.night_activation import apply_directions

PHYSICAL = {"living": {"name": "Living", "reference": "living", "circuits": [{"id": "c", "position": 1, "manifold_id": "m"}]}}


def row(direction="increase", status="observed", cycle="active"):
    return {"status": "review_conditions", "curve_gate": "eligible", "supply_candidate": "lower",
            "common_direction": "review_supply", "balance_hours": 24,
            "rooms": {"living": {"direction": "decrease", "review_candidate": {"direction": "decrease"}, "learning": {"consistent": True}}},
            "night_cycle": {"status": cycle, "anchor_at": 0, "elapsed_hours": 72},
            "night_review": {"status": status, "shadow": True, "rooms": {"living": {"status": status,
                "direction": direction, "night_relative_c": -1, "comparable_nights": 3}}}}


class ActivationTest(unittest.TestCase):
    def apply(self, r, quality=None, effect=None, missing=False):
        apply_directions(r, PHYSICAL, quality or {}, {"status": "no_adjustment"} if effect is None else effect, current_missing=missing)
        return r["rooms"]["living"]

    def test_night_replaces_old_direction_and_removes_learning(self):
        r = row()
        x = self.apply(r)
        self.assertEqual(x["direction"], "increase")
        self.assertNotIn("learning", x)
        self.assertNotIn("review_candidate", x)
        self.assertEqual(r["legacy_advice"]["rooms"]["living"]["direction"], "decrease")
        self.assertNotIn("supply_candidate", r)
        self.assertFalse(r["night_review"]["shadow"])

    def test_missing_data_never_falls_back_to_day(self):
        r = row(status="insufficient_data")
        x = self.apply(r, missing=False)
        self.assertEqual((r["status"], x["direction"]), ("insufficient_data", "observe"))
        self.assertNotIn("review_candidate", x)
        # Senzor curent lipsă: degradează doar camera, nu toată casa.
        r = row()
        x = self.apply(r, missing=True)
        self.assertEqual(x["direction"], "observe")
        self.assertNotIn("review_candidate", x)

    def test_collecting_and_legacy_expired_no_longer_blocks(self):
        r = row(cycle="collecting")
        self.assertEqual(self.apply(r)["direction"], "observe")
        self.assertEqual(r["status"], "settling")
        # Ciclul nu mai expiră (specificația Mirel); statusul legacy
        # "expired" din date vechi nu mai blochează sfaturile.
        r = row(cycle="expired")
        self.assertEqual(self.apply(r)["direction"], "increase")
        r = row(); r["status"] = "configure_rooms"
        self.assertEqual(self.apply(r)["direction"], "observe")
        self.assertEqual(r["status"], "configure_rooms")

    def test_reference_quality_and_flat_room(self):
        r = row()
        # O cameră exclusă degradează doar camera ei, nu toată casa.
        self.assertEqual(self.apply(r, {"peer": {"directional_status": "excluded"}})["direction"], "increase")
        r = row()
        # Valoare constantă 24 h = normal la pardoseală; nu blochează.
        x = self.apply(r, {"living": {"directional_status": "warning"}})
        self.assertEqual(x["direction"], "increase")

    def test_unresolved_effect_candidate_vs_unsafe_intervention(self):
        r = row()
        x = self.apply(r, effect={"status": "multiple_or_unknown_circuits", "group_pending": True})
        self.assertEqual(x["direction"], "observe")
        self.assertEqual(x["review_candidate"]["direction"], "increase")
        for status in ("unfinished_adjustment", "unconfirmed_flow_change", "invalid_journal"):
            x = self.apply(row(), effect={"status": status})
            self.assertTrue(x["effect_guard"])
            self.assertNotIn("review_candidate", x)
        x = self.apply(row(), effect={"status": "observed_effect", "room_id": "living", "outcome": "worsened"})
        self.assertTrue(x["effect_guard"])
        self.assertNotIn("review_candidate", x)

    def test_hold_preserves_only_existing_curve_gate(self):
        r = row(direction="hold")
        self.assertEqual(self.apply(r)["direction"], "hold")
        self.assertEqual(r["curve_gate"], "eligible")
        r = row(direction="hold"); r["curve_gate"] = "balance_data_required"
        self.apply(r)
        self.assertEqual(r["curve_gate"], "balance_data_required")


if __name__ == "__main__":
    unittest.main()
