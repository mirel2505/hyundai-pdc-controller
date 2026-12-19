"""Register the local, administrator-only overview panel."""
from pathlib import Path
import asyncio
import hashlib
import json
from copy import deepcopy
import logging
import time

from homeassistant.components import frontend, panel_custom, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import callback
from homeassistant.util import dt as dt_util
import voluptuous as vol

from .const import DOMAIN
from .embedded_entry import resolve_entry, runtime_entries, update_options
from .topology import empty_topology, TopologyError
from .dashboard_config import snapshot, revision, apply_action
from .configuration_backup import export as export_configuration, prepare as prepare_configuration
from .storage_identity import generation
from .temperature_reader import read_rooms
from .telemetry_reader import read_telemetry
from .live_diagnostics import live_diagnostics
from .area_metrics import overview as area_overview
from .weekly_report import period as weekly_period, comfort as weekly_comfort, manual_records as weekly_manual_records
from .fuel_economics import economic_overview
from .hybrid_cost import candidate_pairs, scenario as hybrid_scenario, observed_overview
from .operation_mode import classify_mode
from .report_inputs import prepare_capture
from .profile_review import review_profile
from .thermal_review import review_curve, review_inertia
from .balance_advice import recommendations
from . import hydraulic_runtime
from .adjustment_session import session_advice
from .universal_emitters import overview as emitter_overview
from ..shared_energy import snapshot as shared_energy_snapshot
from .adjustment_memory import DECISIONS
from .flow_trial import trial_candidate
from .hybrid_evidence import read_modes
from .data_export import CSV_SECTIONS, capture as capture_export, serialize as serialize_export
from .intelligence import summary as intelligence_summary

_LOGGER = logging.getLogger(__name__)

PANEL_PATH = "irpat-efficiency"
ASSET_URL = "/hyundai_controller/thermelyvo/panel.js"
ASSET_FILE = Path(__file__).parent / "frontend" / "panel.js"
MANIFEST_FILE = Path(__file__).parent / "manifest.json"


def _asset_digest():
    return hashlib.sha256(ASSET_FILE.read_bytes()).hexdigest()[:16]


def _installed_version():
    return json.loads(MANIFEST_FILE.read_text(encoding="utf-8"))["version"]


# Short-lived cache for the heavy overview response. The panel re-requests it
# every ~30 s while open; recomputing advice/history synchronously each time
# can stutter modest hardware. 15 s keeps data effectively live, and every
# write command below invalidates the cache before doing its work, so the
# panel never shows pre-write state after the user's own action.
OVERVIEW_CACHE_TTL = 15.0


def _invalidate_overview(hass):
    runtime = hass.data.get(DOMAIN)
    if isinstance(runtime, dict):
        runtime.pop("overview_cache", None)


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/configuration",
    vol.Required("entry_id"): str,
})
@websocket_api.require_admin
@callback
def ws_configuration(hass, connection, msg):
    entry = resolve_entry(hass, msg["entry_id"])
    if not entry or entry.domain != DOMAIN:
        connection.send_error(msg["id"], "invalid_reference", "Unknown THERMELYVO installation")
        return
    connection.send_result(msg["id"], snapshot(hass, entry))


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/configuration_action",
    vol.Required("entry_id"): str,
    vol.Required("revision"): str,
    vol.Required("action"): str,
    vol.Required("payload"): dict,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_configuration_action(hass, connection, msg):
    _invalidate_overview(hass)
    entry = resolve_entry(hass, msg["entry_id"])
    if not entry or entry.domain != DOMAIN:
        connection.send_error(msg["id"], "invalid_reference", "Unknown THERMELYVO installation")
        return
    locks = hass.data[DOMAIN].setdefault("draft_locks", {})
    async with locks.setdefault(entry.entry_id, asyncio.Lock()):
        if msg["revision"] != revision(entry):
            connection.send_error(msg["id"], "configuration_changed", "Configuration changed; reopen setup")
            return
        try:
            if resolve_entry(hass,msg["entry_id"]) is not entry:
                raise TopologyError("configuration_changed")
            p=msg["payload"]
            if msg["action"] == "night_review_hours":
                from .night_report import hours
                if p is None or set(p) != {"start", "end"}:
                    raise TopologyError("invalid_night_hours")
                try:
                    settings = hours(p)
                except ValueError as exc:
                    raise TopologyError("invalid_night_hours") from exc
                if settings != hours(entry.options.get("night_review_hours")):
                    update_options(hass, entry, options={**entry.options, "night_review_hours": settings})
                    from homeassistant.helpers.dispatcher import async_dispatcher_send
                    from ..thermelyvo_bridge import audit_signal
                    async_dispatcher_send(hass, audit_signal(entry.owner))
                connection.send_result(msg["id"], snapshot(hass, entry))
                return
            if msg["action"]=="remove" and p.get("collection")=="sources":
                primary=entry.owner.data.get("prefix")
                if primary and any(s["id"]==p.get("id") and s.get("hub_source",{}).get("prefix")==primary for s in entry.options.get("topology",{}).get("sources",[])):
                    raise TopologyError("legacy_primary")
            updated = apply_action(hass, entry.options.get("topology", empty_topology()),
                                   msg["action"], msg["payload"])
            if updated != entry.options.get("topology", empty_topology()):
                # Monitors read entry.options on each sample; do not unload the
                # sidebar or restart equipment on each confirmed graphical edit.
                update_options(hass, 
                    entry, options={**entry.options, "topology": deepcopy(updated)})
                from homeassistant.helpers.dispatcher import async_dispatcher_send
                from ..thermelyvo_bridge import audit_signal
                async_dispatcher_send(hass,audit_signal(entry.owner))
            connection.send_result(msg["id"], snapshot(hass, entry))
        except TopologyError as exc:
            connection.send_error(msg["id"], str(exc), str(exc))
        except (KeyError, TypeError, ValueError):
            connection.send_error(msg["id"], "invalid_reference", "Invalid configuration fields")


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/overview"})
@websocket_api.require_admin
@callback
def ws_overview(hass, connection, msg):
    """Return configuration only to an authenticated administrator."""
    entries = [entry for entry in runtime_entries(hass)
               if entry.entry_id in hass.data.get(DOMAIN, {}).get("active_entries", set())]
    cache_key = tuple(sorted(entry.entry_id for entry in entries))
    cached = hass.data.get(DOMAIN, {}).get("overview_cache")
    if cached and cached[0] == cache_key and time.monotonic() < cached[1]:
        connection.send_result(msg["id"], cached[2])
        return
    overview = []
    for entry in entries:
        topology = entry.options.get("topology", empty_topology())
        history = hass.data[DOMAIN]["histories"].get(entry.entry_id)
        journal = hass.data[DOMAIN]["journals"].get(entry.entry_id)
        profiles = hass.data[DOMAIN]["profiles"].get(entry.entry_id)
        monitor = hass.data[DOMAIN]["defrost_monitors"].get(entry.entry_id)
        energy = hass.data[DOMAIN]["energy_monitors"].get(entry.entry_id)
        mode_monitor = hass.data[DOMAIN]["mode_monitors"].get(entry.entry_id)
        reports = hass.data[DOMAIN]["report_stores"].get(entry.entry_id)
        intelligence=hass.data[DOMAIN].get("intelligence_monitors",{}).get(entry.entry_id)
        from ..climate_context import current, weather_options
        from homeassistant.util import dt as climate_dt
        climate=current(hass,topology,climate_dt.utcnow().timestamp())
        rooms = read_rooms(hass, topology)
        from .thermal_scope import room_reference_summary
        comfort={mode:room_reference_summary(topology,rooms,mode) for mode in ("heating","cooling")}
        snapshot_at = dt_util.utcnow()
        telemetry = read_telemetry(hass, topology, now=snapshot_at)
        modes = read_modes(hass, topology, snapshot_at.timestamp())
        energy_history = energy.overview(topology, telemetry) if energy else {}
        live = live_diagnostics(topology, telemetry, rooms, snapshot_at.timestamp())
        from .epoch_audit import public_summary
        overview.append({"entry_id": entry.entry_id, "name": entry.title, "topology": topology, "revision": revision(entry),
                         "integration_version": hass.data[DOMAIN].get("integration_version"),
                         "local_alerts": entry.options.get("local_alerts") is True,
                         "outdoor": history.outdoor_overview(topology) if history else None,
                         "balance_advice": session_advice(history.advice(topology, journal.entries, journal.reviews,valve_positions=journal.valve_positions,room_quality_overrides=journal.room_quality_overrides), journal.adjustment_session) if history and journal else {},
                         "adjustment_session": deepcopy(journal.adjustment_session) if journal else None,
                         "valve_positions":deepcopy(journal.valve_positions) if journal else {},
                         "room_quality_overrides":deepcopy(journal.room_quality_overrides) if journal else {},
                         "unchanged_at": deepcopy(journal.unchanged_at) if journal else {},
                         "adjustment_reviews": deepcopy(journal.reviews[-30:]) if journal else [],
                         "profiles": profiles.list_profiles() if profiles else [],
                         "defrost": monitor.overview(topology) if monitor else {},
                         "journal": journal.recent() if journal else [],
                         "hub_hydraulic": hydraulic_runtime.overview(hass,topology,journal) if journal else {},
                         "room_temperatures": rooms, "hub_comfort": comfort, "universal_emitters": emitter_overview(hass, topology, history, rooms, journal.entries if journal else []),
                         "hub_energy": shared_energy_snapshot(hass, entry, topology),
                         "hub_climate": climate,
                         "hub_weather_options": weather_options(hass),
                         "telemetry": telemetry,
                         "reported_modes": modes,
                         "mode_history": mode_monitor.overview(topology) if mode_monitor else {},
                         "building_reports": {k:v for k,v in reports.overview().items() if k != "manual_energy"} if reports else {},
                         "manual_energy": reports.manual_energy() if reports else None,
                         "manual_energy_today": dt_util.now().date().isoformat(),
                         "energy_history": energy_history,
                         "hybrid_observed": observed_overview(topology, energy_history) if energy and not energy.save_failed else {},
                         "energy_daily": energy.daily_overview(topology, telemetry) if energy else {},
                         "energy_save_failed": energy.save_failed if energy else False,
                         "fuel_history": energy.fuel.overview(topology, dt_util.utcnow().timestamp(), dt_util.get_time_zone(hass.config.time_zone)) if energy and dt_util.get_time_zone(hass.config.time_zone) else {},
                         "fuel_save_failed": energy.fuel_save_failed if energy else False,
                         "economics": economic_overview(topology),
                         "hybrid_pairs": candidate_pairs(topology),
                         "live_diagnostics": live,
                         "live_diagnostics_at": snapshot_at.timestamp(),
                         "configuration_audit": public_summary(getattr(history,"configuration_audit",None)),
                         "area_metrics": area_overview(topology, energy_history if energy and not energy.save_failed else {}, live),
                         "history": history.overview(topology) if history else {},
                         "history_save_failed": history.save_failed if history else False,
                         "thermal_diagnostics": history.diagnostics(topology, journal.entries) if history and journal else {},
                         "weather_observations": history.weather_observations(topology) if history else {}})
    hass.data.setdefault(DOMAIN, {})["overview_cache"] = (
        cache_key, time.monotonic() + OVERVIEW_CACHE_TTL, overview)
    connection.send_result(msg["id"], overview)


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/adjustment_session",
    vol.Required("entry_id"): str,
    vol.Required("manifold_id"): str,
    vol.Required("action"): vol.In(("start","ready","cancel","continue")),
    vol.Optional("token"): str,
    vol.Optional("confirmed",default=False): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_adjustment_session(hass, connection, msg):
    _invalidate_overview(hass)
    entry=resolve_entry(hass,msg["entry_id"])
    runtime=hass.data.get(DOMAIN,{})
    journal=runtime.get("journals",{}).get(msg["entry_id"])
    if entry is None or journal is None or msg["entry_id"] not in runtime.get("active_entries",set()):
        connection.send_error(msg["id"],"not_found","No active journal")
        return
    topology=entry.options.get("topology",empty_topology())
    history=runtime.get("histories",{}).get(msg["entry_id"])
    advice={}
    if msg["action"]=="start" and history:
        manifold=next((m for m in topology["manifolds"] if m["id"]==msg["manifold_id"]),None)
        if manifold:
            row=history.advice(topology,journal.entries,journal.reviews,valve_positions=journal.valve_positions,room_quality_overrides=journal.room_quality_overrides).get(manifold["zone_id"],{})
            advice={k:deepcopy(row[k]) for k in ("status","window_start","window_end","advice_basis","rooms") if k in row}
    try:
        result=await journal.async_session_action(topology,msg["manifold_id"],msg["action"],
            token=msg.get("token"),confirmed=msg["confirmed"],advice=advice)
    except ValueError as exc:
        connection.send_error(msg["id"],"invalid_session",str(exc))
        return
    except Exception:
        _LOGGER.exception("Could not save adjustment session")
        connection.send_error(msg["id"],"save_failed","Session save failed")
        return
    if msg["action"] in ("start","ready","cancel"):
        hydraulic_runtime.cancel_window(journal,msg["manifold_id"])
    connection.send_result(msg["id"],{"session":result,"unchanged_at":deepcopy(journal.unchanged_at)})


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/valve_positions",
    vol.Required("entry_id"): str,
    vol.Required("manifold_id"): str,
    vol.Required("fully_open_ids"): [str],
    vol.Required("expected_ids"): [str],
    vol.Required("confirmed"): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_valve_positions(hass,connection,msg):
    _invalidate_overview(hass)
    entry=resolve_entry(hass,msg["entry_id"])
    journal=hass.data.get(DOMAIN,{}).get("journals",{}).get(msg["entry_id"])
    if entry is None or journal is None:
        connection.send_error(msg["id"],"not_found","No active journal")
        return
    try:
        result=await journal.async_set_valve_positions(entry.options.get("topology",empty_topology()),
            msg["manifold_id"],msg["fully_open_ids"],msg["expected_ids"],confirmed=msg["confirmed"])
    except ValueError as exc:
        connection.send_error(msg["id"],"invalid_position",str(exc))
        return
    except Exception:
        _LOGGER.exception("Could not save valve positions")
        connection.send_error(msg["id"],"save_failed","Valve positions not saved")
        return
    connection.send_result(msg["id"],result)


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/room_quality_override",
    vol.Required("entry_id"): str,
    vol.Required("room_id"): str,
    vol.Required("decision"): vol.Any(None, vol.In(("confirmed_ok", "excluded"))),
    vol.Required("confirmed"): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_room_quality_override(hass,connection,msg):
    _invalidate_overview(hass)
    entry=resolve_entry(hass,msg["entry_id"])
    journal=hass.data.get(DOMAIN,{}).get("journals",{}).get(msg["entry_id"])
    if entry is None or journal is None:
        connection.send_error(msg["id"],"not_found","No active journal")
        return
    topology=entry.options.get("topology",empty_topology())
    if msg["room_id"] not in {r["id"] for r in topology.get("rooms",[])}:
        connection.send_error(msg["id"],"invalid_room","Unknown room")
        return
    try:
        result=await journal.async_set_room_quality_override(msg["room_id"],msg["decision"],confirmed=msg["confirmed"])
    except ValueError as exc:
        connection.send_error(msg["id"],"invalid_override",str(exc))
        return
    except Exception:
        _LOGGER.exception("Could not save room quality override")
        connection.send_error(msg["id"],"save_failed","Room quality override not saved")
        return
    connection.send_result(msg["id"],result)

@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/journal_append",
    vol.Required("entry_id"): str,
    vol.Required("manifold_id"): str,
    vol.Required("readings"): {str: vol.Any(int, float, None)},
    vol.Required("phase"): vol.In(("observation", "before", "after", "adjustment")),
    vol.Optional("previous_id"): str,
    vol.Optional("adjusted_circuit_ids"): [str],
    vol.Optional("fully_open_ids"): [str],
    vol.Optional("manifold_total_lmin"): vol.Any(int, float),
    vol.Optional("source_total_m3h"): vol.Any(int, float),
    vol.Optional("source_flow_entity_id"): str,
    vol.Optional("hub_workflow",default=False): bool,
    vol.Optional("measurement_token"): str,
    vol.Optional("session_token"): str,
    vol.Optional("unchanged_valves",default=False): bool,
    vol.Optional("note", default=""): vol.All(str, vol.Length(max=2000)),
    vol.Optional("entered_readings"): {str: {vol.Required("value"): vol.Any(int, float),
                                              vol.Required("unit"): vol.In(("l/min", "gpm"))}},
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_journal_append(hass, connection, msg):
    """Save a manual observation, never control hardware."""
    _invalidate_overview(hass)
    entry = resolve_entry(hass, msg["entry_id"])
    journal = hass.data.get(DOMAIN, {}).get("journals", {}).get(msg["entry_id"])
    if entry is None or entry.domain != DOMAIN or journal is None:
        connection.send_error(msg["id"], "not_found", "No active journal")
        return
    topology = entry.options.get("topology", empty_topology())
    rooms = read_rooms(hass, topology)
    manifold = next((m for m in topology["manifolds"] if m["id"] == msg["manifold_id"]), None)
    zone = next((z for z in topology["zones"] if manifold and z["id"] == manifold["zone_id"]), None)
    context = {"room_temperatures": rooms, "zone": zone,
               "telemetry": read_telemetry(hass, topology)}
    try:
        source_total = msg.get("source_total_m3h")
        source_entity = msg.get("source_flow_entity_id")
        if source_entity is not None:
            if source_total is not None or not source_entity.startswith("sensor."):
                raise ValueError("invalid_source_flow")
            # Fresh re-read at the moment of saving. An unchanged
            # Modbus flow value is still current while the entity is
            # available and communication is proven; only a dead link
            # or an unavailable entity blocks the save.
            sample = hydraulic_runtime.flow_sample(hass, source_entity, topology)
            if sample["value"] is None:
                raise ValueError("unavailable_source_flow")
            source_total = sample["value"]
            context["source_flow"] = {"method": "sensor", "entity_id": source_entity,
                "value_m3h": source_total, "reported_at": sample["timestamp"],
                "report_age_seconds": sample["age_seconds"],
                "freshness_basis": sample["basis"]}
            if msg["hub_workflow"]:
                window,signature=hydraulic_runtime.finish_window(hass,journal,topology,msg["manifold_id"],source_entity,msg.get("measurement_token"))
                source_total=window["median_m3h"]
                context["source_flow"].update(value_m3h=source_total,window=window,topology_signature=signature,
                                              unchanged_valves=msg["unchanged_valves"] and msg["phase"]=="observation")
        elif source_total is not None:
            context["source_flow"] = {"method": "manual", "value_m3h": source_total,
                                      "window":{"status":"manual_unverified"}, "unchanged_valves":msg["unchanged_valves"] and msg["phase"]=="observation"}
        elif msg["hub_workflow"]:
            context["source_flow"] = {"method":"unknown","window":{"status":"unavailable"}, "unchanged_valves":msg["unchanged_valves"] and msg["phase"]=="observation"}
        result = await journal.async_append(
            topology, msg["manifold_id"], msg["readings"],
            phase=msg["phase"], previous_id=msg.get("previous_id"),
            adjusted_circuit_ids=msg.get("adjusted_circuit_ids"), fully_open_ids=msg.get("fully_open_ids"),
            manifold_total_lmin=msg.get("manifold_total_lmin"),
            source_total_m3h=source_total,
            note=msg["note"], context=context, hub_workflow=msg["hub_workflow"], session_token=msg.get("session_token"),
            entered_readings=msg.get("entered_readings"),
        )
    except ValueError as exc:
        connection.send_error(msg["id"], "invalid_observation", str(exc))
        return
    except Exception:
        _LOGGER.exception("Could not save hydraulic observation")
        connection.send_error(msg["id"], "save_failed", "Journal save failed")
        return
    if msg["hub_workflow"]:
        hydraulic_runtime.cancel_window(journal,msg["manifold_id"])
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/measurement_start",
    vol.Required("entry_id"): str,
    vol.Required("manifold_id"): str,
    vol.Required("entity_id"): str,
})
@websocket_api.require_admin
@callback
def ws_measurement_start(hass,connection,msg):
    _invalidate_overview(hass)
    entry=resolve_entry(hass,msg["entry_id"])
    journal=hass.data.get(DOMAIN,{}).get("journals",{}).get(msg["entry_id"])
    if entry is None or journal is None:
        connection.send_error(msg["id"],"not_found","No active journal")
        return
    try:
        result=hydraulic_runtime.start_window(hass,journal,entry.options.get("topology",empty_topology()),msg["manifold_id"],msg["entity_id"])
    except ValueError as exc:
        connection.send_error(msg["id"],"invalid_observation",str(exc))
        return
    connection.send_result(msg["id"],result)


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/profile_create",
    vol.Required("entry_id"): str,
    vol.Required("zone_id"): str,
    vol.Required("name"): vol.All(str, vol.Length(min=1, max=120)),
    vol.Required("mode"): vol.In(("heating", "cooling")),
    vol.Required("snapshot_ids"): [str],
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_profile_create(hass, connection, msg):
    """Persist a manual profile from existing journal observations."""
    _invalidate_overview(hass)
    entry = resolve_entry(hass, msg["entry_id"])
    runtime = hass.data.get(DOMAIN, {})
    profiles = runtime.get("profiles", {}).get(msg["entry_id"])
    journal = runtime.get("journals", {}).get(msg["entry_id"])
    if entry is None or entry.domain != DOMAIN or profiles is None or journal is None:
        connection.send_error(msg["id"], "not_found", "No active profile store")
        return
    try:
        result = await profiles.async_create(
            entry.options.get("topology", empty_topology()), msg["zone_id"], msg["name"],
            msg["mode"], msg["snapshot_ids"], journal.entries,
        )
    except ValueError as exc:
        connection.send_error(msg["id"], "invalid_profile", str(exc))
        return
    except Exception:
        _LOGGER.exception("Could not save reference profile")
        connection.send_error(msg["id"], "save_failed", "Profile save failed")
        return
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/report_capture",
    vol.Required("entry_id"): str,
    vol.Required("name"): vol.All(str, vol.Length(min=1, max=120)),
    vol.Required("start"): int,
    vol.Required("end"): int,
    vol.Required("boundary_id"): vol.All(str, vol.Length(min=1, max=120)),
    vol.Required("thermal_kwh"): vol.Any(int, float),
    vol.Optional("electric_kwh"): vol.Any(int, float),
    vol.Required("reviewed"): bool,
    vol.Optional("note", default=""): vol.All(str, vol.Length(max=2000)),
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_report_capture(hass, connection, msg):
    """Capture retained temperatures and explicitly reviewed manual net heat."""
    _invalidate_overview(hass)
    entry = resolve_entry(hass, msg["entry_id"])
    runtime = hass.data.get(DOMAIN, {})
    reports = runtime.get("report_stores", {}).get(msg["entry_id"])
    history = runtime.get("histories", {}).get(msg["entry_id"])
    if entry is None or entry.domain != DOMAIN or reports is None or history is None:
        connection.send_error(msg["id"], "not_found", "No active report history")
        return
    topology = entry.options.get("topology", empty_topology())
    try:
        if history.save_failed or history.configuration_hash != history.fingerprint(topology):
            raise ValueError("configuration_changed")
        inputs = prepare_capture(topology, history.data, msg["start"], msg["end"],
                                 now=dt_util.utcnow().timestamp(),
                                 configuration_since=history.configuration_since)
        result = await reports.async_capture(
            msg["name"], inputs["indoor"], inputs["outdoor"], msg["start"], msg["end"],
            measurement_signature=inputs["measurement_signature"], room_ids=inputs["room_ids"],
            boundary_id=msg["boundary_id"], thermal_kwh=msg["thermal_kwh"],
            electric_kwh=msg.get("electric_kwh"), reviewed=msg["reviewed"], note=msg["note"])
    except ValueError as exc:
        connection.send_error(msg["id"], "invalid_observation", str(exc))
        return
    except Exception:
        _LOGGER.exception("Could not save building observation")
        connection.send_error(msg["id"], "save_failed", "Report save failed")
        return
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/report_compare",
    vol.Required("entry_id"): str,
    vol.Required("name"): vol.All(str, vol.Length(min=1, max=120)),
    vol.Required("before_id"): str,
    vol.Required("after_id"): str,
    vol.Required("intervention_at"): vol.Any(int, float),
    vol.Optional("intervention_id"): str,
    vol.Required("comparable"): bool,
    vol.Optional("note", default=""): vol.All(str, vol.Length(max=2000)),
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_report_compare(hass, connection, msg):
    """Compare saved server-side observations; never accept client-computed values."""
    entry = resolve_entry(hass, msg["entry_id"])
    reports = hass.data.get(DOMAIN, {}).get("report_stores", {}).get(msg["entry_id"])
    if entry is None or entry.domain != DOMAIN or reports is None:
        connection.send_error(msg["id"], "not_found", "No active report store")
        return
    try:
        result = await reports.async_compare(
            msg["before_id"], msg["after_id"], name=msg["name"],
            intervention_at=msg["intervention_at"], comparable=msg["comparable"], note=msg["note"],
            intervention_id=msg.get("intervention_id"))
    except ValueError as exc:
        connection.send_error(msg["id"], "invalid_comparison", str(exc))
        return
    except Exception:
        _LOGGER.exception("Could not save building comparison")
        connection.send_error(msg["id"], "save_failed", "Report save failed")
        return
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/export_data",
    vol.Required("entry_id"): str,
    vol.Required("format"): vol.In(("json", "csv")),
    vol.Optional("section"): vol.In(CSV_SECTIONS),
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_export_data(hass, connection, msg):
    """Return a read-only export on explicit request, for administrators only."""
    entry = resolve_entry(hass, msg["entry_id"])
    runtime = hass.data.get(DOMAIN, {})
    if (entry is None or entry.domain != DOMAIN
            or entry.entry_id not in runtime.get("active_entries", set())):
        connection.send_error(msg["id"], "not_found", "No active installation")
        return
    try:
        snapshot = capture_export(entry.entry_id, entry.title,
                                  entry.options.get("topology", empty_topology()),
                                  runtime, dt_util.utcnow().timestamp())
        result = await hass.async_add_executor_job(
            serialize_export, snapshot, msg["format"], msg.get("section"))
    except ValueError as exc:
        connection.send_error(msg["id"], "invalid_export", str(exc))
        return
    except Exception:
        _LOGGER.exception("Could not prepare THERMELYVO export")
        connection.send_error(msg["id"], "export_failed", "Export preparation failed")
        return
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/profile_review",
    vol.Required("entry_id"): str,
    vol.Required("profile_id"): str,
    vol.Required("snapshot_id"): str,
})
@websocket_api.require_admin
@callback
def ws_profile_review(hass, connection, msg):
    """Compare stored references with observations; never adjust equipment."""
    runtime = hass.data.get(DOMAIN, {})
    entry = resolve_entry(hass, msg["entry_id"])
    if (entry is None or entry.domain != DOMAIN
            or entry.entry_id not in runtime.get("active_entries", set())):
        connection.send_error(msg["id"], "not_found", "No active installation")
        return
    profiles = runtime.get("profiles", {}).get(entry.entry_id)
    journal = runtime.get("journals", {}).get(entry.entry_id)
    if profiles is None or journal is None:
        connection.send_error(msg["id"], "not_found", "No active profile or journal")
        return
    profile = next((p for p in profiles.profiles if p["id"] == msg["profile_id"]), None)
    snapshot = next((s for s in journal.entries if s["id"] == msg["snapshot_id"]), None)
    if profile is None or snapshot is None:
        connection.send_error(msg["id"], "not_found", "No stored reference or observation")
        return
    try:
        result = review_profile(entry.options.get("topology", empty_topology()), profile, snapshot)
    except ValueError as exc:
        connection.send_error(msg["id"], "invalid_comparison", str(exc))
        return
    connection.send_result(msg["id"], result)


def _thermal_review_inputs(hass, entry_id):
    runtime = hass.data.get(DOMAIN, {})
    entry = resolve_entry(hass, entry_id)
    if (entry is None or entry.domain != DOMAIN
            or entry_id not in runtime.get("active_entries", set())):
        raise ValueError("inactive_entry")
    history = runtime.get("histories", {}).get(entry_id)
    journal = runtime.get("journals", {}).get(entry_id)
    topology = entry.options.get("topology", empty_topology())
    if (history is None or journal is None or history.save_failed
            or history.configuration_hash != history.fingerprint(topology)):
        raise ValueError("configuration_changed")
    if journal.adjustment_session is not None:
        raise ValueError("adjustment_session_active")
    return topology, history, journal


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/curve_review",
    vol.Required("entry_id"): str,
    vol.Required("zone_id"): str,
    vol.Required("end"): int,
    vol.Required("starts"): [int],
    vol.Required("reviewed"): bool,
})
@websocket_api.require_admin
@callback
def ws_curve_review(hass, connection, msg):
    try:
        topology, history, journal = _thermal_review_inputs(hass, msg["entry_id"])
        result = review_curve(topology, history.data, journal.entries, msg["zone_id"],
                              msg["end"], msg["starts"], now=dt_util.utcnow().timestamp(),
                              since=history.configuration_since, reviewed=msg["reviewed"], reviews=journal.reviews)
    except ValueError as exc:
        connection.send_error(msg["id"], "invalid_review", str(exc))
        return
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/inertia_review",
    vol.Required("entry_id"): str,
    vol.Required("room_id"): str,
    vol.Required("start"): int,
    vol.Required("end"): int,
    vol.Required("heat_off_confirmed"): bool,
    vol.Required("comparable"): bool,
})
@websocket_api.require_admin
@callback
def ws_inertia_review(hass, connection, msg):
    try:
        topology, history, _ = _thermal_review_inputs(hass, msg["entry_id"])
        result = review_inertia(topology, history.data, msg["room_id"], msg["start"], msg["end"],
                                now=dt_util.utcnow().timestamp(), since=history.configuration_since,
                                heat_off_confirmed=msg["heat_off_confirmed"], comparable=msg["comparable"])
    except ValueError as exc:
        connection.send_error(msg["id"], "invalid_review", str(exc))
        return
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/adjustment_review",
    vol.Required("entry_id"): str,
    vol.Required("zone_id"): str,
    vol.Required("snapshot_id"): str,
    vol.Required("revision"): str,
    vol.Required("token"): vol.All(str, vol.Length(min=64, max=64)),
    vol.Required("decision"): vol.In(DECISIONS),
    vol.Required("confirmed"): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_adjustment_review(hass, connection, msg):
    """Store reviewed evidence only; no physical reversal."""
    _invalidate_overview(hass)
    try:
        topology, history, journal = _thermal_review_inputs(hass, msg["entry_id"])
        entry = resolve_entry(hass, msg["entry_id"])
        epoch = history.configuration_since
        now = dt_util.utcnow().timestamp()
        def evaluate(entries):
            if (msg["revision"] != revision(entry) or history.save_failed
                    or history.configuration_since != epoch
                    or history.configuration_hash != history.fingerprint(topology)):
                raise ValueError("configuration_changed")
            rows = recommendations(topology, history.data, now, entries, epoch)
            effect = dict(rows.get(msg["zone_id"], {}).get("adjustment_effect", {}))
            effect.pop("review_token", None)
            return effect
        result = await journal.async_review(
            evaluate, snapshot_id=msg["snapshot_id"], token=msg["token"],
            decision=msg["decision"], confirmed=msg["confirmed"], epoch=epoch, now=now)
    except (ValueError, KeyError, TypeError) as exc:
        connection.send_error(msg["id"], "invalid_review", str(exc))
        return
    except Exception:
        _LOGGER.exception("Could not save adjustment review")
        connection.send_error(msg["id"], "save_failed", "Review save failed")
        return
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/flow_trial",
    vol.Required("entry_id"): str,
    vol.Required("zone_id"): str,
    vol.Required("room_id"): str,
    vol.Required("revision"): str,
    vol.Optional("selected_source_id"): str,
    vol.Required("source_min"): vol.Any(int, float),
    vol.Required("source_max"): vol.Any(int, float),
    vol.Required("loop_min"): vol.Any(int, float),
    vol.Required("loop_max"): vol.Any(int, float),
    vol.Required("confirmed"): bool,
})
@websocket_api.require_admin
@callback
def ws_flow_trial(hass, connection, msg):
    """Recompute one advisory trial using fresh observations; never write."""
    try:
        topology, history, journal = _thermal_review_inputs(hass, msg["entry_id"])
        entry = resolve_entry(hass, msg["entry_id"])
        if msg["revision"] != revision(entry):
            raise ValueError("configuration_changed")
        now = dt_util.utcnow().timestamp()
        result = trial_candidate(
            topology, history.advice(topology, journal.entries, journal.reviews, valve_positions=journal.valve_positions,room_quality_overrides=journal.room_quality_overrides),
            journal.reviews, history.configuration_since, journal.entries,
            read_telemetry(hass, topology), now, msg["zone_id"], msg["room_id"],
            series=history.data, modes=read_modes(hass, topology, now),
            selected_source_id=msg.get("selected_source_id"),
            **{key: msg[key] for key in ("source_min", "source_max", "loop_min", "loop_max", "confirmed")})
    except (ValueError, KeyError, TypeError) as exc:
        connection.send_error(msg["id"], "invalid_review", str(exc))
        return
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/manual_energy",
    vol.Required("entry_id"): str,
    vol.Required("action"): vol.In(("add", "edit", "delete")),
    vol.Required("revision"): str,
    vol.Optional("record_id"): str,
    vol.Optional("fields"): dict,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_manual_energy(hass, connection, msg):
    _invalidate_overview(hass)
    runtime = hass.data.get(DOMAIN, {})
    eid = msg["entry_id"]
    store = runtime.get("report_stores", {}).get(eid)
    if not store or eid not in runtime.get("active_entries", set()):
        connection.send_error(msg["id"], "invalid_reference", "No active installation")
        return
    try:
        fields = dict(msg.get("fields", {}))
        # Never trust a client-provided source label. Keep the historical identity
        # on edits even when its equipment has since been removed.
        fields.pop("source_name", None)
        sid = fields.get("source_id")
        if sid is not None and msg["action"] != "delete":
            entry = resolve_entry(hass, eid)
            sources = entry.options.get("topology", empty_topology())["sources"]
            source = next((s for s in sources if s["id"] == sid), None)
            old = next((r for r in store.manual_energy()["records"]
                        if r["id"] == msg.get("record_id") and r.get("source_id") == sid), None)
            if source is None and (msg["action"] != "edit" or old is None):
                raise ValueError("invalid_source")
            fields["source_name"] = source["name"] if source else old["source_name"]
        result = await store.async_manual_energy(
            action=msg["action"], expected_revision=msg["revision"], today=dt_util.now().date(),
            fields=fields, identifier=msg.get("record_id"))
    except (ValueError, KeyError, TypeError) as exc:
        connection.send_error(msg["id"], "invalid_manual_energy", str(exc))
        return
    except Exception:
        _LOGGER.exception("Could not save manual energy ledger")
        connection.send_error(msg["id"], "save_failed", "Manual ledger save failed")
        return
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/room_chart",
    vol.Required("entry_id"): str,
    vol.Required("room_id"): str,
    vol.Required("revision"): str,
    vol.Required("hours"): vol.In((24, 48, 72, 168, 720, 8760)),
    vol.Required("mode"): vol.In(("heating", "cooling")),
})
@websocket_api.require_admin
@callback
def ws_room_chart(hass, connection, msg):
    runtime = hass.data.get(DOMAIN, {})
    eid = msg["entry_id"]
    entry = resolve_entry(hass, eid)
    history = runtime.get("histories", {}).get(eid)
    if (entry is None or entry.domain != DOMAIN or history is None
            or eid not in runtime.get("active_entries", set())
            or revision(entry) != msg["revision"]):
        connection.send_error(msg["id"], "invalid_reference", "Refresh configuration")
        return
    try:
        result = history.chart(entry.options.get("topology", empty_topology()),
                               msg["room_id"], msg["hours"], msg["mode"])
    except (ValueError, KeyError, TypeError):
        connection.send_error(msg["id"], "invalid_chart", "Invalid room chart")
        return
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/hybrid_cost",
    vol.Required("entry_id"): str,
    vol.Required("revision"): str,
    vol.Required("heat_pump_id"): str,
    vol.Required("fuel_source_id"): str,
    vol.Required("fields"): dict,
})
@websocket_api.require_admin
@callback
def ws_hybrid_cost(hass, connection, msg):
    entry = resolve_entry(hass, msg["entry_id"])
    if (entry is None or entry.domain != DOMAIN
            or entry.entry_id not in hass.data.get(DOMAIN, {}).get("active_entries", set())
            or revision(entry) != msg["revision"]):
        connection.send_error(msg["id"], "invalid_reference", "Refresh configuration")
        return
    try:
        result = hybrid_scenario(entry.options.get("topology", empty_topology()),
                                 msg["heat_pump_id"], msg["fuel_source_id"], msg["fields"])
    except (ValueError, KeyError, TypeError):
        connection.send_error(msg["id"], "invalid_scenario", "Check scenario values and units")
        return
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/local_alerts",
    vol.Required("entry_id"): str,
    vol.Required("revision"): str,
    vol.Required("enabled"): bool,
    vol.Required("previous"): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_local_alerts(hass, connection, msg):
    _invalidate_overview(hass)
    runtime = hass.data.get(DOMAIN, {})
    entry = resolve_entry(hass, msg["entry_id"])
    if entry is None or entry.domain != DOMAIN or entry.entry_id not in runtime.get("active_entries", set()):
        connection.send_error(msg["id"], "invalid_reference", "No active installation")
        return
    async with runtime.setdefault("draft_locks", {}).setdefault(entry.entry_id, asyncio.Lock()):
        if revision(entry) != msg["revision"] or (entry.options.get("local_alerts") is True) != msg["previous"]:
            connection.send_error(msg["id"], "configuration_changed", "Refresh configuration")
            return
        update_options(hass, entry, options={**entry.options, "local_alerts":msg["enabled"]})
        connection.send_result(msg["id"], {"enabled": entry.options.get("local_alerts") is True})


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/intervention_add",
    vol.Required("entry_id"): str,
    vol.Required("fields"): dict,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_intervention_add(hass, connection, msg):
    _invalidate_overview(hass)
    runtime = hass.data.get(DOMAIN, {})
    entry = resolve_entry(hass, msg["entry_id"])
    reports = runtime.get("report_stores", {}).get(msg["entry_id"])
    if entry is None or entry.domain != DOMAIN or reports is None or entry.entry_id not in runtime.get("active_entries", set()):
        connection.send_error(msg["id"], "not_found", "No active report store")
        return
    try:
        result = await reports.async_add_intervention(msg["fields"], dt_util.utcnow().timestamp())
    except (ValueError,TypeError,KeyError) as exc:
        connection.send_error(msg["id"], "invalid_intervention", str(exc))
        return
    except Exception:
        _LOGGER.exception("Could not save intervention")
        connection.send_error(msg["id"], "save_failed", "Intervention save failed")
        return
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/configuration_backup",
    vol.Required("entry_id"): str,
    vol.Required("revision"): str,
    vol.Required("action"): vol.In(("export","preview","restore")),
    vol.Optional("content"): vol.All(str, vol.Length(max=262144)),
    vol.Optional("token"): str,
    vol.Optional("confirmed"): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_configuration_backup(hass, connection, msg):
    _invalidate_overview(hass)
    runtime=hass.data.get(DOMAIN,{})
    entry=resolve_entry(hass, msg["entry_id"])
    if entry is None or entry.domain!=DOMAIN or entry.entry_id not in runtime.get("active_entries",set()):
        connection.send_error(msg["id"],"invalid_reference","No active installation")
        return
    async with runtime.setdefault("draft_locks",{}).setdefault(entry.entry_id,asyncio.Lock()):
        if revision(entry)!=msg["revision"]:
            connection.send_error(msg["id"],"configuration_changed","Refresh configuration")
            return
        try:
            topology=entry.options.get("topology",empty_topology())
            if msg["action"]=="export":
                result={"content":export_configuration(topology,entry.entry_id,generation(entry)),
                        "filename":"thermelyvo-configuration.json"}
            else:
                updated,result=prepare_configuration(topology,msg["content"],entry.entry_id,generation(entry),msg["revision"])
                if msg["action"]=="restore":
                    if msg.get("confirmed") is not True or msg.get("token")!=result["token"]:
                        raise ValueError("review_required")
                    if updated!=topology:
                        update_options(hass, entry,options={**entry.options,"topology":updated})
                    result={"restored":True,"count":result["count"],"revision":revision(entry)}
            connection.send_result(msg["id"],result)
        except (ValueError,TypeError,KeyError,RecursionError) as exc:
            connection.send_error(msg["id"],"invalid_configuration_backup",str(exc))


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/weekly_report",
    vol.Required("entry_id"): str,
    vol.Required("mode"): vol.In(("heating","cooling")),
})
@websocket_api.require_admin
@callback
def ws_weekly_report(hass, connection, msg):
    runtime=hass.data.get(DOMAIN,{})
    entry=resolve_entry(hass, msg["entry_id"])
    if entry is None or entry.domain!=DOMAIN or entry.entry_id not in runtime.get("active_entries",set()):
        connection.send_error(msg["id"],"invalid_reference","No active installation")
        return
    tz=dt_util.get_time_zone(hass.config.time_zone)
    if tz is None:
        connection.send_error(msg["id"],"invalid_timezone","No valid HA time zone")
        return
    topology=entry.options.get("topology",empty_topology())
    now=dt_util.utcnow().timestamp()
    history=runtime["histories"][entry.entry_id]
    energy=runtime["energy_monitors"][entry.entry_id]
    reports=runtime["report_stores"][entry.entry_id]
    first,stop,_,_=weekly_period(now,tz)
    dates={"week":(first,stop)}
    result=weekly_comfort(topology,history.data,history.configuration_hash if not history.save_failed else None,
                          history.configuration_since,history.fingerprint(topology),now,tz,msg["mode"])
    result["electricity"]=energy.overview(topology,read_telemetry(hass,topology),dates=dates,now=now) if not energy.save_failed else {}
    result["fuel"]=energy.fuel.overview(topology,now,tz,dates=dates) if not energy.fuel_save_failed else {}
    result["manual_records"]=weekly_manual_records(reports.manual_energy()["records"],first,stop)
    result["storage_warnings"]={"temperature":history.save_failed,"electricity":energy.save_failed,"fuel":energy.fuel_save_failed}
    connection.send_result(msg["id"],result)


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/intelligence",
    vol.Required("entry_id"): str,
    vol.Optional("offset", default=0): vol.All(int, vol.Range(min=0,max=2160)),
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_intelligence(hass, connection, msg):
    runtime=hass.data.get(DOMAIN,{})
    monitor=runtime.get("intelligence_monitors",{}).get(msg["entry_id"])
    if monitor is None or msg["entry_id"] not in runtime.get("active_entries",set()):
        connection.send_error(msg["id"],"invalid_reference","No active installation")
        return
    entry=resolve_entry(hass, msg["entry_id"])
    journal=runtime["journals"][msg["entry_id"]]
    now=dt_util.utcnow().timestamp()
    data,rows=monitor.overview_snapshot(now,msg["offset"],
        topology=entry.options.get("topology",empty_topology()),journal=journal.entries)
    initial_revision=revision(entry)
    data["summary"]=await hass.async_add_executor_job(intelligence_summary,rows,now)
    # Cache only the latest analyzed forecast from this exact configuration.
    if revision(entry)==initial_revision and not monitor.save_failed:
        history=runtime.get("histories",{}).get(entry.entry_id)
        topology=entry.options.get("topology",empty_topology())
        if history and not history.save_failed and history.configuration_hash==history.fingerprint(topology):
            monitor.hub_forecast_cache={"epoch":f"{getattr(history,'configuration_epoch_hash',None) or history.configuration_hash}:{history.configuration_since}","hour":int(now)//3600*3600,
                                        "forecasts":data["summary"].get("30d",{}).get("weather_predictions",[])}
        else:monitor.hub_forecast_cache=None
        from ..predictive_advice import snapshot as predictive_snapshot
        data["hub_prediction"]=predictive_snapshot(hass,entry,topology)
    if runtime.get("intelligence_monitors",{}).get(msg["entry_id"]) is not monitor or msg["entry_id"] not in runtime.get("active_entries",set()):
        connection.send_error(msg["id"],"invalid_reference","Installation changed during analysis")
        return
    connection.send_result(msg["id"],data)


async def async_register(hass):
    """Register the API and static asset once per HA runtime."""
    runtime = hass.data[DOMAIN]
    if not runtime.get("static_registered"):
        digest = await hass.async_add_executor_job(_asset_digest)
        runtime["integration_version"] = await hass.async_add_executor_job(_installed_version)
        runtime["panel_asset_url"] = f"/hyundai_controller/thermelyvo/{digest}/panel.js"
        await hass.http.async_register_static_paths([
            StaticPathConfig(runtime["panel_asset_url"], str(ASSET_FILE), False)
        ])
        runtime["static_registered"] = True
    if not runtime.get("api_registered"):
        websocket_api.async_register_command(hass, ws_configuration)
        websocket_api.async_register_command(hass, ws_configuration_action)
        websocket_api.async_register_command(hass, ws_configuration_backup)
        websocket_api.async_register_command(hass, ws_weekly_report)
        websocket_api.async_register_command(hass, ws_intelligence)
        websocket_api.async_register_command(hass, ws_overview)
        websocket_api.async_register_command(hass, ws_adjustment_session)
        websocket_api.async_register_command(hass, ws_valve_positions)
        websocket_api.async_register_command(hass, ws_room_quality_override)
        websocket_api.async_register_command(hass, ws_journal_append)
        websocket_api.async_register_command(hass, ws_measurement_start)
        websocket_api.async_register_command(hass, ws_adjustment_review)
        websocket_api.async_register_command(hass, ws_flow_trial)
        websocket_api.async_register_command(hass, ws_profile_create)
        websocket_api.async_register_command(hass, ws_profile_review)
        websocket_api.async_register_command(hass, ws_curve_review)
        websocket_api.async_register_command(hass, ws_inertia_review)
        websocket_api.async_register_command(hass, ws_manual_energy)
        websocket_api.async_register_command(hass, ws_room_chart)
        websocket_api.async_register_command(hass, ws_hybrid_cost)
        websocket_api.async_register_command(hass, ws_local_alerts)
        websocket_api.async_register_command(hass, ws_report_capture)
        websocket_api.async_register_command(hass, ws_report_compare)
        websocket_api.async_register_command(hass, ws_intervention_add)
        websocket_api.async_register_command(hass, ws_export_data)
        runtime["api_registered"] = True
    # Termic Hub mounts the native custom element itself.


@callback
def async_remove(hass):
    """No separate sidebar panel to remove."""
    return None
