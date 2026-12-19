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
MODULE = "/hyundai_controller/panel-0.7.35.js"


async def async_setup(hass, config):
    async_register_api(hass)
    from .source_inventory import async_register_api as register_inventory
    register_inventory(hass)
    from .source_control import async_register_api as register_source_control
    register_source_control(hass)
    await hass.http.async_register_static_paths([
        StaticPathConfig("/hyundai_controller/brand-icon-0.7.35.png", str(Path(__file__).parent / "brand" / "icon.png"), True),
        StaticPathConfig(MODULE, str(Path(__file__).with_name("panel.js")), True),
        StaticPathConfig("/hyundai_controller/catalog-0.7.35.js", str(Path(__file__).with_name("catalog.js")), True),
    ])
    return True


def _ahs_threshold_mismatch(hass, prefix):
    """Read-only check of the AHS threshold pair (parameters 3.4 and 7.6).

    Every source mode sets both thresholds to the same value, so a mismatch
    means an interrupted switch (cancel/restart mid-transition) or a manual
    edit of only one parameter. Returns (t4hmin, ahs_trigger) when they
    differ, None when they match or cannot be read yet. Never writes.
    """
    values = []
    for suffix in ("t4hmin", "ambient_temperature_trigger_for_ahs"):
        state = hass.states.get(f"number.{prefix}_{suffix}")
        if state is None or state.state in ("unknown", "unavailable", ""):
            return None
        try:
            values.append(float(state.state))
        except (TypeError, ValueError):
            return None
    return tuple(values) if values[0] != values[1] else None


def _check_ahs_thresholds(hass, entry, prefix):
    """Warn visibly at startup if the AHS thresholds differ. No commands."""
    from homeassistant.components import persistent_notification
    notification_id = f"termic_hub_ahs_thresholds_{entry.entry_id}"
    mismatch = _ahs_threshold_mismatch(hass, prefix)
    if mismatch is None:
        # Either consistent again or not readable yet; a stale warning from
        # an earlier check in this run must not outlive a fixed pair. Only
        # dismiss when both values are actually readable and equal.
        states = [hass.states.get(f"number.{prefix}_{suffix}")
                  for suffix in ("t4hmin", "ambient_temperature_trigger_for_ahs")]
        if all(state is not None and state.state not in ("unknown", "unavailable", "")
               for state in states):
            persistent_notification.async_dismiss(hass, notification_id)
        return
    t4hmin, trigger = mismatch
    _LOGGER.warning(
        "AHS thresholds differ (3.4=%g, 7.6=%g); an interrupted source "
        "switch or a manual edit may have left them inconsistent",
        t4hmin, trigger)
    if getattr(hass.config, "language", "").startswith("ro"):
        message = (
            f"Pragurile AHS diferă: parametrul 3.4 este {t4hmin:g}°C, iar "
            f"7.6 este {trigger:g}°C. De obicei sunt egale; diferența poate "
            "veni dintr-o comutare întreruptă sau o editare manuală. "
            "Verifică ecranul „Sursă de căldură” și reselectează sursa "
            "dorită. Nu s-a trimis nicio comandă automată.")
        title = "Termic Hub: praguri AHS diferite"
    else:
        message = (
            f"The AHS thresholds differ: parameter 3.4 is {t4hmin:g}°C and "
            f"7.6 is {trigger:g}°C. They are normally equal; the difference "
            "may come from an interrupted switch or a manual edit. Check "
            "the heat-source screen and reselect the desired source. No "
            "automatic command was sent.")
        title = "Termic Hub: AHS thresholds differ"
    persistent_notification.async_create(hass, message, title, notification_id)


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
        require_admin=True,
    )
    if config.get("prefix"):
        entry.async_on_unload(register(hass, config["prefix"]))
        # Read-only startup warning if the AHS threshold pair is inconsistent
        # (interrupted switch). Checked now and again after the equipment
        # entities have had time to (re)appear; never sends commands.
        from homeassistant.core import callback
        from homeassistant.helpers.event import async_call_later

        @callback
        def _delayed_ahs_check(_now, _entry=entry, _prefix=config["prefix"]):
            _check_ahs_thresholds(hass, _entry, _prefix)

        _check_ahs_thresholds(hass, entry, config["prefix"])
        entry.async_on_unload(async_call_later(hass, 120, _delayed_ahs_check))
        entry.async_on_unload(async_call_later(hass, 900, _delayed_ahs_check))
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
