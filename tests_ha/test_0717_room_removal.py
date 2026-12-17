from copy import deepcopy
import pytest
from custom_components.hyundai_controller.thermelyvo_engine.dashboard_config import apply_action
from custom_components.hyundai_controller.thermelyvo_engine.topology import add_item,TopologyError
from custom_components.hyundai_controller.thermelyvo_engine.thermal_scope import hydraulic_fingerprint,fingerprint
from custom_components.hyundai_controller.thermelyvo_engine.balance_advice import recommendations
from custom_components.hyundai_controller.thermelyvo_engine.hydraulic_workflow import current_reference
from custom_components.hyundai_controller.thermelyvo_engine.topology_remove import remove_selection
from test_079_shared_balance import fixture,series

def configured_duplicate():
    t,z,rooms,loops,now,journal=fixture()
    t,r=add_item(t,"rooms","Thermostat label",floor_id=t["floors"][0]["id"],heating_target_c=22)
    t,b=add_item(t,"bindings","Thermostat",room_id=r,entity_id="climate.example")
    t["bindings"][-1]["offset_c"]=0.2
    return t,z,rooms,loops,now,journal,r,b

def test_remove_room_with_sensor_association_is_safe(hass):
    t,z,rooms,loops,now,journal,r,b=configured_duplicate()
    old=deepcopy(t)
    with pytest.raises(TopologyError,match="object_in_use"):
        remove_selection(t,"rooms",[r],confirmed=True)
    data=apply_action(hass,t,"remove",{"collection":"rooms","id":r,"confirmed":True})
    assert t==old
    assert data["rooms"]==old["rooms"][:-1]
    assert data["bindings"]==old["bindings"][:-1]
    assert data["circuits"]==old["circuits"]
    assert hydraulic_fingerprint(data)==hydraulic_fingerprint(t)
    assert fingerprint(data)!=fingerprint(t)
    assert current_reference(data,journal[0]["manifold_id"],journal)==journal[0]
    advice=recommendations(data,series(rooms,now,[19,19,23,22]),now,journal,now-3600)[z]
    assert advice["status"]=="collecting"
    assert advice["collection_progress"]["references"]==3

def test_transfer_sensor_atomically_without_modifying_loop_or_other_rooms(hass):
    t,z,rooms,loops,now,journal,r,b=configured_duplicate()
    old=deepcopy(t)
    target=rooms[-1]
    data=apply_action(hass,t,"remove",{"collection":"rooms","id":r,"confirmed":True,"sensor_target":target,"binding_id":b})
    assert t==old and data["circuits"]==old["circuits"]
    assert data["rooms"]==old["rooms"][:-1]
    assert [x for x in data["bindings"] if x["room_id"]==target]==[{**old["bindings"][-1],"room_id":target}]
    assert [x for x in data["bindings"] if x["room_id"]!=target]==[x for x in old["bindings"] if x["room_id"] not in (target,r)]
    assert hydraulic_fingerprint(data)==hydraulic_fingerprint(old)
    assert fingerprint(data)!=fingerprint(old)

def test_removal_requires_confirmation_and_preserves_physical_dependencies(hass):
    t,z,rooms,loops,now,journal,r,b=configured_duplicate()
    old=deepcopy(t)
    for payload,error in [
        ({"id":r,"confirmed":False},"remove_confirmation_required"),
        ({"id":rooms[0],"confirmed":True},"room_has_circuits"),
        ({"id":r,"confirmed":True,"sensor_target":rooms[0],"binding_id":"unknown"},"invalid_reference"),
        ({"id":r,"confirmed":True,"sensor_target":r,"binding_id":b},"invalid_reference")]:
        with pytest.raises(TopologyError,match=error):
            apply_action(hass,t,"remove",{"collection":"rooms",**payload})
        assert t==old
    t["rooms"][0]["advanced_context"]={"neighbors":{r:2}}
    old=deepcopy(t)
    with pytest.raises(TopologyError,match="object_in_use"):
        apply_action(hass,t,"remove",{"collection":"rooms","id":r,"confirmed":True})
    assert t==old

def test_remove_duplicate_keeps_shared_ha_binding_in_other_rooms(hass):
    t,z,rooms,loops,now,journal,r,b=configured_duplicate()
    t["bindings"][-1]["entity_id"]="sensor.shared"
    t["bindings"][-1]["attribute"]=None
    data=apply_action(hass,t,"remove",{"collection":"rooms","id":r,"confirmed":True})
    assert {x["room_id"] for x in data["bindings"] if x["entity_id"]=="sensor.shared"}==set(rooms[:2])
    assert len(data["circuits"])==len(loops)
