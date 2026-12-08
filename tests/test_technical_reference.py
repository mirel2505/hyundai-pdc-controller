import importlib.util
from pathlib import Path
import unittest
spec=importlib.util.spec_from_file_location("technical_reference",Path(__file__).parents[1]/"custom_components/hyundai_controller/technical_reference.py")
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

class ReferenceTests(unittest.TestCase):
    def test_interpolation_no_extrapolation(self):
        points={(0,35):(4,2),(0,45):(3,2),(10,35):(6,2),(10,45):(5,2)}
        self.assertEqual(m.interpolate(points,5,40),(4.5,2))
        self.assertIsNone(m.interpolate(points,-1,40))
        self.assertIsNone(m.interpolate(points,5,50))
        del points[(10,45)]
        self.assertIsNone(m.interpolate(points,5,40))
    def test_model_and_water_equivalent(self):
        s=dict(mode="Heat",compressor=True,defrost=False,ahs=False,flow=35,back=30,water=1.55,outside=7)
        r=m.diagnostic(s,6,"R32","Air to water heat pump")
        self.assertFalse(r["model_confirmed"])
        self.assertEqual(r["rated_heat_kw"],6.35)
        self.assertAlmostEqual(r["water_equivalent_kw"],9.01,places=2)
        self.assertTrue(r["flow_outside_reference"])
        self.assertIsNone(m.diagnostic(s,8,"R32","Air to water heat pump"))
        self.assertNotIn("water_equivalent_kw",m.diagnostic(dict(s,defrost=True),6,"R32","Air to water heat pump"))
        self.assertNotIn("rated_heat_kw",m.diagnostic(dict(s,outside=-7),6,"R32","Air to water heat pump"))
