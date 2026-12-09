from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch
from homeassistant.helpers.dispatcher import async_dispatcher_send
from custom_components.hyundai_controller.sensor import ThermalAudit
from custom_components.hyundai_controller.thermelyvo_bridge import audit_signal
from custom_components.hyundai_controller.thermelyvo_engine.balance_advice import recommendations
from test_079_shared_balance import fixture,series

def test_missing_room_circuit_does_not_hide_blocker_while_collecting():
    t,z,rooms,loops,now,journal=fixture()
    from custom_components.hyundai_controller.thermelyvo_engine.topology import add_item
    t,r=add_item(t,"rooms","Unlinked",floor_id=t["floors"][0]["id"],heating_target_c=22)
    a=recommendations(t,series(rooms,now,[19,19,23,22]),now,journal,now-3600)[z]
    assert a["status"]=="collection_blocked"
    assert a["collection_blockers"]==[{"reason":"targeted_rooms_without_circuits","room_ids":[r],"circuit_ids":[]}]
    assert not a.get("collection_progress")
    assert not a["rooms"]

def test_independent_reference_progress_and_original_gates_unchanged():
    t,z,rooms,loops,now,journal=fixture()
    old=deepcopy(t)
    a=recommendations(t,series(rooms,now,[19,19,23,22]),now,journal,now-3600)[z]
    assert a["collection_progress"]["references"]==3
    assert a["collection_progress"]["observed_slots"]==12
    assert a["status"]=="collecting"
    assert t==old

async def test_runtime_signal_updates_diagnostic_without_five_minute_delay(hass):
    owner=SimpleNamespace(entry_id="test",options={})
    entity=ThermalAudit(owner)
    entity.hass=hass
    cleanup=[]
    with patch.object(entity,"async_on_remove",side_effect=cleanup.append), patch.object(entity,"async_write_ha_state") as write, patch("custom_components.hyundai_controller.thermal_audit.audit_snapshot",return_value=("runtime_unavailable",{})) as snapshot:
        try:
            await entity.async_added_to_hass()
            assert entity.native_value=="runtime_unavailable"
            snapshot.return_value=("monitoring",{"journal_available":True})
            async_dispatcher_send(hass,audit_signal(owner))
            await hass.async_block_till_done()
            assert entity.native_value=="monitoring"
            assert entity.extra_state_attributes["journal_available"]
            write.assert_called_once()
            assert len(cleanup)==2
        finally:
            # This standalone entity was not mounted on an EntityPlatform.
            # Execute the real registered removal callbacks, as the platform
            # would do; both the dispatcher and periodic timer must be removed.
            for remove in reversed(cleanup):
                remove()
        async_dispatcher_send(hass,audit_signal(owner))
        await hass.async_block_till_done()
        write.assert_called_once()
