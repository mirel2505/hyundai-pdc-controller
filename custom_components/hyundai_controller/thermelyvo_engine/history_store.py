"""Local history collection independent of the browser panel."""
from datetime import timedelta
import asyncio
import logging
import hashlib
import json

from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .storage_identity import storage_key
from .history import compare_room
from .temperature_chart import room_chart
from .daily_temperature import chart as daily_chart
from .history_persistence import current_series, save_sample
from .temperature_reader import MAX_REPORT_AGE_SECONDS, read_rooms, read_binding
from .topology import empty_topology
from .temperature import summarize_room
from .local_alerts import AlertState, message as alert_message
from .zone_analysis import zone_diagnostics
from .thermal_review import zone_weather
from .balance_advice import recommendations
from .hybrid_evidence import isolation_samples, mode_key, read_modes
from .primary_relative_review import source_samples
from .telemetry_reader import read_telemetry
from .thermal_scope import fingerprint as thermal_fingerprint, legacy_fingerprint, v0719_fingerprint
from .epoch_audit import next_audit

OUTDOOR_KEY = "__outdoor__"

_LOGGER = logging.getLogger(__name__)


class RoomHistory:
    def __init__(self, hass, entry):
        self.hass = hass
        self.entry = entry
        self.store = Store(hass, 1, storage_key(entry, "history"), atomic_writes=True)
        self.data = {}
        self._night_cache = {}
        self.daily_archive = {}
        self.alerts = AlertState()
        self._cancel = None
        self._lock = asyncio.Lock()
        self._closed = False
        self.save_failed = False
        self.configuration_hash = None
        self.configuration_since = None
        self.configuration_audit = {}
        self.configuration_epoch_hash = None

    @staticmethod
    def fingerprint(topology):
        return thermal_fingerprint(topology)

    def diagnostics(self, topology, journal):
        since = self.configuration_since if self.configuration_hash == self.fingerprint(topology) else None
        if self.save_failed:
            since = None
        now = dt_util.utcnow().timestamp()
        return {mode: zone_diagnostics(topology, self.data, now, journal, since, mode)
                for mode in ("heating", "cooling")}

    def advice(self, topology, journal, reviews=(), *, now=None, valve_positions=None, room_quality_overrides=None):
        since = self.configuration_since if self.configuration_hash == self.fingerprint(topology) and not self.save_failed else None
        from .night_activation import activate, apply_directions
        stamp = dt_util.utcnow().timestamp() if now is None else now
        legacy = {z["id"]: {"name": z["name"], "status": "insufficient_data", "rooms": {}} for z in topology["zones"]}
        try:
            legacy = recommendations(topology, self.data, stamp, journal, since, reviews, valve_positions=valve_positions, room_quality_overrides=room_quality_overrides)
            from .night_report import hours as validate_hours, attach_previous
            hours = validate_hours(self.entry.options.get("night_review_hours"))
            missing = set()
            if now is None:
                for rid, room in read_rooms(self.hass, topology).items():
                    if not room["readings"] or any(r["status"] != "reported" for r in room["readings"]):
                        missing.add(rid)
                eid = topology.get("outdoor_entity_id")
                if not eid or read_binding(self.hass, {"entity_id": eid, "name": "Outdoor"})["status"] != "reported":
                    missing.add("__outdoor__")
            timezone = self.hass.config.time_zone
            result = activate(topology, self.data, stamp, journal, since, reviews, legacy,
                              tz=dt_util.get_time_zone(timezone), valve_positions=valve_positions,
                              start_hour=hours["start"], end_hour=hours["end"], current_missing=missing, cache=self._night_cache, room_quality_overrides=room_quality_overrides)
            for row in result.values():
                row["night_settings"] = {**hours, "timezone": timezone}
            monitor = self.hass.data.get(DOMAIN, {}).get("intelligence_monitors", {}).get(self.entry.entry_id)
            if monitor and since is not None:
                epoch = f"{self.configuration_epoch_hash or self.configuration_hash}:{since}"
                attach_previous(result, getattr(monitor, "night_last_reviews", {}), epoch, stamp)
            return result
        except Exception:
            _LOGGER.exception("Night advice failed; no fallback to daytime directions")
            for row in legacy.values():
                row["night_cycle"] = {"status": "insufficient_data"}
                row["night_review"] = {"status": "analysis_error"}
                apply_directions(row, {}, {}, {})
            return legacy

    def outdoor_overview(self, topology):
        entity_id = topology.get("outdoor_entity_id")
        if not entity_id:
            return None
        reading = read_binding(self.hass, {"entity_id": entity_id, "name": "Outdoor"})
        state = self.hass.states.get(entity_id)
        if state:
            reading["name"] = state.name
        tz = dt_util.get_time_zone(self.hass.config.time_zone)
        current = current_series(self.data, self.configuration_hash, self.configuration_since, self.fingerprint(topology))
        return {"reading": reading, "history": compare_room(current.get(OUTDOOR_KEY, {}), dt_util.utcnow().timestamp(), tz) if tz else {}}

    def weather_observations(self, topology):
        """Produce unreviewed, synchronized weather summaries per zone."""
        if self.save_failed or self.configuration_hash != self.fingerprint(topology):
            return {}
        return zone_weather(topology, self.data, dt_util.utcnow().timestamp(),
                            self.configuration_since)

    async def async_start(self):
        stored = await self.store.async_load()
        if stored is not None:
            if not isinstance(stored, dict) or not isinstance(stored.get("rooms"), dict):
                raise ValueError("Invalid irPaT history store")
            self.data = stored["rooms"]
            self.daily_archive = stored.get("daily_archive", {})
            if not isinstance(self.daily_archive, dict):
                raise ValueError("Invalid daily temperature archive")
            self.configuration_hash = stored.get("configuration_hash")
            self.configuration_since = stored.get("configuration_since")
            self.configuration_audit = stored.get("configuration_audit", {})
            self.configuration_epoch_hash = stored.get("configuration_epoch_hash") or self.configuration_hash
            # Migrate only if the previous full hash proves the exact current configuration.
            # Otherwise retain the archive and require a new verified window.
            topology=self.entry.options.get("topology",empty_topology())
            if self.configuration_hash in (legacy_fingerprint(topology),v0719_fingerprint(topology)) and self.configuration_hash!=self.fingerprint(topology):
                old=self.configuration_hash
                self.configuration_hash=self.fingerprint(topology)
                # Preserve the report epoch and its original timestamp only with
                # exact proof. Rebase field digests at next successful sample.
                if isinstance(self.configuration_audit,dict):
                    self.configuration_audit={**self.configuration_audit,"thermal_hash":None}
                for days in self.daily_archive.values():
                    for row in days.values():
                        if row.get("configuration_hash")==old:row["configuration_hash"]=self.configuration_hash
        self._cancel = async_track_time_interval(self.hass, self.async_sample, timedelta(minutes=5))

    async def async_sample(self, now):
        async with self._lock:
            if self._closed:
                return
            topology = self.entry.options.get("topology", empty_topology())
            fingerprint = self.fingerprint(topology)
            rooms = read_rooms(self.hass, topology)
            values = {}
            for identifier, room in rooms.items():
                fresh = [r for r in room["readings"]
                         if r.get("status") == "reported" and r.get("age_seconds") is not None
                         and 0 <= r["age_seconds"] <= MAX_REPORT_AGE_SECONDS]
                # Do not average a changing subset of sensors in history.
                if fresh and len(fresh) == len(room["readings"]):
                    result = summarize_room(fresh)
                    if result["valid_count"] == len(fresh):
                        values[identifier] = result["temperature_c"]
            entity_id = topology.get("outdoor_entity_id")
            if entity_id:
                reading = read_binding(self.hass, {"entity_id": entity_id, "name": "Outdoor"})
                if (reading.get("status") == "reported" and reading.get("age_seconds") is not None
                        and 0 <= reading["age_seconds"] <= MAX_REPORT_AGE_SECONDS
                        and reading["temperature_c"] is not None):
                    values[OUTDOOR_KEY] = reading["temperature_c"]
            stamp = dt_util.utcnow().timestamp()
            if topology.get("sources"):
                modes=read_modes(self.hass,topology,stamp)
                telemetry=read_telemetry(self.hass,topology)
                values.update(source_samples(topology,modes,telemetry,stamp))
                from .night_operation import mode_samples, read_native
                values.update(mode_samples(topology,modes,telemetry,read_native(self.hass,topology),stamp))
                if len(topology["sources"])>1:
                    values.update({mode_key(s["id"]): -1 for s in topology["sources"]})
                    values.update(isolation_samples(topology,modes,telemetry,stamp))
            try:
                audit = next_audit(self.configuration_audit, self.configuration_hash, self.configuration_since, topology, stamp)
                saved = await save_sample(self.store, self.data, self.configuration_hash,
                                          self.configuration_since, fingerprint,
                                          stamp, values, archive=self.daily_archive, configuration_audit=audit, epoch_hash=self.configuration_epoch_hash)
                self.data = saved["rooms"]
                self._night_cache.clear()
                self.daily_archive = saved["daily_archive"]
                self.configuration_hash = saved["configuration_hash"]
                self.configuration_since = saved["configuration_since"]
                self.configuration_audit = saved["configuration_audit"]
                self.configuration_epoch_hash = saved["configuration_epoch_hash"]
                self.save_failed = False
            except Exception:
                self.save_failed = True
                _LOGGER.exception("Could not persist room history")
            runtime = self.hass.data.get(DOMAIN, {})
            monitor = runtime.get("intelligence_monitors", {}).get(self.entry.entry_id)
            journal = runtime.get("journals", {}).get(self.entry.entry_id)
            if monitor and journal and self.configuration_hash == fingerprint and self.configuration_since is not None:
                try:
                    await monitor.async_observe(topology, f"{self.configuration_epoch_hash or fingerprint}:{self.configuration_since}", stamp,
                                                values, rooms, self, journal)
                except Exception:
                    _LOGGER.exception("Could not save hourly intelligence report")
            if self.entry.options.get("local_alerts") is True:
                try:
                    self.notify_local(topology, rooms)
                except Exception:
                    _LOGGER.exception("Could not update local informational alerts")
            else:
                self.alerts = AlertState()

    def notify_local(self, topology, rooms):
        from homeassistant.components import persistent_notification
        runtime = self.hass.data.get(DOMAIN, {})
        journal = runtime.get("journals", {}).get(self.entry.entry_id)
        advice = self.advice(topology, journal.entries, journal.reviews) if journal and not self.save_failed else {}
        alerts = self.alerts.advance(rooms, advice)
        ro = getattr(self.hass.config, "language", "").startswith("ro")
        for kind,count in alerts.items():
            if count:
                persistent_notification.async_create(self.hass, alert_message(count,kind,ro),
                    "THERMELYVO", f"irpat_efficiency_{self.entry.entry_id}_{kind}")

    def overview(self, topology):
        now = dt_util.utcnow().timestamp()
        tz = dt_util.get_time_zone(self.hass.config.time_zone)
        if tz is None:
            return {}
        series = current_series(self.data, self.configuration_hash,
                                self.configuration_since, self.fingerprint(topology))
        return {room["id"]: compare_room(series.get(room["id"], {}), now, tz)
                for room in topology["rooms"]}

    def chart(self, topology, room_id, hours, mode):
        if hours in (720, 8760):
            return daily_chart(topology, self.daily_archive, room_id, hours, dt_util.utcnow().timestamp(), self.fingerprint(topology))
        return room_chart(topology, self.data, room_id, hours, mode,
                          dt_util.utcnow().timestamp(), self.configuration_since,
                          self.configuration_hash == self.fingerprint(topology))

    async def async_stop(self):
        self._closed = True
        if self._cancel:
            self._cancel()
            self._cancel = None
        async with self._lock:
            pass
