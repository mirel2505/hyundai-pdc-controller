"""Shared room temperature references: explicit reuse, atomic replacement, persistence."""
import pytest
from copy import deepcopy
from homeassistant.setup import async_setup_component
from pytest_homeassistant.common import MockConfigEntry
from custom_components.hyundai_controller.thermelyvo_engine.topology import add_item,empty_topology,temperature_conflicts
from custom_components.hyundai_controller.thermelyvo_engine.dashboard_config import apply_action
from custom_components.hyundai_controller.thermelyvo_engine.temperature_reader import read_rooms
from custom_components.hyundai_controller.thermelyvo_engine.embedded_entry import EntryView,update_options
from custom_components.hyundai_controller.thermelyvo_engine.curve_gate import group_inputs
from custom_components.hyundai_controller.thermelyvo_engine.topology import TopologyError


async def test_shared_sensor_replace_and_restart(hass,hass_ws_client,enable_custom_integrations):
    t,floor=add_item(empty_topology(),"floors","Floor")
    t,zone=add_item(t,"zones","Zone",operating_mode="weather",circuit_control="manual")
    t,vest=add_item(t,"rooms","Vestibul",floor_id=floor,heating_target_c=22)
    t,dress=add_item(t,"rooms","Dressing",floor_id=floor,heating_target_c=22)
    t,mid=add_item(t,"manifolds","Manifold",floor_id=floor,zone_id=zone)
    t,_=add_item(t,"circuits","Vest",manifold_id=mid,room_id=vest,position=1)
    t,_=add_item(t,"circuits","Dress",manifold_id=mid,room_id=dress,position=2)
    t,first=add_item(t,"bindings","Vest sensor",room_id=vest,entity_id="sensor.vest")
    t,second=add_item(t,"bindings","Dress sensor",room_id=dress,entity_id="sensor.dress")
    t["bindings"][1]["offset_c"]=.5
    t["outdoor_entity_id"]="sensor.outdoor"
    for eid,value in [("sensor.vest","21.4"),("sensor.dress","19"),("sensor.outdoor","2")]:
        hass.states.async_set(eid,value,{"unit_of_measurement":"°C"})
    original=deepcopy(t)
    owner=MockConfigEntry(domain="hyundai_controller",title="Termic Hub",data={"prefix":"test"},options={"learning":False})
    owner.add_to_hass(hass)
    assert await async_setup_component(hass,"hyundai_controller",{})
    await hass.async_block_till_done()
    view=EntryView(hass,owner.entry_id)
    update_options(hass,view,options={**view.options,"topology":t})
    client=await hass_ws_client(hass)
    seq=0
    async def call(typ,success=True,**kw):
        nonlocal seq
        seq+=1
        await client.send_json({"id":seq,"type":"hyundai_controller_thermelyvo/"+typ,**kw})
        out=await client.receive_json()
        assert out["success"] is success,out
        return out.get("result")
    cfg=await call("configuration",entry_id=view.entry_id)
    async def action(action,payload,success=True):
        return await call("configuration_action",success,entry_id=view.entry_id,revision=cfg["revision"],action=action,payload=payload)
    await action("replace_sensor",{"id":second,"entity_id":"sensor.outdoor"},False)
    cfg=await action("replace_sensor",{"id":second,"entity_id":"sensor.vest"})
    shared=cfg["topology"]
    assert shared["rooms"]==original["rooms"] and shared["circuits"]==original["circuits"]
    assert [b["id"] for b in shared["bindings"]]==[first,second]
    assert all(b["entity_id"]=="sensor.vest" for b in shared["bindings"])
    assert "offset_c" not in shared["bindings"][1]
    assert temperature_conflicts(shared)=={vest,dress}
    # Only one independent reference: no independent balance comparison.
    assert group_inputs(shared,zone,[])==(None,None)
    readings=read_rooms(hass,shared)
    assert readings[vest]["heating"]["temperature_c"]==readings[dress]["heating"]["temperature_c"]==21.4
    assert readings[dress]["readings"][0]["shared_room_ids"]==[vest]
    await action("bind",{"room_id":dress,"entity_id":"sensor.vest"},False)
    from custom_components.hyundai_controller.portable_configuration import export,prepare
    restored,_=prepare(hass,shared,export(shared),{},cfg["revision"])
    assert len(temperature_conflicts(restored))==2
    assert await hass.config_entries.async_reload(owner.entry_id)
    await hass.async_block_till_done()
    cfg=await call("configuration",entry_id=view.entry_id)
    assert cfg["topology"]==shared
    cfg=await action("remove",{"collection":"bindings","id":second,"confirmed":True})
    assert cfg["topology"]["rooms"]==original["rooms"]
    assert cfg["topology"]["circuits"]==original["circuits"]
    assert [b["id"] for b in cfg["topology"]["bindings"]]==[first]
    cfg=await action("bind",{"room_id":dress,"entity_id":"sensor.vest"})
    assert temperature_conflicts(cfg["topology"])=={vest,dress}
    await hass.config_entries.async_unload(owner.entry_id)
    await hass.async_block_till_done()
