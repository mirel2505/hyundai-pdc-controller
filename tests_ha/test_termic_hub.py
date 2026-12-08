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
