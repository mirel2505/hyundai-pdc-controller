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

    def test_persistent_mode_with_live_communication(self):
        # 0.7.31: "Heating" reported long ago is still the current mode;
        # the fresh compressor/defrost states prove the link is alive.
        # The gas burner keeps its strict freshness gate.
        telemetry = [row("hp", "compressor", True), row("hp", "defrost", False), row("gas", "burner", False, 0)]
        native = {"hp": {**NATIVE["hp"], "timestamp": 0}}
        self.assertEqual(mode_samples(TOPOLOGY, {}, telemetry, native, NOW), {PREFIX + "hp": 1, PREFIX + "gas": -1})
        # Wrong entity (writable selector) never counts as the mode sensor.
        native = {"hp": {**NATIVE["hp"], "entity_id": "select.unit_operational_mode"}}
        self.assertEqual(mode_samples(TOPOLOGY, {}, telemetry, native, NOW)[PREFIX + "hp"], -1)

    def test_dead_communication_makes_mode_unknown(self):
        # Moving sensors frozen/missing: an old "Heating" is not accepted.
        native = {"hp": {**NATIVE["hp"], "timestamp": 0}}
        frozen = [row("hp", "compressor", True), row("hp", "defrost", False),
                  row("hp", "flow", 1.5, 0), row("hp", "supply_temperature", 35, 0)]
        self.assertEqual(mode_samples(TOPOLOGY, {}, frozen, native, NOW)[PREFIX + "hp"], -1)
        missing = [row("hp", "compressor", True), row("hp", "defrost", False),
                   {"group": "sources", "owner_id": "hp", "role": "flow",
                    "status": "unavailable", "value": None, "timestamp": NOW}]
        self.assertEqual(mode_samples(TOPOLOGY, {}, missing, native, NOW)[PREFIX + "hp"], -1)
        # One fresh moving sensor is enough proof of life.
        alive = [row("hp", "compressor", True), row("hp", "defrost", False),
                 row("hp", "flow", 1.5, NOW - 600)]
        self.assertEqual(mode_samples(TOPOLOGY, {}, alive, native, NOW)[PREFIX + "hp"], 1)

    def test_native_cooling_off_and_defrost(self):
        telemetry = [row("hp", "compressor", False), row("hp", "defrost", False),
                     row("hp", "flow", 0.0)]
        for state, expected in (("Cooling", -2), ("Off", 0), ("Standby", 0)):
            native = {"hp": {**NATIVE["hp"], "state": state, "timestamp": 0}}
            self.assertEqual(mode_samples(TOPOLOGY, {}, telemetry, native, NOW)[PREFIX + "hp"], expected, state)
        # Compressor running contradicts a reported Off: unknown, not off.
        telemetry[0] = row("hp", "compressor", True)
        native = {"hp": {**NATIVE["hp"], "state": "Off", "timestamp": 0}}
        self.assertEqual(mode_samples(TOPOLOGY, {}, telemetry, native, NOW)[PREFIX + "hp"], -1)

    def test_defrost_and_other_combustion(self):
        telemetry = [row("hp", "compressor", True), row("hp", "defrost", True), row("gas", "burner", True)]
        self.assertEqual(mode_samples(TOPOLOGY, {}, telemetry, NATIVE, NOW), {PREFIX + "hp": 0, PREFIX + "gas": -2})

    def test_explicit_mode_and_legacy_gap(self):
        explicit = {"hp": {"status": "reported", "mode": "cooling", "report_age_seconds": 0}}
        self.assertEqual(mode_samples(TOPOLOGY, explicit, [], NATIVE, NOW)[PREFIX + "hp"], -2)
        # Explicit mode is persistent too, but dead communication (frozen
        # moving sensors) makes it unknown again.
        explicit = {"hp": {"status": "reported", "mode": "heating", "report_age_seconds": 86400}}
        alive = [row("hp", "flow", 1.5)]
        self.assertEqual(mode_samples(TOPOLOGY, explicit, alive, NATIVE, NOW)[PREFIX + "hp"], 1)
        frozen = [row("hp", "flow", 1.5, 0)]
        self.assertEqual(mode_samples(TOPOLOGY, explicit, frozen, NATIVE, NOW)[PREFIX + "hp"], -1)
        series = {LEGACY_PREFIX + "hp": {"1": 1, "2": 1}, PREFIX + "hp": {"2": -1}}
        self.assertEqual(mode_at(series, "hp", "1"), 1)
        self.assertEqual(mode_at(series, "hp", "2"), -1)
        self.assertEqual(mode_at(series, "hp", "3"), -1)


if __name__ == "__main__":
    unittest.main()
