from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from datetime import datetime, timezone
import pytest
from custom_components.hyundai_controller.thermelyvo_engine.thermal_scope import fingerprint, hydraulic_fingerprint, v0719_fingerprint
from custom_components.hyundai_controller.thermelyvo_engine.history_store import RoomHistory
from custom_components.hyundai_controller.thermelyvo_engine.history_persistence import save_sample
from custom_components.hyundai_controller.thermelyvo_bridge import OPTION
from custom_components.hyundai_controller.sensor import ThermalAudit
from test_0712_audit import fixture


def test_auxiliary_accounting_only_changes_do_not_reset_thermal_identity():
    t,_,p,z=fixture()
    old=fingerprint(t)
    t["hub_devices"]=[{"id":"grid","kind":"grid","name":"Grid","bindings":{"import_power":"sensor.grid"}}]
    assert fingerprint(t)==old
    assert v0719_fingerprint(t)!=old
    for kind in ("circulator","meter","dhw_tank","heater_stage","other"):
        base,_,p,z=fixture()
        base["hub_devices"]=[{"id":"old","kind":kind,"name":"Aux","source_id":p,"zone_id":z,
            "bindings":{"flow":"sensor.flow","power":"sensor.old"},
            "controller":{"enabled":True,"bindings":{"activity":"switch.pump"}}}]
        changed=deepcopy(base)
        changed["hub_devices"][0]["id"]="new"
        changed["hub_devices"][0]["bindings"]["power"]="sensor.new"
        changed["hub_devices"][0]["bindings"]["energy"]="sensor.energy"
        changed["hub_devices"][0]["controller"]["enabled"]=False
        assert fingerprint(changed)==fingerprint(base)
        assert hydraulic_fingerprint(changed)==hydraulic_fingerprint(base)
        assert v0719_fingerprint(changed)!=v0719_fingerprint(base)
        changed["hub_devices"][0]["bindings"]["flow"]="sensor.different"
        assert fingerprint(changed)!=fingerprint(base)


async def test_exact_v0719_migration_preserves_hourly_epoch_and_room_window(hass):
    t,_,_,_=fixture()
    t["hub_devices"]=[{"id":"grid","kind":"grid","bindings":{"import_power":"sensor.grid"}}]
    old=v0719_fingerprint(t)
    entry=SimpleNamespace(entry_id="migration",options={"topology":t})
    history=RoomHistory(hass,entry)
    stored={"rooms":{"a":{"300":21}},"configuration_hash":old,"configuration_since":300,
            "configuration_audit":{"thermal_hash":old,"fields":{"hub_devices":"old"},"transitions":[],"sample_revision":2}}
    history.store=AsyncMock()
    history.store.async_load.return_value=deepcopy(stored)
    with patch("custom_components.hyundai_controller.thermelyvo_engine.history_store.async_track_time_interval",return_value=lambda:None):
        await history.async_start()
    assert history.configuration_since==300
    assert history.configuration_hash==fingerprint(t)
    assert history.configuration_epoch_hash==old
    assert history.data==stored["rooms"]
    from custom_components.hyundai_controller.thermelyvo_engine.epoch_audit import next_audit
    audit=next_audit(history.configuration_audit,history.configuration_hash,history.configuration_since,t,600)
    assert audit["transitions"]==[] and audit["sample_revision"]==2
    saved=await save_sample(history.store,history.data,history.configuration_hash,300,fingerprint(t),600,{"a":22},configuration_audit=audit,epoch_hash=old)
    assert saved["configuration_epoch_hash"]==old and saved["configuration_since"]==300
    changed=deepcopy(t)
    changed["rooms"][0]["heating_target_c"]=21
    new=await save_sample(history.store,saved["rooms"],saved["configuration_hash"],300,fingerprint(changed),900,{},epoch_hash=old)
    assert new["configuration_epoch_hash"]==fingerprint(changed) and new["configuration_since"]==900
    await history.async_stop()


async def test_unproven_previous_hash_never_migrates(hass):
    t,_,_,_=fixture()
    entry=SimpleNamespace(entry_id="unknown",options={"topology":t})
    h=RoomHistory(hass,entry)
    h.store=AsyncMock()
    h.store.async_load.return_value={"rooms":{},"configuration_hash":"thermal-v1:unknown","configuration_since":300}
    with patch("custom_components.hyundai_controller.thermelyvo_engine.history_store.async_track_time_interval",return_value=lambda:None):
        await h.async_start()
    assert h.configuration_hash=="thermal-v1:unknown"
    assert h.configuration_hash!=fingerprint(t)
    await h.async_stop()


async def test_recovery_listener_coalesces_and_ignores_numeric_changes(hass):
    from homeassistant.core import Event, State
    owner=SimpleNamespace(entry_id="watch",options={OPTION:{"options":{"topology":{"telemetry":[
        {"role":"flow","entity_id":"sensor.flow"},{"role":"electrical_power","entity_id":"sensor.power"},
        {"role":"supply_temperature","entity_id":"sensor.supply"}]}}}})
    entity=ThermalAudit(owner)
    entity.hass=hass
    cancels=[]
    def watch(h,ids,callback):
        assert ids=={"sensor.flow","sensor.supply"}
        return lambda:cancels.append("watch")
    pending=[]
    def later(h,seconds,callback):
        assert seconds==5
        pending.append(callback)
        return lambda:cancels.append("timer")
    def event(old,new):
        return Event("state_changed",{"old_state":old,"new_state":new})
    with patch("custom_components.hyundai_controller.sensor.async_track_state_change_event",side_effect=watch),patch(
        "custom_components.hyundai_controller.sensor.async_call_later",side_effect=later),patch.object(entity,"changed") as changed:
        entity._sync_watch()
        entity._availability_changed(event(State("sensor.flow","1"),State("sensor.flow","2")))
        assert pending==[]
        entity._availability_changed(event(State("sensor.flow","unavailable"),State("sensor.flow","2")))
        entity._availability_changed(event(None,State("sensor.supply","35")))
        assert len(pending)==1
        pending[0](datetime.now(timezone.utc))
        changed.assert_called_once()
        entity._availability_changed(event(State("sensor.flow","2"),None))
        entity._remove_watch()
        assert cancels==["watch","timer"]
