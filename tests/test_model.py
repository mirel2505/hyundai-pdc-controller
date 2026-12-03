"""Synthetic inputs only. Run with python -m unittest discover -s tests."""
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location("model", Path(__file__).parents[1] /
    "custom_components/hyundai_controller/model.py")
model = importlib.util.module_from_spec(spec)
spec.loader.exec_module(model)


def reading(t, **changes):
    return dict(dict(t=t, valid=True, key="synthetic", curve="Manual", mode="Heat",
        outside=3, flow=32, back=28, target=34, hz=48, water=1.1, compressor=True,
        defrost=False, ahs=False, energy=t/3600, room=19+(t%3660)/36000), **changes)


class LocalLearningTests(unittest.TestCase):
    def setUp(self):
        self.m = model.LocalModel({})

    def test_actual_comfort_recovery(self):
        for i in range(11):
            self.m.observe(reading(i*60, room=20+i/10), comfort=21)
        run,=self.m.comfort_runs
        self.assertEqual(run["minutes"],10)
        self.assertEqual(run["comfort"],21)

    def test_defrost(self):
        for t,flow,flag in [(0,33,False),(10,32,True),(70,27,True),(130,28,False),(190,32,False)]:
            self.m.observe(reading(t,flow=flow,defrost=flag),False)
        cycle,=self.m.cycles
        self.assertEqual((cycle["duration"],cycle["drop"],cycle["recover"]),(2,6,1))

    def test_interruption(self):
        for t,flag in [(0,False),(10,True),(400,False)]:
            self.m.observe(reading(t,defrost=flag))
        self.assertFalse(self.m.cycles)

    def test_change_in_room_sources(self):
        for minute in range(90):
            self.m.observe(reading(minute*60,key=str(minute>=45)))
        self.assertFalse(self.m.hours)

    def test_comparisons_and_validation(self):
        for minute in range(61*5):
            self.m.observe(reading(minute*60))
        self.assertEqual(len(self.m.hours),5)
        self.assertAlmostEqual(self.m.hours[-1]["power"],1)
        self.assertIsNotNone(self.m.hours[-1]["error"])
        s=reading(61*5*60)
        result=self.m.insights(s,19.5)
        self.assertIn("aproximativ",result["room"])
        self.assertIn("Manual",result["curves"])
        self.assertIn("insuficient",self.m.insights(dict(s,key="different"),19.5)["gap"])
        self.assertEqual(model.LocalModel(self.m.snapshot()).hours,self.m.hours)

    def test_reset_and_stale(self):
        for i in range(61):
            self.m.observe(reading(i*60,energy=1 if i<40 else 0))
        self.assertIsNone(self.m.hours[0]["power"])
        self.assertEqual(list(self.m.insights(reading(4000,valid=False),21)),["quality"])
        self.m.observe(reading(32*86400))
        self.assertFalse(self.m.hours)
