"""Exercise the actual HA Core embedded adapter and non-destructive transfer."""
from copy import deepcopy
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers.storage import Store
from homeassistant.setup import async_setup_component
from pytest_homeassistant.common import MockConfigEntry
from custom_components.hyundai_controller import thermelyvo_bridge as bridge
from custom_components.hyundai_controller.thermelyvo_engine.topology import add_item, empty_topology
from custom_components.hyundai_controller.thermelyvo_engine.storage_identity import storage_key


async def test_fresh_embedded_without_legacy(hass, hass_ws_client, enable_custom_integrations):
    owner = MockConfigEntry(domain="hyundai_controller", title="Termic Hub",
                            data={"prefix":"test"}, options={"learning":False,"temperatures":{}})
    owner.add_to_hass(hass)
    assert await async_setup_component(hass,"hyundai_controller",{})
    await hass.async_block_till_done()
    assert owner.state is ConfigEntryState.LOADED
    assert bridge.status(hass,owner)["mode"] == "embedded"
    assert bridge.catalog_ready(hass,owner)
    result = await bridge.initialize(hass, owner, "fresh")
    assert result["mode"] == "embedded"
    assert bridge.status(hass,owner)["mode"] == "embedded"
    sid = owner.options[bridge.OPTION]["source_entry_id"]
    client = await hass_ws_client(hass)
    await client.send_json({"id":1,"type":"hyundai_controller_thermelyvo/overview"})
    response = await client.receive_json()
    assert response["success"],response
    assert response["result"][0]["entry_id"] == sid
    assert owner.options["learning"] is False
    await hass.config_entries.async_unload(owner.entry_id)
    await hass.async_block_till_done()


async def test_copy_all_existing_stores_without_touching_original(hass, enable_custom_integrations):
    from homeassistant.config_entries import ConfigEntryDisabler
    topology,floor=add_item(empty_topology(),"floors","Test floor")
    source=MockConfigEntry(domain="irpat_efficiency",title="Original",data={},options={"topology":topology},disabled_by=ConfigEntryDisabler.USER)
    source.add_to_hass(hass)
    original={"records":[{"test":1}]}
    key=f"irpat_efficiency.journal.{source.entry_id}"
    await Store(hass,1,key).async_save(deepcopy(original))
    copied, missing=await bridge.copy_stores(hass,source)
    assert copied==["journal"]
    assert "history" in missing
    assert await Store(hass,1,key).async_load()==original
    assert await Store(hass,1,storage_key(source,"journal")).async_load()==original
    # Idempotent and safe refusal on existing divergent destination.
    assert await bridge.copy_stores(hass,source)==(copied,missing)
    await Store(hass,1,storage_key(source,"journal")).async_save({"changed":True})
    import pytest
    with pytest.raises(ValueError,match="different data"):
        await bridge.copy_stores(hass,source)
    assert await Store(hass,1,key).async_load()==original


async def test_real_legacy_to_embedded_then_remove_legacy(hass, hass_ws_client, enable_custom_integrations):
    """Use the pinned original integration, not a reimplementation of its stores."""
    from homeassistant.config_entries import ConfigEntryDisabler
    topology, floor = add_item(empty_topology(), "floors", "Floor")
    topology, zone = add_item(topology, "zones", "Zone")
    topology, room = add_item(topology, "rooms", "Room", floor_id=floor, heating_target_c=22)
    topology, manifold = add_item(topology, "manifolds", "Manifold", floor_id=floor, zone_id=zone)
    topology, circuit = add_item(topology, "circuits", "Loop", manifold_id=manifold, room_id=room, position=1)
    topology, _ = add_item(topology, "bindings", "Room sensor", room_id=room, entity_id="sensor.test_room")
    source = MockConfigEntry(domain="irpat_efficiency", title="Original home", data={},
                            options={"topology":topology})
    source.add_to_hass(hass)
    owner = MockConfigEntry(domain="hyundai_controller", title="Termic Hub",
                            data={"prefix":"test"}, options={"learning":False,"temperatures":{}})
    owner.add_to_hass(hass)
    hass.states.async_set("sensor.test_room", "21.5", {"unit_of_measurement":"°C"})
    assert await async_setup_component(hass,"irpat_efficiency",{})
    assert await async_setup_component(hass,"hyundai_controller",{})
    await hass.async_block_till_done()
    assert bridge.status(hass,owner)["mode"] == "legacy"
    client = await hass_ws_client(hass)
    seq = 0

    async def call(typ, **payload):
        nonlocal seq
        seq += 1
        await client.send_json({"id":seq,"type":typ,**payload})
        response = await client.receive_json()
        assert response["success"],response
        return response["result"]

    initial = await call("irpat_efficiency/journal_append", entry_id=source.entry_id,
                         manifold_id=manifold, readings={circuit:1.2}, phase="observation")
    await call("irpat_efficiency/profile_create", entry_id=source.entry_id, zone_id=zone,
               name="Reference", mode="heating", snapshot_ids=[initial["id"]])
    before = (await call("irpat_efficiency/overview"))[0]
    assert before["room_temperatures"][room]["heating"]["temperature_c"] == 21.5
    import pytest
    with pytest.raises(ValueError,match="Stop and disable"):
        await bridge.initialize(hass, owner, "migrate")
    await hass.config_entries.async_set_disabled_by(source.entry_id,ConfigEntryDisabler.USER)
    await hass.async_block_till_done()
    assert source.state is ConfigEntryState.NOT_LOADED
    assert bridge.status(hass,owner)["mode"] == "migration_ready"
    result = await bridge.initialize(hass,owner,"migrate")
    assert "journal" in result["transferred"]
    assert "profiles" in result["transferred"]
    assert bridge.status(hass,owner)["mode"] == "embedded"
    after = (await call("hyundai_controller_thermelyvo/overview"))[0]
    assert after["entry_id"] == source.entry_id
    assert after["topology"] == before["topology"]
    assert after["journal"] == before["journal"]
    assert after["profiles"] == before["profiles"]
    assert after["room_temperatures"][room]["heating"]["temperature_c"] == 21.5
    assert owner.options["learning"] is False
    # Delete only the synthetic legacy entry; embedded ownership is independent.
    await hass.config_entries.async_remove(source.entry_id)
    await hass.async_block_till_done()
    assert await hass.config_entries.async_reload(owner.entry_id)
    await hass.async_block_till_done()
    assert bridge.status(hass,owner)["mode"] == "embedded"
    final = (await call("hyundai_controller_thermelyvo/overview"))[0]
    assert final["entry_id"] == after["entry_id"]
    assert final["topology"] == after["topology"]
    assert final["journal"] == after["journal"]
    assert final["profiles"] == after["profiles"]
    await hass.config_entries.async_unload(owner.entry_id)
    await hass.async_block_till_done()


async def test_native_advanced_options_preserve_host_entry(hass, hass_ws_client, enable_custom_integrations):
    from homeassistant.data_entry_flow import FlowResultType
    owner = MockConfigEntry(domain="hyundai_controller", title="Termic Hub",
                            data={"prefix":"test"}, options={"learning":False,"temperatures":{},"pump_name":"Test pump"})
    owner.add_to_hass(hass)
    assert await async_setup_component(hass,"hyundai_controller",{})
    await hass.async_block_till_done()
    await bridge.initialize(hass, owner, "fresh")
    manager = hass.config_entries.options
    result = await manager.async_init(owner.entry_id)
    fid = result["flow_id"]
    assert "thermelyvo_native" in result["menu_options"]
    result = await manager.async_configure(fid, {"next_step_id":"thermelyvo_native"})
    assert result["step_id"] == "thermelyvo_native_init"
    result = await manager.async_configure(fid, {"next_step_id":"thermelyvo_native_all_actions"})
    assert "thermelyvo_native_floor" in result["menu_options"]
    assert "thermelyvo_native_beta_reset" not in result["menu_options"]
    result = await manager.async_configure(fid, {"next_step_id":"thermelyvo_native_floor"})
    assert result["step_id"] in ("thermelyvo_native_floor", "thermelyvo_native_floor_custom")
    if result["step_id"] == "thermelyvo_native_floor":
        # Native selector may present registry versus manual option.
        if result["type"] is FlowResultType.MENU:
            result = await manager.async_configure(fid, {"next_step_id":"thermelyvo_native_floor_custom"})
    result = await manager.async_configure(fid, {"name":"Advanced floor"})
    assert result["type"] is FlowResultType.MENU, result
    assert owner.options[bridge.OPTION]["options"]["topology"]["floors"][0]["name"] == "Advanced floor"
    assert owner.options["pump_name"] == "Test pump"
    assert owner.state is ConfigEntryState.LOADED
    result = await manager.async_configure(fid, {"next_step_id":"thermelyvo_native_save"})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "thermelyvo_saved"
    assert owner.state is ConfigEntryState.LOADED
    await hass.config_entries.async_unload(owner.entry_id)
    await hass.async_block_till_done()


async def test_advanced_graphical_configuration_and_permissions(hass, hass_ws_client, enable_custom_integrations):
    from custom_components.hyundai_controller.thermelyvo_engine.dashboard_config import revision
    from custom_components.hyundai_controller.thermelyvo_engine.embedded_entry import EntryView
    from custom_components.hyundai_controller.thermelyvo_engine.advanced_config import apply
    topology, floor = add_item(empty_topology(),"floors","Floor")
    topology, zone = add_item(topology,"zones","Zone")
    topology, room = add_item(topology,"rooms","Room",floor_id=floor,heating_target_c=22)
    topology, manifold = add_item(topology,"manifolds","Manifold",floor_id=floor,zone_id=zone)
    topology, circuit = add_item(topology,"circuits","Loop",manifold_id=manifold,room_id=room,position=1)
    topology, pump = add_item(topology,"sources","Pump",source_type="heat_pump",zone_ids=[zone])
    topology, gas = add_item(topology,"sources","Gas",source_type="gas",zone_ids=[zone])
    hass.states.async_set("sensor.humidity_test","50",{"unit_of_measurement":"%"})
    hass.states.async_set("sensor.flow_test","1.2",{"unit_of_measurement":"m³/h"})
    owner = MockConfigEntry(domain="hyundai_controller",title="Termic Hub",data={"prefix":"test"},
        options={"learning":False,"temperatures":{},"thermelyvo_embedded":{
        "source_entry_id":"abc123","title":"Home","data":{},"options":{"topology":topology},"transferred":[],"missing":[]}})
    owner.add_to_hass(hass)
    assert await async_setup_component(hass,"hyundai_controller",{})
    await hass.async_block_till_done()
    assert bridge.status(hass,owner)["mode"] == "embedded"
    client = await hass_ws_client(hass)
    seq = 0
    async def action(name,payload,success=True):
        nonlocal seq
        seq+=1
        await client.send_json({"id":seq,"type":"hyundai_controller_thermelyvo/configuration_action",
        "entry_id":"abc123","revision":revision(EntryView(hass,owner.entry_id)),"action":name,"payload":payload})
        response=await client.receive_json()
        assert response["success"] is success,response
        return response.get("result")
    await action("advanced_telemetry",{"group":"rooms","id":room,"bindings":{"humidity":"sensor.humidity_test"}})
    await action("advanced_telemetry",{"group":"manifolds","id":manifold,"bindings":{"flow":"sensor.flow_test"}})
    await action("advanced_telemetry",{"group":"rooms","id":room,"bindings":{"humidity":"sensor.flow_test"}},False)
    await action("advanced_cop",{"id":pump,"cop":3.4})
    await action("advanced_fuel",{"id":gas,"fields":{"kind":"lpg","basis":"LHV","billing_unit":"L","tariff":4.65,"fuel_currency":"RON","billing_kwh_per_unit":6.5,"efficiency_percent":95,"auxiliary_kwh_per_heat_kwh":0}})
    await action("advanced_hybrid",{"id":zone,"strategy":"alternate","threshold_c":-5})
    result=await action("advanced_circuit",{"id":circuit,"name":"Loop","position":1,"length_m":90})
    assert result["topology"]["circuits"][0]["id"]==circuit
    assert result["topology"]["circuits"][0]["length_m"]==90
    assert result["topology"]["sources"][0]["scenario_cop"]==3.4
    assert result["topology"]["sources"][1]["fuel"]["kind"]=="lpg"
    assert result["topology"]["zones"][0]["source_strategy"]=="alternate"
    assert owner.options["learning"] is False
    await hass.config_entries.async_unload(owner.entry_id)
    await hass.async_block_till_done()


async def test_reset_archives_and_fresh_session_preserve_source_controls(hass, hass_ws_client, enable_custom_integrations):
    from custom_components.hyundai_controller.thermelyvo_engine.embedded_entry import EntryView
    from custom_components.hyundai_controller.thermelyvo_engine.storage_identity import generation
    owner = MockConfigEntry(domain="hyundai_controller", title="Termic Hub",
                            data={"prefix":"test"}, options={"learning":False,"temperatures":{},"pump_name":"Test pump"})
    owner.add_to_hass(hass)
    assert await async_setup_component(hass,"hyundai_controller",{})
    await hass.async_block_till_done()
    await bridge.initialize(hass,owner,"fresh")
    view = EntryView(hass, owner.entry_id)
    topology, floor = add_item(empty_topology(),"floors","Old floor")
    info = deepcopy(owner.options[bridge.OPTION])
    info["options"]["topology"] = topology
    hass.config_entries.async_update_entry(owner,options={**owner.options,bridge.OPTION:info})
    old_key = storage_key(view,"journal")
    client = await hass_ws_client(hass)
    sequence = 0
    async def call(command, **payload):
        nonlocal sequence
        sequence += 1
        await client.send_json({"id":sequence,"type":"hyundai_controller/"+command,
                                "entry_id":owner.entry_id,**payload})
        result = await client.receive_json()
        assert result["success"],result
        return result["result"]
    first = await call("thermelyvo_reset",mode="archive",confirmed=True)
    assert first["history_preserved"]
    assert owner.options["pump_name"] == "Test pump"
    assert owner.state is ConfigEntryState.LOADED
    assert bridge.status(hass,owner)["mode"] == "embedded"
    assert view.options["topology"] == empty_topology()
    assert generation(view) and storage_key(view,"journal") != old_key
    archives = await call("thermelyvo_archives")
    assert len(archives) == 1
    old = await call("thermelyvo_archive_export",archive_id=first["archive_id"],kind="configuration")
    assert old["options"]["topology"] == topology
    second = await call("thermelyvo_reset",mode="fresh",confirmed=True)
    assert not second["history_preserved"]
    assert len(await call("thermelyvo_archives")) == 1
    assert len(owner.options[bridge.OPTION]["archives"]) == 2
    assert owner.state is ConfigEntryState.LOADED
    await hass.config_entries.async_unload(owner.entry_id)
    await hass.async_block_till_done()


async def test_universal_gas_only_and_cascade_shared_topology(hass,hass_ws_client,enable_custom_integrations):
    from custom_components.hyundai_controller.source_inventory import apply
    from custom_components.hyundai_controller.thermelyvo_engine.embedded_entry import EntryView
    from homeassistant.data_entry_flow import FlowResultType
    import pytest
    # Fresh setup must never require a Hyundai entity.
    owner=MockConfigEntry(domain="hyundai_controller", title="Termic Hub",
                          data={"prefix":"","source_mode":"universal"}, options={})
    owner.add_to_hass(hass)
    hass.states.async_set("binary_sensor.test_burner","off")
    hass.states.async_set("sensor.test_gas_supply","42",{"unit_of_measurement":"°C"})
    assert await async_setup_component(hass,"hyundai_controller",{})
    await hass.async_block_till_done()
    assert owner.state is ConfigEntryState.LOADED
    assert bridge.status(hass,owner)["mode"]=="embedded"
    assert not hass.services.has_service("hyundai_controller","select_heat_source")
    client=await hass_ws_client(hass)
    seq=0
    async def call(command,success=True,**payload):
        nonlocal seq
        seq+=1
        await client.send_json({"id":seq,"type":"hyundai_controller/"+command,"entry_id":owner.entry_id,**payload})
        response=await client.receive_json()
        assert response["success"] is success,response
        return response.get("result")
    result=await call("source_inventory")
    assert result["sources"]==[]
    result=await call("source_save",revision=result["revision"],payload={
        "name":"Generic gas boiler","source_type":"gas","profile":"generic","manufacturer":"Test",
        "activity_entity":"binary_sensor.test_burner",
        "bindings":{"burner":"binary_sensor.test_burner","supply_temperature":"sensor.test_gas_supply"},
        "fuel":{"kind":"lpg","basis":"LHV","billing_unit":"L","tariff":4.65,"currency":"RON","billing_kwh_per_unit":6.5}})
    gas=result["sources"][0]
    assert gas["fuel"]["tariff"]/gas["fuel"]["billing_kwh_per_unit"]==pytest.approx(4.65/6.5)
    assert gas["hub_source"]["activity_entity"]=="binary_sensor.test_burner"
    view=EntryView(hass,owner.entry_id)
    assert view.options["topology"]["sources"][0]["id"]==gas["id"]
    exported=(await call("catalog_export"))["content"]
    import json
    backup=json.loads(exported)
    backup["catalog"]["sources"][0]["name"]="Boiler restored"
    backup["catalog"]["sources"][0]["fuel"]["tariff"]=4.25
    content=json.dumps(backup)
    review=await call("catalog_restore",revision=result["revision"],content=content)
    assert review["count"]==2
    assert view.options["topology"]["sources"][0]["name"]==gas["name"]
    await call("catalog_restore",False,revision=result["revision"],content=content,confirmed=True,token="bad")
    restored=await call("catalog_restore",revision=result["revision"],content=content,confirmed=True,token=review["token"])
    result=restored["inventory"]
    assert result["sources"][0]["id"]==gas["id"]
    assert result["sources"][0]["name"]=="Boiler restored"
    assert result["sources"][0]["fuel"]["tariff"]==4.25
    await call("catalog_restore",False,revision="stale",content=content)
    review=await call("catalog_restore",revision=result["revision"],content=exported)
    result=(await call("catalog_restore",revision=result["revision"],content=exported,confirmed=True,token=review["token"]))["inventory"]
    assert result["sources"][0]==gas
    await call("source_save",False,revision="stale",payload={"name":"bad","source_type":"gas"})
    # Four distinct Midea prefixes in a named cascade, no guessed aggregate COP.
    for i in range(4):
        prefix=f"test_midea_{i}"
        hass.states.async_set(f"sensor.{prefix}_water_outlet_temperature","30",{"unit_of_measurement":"°C"})
        hass.states.async_set(f"select.{prefix}_operational_mode","Heat")
        result=await call("source_save",revision=result["revision"],payload={"name":f"PDC {i+1}",
            "source_type":"heat_pump","profile":"midea","prefix":prefix,"cascade_group":"A",
            "cascade_role":"leader" if i==0 else "member","bindings":{"supply_temperature":f"sensor.{prefix}_water_outlet_temperature"}})
    assert len(result["sources"])==5
    await call("source_save",False,revision=result["revision"],payload={"name":"Duplicate","source_type":"heat_pump","profile":"midea","prefix":"test_midea_0"})
    hass.states.async_set("binary_sensor.test_ibh","off")
    result=await call("source_save",revision=result["revision"],payload={"name":"IBH","source_type":"electric","profile":"generic","parent_id":result["sources"][1]["id"],"subtype":"ibh","activity_entity":"binary_sensor.test_ibh"})
    assert len(result["sources"])==6
    assert result["sources"][-1]["hub_source"]["subtype"]=="ibh"
    assert view.options["topology"]["sources"]==result["sources"]
    await bridge.reset_configuration(hass,owner,"archive")
    assert len(view.options["topology"]["sources"])==6
    assert all(not x["zone_ids"] for x in view.options["topology"]["sources"])
    assert view.options["topology"]["sources"][0]["fuel"]==gas["fuel"]
    await hass.config_entries.async_unload(owner.entry_id)
    await hass.async_block_till_done()


async def test_source_controls_are_explicit_and_scoped(hass,hass_ws_client,enable_custom_integrations):
    owner=MockConfigEntry(domain="hyundai_controller",title="Termic Hub",data={"prefix":"","source_mode":"universal"},options={})
    owner.add_to_hass(hass)
    hass.states.async_set("number.test_boiler_target","35",{"min":25,"max":60,"step":1,"unit_of_measurement":"°C"})
    hass.states.async_set("switch.test_weather","off")
    calls=[]
    async def set_value(call):
        calls.append(dict(call.data))
        hass.states.async_set(call.data["entity_id"],str(call.data["value"]),{"min":25,"max":60,"step":1,"unit_of_measurement":"°C"})
    hass.services.async_register("number","set_value",set_value)
    assert await async_setup_component(hass,"hyundai_controller",{})
    await hass.async_block_till_done()
    client=await hass_ws_client(hass)
    seq=0
    async def call(command,success=True,**payload):
        nonlocal seq
        seq+=1
        await client.send_json({"id":seq,"type":"hyundai_controller/"+command,"entry_id":owner.entry_id,**payload})
        r=await client.receive_json()
        assert r["success"] is success,r
        return r.get("result")
    result=await call("source_inventory")
    result=await call("source_save",revision=result["revision"],payload={"name":"Test boiler","source_type":"gas","profile":"generic","control_enabled":True,"controls":{"target":"number.test_boiler_target","weather":"switch.test_weather"}})
    sid=result["sources"][0]["id"]
    assert calls==[]
    assert result["controls"][sid]["target"]["value"]==35
    base={"source_id":sid,"revision":result["revision"],"role":"target","expected":35,"confirmed":True}
    await call("source_command",False,**{**base,"value":65})
    await call("source_command",False,**{**base,"value":36,"expected":34})
    await call("source_command",False,**{**base,"value":36,"confirmed":False})
    hass.states.async_set("switch.test_weather","on")
    await call("source_command",False,**{**base,"value":36})
    hass.states.async_set("switch.test_weather","off")
    assert calls==[]
    r=await call("source_command",**{**base,"value":36})
    assert r["confirmed"] and calls==[{"entity_id":"number.test_boiler_target","value":36}]
    await call("source_command",False,**{**base,"role":"unknown","value":37})
    await call("source_remove",revision=result["revision"],source_id=sid,confirmed=True)
    assert len(calls)==1
    await hass.config_entries.async_unload(owner.entry_id)
    await hass.async_block_till_done()


def test_activity_and_cascade_coverage_never_invent_data():
    from custom_components.hyundai_controller.source_observations import update_activity,cascade_totals
    records={}
    for t,state in [(100,False),(130,True),(160,True),(500,True),(530,None),(560,True)]:
        update_activity(records,"a","binary_sensor.a",state,130 if state else 100,t,"2026-12-08")
    assert records["a"]["observed_starts"]==1
    assert records["a"]["on_seconds"]==30
    sources=[{"id":s,"source_type":"heat_pump","hub_source":{"cascade_group":"A"},"power_boundary_confirmed":True,"energy_boundary_confirmed":True} for s in ("a","b")]
    topology={"sources":sources}
    readings=[{"group":"sources","owner_id":s,"role":r,"entity_id":s+"_"+r,"value":v,"status":"reported","timestamp":100} for s in ("a","b") for r,v in (("electrical_power",1000),("thermal_power",3000))]
    result=cascade_totals(topology,readings,{},{"a":{"active":True}})["A"]
    assert result["electrical_w"]==2000 and result["thermal_w"]==6000
    assert result["instant_ratio"]==3 and result["daily_electric_kwh"] is None
    assert result["active"]==1 and result["unknown"]==1
    readings[-1]["entity_id"]=readings[1]["entity_id"]
    assert cascade_totals(topology,readings,{}, {})["A"]["thermal_w"] is None


async def test_auxiliary_devices_and_mixed_emitters(hass,hass_ws_client,enable_custom_integrations):
    from custom_components.hyundai_controller.thermelyvo_engine.embedded_entry import EntryView
    from custom_components.hyundai_controller.thermelyvo_engine.advanced_config import apply
    from custom_components.hyundai_controller.thermelyvo_engine.curve_gate import floor_compatible
    from custom_components.hyundai_controller.installation_devices import apply as device_apply
    import pytest
    owner=MockConfigEntry(domain="hyundai_controller",title="Termic Hub",data={"prefix":"","source_mode":"universal"},options={})
    owner.add_to_hass(hass)
    hass.states.async_set("sensor.pv_power","1500",{"unit_of_measurement":"W"})
    hass.states.async_set("sensor.buffer_top","39",{"unit_of_measurement":"°C"})
    assert await async_setup_component(hass,"hyundai_controller",{})
    await hass.async_block_till_done()
    client=await hass_ws_client(hass)
    async def call(i,typ,**kw):
        await client.send_json({"id":i,"type":"hyundai_controller/"+typ,"entry_id":owner.entry_id,**kw})
        result=await client.receive_json()
        assert result["success"],result
        return result["result"]
    result=await call(1,"source_inventory")
    result=await call(2,"device_save",revision=result["revision"],payload={"kind":"pv","name":"PV","bindings":{"power":"sensor.pv_power"}})
    assert result["devices"][0]["readings"]["power"]["value"]==1500
    result=await call(3,"device_save",revision=result["revision"],payload={"kind":"buffer","name":"Buffer","bindings":{"top_temperature":"sensor.buffer_top"}})
    view=EntryView(hass,owner.entry_id)
    assert len(view.options["topology"]["hub_devices"])==2
    with pytest.raises(ValueError):
        device_apply(hass,view.options["topology"],{"kind":"buffer","name":"Invalid","bindings":{"top_temperature":"sensor.pv_power"}})
    topology=empty_topology()
    topology,floor=add_item(topology,"floors","Floor")
    topology,zone=add_item(topology,"zones","Zone",operating_mode="weather",circuit_control="manual")
    topology,room=add_item(topology,"rooms","Room",floor_id=floor,heating_target_c=22)
    topology,manifold=add_item(topology,"manifolds","Manifold",floor_id=floor,zone_id=zone)
    topology,_=add_item(topology,"circuits","Loop",manifold_id=manifold,room_id=room,position=1)
    assert floor_compatible(topology,zone)
    topology=apply(hass,topology,"advanced_emitters",{"id":room,"emitters":["floor_water","radiator"]})
    assert not floor_compatible(topology,zone)
    await bridge.reset_configuration(hass,owner,"archive")
    assert len(view.options["topology"]["hub_devices"])==2
    await hass.config_entries.async_unload(owner.entry_id)
    await hass.async_block_till_done()


async def test_midea_zone2_limits_and_dhw_targets(hass):
    from custom_components.hyundai_controller.source_control import describe,validate_value
    import pytest
    prefix="test_midea"
    source={"id":"p","hub_source":{"profile":"midea","prefix":prefix,"control_enabled":True}}
    hass.states.async_set(f"select.{prefix}_operational_mode","Heat",{"options":["Heat","Cool","Auto"]})
    hass.states.async_set(f"switch.{prefix}_weather_compensation_zone_2","off")
    hass.states.async_set(f"number.{prefix}_set_water_temperature_t1s_zone_2","34",{"min":20,"max":60,"step":1,"unit_of_measurement":"°C"})
    hass.states.async_set(f"number.{prefix}_set_dhw_tank_temperature_t5s","48",{"min":35,"max":60,"step":1,"unit_of_measurement":"°C"})
    assert describe(hass,source)["zone2_target"]["reason"]=="missing_water_limits"
    hass.states.async_set(f"sensor.{prefix}_temperature_lower_limit_of_t1s_heating_zone_2","25.5")
    hass.states.async_set(f"sensor.{prefix}_temperature_upper_limit_of_t1s_heating_zone_2","44.5")
    cap=describe(hass,source)["zone2_target"]
    assert cap["minimum"]==26 and cap["maximum"]==44 and cap["reason"] is None
    validate_value(cap,44)
    with pytest.raises(ValueError):validate_value(cap,45)
    assert describe(hass,source)["dhw_target"]["value"]==48


async def test_midea_association_preserves_existing_source_identity(hass):
    import pytest
    from custom_components.hyundai_controller.source_inventory import apply, matching_sources
    from custom_components.hyundai_controller.thermelyvo_engine.topology import empty_topology
    prefix="test_existing_pump"
    supply=f"sensor.{prefix}_water_outlet_temperature"
    compressor=f"binary_sensor.{prefix}_compressor_running"
    hass.states.async_set(supply,"30",{"unit_of_measurement":"°C"})
    hass.states.async_set(compressor,"on")
    hass.states.async_set(f"select.{prefix}_operational_mode","Heat")
    t=apply(hass,empty_topology(),{"name":"Existing heat pump","source_type":"heat_pump",
        "bindings":{"supply_temperature":supply,"compressor":compressor}})
    sid=t["sources"][0]["id"]
    assert matching_sources(t,prefix)==[{"id":sid,"name":"Existing heat pump",
        "roles":["compressor","supply_temperature"],"linked":False,"strong":True}]
    candidate={"name":"Midea","source_type":"heat_pump","profile":"midea","prefix":prefix}
    with pytest.raises(ValueError,match="associate_existing_source"):
        apply(hass,t,candidate)
    t=apply(hass,t,{"id":sid,"name":"Existing heat pump","source_type":"heat_pump",
        "control_enabled":True,"controls":{"mode":f"select.{prefix}_operational_mode"}})
    linked=apply(hass,t,{**candidate,"id":sid,"name":"Existing heat pump"})
    assert len(linked["sources"])==1
    assert linked["sources"][0]["id"]==sid
    assert linked["telemetry"]==t["telemetry"]
    assert linked["sources"][0]["hub_source"]["control_enabled"] is False
    assert matching_sources(linked,prefix)[0]["linked"] is True
    # A single common supply sensor alone is only a possible association.
    weak=apply(hass,empty_topology(),{"name":"Shared supply","source_type":"heat_pump",
        "bindings":{"supply_temperature":supply}})
    assert matching_sources(weak,prefix)[0]["strong"] is False
    assert len(apply(hass,weak,candidate)["sources"])==2


async def test_legacy_boiler_association_and_catalog_review(hass):
    import json
    import pytest
    from custom_components.hyundai_controller.source_inventory import apply, legacy_boilers
    from custom_components.hyundai_controller.catalog_backup import export, prepare
    from custom_components.hyundai_controller.thermelyvo_engine.topology import empty_topology
    root="test_ariston"
    supply=f"sensor.{root}_ch_flow_temp"
    ret=f"sensor.{root}_ch_return_temp"
    burner=f"binary_sensor.{root}_is_flame_on"
    hass.states.async_set(supply,"40",{"unit_of_measurement":"°C"})
    hass.states.async_set(ret,"35",{"unit_of_measurement":"°C"})
    hass.states.async_set(burner,"off")
    t=apply(hass,empty_topology(),{"name":"Existing boiler","source_type":"gas","bindings":{"burner":burner}})
    sid=t["sources"][0]["id"]
    candidate=legacy_boilers(hass,t)[0]
    assert candidate["existing_sources"][0]["id"]==sid
    assert candidate["existing_sources"][0]["strong"]
    with pytest.raises(ValueError,match="associate_existing_source"):
        apply(hass,t,{"name":"Duplicate","source_type":"gas","bindings":candidate["bindings"]})
    linked=apply(hass,t,{"id":sid,"name":"Existing boiler","source_type":"gas","bindings":candidate["bindings"]})
    assert linked["sources"][0]["id"]==sid
    assert len(linked["sources"])==1
    assert linked["sources"][0]["hub_source"]["control_enabled"] is False
    saved=export(linked,"entry","generation")
    changed=apply(hass,linked,{"id":sid,"name":"New name","source_type":"gas"})
    restored,review=prepare(changed,saved,"entry","generation","revision")
    assert restored==linked
    assert review["count"]==1
    assert prepare(changed,saved,"entry","generation","other")[1]["token"]!=review["token"]
    with pytest.raises(ValueError,match="different_installation"):
        prepare(changed,saved,"entry","new_generation","revision")
    bad=json.loads(saved)
    bad["catalog"]["sources"][0]["hub_source"]["control_enabled"]=True
    with pytest.raises(ValueError,match="unsupported_control"):
        prepare(changed,json.dumps(bad),"entry","generation","revision")
    bad=json.loads(saved)
    bad["catalog"]["sources"][0]["tariff"]=-10
    bad["catalog"]["sources"][0]["currency"]="RON"
    with pytest.raises(ValueError,match="unsupported_tariff_structure"):
        prepare(changed,json.dumps(bad),"entry","generation","revision")


def test_cascade_full_common_window_and_hydraulic_grid_context():
    import pytest
    from custom_components.hyundai_controller.source_observations import cascade_totals, simultaneous_activity
    from custom_components.hyundai_controller.installation_devices import summary
    sources=[{"id":s,"source_type":"heat_pump","hub_source":{"cascade_group":"A","cascade_role":"leader" if s=="a" else "member","cascade_strategy":"alternate"},"power_boundary_confirmed":True,"energy_boundary_confirmed":True} for s in ("a","b")]
    topology={"sources":sources}
    readings=[{"group":"sources","owner_id":s,"role":r,"entity_id":s+"_"+r,"value":1000,"status":"reported","timestamp":100} for s in ("a","b") for r in ("electrical_power","thermal_power","electrical_energy")]
    energy={s:{"daily":{"status":"complete","expected_seconds":600,"electric_kwh":electric,"modes":{"heating":{"seconds":600,"coverage":1,"thermal_kwh":heat,"electric_kwh":electric}}}} for s,electric,heat in (("a",1,3),("b",3,6))}
    result=cascade_totals(topology,readings,energy,{})["A"]
    assert result["daily_heating_cop"]==pytest.approx(9/4)
    assert result["leader_id"]=="a" and result["strategy"]=="alternate"
    assert result["control"]=="monitoring_only"
    a={"entity_id":"a","active":True,"timestamp":100};b={"entity_id":"b","active":True,"timestamp":102}
    assert simultaneous_activity(a,b) is True
    assert simultaneous_activity(a,{**b,"timestamp":120}) is None
    assert simultaneous_activity(a,{**b,"entity_id":"a"}) is None
    energy["b"]["daily"]["modes"]["heating"]["coverage"]=.5
    assert cascade_totals(topology,readings,energy,{})["A"]["daily_heating_cop"] is None
    def r(e,value,unit,t=100):return {"entity_id":e,"value":value,"unit":unit,"timestamp":t}
    devices=[{"id":"tank","kind":"dhw_tank","readings":{"target_temperature":r("target",50,"°C"),"temperature":r("actual",104,"°F")}},
             {"id":"grid","kind":"grid","readings":{"import_power":r("import",0,"W"),"export_power":r("export",1.5,"kW")}}]
    result=summary({},devices)
    assert result["hydraulic"]["tank"]["target_gap_c"]==pytest.approx(10)
    assert result["grid"]["export_w"]==1500 and result["grid"]["advisory_only"]
    devices[1]["readings"]["export_power"]["timestamp"]=200
    assert summary({},devices)["grid"]["export_w"] is None
    devices.extend([{"id":"pv","kind":"pv","readings":{"power":r("pv",2.5,"kW")}},{"id":"battery","kind":"battery","readings":{"soc":r("soc",50,"%")}}])
    assert summary({},devices)["energy_context"]=={"pv_w":2500,"battery_soc":50}


async def test_heater_activity_and_declared_cascade_strategy(hass):
    from homeassistant.util import dt as dt_util
    from custom_components.hyundai_controller.source_observations import signal
    from custom_components.hyundai_controller.source_inventory import apply
    from custom_components.hyundai_controller.thermelyvo_engine.topology import empty_topology
    hass.states.async_set("binary_sensor.heater_stage","on")
    t=apply(hass,empty_topology(),{"name":"Heater","source_type":"electric","subtype":"ibh","bindings":{"pump":"binary_sensor.heater_stage"}})
    assert signal(hass,t,t["sources"][0],dt_util.utcnow().timestamp())[1] is None
    t=apply(hass,t,{"id":t["sources"][0]["id"],"name":"Heater","source_type":"electric","activity_entity":"binary_sensor.heater_stage"})
    assert signal(hass,t,t["sources"][0],dt_util.utcnow().timestamp())[1] is True
    t=apply(hass,t,{"name":"PDC","source_type":"heat_pump","cascade_group":"A","cascade_role":"leader","cascade_strategy":"alternate"})
    assert t["sources"][-1]["hub_source"]["cascade_strategy"]=="alternate"


async def test_current_tariffs_and_zone_scenarios(hass):
    from datetime import datetime, timezone, timedelta
    import pytest
    from homeassistant.util import dt as dt_util
    from custom_components.hyundai_controller.source_inventory import apply
    from custom_components.hyundai_controller.tariff_scenarios import current, overview, export_scenarios
    from custom_components.hyundai_controller.thermelyvo_engine.topology import empty_topology, add_item
    hass.config.time_zone="Europe/Bucharest"
    t,zone=add_item(empty_topology(),"zones","Test zone")
    t=apply(hass,t,{"name":"PDC","source_type":"heat_pump","zone_ids":[zone],"scenario_cop":3,
        "tariff_plan":{"mode":"day_night","currency":"RON","day_start":"07:00","night_start":"23:00","day_price":1.2,"night_price":.6}})
    hp=t["sources"][0]
    assert hp["tariff"] is None
    assert current(hass,hp,datetime(2026,12,8,6,tzinfo=timezone.utc))["price"]==1.2
    assert current(hass,hp,datetime(2026,12,8,0,tzinfo=timezone.utc))["price"]==.6
    hass.states.async_set("sensor.test_spot_price","900",{"unit_of_measurement":"RON/MWh"})
    t=apply(hass,t,{"name":"Electric","source_type":"electric","zone_ids":[zone],"scenario_cop":1,
        "tariff_plan":{"mode":"dynamic","currency":"RON","entity_id":"sensor.test_spot_price"}})
    electric=t["sources"][1]
    assert current(hass,electric)["price"]==pytest.approx(.9)
    t=apply(hass,t,{"id":electric["id"],"name":"Electric","source_type":"electric","export_price":{"price":.3,"currency":"RON"}})
    grid={"grid":{"status":"measured","import_w":0,"export_w":1200}}
    scenarios=overview(hass,t,grid)["export_scenarios"]
    assert scenarios[electric["id"]]["difference_per_kwh"]==pytest.approx(.6)
    assert export_scenarios(t,overview(hass,t)["tariffs"],{"grid":{"status":"measured","import_w":50,"export_w":1200}})=={}
    assert current(hass,electric,dt_util.utcnow()+timedelta(minutes=20))["status"]=="stale"
    result=overview(hass,t)
    assert result["comparisons"][0]["sources"][0]["id"]==hp["id"]
    assert current(hass,{**electric,"tariff":1})["status"]=="conflicting_fixed_tariff"
    hass.states.async_set("sensor.test_spot_price","-100",{"unit_of_measurement":"RON/MWh"})
    assert current(hass,electric)["price"]==pytest.approx(-.1)
    assert electric["id"] not in overview(hass,t)["costs"]
    with pytest.raises(ValueError,match="invalid_price_unit"):
        apply(hass,t,{"name":"Invalid","source_type":"electric","tariff_plan":{"mode":"dynamic","currency":"EUR","entity_id":"sensor.test_spot_price"}})


async def test_unintegrated_source_cannot_issue_commands_and_edit_preserves_metadata(hass):
    import pytest
    from custom_components.hyundai_controller.source_inventory import apply
    from custom_components.hyundai_controller.source_control import describe
    from custom_components.hyundai_controller.thermelyvo_engine.topology import empty_topology
    hass.states.async_set("switch.test_heat","off")
    t=apply(hass,empty_topology(),{"name":"Manual source","source_type":"unintegrated","manufacturer":"Test","model":"X","capacity_kw":5})
    sid=t["sources"][0]["id"]
    edited=apply(hass,t,{"id":sid,"name":"Renamed","source_type":"unintegrated"})
    assert edited["sources"][0]["hub_source"]==t["sources"][0]["hub_source"]
    with pytest.raises(ValueError,match="unintegrated_control_forbidden"):
        apply(hass,t,{"id":sid,"name":"Manual source","source_type":"unintegrated","control_enabled":True,"controls":{"heating":"switch.test_heat"}})
    assert describe(hass,{"source_type":"unintegrated","hub_source":{"control_enabled":True,"controls":{"heating":"switch.test_heat"}}})=={}
    with pytest.raises(ValueError,match="invalid_device_reference"):
        apply(hass,empty_topology(),{"name":"Gas","source_type":"gas","device_id":"nonexistent"})
    t=apply(hass,empty_topology(),{"name":"PDC","source_type":"heat_pump","cascade_group":"A","cascade_role":"leader","cascade_strategy":"parallel"})
    edited=apply(hass,t,{"id":t["sources"][0]["id"],"name":"PDC renamed","source_type":"heat_pump"})
    assert edited["sources"][0]["hub_source"]==t["sources"][0]["hub_source"]


async def test_registry_identity_association_with_real_registry(hass):
    import pytest
    from homeassistant.helpers import device_registry as dr, entity_registry as er
    from custom_components.hyundai_controller.source_inventory import apply, registry_devices, registry_entities
    from custom_components.hyundai_controller.thermelyvo_engine.topology import empty_topology
    entry=MockConfigEntry(domain="test_boiler",title="Test boiler")
    entry.add_to_hass(hass)
    device=dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id,identifiers={("test_boiler","dedicated")},name="Boiler",manufacturer="Test",model="X")
    reg=er.async_get(hass).async_get_or_create("sensor","test_boiler","temperature",device_id=device.id,config_entry=entry,suggested_object_id="boiler_temperature")
    assert any(e["entity_id"]==reg.entity_id and "supply_temperature" in e["roles"] for e in registry_entities(hass))
    assert device.id in {d["id"] for d in registry_devices(hass)}
    t=apply(hass,empty_topology(),{"name":"Boiler","source_type":"gas","device_id":device.id})
    sid=t["sources"][0]["id"]
    assert registry_devices(hass,t)[0]["existing_sources"]==[{"id":sid,"name":"Boiler"}]
    with pytest.raises(ValueError,match="associate_existing_source"):
        apply(hass,t,{"name":"Duplicate","source_type":"gas","device_id":device.id})
    with pytest.raises(ValueError,match="physical_identity_changed"):
        apply(hass,t,{"id":sid,"name":"Boiler","source_type":"gas","device_id":None})
    assert apply(hass,t,{"id":sid,"name":"New name","source_type":"gas"})["sources"][0]["hub_source"]["device_id"]==device.id


async def test_explicit_legacy_migration_preserves_existing_and_original_options(hass):
    from types import SimpleNamespace
    from custom_components.hyundai_controller.legacy_migration import prepare
    from custom_components.hyundai_controller.thermelyvo_engine.topology import empty_topology,add_item
    from custom_components.hyundai_controller.source_inventory import apply
    from copy import deepcopy
    p="legacy_midea"
    hass.states.async_set(f"sensor.{p}_water_outlet_temperature","30",{"unit_of_measurement":"°C"})
    hass.states.async_set(f"sensor.{p}_water_inlet_temperature","25",{"unit_of_measurement":"°C"})
    hass.states.async_set(f"select.{p}_operational_mode","Heat")
    hass.states.async_set("sensor.old_room","22",{"unit_of_measurement":"°C"})
    owner=SimpleNamespace(data={"prefix":p},options={"pump_name":"Original","temperatures":{"sensor.old_room":"Room"},"room_config":{"sensor.old_room":{"target":22,"circuits":{"1":.9}}}})
    original=deepcopy(owner.options)
    t,floor=add_item(empty_topology(),"floors","Ground")
    t=apply(hass,t,{"name":"Existing","source_type":"heat_pump","bindings":{"supply_temperature":f"sensor.{p}_water_outlet_temperature","return_temperature":f"sensor.{p}_water_inlet_temperature"}})
    sid=t["sources"][0]["id"]
    result,review=prepare(hass,owner,t,"revision",floor)
    assert review["count"]==2
    assert prepare(hass,owner,t,"revision",floor)[1]["token"]==review["token"]
    assert result["sources"][0]["id"]==sid and len(result["sources"])==1
    assert result["sources"][0]["hub_source"]["prefix"]==p
    assert result["sources"][0]["hub_source"]["control_enabled"] is False
    assert result["rooms"][0]["heating_target_c"]==22
    assert result["bindings"][0]["entity_id"]=="sensor.old_room"
    assert owner.options==original and not t["rooms"]
    assert prepare(hass,owner,result,"next",floor)[1]["count"]==0
    result,zone=add_item(result,"zones","Heating")
    result,manifold=add_item(result,"manifolds","AHS manifold",floor_id=floor,zone_id=zone)
    result,_=add_item(result,"circuits","1",manifold_id=manifold,position=1)
    transferred,review=prepare(hass,owner,result,"next",floor,manifold)
    assert review["count"]==1
    assert transferred["circuits"][0]["room_id"]==transferred["rooms"][0]["id"]
    assert transferred["circuits"][0]["hub_legacy_flow_lmin"]==.9
    assert prepare(hass,owner,transferred,"next",floor,manifold)[1]["count"]==0


async def test_portable_full_topology_import_validates_and_recreates_identity(hass):
    import pytest
    from custom_components.hyundai_controller.portable_configuration import export,prepare
    from custom_components.hyundai_controller.thermelyvo_engine.topology import empty_topology,add_item
    from custom_components.hyundai_controller.source_inventory import apply
    hass.states.async_set("sensor.old_room","22",{"unit_of_measurement":"°C"})
    hass.states.async_set("sensor.new_room","23",{"unit_of_measurement":"°C"})
    hass.states.async_set("switch.boiler","off")
    t,floor=add_item(empty_topology(),"floors","Ground")
    t,zone=add_item(t,"zones","Heating")
    t,room=add_item(t,"rooms","Living",floor_id=floor,heating_target_c=22)
    t,_=add_item(t,"bindings","Room sensor",room_id=room,entity_id="sensor.old_room")
    t=apply(hass,t,{"name":"Gas","source_type":"gas","zone_ids":[zone],"control_enabled":True,"controls":{"heating":"switch.boiler"}})
    content=export(t)
    mapping={"entities":{"sensor.old_room":"sensor.new_room"}}
    imported,review=prepare(hass,t,content,mapping,"revision")
    assert imported["sources"][0]["id"]!=t["sources"][0]["id"]
    assert imported["sources"][0]["zone_ids"]==[imported["zones"][0]["id"]]
    assert imported["bindings"][0]["room_id"]==imported["rooms"][0]["id"]
    assert imported["bindings"][0]["entity_id"]=="sensor.new_room"
    assert imported["sources"][0]["hub_source"]["control_enabled"] is False
    assert review["token"]==prepare(hass,t,content,mapping,"revision")[1]["token"]
    assert t["sources"][0]["hub_source"]["control_enabled"] is True
    with pytest.raises(ValueError,match="missing_entity"):
        prepare(hass,t,content,{"entities":{"sensor.old_room":"sensor.missing"}},"revision")
    with pytest.raises(ValueError,match="unused_remapping"):
        prepare(hass,t,content,{"entities":{"sensor.unused":"sensor.new_room"}},"revision")


async def test_native_cascade_master_commands_are_explicit_and_scoped(hass):
    import pytest
    from custom_components.hyundai_controller.source_inventory import apply
    from custom_components.hyundai_controller.cascade_control import capabilities,execute
    from custom_components.hyundai_controller.thermelyvo_engine.topology import empty_topology
    hass.states.async_set("select.test_cascade","Manual",{"options":["Manual","Auto"]})
    hass.states.async_set("number.test_cascade_units","1",{"min":1,"max":8,"step":1})
    t=apply(hass,empty_topology(),{"name":"PDC A","source_type":"heat_pump","cascade_group":"A","cascade_role":"leader","cascade_controller":{"reference":"Synthetic documented master","enabled":True,"bindings":{"strategy":"select.test_cascade","requested_units":"number.test_cascade_units"},"strategy_options":{"manual":"Manual","cascade":"Auto"}}})
    leader=t["sources"][0]
    assert capabilities(hass,t,leader)=={}
    for i in range(3):t=apply(hass,t,{"name":f"PDC {i}","source_type":"heat_pump","cascade_group":"A"})
    leader=t["sources"][0]
    caps=capabilities(hass,t,leader)
    assert caps["requested_units"]["maximum"]==4
    calls=[]
    async def set_option(call):
        calls.append(call.data["option"])
        hass.states.async_set("select.test_cascade",call.data["option"],{"options":["Manual","Auto"]})
    hass.services.async_register("select","select_option",set_option)
    with pytest.raises(ValueError,match="state_changed"):
        await execute(hass,t,leader,"strategy","Auto","Wrong")
    with pytest.raises(ValueError,match="invalid_range_or_step"):
        await execute(hass,t,leader,"requested_units",5,1)
    assert not calls
    assert (await execute(hass,t,leader,"strategy","Auto","Manual"))["confirmed"]
    assert calls==["Auto"]
    with pytest.raises(ValueError,match="shared_control|shared_cascade_control"):
        apply(hass,t,{"name":"Other","source_type":"heat_pump","control_enabled":True,"controls":{"mode":"select.test_cascade"}})


async def test_full_configuration_restore_ws_archives_and_rejects_bad_token(hass,hass_ws_client,enable_custom_integrations):
    from custom_components.hyundai_controller.thermelyvo_engine.embedded_entry import EntryView
    from custom_components.hyundai_controller.thermelyvo_engine.storage_identity import generation
    import json
    owner=MockConfigEntry(domain="hyundai_controller",title="Termic Hub",data={"prefix":"","source_mode":"universal"},options={})
    owner.add_to_hass(hass)
    assert await async_setup_component(hass,"hyundai_controller",{})
    await hass.async_block_till_done()
    client=await hass_ws_client(hass)
    seq=0
    async def call(command,success=True,**payload):
        nonlocal seq
        seq+=1
        await client.send_json({"id":seq,"type":"hyundai_controller/"+command,"entry_id":owner.entry_id,**payload})
        response=await client.receive_json()
        assert response["success"] is success,response
        return response.get("result")
    inv=await call("source_inventory")
    inv=await call("source_save",revision=inv["revision"],payload={"name":"Test gas","source_type":"gas"})
    view=EntryView(hass,owner.entry_id)
    prior=view.options["topology"]
    old_id=prior["sources"][0]["id"]
    old_gen=generation(view)
    backup=(await call("configuration_export"))["content"]
    args={"revision":inv["revision"],"content":backup,"mapping":{}}
    review=await call("configuration_restore",**args)
    assert view.options["topology"]==prior and review["counts"]["sources"]==1
    await call("configuration_restore",False,**args,confirmed=True,token="bad")
    assert generation(view)==old_gen
    result=await call("configuration_restore",**args,confirmed=True,token=review["token"])
    assert result["history_preserved"] and generation(view)!=old_gen
    assert result["inventory"]["sources"][0]["id"]!=old_id
    archives=await call("thermelyvo_archives")
    assert any(a["id"]==result["archive_id"] for a in archives)
    archived=await call("thermelyvo_archive_export",archive_id=result["archive_id"],kind="configuration")
    assert archived["options"]["topology"]==prior
    await call("configuration_restore",False,**args,confirmed=True,token=review["token"])
    await hass.config_entries.async_unload(owner.entry_id)
    await hass.async_block_till_done()


def test_auxiliary_counter_history_rejects_resets_gaps_and_unpriced_intervals():
    from datetime import timezone
    from custom_components.hyundai_controller.auxiliary_history import update_counter,summary
    records={}
    rate={"price":1.2,"currency":"RON"}
    def sample(ts,v):return {"stamp":ts,"value":v,"unit":"kWh","entity_id":"sensor.stage"}
    update_counter(records,"stage",sample(60,10),timezone.utc,rate)
    update_counter(records,"stage",sample(90,10.05),timezone.utc,rate)
    update_counter(records,"stage",sample(120,1),timezone.utc,rate)
    update_counter(records,"stage",sample(240,1.3),timezone.utc,rate)
    update_counter(records,"stage",sample(270,1.4),timezone.utc,None)
    import pytest
    day=summary(records,"stage","1970-01-01")["today"]
    assert day["kwh"]==pytest.approx(.15)
    assert day["costs"]["RON"]==pytest.approx(.06)
    assert day["priced_kwh"]==pytest.approx(.05)
    assert day["seconds"]==60


async def test_auxiliary_native_controller_explicit_limits_and_readback(hass):
    import pytest
    from custom_components.hyundai_controller.installation_devices import apply
    from custom_components.hyundai_controller.auxiliary_control import capabilities,execute
    from custom_components.hyundai_controller.thermelyvo_engine.topology import empty_topology
    hass.states.async_set("number.dhw_controller","45",{"min":30,"max":70,"step":1,"unit_of_measurement":"°C"})
    config={"reference":"Synthetic tank controller","enabled":True,"bindings":{"target":"number.dhw_controller"},"options":{},"limits":{"target":{"minimum":40,"maximum":50,"unit":"°C"}}}
    t=apply(hass,empty_topology(),{"name":"Tank","kind":"dhw_tank","controller":config})
    d=t["hub_devices"][0]
    assert capabilities(hass,t,d)["target"]["maximum"]==50
    calls=[]
    async def set_value(call):
        calls.append(call.data["value"])
        hass.states.async_set("number.dhw_controller",str(call.data["value"]),{"min":30,"max":70,"step":1,"unit_of_measurement":"°C"})
    hass.services.async_register("number","set_value",set_value)
    with pytest.raises(ValueError,match="invalid_range_or_step"):await execute(hass,t,d,"target",60,45)
    with pytest.raises(ValueError,match="state_changed"):await execute(hass,t,d,"target",46,44)
    assert calls==[]
    assert (await execute(hass,t,d,"target",46,45))["confirmed"]
    assert calls==[46]
    with pytest.raises(ValueError,match="shared_auxiliary_control"):apply(hass,t,{"name":"Duplicate","kind":"dhw_tank","controller":config})


def test_solar_advice_respects_comfort_battery_and_economic_guard():
    from custom_components.hyundai_controller.solar_advice import assess
    from custom_components.hyundai_controller.thermelyvo_engine.topology import empty_topology,add_item
    t,f=add_item(empty_topology(),"floors","Ground")
    t,z=add_item(t,"zones","Heat")
    t,r=add_item(t,"rooms","Room",floor_id=f,heating_target_c=22)
    t,m=add_item(t,"manifolds","M",floor_id=f,zone_id=z)
    t,_=add_item(t,"circuits","Loop",manifold_id=m,room_id=r,position=1)
    t,sid=add_item(t,"sources","HP",source_type="heat_pump",zone_ids=[z])
    source=t["sources"][0];source["hub_solar_plan"]={"additional_w":500,"reserve_w":100,"min_soc":40};source["mode_binding"]={"entity_id":"sensor.mode","mapping":{"Heat":"heating"}}
    def reading(e,v,u="W"):return {"entity_id":e,"value":v,"unit":u,"timestamp":100}
    devices=[{"kind":"grid","readings":{"import_power":reading("i",0),"export_power":reading("e",1000)}},{"kind":"pv","readings":{"power":reading("p",2000)}},{"kind":"battery","readings":{"soc":reading("soc",70,"%"),"discharge_power":reading("d",0)}}]
    rooms={r:{"readings":[{"status":"reported","age_seconds":5}],"heating":{"status":"cold"}}}
    economics={"export_scenarios":{sid:{"difference_per_kwh":.6,"currency":"RON"}}}
    assert assess(t,source,devices,rooms,economics,100)["available_w"]==900
    assert assess(t,source,devices,rooms,economics,100)["status"]=="opportunity"
    devices[-1]["readings"]["discharge_power"]["value"]=100
    assert assess(t,source,devices,rooms,economics,100)["status"]=="battery_protection"
    rooms[r]["heating"]["status"]="warm"
    assert assess(t,source,devices,rooms,economics,100)["status"]=="comfort_limit"


async def test_interval_tariffs_do_not_reprice_or_cross_schedule_boundaries(hass):
    from datetime import datetime,timezone,date
    from custom_components.hyundai_controller.tariff_scenarios import interval_rate
    from custom_components.hyundai_controller.auxiliary_history import update_counter,periods
    import pytest
    hass.config.time_zone="Europe/Bucharest"
    s={"hub_tariff":{"mode":"day_night","currency":"RON","day_start":"07:00","night_start":"23:00","day_price":1.2,"night_price":.6}}
    start=datetime(2026,12,8,4,59,30,tzinfo=timezone.utc).timestamp()
    records={}
    def add(ts,value):
        sample={"stamp":ts,"value":value,"unit":"kWh","entity_id":"sensor.test_meter"}
        update_counter(records,"s",sample,timezone.utc,interval_rate(hass,s,ts,datetime.fromtimestamp(ts,timezone.utc)))
    add(start,10);add(start+30,10.1);add(start+60,10.2)
    d=periods(records,"s",date(2026,12,8))["daily"]
    assert d["kwh"]==pytest.approx(.2)
    assert d["priced_kwh"]==pytest.approx(.1)
    assert d["costs"]["RON"]==pytest.approx(.12)
    assert d["coverage_of_observed"]==.5


def test_source_cost_stream_isolated_when_meter_changes():
    from datetime import timezone
    from custom_components.hyundai_controller.auxiliary_history import source_counter_key,select_counter,update_counter,summary
    records={}
    a=source_counter_key("s","sensor.a","kWh",timezone.utc)
    b=source_counter_key("s","sensor.b","kWh",timezone.utc)
    def sample(e,ts,v):return {"entity_id":e,"unit":"kWh","stamp":ts,"value":v}
    update_counter(records,a,sample("sensor.a",60,10),timezone.utc)
    update_counter(records,a,sample("sensor.a",90,11),timezone.utc)
    select_counter(records,"s",b)
    update_counter(records,b,sample("sensor.b",120,50),timezone.utc)
    assert summary(records,b,"1970-01-01")["today"] is None
    assert summary(records,a,"1970-01-01")["today"]["kwh"]==1
    select_counter(records,"s",a)
    update_counter(records,a,sample("sensor.a",150,12),timezone.utc)
    assert summary(records,a,"1970-01-01")["today"]["kwh"]==1


def test_universal_emitter_balance_gates_and_reference_scenarios():
    import pytest
    from custom_components.hyundai_controller.thermelyvo_engine.universal_emitters import analyze,reference_output
    from custom_components.hyundai_controller.thermelyvo_engine.topology import empty_topology,add_item
    t,f=add_item(empty_topology(),"floors","Ground");t,z=add_item(t,"zones","Heat")
    t,r1=add_item(t,"rooms","R1",floor_id=f,heating_target_c=22)
    t,r2=add_item(t,"rooms","R2",floor_id=f,heating_target_c=22)
    t,_=add_item(t,"bindings","R1",room_id=r1,entity_id="sensor.r1")
    t,_=add_item(t,"bindings","R2",room_id=r2,entity_id="sensor.r2")
    t,_=add_item(t,"sources","HP",source_type="heat_pump",zone_ids=[z])
    t["outdoor_entity_id"]="sensor.outside"
    for r,k in zip(t["rooms"],["radiator","fan_coil"]):
        r["hub_emitters"]=[k];r["hub_terminal"]={"zone_id":z,"profiles":{k:{}},"reference":""}
    now=172800
    series={r1:{str(s):21 for s in range(0,now,300)},r2:{str(s):23 for s in range(0,now,300)},"__outdoor__":{str(s):5 for s in range(0,now,300)}}
    assert analyze(t,series,now,0)[r1]["status"]=="review_local_delivery"
    assert analyze(t,series,now,0)[r1]["direction"]=="increase"
    assert analyze(t,series,now,now-86400)[r1]["status"]=="collecting_48h"
    series[r2]={str(s):21 for s in range(0,now,300)}
    assert analyze(t,series,now,now-86400)[r1]["common_supply_candidate"]
    assert analyze(t,series,now,now-86400)[r1]["direction"]=="raise"
    assert analyze(t,series,now,now-3600)[r1]["status"]=="collecting"
    a={"supply":(50,100,"sensor.a"),"return":(40,100,"sensor.b")}
    p={"rated_w":1000,"rated_delta_c":25,"exponent":1.3}
    assert reference_output("radiator",p,20,a)["reference_w"]==pytest.approx(1000)
    fc={"low_delta_c":20,"high_delta_c":30,"low_w":1000,"high_w":2000,"fan_setting":"high"}
    assert reference_output("fan_coil",fc,20,{**a,"fan_state":("high",100,"sensor.f")})["reference_w"]==1500
    assert reference_output("fan_coil",fc,20,{**a,"fan_state":("low",100,"sensor.f")}) is None
    assert reference_output("wall_radiant",{"area_m2":10,"coefficient_w_m2k":5},20,{"surface":(25,100,"sensor.surface")})["reference_w"]==250
    assert reference_output("floor_electric",{"rated_w":1000},20,{"electric_power":(300,100,"sensor.power")})["electric_w"]==300


async def test_shared_tariff_configuration_is_bidirectional(hass):
    from custom_components.hyundai_controller.source_inventory import apply
    from custom_components.hyundai_controller.thermelyvo_engine.advanced_config import apply as advanced_apply
    from custom_components.hyundai_controller.thermelyvo_engine.topology import empty_topology
    from custom_components.hyundai_controller.tariff_scenarios import current
    from custom_components.hyundai_controller.thermelyvo_engine.source_settings import set_source_settings
    hass.config.time_zone="Europe/Bucharest"
    t=apply(hass,empty_topology(),{"name":"HP","source_type":"heat_pump","scenario_cop":3})
    sid=t["sources"][0]["id"]
    plan={"mode":"day_night","currency":"RON","day_start":"07:00","night_start":"23:00","day_price":1.2,"night_price":.6}
    t=advanced_apply(hass,t,"advanced_tariff_plan",{"id":sid,"plan":plan})
    assert t["sources"][0]["hub_tariff"]==plan
    assert t["sources"][0]["tariff"] is None
    t=advanced_apply(hass,t,"advanced_tariff_plan",{"id":sid,"plan":{"mode":"fixed","price":.9,"currency":"RON"}})
    assert "hub_tariff" not in t["sources"][0] and current(hass,t["sources"][0])["price"]==.9
    t=apply(hass,t,{"id":sid,"name":"HP","source_type":"heat_pump","tariff_plan":plan})
    t=set_source_settings(t,sid,tariff=1.1,currency="RON")
    assert "hub_tariff" not in t["sources"][0] and current(hass,t["sources"][0])["price"]==1.1
    t=advanced_apply(hass,t,"advanced_solar_plan",{"id":sid,"plan":{"additional_w":500,"reserve_w":100,"min_soc":40},"export_price":{"price":.4,"currency":"RON"}})
    assert t["sources"][0]["hub_solar_plan"]["min_soc"]==40
    assert t["sources"][0]["hub_export_price"]["price"]==.4


async def test_predictive_comfort_current_epoch_and_tariff_schedule(hass):
    from datetime import datetime,timezone
    import pytest
    from custom_components.hyundai_controller.predictive_advice import assess,tariff_hours
    from custom_components.hyundai_controller.thermelyvo_engine.topology import empty_topology,add_item
    t,f=add_item(empty_topology(),"floors","Ground")
    t,r=add_item(t,"rooms","R",floor_id=f,heating_target_c=22)
    t,_=add_item(t,"bindings","R",room_id=r,entity_id="sensor.r")
    t["advanced_context"]={"forecast_entity":"weather.test"}
    live={r:{"readings":[{"status":"reported","age_seconds":5}],"heating":{"temperature_c":22}}}
    now=36000
    forecast={"room_id":r,"epoch":"current","weather_entity":"weather.test","status":"holdout_passed","horizon_h":3,"issued_from_hour":32400,"target_hour_start":43200,"conditional_temperature_c":21.8,"test":{"mae_c":.2}}
    assert assess(t,live,[forecast],"current",now)[r]["horizons"][0]["status"]=="cold_risk"
    assert assess(t,live,[forecast],"changed",now)[r]["status"]=="collecting"
    assert assess(t,live,[{**forecast,"status":"not_validated"}],"current",now)[r]["horizons"]==[]
    assert assess(t,live,[forecast],"current",now+3600)[r]["horizons"]==[]
    live[r]["readings"][0]["age_seconds"]=901
    assert assess(t,live,[forecast],"current",now)[r]["status"]=="room_data_missing"
    hass.config.time_zone="Europe/Bucharest"
    s={"hub_tariff":{"mode":"day_night","currency":"RON","day_start":"07:30","night_start":"23:00","day_price":1.2,"night_price":.6}}
    start=datetime(2026,12,8,4,0,tzinfo=timezone.utc)
    result=tariff_hours(hass,s,start)
    assert result["hours"][0]["amount"]==pytest.approx(.9)
    assert result["difference_per_kwh"]==pytest.approx(.6)
    assert len(result["hours"])==24
    assert tariff_hours(hass,{"hub_tariff":{"mode":"dynamic"}},start)["status"]=="future_tariff_unavailable"


async def test_forward_tariff_schedule_respects_dst_and_does_not_infer_prices(hass):
    from datetime import datetime,timezone
    import pytest
    from custom_components.hyundai_controller.predictive_advice import tariff_hours
    hass.config.time_zone="Europe/Bucharest"
    s={"hub_tariff":{"mode":"day_night","currency":"RON","day_start":"03:00","night_start":"04:00","day_price":1.2,"night_price":.6}}
    # Fall-back repeats local 03:00. Both distinct UTC hours are billed in day band.
    now=datetime(2026,10,24,23,0,tzinfo=timezone.utc)
    result=tariff_hours(hass,s,now)
    assert [r["amount"] for r in result["hours"][:3]]==pytest.approx([1.2,1.2,.6])
    assert len({r["start"] for r in result["hours"]})==24
    assert tariff_hours(hass,{**s,"tariff":1},now)["status"]=="tariff_not_configured"
    assert tariff_hours(hass,{"tariff":.75,"currency":"RON"},now)["difference_per_kwh"]==0


def test_supply_optimizer_cost_comfort_and_pv_guards():
    from custom_components.hyundai_controller.supply_optimizer import compare,source_rooms,fit_room
    from custom_components.hyundai_controller.thermelyvo_engine.topology import empty_topology,add_item
    def scenario(name,temp,kwh,ok=True):
        return {"name":name,"all_comfort":ok,"steps":[{"supply_c":34,"rooms":{"r":{"temperature_c":temp,"within":ok}}} for _ in range(3)],"kwh_by_hour":kwh}
    row={"power_margin_w":10,"scenarios":[scenario("baseline",22,[1,1,1]),scenario("preheat",22.02,[1.3,.5,.5]),scenario("lower",21.5,[.1,.1,.1],False)]}
    rates=[{"amount":.5,"currency":"RON"},{"amount":1.5,"currency":"RON"},{"amount":1.5,"currency":"RON"}]
    solar={"status":"opportunity","available_w":400,"requested_w":400}
    out=compare(row,rates,solar,{"price":.1,"currency":"RON"})
    assert out["economic_candidate"]=="preheat" and out["pv_candidate"]=="preheat"
    assert out["scenarios"][2]["cost"]<out["scenarios"][1]["cost"]
    assert compare({"scenarios":[scenario("baseline",22,[1,1,1])]},None).get("economic_candidate") is None
    assert fit_room([],"r",22) is None
    t,f=add_item(empty_topology(),"floors","Ground");t,z=add_item(t,"zones","Heating")
    t,r=add_item(t,"rooms","R",floor_id=f,heating_target_c=22)
    t["rooms"][0]["hub_terminal"]={"zone_id":z,"profiles":{"radiator":{}},"reference":""}
    t["rooms"][0]["hub_emitters"]=["radiator"]
    t,sid=add_item(t,"sources","HP",source_type="heat_pump",zone_ids=[z])
    assert len(source_rooms(t,t["sources"][0]))==1
    t,_=add_item(t,"sources","Gas",source_type="gas",zone_ids=[z])
    from custom_components.hyundai_controller.supply_optimizer import competing_sources,isolated_bindings
    assert len(source_rooms(t,t["sources"][0]))==1
    assert len(competing_sources(t,t["sources"][0]))==1
    assert not isolated_bindings(t,t["sources"])


def test_supply_optimizer_learns_synthetic_response_and_rejects_unexcited_supply():
    from random import Random
    from custom_components.hyundai_controller.supply_optimizer import fit_room,fit_power,simulate
    rng=Random(1701)
    n=720
    supplies=[rng.choice([32,33,34,35,36]) for _ in range(n)]
    outdoor=[rng.choice([3,4,5,6,7]) for _ in range(n)]
    rows=[]
    temp=22.0
    for i in range(n):
        prev=supplies[i-1] if i else 34
        temp=22+.65*(temp-22)+.12*(supplies[i]-34)+.04*(prev-34)+.035*(outdoor[i]-5)
        rows.append({"start":i*3600,"supply":supplies[i],"outdoor":outdoor[i],"flow":1.3,"temps":{"r":temp},
                     "power":1000+120*(supplies[i]-34)-50*(outdoor[i]-5)+40*(prev-34),
                     "forecast":{"issued_at":i*3600+10,"points":{str(j*3600):outdoor[j] for j in range(i+1,min(n,i+4))}}})
    model=fit_room(rows,"r",22)
    assert model is not None
    assert model["test"]["mae_c"]<.15
    power=fit_power(rows)
    assert power is not None
    room={"id":"r","heating_target_c":22}
    latest={"temps":{"r":22},"supply":34}
    low=simulate({"r":model},[room],latest,[5,5,5],[33,33,33],power)
    high=simulate({"r":model},[room],latest,[5,5,5],[35,35,35],power)
    assert low and high
    assert high["steps"][-1]["rooms"]["r"]["temperature_c"]>low["steps"][-1]["rooms"]["r"]["temperature_c"]
    assert sum(high["kwh_by_hour"])>sum(low["kwh_by_hour"])
    assert simulate({"r":model},[room],latest,[5,5,5],[60,60,60],power) is None
    assert fit_room([{**r,"supply":34} for r in rows],"r",22) is None


def test_supply_optimizer_selects_supported_hourly_combinations_not_only_named_cases():
    from custom_components.hyundai_controller.supply_optimizer import compare
    def make(name,temp,energy,ok):
        return {"name":name,"steps":[{"supply_c":34,"rooms":{"r":{"temperature_c":temp}}} for _ in range(3)],"kwh_by_hour":energy,"all_comfort":ok}
    row={"power_margin_w":1,"scenarios":[make("baseline",22,[1,1,1],True)],"alternatives":[make("grid_1",22.01,[1.1,.2,.3],True),make("grid_2",21,[.1,.1,.1],False)]}
    result=compare(row,[{"amount":1,"currency":"RON"}]*3)
    assert result["economic_candidate"]=="optimized_economic_candidate"
    assert result["supported_scenario_count"]==3
    assert len(result["scenarios"])==2 and "alternatives" not in result
    cold={"scenarios":[make("baseline",21,[1,1,1],False)],"alternatives":[make("grid_1",22,[1.2,1.2,1.2],True)]}
    assert compare(cold,None)["comfort_candidate"]=="optimized_comfort_candidate"


def test_cooling_dew_point_and_fail_closed():
    import pytest
    from custom_components.hyundai_controller.cooling_optimizer import dew_point,room_screen
    assert dew_point(20,50)==pytest.approx(9.255,abs=.02)
    assert dew_point(25,100)==pytest.approx(25)
    assert dew_point(25,0) is None
    assert room_screen({},25,60,[20],20)["status"]=="screen_clear"
    assert room_screen({},25,90,[20],20)["status"]=="condensation_risk"
    assert room_screen({},25,60,[],20)["status"]=="surface_or_supply_missing"
    assert room_screen({},25,None,[20],20)["status"]=="humidity_missing"

def test_joint_predictive_two_independent_sources():
    from random import Random
    from custom_components.hyundai_controller.joint_optimizer import fit,simulate
    rng=Random(1702);n=720
    inputs=[[rng.choice([.5,1,1.5,2]),rng.choice([.5,1,1.5,2])] for _ in range(n)]
    outside=[rng.choice([3,4,5,6,7]) for _ in range(n)]
    temp=22.;rows=[]
    for i in range(n):
        a,b=inputs[i];pa,pb=inputs[i-1] if i else (1.25,1.25)
        temp=22+.65*(temp-22)+.23*(a-1.25)+.16*(b-1.25)+.06*(pa-1.25)+.04*(pb-1.25)+.025*(outside[i]-5)
        rows.append({"start":i*3600,"inputs":inputs[i],"outdoor":outside[i],"temps":{"r":temp},"forecast":{"issued_at":i*3600+5,"points":{str(j*3600):outside[j] for j in range(i+1,min(n,i+4))}}})
    model=fit(rows,"r",22)
    assert model is not None
    room={"id":"r","heating_target_c":22}
    a=simulate({"r":model},[room],{"temps":{"r":22},"inputs":[1,1]},[5]*3,[[1,1]]*3)
    b=simulate({"r":model},[room],{"temps":{"r":22},"inputs":[1,1]},[5]*3,[[1.5,1.5]]*3)
    assert a and b and b["steps"][-1]["rooms"]["r"]["temperature_c"]>a["steps"][-1]["rooms"]["r"]["temperature_c"]
    assert simulate({"r":model},[room],{"temps":{"r":22},"inputs":[1,1]},[5]*3,[[20,20]]*3) is None
    assert fit([{**r,"inputs":[r["inputs"][0]]*2} for r in rows],"r",22) is None


async def test_shared_topology_survives_reload_and_protects_associations(hass,hass_ws_client,enable_custom_integrations):
    from custom_components.hyundai_controller.thermelyvo_engine.embedded_entry import EntryView
    from custom_components.hyundai_controller.thermelyvo_engine.dashboard_config import apply_action
    from custom_components.hyundai_controller.thermelyvo_engine.topology_remove import removal_preview
    import pytest
    owner=MockConfigEntry(domain="hyundai_controller",title="Termic Hub",data={"prefix":"","source_mode":"universal"},options={})
    owner.add_to_hass(hass)
    hass.states.async_set("sensor.test_power","1000",{"unit_of_measurement":"W"})
    assert await async_setup_component(hass,"hyundai_controller",{})
    await hass.async_block_till_done()
    client=await hass_ws_client(hass);view=EntryView(hass,owner.entry_id);seq=0
    async def call(typ,success=True,**kw):
        nonlocal seq
        seq+=1
        await client.send_json({"id":seq,"type":typ,"entry_id":view.entry_id if typ.startswith("hyundai_controller_thermelyvo/") else owner.entry_id,**kw})
        out=await client.receive_json()
        assert out["success"] is success,out
        return out.get("result")
    inv=await call("hyundai_controller/source_inventory")
    async def native(action,payload,revision):
        return await call("hyundai_controller_thermelyvo/configuration_action",action=action,payload=payload,revision=revision)
    native_result=await native("add_zone",{"name":"Heat"},inv["revision"])
    zid=native_result["topology"]["zones"][0]["id"]
    inv=await call("hyundai_controller/source_save",revision=native_result["revision"],payload={"name":"Electric","source_type":"electric","zone_ids":[zid],"bindings":{"electrical_power":"sensor.test_power"},"properties":{"tariff":1.2,"currency":"RON","power_boundary_confirmed":True}})
    sid=inv["sources"][0]["id"]
    native_result=await native("rename",{"collection":"sources","id":sid,"name":"Renamed"},inv["revision"])
    assert native_result["topology"]["sources"][0]["hub_source"]==inv["sources"][0]["hub_source"]
    inv=await call("hyundai_controller/source_inventory")
    assert inv["revision"]==native_result["revision"] and inv["sources"][0]["name"]=="Renamed"
    # A stale editor from either tab must not overwrite the shared topology.
    stale_revision=native_result["revision"]
    fresh=await native("rename",{"collection":"sources","id":sid,"name":"Renamed again"},stale_revision)
    assert fresh["revision"]!=stale_revision
    await call("hyundai_controller/source_save",False,revision=stale_revision,payload={"name":"Stale","source_type":"electric","zone_ids":[zid],"bindings":{"electrical_power":"sensor.test_power"}})
    await call("hyundai_controller_thermelyvo/configuration_action",False,action="rename",payload={"collection":"sources","id":sid,"name":"Stale native"},revision=stale_revision)
    inv=await call("hyundai_controller/source_inventory")
    assert inv["revision"]==fresh["revision"] and inv["sources"][0]["name"]=="Renamed again"
    inv=await call("hyundai_controller/device_save",revision=inv["revision"],payload={"name":"Stage","kind":"heater_stage","source_id":sid,"zone_id":zid,"bindings":{}})
    t=view.options["topology"]
    assert "Stage" in removal_preview(t,"sources",[sid])["blockers"]
    assert "Stage" in removal_preview(t,"zones",[zid])["blockers"]
    await call("hyundai_controller_thermelyvo/configuration_action",False,action="remove",payload={"collection":"sources","id":sid,"confirmed":True},revision=inv["revision"])
    from copy import deepcopy
    before=deepcopy(view.options["topology"]);saved_revision=inv["revision"]
    assert await hass.config_entries.async_reload(owner.entry_id)
    await hass.async_block_till_done()
    inv=await call("hyundai_controller/source_inventory")
    assert view.options["topology"]==before and inv["sources"]==before["sources"]
    assert inv["revision"]==saved_revision
    assert inv["devices"][0]["source_id"]==sid
    await hass.config_entries.async_unload(owner.entry_id)
    await hass.async_block_till_done()


def test_cooling_response_uses_separate_model_and_configured_margin():
    from random import Random
    from custom_components.hyundai_controller.cooling_optimizer import room_screen
    from custom_components.hyundai_controller.supply_optimizer import fit_room,simulate
    assert room_screen({"condensation_margin_c":5},25,60,[21],21)["status"]=="condensation_risk"
    rng=Random(1703);n=720
    supplies=[rng.choice([18,19,20,21,22]) for _ in range(n)]
    outside=[rng.choice([27,28,29,30,31]) for _ in range(n)]
    temp=25.;rows=[]
    for i in range(n):
        prev=supplies[i-1] if i else 20
        temp=25+.65*(temp-25)+.12*(supplies[i]-20)+.04*(prev-20)+.035*(outside[i]-29)
        rows.append({"start":i*3600,"supply":-supplies[i],"outdoor":-outside[i],"temps":{"r":-temp},"flow":1.2,"power":None,
                     "forecast":{"issued_at":i*3600+5,"points":{str(j*3600):-outside[j] for j in range(i+1,min(n,i+4))}}})
    model=fit_room(rows,"r",-25)
    assert model is not None
    r={"id":"r","heating_target_c":-25}
    latest={"temps":{"r":-25},"supply":-20}
    a=simulate({"r":model},[r],latest,[-29]*3,[-19]*3)
    b=simulate({"r":model},[r],latest,[-29]*3,[-21]*3)
    assert a and b and -a["steps"][-1]["rooms"]["r"]["temperature_c"] < -b["steps"][-1]["rooms"]["r"]["temperature_c"]


async def test_asymmetric_comfort_limits_atomic_and_persistent(hass,hass_ws_client,enable_custom_integrations):
    from custom_components.hyundai_controller.thermelyvo_engine.embedded_entry import EntryView
    from custom_components.hyundai_controller.thermelyvo_engine.temperature import comfort_bounds,error_within,summarize_room
    from custom_components.hyundai_controller.thermelyvo_engine.intelligence import stats
    from custom_components.hyundai_controller.thermelyvo_engine.weekly_report import temperature_stats
    from custom_components.hyundai_controller.thermelyvo_engine.topology import empty_topology,add_item
    from custom_components.hyundai_controller.thermelyvo_engine.dashboard_config import apply_action
    from custom_components.hyundai_controller.portable_configuration import export,prepare
    import pytest
    assert comfort_bounds({"comfort_tolerance_c":.7})==(-.7,.7)
    assert error_within(-1.2,(-1.2,.5)) and error_within(.5,(-1.2,.5))
    assert not error_within(-1.21,(-1.2,.5)) and not error_within(.51,(-1.2,.5))
    assert not error_within(.45,(-1.2,.5),.1)
    def reading(temp):
        return summarize_room([{"entity_id":"sensor.test","temperature_c":temp}],22,(-1.2,.5))
    assert reading(20.8)["status"]=="within" and reading(22.6)["status"]=="warm"
    assert reading(20.7)["status"]=="cold" and reading(20.8)["target_c"]==22
    assert stats([20.8,22.5,22.6],22,(-1.2,.5))["within"]==2
    assert temperature_stats({"0":20.8,"300":22.6},0,600,22,(-1.2,.5))["within_observed"]==.5
    owner=MockConfigEntry(domain="hyundai_controller",title="Termic Hub",data={"prefix":"","source_mode":"universal"},options={})
    owner.add_to_hass(hass)
    assert await async_setup_component(hass,"hyundai_controller",{})
    await hass.async_block_till_done()
    client=await hass_ws_client(hass);view=EntryView(hass,owner.entry_id);seq=0
    async def call(typ,success=True,**kw):
        nonlocal seq
        seq+=1
        await client.send_json({"id":seq,"type":typ,"entry_id":view.entry_id,**kw})
        out=await client.receive_json()
        assert out["success"] is success,out
        return out.get("result")
    async def action(config,kind,payload,success=True):
        return await call("hyundai_controller_thermelyvo/configuration_action",success,revision=config["revision"],action=kind,payload=payload)
    cfg=await call("hyundai_controller_thermelyvo/configuration")
    cfg=await action(cfg,"add_floor",{"name":"Floor"})
    fid=cfg["topology"]["floors"][0]["id"]
    for name in ("One","Two"):
        cfg=await action(cfg,"add_room",{"name":name,"floor_id":fid,"heating_target_c":22,"cooling_target_c":25})
    ids=[r["id"] for r in cfg["topology"]["rooms"]]
    stale=cfg
    cfg=await action(cfg,"comfort_bounds",{"room_ids":ids,"lower_c":-1.2,"upper_c":.5})
    assert all(comfort_bounds(r)==(-1.2,.5) and r["heating_target_c"]==22 for r in cfg["topology"]["rooms"])
    await action(stale,"comfort_bounds",{"room_ids":ids,"lower_c":-3,"upper_c":3},False)
    for lower,upper in [(-3.1,.5),(-1.23,.5),(.1,.5),(-1.2,3.1),(False,.5)]:
        await action(cfg,"comfort_bounds",{"room_ids":ids,"lower_c":lower,"upper_c":upper},False)
    await action(cfg,"comfort_bounds",{"room_ids":[ids[0],"missing"],"lower_c":-3,"upper_c":3},False)
    cfg=await action(cfg,"comfort_bounds",{"room_ids":[ids[0]],"lower_c":-3,"upper_c":3})
    assert [comfort_bounds(r) for r in cfg["topology"]["rooms"]]==[(-3,3),(-1.2,.5)]
    restored,_=prepare(hass,cfg["topology"],export(cfg["topology"]),{},cfg["revision"])
    assert [comfort_bounds(r) for r in restored["rooms"]]==[(-3,3),(-1.2,.5)]
    from copy import deepcopy
    before=deepcopy(view.options["topology"])
    assert await hass.config_entries.async_reload(owner.entry_id)
    await hass.async_block_till_done()
    after=await call("hyundai_controller_thermelyvo/configuration")
    assert after["topology"]==before and after["revision"]==cfg["revision"]
    await hass.config_entries.async_unload(owner.entry_id)
    await hass.async_block_till_done()


def test_wide_comfort_limits_do_not_reward_target_deviation():
    from custom_components.hyundai_controller.supply_optimizer import compare
    def sc(name,mae,kwh):
        return {"name":name,"all_comfort":True,"target_mae_c":mae,
                "steps":[{"supply_c":34,"rooms":{"r":{"temperature_c":22.0}}} for _ in range(3)],
                "kwh_by_hour":[kwh]*3}
    row={"power_margin_w":1,"scenarios":[sc("baseline",.4,1),sc("lower",1.3,.1),sc("higher",.1,1.1)]}
    result=compare(row,[{"amount":1,"currency":"RON"}]*3)
    assert result["comfort_candidate"]=="higher"
    assert result.get("economic_candidate") is None


async def test_legacy_catalog_available_before_thermal_setup_and_deletions(hass,hass_ws_client,enable_custom_integrations):
    from custom_components.hyundai_controller.thermelyvo_engine.embedded_entry import EntryView
    from custom_components.hyundai_controller.sensor import indoor_summary
    from custom_components.hyundai_controller.thermelyvo_engine.source_assignment import configure_assignment,unlink_source
    from custom_components.hyundai_controller.portable_configuration import export,prepare
    import pytest
    prefix="test_pump"
    hass.states.async_set(f"sensor.{prefix}_water_outlet_temperature", "34", {"unit_of_measurement":"°C"})
    hass.states.async_set(f"sensor.{prefix}_water_inlet_temperature", "30", {"unit_of_measurement":"°C"})
    hass.states.async_set(f"select.{prefix}_operational_mode","Heat",{"options":["Heat","Cool","Auto"]})
    hass.states.async_set("sensor.test_ariston_ch_flow_temp","40",{"unit_of_measurement":"°C"})
    hass.states.async_set("sensor.test_ariston_ch_return_temp","35",{"unit_of_measurement":"°C"})
    hass.states.async_set("binary_sensor.test_ariston_is_flame_on","off")
    hass.states.async_set("sensor.room_one","20",{"unit_of_measurement":"°C"})
    hass.states.async_set("sensor.room_two","22",{"unit_of_measurement":"°C"})
    hass.states.async_set("sensor.obsolete","35",{"unit_of_measurement":"°C"})
    owner=MockConfigEntry(domain="hyundai_controller",title="Termic Hub",data={"prefix":prefix},
                          options={"learning":False,"temperatures":{"sensor.obsolete":"Obsolete"}})
    owner.add_to_hass(hass)
    assert await async_setup_component(hass,"hyundai_controller",{})
    await hass.async_block_till_done()
    client=await hass_ws_client(hass);view=EntryView(hass,owner.entry_id);seq=0
    async def call(typ,success=True,**kw):
        nonlocal seq
        seq+=1
        await client.send_json({"id":seq,"type":typ,"entry_id":view.entry_id if typ.startswith("hyundai_controller_thermelyvo/") else owner.entry_id,**kw})
        out=await client.receive_json()
        assert out["success"] is success,out
        return out.get("result")
    inv=await call("hyundai_controller/source_inventory")
    assert inv["catalog_initialized"] and len(inv["sources"])==2 and not inv["rooms"] and not inv["zones"]
    p=next(x for x in inv["sources"] if x["source_type"]=="heat_pump")["id"]
    b=next(x for x in inv["sources"] if x["source_type"]=="gas")["id"]
    assert inv["legacy_boiler_ids"]==[b]
    # The actual upgrade can have a pump only and an already detected Ariston.
    inv=await call("hyundai_controller/source_remove",revision=inv["revision"],source_id=b,confirmed=True)
    assert not inv["legacy_boiler_ids"]
    assert inv["legacy_boilers"][0]["root"]=="test_ariston"
    inv=await call("hyundai_controller/source_save",revision=inv["revision"],payload={"detect":"ariston","identity":"test_ariston"})
    b=next(s["id"] for s in inv["sources"] if s["source_type"]=="gas")
    assert inv["legacy_boiler_ids"]==[b]
    assert not next(s for s in inv["sources"] if s["id"]==b)["hub_source"]["control_enabled"]
    inv=await call("hyundai_controller/source_save",revision=inv["revision"],payload={"detect":"ariston","identity":"test_ariston"})
    assert len(inv["sources"])==2 and inv["legacy_boiler_ids"]==[b]
    inv=await call("hyundai_controller/source_save",revision=inv["revision"],payload={"hydraulic_fluid":{"source_ids":[p,b],"fluid_type":"ethylene_glycol","density_kg_m3":1050,"cp_j_kgk":3700,"concentration":30}})
    assert all(s["fluid_type"]=="ethylene_glycol" and s["hub_glycol_percent"]==30 for s in inv["sources"])
    await call("hyundai_controller/source_save",False,revision=inv["revision"],payload={"hydraulic_fluid":{"source_ids":[p,b],"fluid_type":"water","concentration":30}})
    assert indoor_summary(hass,view.options["topology"])[0] is None
    # Equipment is independently editable even if the analysis engine reports
    # an inactive runtime (the saved topology remains the authority).
    active=hass.data[bridge.EMBEDDED]["active_entries"]
    active.remove(view.entry_id)
    try:
        assert bridge.catalog_ready(hass,owner)
        assert len((await call("hyundai_controller/source_inventory"))["sources"])==2
        inv=await call("hyundai_controller/source_save",revision=inv["revision"],payload={"name":"Spare","source_type":"heat_pump","profile":"generic"})
    finally:active.add(view.entry_id)
    spare=next(x["id"] for x in inv["sources"] if x["name"]=="Spare")
    async def action(kind,payload,revision=None,success=True):
        return await call("hyundai_controller_thermelyvo/configuration_action",success,action=kind,payload=payload,revision=revision or inv["revision"])
    cfg=await action("add_zone",{"name":"Main"})
    zid=cfg["topology"]["zones"][0]["id"]
    cfg=await action("hub_assignment",{"id":zid,"strategy":"alternate","primary":p,"auxiliaries":[b]},cfg["revision"])
    assert cfg["topology"]["zones"][0]["hub_primary_source_id"]==p
    assert {s["id"] for s in cfg["topology"]["sources"] if zid in s["zone_ids"]}=={p,b}
    cfg=await action("hub_assignment",{"id":zid,"strategy":"cascade","primary":p,"auxiliaries":[spare]},cfg["revision"])
    assert cfg["topology"]["zones"][0]["source_strategy"]=="cascade"
    await action("hub_assignment",{"id":zid,"strategy":"cascade","primary":p,"auxiliaries":[b]},cfg["revision"],False)
    cfg=await action("hub_unlink_source",{"id":spare,"confirmed":True},cfg["revision"])
    assert len(cfg["topology"]["sources"])==3 and cfg["topology"]["zones"][0]["source_strategy"]=="unknown"
    cfg=await action("hub_assignment",{"id":zid,"strategy":"single","primary":p,"auxiliaries":[]},cfg["revision"])
    t=cfg["topology"]
    restored,_=prepare(hass,t,export(t),{},cfg["revision"])
    assert restored["zones"][0]["hub_primary_source_id"]==next(s["id"] for s in restored["sources"] if s["source_type"]=="heat_pump" and s["zone_ids"])
    assert sum(s.get("hub_glycol_percent")==30 for s in restored["sources"])==2
    cfg=await action("add_floor",{"name":"Floor"},cfg["revision"])
    floor=cfg["topology"]["floors"][0]["id"]
    for i,area in [(1,10),(2,30)]:
        cfg=await action("add_room",{"name":f"Room {i}","floor_id":floor,"area_m2":area,"heating_target_c":22},cfg["revision"])
    t=cfg["topology"]
    t,_=add_item(t,"bindings","One",room_id=t["rooms"][0]["id"],entity_id="sensor.room_one")
    t,_=add_item(t,"bindings","Two",room_id=t["rooms"][1]["id"],entity_id="sensor.room_two")
    assert indoor_summary(hass,t)[0]==21.5
    assert indoor_summary(hass,t)[1]["basis"]=="area_weighted"
    inv=await call("hyundai_controller/source_inventory")
    inv=await call("hyundai_controller/source_remove",revision=inv["revision"],source_id=p,confirmed=True)
    assert p not in {s["id"] for s in inv["sources"]}
    assert "hub_primary_source_id" not in view.options["topology"]["zones"][0]
    assert await hass.config_entries.async_reload(owner.entry_id)
    await hass.async_block_till_done()
    inv=await call("hyundai_controller/source_inventory")
    assert len(inv["sources"])==2 and not any(s.get("hub_source",{}).get("prefix")==prefix for s in inv["sources"])
    await hass.config_entries.async_unload(owner.entry_id)
    await hass.async_block_till_done()
