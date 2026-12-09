"""Single source of indoor comfort: the shared Termoreglare room topology."""
from datetime import timedelta
from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import UnitOfTemperature
from homeassistant.core import callback
from homeassistant.helpers.event import async_track_time_interval
from .learning import LearningSensor
from .thermelyvo_bridge import OPTION
from .thermelyvo_engine.temperature_reader import read_rooms


def indoor_summary(hass, topology):
    """Match the Termoreglare Home card: one reading per complete room.
    Use areas only if every configured room has a valid reading and area.
    """
    rooms = topology.get("rooms", [])
    values = read_rooms(hass, topology) if rooms else {}
    known = [(room, values[room["id"]]["heating"]) for room in rooms
             if values[room["id"]]["heating"]["temperature_c"] is not None
             and values[room["id"]]["heating"]["valid_count"] == values[room["id"]]["heating"]["configured_count"]]
    weighted = bool(rooms) and len(known) == len(rooms) and all(
        type(r.get("area_m2")) in (int, float) and r["area_m2"] > 0 for r, _ in known)
    weights = [r["area_m2"] if weighted else 1 for r, _ in known]
    value = sum(v["temperature_c"] * w for (_, v), w in zip(known, weights)) / sum(weights) if weights else None
    return value, {"valid_sources": len(known), "configured_sources": len(rooms),
                   "basis": "area_weighted" if weighted else "equal_rooms",
                   "source": "Termoreglare"}


async def async_setup_entry(hass, entry, async_add_entities):
    entities = [LearningSensor(entry)] if entry.data.get("prefix") else []
    # Keep the existing unique ID, even when there are no configured rooms.
    entities.append(HouseTemperature(entry))
    async_add_entities(entities)


class HouseTemperature(SensorEntity):
    _attr_name = "Controller PDC Temperatură medie casă"
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_suggested_display_precision = 1
    _attr_should_poll = False

    def __init__(self, entry):
        self.entry = entry
        self._attr_unique_id = f"{entry.entry_id}_indoor_mean"

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.async_on_remove(async_track_time_interval(self.hass, self.changed, timedelta(seconds=30)))
        self.recalculate()

    @callback
    def changed(self, _now):
        self.recalculate()
        self.async_write_ha_state()

    @callback
    def recalculate(self):
        topology = self.entry.options.get(OPTION, {}).get("options", {}).get("topology", {})
        value, attrs = indoor_summary(self.hass, topology)
        self._attr_native_value = value
        self._attr_extra_state_attributes = attrs
