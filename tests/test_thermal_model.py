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
        s=dict(t=26*3600,phase="AHS",flow=35,target=35)
        rooms={str(j):dict(name=str(j),temp=21,target=22,stamp=26*3600,circuits={}) for j in range(2)}
        self.assertNotEqual(model.report(s,rooms)["status"],"raise_flow")

    def test_thermal_and_electrical_samples(self):
        model=m.ThermalModel()
        for i in range(61):
            s=dict(t=i*60,phase="PDC",thermal=6.,electric_kw=2.)
            rooms={"a":dict(name="A",temp=21,target=22,stamp=i*60)}
            model.observe(s,rooms,{"curve":1})
        r=model.report(s,rooms)
        self.assertAlmostEqual(r["reported_pdc_heat_kwh"],6.1,places=2)
        self.assertAlmostEqual(r["reported_pdc_electric_kwh"],2.033,places=3)

    def test_settings_debounce_and_unavailable(self):
        model=m.ThermalModel()
        room={"a":dict(name="A",temp=21,target=22,stamp=0)}
        model.observe(dict(t=0),room,{"curve":1,"ahs_min":"-5"})
        model.observe(dict(t=60),room,{"curve":1,"ahs_min":None})
        self.assertEqual(len(model.changes),0)
        model.observe(dict(t=120),room,{"curve":2,"ahs_min":"-5"})
        model.observe(dict(t=180),room,{"curve":1,"ahs_min":"-5"})
        self.assertEqual(len(model.changes),0)
        for t in (240,300,360):
            model.observe(dict(t=t),room,{"curve":2,"ahs_min":"-5"})
        self.assertEqual(len(model.changes),1)
        self.assertTrue(model.changes[0]["confirmed"])
        model.observe(dict(t=420),room,{"_ready":False,"curve":None})
        self.assertEqual(len(model.changes),1)
        self.assertEqual(model.report(dict(t=420),room)["status"],"settings_pending")

    def test_fast_and_offset_hourly_sensor_phase_rates(self):
        for interval in (60,3600):
            model=m.ThermalModel()
            for i in range(7*60+1):
                t=i*60
                stamp=((t-1200)//interval)*interval+1200
                temp=20+stamp/3600*.1
                room={"a":dict(name="A",temp=temp,target=22,stamp=stamp)}
                s=dict(t=t,phase="PDC",flow=35,target=35)
                model.observe(s,room,{"curve":1})
            r=model.report(s,room)["rooms"][0]
            self.assertGreaterEqual(r["phase_cases"]["PDC"],3)
            self.assertAlmostEqual(r["phase_rates"]["PDC"],.1,places=2)

    def test_migration_preserves_old_events(self):
        model=m.ThermalModel({"key":"old","settings":{"curve":1},"since":0,
                              "changes":[{"t":60,"before":"x","after":"old"}]})
        model.observe(dict(t=120),{},{"curve":1})
        self.assertEqual(len(model.changes),0)
        self.assertEqual(len(model.legacy_changes),1)
        self.assertEqual(model.since,120)

    def test_no_raise_with_current_gap(self):
        model,_=self.simulate()
        s=dict(t=26*3600,phase="PDC",flow=30,target=35)
        rooms={str(j):dict(name=str(j),temp=21,target=22,stamp=26*3600,circuits={}) for j in range(2)}
        self.assertNotEqual(model.report(s,rooms)["status"],"raise_flow")

    def test_decision_evidence_and_current_report(self):
        _,r=self.simulate()
        self.assertEqual(r["status"],"raise_flow")
        self.assertGreaterEqual(r["consecutive_hours"],24)
        self.assertTrue(r["checks"]["coverage_24h"])
        self.assertTrue(r["checks"]["relative_balance_24h"])
        self.assertTrue(r["checks"]["target_following"])
        self.assertTrue(r["checks"]["settled"])
        self.assertEqual(r["current"]["flow"],35)
        self.assertEqual(r["reported_at"],26*3600)
