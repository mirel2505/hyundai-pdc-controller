"""Explicit, repeatable legacy AHS identity transfer. Never command equipment."""
from copy import deepcopy
from hashlib import sha256
from math import isfinite
from .thermelyvo_engine.configuration_backup import canonical
from .thermelyvo_engine.topology import add_item
from .thermelyvo_engine.topology_remove import remove_item
from .source_inventory import apply, matching_sources, midea_candidates, eligible, registered, KEY

def prepare(hass,owner,topology,revision,floor_id=None,manifold_id=None):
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
    # AHS has global numbered loops, no manifold identity. Require an explicit
    # destination and import the old rates as declared references, not observations.
    if manifold_id is not None:
        manifold=next((m for m in t["manifolds"] if m["id"]==manifold_id),None)
        if not manifold:raise ValueError("invalid_manifold")
        positions=set()
        for eid,cfg in sorted(options.get("room_config",{}).items()):
            for raw,flow in sorted(cfg.get("circuits",{}).items()):
                if not isinstance(raw,str) or not raw.isdigit() or not 1<=int(raw)<=100 or type(flow) not in (int,float) or not isfinite(flow) or not 0<=flow<=10:raise ValueError("invalid_legacy_circuit")
                pos=int(raw)
                if pos in positions:raise ValueError("duplicate_legacy_position")
                positions.add(pos)
                binding=next((b for b in t["bindings"] if b["entity_id"]==eid),None)
                if not binding:
                    notes.append("Circuit "+raw+": camera nu este asociată; păstrat în AHS.")
                    continue
                rid=binding["room_id"]
                room=next(r for r in t["rooms"] if r["id"]==rid)
                if room["floor_id"]!=manifold["floor_id"]:
                    notes.append("Circuit "+raw+": etaj diferit; păstrat în AHS.")
                    continue
                c=next((c for c in t["circuits"] if c["manifold_id"]==manifold_id and c["position"]==pos),None)
                if c and c.get("room_id") not in (None,rid):
                    notes.append("Circuit "+raw+": cameră diferită; nu se suprascrie.")
                    continue
                if c and "hub_legacy_flow_lmin" in c:
                    if c["hub_legacy_flow_lmin"]!=flow:notes.append("Circuit "+raw+": referința deja importată este diferită; nu se suprascrie.")
                    continue
                operations.append({"kind":"circuit","name":"Circuit "+raw+" · "+room["name"],"entity_id":eid,"manifold_id":manifold_id,"position":pos,"legacy_flow_lmin":flow})
                if c is None or c.get("room_id") is None:
                    if c:t=remove_item(t,"circuits",c["id"],confirmed=True)
                    t,cid=add_item(t,"circuits",c["name"] if c else raw,manifold_id=manifold_id,room_id=rid,position=pos,length_m=c.get("length_m") if c else None)
                    c=next(x for x in t["circuits"] if x["id"]==cid)
                c["hub_legacy_flow_lmin"]=flow
        notes.append("Debitele importate sunt referințe AHS declarate; pentru analiză confirmă debitele reale într-o observație nouă.")
    elif any(v.get("circuits") for v in options.get("room_config",{}).values()):
        notes.append("Selectează explicit distribuitorul pentru importul circuitelor și debitelor legacy.")
    notes.append("Configurația AHS și istoricul original rămân nemodificate. Nu se inventează date istorice Termoreglare.")
    review={"operations":operations,"notes":notes,"count":len(operations)}
    review["token"]=sha256(canonical([revision,prefix,floor_id,manifold_id,review]).encode()).hexdigest()
    return t,review
