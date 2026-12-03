"""Arithmetic mean of configured indoor temperature sources."""
from math import isfinite

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import UnitOfTemperature
from homeassistant.core import callback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.util.unit_conversion import TemperatureConverter


from .learning import LearningSensor


async def async_setup_entry(hass, entry, async_add_entities):
    sources = entry.options.get("temperatures", {})
    entities = [LearningSensor(entry)] if entry.options.get("learning", True) else []
    if sources:
        entities.append(HouseTemperature(entry.entry_id, sources))
    async_add_entities(entities)


class HouseTemperature(SensorEntity):
    _attr_name = "Controller PDC Temperatură medie casă"
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_suggested_display_precision = 1
    _attr_should_poll = False

    def __init__(self, entry_id, sources):
        self._attr_unique_id = f"{entry_id}_indoor_mean"
        self.sources = dict(sources)

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.async_on_remove(async_track_state_change_event(self.hass, list(self.sources), self.changed))
        self.recalculate()

    @callback
    def changed(self, event):
        self.recalculate()
        self.async_write_ha_state()

    @callback
    def recalculate(self):
        readings = []
        for entity_id in self.sources:
            state = self.hass.states.get(entity_id)
            value = None
            if state and state.state not in ("unknown", "unavailable"):
                unit = state.attributes.get("unit_of_measurement")
                raw = state.state
                if entity_id.startswith("climate."):
                    raw = state.attributes.get("current_temperature")
                    unit = self.hass.config.units.temperature_unit
                if unit in ("°C", "°F", "K"):
                    try:
                        value = TemperatureConverter.convert(float(raw), unit, UnitOfTemperature.CELSIUS)
                    except (ValueError, TypeError, OverflowError):
                        value = None
            if value is not None and isfinite(value):
                readings.append(value)
        self._attr_native_value = sum(readings) / len(readings) if readings else None
        self._attr_extra_state_attributes = {"valid_sources": len(readings),"configured_sources": len(self.sources)}
