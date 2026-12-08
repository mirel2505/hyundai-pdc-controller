"""Explicit, repeatable legacy AHS identity transfer. Never command equipment."""
from copy import deepcopy
from hashlib import sha256
from math import isfinite
from .thermelyvo_engine.configuration_backup import canonical
from .thermelyvo_engine.topology import add_item
from .source_inventory import apply, matching_sources, midea_candidates, eligible, registered, KEY

def prepare(hass,owner,topology,revision,floor_id=None):
    prefix=owner.data.get("prefix")
    options=owner.options
    if not prefix:raise ValueError("not_legacy_installation")
    t=deepcopy(topology)
    operations=[]
    notes=[]
    matches=[m for m in matching_sources(t,prefix) if m["strong"]]
    if len(matches)>1:raise ValueError("ambiguous_primary_source")
    candidate=next((x for x in midea_candidates(hass) if x["prefix"]==prefix),None)
    current=next((s for s in t["sources"] if matches and s["id"]==matches[0]["id"]),None)
    if candidate is None:
        if not current or current.get(KEY,{}).get("prefix")!=prefix:raise ValueError("legacy_bridge_unavailable")
        notes.append("Pompa este deja asociată; bridge momentan indisponibil.")
    else:
        bindings={b["role"]:b["entity_id"] for b in t.get("telemetry",[]) if current and b["group"]=="sources" and b["owner_id"]==current["id"]}
        proposed={r:e for r,e in candidate["bindings"].items() if r not in bindings}
        for role,option in (("electrical_energy","meter"),("thermal_power","thermal_power_sensor")):
            eid=options.get(option)
            if eid and role not in bindings:
                if eligible(hass,role,eid):proposed[role]=eid
                else:notes.append("Contor legacy incompatibil sau indisponibil: "+str(eid))
        if not current or current.get(KEY,{}).get("prefix")!=prefix or proposed:
            payload={"name":current["name"] if current else options.get("pump_name") or candidate["name"] or prefix,
                     "source_type":"heat_pump","profile":"midea","prefix":prefix,"bindings":proposed}
            if current:payload["id"]=current["id"]
            else:payload.update(manufacturer=candidate.get("manufacturer") or "",model=candidate.get("model") or "")
            # Legacy retains exclusive control, never authorize new controls via migration.
            payload["control_enabled"]=False
            operations.append({"kind":"primary","name":payload["name"],"existing_id":payload.get("id"),"bindings":proposed})
            t=apply(hass,t,payload)
    if floor_id is not None and floor_id not in {f["id"] for f in t["floors"]}:raise ValueError("invalid_floor")
    for eid,name in sorted(options.get("temperatures",{}).items()):
        if not isinstance(eid,str) or not eid.startswith(("sensor.","climate.")) or not isinstance(name,str) or not name.strip():
            raise ValueError("invalid_legacy_room")
        existing=[b for b in t["bindings"] if b["entity_id"]==eid]
        if len(existing)>1:raise ValueError("ambiguous_room_binding")
        if existing:
            notes.append("Senzor deja asociat; camera și ținta păstrate: "+eid)
            continue
        if not floor_id:
            notes.append("Selectează etajul pentru camera: "+name)
            continue
        if not registered(hass,eid):
            notes.append("Senzor legacy indisponibil: "+eid)
            continue
        state=hass.states.get(eid)
        if eid.startswith("sensor.") and state and state.state not in ("unknown","unavailable") and state.attributes.get("unit_of_measurement") not in ("°C","°F","K","C","F"):
            notes.append("Unitate temperatură neconfirmată: "+eid)
            continue
        config=options.get("room_config",{}).get(eid,{})
        target=config.get("target",options.get("comfort"))
        if type(target) not in (int,float) or not isfinite(target) or not 5<=target<=40:target=None
        if any(r["floor_id"]==floor_id and r["name"].casefold()==name.strip().casefold() for r in t["rooms"]):
            notes.append("Nume cameră existent; asociază manual senzorul: "+name)
            continue
        operations.append({"kind":"room","name":name,"entity_id":eid,"floor_id":floor_id,"target_c":target})
        t,rid=add_item(t,"rooms",name,floor_id=floor_id,heating_target_c=target)
        t,_=add_item(t,"bindings",name,room_id=rid,entity_id=eid)
    if any(v.get("circuits") for v in options.get("room_config",{}).values()):
        notes.append("Debitele și pozițiile legacy rămân în AHS: asocierea distribuitorului trebuie confirmată manual, nu dedusă.")
    notes.append("Configurația AHS și istoricul original rămân nemodificate. Nu se inventează date istorice Termoreglare.")
    review={"operations":operations,"notes":notes,"count":len(operations)}
    review["token"]=sha256(canonical([revision,prefix,floor_id,review]).encode()).hexdigest()
    return t,review
