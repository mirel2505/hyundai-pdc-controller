"""Sidebar controller for the existing Hyundai ESPHome bridge."""
from pathlib import Path
from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig

DOMAIN = "hyundai_controller"
PATH = "controller-pdc"
MODULE = "/hyundai_controller/panel-0.2.0.js"


async def async_setup(hass, config):
    await hass.http.async_register_static_paths([
        StaticPathConfig(MODULE, str(Path(__file__).with_name("panel.js")), True),
        StaticPathConfig("/hyundai_controller/catalog-0.2.0.js", str(Path(__file__).with_name("catalog.js")), True),
    ])
    return True


async def async_setup_entry(hass, entry):
    await panel_custom.async_register_panel(
        hass, PATH, "hyundai-pdc-panel", sidebar_title="Controller PDC",
        sidebar_icon="mdi:heat-pump", module_url=MODULE, config=dict(entry.data),
    )
    return True


async def async_unload_entry(hass, entry):
    frontend.async_remove_panel(hass, PATH)
    return True
