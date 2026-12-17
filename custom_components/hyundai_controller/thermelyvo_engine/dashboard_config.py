"""Validated administrator configuration actions for the graphical setup."""
from copy import deepcopy
from math import isfinite
import hashlib
import json

from .topology import TopologyError, add_item, empty_topology
from . import advanced_config
from .topology_edit import edit_item
from .topology_remove import remove_selection, remove_room_configuration
from .registry_import import import_all, import_floor, import_room, _link, confirm_sensors
from .room_setup import room_candidates
from .ha_registry_reader import read_structure, read_entities
from .storage_identity import generation
from .temperature_reader import read_rooms, read_binding
from .telemetry import ROLE_GROUPS, BINARY, UNITS, TEMPERATURES, set_binding
from .telemetry_reader import read_telemetry
from .source_settings import set_source_settings
from .equipment_reference import configure_equipment
from .capacity_reference import configure_capacity
from .operation_mode import configure_mode, MODES
from .accounting_meter import configure_raw_meter, meter_unit
from .building_details import configure_building
from .room_physics import configure_room, inventory as room_inventory
from .advanced_context import configure as configure_context


def revision(entry):
    from .night_report import hours
    payload = [generation(entry), entry.options.get("topology", empty_topology()), hours(entry.options.get("night_review_hours"))]
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def temperature_entities(hass):
    """Include registered and unregistered temperature sensors, and thermostats."""
    entities = {e["entity_id"]: e for e in read_entities(hass)}
    for state in hass.states.async_all():
        entities.setdefault(state.entity_id, {
            "entity_id": state.entity_id, "name": state.name,
            "area_id": None, "device_class": state.attributes.get("device_class"),
            "disabled": False})
    result = {}
    for eid, item in entities.items():
        if item.get("disabled"):
            continue
        state = hass.states.get(eid)
        unit = state.attributes.get("unit_of_measurement") if state else None
        if eid.startswith(("climate.", "weather.")) or (eid.startswith("sensor.") and
                (item.get("device_class") == "temperature" or unit in ("°C", "°F", "K", "C", "F"))):
            result[eid] = {**item, "temperature_c": read_binding(hass, item)["temperature_c"]}
    return result


def source_entities(hass):
    """Return eligible sensor candidates, including unavailable registered sensors."""
    entities = {e["entity_id"]: e for e in read_entities(hass)}
    for state in hass.states.async_all():
        entities.setdefault(state.entity_id, {"entity_id": state.entity_id,
            "name": state.name, "disabled": False})
    result = []
    for eid, item in entities.items():
        if item.get("disabled") or not eid.startswith(("sensor.", "binary_sensor.")):
            continue
        state = hass.states.get(eid)
        unit = state.attributes.get("unit_of_measurement") if state else None
        roles = []
        for role in ROLE_GROUPS["sources"]:
            if role in BINARY:
                compatible = eid.startswith("binary_sensor.")
            elif not eid.startswith("sensor."):
                compatible = False
            elif unit is None:
                compatible = True
            elif role in TEMPERATURES:
                compatible = unit in ("°C", "°F", "K", "C", "F")
            else:
                compatible = unit in UNITS[role][1]
            if compatible:
                roles.append(role)
        result.append({"entity_id": eid, "name": item["name"], "roles": roles,
                       "state": state.state if state else None, "unit": unit,
                       "counter_unit": meter_unit(state.attributes) if state else None})
    return result


def snapshot(hass, entry):
    topology = entry.options.get("topology", empty_topology())
    floors, areas = read_structure(hass)
    from .night_report import hours
    return {"revision": revision(entry), "topology": topology, "night_review_hours": hours(entry.options.get("night_review_hours")),
            "native_floors": floors, "native_areas": areas,
            "entities": list(temperature_entities(hass).values()),
            "room_temperatures": read_rooms(hass, topology),
            "room_physics_preview": {r["id"]:room_inventory(topology,r) for r in topology.get("rooms",[])},
            "source_entities": source_entities(hass), "advanced_entities": advanced_config.candidates(hass),
            "source_readings": [s for s in read_telemetry(hass, topology) if s["group"] == "sources"]}


def _room_fields(payload):
    return {k: payload[k] for k in ("area_m2", "heating_target_c", "cooling_target_c") if k in payload}


def apply_action(hass, topology, action, p):
    """Apply a single confirmed action; no service calls or registry writes."""
    if action in advanced_config.EXTRA_ACTIONS:
        return advanced_config.apply(hass, topology, action, p)
    data = deepcopy(topology)
    if action == "advanced_context":
        return configure_context(data,p["scope"],p["fields"],p.get("id"))
    if action == "room_physics":
        return configure_room(data,p["id"],p["fields"])
    if action == "building_details":
        return configure_building(data, p)
    if action == "import":
        floors, areas = read_structure(hass)
        fallback = p.get("fallback_floor")
        selected = p.get("area_ids")
        if (not isinstance(selected,list) or not selected or not all(isinstance(aid,str) for aid in selected)
                or len(set(selected))!=len(selected) or not set(selected)<=areas.keys()):
            raise TopologyError("invalid_reference")
        existing_rooms={r["id"] for r in data["rooms"]}
        if p.get("single_native_floor"):
            data, fallback = import_floor(data, floors, p["single_native_floor"])
        elif p.get("fallback_name"):
            name = p["fallback_name"]
            if not isinstance(name, str):
                raise TopologyError("invalid_name")
            same = [f for f in data["floors"] if f["name"].casefold() == name.strip().casefold()]
            if len(same) == 1:
                fallback = same[0]["id"]
            elif not same:
                data, fallback = add_item(data, "floors", name)
            else:
                raise TopologyError("registry_conflict")
        if p.get("single_floor") is True:
            if not any(f["id"] == fallback for f in data["floors"]):
                raise TopologyError("invalid_reference")
            for aid in selected:
                linked=next((r for r in data["rooms"] if r.get("ha_area_id")==aid),None)
                if linked is None:
                    data,_=_link(data,"rooms","ha_area_id",aid,areas[aid]["name"],fallback)
        else:
            for aid in selected:
                if areas[aid].get("floor_id") not in floors and not fallback:
                    continue
                data, _ = import_room(data, floors, areas, aid, fallback)
        entities = list(temperature_entities(hass).values())
        for room in data["rooms"]:
            # An import is additive and explicit. Never reconfigure existing
            # room sensors or move existing circuits as a side effect.
            if room["id"] in existing_rooms or room.get("ha_area_id") not in selected:continue
            _, preferred = room_candidates(hass, data, room, entities)
            if preferred:
                data = confirm_sensors(data, room["id"], entities, preferred)
        return data
    if action == "merge_floor":
        if p.get("confirmed") is not True or p["id"] == p["target_id"]:
            raise TopologyError("invalid_reference")
        if not {p["id"], p["target_id"]} <= {f["id"] for f in data["floors"]}:
            raise TopologyError("invalid_reference")
        for group in ("rooms", "manifolds"):
            for item in data[group]:
                if item["floor_id"] == p["id"]:
                    item["floor_id"] = p["target_id"]
        return remove_selection(data, "floors", [p["id"]], confirmed=True)
    if action == "move_room":
        room = next((r for r in data["rooms"] if r["id"] == p["id"]), None)
        if not room or not any(f["id"] == p["floor_id"] for f in data["floors"]):
            raise TopologyError("invalid_reference")
        room["floor_id"] = p["floor_id"]
        return data
    if action == "targets":
        mode = p["mode"]
        if mode not in ("heating", "cooling"):
            raise TopologyError("invalid_mode")
        ids = p.get("room_ids")
        if not isinstance(ids, list) or not ids or not set(ids) <= {r["id"] for r in data["rooms"]}:
            raise TopologyError("invalid_reference")
        for room in list(data["rooms"]):
            if room["id"] in ids:
                data = edit_item(data, "rooms", room["id"], room["name"], **{mode+"_target_c": p["value"]})
        return data
    if action == "comfort_bounds":
        from .temperature import valid_bounds
        ids = p.get("room_ids")
        lo, hi = p.get("lower_c"), p.get("upper_c")
        if not isinstance(ids, list) or not ids or not all(isinstance(i,str) for i in ids) or len(set(ids)) != len(ids) or not set(ids) <= {r["id"] for r in data["rooms"]}:
            raise TopologyError("invalid_reference")
        if not valid_bounds(lo, hi):
            raise TopologyError("invalid_number")
        for room in data["rooms"]:
            if room["id"] in ids:
                room["comfort_lower_c"], room["comfort_upper_c"] = round(lo, 1), round(hi, 1)
        return data
    if action == "condensation_margin":
        room = next((r for r in data["rooms"] if r["id"] == p["id"]), None)
        value = p["value"]
        if room is None or type(value) not in (int,float) or not isfinite(value) or not 2 <= value <= 5:
            raise TopologyError("invalid_number")
        if value == 2:
            room.pop("condensation_margin_c", None)
        else:
            room["condensation_margin_c"] = value
        return data
    if action in ("comfort_tolerance", "sensor_offset"):
        collection, key, lo, hi = (("rooms", "comfort_tolerance_c", .1, 2)
                                   if action == "comfort_tolerance" else ("bindings", "offset_c", -5, 5))
        item = next((r for r in data[collection] if r["id"] == p["id"]), None)
        value = p["value"]
        if item is None or type(value) not in (float,int) or not isfinite(value) or not lo <= value <= hi:
            raise TopologyError("invalid_number")
        if action == "comfort_tolerance":
            item.pop("comfort_lower_c", None)
            item.pop("comfort_upper_c", None)
        default = .3 if action == "comfort_tolerance" else 0
        if value == default:
            item.pop(key, None)
        else:
            item[key] = value
        return data
    if action == "zone_settings":
        zone = next((z for z in data["zones"] if z["id"] == p["id"]), None)
        if not zone:
            raise TopologyError("invalid_reference")
        return edit_item(data, "zones", zone["id"], zone["name"],
                         operating_mode=p["operating_mode"], circuit_control=p["circuit_control"])
    if action == "add_floor":
        return add_item(data, "floors", p["name"])[0]
    if action == "add_room":
        return add_item(data, "rooms", p["name"], floor_id=p["floor_id"], **_room_fields(p))[0]
    if action == "edit_room":
        return edit_item(data, "rooms", p["id"], p["name"], **_room_fields(p))
    if action == "rename":
        if p["collection"] not in ("floors", "zones", "sources", "manifolds"):
            raise TopologyError("invalid_reference")
        return edit_item(data, p["collection"], p["id"], p["name"])
    if action in ("bind", "replace_sensor"):
        entity = temperature_entities(hass).get(p["entity_id"])
        if not entity or not p["entity_id"].startswith(("sensor.", "climate.")):
            raise TopologyError("invalid_entity")
        if any(b["entity_id"] == p["entity_id"] for b in data.get("telemetry", [])):
            raise TopologyError("duplicate_entity")
        if action == "replace_sensor":
            binding=next((b for b in data["bindings"] if b["id"]==p["id"]),None)
            if binding is None:
                raise TopologyError("invalid_reference")
            if binding["entity_id"]==p["entity_id"]:
                return data
            return edit_item(data,"bindings",binding["id"],entity["name"][:120],entity_id=p["entity_id"])
        return add_item(data, "bindings", entity["name"][:120], room_id=p["room_id"],
                        entity_id=p["entity_id"])[0]
    if action == "outdoor":
        eid = p.get("entity_id")
        if not eid:
            data.pop("outdoor_entity_id", None)
        elif eid not in temperature_entities(hass) or not eid.startswith(("sensor.", "weather.")):
            raise TopologyError("invalid_entity")
        elif any(b["entity_id"] == eid for b in data["bindings"] + data.get("telemetry", [])):
            raise TopologyError("duplicate_entity")
        else:
            data["outdoor_entity_id"] = eid
        return data
    if action == "add_zone":
        return add_item(data, "zones", p["name"])[0]
    if action == "add_manifold":
        count = p["count"]
        if type(count) is not int or not 1 <= count <= 100:
            raise TopologyError("invalid_position")
        zone_id = p.get("zone_id")
        if not zone_id and not data["zones"]:
            data, zone_id = add_item(data, "zones", p["zone_name"])
        data, mid = add_item(data, "manifolds", p["name"], floor_id=p["floor_id"], zone_id=zone_id)
        for position in range(1, count + 1):
            data, _ = add_item(data, "circuits", str(position), manifold_id=mid, position=position)
        return data
    if action == "add_circuit":
        return add_item(data, "circuits", str(p["position"]), manifold_id=p["manifold_id"],
                        position=p["position"])[0]
    if action == "map_circuit":
        old = next((c for c in data["circuits"] if c["id"] == p["id"]), None)
        if old is None:
            raise TopologyError("invalid_reference")
        room_id = p.get("room_id") or None
        if old.get("room_id") == room_id:
            return data
        # A different physical association gets a new identity. Prior journal
        # records remain archived and are never attributed to the new room.
        data = remove_selection(data, "circuits", [old["id"]], confirmed=True)
        return add_item(data, "circuits", old["name"], manifold_id=old["manifold_id"],
                        position=old["position"], room_id=room_id, length_m=old.get("length_m"))[0]
    if action == "source_bindings":
        bindings = p["bindings"]
        if not isinstance(bindings, dict) or not set(bindings) <= set(ROLE_GROUPS["sources"]):
            raise TopologyError("invalid_role")
        candidates = {e["entity_id"]: e for e in source_entities(hass)}
        current = {b["role"]: b["entity_id"] for b in data.get("telemetry", [])
                   if b["group"] == "sources" and b["owner_id"] == p["id"]}
        try:
            for role, eid in bindings.items():
                if eid == current.get(role):
                    continue
                if eid is not None and (eid not in candidates or role not in candidates[eid]["roles"]):
                    raise TopologyError("invalid_entity")
                data = set_binding(data, "sources", p["id"], role, eid)
        except ValueError as exc:
            raise TopologyError(str(exc)) from exc
        return data
    if action == "defrost_signed_power":
        source = next((s for s in data["sources"] if s["id"] == p["id"]), None)
        if source is None or source["source_type"] not in ("heat_pump", "hybrid") or type(p.get("confirmed")) is not bool:
            raise TopologyError("invalid_reference")
        meter = next((b["entity_id"] for b in data.get("telemetry", [])
                      if b["group"] == "sources" and b["owner_id"] == source["id"]
                      and b["role"] == "thermal_power"), None)
        if p["confirmed"] and not meter:
            raise TopologyError("invalid_boundary")
        if p["confirmed"]:
            source["defrost_signed_power_entity"] = meter
        else:
            source.pop("defrost_signed_power_entity", None)
        return data
    if action == "raw_fuel_meter":
        eid = p.get("entity_id")
        unit = None
        if eid is not None:
            state = hass.states.get(eid)
            unit = meter_unit(state.attributes) if state else None
            if unit is None:
                raise TopologyError("invalid_meter")
        try:
            return configure_raw_meter(data, p["id"], p.get("kind"), eid, unit)
        except ValueError as exc:
            raise TopologyError(str(exc)) from exc
    if action == "capacity_reference":
        try:
            return configure_capacity(data,p["id"],p.get("content"))
        except (ValueError,TypeError) as exc:
            raise TopologyError(str(exc)) from exc
    if action == "equipment_reference":
        try:
            return configure_equipment(data,p["id"],p.get("profile"),p.get("settings"))
        except (ValueError,TypeError) as exc:
            raise TopologyError(str(exc)) from exc
    if action == "source_properties":
        fields = {k: p[k] for k in ("fluid_type", "density_kg_m3", "cp_j_kgk",
                  "tariff", "currency", "power_boundary_confirmed", "energy_boundary_confirmed")}
        try:
            return set_source_settings(data, p["id"], **fields)
        except ValueError as exc:
            raise TopologyError(str(exc)) from exc
    if action == "source_mode":
        states = p["states"]
        if not isinstance(states, dict) or not set(states) <= set(MODES):
            raise TopologyError("invalid_mode_mapping")
        eid = p.get("entity_id")
        if eid and not any(e["entity_id"] == eid for e in source_entities(hass)):
            raise TopologyError("invalid_entity")
        try:
            return configure_mode(data, p["id"], eid, **states)
        except ValueError as exc:
            raise TopologyError(str(exc)) from exc
    if action == "add_source":
        zones = p.get("zone_ids", [])
        if not isinstance(zones, list):
            raise TopologyError("invalid_reference")
        return add_item(data, "sources", p["name"], source_type=p["source_type"], zone_ids=zones)[0]
    if action == "remove":
        if p.get("confirmed") is not True:
            raise TopologyError("remove_confirmation_required")
        if p["collection"]=="rooms":
            return remove_room_configuration(data,p["id"],confirmed=True,
                sensor_target=p.get("sensor_target"),binding_id=p.get("binding_id"))
        return remove_selection(data, p["collection"], [p["id"]], confirmed=True,
                                detach_zone_sources=p.get("detach_zone_sources", False))
    raise TopologyError("invalid_reference")
