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


def test_defrost_thermal_measurement_does_not_require_electric_boundary():
    from custom_components.hyundai_controller.thermelyvo_engine.defrost import observe
    previous=None
    for stamp,active,supply,thermal in [(0,False,35,1000),(30,True,34,-2000),(60,True,32,-2000),(90,False,33,-2000)]:
        previous,event=observe(previous,{"timestamp":stamp,"active":active,"supply_c":supply,"thermal_w":thermal,"electric_kwh":None},
            boundary_confirmed=False,thermal_confirmed=True)
    assert event["duration_s"]==60
    assert event["electric_kwh"] is None
    assert event["thermal_extracted_kwh"]==pytest.approx(2000*60/3600000)

def test_runtime_audit_reports_persisted_data(hass):
    from custom_components.hyundai_controller.thermelyvo_engine.const import DOMAIN
    from custom_components.hyundai_controller.thermelyvo_bridge import OPTION
    from custom_components.hyundai_controller.thermelyvo_engine.topology import add_item
    from custom_components.hyundai_controller.thermelyvo_engine.thermal_scope import fingerprint
    from homeassistant.util import dt as dt_util
    t,f=add_item(empty_topology(),"floors","Floor")
    t,z=add_item(t,"zones","Heating",operating_mode="weather",circuit_control="manual")
    t,m=add_item(t,"manifolds","Manifold",floor_id=f,zone_id=z)
    t,r=add_item(t,"rooms","Room",floor_id=f,heating_target_c=22)
    t,c=add_item(t,"circuits","Loop",manifold_id=m,room_id=r,position=1)
    now=dt_util.utcnow().timestamp()
    h=SimpleNamespace(save_failed=False,configuration_hash=fingerprint(t),fingerprint=fingerprint,configuration_since=now-3600,data={},
        advice=lambda *args,**kwargs:{z:{"name":"Heating","status":"settling","curve_gate":"balance_data_required","remaining_hours":47}})
    j=SimpleNamespace(entries=[{"id":"ref","manifold_id":m,"phase":"before","timestamp":"2026-01-01T00:00:00+00:00","flows_lmin":{c:1.0}}],reviews=[])
    monitor=SimpleNamespace(save_failed=False,reports=[],pending={"a":{}})
    hass.data[DOMAIN]={"histories":{"test":h},"journals":{"test":j},"intelligence_monitors":{"test":monitor}}
    owner=SimpleNamespace(options={OPTION:{"source_entry_id":"test","options":{"topology":t}}})
    status,attrs=audit_snapshot(hass,owner)
    assert status=="monitoring"
    assert attrs["saved_references"]==attrs["references_required"]==1
    assert attrs["hydraulic_references"][0]["total_lmin"]==1
    assert attrs["zone_progress"][0]["status"]=="settling"
    assert attrs["pending_samples"]==1
    assert attrs["elapsed_configuration_hours"]==pytest.approx(1,abs=.02)
    h.save_failed=True
    assert audit_snapshot(hass,owner)[0]=="storage_error"
