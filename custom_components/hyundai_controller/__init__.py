"""Sidebar controller for the existing Hyundai ESPHome bridge."""
from pathlib import Path
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.storage import Store
from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from .ahs_service import register

DOMAIN = "hyundai_controller"
PATH = "controller-pdc"
MODULE = "/hyundai_controller/panel-0.5.10.js"


async def async_setup(hass, config):
    await hass.http.async_register_static_paths([
        StaticPathConfig("/hyundai_controller/brand-icon-0.5.10.png", str(Path(__file__).parent / "brand" / "icon.png"), True),
        StaticPathConfig(MODULE, str(Path(__file__).with_name("panel.js")), True),
        StaticPathConfig("/hyundai_controller/catalog-0.5.10.js", str(Path(__file__).with_name("catalog.js")), True),
    ])
    return True


async def async_setup_entry(hass, entry):
    if not entry.options.get("learning", True):
        await async_remove_entry(hass, entry)
    await hass.config_entries.async_forward_entry_setups(entry, ["sensor"])
    registry = er.async_get(hass)
    mean = registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_indoor_mean")
    learning = registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_learning")
    config = {**entry.data, **entry.options, "entry_id": entry.entry_id, "mean": mean, "learning_entity": learning if entry.options.get("learning", True) else None}
    await panel_custom.async_register_panel(
        hass, PATH, "hyundai-pdc-panel-v0510", sidebar_title="AHS Control",
        sidebar_icon="mdi:heat-pump", module_url=MODULE, config=config,
    )
    entry.async_on_unload(register(hass, config["prefix"]))
    return True


async def async_unload_entry(hass, entry):
    if not await hass.config_entries.async_unload_platforms(entry, ["sensor"]):
        return False
    frontend.async_remove_panel(hass, PATH)
    return True


async def async_remove_entry(hass, entry):
    await Store(hass, 1, f"hyundai_controller.{entry.entry_id}.learning", private=True).async_remove()
