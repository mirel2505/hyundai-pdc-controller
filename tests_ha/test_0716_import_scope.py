from copy import deepcopy
from unittest.mock import patch
import pytest
from custom_components.hyundai_controller.thermelyvo_engine.dashboard_config import apply_action
from custom_components.hyundai_controller.thermelyvo_engine.topology import add_item,empty_topology,TopologyError
from custom_components.hyundai_controller.thermelyvo_engine.thermal_scope import fingerprint
from custom_components.hyundai_controller.thermelyvo_engine.balance_advice import recommendations
from test_079_shared_balance import fixture,series

def test_import_requires_explicit_selection(hass):
    with patch("custom_components.hyundai_controller.thermelyvo_engine.dashboard_config.read_structure",return_value=({},{"physical":{"name":"Physical"},"technical":{"name":"Technical"}})):
        for payload in ({},{"area_ids":[]},{"area_ids":["nonexistent"]},{"area_ids":["physical","physical"]}):
            with pytest.raises(TopologyError):
                apply_action(hass,empty_topology(),"import",payload)

def test_only_selected_areas_imported_existing_rooms_unchanged(hass):
    t,z,rooms,loops,now,journal=fixture()
    t["rooms"][0]["ha_area_id"]="existing"
    old=deepcopy(t)
    areas={"existing":{"name":"Existing"},"new":{"name":"Physical"},"technical":{"name":"Technical"}}
    with patch("custom_components.hyundai_controller.thermelyvo_engine.dashboard_config.read_structure",return_value=({},areas)),patch("custom_components.hyundai_controller.thermelyvo_engine.dashboard_config.temperature_entities",return_value={}),patch("custom_components.hyundai_controller.thermelyvo_engine.dashboard_config.room_candidates",return_value=({},[])):
        data=apply_action(hass,t,"import",{"area_ids":["existing","new"],"single_floor":True,"fallback_name":"Additional floor"})
    assert [r["ha_area_id"] for r in data["rooms"] if r.get("ha_area_id")]==["existing","new"]
    assert data["rooms"][:len(t["rooms"])]==t["rooms"]
    assert data["circuits"]==t["circuits"] and data["bindings"]==t["bindings"]
    assert t==old

def test_registry_changes_do_not_affect_algorithm(hass):
    t,z,rooms,loops,now,journal=fixture()
    before=deepcopy(t)
    observations=series(rooms,now,[19,19,23,22])
    a=recommendations(t,observations,now,journal,now-6*86400)
    with patch("custom_components.hyundai_controller.thermelyvo_engine.dashboard_config.read_structure",return_value=({},{"technical":{"name":"Technical"}})):
        b=recommendations(t,observations,now,journal,now-6*86400)
    assert a==b
    assert fingerprint(t)==fingerprint(before)
    assert t==before
