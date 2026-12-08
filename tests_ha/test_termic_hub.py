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
    assert bridge.status(hass,owner)["mode"] == "fresh_ready"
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
