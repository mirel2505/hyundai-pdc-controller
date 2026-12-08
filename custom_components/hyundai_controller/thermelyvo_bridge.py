"""Explicit local transfer of ThermelYVO into Termic Hub.
No equipment commands. Source data is never deleted or overwritten.
The legacy integration must be disabled and unloaded before copying.
"""
from __future__ import annotations

import asyncio
from copy import deepcopy
from importlib.util import find_spec
from pathlib import Path
import logging
from uuid import uuid4

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import callback
from homeassistant.helpers.storage import Store

DOMAIN = "hyundai_controller"
LEGACY = "irpat_efficiency"
EMBEDDED = "hyundai_controller_thermelyvo"
OPTION = "thermelyvo_embedded"
BRIDGE = "hyundai_controller_thermelyvo_bridge"
UPSTREAM = "0.1.0-rc.5"
_LOGGER = logging.getLogger(__name__)


def available():
    return find_spec(f"{__package__}.thermelyvo_engine") is not None


def runtime(hass):
    return hass.data.setdefault(BRIDGE, {"locks": {}, "owners": {}})


def lock(hass, entry):
    return runtime(hass)["locks"].setdefault(entry.entry_id, asyncio.Lock())


def old_entries(hass):
    return list(hass.config_entries.async_entries(LEGACY))


def old_active(hass):
    return bool(hass.data.get(LEGACY, {}).get("active_entries")) or any(
        e.state is ConfigEntryState.LOADED for e in old_entries(hass))


def stopped(entry):
    return entry.disabled_by is not None and entry.state is ConfigEntryState.NOT_LOADED


def owner_for(hass, entry_id):
    entry = hass.config_entries.async_get_entry(entry_id)
    if entry is None or entry.domain != DOMAIN or entry.state is not ConfigEntryState.LOADED:
        return None
    return entry


async def _start(hass, owner):
    info = owner.options.get(OPTION)
    if info is None:
        return False
    if not available():
        raise RuntimeError("Embedded engine package missing")
    if old_active(hass) or any(not stopped(e) for e in old_entries(hass)):
        raise RuntimeError("Disable the legacy ThermelYVO entry before enabling the embedded engine")
    from . import thermelyvo_engine as engine
    from .thermelyvo_engine.embedded_entry import EntryView
    data = hass.data.setdefault(EMBEDDED, {})
    views = data.setdefault("entry_views", {})
    sid = info["source_entry_id"]
    existing = views.get(sid)
    if existing is not None and existing.owner_id != owner.entry_id:
        raise RuntimeError("ThermelYVO installation already assigned")
    if sid in data.get("active_entries", set()):
        return True
    view = EntryView(hass, owner.entry_id)
    views[sid] = view
    try:
        if not await engine.async_setup_entry(hass, view):
            raise RuntimeError("Embedded engine did not initialize")
    except BaseException:
        if not any(sid in data.get(k, {}) for k, _, _ in engine._COMPONENTS):
            views.pop(sid, None)
        raise
    runtime(hass)["owners"][owner.entry_id] = sid
    return True


async def async_start_embedded(hass, owner):
    async with lock(hass, owner):
        return await _start(hass, owner)


async def async_stop_embedded(hass, owner):
    async with lock(hass, owner):
        info = owner.options.get(OPTION)
        if not info or not available():
            return True
        from . import thermelyvo_engine as engine
        data = hass.data.get(EMBEDDED, {})
        sid = info["source_entry_id"]
        view = data.get("entry_views", {}).get(sid)
        if view is None:
            return True
        if not await engine.async_unload_entry(hass, view):
            return False
        data.get("entry_views", {}).pop(sid, None)
        runtime(hass)["owners"].pop(owner.entry_id, None)
        return True


def async_release_owner(hass, owner):
    # No store removal. Explicit backups and recovery remain possible.
    runtime(hass)["owners"].pop(owner.entry_id, None)


def status(hass, owner):
    info = owner.options.get(OPTION)
    data = hass.data.get(EMBEDDED, {})
    if info:
        if not old_active(hass) and info["source_entry_id"] in data.get("active_entries", set()):
            return dict(mode="embedded", asset=data.get("panel_asset_url"),
                        tag="termic-hub-thermelyvo-panel", version=data.get("integration_version"))
        if not old_active(hass) and all(stopped(e) for e in old_entries(hass)):
            return dict(mode="retry_ready")
        return dict(mode="conflict")
    legacy = hass.data.get(LEGACY, {})
    if old_active(hass):
        if legacy.get("integration_version") != UPSTREAM:
            return dict(mode="unsupported")
        return dict(mode="legacy", asset=legacy.get("panel_asset_url"),
                    tag="irpat-efficiency-panel", version=legacy.get("integration_version"))
    entries = old_entries(hass)
    if available() and len(entries) == 1 and stopped(entries[0]):
        return dict(mode="migration_ready")
    if available() and not entries:
        return dict(mode="fresh_ready")
    return dict(mode="missing")


async def load_checked(hass, key):
    store = Store(hass, 1, key, private=True, atomic_writes=True)
    data = await store.async_load()
    if data is None and await hass.async_add_executor_job(Path(hass.config.path(".storage", key)).is_file):
        raise ValueError("Existing store could not be decoded: " + key.split(".")[1])
    return store, data


async def copy_stores(hass, source):
    from .thermelyvo_engine.storage_identity import STORE_KINDS, generation, storage_key
    gen = generation(source)
    transferred, missing = [], []
    for kind in STORE_KINDS:
        if not stopped(source) or old_active(hass):
            raise RuntimeError("Legacy engine restarted during transfer")
        source_key = f"{LEGACY}.{kind}.{source.entry_id}" + (f".{gen}" if gen else "")
        _, payload = await load_checked(hass, source_key)
        dest_key = storage_key(source, kind)
        target, existing = await load_checked(hass, dest_key)
        if payload is None:
            if existing is not None:
                raise ValueError("Unexpected destination history: " + kind)
            missing.append(kind)
            continue
        if existing is not None and existing != payload:
            raise ValueError("Destination already has different data: " + kind)
        if existing is None:
            await target.async_save(deepcopy(payload))
        _, check = await load_checked(hass, dest_key)
        if check != payload:
            raise ValueError("Could not verify copied data: " + kind)
        transferred.append(kind)
    return transferred, missing


async def initialize(hass, owner, action):
    # Global transfer lock prevents two config entries racing for one source.
    transfer_lock = runtime(hass).setdefault("transfer_lock", asyncio.Lock())
    async with transfer_lock, lock(hass, owner):
        if action == "retry":
            if OPTION not in owner.options:
                raise ValueError("No previous transfer")
            await _start(hass, owner)
            info = owner.options[OPTION]
            return {"mode": "embedded", "transferred": info["transferred"], "missing": info["missing"]}
        if OPTION in owner.options:
            raise ValueError("Embedded installation already configured")
        if not available():
            raise ValueError("Embedded engine package missing")
        if any(OPTION in other.options for other in hass.config_entries.async_entries(DOMAIN)
               if other.entry_id != owner.entry_id):
            raise ValueError("Another Termic Hub entry owns the embedded engine")
        if old_active(hass):
            raise ValueError("Stop and disable the legacy integration first")
        entries = old_entries(hass)
        if action == "migrate":
            if len(entries) != 1 or not stopped(entries[0]):
                raise ValueError("Exactly one disabled, unloaded legacy installation required")
            source = entries[0]
            options, data = deepcopy(dict(source.options)), deepcopy(dict(source.data))
            transferred, missing = await copy_stores(hass, source)
            if not stopped(source) or old_active(hass) or dict(source.options) != options or dict(source.data) != data:
                raise ValueError("Source changed during migration; retry after verifying backup")
            info = dict(source_entry_id=source.entry_id, title=source.title, data=data,
                        options=options, transferred=transferred, missing=missing, imported_from=UPSTREAM)
        elif action == "fresh":
            if entries:
                raise ValueError("Existing legacy installation must be migrated, not bypassed")
            from .thermelyvo_engine.topology import empty_topology
            info = dict(source_entry_id=uuid4().hex, title="Locuință", data={},
                        options={"topology": empty_topology()}, transferred=[], missing=[], imported_from=None)
        else:
            raise ValueError("Unknown initialization action")
        # Commit config only after all stores have been copied and verified.
        hass.config_entries.async_update_entry(owner, options={**owner.options, OPTION: info})
        await _start(hass, owner)
        return {"mode": "embedded", "transferred": info["transferred"], "missing": info["missing"]}


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/thermelyvo_status",
                                  vol.Required("entry_id"): str})
@websocket_api.require_admin
@callback
def ws_status(hass, connection, msg):
    owner = owner_for(hass, msg["entry_id"])
    if owner is None:
        connection.send_error(msg["id"], "invalid_reference", "Unknown Termic Hub installation")
        return
    connection.send_result(msg["id"], status(hass, owner))


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/thermelyvo_initialize",
                                  vol.Required("entry_id"): str,
                                  vol.Required("action"): vol.In(("migrate", "fresh", "retry")),
                                  vol.Required("confirmed"): vol.In((True,))})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_initialize(hass, connection, msg):
    owner = owner_for(hass, msg["entry_id"])
    if owner is None:
        connection.send_error(msg["id"], "invalid_reference", "Unknown Termic Hub installation")
        return
    try:
        connection.send_result(msg["id"], await initialize(hass, owner, msg["action"]))
    except Exception as exc:
        _LOGGER.exception("ThermelYVO transfer could not be confirmed")
        connection.send_error(msg["id"], "thermelyvo_transfer_failed", str(exc))


def async_register_api(hass):
    data = runtime(hass)
    if not data.get("api_registered"):
        websocket_api.async_register_command(hass, ws_status)
        websocket_api.async_register_command(hass, ws_initialize)
        data["api_registered"] = True
