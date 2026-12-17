"""Optional local defrost monitor with bounded completed-event history."""
import asyncio
from collections import Counter
from datetime import timedelta
import logging
from uuid import uuid4
from datetime import datetime
from .defrost_analysis import start_recovery, advance_recovery, summarize

from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .storage_identity import storage_key
from .event_journal import EventJournal
from .defrost import enabled_sources, observe, observed_binary
from .telemetry_reader import read_telemetry
from .observation_quality import binary_quality
from .topology import empty_topology

_LOGGER = logging.getLogger(__name__)


class DefrostMonitor:
    def __init__(self, hass, entry):
        self.hass = hass
        self.entry = entry
        self.store = Store(hass, 1, storage_key(entry, "defrost"), atomic_writes=True)
        self.journal = EventJournal(self.store, "end", 2000)
        self.states = {}
        self.binary_states = {}
        self.observation_quality = {}
        self.signatures = {}
        self.recoveries = {}
        self.cancel = None
        self.lock = asyncio.Lock()
        self.closed = False

    async def async_start(self):
        await self.journal.async_load()
        for event in self.journal.committed:
            if event.get('event_id') and event.get('recovery_status') == 'pending':
                self.journal.amend(event['event_id'], {'recovery_status':'interrupted_restart','recovery_s':None})
        self.cancel = async_track_time_interval(self.hass, self.async_sample, timedelta(seconds=30))

    async def async_sample(self, now):
        async with self.lock:
            if self.closed:
                return
            topology = self.entry.options.get("topology", empty_topology())
            enabled = enabled_sources(topology)
            snapshot_at = dt_util.utcnow()
            stamp = snapshot_at.timestamp()
            readings = read_telemetry(self.hass, topology, now=snapshot_at) if enabled else []
            index = {(s["owner_id"], s["role"]): s for s in readings if s["group"] == "sources"}
            meter_counts = Counter(b["entity_id"] for b in topology.get("telemetry", [])
                                   if b["group"] == "sources" and b["role"] == "electrical_energy")
            def interrupt(sid, reason):
                pending = self.recoveries.pop(sid, None)
                if pending:
                    self.journal.amend(pending['event']['event_id'], {'recovery_status':reason,'recovery_s':None})
            for sid in set(self.states) - enabled:
                interrupt(sid, 'configuration_changed')
                self.states.pop(sid, None)
                self.binary_states.pop(sid, None)
                self.signatures.pop(sid, None)
                self.observation_quality.pop(sid,None)
            for source in topology["sources"]:
                sid = source["id"]
                if sid not in enabled:
                    continue
                roles = ("defrost", "electrical_energy", "supply_temperature", "thermal_power")
                signature = tuple(index.get((sid, role), {}).get("entity_id") for role in roles)
                confirmed = (source.get("energy_boundary_confirmed") is True
                             and signature[1] is not None and meter_counts[signature[1]] == 1)
                bindings = [b for b in topology.get('telemetry', []) if b['group'] == 'sources']
                fuel_ids = {s.get('fuel', {}).get('meter_entity') for s in topology['sources']}
                fuel_ids.update(s.get('raw_fuel_meter', {}).get('entity_id') for s in topology['sources'])
                confirmed = confirmed and signature[1] not in fuel_ids
                thermal_confirmed = (signature[3] is not None
                                     and source.get('defrost_signed_power_entity') == signature[3]
                                     and signature[3] not in fuel_ids
                                     and sum(b['entity_id'] == signature[3] for b in bindings if b['role'] not in ('electrical_power','electrical_energy')) == 1)
                signature = (*signature, confirmed, thermal_confirmed)
                previous_signature=self.signatures.get(sid)
                if previous_signature!=signature:
                    # Changes to electrical energy accounting invalidate only
                    # the electrical delta, not the physical defrost/recovery.
                    thermal_indices=(0,2,3,5)
                    if previous_signature is None or any(previous_signature[i]!=signature[i] for i in thermal_indices):
                        interrupt(sid, 'configuration_changed')
                        self.states.pop(sid,None)
                        self.binary_states.pop(sid,None)
                        self.observation_quality.pop(sid,None)
                    else:
                        active=self.states.get(sid) or {}
                        if active.get("start"):active["start"]["energy_valid"]=False
                        if sid in self.recoveries:self.recoveries[sid]["energy_valid"]=False
                    self.signatures[sid]=signature
                def value(role):
                    reading = index.get((sid, role), {})
                    return (reading.get("value") if reading.get("status") == "reported"
                            and reading.get("timestamp") is not None
                            and 0 <= stamp-reading["timestamp"] <= 60 else None)
                binary=self.hass.states.get(signature[0]) if signature[0] else None
                old=self.binary_states.get(sid)
                observed,continuity=observed_binary(binary.state if binary is not None else None,
                    binary.last_changed.timestamp() if binary is not None else None,stamp,old)
                if old is not None and continuity is None:
                    self.states.pop(sid,None)
                    interrupt(sid,"binary_observation_interrupted")
                if observed is None:
                    self.binary_states.pop(sid,None)
                else:
                    self.binary_states[sid]=observed
                sample = {"timestamp": stamp, "active": observed["active"] if observed else None,
                          "electric_kwh": value("electrical_energy"), "supply_c": value("supply_temperature"),
                          "thermal_w": value("thermal_power"), "electric_confirmed": confirmed}
                pending = self.recoveries.get(sid)
                if pending:
                    next_pending, amendment = advance_recovery(pending, sample)
                    if next_pending:
                        self.recoveries[sid] = next_pending
                    else:
                        self.recoveries.pop(sid, None)
                    if amendment:
                        self.journal.amend(pending['event']['event_id'], amendment)
                state, event = observe(self.states.get(sid), sample, boundary_confirmed=confirmed,
                                       thermal_confirmed=thermal_confirmed)
                self.states[sid] = state
                self.observation_quality[sid] = binary_quality(self.observation_quality.get(sid),old,observed,continuity,binary,stamp,state)
                if event:
                    event = {"source_id": sid, "event_id": uuid4().hex, "state_basis":"sampled_ha_binary_transitions", **event}
                    pending, fields = start_recovery(event, sample)
                    self.journal.append({**event, **fields})
                    if pending:
                        self.recoveries[sid] = pending
            try:
                await self.journal.async_flush(stamp)
            except Exception:
                _LOGGER.exception("Could not save defrost observations")

    def overview(self, topology):
        result = {}
        # HA runtime's local timezone, with a fallback for isolated adapters.
        zone = getattr(getattr(self.hass, 'config', None), 'time_zone', None)
        from zoneinfo import ZoneInfo
        tz = ZoneInfo(zone or 'UTC')
        now = dt_util.utcnow().timestamp()
        day = datetime.fromtimestamp(now, tz).date()
        for sid in enabled_sources(topology):
            row = self.journal.overview(sid)
            row['observation_quality']=dict(self.observation_quality.get(sid,{}))
            events = [e for e in self.journal.committed if e['source_id'] == sid and e['end'] <= now]
            row['today'] = summarize([e for e in events if datetime.fromtimestamp(e['end'], tz).date() == day])
            row['retained'] = summarize(events)
            result[sid] = row
        return result

    async def async_stop(self):
        self.closed = True
        if self.cancel:
            self.cancel()
            self.cancel = None
        async with self.lock:
            for pending in self.recoveries.values():
                self.journal.amend(pending['event']['event_id'], {'recovery_status':'interrupted_restart','recovery_s':None})
            self.recoveries.clear()
            try:
                await self.journal.async_flush(dt_util.utcnow().timestamp())
            except Exception:
                _LOGGER.exception("Final defrost journal save failed; pending observations may be lost")
