"""Shared economics view, one topology and one observation ledger for both tabs."""
import logging

_LOGGER = logging.getLogger(__name__)

from . import installation_devices,tariff_scenarios,solar_advice
from .source_observations import overview as source_overview

def snapshot(hass,entry,topology):
    devices=installation_devices.readings(hass,topology)
    summary=installation_devices.summary(topology,devices)
    economics=tariff_scenarios.overview(hass,topology,summary)
    observed=source_overview(hass,entry,topology)
    solar=solar_advice.overview(hass,topology,devices,economics)
    try:
        from .predictive_advice import snapshot as predictive_snapshot
        prediction=predictive_snapshot(hass,entry,topology,solar)
    except Exception:
        # Advisory failures must not block reading or editing the equipment catalog.
        _LOGGER.exception("Predictive analysis unavailable; retaining equipment catalog")
        prediction={"status":"unavailable","reason":"predictive_analysis_failed"}
    return {"economics":economics,"solar_advice":solar,
            "installation_summary":summary,"devices":devices,"prediction":prediction,**observed}
