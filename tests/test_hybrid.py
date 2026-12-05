import importlib.util
import pathlib
import unittest

path = pathlib.Path(__file__).resolve().parents[1] / "custom_components" / "hyundai_controller" / "hybrid.py"
spec = importlib.util.spec_from_file_location("hybrid", path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
HybridModel = module.HybridModel


def sample(t, source="AHS", **kwargs):
    return dict(t=t, source=source, key="test", regime="Manual", flow=40, back=34,
                target=45, outside=2, room=21 + t / 3600 * .2, active=True) | kwargs


class HybridTests(unittest.TestCase):
    def test_complete_source_hour(self):
        m = HybridModel()
        for minute in range(61):
            m.observe(sample(minute * 60))
        self.assertEqual(len(m.hours), 1)
        self.assertEqual(m.hours[0]["source"], "AHS")
        self.assertAlmostEqual(m.hours[0]["room_rate"], .2)
        self.assertEqual(m.hours[0]["delta"], 6)
        self.assertEqual(m.insights(sample(3600))["AHS"][0]["hours"], 1)

    def test_change_source_breaks_window(self):
        m = HybridModel()
        for minute in range(61):
            m.observe(sample(minute * 60, source="AHS" if minute < 30 else "PDC"))
        self.assertEqual(m.hours, [])

    def test_gap_breaks_window(self):
        m = HybridModel()
        for minute in list(range(30)) + list(range(35, 65)):
            m.observe(sample(minute * 60))
        self.assertEqual(m.hours, [])

    def test_unknown_data_not_observed(self):
        m = HybridModel()
        for minute in range(61):
            m.observe(sample(minute * 60, back=None))
        self.assertEqual(m.hours, [])

    def test_persistence(self):
        m = HybridModel()
        for minute in range(61):
            m.observe(sample(minute * 60))
        self.assertEqual(HybridModel(m.snapshot()).hours, m.hours)


if __name__ == "__main__":
    unittest.main()
