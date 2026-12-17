import unittest
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from tools.night_balance import review_nights, night_date, SLOT

TZ = ZoneInfo("Europe/Bucharest")
ROOMS = [{"id": "living", "target_c": 22, "area_m2": 20},
         {"id": "other", "target_c": 22, "area_m2": 20}]


def fixture(first=datetime(2026, 12, 1, 8, tzinfo=TZ), days=3):
    start = int(first.timestamp())
    end = int((first + timedelta(days=days)).timestamp())
    series = {i: {} for i in ("living", "other", "__outdoor__", "__review_mode__:hp")}
    for stamp in range(start, end, SLOT):
        k = str(stamp)
        night = night_date(datetime.fromtimestamp(stamp, TZ), 18, 8) is not None
        series["living"][k] = 20 if night else 27
        series["other"][k] = 22
        series["__outdoor__"][k] = 2
        series["__review_mode__:hp"][k] = 1
    return series, start, end


class NightBalanceTest(unittest.TestCase):
    def review(self, series, start, end, **kwargs):
        return review_nights(ROOMS, series, start, end, tz=TZ, source_id="hp", **kwargs)

    def test_solar_gain_does_not_reverse_night_advice(self):
        series, start, end = fixture()
        row = self.review(series, start, end)["rooms"]["living"]
        self.assertEqual(row["direction"], "increase")
        self.assertEqual(row["comparable_nights"], 3)
        self.assertEqual(row["day_minus_night_c"], 7)
        self.assertGreater(sum(series["living"].values()) / len(series["living"]), 22)

    def test_missing_latest_sample_does_not_cancel_night_verdict(self):
        # Specificația Mirel: ultimul eșantion lipsă nu anulează verdictul
        # nopților complete; se raportează doar prospețimea.
        series, start, end = fixture()
        del series["living"][str(end - SLOT)]
        result = self.review(series, start, end)
        row = result["rooms"]["living"]
        self.assertEqual((row["status"], row["direction"]), ("observed", "increase"))
        self.assertTrue(result.get("current_data_stale") or row.get("current_data_stale"))

    def test_missing_night_data_cannot_fall_back_to_day(self):
        series, start, end = fixture()
        series["living"] = {k: v for k, v in series["living"].items() if v == 27}
        self.assertEqual(self.review(series, start, end)["rooms"]["living"]["status"], "insufficient_data")

    def test_weather_and_program_must_match(self):
        series, start, end = fixture()
        for k in series["__outdoor__"]:
            local = datetime.fromtimestamp(int(k), TZ)
            n = night_date(local, 18, 8)
            if n is not None:
                series["__outdoor__"][k] = n.day * -4
        self.assertEqual(self.review(series, start, end)["rooms"]["living"]["comparable_nights"], 0)
        series, start, end = fixture()
        for k in series["__review_mode__:hp"]:
            series["__review_mode__:hp"][k] = -1
        self.assertEqual(self.review(series, start, end)["status"], "insufficient_data")

    def test_dst_nights_count_actual_slots(self):
        for month, day in ((3, 27), (10, 23)):
            series, start, end = fixture(datetime(2026, month, day, 8, tzinfo=TZ))
            result = self.review(series, start, end)
            self.assertEqual(len(result["nights"]), 3)
            self.assertTrue(all(n["coverage"] == 1 for n in result["nights"]))

    def test_configurable_interval_and_invalid_equal_hours(self):
        series, start, end = fixture()
        self.assertEqual(self.review(series, start, end, start_hour=0, end_hour=6)["rooms"]["living"]["comparable_nights"], 3)
        with self.assertRaises(ValueError):
            self.review(series, start, end, start_hour=8, end_hour=8)


if __name__ == "__main__":
    unittest.main()
