"""Single source of indoor comfort: the shared Termoreglare room topology."""
from datetime import timedelta
from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import UnitOfTemperature
from homeassistant.core import callback
from homeassistant.helpers.event import async_track_time_interval
from .learning import LearningSensor
from .thermelyvo_bridge import OPTION, audit_signal
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.util import dt as dt_util
import logging
from .thermelyvo_engine.temperature_reader import read_rooms
from .thermelyvo_engine.thermal_scope import room_reference_summary


def indoor_summary(hass, topology):
    """Use exactly the same aggregate as the Termoreglare card."""
    values=read_rooms(hass,topology) if topology.get("rooms") else {}
    row=room_reference_summary(topology,values)
    value=row.pop("temperature_c")
    return value,row


async def async_setup_entry(hass, entry, async_add_entities):
    entities = [LearningSensor(entry)] if entry.data.get("prefix") else []
    # Keep the existing unique ID, even when there are no configured rooms.
    entities.extend([HouseTemperature(entry),ThermalAudit(entry)])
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


class ThermalAudit(SensorEntity):
    """Bounded, read-only snapshot of real learning and hydraulic persistence."""
    _attr_name="Termic Hub Diagnostic termoreglare"
    _attr_should_poll=False
    _attr_icon="mdi:clipboard-pulse-outline"

    def __init__(self,entry):
        self.entry=entry
        self._attr_unique_id=f"{entry.entry_id}_thermal_audit"
        self._attr_native_value="initializing"

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.async_on_remove(async_dispatcher_connect(self.hass,audit_signal(self.entry),self.runtime_ready))
        self.async_on_remove(async_track_time_interval(self.hass,self.changed,timedelta(minutes=5)))
        self.recalculate()

    @callback
    def runtime_ready(self):
        self.changed(dt_util.utcnow())

    @callback
    def changed(self,_now):
        self.recalculate()
        self.async_write_ha_state()

    @callback
    def recalculate(self):
        from .thermal_audit import audit_snapshot
        try:
            self._attr_native_value,self._attr_extra_state_attributes=audit_snapshot(self.hass,self.entry)
        except Exception:
            logging.getLogger(__name__).exception("Thermal audit snapshot failed")
            self._attr_native_value="diagnostic_error"
            self._attr_extra_state_attributes={"advisory_only":True}
