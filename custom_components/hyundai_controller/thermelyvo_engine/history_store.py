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
from .epoch_audit import next_audit, recovered_epoch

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

    def effective_since(self, topology):
        """Evidence epoch start, recovering a sensor-swap reset if present."""
        if self.configuration_hash != self.fingerprint(topology):
            return None
        recovered = recovered_epoch(self.configuration_audit,
                                    self.configuration_since, self.data)
        return recovered if recovered is not None else self.configuration_since

    def diagnostics(self, topology, journal):
        since = self.effective_since(topology)
        if self.save_failed:
            since = None
        now = dt_util.utcnow().timestamp()
        return {mode: zone_diagnostics(topology, self.data, now, journal, since, mode)
                for mode in ("heating", "cooling")}


    def sensor_change_notices(self, topology, stamp):
        """Transparent sensor-swap notices for the panel.

        A swap never resets the cycle. When the new sensor reads very
        differently from the old one (compared with a room still using the
        old sensor over the same period), the panel says so plainly while
        keeping the recommendations.
        """
        audit = self.configuration_audit if isinstance(self.configuration_audit, dict) else {}
        changes = [c for c in audit.get("sensor_changes", []) if isinstance(c, dict)]
        if not changes and recovered_epoch(audit, self.configuration_since,
                                           self.data) is not None:
            # Epoch reset by an older version on a sensor swap: the swap
            # itself was not recorded. Infer the changed room from the
            # stored series: it shared its readings with a peer before the
            # transition and its own series jumps at the transition, while
            # the peer (still on the old sensor) stays continuous.
            transition = audit["transitions"][-1]
            at = transition["observed_at"]
            bindings_now = {}
            for b in topology.get("bindings", []):
                bindings_now.setdefault(b.get("room_id"), []).append(b.get("entity_id"))
            def mean(series, start, end):
                values = [v for k, v in series.items()
                          if start <= int(k) < end and type(v) in (int, float)]
                return sum(values) / len(values) if len(values) >= 6 else None
            for rid, series in self.data.items():
                if rid.startswith("__"):
                    continue
                before = mean(series, at - 3600, at)
                after = mean(series, at, at + 3600)
                if before is None or after is None or abs(after - before) <= 1.0:
                    continue
                peers = []
                for other, peer_series in self.data.items():
                    if other == rid or other.startswith("__"):
                        continue
                    common = [k for k in series if int(k) < at and k in peer_series]
                    # The transition bucket itself may already carry the
                    # new sensor, so identity is 99%, not absolute.
                    if len(common) >= 100 and sum(
                            1 for k in common
                            if peer_series[k] == series[k]) >= 0.99 * len(common):
                        peers.append(other)
                if peers:
                    old_entities = [[e, "", 0] for e in bindings_now.get(peers[0], [])]
                    changes.append({"room_id": rid, "observed_at": at,
                                    "old_sensors": old_entities,
                                    "new_sensors": [[e, "", 0] for e in
                                                    bindings_now.get(rid, [])],
                                    "recovered": True})
        names = {r["id"]: r.get("name") for r in topology.get("rooms", [])}
        bindings = {}
        for b in topology.get("bindings", []):
            bindings.setdefault(b.get("room_id"), []).append(b.get("entity_id"))
        notices = []
        for change in changes:
            at = change.get("observed_at")
            if type(at) not in (int, float) or stamp - at > 14 * 24 * 3600:
                continue
            rid = change.get("room_id")
            old_entities = {row[0] for row in (change.get("old_sensors") or []) if row}
            peers = [other for other, entities in bindings.items()
                     if other != rid and old_entities & set(entities)]
            difference = None
            room_series = self.data.get(rid, {})
            for peer in peers:
                peer_series = self.data.get(peer, {})
                pairs = [(room_series[k], peer_series[k]) for k in room_series
                         if k in peer_series and int(k) >= at
                         and type(room_series[k]) in (int, float)
                         and type(peer_series[k]) in (int, float)]
                if len(pairs) >= 6:
                    difference = round(
                        sum(a - b for a, b in pairs) / len(pairs), 2)
                    break
            notices.append({"room_id": rid, "room_name": names.get(rid),
                            "observed_at": at,
                            "difference_c": difference,
                            "large_difference": bool(
                                difference is not None and abs(difference) > 0.5)})
        return notices

    def advice(self, topology, journal, reviews=(), *, now=None, valve_positions=None, room_quality_overrides=None):
        since = self.effective_since(topology) if not self.save_failed else None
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
                              start_hour=hours["start"], end_hour=hours["end"], current_missing=missing, cache=self._night_cache, room_quality_overrides=room_quality_overrides,
                              sensor_changes=self.sensor_change_notices(topology, stamp))
            notices = self.sensor_change_notices(topology, stamp)
            for row in result.values():
                row["night_settings"] = {**hours, "timezone": timezone}
                if notices:
                    row["sensor_changes"] = notices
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
        current = current_series(self.data, self.configuration_hash, self.effective_since(topology), self.fingerprint(topology))
        return {"reading": reading, "history": compare_room(current.get(OUTDOOR_KEY, {}), dt_util.utcnow().timestamp(), tz) if tz else {}}

    def weather_observations(self, topology):
        """Produce unreviewed, synchronized weather summaries per zone."""
        if self.save_failed or self.configuration_hash != self.fingerprint(topology):
            return {}
        return zone_weather(topology, self.data, dt_util.utcnow().timestamp(),
                            self.effective_since(topology))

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
            # Recover an epoch an older version reset on a sensor swap:
            # history and validated nights are still stored, only the
            # evidence start was moved to the swap moment.
            if self.configuration_hash == self.fingerprint(topology):
                recovered = recovered_epoch(self.configuration_audit,
                                            self.configuration_since, self.data)
                if recovered is not None:
                    self.configuration_since = recovered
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
                                          stamp, values, archive=self.daily_archive, configuration_audit=audit, epoch_hash=self.configuration_epoch_hash,
                                          preserve_epoch=bool(audit.get('preserve_epoch')))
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
                                self.effective_since(topology), self.fingerprint(topology))
        return {room["id"]: compare_room(series.get(room["id"], {}), now, tz)
                for room in topology["rooms"]}

    def chart(self, topology, room_id, hours, mode):
        if hours in (720, 8760):
            return daily_chart(topology, self.daily_archive, room_id, hours, dt_util.utcnow().timestamp(), self.fingerprint(topology))
        return room_chart(topology, self.data, room_id, hours, mode,
                          dt_util.utcnow().timestamp(), self.effective_since(topology),
                          self.configuration_hash == self.fingerprint(topology))

    async def async_stop(self):
        self._closed = True
        if self._cancel:
            self._cancel()
            self._cancel = None
        async with self._lock:
            pass
