"""Shared source catalog, stored in the embedded thermal topology.
Phase 1: configuration and read-only monitoring, never equipment writes.
Existing primary 3DStar control is unchanged. No source totals are inferred.
"""
from copy import deepcopy
from math import isfinite
import re
import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er, device_registry as dr
from .thermelyvo_bridge import DOMAIN, EMBEDDED, OPTION, owner_for, lock, status, catalog_ready
from .thermelyvo_engine.topology import add_item, rename_item, empty_topology
from .thermelyvo_engine.dashboard_config import revision
from .thermelyvo_engine.embedded_entry import EntryView, update_options
from .thermelyvo_engine.telemetry import ROLE_GROUPS, BINARY, TEMPERATURES, UNITS, set_binding
from .thermelyvo_engine.fuel_economics import configure_fuel
from .thermelyvo_engine.source_settings import set_source_settings
from .thermelyvo_engine.topology_remove import remove_item
from .source_control import describe, validate_mapping, control_entities
from .source_observations import overview as source_overview
from .thermelyvo_engine.operation_mode import configure_mode
from . import installation_devices, tariff_scenarios
from .thermelyvo_engine.fuel_economics import configure_electric_scenario

KEY = "hub_source"
TYPES = ("heat_pump", "gas", "electric", "biomass", "district", "hybrid", "other", "unintegrated")
PROFILES = ("midea", "generic")
MIDEA = {
    "supply_temperature": ("sensor", "water_outlet_temperature"),
    "return_temperature": ("sensor", "water_inlet_temperature"),
    "target_supply_temperature": ("sensor", "climate_curve_t1s_calculated_value_1"),
    "flow": ("sensor", "water_flow"),
    "thermal_power": ("sensor", "ability_of_hydraulic_module"),
    "electrical_energy": ("sensor", "electricity_consumption"),
    "compressor": ("binary_sensor", "compressor_running"),
    "defrost": ("binary_sensor", "status_bit_1_defrosting"),
    "compressor_frequency": ("sensor", "compressor_operating_frequency"),
    "requested_compressor_frequency": ("sensor", "compressor_target_frequency"),
    "pressure": ("sensor", "water_pressure"),
    "auxiliary_heat_request": ("binary_sensor", "load_output_auxiliary_heat_source"),
}
ROLES = ROLE_GROUPS["sources"]


def text_value(value, required=False, limit=120):
    if not isinstance(value, str) or len(value.strip()) > limit or required and not value.strip():
        raise ValueError("invalid_text")
    return value.strip()


def positive(value):
    if value is None:
        return None
    if type(value) not in (int,float) or not isfinite(value) or not 0 < value <= 10000:
        raise ValueError("invalid_number")
    return float(value)


def registered(hass, entity):
    reg=er.async_get(hass).async_get(entity)
    if reg is not None and reg.disabled_by is not None:return False
    return hass.states.get(entity) is not None or reg is not None


def eligible(hass, role, entity):
    if not isinstance(entity, str) or not registered(hass, entity):
        return False
    if role in BINARY:
        return entity.startswith("binary_sensor.")
    if not entity.startswith("sensor."):
        return False
    state = hass.states.get(entity)
    unit = state.attributes.get("unit_of_measurement") if state else None
    if unit is None:
        return state is None or state.state in ("unavailable", "unknown")
    if role in TEMPERATURES:
        return unit in ("°C", "°F", "K", "C", "F")
    return unit in UNITS[role][1]


def midea_candidates(hass):
    result = []
    suffix = "_water_outlet_temperature"
    for eid in sorted(hass.states.async_entity_ids("sensor")):
        if not eid.endswith(suffix):
            continue
        prefix = eid[7:-len(suffix)]
        if hass.states.get(f"select.{prefix}_operational_mode") is None:
            continue
        bindings = {r: f"{d}.{prefix}_{s}" for r,(d,s) in MIDEA.items()
                    if eligible(hass,r,f"{d}.{prefix}_{s}")}
        reg=er.async_get(hass).async_get(eid)
        dev=dr.async_get(hass).async_get(reg.device_id) if reg and reg.device_id else None
        result.append({"prefix":prefix,"bindings":bindings,"name":(dev.name_by_user or dev.name) if dev else prefix,"manufacturer":dev.manufacturer if dev else None,"model":dev.model if dev else None})
    return result


def matching_sources(topology, prefix):
    """Suggest existing identities, never merge based on names or shared flow alone."""
    expected = {role: f"{domain}.{prefix}_{suffix}" for role, (domain, suffix) in MIDEA.items()}
    matches = []
    for source in topology.get("sources", []):
        if source.get("source_type") != "heat_pump":
            continue
        meta = source.get(KEY, {})
        if meta.get("prefix") and meta["prefix"] != prefix:
            continue
        matched = {b["role"] for b in topology.get("telemetry", [])
                   if b.get("group") == "sources" and b.get("owner_id") == source["id"]
                   and expected.get(b.get("role")) == b.get("entity_id") and b.get("entity_id")}
        if meta.get("activity_entity") == expected["compressor"]:
            matched.add("compressor")
        if meta.get("controls", {}).get("mode") == f"select.{prefix}_operational_mode":
            matched.add("mode")
        linked = meta.get("prefix") == prefix
        if linked or matched:
            matches.append({"id": source["id"], "name": source["name"], "roles": sorted(matched),
                            "linked": linked, "strong": linked or bool(matched & {"compressor", "mode"})
                            or {"supply_temperature", "return_temperature"} <= matched})
    return matches


def registry_devices(hass, topology=None):
    """List actual HA devices, not inferred heat-source types or controls."""
    groups = {}
    domains = {"sensor", "binary_sensor", "climate", "number", "switch", "select"}
    for reg in er.async_get(hass).entities.values():
        if not reg.device_id or reg.disabled_by is not None or reg.entity_id.split(".")[0] not in domains:
            continue
        groups.setdefault(reg.device_id, []).append(reg)
    result = []
    devices = dr.async_get(hass)
    for device_id, entities in groups.items():
        dev = devices.async_get(device_id)
        if dev is None:
            continue
        result.append({"id": device_id, "name": dev.name_by_user or dev.name or device_id,
                       "manufacturer": dev.manufacturer, "model": dev.model,
                       "integrations": sorted({e.platform for e in entities}),
                       "entities": sorted(e.entity_id for e in entities),
                       "existing_sources": [{"id":s["id"],"name":s["name"]} for s in (topology or {}).get("sources",[]) if s.get(KEY,{}).get("device_id")==device_id]})
    return sorted(result, key=lambda x: (x["name"].casefold(), x["id"]))


def legacy_boilers(hass, topology):
    """Recognize the same Ariston bridge signature as the legacy panel."""
    result = []
    suffix = "_ariston_ch_flow_temp"
    for eid in sorted(hass.states.async_entity_ids("sensor")):
        if not eid.endswith(suffix):
            continue
        root = eid[7:-len("_ch_flow_temp")]
        roles = {"supply_temperature": ("sensor", "ch_flow_temp"),
                 "return_temperature": ("sensor", "ch_return_temp"),
                 "pressure": ("sensor", "heating_circuit_pressure"),
                 "target_supply_temperature": ("sensor", "ch_flow_setpoint_temp"),
                 "burner": ("binary_sensor", "is_flame_on")}
        bindings = {r: f"{d}.{root}_{s}" for r, (d, s) in roles.items()
                    if eligible(hass, r, f"{d}.{root}_{s}")}
        burner = bindings.get("burner")
        matches = []
        for source in topology["sources"]:
            if source["source_type"] != "gas":
                continue
            existing = {b["role"]: b["entity_id"] for b in topology.get("telemetry", [])
                        if b["group"] == "sources" and b["owner_id"] == source["id"]}
            matched = {r for r, entity in bindings.items() if existing.get(r) == entity}
            if burner and source.get(KEY, {}).get("activity_entity") == burner:
                matched.add("burner")
            if matched:
                matches.append({"id": source["id"], "name": source["name"], "roles": sorted(matched),
                                "strong": "burner" in matched or {"supply_temperature", "return_temperature"} <= matched})
        reg = er.async_get(hass).async_get(eid)
        dev = dr.async_get(hass).async_get(reg.device_id) if reg and reg.device_id else None
        result.append({"root": root, "name": (dev.name_by_user or dev.name or root) if dev else root,
                       "manufacturer": dev.manufacturer if dev else None, "model": dev.model if dev else None,
                       "bindings": bindings, "existing_sources": matches})
    return result


def registry_entities(hass):
    """Offer offline registered entities without fabricating units or capabilities."""
    result=[]
    domains={"sensor","binary_sensor","number","switch","select","climate"}
    for reg in er.async_get(hass).entities.values():
        domain=reg.entity_id.split(".")[0]
        if reg.disabled_by is not None or domain not in domains:continue
        state=hass.states.get(reg.entity_id)
        if state is not None:continue
        result.append({"entity_id":reg.entity_id,"name":reg.name or reg.original_name or reg.entity_id,
                       "domain":domain,"roles":[r for r in ROLES if eligible(hass,r,reg.entity_id)]})
    return sorted(result,key=lambda x:x["entity_id"])


async def bootstrap_legacy_catalog(hass, owner):
    """Import already selected legacy devices once without equipment commands."""
    if not catalog_ready(hass, owner) or not owner.data.get("prefix"):
        return
    async with lock(hass, owner):
        view = EntryView(hass, owner.entry_id)
        if view.options.get("hub_catalog_initialized"):
            return
        import asyncio
        async with hass.data.setdefault(EMBEDDED, {}).setdefault("draft_locks", {}).setdefault(view.entry_id, asyncio.Lock()):
            t = deepcopy(view.options.get("topology", empty_topology()))
            prefix = owner.data["prefix"]
            candidate = next((x for x in midea_candidates(hass) if x["prefix"] == prefix), None)
            matches = [m for m in matching_sources(t, prefix) if m["strong"]]
            if candidate and len(matches) <= 1:
                old = next((x for x in t["sources"] if matches and x["id"] == matches[0]["id"]), None)
                if old is None or old.get(KEY, {}).get("prefix") != prefix:
                    mapped = {b["role"] for b in t.get("telemetry", []) if old and b["group"] == "sources" and b["owner_id"] == old["id"]}
                    payload = {"name": old["name"] if old else owner.options.get("pump_name") or candidate["name"] or prefix,
                               "source_type": "heat_pump", "profile": "midea", "prefix": prefix,
                               "bindings": {r:e for r,e in candidate["bindings"].items() if r not in mapped},
                               "control_enabled": False, "manufacturer": candidate.get("manufacturer") or "", "model": candidate.get("model") or ""}
                    if old:
                        payload["id"] = old["id"]
                    t = apply(hass,t,payload)
            boilers = legacy_boilers(hass,t)
            if len(boilers) == 1:
                b = boilers[0]
                matches = [m for m in b["existing_sources"] if m["strong"]]
                if not matches and b["bindings"].get("burner") and b["bindings"].get("supply_temperature"):
                    t = apply(hass,t,{"name":owner.options.get("boiler_name") or b["name"],"source_type":"gas","profile":"generic",
                                      "bindings":b["bindings"],"manufacturer":b.get("manufacturer") or "", "model":b.get("model") or "",
                                      "control_enabled":False})
            update_options(hass,view,options={**view.options,"topology":t,"hub_catalog_initialized":True})


def add_detected(hass, topology, detector, identity):
    """Server-side mapping of a detected physical device; no inferred controls."""
    if detector == "ariston":
        candidate = next((b for b in legacy_boilers(hass,topology) if b["root"]==identity),None)
        if not candidate: raise ValueError("device_not_detected")
        matches = [m for m in candidate["existing_sources"] if m["strong"]]
        kind,profile = "gas","generic"
    elif detector == "midea":
        candidate = next((b for b in midea_candidates(hass) if b["prefix"]==identity),None)
        if not candidate: raise ValueError("device_not_detected")
        matches = [m for m in matching_sources(topology,identity) if m["strong"]]
        kind,profile = "heat_pump","midea"
    else: raise ValueError("invalid_detector")
    if len(matches)>1: raise ValueError("ambiguous_source")
    if matches: return deepcopy(topology)
    if not candidate["bindings"]: raise ValueError("device_not_detected")
    payload={"name":candidate.get("name") or identity,"source_type":kind,"profile":profile,
             "manufacturer":candidate.get("manufacturer") or "","model":candidate.get("model") or "",
             "bindings":candidate["bindings"],"control_enabled":False}
    if detector=="midea": payload["prefix"]=identity
    else: payload["activity_entity"]=candidate["bindings"].get("burner")
    return apply(hass,topology,payload)


def configure_hydraulic_fluid(topology, ids, fluid, density, cp, concentration=None):
    """One explicit fluid declaration for a selected hydraulic circuit's sources.
    Preserve tariffs, measurements, and every other source attribute.
    No property estimates or assumed glycol concentration.
    """
    if not isinstance(ids,list) or not ids or not all(isinstance(i,str) for i in ids) or len(set(ids))!=len(ids):
        raise ValueError("invalid_reference")
    if not set(ids)<={s["id"] for s in topology["sources"]}: raise ValueError("invalid_reference")
    if concentration is not None and (fluid not in ("ethylene_glycol","propylene_glycol") or type(concentration) not in (int,float) or not isfinite(concentration) or not 0<=concentration<=100):
        raise ValueError("invalid_concentration")
    t=deepcopy(topology)
    for sid in ids:
        source=next(s for s in t["sources"] if s["id"]==sid)
        # Reuse the engine validator, but do not modify tariffs or mode settings.
        checked=set_source_settings(t,sid,fluid_type=fluid,density_kg_m3=density,cp_j_kgk=cp)
        validated=next(s for s in checked["sources"] if s["id"]==sid)
        for k in ("fluid_type","density_kg_m3","cp_j_kgk"): source[k]=validated[k]
        if concentration is None: source.pop("hub_glycol_percent",None)
        else: source["hub_glycol_percent"]=concentration
    return t


def snapshot(hass, entry):
    from . import cascade_control, auxiliary_control
    from .shared_energy import snapshot as shared_snapshot
    t = entry.options.get("topology", empty_topology())
    shared=shared_snapshot(hass,entry,t)
    boilers=legacy_boilers(hass,t)
    legacy_boiler_ids=[m["id"] for b in boilers for m in b["existing_sources"] if m["strong"]] if len(boilers)==1 else []
    return {"catalog_initialized": bool(entry.options.get("hub_catalog_initialized")), "legacy_boiler_ids":legacy_boiler_ids,"revision":revision(entry), "sources":deepcopy(t["sources"]),
            "zones":deepcopy(t["zones"]), "rooms":deepcopy(t["rooms"]), "floors":deepcopy(t["floors"]), "manifolds":deepcopy(t["manifolds"]),
            "legacy_primary":entry.owner.data.get("prefix") or None, "bindings":deepcopy(t.get("telemetry",[])),
            "device_types":installation_devices.DEVICE_TYPES,
            "device_units":{role:installation_devices.units(role) for roles in installation_devices.DEVICE_TYPES.values() for role in roles},
            "midea":[{**candidate,"existing_sources":matching_sources(t,candidate["prefix"])} for candidate in midea_candidates(hass)],
            "registry_devices":registry_devices(hass,t), "registry_entities":registry_entities(hass), "legacy_boilers":boilers,
            "controls":{s["id"]:describe(hass,s) for s in t["sources"]},
            "cascade_controls":cascade_control.overview(hass,t),
            "auxiliary_controls":{d["id"]:auxiliary_control.capabilities(hass,t,d) for d in t.get("hub_devices",[])},
            "auxiliary_control_roles":auxiliary_control.ROLES,
            **shared}


def apply(hass, topology, payload):
    """Validate metadata and role bindings; preserve topology identities and history."""
    t=deepcopy(topology)
    name=text_value(payload["name"],True)
    kind=payload["source_type"]
    profile=payload.get("profile",next((x.get(KEY,{}).get("profile","generic") for x in t["sources"] if x["id"]==payload.get("id")),"generic"))
    if kind not in TYPES or profile not in PROFILES or profile=="midea" and kind!="heat_pump":
        raise ValueError("invalid_profile")
    sid=payload.get("id")
    old=next((x for x in t["sources"] if x["id"]==sid),None)
    if sid is not None and old is None:
        raise ValueError("invalid_reference")
    if old and old["source_type"]!=kind:
        raise ValueError("source_type_identity")
    previous_meta=(old or {}).get(KEY,{})
    prefix=text_value(payload.get("prefix",previous_meta.get("prefix","") if profile=="midea" else ""))
    if old and old.get(KEY,{}).get("prefix") and old[KEY]["prefix"]!=prefix:
        raise ValueError("physical_identity_changed")
    if profile=="midea":
        if not re.fullmatch(r"[a-z0-9_]+",prefix) or prefix not in {x["prefix"] for x in midea_candidates(hass)} and (old or {}).get(KEY,{}).get("prefix")!=prefix:
            raise ValueError("missing_bridge")
        if any(x["id"]!=sid and x.get(KEY,{}).get("prefix")==prefix for x in t["sources"]):
            raise ValueError("duplicate_bridge")
        if any(m["id"] != sid and m["strong"] for m in matching_sources(t,prefix)):
            raise ValueError("associate_existing_source")
    else:
        prefix=""
    parent=payload.get("parent_id",previous_meta.get("parent_id")) or None
    subtype=payload.get("subtype",previous_meta.get("subtype",""))
    if subtype not in ("","ibh","tbh","external_heater"):
        raise ValueError("invalid_subtype")
    if subtype and kind!="electric":
        raise ValueError("invalid_subtype")
    if parent and (kind!="electric" or parent==sid or not any(x["id"]==parent and x["source_type"]=="heat_pump" for x in t["sources"])):
        raise ValueError("invalid_parent")
    group=text_value(payload.get("cascade_group",previous_meta.get("cascade_group","")))
    if group and kind!="heat_pump":
        raise ValueError("invalid_cascade")
    role=payload.get("cascade_role",previous_meta.get("cascade_role","member"))
    if role not in ("member","leader"):
        raise ValueError("invalid_cascade")
    strategy=payload.get("cascade_strategy",(old or {}).get(KEY,{}).get("cascade_strategy","unknown"))
    if strategy not in ("unknown","single","alternate","parallel","cascade","manual"):
        raise ValueError("invalid_cascade_strategy")
    if not group or role!="leader":
        strategy="unknown"
    if group and role=="leader" and any(x["id"]!=sid and x.get(KEY,{}).get("cascade_group")==group and x.get(KEY,{}).get("cascade_role")=="leader" for x in t["sources"]):
        raise ValueError("duplicate_leader")
    bindings=payload.get("bindings",{})
    if not isinstance(bindings,dict) or not set(bindings)<=set(ROLES):
        raise ValueError("invalid_role")
    if not old:
        t,sid=add_item(t,"sources",name,source_type=kind,zone_ids=[])
    else:
        t=rename_item(t,"sources",sid,name)
    source=next(x for x in t["sources"] if x["id"]==sid)
    activity=payload.get("activity_entity",previous_meta.get("activity_entity")) or None
    if activity is not None and (not isinstance(activity,str) or not activity.startswith(("binary_sensor.","climate.")) or not registered(hass,activity)):
        raise ValueError("invalid_activity_entity")
    same_profile=previous_meta.get("profile","generic")==profile and previous_meta.get("prefix","")==prefix
    if kind=="gas":
        burner=bindings.get("burner") or activity
        for candidate in legacy_boilers(hass,topology):
            actual=candidate["bindings"]
            same_burner=bool(actual.get("burner") and burner==actual["burner"])
            same_pair=all(actual.get(r) and bindings.get(r)==actual[r] for r in ("supply_temperature","return_temperature"))
            if (same_burner or same_pair) and any(m["id"]!=sid and m["strong"] for m in candidate["existing_sources"]):
                raise ValueError("associate_existing_source")
    device_id=payload.get("device_id",previous_meta.get("device_id") if same_profile else None) or None
    if device_id is not None:
        if profile!="generic" or kind=="unintegrated" or not isinstance(device_id,str):
            raise ValueError("invalid_device_reference")
        if device_id!=previous_meta.get("device_id") and device_id not in {d["id"] for d in registry_devices(hass)}:
            raise ValueError("invalid_device_reference")
        if any(s["id"]!=sid and s.get(KEY,{}).get("device_id")==device_id for s in t["sources"]):
            raise ValueError("associate_existing_source")
    if previous_meta.get("device_id") and previous_meta["device_id"]!=device_id:
        raise ValueError("physical_identity_changed")
    enabled=payload.get("control_enabled",previous_meta.get("control_enabled",False) if same_profile and device_id==previous_meta.get("device_id") else False)
    if type(enabled) is not bool: raise ValueError("invalid_control_enabled")
    controls=validate_mapping(hass,t,sid,payload.get("controls",previous_meta.get("controls",{}))) if profile=="generic" else {}
    if kind=="unintegrated" and (enabled or controls):raise ValueError("unintegrated_control_forbidden")
    zones=payload.get("zone_ids",source.get("zone_ids",[]))
    if not isinstance(zones,list) or not set(zones)<={z["id"] for z in t["zones"]}: raise ValueError("invalid_zone")
    source["zone_ids"]=list(dict.fromkeys(zones))
    source[KEY]={"control_enabled":enabled,"controls":controls,"activity_entity":activity,"profile":profile,"prefix":prefix,"manufacturer":text_value(payload.get("manufacturer",previous_meta.get("manufacturer",""))),
                 "model":text_value(payload.get("model",previous_meta.get("model",""))),"capacity_kw":positive(payload.get("capacity_kw",previous_meta.get("capacity_kw"))),
                 "cascade_group":group,"cascade_role":role,"cascade_strategy":strategy,"subtype":subtype,"parent_id":parent}
    if device_id is not None:source[KEY]["device_id"]=device_id
    active_control_ids=set(control_entities(source).values()) if enabled else set()
    if active_control_ids and any(x["id"]!=sid and x.get(KEY,{}).get("control_enabled") is True and active_control_ids.intersection(control_entities(x).values()) for x in t["sources"]):
        raise ValueError("shared_control")
    for r,eid in bindings.items():
        if r=="electrical_energy" and old and old.get("hub_external_meter") and eid!=old["hub_external_meter"]["entity_id"]:
            raise ValueError("external_meter_configured")
        previous=next((x for x in t.get("telemetry",[]) if x["group"]=="sources" and x["owner_id"]==sid and x["role"]==r),{})
        if eid==previous.get("entity_id"):
            continue
        if eid is not None and not eligible(hass,r,eid):
            raise ValueError("invalid_entity")
        if eid is not None and r in ("electrical_energy","thermal_energy") and any(x["owner_id"]!=sid and x["role"] in ("electrical_energy","thermal_energy") and x["entity_id"]==eid for x in t.get("telemetry",[])):
            raise ValueError("shared_meter")
        t=set_binding(t,"sources",sid,r,eid,previous.get("name"))
    if "measurement" in payload:
        raw=payload["measurement"]
        if not isinstance(raw,dict): raise ValueError("invalid_measurement")
        current=next(s for s in t["sources"] if s["id"]==sid)
        properties={k:raw.get(k,current.get(k,default)) for k,default in (("fluid_type","unknown"),("density_kg_m3",None),("cp_j_kgk",None),("tariff",None),("currency",None),("power_boundary_confirmed",False),("energy_boundary_confirmed",False))}
        t=set_source_settings(t,sid,**properties)
    if "reported_mode" in payload:
        raw=payload["reported_mode"]
        if not isinstance(raw,dict): raise ValueError("invalid_mode_mapping")
        eid=raw.get("entity_id") or None
        if eid and not registered(hass,eid): raise ValueError("invalid_entity")
        t=configure_mode(t,sid,eid,**raw.get("states",{}))
    # Explicit tariff settings, shared with the existing Termoreglare fuel model.
    if "fuel" in payload:
        if kind!="gas" or not isinstance(payload["fuel"],dict):
            raise ValueError("invalid_fuel")
        raw=payload["fuel"]
        if raw.get("kind") not in ("natural_gas","lpg"):
            raise ValueError("invalid_fuel")
        old_fuel=next(x for x in t["sources"] if x["id"]==sid).get("fuel",{})
        args=dict(kind=raw["kind"],basis=raw["basis"],billing_unit=raw["billing_unit"],
                  tariff=raw["tariff"],fuel_currency=raw["currency"],billing_kwh_per_unit=raw.get("billing_kwh_per_unit"),
                  meter_entity=old_fuel.get("meter_entity"),meter_unit=old_fuel.get("meter_unit"),
                  meter_kwh_per_unit=old_fuel.get("meter_kwh_per_unit"),efficiency_percent=old_fuel.get("efficiency_percent"),
                  auxiliary_kwh_per_heat_kwh=old_fuel.get("auxiliary_kwh_per_heat_kwh"))
        if args["billing_unit"] not in (("kWh",) if args["kind"]=="natural_gas" else ("L","kg")):
            raise ValueError("invalid_fuel_unit")
        t=configure_fuel(t,sid,**args)
    if "tariff_plan" in payload:
        t=tariff_scenarios.configure(hass,t,sid,payload["tariff_plan"])
    if "scenario_cop" in payload:
        t=configure_electric_scenario(t,sid,payload["scenario_cop"])
    if "export_price" in payload:
        t=tariff_scenarios.configure_export(t,sid,payload["export_price"])
    if "solar_plan" in payload:
        from .solar_advice import configure
        t=configure(t,sid,payload["solar_plan"])
    from . import cascade_control
    if "cascade_controller" in payload:
        t=cascade_control.configure(hass,t,sid,payload["cascade_controller"])
    elif same_profile and group==previous_meta.get("cascade_group") and role=="leader" and previous_meta.get("cascade_controller"):
        t=cascade_control.configure(hass,t,sid,previous_meta["cascade_controller"])
    # Native individual and master controls must never share command targets.
    for s in t["sources"]:
        master=s.get(KEY,{}).get("cascade_controller",{})
        if master and cascade_control.conflicts(t,s["id"],master.get("bindings",{})):raise ValueError("shared_cascade_control")
    from . import auxiliary_control
    for d in t.get("hub_devices",[]):
        if d.get("controller") and auxiliary_control.conflicts(t,d["id"],d["controller"]["bindings"]):raise ValueError("shared_auxiliary_control")
    return t


@websocket_api.websocket_command({vol.Required("type"):f"{DOMAIN}/source_inventory",vol.Required("entry_id"):str})
@websocket_api.require_admin
@callback
def ws_inventory(hass,connection,msg):
    owner=owner_for(hass,msg["entry_id"])
    if owner is None or not catalog_ready(hass,owner):
        connection.send_error(msg["id"],"configuration_unavailable","Equipment catalog unavailable; verify the integration or explicit legacy migration")
        return
    connection.send_result(msg["id"],snapshot(hass,EntryView(hass,owner.entry_id)))


def configure_informational_power(hass,topology,source_id,entity_id):
    """Map only an informational electrical-power sensor, never equipment controls."""
    if not any(s["id"]==source_id for s in topology["sources"]):
        raise ValueError("invalid_reference")
    if entity_id is not None:
        if not eligible(hass,"electrical_power",entity_id):raise ValueError("invalid_power_sensor")
        if any(b.get("entity_id")==entity_id and (b.get("role")=="thermal_power" or b.get("role")=="electrical_power" and b.get("owner_id")!=source_id) for b in topology.get("telemetry",[])):
            raise ValueError("shared_or_thermal_power_sensor")
    old=next((b for b in topology.get("telemetry",[]) if b["group"]=="sources" and b["owner_id"]==source_id and b["role"]=="electrical_power"),{})
    if old.get("entity_id")==entity_id:return deepcopy(topology)
    return set_binding(topology,"sources",source_id,"electrical_power",entity_id,old.get("name"))


@websocket_api.websocket_command({vol.Required("type"):f"{DOMAIN}/source_save",vol.Required("entry_id"):str,
                                  vol.Required("revision"):str,vol.Required("payload"):dict})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_save(hass,connection,msg):
    owner=owner_for(hass,msg["entry_id"])
    if owner is None:
        connection.send_error(msg["id"],"invalid_reference","Unknown installation")
        return
    async with lock(hass,owner):
        if not catalog_ready(hass,owner):
            connection.send_error(msg["id"],"configuration_unavailable","Equipment catalog unavailable; verify the integration or explicit legacy migration")
            return
        view=EntryView(hass,owner.entry_id)
        import asyncio
        locks=hass.data.setdefault(EMBEDDED,{}).setdefault("draft_locks",{})
        async with locks.setdefault(view.entry_id,asyncio.Lock()):
            if revision(view)!=msg["revision"]:
                connection.send_error(msg["id"],"configuration_changed","Reload configuration")
                return
            try:
                payload=msg["payload"]
                current=view.options.get("topology",empty_topology())
                if "detect" in payload:
                    if set(payload)!={"detect","identity"}: raise ValueError("invalid_detector")
                    t=add_detected(hass,current,payload["detect"],payload["identity"])
                elif "external_meter" in payload:
                    if set(payload)!={"external_meter"}: raise ValueError("invalid_configuration")
                    from .external_meter import configure
                    raw=payload["external_meter"]
                    t=configure(hass,current,raw["source_id"],raw.get("entity_id"))
                elif "power_meter" in payload:
                    if set(payload)!={"power_meter"}:raise ValueError("invalid_configuration")
                    raw=payload["power_meter"]
                    if not isinstance(raw,dict) or set(raw)!={"source_id","entity_id"}:raise ValueError("invalid_configuration")
                    t=configure_informational_power(hass,current,raw["source_id"],raw["entity_id"])
                elif "hydraulic_fluid" in payload:
                    if set(payload)!={"hydraulic_fluid"}: raise ValueError("invalid_configuration")
                    f=payload["hydraulic_fluid"]
                    t=configure_hydraulic_fluid(current,f["source_ids"],f["fluid_type"],f.get("density_kg_m3"),f.get("cp_j_kgk"),f.get("concentration"))
                else:
                    t=apply(hass,current,payload)
                update_options(hass,view,options={**view.options,"topology":t})
                if "external_meter" in payload:
                    from .source_observations import RUNTIME
                    monitor=hass.data.get(RUNTIME,{}).get(owner.entry_id)
                    if monitor:await monitor.sample(None)
                connection.send_result(msg["id"],snapshot(hass,view))
            except (ValueError,TypeError,KeyError) as exc:
                connection.send_error(msg["id"],"invalid_configuration",str(exc))


@websocket_api.websocket_command({vol.Required("type"):f"{DOMAIN}/source_remove",vol.Required("entry_id"):str,
    vol.Required("revision"):str,vol.Required("source_id"):str,vol.Required("confirmed"):vol.In((True,)),vol.Optional("detach_related",default=False):bool})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_remove(hass,connection,msg):
    owner=owner_for(hass,msg["entry_id"])
    if owner is None:
        connection.send_error(msg["id"],"invalid_reference","Unknown installation")
        return
    async with lock(hass,owner):
        try:
            if not catalog_ready(hass,owner): raise ValueError("configuration_unavailable")
            view=EntryView(hass,owner.entry_id)
            import asyncio
            async with hass.data.setdefault(EMBEDDED,{}).setdefault("draft_locks",{}).setdefault(view.entry_id,asyncio.Lock()):
                if revision(view)!=msg["revision"]: raise ValueError("configuration_changed")
                t=view.options.get("topology",empty_topology())
                sid=msg["source_id"]
                dependents=[s["name"] for s in t["sources"] if s.get(KEY,{}).get("parent_id")==sid]
                dependents += [d["name"] for d in t.get("hub_devices",[]) if d.get("source_id")==sid]
                if dependents and not msg["detach_related"]:
                    raise ValueError("object_in_use: "+", ".join(dependents))
                from .thermelyvo_engine.source_assignment import unlink_source
                t=unlink_source(t,sid)
                if dependents:
                    for s in t["sources"]:
                        if s.get(KEY,{}).get("parent_id")==sid:s[KEY]["parent_id"]=None
                    # Reissue component identity on attribution change: historical
                    # intervals must never become attributed to another source.
                    from uuid import uuid4
                    for d in t.get("hub_devices",[]):
                        if d.get("source_id")==sid:
                            d["source_id"]=None;d["id"]=uuid4().hex;d.pop("controller",None)
                t=remove_item(t,"sources",sid,confirmed=True)
                update_options(hass,view,options={**view.options,"topology":t,"hub_catalog_initialized":True})
                connection.send_result(msg["id"],snapshot(hass,view))
        except (ValueError,TypeError,KeyError) as exc:
            connection.send_error(msg["id"],"remove_failed",str(exc))


@websocket_api.websocket_command({vol.Required("type"):f"{DOMAIN}/device_save",vol.Required("entry_id"):str,
    vol.Required("revision"):str,vol.Required("payload"):dict})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_device_save(hass,connection,msg):
    owner=owner_for(hass,msg["entry_id"])
    if owner is None:
        connection.send_error(msg["id"],"invalid_reference","Unknown installation")
        return
    async with lock(hass,owner):
        try:
            if not catalog_ready(hass,owner):raise ValueError("configuration_unavailable")
            view=EntryView(hass,owner.entry_id)
            import asyncio
            async with hass.data.setdefault(EMBEDDED,{}).setdefault("draft_locks",{}).setdefault(view.entry_id,asyncio.Lock()):
                if revision(view)!=msg["revision"]:raise ValueError("configuration_changed")
                t=installation_devices.apply(hass,view.options.get("topology",empty_topology()),msg["payload"])
                update_options(hass,view,options={**view.options,"topology":t})
                connection.send_result(msg["id"],snapshot(hass,view))
        except (ValueError,TypeError,KeyError) as exc:
            connection.send_error(msg["id"],"device_configuration_failed",str(exc))


@websocket_api.websocket_command({vol.Required("type"):f"{DOMAIN}/catalog_export",vol.Required("entry_id"):str})
@websocket_api.require_admin
@callback
def ws_catalog_export(hass,connection,msg):
    from . import catalog_backup
    from .thermelyvo_engine.storage_identity import generation
    owner=owner_for(hass,msg["entry_id"])
    if owner is None or not catalog_ready(hass,owner):
        connection.send_error(msg["id"],"configuration_unavailable","Equipment catalog unavailable; verify the integration or explicit legacy migration")
        return
    view=EntryView(hass,owner.entry_id)
    try:
        connection.send_result(msg["id"],{"content":catalog_backup.export(view.options.get("topology",empty_topology()),view.entry_id,generation(view))})
    except (ValueError,TypeError) as exc:
        connection.send_error(msg["id"],"export_failed",str(exc))


@websocket_api.websocket_command({vol.Required("type"):f"{DOMAIN}/catalog_restore",vol.Required("entry_id"):str,
    vol.Required("revision"):str,vol.Required("content"):str,vol.Optional("token"):str,vol.Optional("confirmed"):bool})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_catalog_restore(hass,connection,msg):
    import asyncio
    from . import catalog_backup
    from .thermelyvo_engine.storage_identity import generation
    owner=owner_for(hass,msg["entry_id"])
    if owner is None:
        connection.send_error(msg["id"],"invalid_reference","Unknown installation")
        return
    async with lock(hass,owner):
        try:
            if not catalog_ready(hass,owner):raise ValueError("configuration_unavailable")
            view=EntryView(hass,owner.entry_id)
            async with hass.data.setdefault(EMBEDDED,{}).setdefault("draft_locks",{}).setdefault(view.entry_id,asyncio.Lock()):
                if revision(view)!=msg["revision"]:raise ValueError("configuration_changed")
                t,review=catalog_backup.prepare(view.options.get("topology",empty_topology()),msg["content"],view.entry_id,generation(view),msg["revision"])
                if msg.get("confirmed") is True:
                    if msg.get("token")!=review["token"]:raise ValueError("review_required")
                    if review["changes"]:update_options(hass,view,options={**view.options,"topology":t})
                    connection.send_result(msg["id"],{"restored":True,"inventory":snapshot(hass,view)})
                else:
                    connection.send_result(msg["id"],review)
        except (ValueError,TypeError,KeyError,RecursionError) as exc:
            connection.send_error(msg["id"],"restore_failed",str(exc))


@websocket_api.websocket_command({vol.Required("type"):f"{DOMAIN}/legacy_migrate",vol.Required("entry_id"):str,
    vol.Required("revision"):str,vol.Optional("floor_id"):str,vol.Optional("manifold_id"):str,vol.Optional("token"):str,vol.Optional("confirmed"):bool})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_legacy_migrate(hass,connection,msg):
    import asyncio
    from .legacy_migration import prepare
    owner=owner_for(hass,msg["entry_id"])
    if owner is None:
        connection.send_error(msg["id"],"invalid_reference","Unknown installation")
        return
    async with lock(hass,owner):
        try:
            if not catalog_ready(hass,owner):raise ValueError("configuration_unavailable")
            view=EntryView(hass,owner.entry_id)
            async with hass.data.setdefault(EMBEDDED,{}).setdefault("draft_locks",{}).setdefault(view.entry_id,asyncio.Lock()):
                if revision(view)!=msg["revision"]:raise ValueError("configuration_changed")
                t,review=prepare(hass,owner,view.options.get("topology",empty_topology()),msg["revision"],msg.get("floor_id"),msg.get("manifold_id"))
                if msg.get("confirmed") is True:
                    if msg.get("token")!=review["token"]:raise ValueError("review_required")
                    if review["count"]:update_options(hass,view,options={**view.options,"topology":t})
                    connection.send_result(msg["id"],{"inventory":snapshot(hass,view),"review":review})
                else:connection.send_result(msg["id"],review)
        except (ValueError,TypeError,KeyError) as exc:
            connection.send_error(msg["id"],"migration_failed",str(exc))


@websocket_api.websocket_command({vol.Required("type"):f"{DOMAIN}/configuration_export",vol.Required("entry_id"):str})
@websocket_api.require_admin
@callback
def ws_configuration_export(hass,connection,msg):
    from .portable_configuration import export
    owner=owner_for(hass,msg["entry_id"])
    if owner is None or not catalog_ready(hass,owner):
        connection.send_error(msg["id"],"configuration_unavailable","Initialize Termoreglare")
        return
    try:connection.send_result(msg["id"],{"content":export(EntryView(hass,owner.entry_id).options.get("topology",empty_topology()))})
    except (ValueError,TypeError) as exc:connection.send_error(msg["id"],"export_failed",str(exc))


@websocket_api.websocket_command({vol.Required("type"):f"{DOMAIN}/configuration_restore",vol.Required("entry_id"):str,
    vol.Required("revision"):str,vol.Required("content"):str,vol.Required("mapping"):dict,vol.Optional("token"):str,vol.Optional("confirmed"):bool})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_configuration_restore(hass,connection,msg):
    from .portable_configuration import prepare
    from .thermelyvo_bridge import reset_configuration
    owner=owner_for(hass,msg["entry_id"])
    if owner is None or not catalog_ready(hass,owner):
        connection.send_error(msg["id"],"configuration_unavailable","Initialize Termoreglare")
        return
    def review(view):
        if revision(view)!=msg["revision"]:raise ValueError("configuration_changed")
        return prepare(hass,view.options.get("topology",empty_topology()),msg["content"],msg["mapping"],msg["revision"])
    try:
        if msg.get("confirmed") is True:
            def replacement(view):
                t,r=review(view)
                if r["token"]!=msg.get("token"):raise ValueError("review_required")
                return t
            result=await reset_configuration(hass,owner,"archive",replacement_builder=replacement)
            connection.send_result(msg["id"],{**result,"inventory":snapshot(hass,EntryView(hass,owner.entry_id))})
        else:
            async with lock(hass,owner):
                _,r=review(EntryView(hass,owner.entry_id))
                connection.send_result(msg["id"],r)
    except (ValueError,TypeError,KeyError,RecursionError,RuntimeError) as exc:
        connection.send_error(msg["id"],"restore_failed",str(exc))


@websocket_api.websocket_command({vol.Required("type"):f"{DOMAIN}/cascade_command",vol.Required("entry_id"):str,
    vol.Required("revision"):str,vol.Required("leader_id"):str,vol.Required("role"):str,
    vol.Required("value"):object,vol.Required("expected"):object,vol.Required("confirmed"):vol.In((True,))})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_cascade_command(hass,connection,msg):
    import asyncio
    from .cascade_control import execute
    owner=owner_for(hass,msg["entry_id"])
    if owner is None:
        connection.send_error(msg["id"],"invalid_reference","Unknown installation")
        return
    async with lock(hass,owner):
        try:
            if not catalog_ready(hass,owner):raise ValueError("configuration_unavailable")
            view=EntryView(hass,owner.entry_id)
            async with hass.data.setdefault(EMBEDDED,{}).setdefault("draft_locks",{}).setdefault(view.entry_id,asyncio.Lock()):
                if revision(view)!=msg["revision"]:raise ValueError("configuration_changed")
                t=view.options["topology"];source=next((s for s in t["sources"] if s["id"]==msg["leader_id"]),None)
                if source is None:raise ValueError("invalid_reference")
                result=await execute(hass,t,source,msg["role"],msg["value"],msg["expected"])
                connection.send_result(msg["id"],result)
        except Exception as exc:
            connection.send_error(msg["id"],"command_unconfirmed",str(exc) or type(exc).__name__)


@websocket_api.websocket_command({vol.Required("type"):f"{DOMAIN}/auxiliary_command",vol.Required("entry_id"):str,
    vol.Required("revision"):str,vol.Required("device_id"):str,vol.Required("role"):str,
    vol.Required("value"):object,vol.Required("expected"):object,vol.Required("confirmed"):vol.In((True,))})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_auxiliary_command(hass,connection,msg):
    import asyncio
    from .auxiliary_control import execute
    owner=owner_for(hass,msg["entry_id"])
    if owner is None:
        connection.send_error(msg["id"],"invalid_reference","Unknown installation")
        return
    async with lock(hass,owner):
        try:
            if not catalog_ready(hass,owner):raise ValueError("configuration_unavailable")
            view=EntryView(hass,owner.entry_id)
            async with hass.data.setdefault(EMBEDDED,{}).setdefault("draft_locks",{}).setdefault(view.entry_id,asyncio.Lock()):
                if revision(view)!=msg["revision"]:raise ValueError("configuration_changed")
                t=view.options["topology"];d=next((x for x in t.get("hub_devices",[]) if x["id"]==msg["device_id"]),None)
                if d is None:raise ValueError("invalid_reference")
                result=await execute(hass,t,d,msg["role"],msg["value"],msg["expected"])
                connection.send_result(msg["id"],result)
        except Exception as exc:connection.send_error(msg["id"],"command_unconfirmed",str(exc) or type(exc).__name__)


def async_register_api(hass):
    key="hyundai_controller_source_api_registered"
    if not hass.data.get(key):
        websocket_api.async_register_command(hass,ws_inventory)
        websocket_api.async_register_command(hass,ws_save)
        websocket_api.async_register_command(hass,ws_remove)
        websocket_api.async_register_command(hass,ws_device_save)
        websocket_api.async_register_command(hass,ws_catalog_export)
        websocket_api.async_register_command(hass,ws_catalog_restore)
        websocket_api.async_register_command(hass,ws_legacy_migrate)
        websocket_api.async_register_command(hass,ws_configuration_export)
        websocket_api.async_register_command(hass,ws_configuration_restore)
        websocket_api.async_register_command(hass,ws_cascade_command)
        websocket_api.async_register_command(hass,ws_auxiliary_command)
        hass.data[key]=True
