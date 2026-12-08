import importlib.util
from pathlib import Path
from datetime import datetime, timezone
from types import SimpleNamespace
import unittest

spec=importlib.util.spec_from_file_location("freshness",Path(__file__).parents[1]/"custom_components/hyundai_controller/freshness.py")
m=importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

class FreshnessTests(unittest.TestCase):
    def state(self,age,value="22"):
        return SimpleNamespace(state=value,last_reported=datetime.fromtimestamp(10000-age,timezone.utc))
    def test_hourly_temperatures(self):
        for age in (0,3600,5400):
            self.assertTrue(m.usable_state(self.state(age),10000,m.ROOM_MAX))
        self.assertFalse(m.usable_state(self.state(5401),10000,m.THERMAL_MAX))
    def test_dynamic_and_unavailable(self):
        self.assertFalse(m.usable_state(self.state(121),10000,m.DYNAMIC_MAX))
        self.assertFalse(m.usable_state(self.state(1,"unavailable"),10000,m.ROOM_MAX))
        self.assertFalse(m.usable_state(self.state(1,"unknown"),10000,None))
    def test_stable_config_and_old_ha(self):
        self.assertTrue(m.usable_state(self.state(9999),10000,None))
        s=SimpleNamespace(state="35",last_updated=datetime.fromtimestamp(9000,timezone.utc))
        self.assertEqual(m.age_seconds(s,10000),1000)
        self.assertFalse(m.usable_state(None,10000,5400))
