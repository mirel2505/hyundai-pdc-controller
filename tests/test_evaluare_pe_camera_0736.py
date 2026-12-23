"""0.7.36: night evidence is judged per room, not on the common
intersection of all rooms (Mirel, 23 Dec 2026).

Cause of the four-night block on the real 19-23 Dec 2026 cycle: the old
review built a night sample only from slots where EVERY room had a
value at the same slot and demanded 90% of those common slots, so one
rarely-reporting battery sensor cancelled the night for the whole
house (common coverage 100% / 46% / 18% / 0%, verdict stuck at
"1 valid night, 0 comparable" while each room held hundreds of usable
samples). Now a room uses its own samples, a partial night counts
proportionally through confidence, and only the data-poor room stays
unclear.
"""
import unittest
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from tools.night_balance import review_nights, night_date, SLOT
from tools.night_operation import PREFIX

TZ = ZoneInfo("Europe/Bucharest")
ROOMS = [{"id": "cold", "target_c": 22, "area_m2": 20},
         {"id": "warm", "target_c": 22, "area_m2": 20},
         {"id": "mid", "target_c": 22, "area_m2": 20}]


def fixture(days=3):
    first = datetime(2026, 12, 1, 8, tzinfo=TZ)
    start = int(first.timestamp())
    end = int((first + timedelta(days=days)).timestamp())
    series = {i: {} for i in ("cold", "warm", "mid", "__outdoor__", PREFIX + "hp")}
    for stamp in range(start, end, SLOT):
        k = str(stamp)
        night = night_date(datetime.fromtimestamp(stamp, TZ), 18, 8) is not None
        series["cold"][k] = 20 if night else 24
        series["warm"][k] = 24 if night else 24
        series["mid"][k] = 22
        series["__outdoor__"][k] = 2
        series[PREFIX + "hp"][k] = 1
    return series, start, end


def review(series, start, end):
    return review_nights(ROOMS, series, start, end, tz=TZ, source_id="hp")


class PerRoomEvidenceTest(unittest.TestCase):
    def test_sparse_room_does_not_cancel_the_house(self):
        series, start, end = fixture()
        # "mid" reports only a handful of slots on nights 2 and 3:
        # common coverage collapses, the old rule voided every night.
        for k in list(series["mid"]):
            local = datetime.fromtimestamp(int(k), TZ)
            n = night_date(local, 18, 8)
            if n is not None and n.day > 1 and int(k) % (SLOT * 40):
                del series["mid"][k]
        result = review(series, start, end)
        self.assertEqual(result["status"], "observed")
        self.assertEqual(result["rooms"]["cold"]["direction"], "increase")
        self.assertEqual(result["rooms"]["warm"]["direction"], "decrease")
        # Only the sparse room stays unclear, and only for itself.
        self.assertEqual(result["rooms"]["mid"]["status"], "insufficient_data")
        self.assertEqual(result["rooms"]["mid"]["direction"], "observe")

    def test_partial_night_counts_with_lower_confidence(self):
        full, start, end = fixture()
        full_conf = review(full, start, end)["rooms"]["cold"]["confidence"]
        series, start, end = fixture()
        # Cold room present only for the first half of the last night.
        for k in list(series["cold"]):
            local = datetime.fromtimestamp(int(k), TZ)
            n = night_date(local, 18, 8)
            if n is not None and n.day == 3 and 1 <= local.hour < 8:
                del series["cold"][k]
        row = review(series, start, end)["rooms"]["cold"]
        self.assertEqual(row["direction"], "increase")
        self.assertEqual(row["comparable_nights"], 3)
        self.assertIn(0.5, row["night_coverages"])
        self.assertLess(row["confidence"], full_conf)

    def test_one_full_night_is_not_a_verdict(self):
        series, start, end = fixture()
        # Keep only the first night for every room.
        for room in ("cold", "warm", "mid"):
            for k in list(series[room]):
                local = datetime.fromtimestamp(int(k), TZ)
                n = night_date(local, 18, 8)
                if n is not None and n.day > 1:
                    del series[room][k]
        result = review(series, start, end)
        self.assertEqual(result["status"], "insufficient_data")
        self.assertTrue(all(r["direction"] == "observe"
                            for r in result["rooms"].values()))

    def test_missing_mode_still_blocks_only_via_evidence(self):
        series, start, end = fixture()
        series[PREFIX + "hp"] = {}
        result = review(series, start, end)
        self.assertEqual(result["status"], "insufficient_data")
        self.assertEqual(result["reason"], "operating_evidence_missing")
        self.assertTrue(all(r["valid_nights"] == 0
                            for r in result["rooms"].values()))
        self.assertTrue(all(r["comfort_nights"] == 3
                            for r in result["rooms"].values()))


if __name__ == "__main__":
    unittest.main()
