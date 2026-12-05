import importlib.util
import pathlib
import unittest

spec=importlib.util.spec_from_file_location("ahs",pathlib.Path(__file__).resolve().parents[1]/"custom_components"/"hyundai_controller"/"ahs.py")
m=importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

class TestAhs(unittest.IsolatedAsyncioTestCase):
    def fixture(self, initial=None, fail=None):
        state={m.MIN:-5,m.AHS:-5,m.HEAT:"off",m.MODE:"Heat",m.DEFROST:"off",m.OUT:3,m.MAX:21,m.WEATHER:"on",m.CURVE:1,m.MANUAL:35,m.BOILER:"on","ahs_signal":"off","compressor":"on","flame":"off","heat_request":"off"}
        state.update(initial or {})
        writes=[]
        reports=[]
        async def write(k,v):
            writes.append((k,v))
            if fail and fail(k,v): raise RuntimeError("simulated failure")
            state[k]=v
        async def sleep(_): pass
        t=m.Transition(state.get,write,lambda a,b:reports.append((a,b)),sleep)
        return t,state,writes,reports
    async def test_all_modes_enable_heating_and_keep_curve(self):
        for mode,target in [("weather",-5),("gas",10),("pdc",-15)]:
            t,s,w,r=self.fixture()
            await t.run(mode,-5)
            self.assertEqual((s[m.MIN],s[m.AHS],s[m.HEAT]),(target,target,"on"))
            self.assertEqual((s[m.CURVE],s[m.MANUAL]),(1,35))
            self.assertIn(r[-1][0],("configured","confirmed"))
            if mode=="gas": self.assertLess(w.index((m.AHS,10)),w.index((m.MIN,10)))
            if mode=="pdc": self.assertLess(w.index((m.MIN,-15)),w.index((m.AHS,-15)))
    async def test_repair_existing_mismatch(self):
        t,s,w,r=self.fixture({m.MIN:10,m.AHS:-5})
        await t.run("weather",-5)
        self.assertEqual((s[m.MIN],s[m.AHS],s[m.HEAT]),(-5,-5,"on"))
    async def test_no_write_when_defrosting(self):
        t,s,w,r=self.fixture({m.DEFROST:"on"})
        await t.run("gas",-5)
        self.assertEqual(w,[])
        self.assertEqual(r[-1][0],"error")
    async def test_rollback_after_second_register_fails(self):
        t,s,w,r=self.fixture({m.HEAT:"on"},lambda k,v:k==m.MIN and v==10)
        await t.run("gas",-5)
        self.assertEqual((s[m.MIN],s[m.AHS],s[m.HEAT],s[m.BOILER]),(-5,-5,"on","on"))
        self.assertEqual(r[-1][0],"error")
    async def test_incoherent_rollback_not_invented(self):
        t,s,w,r=self.fixture({m.MIN:10,m.AHS:-5},lambda k,v:k==m.MIN and v==-15)
        await t.run("pdc",-5)
        self.assertNotIn((m.HEAT,"on"),w)
        self.assertEqual(r[-1][0],"error")
