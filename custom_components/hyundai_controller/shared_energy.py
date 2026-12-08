"""Shared economics view, one topology and one observation ledger for both tabs."""
from . import installation_devices,tariff_scenarios,solar_advice
from .source_observations import overview as source_overview

def snapshot(hass,entry,topology):
    devices=installation_devices.readings(hass,topology)
    summary=installation_devices.summary(topology,devices)
    economics=tariff_scenarios.overview(hass,topology,summary)
    observed=source_overview(hass,entry,topology)
    from .predictive_advice import snapshot as predictive_snapshot
    solar=solar_advice.overview(hass,topology,devices,economics)
    prediction=predictive_snapshot(hass,entry,topology,solar)
    return {"economics":economics,"solar_advice":solar,
            "installation_summary":summary,"devices":devices,"prediction":prediction,**observed}
