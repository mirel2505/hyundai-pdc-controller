from copy import deepcopy
from unittest.mock import AsyncMock
from custom_components.hyundai_controller.thermelyvo_engine.journal_store import HydraulicJournal
from custom_components.hyundai_controller.thermelyvo_engine.thermal_scope import legacy_fingerprint,hydraulic_fingerprint
from custom_components.hyundai_controller.thermelyvo_engine.topology import empty_topology
from custom_components.hyundai_controller.thermal_audit import audit_snapshot
from types import SimpleNamespace
import pytest

async def test_migration_only_proven_and_persisted():
    t=empty_topology()
    j=HydraulicJournal(AsyncMock())
    old=legacy_fingerprint(t)
    j.entries=[{"context":{"source_flow":{"topology_signature":old}}},{"context":{"source_flow":{"topology_signature":"unproven"}}}]
    assert await j.async_migrate_hydraulic_identity(t)==1
    assert j.entries[0]["context"]["source_flow"]["topology_signature"]==hydraulic_fingerprint(t)
    assert j.entries[1]["context"]["source_flow"]["topology_signature"]=="unproven"
    j.store.async_save.assert_awaited_once()
    changed=deepcopy(t)
    changed["hub_climate"]={"provider":"meteo_romania","entity_id":"weather.example"}
    assert j.entries[0]["context"]["source_flow"]["topology_signature"]==hydraulic_fingerprint(changed)
    assert await j.async_migrate_hydraulic_identity(changed)==0

async def test_failed_migration_retains_original_rows():
    t=empty_topology(); j=HydraulicJournal(AsyncMock())
    j.entries=[{"context":{"source_flow":{"topology_signature":legacy_fingerprint(t)}}}]
    old=deepcopy(j.entries)
    j.store.async_save.side_effect=OSError("test")
    with pytest.raises(OSError):await j.async_migrate_hydraulic_identity(t)
    assert j.entries==old

def test_missing_runtime_is_not_success(hass):
    status,attrs=audit_snapshot(hass,SimpleNamespace(options={}))
    assert status=="runtime_unavailable"
    assert attrs["advisory_only"] is True and attrs["history_available"] is False
