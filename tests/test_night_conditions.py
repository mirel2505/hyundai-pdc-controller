import unittest
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from tools.night_balance import review_nights, night_date, SLOT
from tools.night_operation import PREFIX

TZ = ZoneInfo("Europe/Bucharest")
ROOMS = [{"id": "living", "target_c": 22}, {"id": "other", "target_c": 22}]


def fixture():
    first = datetime(2026, 12, 1, 8, tzinfo=TZ)
    start, end = int(first.timestamp()), int((first + timedelta(days=3)).timestamp())
    series = {i: {} for i in ("living", "other", "__outdoor__", PREFIX + "hp", PREFIX + "gas")}
    for stamp in range(start, end, SLOT):
        key = str(stamp)
        n = night_date(datetime.fromtimestamp(stamp, TZ), 18, 8)
        series["living"][key] = 20 if n else 24
        series["other"][key] = 22
        series["__outdoor__"][key] = 2
        series[PREFIX + "hp"][key] = 1
        series[PREFIX + "gas"][key] = 0
    return series, start, end


def review(series, start, end):
    return review_nights(ROOMS, series, start, end, tz=TZ, source_id="hp", other_source_ids=("gas",))


class ConditionsTest(unittest.TestCase):
    def test_solar_day_does_not_override_night(self):
        series, start, end = fixture()
        row = review(series, start, end)["rooms"]["living"]
        self.assertEqual((row["direction"], row["day_minus_night_c"], row["comparable_nights"]), ("increase", 4, 3))
        self.assertFalse(row["day_supports_night"])

    def test_missing_operation_still_reports_comfort(self):
        series, start, end = fixture()
        series[PREFIX + "hp"] = {}
        row = review(series, start, end)["rooms"]["living"]
        self.assertEqual((row["status"], row["direction"], row["valid_nights"], row["comfort_nights"]), ("insufficient_data", "observe", 0, 3))
        self.assertEqual(row["night_mean_c"], 20)

    def test_other_operation_disqualifies_night(self):
        series, start, end = fixture()
        for k in series[PREFIX + "gas"]:
            local = datetime.fromtimestamp(int(k), TZ)
            if local.hour == 0 and local.minute == 0:
                series[PREFIX + "gas"][k] = 1
        result = review(series, start, end)
        self.assertEqual(result["status"], "insufficient_data")
        self.assertTrue(all(n["status"] == "other_operation" for n in result["nights"]))

    def test_same_duty_different_program_not_comparable(self):
        series, start, end = fixture()
        for k in series[PREFIX + "hp"]:
            local = datetime.fromtimestamp(int(k), TZ)
            n = night_date(local, 18, 8)
            if n:
                early = local.hour >= 18 or local.hour == 0
                series[PREFIX + "hp"][k] = int(early if n.day == 1 else not early if n.day == 2 else False)
        result = review(series, start, end)
        self.assertEqual(result["rooms"]["living"]["comparable_nights"], 0)


if __name__ == "__main__":
    unittest.main()
