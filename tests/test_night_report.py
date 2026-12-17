import unittest
from tools.night_report import hours, remember, attach_previous

SETTINGS = {"start": 18, "end": 8, "timezone": "Europe/Bucharest"}


def report(status="final", end=100, epoch="e", anchor=1):
    return {"end": end, "epoch": epoch, "diagnostics": {"z": {
        "night_cycle": {"status": status, "anchor_at": anchor},
        "night_settings": SETTINGS, "night_review": {"status": "observed"},
        "rooms": {"living": {"direction": "increase", "night_evidence": {"comparable_nights": 3}}}}}}


class ReportTest(unittest.TestCase):
    def test_hours(self):
        self.assertEqual(hours(), {"start": 18, "end": 8})
        self.assertEqual(hours({"start": 22, "end": 6}), {"start": 22, "end": 6})
        for bad in ({"start": 8, "end": 8}, {"start": True, "end": 8}, {"start": 24, "end": 8}, {"start": 18}, []):
            with self.assertRaises(ValueError):
                hours(bad)

    def test_snapshot_survives_expiry_without_action(self):
        saved = remember({}, report(), {"z"})
        current = {"z": {"night_cycle": {"status": "expired", "anchor_at": 1}, "night_settings": SETTINGS, "rooms": {"living": {"direction": "observe"}}}}
        attach_previous(current, saved, "e", 200)
        self.assertTrue(current["z"]["night_previous"]["final"])
        self.assertTrue(current["z"]["night_previous"]["historical_only"])
        self.assertEqual(current["z"]["rooms"]["living"]["direction"], "observe")
        self.assertEqual(current["z"]["night_previous"]["rooms"]["living"]["direction"], "increase")

    def test_retained_candidate_requires_current_safety(self):
        saved = remember({}, report(), {"z"})
        current = {"z": {"night_cycle": {"status": "expired", "anchor_at": 1}, "night_settings": SETTINGS, "retained_advice_blocked": False, "rooms": {"living": {"direction": "observe"}}}}
        attach_previous(current, saved, "e", 200)
        self.assertEqual(current["z"]["rooms"]["living"]["review_candidate"]["direction"], "increase")
        self.assertEqual(current["z"]["status"], "review_conditions")

    def test_partial_and_new_cycle_or_settings(self):
        saved = remember({}, report("active"), {"z"})
        self.assertFalse(saved["z"]["final"])
        for epoch, anchor, settings in (("new", 1, SETTINGS), ("e", 2, SETTINGS), ("e", 1, {**SETTINGS, "start": 20})):
            current = {"z": {"night_cycle": {"status": "expired", "anchor_at": anchor}, "night_settings": settings}}
            attach_previous(current, saved, epoch, 200)
            self.assertNotIn("night_previous", current["z"])
        self.assertEqual(remember(saved, {"diagnostics": {}}, set()), {})

    def test_no_overwrite_by_old_report(self):
        saved = remember({}, report(end=100), {"z"})
        self.assertEqual(remember(saved, report("active", end=99), {"z"}), saved)


if __name__ == "__main__":
    unittest.main()
