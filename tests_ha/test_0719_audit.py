from copy import deepcopy
from unittest.mock import AsyncMock
from datetime import datetime, timezone
from types import SimpleNamespace
import pytest

from custom_components.hyundai_controller.thermelyvo_engine.epoch_audit import next_audit, public_summary
from custom_components.hyundai_controller.thermelyvo_engine.thermal_scope import fingerprint
from custom_components.hyundai_controller.thermelyvo_engine.history_persistence import save_sample
from custom_components.hyundai_controller.thermelyvo_engine.telemetry_reader import read_telemetry
from custom_components.hyundai_controller.thermelyvo_engine.live_diagnostics import hydraulic_alignment
from test_0712_audit import fixture


def test_audit_adopts_same_epoch_and_tracks_only_observed_changes():
    t, _, _, _ = fixture()
    old = fingerprint(t)
    baseline = next_audit({}, old, 300, t, 600)
    assert baseline["transitions"] == []
    cosmetic = deepcopy(t)
    cosmetic["rooms"][0]["name"] = "Renamed"
    cosmetic["sources"][0]["tariff"] = 2
    assert next_audit(baseline, old, 300, cosmetic, 900) == baseline
    changed = deepcopy(t)
    changed["rooms"][0]["heating_target_c"] = 21
    audit = next_audit(baseline, old, 300, changed, 900)
    event = public_summary(audit)["last_transition"]
    assert event["reason"] == "thermal_configuration_changed"
    assert event["changed_fields"] == ["rooms", "rooms.heating_target_c"]
    assert event["hydraulic_identity_changed"] is False
    assert event["observed_at"] == 900 and event["sample_revision"] == 1
    assert next_audit(audit, fingerprint(changed), 900, changed, 1200) == audit
    unknown = next_audit({}, old, 300, changed, 900)
    assert unknown["transitions"][-1]["reason"] == "previous_fields_unknown"
    assert unknown["transitions"][-1]["changed_fields"] == []
    assert unknown["transitions"][-1]["hydraulic_identity_changed"] is None


async def test_epoch_audit_and_history_saved_atomically_without_reset():
    t, _, _, _ = fixture()
    old = fingerprint(t)
    audit = next_audit({}, old, 300, t, 600)
    store = AsyncMock()
    result = await save_sample(store, {"a":{"300":21}}, old, 300, old, 600, {"a":22}, configuration_audit=audit)
    assert result["configuration_since"] == 300
    assert result["rooms"]["a"]["300"] == 21
    assert result["configuration_audit"] == audit
    store.async_save.assert_awaited_once_with(result)
    store.async_save.side_effect = OSError("test")
    before = deepcopy(result)
    with pytest.raises(OSError):
        await save_sample(store, result["rooms"], old, 300, old, 900, {"a":23}, configuration_audit=audit)
    assert result == before


def test_one_snapshot_per_entity_and_distinct_hydraulic_status():
    now = datetime.fromtimestamp(1000, timezone.utc)
    def state(value, unit, stamp):
        return SimpleNamespace(state=value, attributes={"unit_of_measurement":unit},
            last_reported=datetime.fromtimestamp(stamp,timezone.utc))
    states = {"sensor.supply":state("35","°C",990), "sensor.return":state("30","°C",99),
              "sensor.bad":state("no","m³/h",990)}
    calls = []
    def get(entity):
        calls.append(entity)
        return states.get(entity)
    topology = {"telemetry":[dict(group="sources",owner_id="p",role=role,entity_id=entity) for role,entity in (
        ("supply_temperature","sensor.supply"),("return_temperature","sensor.return"),
        ("flow","sensor.bad"),("target_supply_temperature","sensor.supply"),("pressure","sensor.absent"))]}
    rows = read_telemetry(SimpleNamespace(states=SimpleNamespace(get=get)),topology,now=now)
    assert calls.count("sensor.supply") == 1
    data = {r["role"]:r for r in rows}
    assert data["supply_temperature"]["age_seconds"] == 10
    assert data["supply_temperature"]["report_basis"] == "ha_last_reported"
    assert data["pressure"]["availability_reason"] == "missing"
    alignment = hydraulic_alignment(data,1000)
    assert alignment["role_status"] == {"supply_temperature":"reported","return_temperature":"stale","flow":"invalid"}
    assert alignment["heat_triplet"]["status"] == "missing_or_stale"
    assert hydraulic_alignment({},1000)["role_status"]["flow"] == "unmapped"
