"""Sidebar controller for the existing Hyundai ESPHome bridge."""
from pathlib import Path
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.storage import Store
from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from .ahs_service import register
from .thermelyvo_bridge import async_register_api, async_start_embedded, async_stop_embedded, async_release_owner, OPTION
import logging

_LOGGER = logging.getLogger(__name__)

DOMAIN = "hyundai_controller"
PATH = "controller-pdc"
MODULE = "/hyundai_controller/panel-0.7.24.js"


async def async_setup(hass, config):
    async_register_api(hass)
    from .source_inventory import async_register_api as register_inventory
    register_inventory(hass)
    from .source_control import async_register_api as register_source_control
    register_source_control(hass)
    await hass.http.async_register_static_paths([
        StaticPathConfig("/hyundai_controller/brand-icon-0.7.24.png", str(Path(__file__).parent / "brand" / "icon.png"), True),
        StaticPathConfig(MODULE, str(Path(__file__).with_name("panel.js")), True),
        StaticPathConfig("/hyundai_controller/catalog-0.7.24.js", str(Path(__file__).with_name("catalog.js")), True),
    ])
    return True


async def async_setup_entry(hass, entry):
    await hass.config_entries.async_forward_entry_setups(entry, ["sensor"])
    registry = er.async_get(hass)
    mean = registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_indoor_mean")
    learning = registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_learning")
    config = {**entry.data, **entry.options, "entry_id": entry.entry_id, "mean": mean, "learning_entity": learning}
    # Never expose private topology/history or duplicate sensor setup.
    config.pop(OPTION, None)
    config.pop("temperatures", None)
    await panel_custom.async_register_panel(
        hass, PATH, "hyundai-pdc-panel-v0601", sidebar_title="Termic Hub",
        sidebar_icon="mdi:heat-pump", module_url=MODULE, config=config,
    )
    if config.get("prefix"):
        entry.async_on_unload(register(hass, config["prefix"]))
    if OPTION not in entry.options:
        # Do not bypass an existing standalone installation or overwrite its history.
        from .thermelyvo_bridge import old_entries, available, initialize
        if available() and not old_entries(hass):
            try:
                await initialize(hass, entry, "fresh")
            except Exception:
                _LOGGER.exception("Initial shared configuration could not start; retry from panel")
    try:
        await async_start_embedded(hass, entry)
    except Exception:
        _LOGGER.exception("ThermelYVO startup failed; source controls remain available")
    # Catalog is usable even if optional thermal analysis is not running.
    try:
        from .source_inventory import bootstrap_legacy_catalog
        await bootstrap_legacy_catalog(hass, entry)
    except Exception:
        _LOGGER.exception("Existing equipment could not be adopted; manual catalog configuration remains available")
    from .source_observations import SourceObservations, RUNTIME
    observations=SourceObservations(hass,entry)
    hass.data.setdefault(RUNTIME,{})[entry.entry_id]=observations
    await observations.start()
    from .thermelyvo_bridge import audit_signal
    from homeassistant.helpers.dispatcher import async_dispatcher_send
    async_dispatcher_send(hass,audit_signal(entry))
    return True


async def async_unload_entry(hass, entry):
    if not await async_stop_embedded(hass, entry):
        return False
    if not await hass.config_entries.async_unload_platforms(entry, ["sensor"]):
        return False
    from .source_observations import RUNTIME
    observations=hass.data.get(RUNTIME,{}).pop(entry.entry_id,None)
    if observations: await observations.stop()
    frontend.async_remove_panel(hass, PATH)
    async_release_owner(hass, entry)
    return True


async def async_remove_entry(hass, entry):
    await Store(hass, 1, f"hyundai_controller.{entry.entry_id}.learning", private=True).async_remove()
