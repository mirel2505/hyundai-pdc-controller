import importlib.util
from pathlib import Path
import unittest

spec=importlib.util.spec_from_file_location("observations",Path(__file__).parents[1]/"custom_components/hyundai_controller/observations.py")
m=importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

def sample(t,**changes):
    return dict(dict(t=t,mode="Heat",key="house",meter_key="meter",regime="Manual",boiler_regime="Manual",outside=2.,room=20+t/3600*.2,flow=35.,back=30.,target=36.,hz=40.,water=1.5,thermal=5.,compressor=True,defrost=False,ahs=False,flame=False,ch_request=False,boiler_flow=40.,boiler_back=35.,boiler_target=45.,electric=t/3600,produced=4*t/3600,gas=0.,boiler_electric=0.),**changes)

class ObservationTests(unittest.TestCase):
    def test_partial_signals_keep_other_data(self):
        o=m.Observations()
        for i in range(75):
            o.observe(sample(i*60,water=None,thermal=None))
        r=o.report(sample(75*60),22)
        self.assertEqual(r["samples"],75)
        self.assertEqual(r["missing"]["water"],75)
        self.assertEqual(r["pdc"]["gap"],1)
        self.assertIsNone(r["pdc"]["flow"])
        self.assertAlmostEqual(r["pdc"]["electric"],74/60,places=3)
        self.assertEqual(r["pdc"]["cop"],4)
        self.assertGreaterEqual(r["house"]["cases"]["PDC"],3)
    def test_defrost_does_not_discard_heating(self):
        o=m.Observations()
        for i in range(61):
            d=20<=i<24
            o.observe(sample(i*60,defrost=d,flow=28 if d else 35))
        r=o.report(sample(61*60),22)
        self.assertEqual(r["minutes"]["defrost"],4)
        self.assertEqual(r["minutes"]["PDC"],57)
        self.assertEqual(r["defrost"]["count"],1)
        self.assertEqual(r["defrost"]["duration"],4)
        self.assertEqual(r["defrost"]["drop"],7)
        self.assertEqual(r["defrost"]["recovery"],0)
    def test_counter_reset_and_gap(self):
        o=m.Observations()
        for t,e in [(0,10),(60,11),(120,0),(600,5),(660,6)]:
            o.observe(sample(t,electric=e))
        r=o.report(sample(660),22)
        self.assertEqual(r["pdc"]["electric"],2)
        self.assertEqual(r["missing"]["electric_reset"],1)
        self.assertIsNone(r["pdc"]["cop"])
    def test_separate_sources_and_unknown_flame(self):
        o=m.Observations()
        for i in range(60):
            o.observe(sample(i*60,compressor=False,ahs=True,flame=True,ch_request=True,gas=i/60))
        r=o.report(sample(3600,compressor=False,ahs=True,flame=True,ch_request=True),22)
        self.assertEqual(r["minutes"]["AHS"],60)
        self.assertEqual(r["ariston"]["delta"],5)
        self.assertIsNone(r["pdc"]["gap"])
        self.assertEqual(m.source(sample(3600,compressor=False,ahs=True,flame=True,ch_request=False)),"transition")
        self.assertEqual(m.source(sample(3600,flame=None)),"transition")
    def test_persistence_and_duplicate_minutes(self):
        o=m.Observations()
        for i in range(20):o.observe(sample(i*60))
        o=m.Observations(o.snapshot())
        o.observe(sample(19*60+5))
        o.observe(sample(20*60))
        self.assertEqual(o.report(sample(20*60),22)["samples"],21)
    def test_room_comparison_requires_same_sensors_and_target(self):
        o=m.Observations()
        for i in range(90):o.observe(sample(i*60))
        self.assertEqual(o.report(sample(5400,key="other"),22)["house"]["cases"]["PDC"],0)
        self.assertEqual(o.report(sample(5400,target=50),22)["house"]["cases"]["PDC"],0)
    def test_no_false_defrost_recovery_when_next_cycle_starts(self):
        o=m.Observations()
        for i in range(10):
            d=i in (1,2,5,6)
            o.observe(sample(i*60,defrost=d,flow=35 if i==0 else 28))
        self.assertEqual(len(o.cycles),2)
        self.assertIsNone(o.cycles[0]["recovery"])

    def test_slow_room_reports_do_not_count_repeated_values(self):
        o=m.Observations()
        for i in range(180):
            o.observe(sample(i*60,room=20.,room_stamp=0))
        report=o.report(sample(180*60,room=20.,room_stamp=0),22)
        self.assertEqual(report["house"]["cases"]["PDC"],0)
        self.assertIsNone(report["house"]["eta"])

    def test_hourly_distinct_reports_can_be_compared(self):
        o=m.Observations()
        for i in range(360):
            # The first reading in each hour is followed by a new hourly report.
            stamp=((i+15)//60)*3600-900
            o.observe(sample(i*60,room=20+stamp/3600*.1,room_stamp=stamp))
        report=o.report(sample(360*60,room=20.3,room_stamp=20700),22)
        self.assertGreaterEqual(report["house"]["cases"]["PDC"],3)
