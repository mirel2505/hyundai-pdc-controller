"""Additional graphical configuration, reusing original typed validators."""
from copy import deepcopy
from .telemetry import ROLE_GROUPS, BINARY, TEMPERATURES, UNITS, set_binding
from .fuel_economics import configure_fuel, configure_electric_scenario, configure_strategy
from .ha_registry_reader import read_entities
from .topology_edit import edit_item
from .topology import TopologyError

EXTRA_ACTIONS = {"hub_climate", "hub_assignment", "hub_unlink_source", "advanced_telemetry", "advanced_fuel", "advanced_cop",
                 "advanced_hybrid", "advanced_circuit", "advanced_emitters", "advanced_terminal", "advanced_terminal_intervention", "advanced_tariff_plan", "advanced_solar_plan"}


def candidates(hass):
    entities = {e["entity_id"]: e for e in read_entities(hass)}
    for state in hass.states.async_all():
        entities.setdefault(state.entity_id, {"entity_id": state.entity_id, "name": state.name})
    result = []
    for eid, item in entities.items():
        if item.get("disabled") or not eid.startswith(("sensor.", "binary_sensor.")):
            continue
        state = hass.states.get(eid)
        unit = state.attributes.get("unit_of_measurement") if state else None
        roles = []
        for role in set(ROLE_GROUPS["rooms"] + ROLE_GROUPS["manifolds"] + ROLE_GROUPS["sources"]):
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
        result.append(dict(entity_id=eid, name=item.get("name") or eid,
                           unit=unit, roles=sorted(roles)))
    return result


def apply(hass, topology, action, payload):
    if action == "hub_climate":
        from ..climate_context import configure
        return configure(hass,topology,payload)
    if action == "hub_assignment":
        from .source_assignment import configure_assignment
        return configure_assignment(topology,payload["id"],payload["strategy"],payload.get("primary"),payload["auxiliaries"])
    if action == "hub_unlink_source":
        if payload.get("confirmed") is not True:raise TopologyError("remove_confirmation_required")
        from .source_assignment import unlink_source
        return unlink_source(topology,payload["id"])
    if action == "advanced_tariff_plan":
        from ..tariff_scenarios import configure
        from .source_settings import set_source_settings
        sid=payload["id"];plan=payload["plan"]
        source=next((s for s in topology["sources"] if s["id"]==sid),None)
        if source is None or not isinstance(plan,dict):raise TopologyError("invalid_reference")
        if plan.get("mode")=="fixed":
            if set(plan)!={"mode","price","currency"}:raise TopologyError("invalid_tariff_plan")
            data=configure(hass,topology,sid,{"mode":"fixed"})
            fields={k:source.get(k,default) for k,default in (("fluid_type","unknown"),("density_kg_m3",None),("cp_j_kgk",None),("power_boundary_confirmed",False),("energy_boundary_confirmed",False))}
            return set_source_settings(data,sid,**fields,tariff=plan["price"],currency=plan["currency"])
        return configure(hass,topology,sid,plan)
    if action == "advanced_solar_plan":
        from ..solar_advice import configure
        from ..tariff_scenarios import configure_export
        data=configure(topology,payload["id"],payload.get("plan"))
        return configure_export(data,payload["id"],payload["export_price"])
    if action == "advanced_terminal":
        from .universal_emitters import configure
        return configure(hass,topology,payload["id"],payload.get("terminal"))
    if action == "advanced_terminal_intervention":
        from homeassistant.util import dt as dt_util
        data=deepcopy(topology);room=next((r for r in data["rooms"] if r["id"]==payload["id"]),None)
        if room is None or not room.get("hub_terminal") or payload.get("confirmed") is not True:raise TopologyError("invalid_reference")
        room["hub_terminal_intervention_at"]=dt_util.utcnow().isoformat()
        return data
    if action == "advanced_emitters":
        choices = payload["emitters"]
        allowed={"floor_water","radiator","fan_coil","wall_radiant","ceiling_radiant","floor_electric","other"}
        if not isinstance(choices,list) or not set(choices)<=allowed:
            raise TopologyError("invalid_emitter")
        data=deepcopy(topology)
        room=next((r for r in data["rooms"] if r["id"]==payload["id"]),None)
        if room is None: raise TopologyError("invalid_reference")
        room["hub_emitters"]=list(dict.fromkeys(choices))
        if room.get("hub_terminal") and set(room["hub_terminal"]["profiles"])!=set(choices):room.pop("hub_terminal",None)
        return data
    if action == "advanced_telemetry":
        group, owner = payload["group"], payload["id"]
        bindings = payload["bindings"]
        if group not in ("rooms", "manifolds", "sources") or not isinstance(bindings, dict) or not set(bindings) <= set(ROLE_GROUPS[group]):
            raise TopologyError("invalid_role")
        data = deepcopy(topology)
        allowed = {e["entity_id"]: e["roles"] for e in candidates(hass)}
        for role, eid in bindings.items():
            previous = next((b for b in data.get("telemetry", [])
                             if (b["group"], b["owner_id"], b["role"]) == (group, owner, role)), {})
            if eid == previous.get("entity_id"):
                continue
            if eid is not None and role not in allowed.get(eid, []):
                raise TopologyError("invalid_entity")
            data = set_binding(data, group, owner, role, eid, previous.get("name"))
        return data
    if action == "advanced_fuel":
        fields = payload["fields"]
        if not isinstance(fields, dict):
            raise TopologyError("invalid_reference")
        if fields.get("meter_entity") and fields["meter_entity"] not in {e["entity_id"] for e in candidates(hass)}:
            raise TopologyError("invalid_entity")
        return configure_fuel(topology, payload["id"], **fields)
    if action == "advanced_cop":
        return configure_electric_scenario(topology, payload["id"], payload.get("cop"))
    if action == "advanced_hybrid":
        return configure_strategy(topology, payload["id"], payload["strategy"], payload.get("threshold_c"))
    if action == "advanced_circuit":
        return edit_item(topology, "circuits", payload["id"], payload["name"],
                         position=payload["position"], length_m=payload.get("length_m"))
    raise TopologyError("invalid_reference")
