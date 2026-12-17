"""Single source of indoor comfort: the shared Termoreglare room topology."""
from datetime import timedelta
from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import UnitOfTemperature
from homeassistant.core import callback
from homeassistant.helpers.event import async_track_time_interval, async_track_state_change_event, async_call_later
from .learning import LearningSensor
from .thermelyvo_bridge import OPTION, audit_signal
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.util import dt as dt_util
import logging
from .thermelyvo_engine.temperature_reader import read_rooms
from .thermelyvo_engine.thermal_scope import room_reference_summary


# A finished 48 h cycle is announced once. Cycles that finished long before
# this feature existed (or while HA was off for weeks) are not announced
# retroactively; the panel still shows the recommendations.
READY_48H_MAX_AGE = 7 * 86400


def due_48h_notifications(zones, now, already_notified):
    """Pure selection of newly finished 48 h cycles from audit zone rows.

    Each zone row carries earliest_review_at (end of its 48 h collection
    window). A cycle is due when that moment has passed recently and this
    exact cycle (zone + ready moment) was not announced yet. Returns a list
    of (cycle_key, zone_name, ready_at).
    """
    due = []
    for zone in zones or []:
        if not isinstance(zone, dict):
            continue
        ready = zone.get("earliest_review_at")
        if not isinstance(ready, (int, float)) or isinstance(ready, bool):
            continue
        if not 0 <= now - ready <= READY_48H_MAX_AGE:
            continue
        key = f"{zone.get('name') or 'zone'}:{int(ready)}"
        if key in already_notified:
            continue
        due.append((key, zone.get("name"), ready))
    return due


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
        self._watched_entities=frozenset()
        self._cancel_watch=None
        self._cancel_refresh=None
        self._notified_48h=set()

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.async_on_remove(async_dispatcher_connect(self.hass,audit_signal(self.entry),self.runtime_ready))
        self.async_on_remove(async_track_time_interval(self.hass,self.changed,timedelta(minutes=5)))
        self.async_on_remove(self._remove_watch)
        self._sync_watch()
        self.recalculate()

    @callback
    def _remove_watch(self):
        if self._cancel_watch:
            self._cancel_watch()
            self._cancel_watch=None
        if self._cancel_refresh:
            self._cancel_refresh()
            self._cancel_refresh=None
        self._watched_entities=frozenset()

    @callback
    def _sync_watch(self):
        topology=self.entry.options.get(OPTION,{}).get("options",{}).get("topology",{})
        entities=frozenset(b["entity_id"] for b in topology.get("telemetry",[])
                           if b.get("role") in ("supply_temperature","return_temperature","flow")
                           and isinstance(b.get("entity_id"),str))
        if entities==self._watched_entities:return
        self._remove_watch()
        self._watched_entities=entities
        if entities:
            self._cancel_watch=async_track_state_change_event(self.hass,entities,self._availability_changed)

    @callback
    def _availability_changed(self,event):
        def available(state):
            return state is not None and state.state not in ("unknown","unavailable")
        if available(event.data.get("old_state"))==available(event.data.get("new_state")):return
        # Coalesce simultaneous startup/recovery changes. No periodic extra
        # requests and no refresh on ordinary numeric updates.
        if self._cancel_refresh is None:
            self._cancel_refresh=async_call_later(self.hass,5,self._refresh_after_recovery)

    @callback
    def _refresh_after_recovery(self,now):
        self._cancel_refresh=None
        self.changed(now)

    @callback
    def runtime_ready(self):
        self.changed(dt_util.utcnow())

    @callback
    def changed(self,_now):
        self._sync_watch()
        self.recalculate()
        self.async_write_ha_state()
        self._notify_48h_ready()

    @callback
    def _notify_48h_ready(self):
        """Announce a finished 48 h cycle once; no equipment commands.

        The persistent notification uses a stable ID per cycle, so even a
        restart cannot stack duplicates: re-creating it replaces the same
        notification. An event is also fired for user automations (e.g. a
        phone push). Failures here must never break the diagnostic sensor.
        """
        try:
            attrs = self._attr_extra_state_attributes or {}
            now = dt_util.utcnow().timestamp()
            due = due_48h_notifications(attrs.get("zone_progress"), now,
                                        self._notified_48h)
            if not due:
                return
            from homeassistant.components import persistent_notification
            ro = getattr(self.hass.config, "language", "").startswith("ro")
            for key, name, ready in due:
                self._notified_48h.add(key)
                if ro:
                    message = (f"Analiza de 48 de ore pentru {name or 'zonă'} "
                               "s-a încheiat. Deschide Termic Hub → "
                               "Termoreglare pentru recomandările la "
                               "debitmetre. Nu s-a trimis nicio comandă "
                               "către echipamente.")
                    title = "Termic Hub: 48 de ore gata"
                else:
                    message = (f"The 48-hour analysis for {name or 'the zone'} "
                               "is complete. Open Termic Hub → Thermal "
                               "regulation for the flow-meter recommendations. "
                               "No equipment command was sent.")
                    title = "Termic Hub: 48 hours complete"
                persistent_notification.async_create(
                    self.hass, message, title,
                    f"termic_hub_48h_{self.entry.entry_id}_{key}")
                self.hass.bus.async_fire(
                    "hyundai_controller_48h_ready",
                    {"entry_id": self.entry.entry_id, "zone": name,
                     "ready_at": ready})
        except Exception:
            logging.getLogger(__name__).exception(
                "48h-ready notification failed")

    @callback
    def recalculate(self):
        from .thermal_audit import audit_snapshot
        try:
            self._attr_native_value,self._attr_extra_state_attributes=audit_snapshot(self.hass,self.entry)
        except Exception:
            logging.getLogger(__name__).exception("Thermal audit snapshot failed")
            self._attr_native_value="diagnostic_error"
            self._attr_extra_state_attributes={"advisory_only":True}
