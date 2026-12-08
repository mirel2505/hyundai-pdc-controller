import importlib.util
from pathlib import Path
from datetime import datetime,timezone
from types import SimpleNamespace
import unittest
spec=importlib.util.spec_from_file_location("thermal_archive",Path(__file__).parents[1]/"custom_components/hyundai_controller/thermal_archive.py")
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

def st(t,v,unit=None,eid="sensor.a"):
    return SimpleNamespace(last_updated=datetime.fromtimestamp(t,timezone.utc),state=str(v),
                           entity_id=eid,attributes={"unit_of_measurement":unit})

class ArchiveTests(unittest.TestCase):
    def test_interpolation_no_fake_reports_or_unavailable(self):
        s=m.Series([st(0,20,"°C"),st(3600,21,"°C"),st(7200,22,"°C")],"room",start=0)
        self.assertIsNone(s.interpolated(1800))
        self.assertEqual(s.interpolated(5400),21.5)
        self.assertIsNone(s.interpolated(9000))
        s=m.Series([st(3600,21,"°C"),st(4000,"unavailable","°C"),st(7200,22,"°C")],"room")
        self.assertIsNone(s.interpolated(5000))
    def test_thermal_fit_known_coefficients(self):
        rows=[]
        for i in range(32):
            q=[0,3,6,8][i%4];loss=[15,21,24,18,26][i%5]
            rows.append(dict(t=i*10800,q=q,loss=loss,rate=.05*q-.012*loss+.04,
                             pdc=36 if q else 0,idle=36 if not q else 0,night=True))
        r=m.fit(rows)
        self.assertEqual(r["status"],"estimated")
        self.assertAlmostEqual(r["effective_capacity_kwh_k"],20,places=2)
        self.assertAlmostEqual(r["effective_loss_kw_k"],.24,places=3)
        self.assertAlmostEqual(r["time_constant_h"],83.3,places=1)
    def test_no_fit_with_constant_input(self):
        rows=[dict(t=i*10800,q=6,loss=20,rate=.1,pdc=36,idle=0,night=True) for i in range(30)]
        self.assertNotEqual(m.fit(rows)["status"],"estimated")
    def test_failed_validation(self):
        rows=[]
        for i in range(32):
            q=[0,3,6,8][i%4];loss=[15,21,24,18,26][i%5]
            rows.append(dict(t=i*10800,q=q,loss=loss,rate=.05*q-.012*loss+.04+(1 if i>=22 else 0),pdc=36 if q else 0,idle=36 if not q else 0,night=True))
        self.assertEqual(m.fit(rows)["status"],"validation_failed")
    def test_import_idempotence_and_persistence(self):
        a=m.ThermalArchive()
        plan={"room:a":("sensor.a","room")}
        start,end=a.prepare(plan,1000000,"°C")
        key=a.key
        data=dict(windows=[dict(t=start,rooms={},q=1,loss=1,rate=0,night=False)],rows=10,rejected={})
        a.accept(key,start,end,data,1000000)
        a.accept(key,start,end,data,1000000)
        self.assertEqual(len(a.windows),1)
        b=m.ThermalArchive(a.snapshot())
        self.assertEqual(b.cursor,end)
        self.assertEqual(b.report()["imported_rows"],10)
    def test_extraction_rejects_missing_telemetry(self):
        plan={"room:a":("sensor.a","room"),"outside":("sensor.out","temperature")}
        raw={"sensor.a":[st(t,21,"°C") for t in range(0,25000,1800)],"sensor.out":[st(t,0,"°C") for t in range(0,25000,1800)]}
        r=m.extract_windows(raw,plan,7200,18000)
        self.assertEqual(r["windows"],[])
        self.assertEqual(r["rejected"].get("telemetry"),1)
    def test_extraction_valid_night_window(self):
        plan={"room:a":("sensor.a","room"),"outside":("sensor.out","temperature"),"thermal":("sensor.q","power"),"heartbeat":("sensor.water","raw")}
        raw={"sensor.a":[st(t,20+t/36000,"°C") for t in range(0,25000,1800)],
             "sensor.out":[st(t,0,"°C") for t in range(0,25000,1800)],
             "sensor.q":[st(t,6,"kW") for t in range(0,25000,120)],
             "sensor.water":[st(t,1.5) for t in range(0,25000,120)]}
        for k,v in {"mode":"Heat","compressor":"on","defrost":"off","ahs":"off","sun":"below_horizon"}.items():
            plan[k]=("binary_sensor."+k,"raw")
            raw["binary_sensor."+k]=[st(1,v)]
        r=m.extract_windows(raw,plan,7200,18000)
        self.assertEqual(len(r["windows"]),1)
        self.assertAlmostEqual(r["windows"][0]["rate"],.1)
        self.assertEqual(r["windows"][0]["q"],6)

    def test_live_windows_and_deduplication(self):
        readings={"a":[dict(stamp=t,temp=20+t/36000,key="same") for t in (0,3600,7200,10800)]}
        hours=[dict(t=i*3600,key="same",mixed=False,rooms={"a":{}},
                    physical=dict(n=60,bad=0,q=360.,loss=1200.,pdc=60,idle=0)) for i in range(3)]
        model=SimpleNamespace(hours=hours,readings=readings)
        live=m.live_windows(model,["a"],10800)
        self.assertEqual(len(live),1)
        self.assertAlmostEqual(live[0]["rate"],.1)
        a=m.ThermalArchive()
        a.key="k";a.windows=[dict(live[0],source="recorder",key="k")]
        r=a.report(live)
        self.assertEqual(r["fit"]["windows"],1)
        hours[1]["physical"]["bad"]=1
        self.assertEqual(m.live_windows(model,["a"],10800),[])
