"""Home Assistant native configuration-entry diagnostics (read-only)."""
from .const import DOMAIN
from .diagnostic_summary import summarize
from .temperature_reader import read_rooms
from .telemetry_reader import read_telemetry
from .topology import empty_topology

async def async_get_config_entry_diagnostics(hass, config_entry):
    """Return a deliberately limited support summary, not an analysis archive."""
    topology = config_entry.options.get("topology", empty_topology())
    runtime = hass.data.get(DOMAIN, {})
    result = summarize(topology, read_rooms(hass, topology),
                       read_telemetry(hass, topology), runtime, config_entry.entry_id)
    result["integration_version"] = runtime.get("integration_version")
    return result
