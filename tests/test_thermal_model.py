import importlib.util
from pathlib import Path
import unittest
spec=importlib.util.spec_from_file_location("thermal_model",Path(__file__).parents[1]/"custom_components/hyundai_controller/thermal_model.py")
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

class ThermalTests(unittest.TestCase):
    def simulate(self,temps=(21,21),gap=0,hours=26,stale=False,change=False):
        model=m.ThermalModel()
        for i in range(hours*60+1):
            t=i*60
            s=dict(t=t,phase="PDC",outside=0,flow=35,target=35+gap,back=30,water=1.5,hz=70,thermal=7.)
            rooms={str(j):dict(name=str(j),temp=v,target=22,stamp=0 if stale else t//3600*3600,circuits={str(j+1):.9}) for j,v in enumerate(temps)}
            model.observe(s,rooms,{"curve":2 if change and i>=hours*60-60 else 1})
        return model,model.report(s,rooms)
    def test_wait_for_24_hours(self):
        _,r=self.simulate(hours=12)
        self.assertNotEqual(r["status"],"raise_flow")
    def test_balanced_cold_and_capacity(self):
        _,r=self.simulate()
        self.assertEqual(r["status"],"raise_flow")
        _,r=self.simulate(gap=4)
        self.assertEqual(r["status"],"capacity")
    def test_warm_and_comfort(self):
        self.assertEqual(self.simulate(temps=(23,23))[1]["status"],"lower_flow")
        self.assertEqual(self.simulate(temps=(22,22.1))[1]["status"],"comfort")
    def test_unbalanced_prioritizes_rooms(self):
        _,r=self.simulate(temps=(20.5,22.5),hours=8)
        self.assertEqual(r["status"],"balance")
        self.assertEqual(len(r["circuits"]),2)
    def test_stale_and_reset(self):
        self.assertNotEqual(self.simulate(stale=True)[1]["status"],"raise_flow")
        self.assertNotEqual(self.simulate(change=True)[1]["status"],"raise_flow")
    def test_persistence(self):
        model,r=self.simulate(hours=4)
        other=m.ThermalModel(model.snapshot())
        self.assertEqual(other.key,model.key)
        self.assertEqual(len(other.hours),len(model.hours))
    def test_circuit_validation(self):
        self.assertEqual(m.parse_circuits("1:0.9,2:0.8"),{"1":.9,"2":.8})
        for bad in ("1:0.9,01:1","1:-1","1:nan","abc"):
            with self.assertRaises(ValueError):m.parse_circuits(bad)

    def test_no_flow_recommendation_when_source_changes(self):
        model,_=self.simulate()
        s=dict(t=26*3600,phase="AHS")
        rooms={str(j):dict(name=str(j),temp=21,target=22,stamp=26*3600,circuits={}) for j in range(2)}
        self.assertNotEqual(model.report(s,rooms)["status"],"raise_flow")

    def test_thermal_and_electrical_samples(self):
        model=m.ThermalModel()
        for i in range(61):
            s=dict(t=i*60,phase="PDC",thermal=6.,electric_kw=2.)
            rooms={"a":dict(name="A",temp=21,target=22,stamp=i*60)}
            model.observe(s,rooms,{"curve":1})
        r=model.report(s,rooms)
        self.assertEqual(r["reported_pdc_heat_kwh"],6)
        self.assertEqual(r["reported_pdc_electric_kwh"],2)
