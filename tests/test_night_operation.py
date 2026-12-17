import unittest
from tools.night_operation import mode_samples, mode_at, PREFIX, LEGACY_PREFIX

NOW = 1000
TOPOLOGY = {"sources": [{"id": "hp", "source_type": "heat_pump", "hub_source": {"profile": "midea", "prefix": "unit"}},
                        {"id": "gas", "source_type": "gas"}]}
NATIVE = {"hp": {"entity_id": "sensor.unit_operating_mode", "state": "Heating", "timestamp": NOW}}


def row(owner, role, value, stamp=NOW):
    return {"group": "sources", "owner_id": owner, "role": role, "status": "reported", "value": value, "timestamp": stamp}


class OperationTest(unittest.TestCase):
    def test_native_heating_and_inactive_gas(self):
        telemetry = [row("hp", "compressor", True), row("hp", "defrost", False), row("gas", "burner", False)]
        self.assertEqual(mode_samples(TOPOLOGY, {}, telemetry, NATIVE, NOW), {PREFIX + "hp": 1, PREFIX + "gas": 0})

    def test_stale_or_ambiguous_never_infers_heating(self):
        telemetry = [row("hp", "compressor", True), row("hp", "defrost", False), row("gas", "burner", False, 0)]
        native = {"hp": {**NATIVE["hp"], "timestamp": 0}}
        self.assertEqual(mode_samples(TOPOLOGY, {}, telemetry, native, NOW), {PREFIX + "hp": -1, PREFIX + "gas": -1})
        native = {"hp": {**NATIVE["hp"], "entity_id": "select.unit_operational_mode"}}
        self.assertEqual(mode_samples(TOPOLOGY, {}, telemetry, native, NOW)[PREFIX + "hp"], -1)

    def test_defrost_and_other_combustion(self):
        telemetry = [row("hp", "compressor", True), row("hp", "defrost", True), row("gas", "burner", True)]
        self.assertEqual(mode_samples(TOPOLOGY, {}, telemetry, NATIVE, NOW), {PREFIX + "hp": 0, PREFIX + "gas": -2})

    def test_explicit_mode_and_legacy_gap(self):
        explicit = {"hp": {"status": "reported", "mode": "cooling"}}
        self.assertEqual(mode_samples(TOPOLOGY, explicit, [], NATIVE, NOW)[PREFIX + "hp"], -2)
        series = {LEGACY_PREFIX + "hp": {"1": 1, "2": 1}, PREFIX + "hp": {"2": -1}}
        self.assertEqual(mode_at(series, "hp", "1"), 1)
        self.assertEqual(mode_at(series, "hp", "2"), -1)
        self.assertEqual(mode_at(series, "hp", "3"), -1)


if __name__ == "__main__":
    unittest.main()
