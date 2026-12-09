"""Validated full topology transfer; fresh identities and no restored authorization."""
from copy import deepcopy
from hashlib import sha256
import json
from math import isfinite
from .thermelyvo_engine.configuration_backup import canonical,_pairs,MAX_BYTES
from .thermelyvo_engine.topology import COLLECTIONS,empty_topology,add_item
from .thermelyvo_engine.dashboard_config import temperature_entities
from .thermelyvo_engine.ha_registry_reader import read_structure
from .thermelyvo_engine.telemetry import ROLE_GROUPS,set_binding
from .thermelyvo_engine.advanced_config import candidates
from .thermelyvo_engine.advanced_context import configure as context
from .thermelyvo_engine.building_details import configure_building
from .thermelyvo_engine.room_physics import configure_room
from .thermelyvo_engine.source_settings import set_source_settings
from .thermelyvo_engine.operation_mode import configure_mode
from .thermelyvo_engine.fuel_economics import configure_fuel,configure_electric_scenario,configure_strategy
from .thermelyvo_engine.accounting_meter import configure_raw_meter,meter_unit
from .thermelyvo_engine.equipment_reference import configure_equipment
from .thermelyvo_engine.capacity_reference import configure_capacity
from .source_inventory import apply,registered,eligible
from . import installation_devices,tariff_scenarios

FORMAT="termic_hub.configuration"
BASE={
    "floors":(),"zones":("operating_mode","circuit_control"),"sources":("source_type","zone_ids"),
    "rooms":("floor_id","area_m2","heating_target_c","cooling_target_c"),
    "manifolds":("floor_id","zone_id"),"circuits":("manifold_id","room_id","position","length_m"),
    "bindings":("room_id","entity_id","attribute"),
}
MEAS=("fluid_type","density_kg_m3","cp_j_kgk","tariff","currency","power_boundary_confirmed","energy_boundary_confirmed")
EXTRA={
    "floors":{"ha_floor_id"},"zones":{"source_strategy","declared_switch_c","hub_primary_source_id"},
    "rooms":{"ha_area_id","comfort_tolerance_c","comfort_lower_c","comfort_upper_c","condensation_margin_c","room_physics","advanced_context","hub_emitters","hub_terminal","hub_terminal_intervention_at"},
    "bindings":{"offset_c"},"sources":set(MEAS)|{"hub_glycol_percent","hub_external_meter","hub_source","mode_binding","fuel","raw_fuel_meter","scenario_cop","equipment_profile","controller_reference","capacity_reference","defrost_signed_power_entity","hub_tariff","hub_export_price","hub_solar_plan"},
    "manifolds":set(),"circuits":{"hub_legacy_flow_lmin"},
}
META={"profile","prefix","manufacturer","model","capacity_kw","cascade_group","cascade_role","cascade_strategy","subtype","parent_id","activity_entity","controls","control_enabled","device_id","cascade_controller"}
REF_FIELDS={"floor_id","zone_id","room_id","manifold_id"}
TOP=set(COLLECTIONS)|{"schema_version","telemetry","hub_devices","building_details","advanced_context","outdoor_entity_id","hub_climate"}

def export(topology):
    result=canonical({"format":FORMAT,"version":1,"topology":topology})
    if len(result.encode("utf-8"))>MAX_BYTES:raise ValueError("configuration_too_large")
    return result

def keys(value,allowed):
    if not isinstance(value,dict) or not set(value)<=set(allowed):raise ValueError("unsupported_configuration_field")

def number(value,lo,hi):
    if type(value) not in (int,float) or not isfinite(value) or not lo<=value<=hi:raise ValueError("invalid_number")
    return value

def prepare(hass,current,content,mapping,revision):
    if not isinstance(content,str) or len(content.encode("utf-8"))>MAX_BYTES:raise ValueError("configuration_too_large")
    doc=json.loads(content,object_pairs_hook=_pairs)
    if not isinstance(doc,dict) or set(doc)!={"format","version","topology"} or doc["format"]!=FORMAT or type(doc["version"]) is not int or doc["version"]!=1:raise ValueError("invalid_backup")
    desired=doc["topology"];keys(desired,TOP)
    if desired.get("schema_version")!=1:raise ValueError("invalid_schema")
    keys(mapping,{"entities","prefixes","devices","floors","areas"})
    for group,values in mapping.items():
        if not isinstance(values,dict) or any(not isinstance(k,str) or not isinstance(v,str) or not v for k,v in values.items()):raise ValueError("invalid_remapping")
    notes=[];used={k:set() for k in mapping};ids={}
    def mapped(group,value):
        if value is None:return None
        if not isinstance(value,str):raise ValueError("invalid_reference")
        if value in mapping.get(group,{}):used[group].add(value)
        new=mapping.get(group,{}).get(value,value)
        if new!=value:notes.append({"field":group,"before":value,"after":new})
        return new
    def entity(value):
        if value is None:return None
        new=mapped("entities",value)
        if not registered(hass,new):raise ValueError("missing_entity: "+new)
        return new
    def ref(value):
        if value is None:return None
        if value not in ids:raise ValueError("invalid_reference")
        return ids[value]
    def row(group,id):
        return next(x for x in t[group] if x["id"]==id)
    def remap_context(fields):
        return {k:({ref(i):v for i,v in x.items()} if k=="neighbors" else entity(x) if isinstance(x,str) else x) for k,x in fields.items()}
    t=empty_topology()
    floors,areas=read_structure(hass)
    temps=temperature_entities(hass)
    for group in ("floors","zones","rooms","manifolds","circuits","sources","bindings"):
        rows=desired.get(group)
        if not isinstance(rows,list):raise ValueError("invalid_collection")
        for old in rows:
            keys(old,{"id","name"}|set(BASE[group])|EXTRA[group])
            old_id=old["id"]
            if not isinstance(old_id,str) or not old_id or old_id in ids:raise ValueError("duplicate_identity")
            fields={k:old[k] for k in BASE[group] if k in old}
            for k in REF_FIELDS & fields.keys():fields[k]=ref(fields[k])
            if "zone_ids" in fields:fields["zone_ids"]=[ref(z) for z in fields["zone_ids"]]
            if "entity_id" in fields:
                fields["entity_id"]=entity(fields["entity_id"])
                if fields["entity_id"] not in temps or fields["entity_id"].startswith("weather."):raise ValueError("invalid_temperature_entity")
                if fields.get("attribute")!=("current_temperature" if fields["entity_id"].startswith("climate.") else None):raise ValueError("invalid_temperature_attribute")
            t,new=add_item(t,group,old["name"],**fields);ids[old_id]=new
            item=row(group,new)
            if group=="floors" and old.get("ha_floor_id"):
                value=mapped("floors",old["ha_floor_id"])
                if value not in floors or any(x.get("ha_floor_id")==value for x in t["floors"]):raise ValueError("invalid_native_floor")
                item["ha_floor_id"]=value
            if group=="rooms" and old.get("ha_area_id"):
                value=mapped("areas",old["ha_area_id"])
                if value not in areas or any(x.get("ha_area_id")==value for x in t["rooms"]):raise ValueError("invalid_native_area")
                item["ha_area_id"]=value
            if group=="zones" and "source_strategy" in old:
                t=configure_strategy(t,new,old["source_strategy"],old.get("declared_switch_c"))
            if group=="rooms":
                for k,lo,hi in (("comfort_tolerance_c",.1,2),("condensation_margin_c",2,5)):
                    if k in old:item[k]=number(old[k],lo,hi)
                if "comfort_lower_c" in old or "comfort_upper_c" in old:
                    from .thermelyvo_engine.temperature import valid_bounds
                    lo,hi=old.get("comfort_lower_c"),old.get("comfort_upper_c")
                    if not valid_bounds(lo,hi):raise ValueError("invalid_number")
                    item.update(comfort_lower_c=lo,comfort_upper_c=hi)
                if "hub_emitters" in old:
                    from .thermelyvo_engine.advanced_config import apply as advanced_apply
                    t=advanced_apply(hass,t,"advanced_emitters",{"id":new,"emitters":old["hub_emitters"]})
                if "room_physics" in old:t=configure_room(t,new,old["room_physics"])
            if group=="bindings" and "offset_c" in old:item["offset_c"]=number(old["offset_c"],-5,5)
            if group=="circuits" and "hub_legacy_flow_lmin" in old:item["hub_legacy_flow_lmin"]=number(old["hub_legacy_flow_lmin"],0,10)
    for old in desired["zones"]:
        if "hub_primary_source_id" in old:
            z=row("zones",ref(old["id"]))
            primary=ref(old["hub_primary_source_id"])
            if not any(x["id"]==primary and z["id"] in x.get("zone_ids",[]) for x in t["sources"]):
                raise ValueError("invalid_primary_source")
            z["hub_primary_source_id"]=primary
    if desired.get("outdoor_entity_id"):
        eid=entity(desired["outdoor_entity_id"])
        if eid not in temps or not eid.startswith(("sensor.","weather.")) or eid in {b["entity_id"] for b in t["bindings"]}:raise ValueError("invalid_outdoor_entity")
        t["outdoor_entity_id"]=eid
    if "building_details" in desired:t=configure_building(t,desired["building_details"])
    if "advanced_context" in desired:t=context(t,"site",remap_context(desired["advanced_context"]))
    if "hub_climate" in desired:notes.append({"field":"external_weather_consent","before":"enabled","after":"reconfirmation_required"})
    from .thermelyvo_engine.universal_emitters import configure as configure_terminal,SENSORS
    for old in desired["rooms"]:
        if old.get("hub_terminal"):
            p=deepcopy(old["hub_terminal"]);p["zone_id"]=ref(p["zone_id"])
            for k,profile in p["profiles"].items():
                for field in SENSORS[k]:
                    if field in profile:profile[field]=entity(profile[field])
            t=configure_terminal(hass,t,ref(old["id"]),p)
    for old in desired["rooms"]:
        if "advanced_context" in old:t=context(t,"room",remap_context(old["advanced_context"]),ref(old["id"]))
    # Configure identities first, then typed sensor mappings, then declarations.
    for old in desired["sources"]:
        sid=ref(old["id"]);meta=old.get("hub_source")
        if meta is not None:
            keys(meta,META)
            p={k:deepcopy(v) for k,v in meta.items() if k not in ("control_enabled","controls","parent_id","activity_entity","prefix","device_id","cascade_controller")}
            p.update(id=sid,name=old["name"],source_type=old["source_type"],control_enabled=False,
                     parent_id=ref(meta.get("parent_id")),activity_entity=entity(meta.get("activity_entity")),
                     prefix=mapped("prefixes",meta.get("prefix")) if meta.get("prefix") else "",
                     device_id=mapped("devices",meta.get("device_id")),
                     controls={r:entity(e) for r,e in meta.get("controls",{}).items()})
            t=apply(hass,t,p)
            if meta.get("control_enabled"):notes.append({"field":"authorization","before":old["name"],"after":"disabled"})
    from .cascade_control import configure as configure_cascade
    for old in desired["sources"]:
        master=old.get("hub_source",{}).get("cascade_controller")
        if master:
            master=deepcopy(master);master["enabled"]=False;master["bindings"]={r:entity(e) for r,e in master["bindings"].items()}
            t=configure_cascade(hass,t,ref(old["id"]),master)
            notes.append({"field":"cascade_authorization","before":old["name"],"after":"disabled"})
    allowed={x["entity_id"]:x["roles"] for x in candidates(hass)}
    seen=set();energy=set()
    for b in desired.get("telemetry",[]):
        keys(b,{"group","owner_id","role","entity_id","name"})
        group,owner,role,eid=b["group"],ref(b["owner_id"]),b["role"],entity(b["entity_id"])
        if group not in ROLE_GROUPS or role not in ROLE_GROUPS[group] or (group,owner,role) in seen:raise ValueError("invalid_role")
        if role not in allowed.get(eid,[]) or eid==t.get("outdoor_entity_id") or eid in {x["entity_id"] for x in t["bindings"]}:raise ValueError("invalid_entity")
        seen.add((group,owner,role))
        if group=="sources" and role in ("electrical_energy","thermal_energy"):
            if eid in energy:raise ValueError("shared_meter")
            energy.add(eid)
        t=set_binding(t,group,owner,role,eid,b.get("name"))
    for old in desired["sources"]:
        sid=ref(old["id"])
        if set(MEAS)&set(old):
            fields={k:old[k] for k in MEAS if k in old}
            # A new installation/generation requires independent re-confirmation.
            fields.update(power_boundary_confirmed=False,energy_boundary_confirmed=False)
            t=set_source_settings(t,sid,**fields)
            if old.get("power_boundary_confirmed") or old.get("energy_boundary_confirmed"):notes.append({"field":"measurement_boundary","before":old["name"],"after":"reconfirmation_required"})
        if "hub_external_meter" in old:
            from uuid import uuid4
            cfg=old["hub_external_meter"]
            keys(cfg,{"entity_id","internal_entity","activation"})
            eid=entity(cfg["entity_id"]);internal=entity(cfg.get("internal_entity"))
            state=hass.states.get(eid)
            if state is None or state.attributes.get("state_class") not in ("total","total_increasing") or state.attributes.get("unit_of_measurement") not in ("Wh","kWh","MWh"):
                raise ValueError("invalid_meter")
            if not any(b["owner_id"]==sid and b["role"]=="electrical_energy" and b["entity_id"]==eid for b in t.get("telemetry",[])):
                raise ValueError("invalid_meter_binding")
            if internal and not eligible(hass,"electrical_energy",internal):raise ValueError("invalid_internal_meter")
            row("sources",sid)["hub_external_meter"]={"entity_id":eid,"internal_entity":internal,"activation":uuid4().hex}
            notes.append({"field":"external_meter","before":old["name"],"after":"reconfirmation_required"})
        if "hub_glycol_percent" in old:
            from .source_inventory import configure_hydraulic_fluid
            t=configure_hydraulic_fluid(t,[sid],old.get("fluid_type","unknown"),old.get("density_kg_m3"),old.get("cp_j_kgk"),old["hub_glycol_percent"])
        if old.get("defrost_signed_power_entity"):
            entity(old["defrost_signed_power_entity"]);notes.append({"field":"signed_defrost","before":old["name"],"after":"reconfirmation_required"})
        if "mode_binding" in old:
            m=old["mode_binding"];keys(m,{"entity_id","mapping"})
            t=configure_mode(t,sid,entity(m["entity_id"]),**{v:k for k,v in m["mapping"].items()})
        if "fuel" in old:
            f=deepcopy(old["fuel"]);f["fuel_currency"]=f.pop("currency")
            f["meter_entity"]=entity(f.get("meter_entity"))
            t=configure_fuel(t,sid,**f)
        if "raw_fuel_meter" in old:
            m=old["raw_fuel_meter"];keys(m,{"kind","entity_id","unit"})
            eid=entity(m["entity_id"]);state=hass.states.get(eid)
            if state is None or meter_unit(state.attributes)!=m["unit"]:raise ValueError("invalid_meter")
            t=configure_raw_meter(t,sid,m["kind"],eid,m["unit"])
        if "scenario_cop" in old:t=configure_electric_scenario(t,sid,old["scenario_cop"])
        if "equipment_profile" in old:t=configure_equipment(t,sid,old["equipment_profile"],old.get("controller_reference"))
        elif "controller_reference" in old:raise ValueError("invalid_equipment_profile")
        if "capacity_reference" in old:t=configure_capacity(t,sid,canonical(old["capacity_reference"]))
        if "hub_tariff" in old:
            p=deepcopy(old["hub_tariff"])
            if p.get("entity_id"):p["entity_id"]=entity(p["entity_id"])
            t=tariff_scenarios.configure(hass,t,sid,p)
        if "hub_export_price" in old:t=tariff_scenarios.configure_export(t,sid,old["hub_export_price"])
        if "hub_solar_plan" in old:
            from .solar_advice import configure
            t=configure(t,sid,old["hub_solar_plan"])
    for d in desired.get("hub_devices",[]):
        keys(d,{"id","kind","name","source_id","zone_id","room_id","bindings","nominal_kw","controller"})
        controller=deepcopy(d.get("controller"))
        if controller:
            controller["enabled"]=False;controller["bindings"]={r:entity(e) for r,e in controller["bindings"].items()}
            notes.append({"field":"auxiliary_authorization","before":d["name"],"after":"disabled"})
        t=installation_devices.apply(hass,t,{"controller":controller,"name":d["name"],"kind":d["kind"],"nominal_kw":d.get("nominal_kw"),"source_id":ref(d.get("source_id")),"zone_id":ref(d.get("zone_id")),"room_id":ref(d.get("room_id")),"bindings":{r:entity(e) for r,e in d["bindings"].items()}})
    if any(set(mapping[k])!=used[k] for k in mapping):raise ValueError("unused_remapping")
    counts={k:len(t[k]) for k in COLLECTIONS}
    counts["devices"]=len(t.get("hub_devices",[]));counts["telemetry"]=len(t.get("telemetry",[]))
    review={"counts":counts,"replaced_counts":{k:len(current.get(k,[])) for k in COLLECTIONS},"changes":notes,"archive":True}
    review["token"]=sha256(canonical([revision,doc,mapping,review]).encode()).hexdigest()
    return t,review
