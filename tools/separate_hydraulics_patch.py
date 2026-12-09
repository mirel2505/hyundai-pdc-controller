"""Keep the physical room/circuit graph unchanged for all shared-sensor analysis."""
def apply(target):
    def edit(path,pairs):
        p=target/path
        s=p.read_text()
        for a,b in pairs:
            if s.count(a)!=1:raise RuntimeError("Separate hydraulics patch anchor: "+path+" "+a[:100])
            s=s.replace(a,b)
        p.write_text(s)

    edit("curve_gate.py",[
        ('from .shared_thermal_groups import project','from .shared_thermal_groups import project, reference_rooms, unresolved_conflicts'),
        ('    topology,_,_=project(topology)','    _,_,groups=project(topology)'),
        ('ids & temperature_conflicts(topology)','ids & unresolved_conflicts(topology,groups)'),
        ('    return rooms, max(stamps, default=None)','    references=reference_rooms(rooms,groups)\n    if len(references)<2:return None,None\n    return references, max(stamps, default=None)')
    ])
    edit("balance_advice.py",[
        ('from .shared_thermal_groups import project','from .shared_thermal_groups import project, shared_members, unresolved_conflicts'),
        ('''    projected,observations,groups=project(topology,series)
    result=_recommendations(projected,observations,now,journal,since,reviews)
    for row in result.values():
        row["measurement_groups"]={rep:ids for rep,ids in groups.items()
            if any(c.get("room_id") in ids and any(m["id"]==c["manifold_id"] and m["zone_id"] in coupled_zones(topology,next(z["id"] for z in topology["zones"] if result[z["id"]] is row)) for m in topology["manifolds"]) for c in topology["circuits"])}
        for rep,ids in row["measurement_groups"].items():
            if rep in row["rooms"]:
                advice=row["rooms"][rep]
                advice["shared_room_ids"]=ids
                advice.pop("learning",None)
        if row.get("status")=="configure_rooms" and temperature_conflicts(projected):
            row["status"]="shared_reference_incompatible"
    return result''',
         '''    _,observations,groups=project(topology,series)
    result=_recommendations(topology,observations,now,journal,since,reviews)
    mids={m["id"]:m["zone_id"] for m in topology["manifolds"]}
    for zid,row in result.items():
        zones=coupled_zones(topology,zid)
        row["measurement_groups"]={rep:ids for rep,ids in groups.items()
            if any(c.get("room_id") in ids and mids.get(c["manifold_id"]) in zones for c in topology["circuits"])}
        for rep,ids in row["measurement_groups"].items():
            evidence=row["rooms"].get(rep)
            if evidence is None:continue
            # One observed temperature cannot identify any individual loop's
            # contribution. No collective or individual hydraulic prescription.
            for rid in ids:
                circuits=[dict(id=c["id"],position=c["position"],manifold_id=c["manifold_id"])
                          for c in topology["circuits"] if c.get("room_id")==rid and mids.get(c["manifold_id"])==zid]
                if not circuits:continue
                row["rooms"][rid]={"direction":"observe","shared_room_ids":ids,
                    "hydraulic_status":"independent_temperature_required",
                    "mean_error_c":evidence["mean_error_c"],
                    "relative_error_c":evidence["relative_error_c"],"circuits":circuits}
        if row.get("status")=="configure_rooms" and unresolved_conflicts(topology,groups):
            row["status"]="shared_reference_incompatible"
    return result'''),
        ('    end = int(now) // SLOT * SLOT\n    start = end - 2 * DAY','    _,_,groups=project(topology)\n    end = int(now) // SLOT * SLOT\n    start = end - 2 * DAY'),
        ('or ids & temperature_conflicts(topology)','or ids & unresolved_conflicts(topology,groups)'),
        ('        row["curve_gate"] = gate_status\n        if group_rooms is not None and valid(since):','        row["curve_gate"] = gate_status\n        if group_rooms is not None:\n            ids &= {r["id"] for r in group_rooms}\n        if group_rooms is not None and valid(since):')
    ])
    edit("adjustment_effect.py",[
        ('from .shared_thermal_groups import project','from .shared_thermal_groups import project, shared_members, unresolved_conflicts'),
        ('''    if not circuit or circuit.get("room_id") not in rooms:
        return result("configuration_changed", **context)
    rid = circuit["room_id"]
    context.update(room_id=rid, circuit_id=cid)
    if rid in groups:
        return result("shared_reference_adjustment", **context)''',
         '''    if not circuit:
        return result("configuration_changed", **context)
    rid = circuit.get("room_id")
    context.update(room_id=rid, circuit_id=cid)
    if rid in shared_members(groups):
        return result("shared_reference_adjustment", **context)
    if rid not in rooms:
        return result("configuration_changed", **context)'''),
        ('''    if set(targets) & temperature_conflicts(topology):
        return result("configuration_changed", **info)''',
         '''    if set(targets) & unresolved_conflicts(topology,groups):
        return result("configuration_changed", **info)
    aliases=shared_members(groups)-set(groups)
    targets={i:v for i,v in targets.items() if i not in aliases}
    if len(targets)<2 or rid not in targets:
        return result("configuration_changed", **info)''')
    ])
    edit("thermal_review.py",[
        ('from .shared_thermal_groups import project','from .shared_thermal_groups import project, reference_rooms, unresolved_conflicts'),
        ('    topology,series,_=project(topology,series)\n    if not topology.get','    topology,series,groups=project(topology,series)\n    if not topology.get'),
        ('    conflicts = temperature_conflicts(topology)','    conflicts = unresolved_conflicts(topology,groups)'),
        ("result[zid] = daily_observations(rooms, series, series.get('__outdoor__', {}), end, since=since)","result[zid] = daily_observations(reference_rooms(rooms,groups), series, series.get('__outdoor__', {}), end, since=since)")
    ])
    edit("frontend/panel.js",[
        ('O singură referință termică pentru camerele cu aceeași configurație. Echilibrăm grupul, nu presupunem temperaturi independente.','Senzor comun folosit o singură dată în analiza temperaturilor. Camerele, circuitele și reglajele hidraulice rămân separate.'),
        ('One thermal reference for rooms with identical configuration. Balance the group; do not assume independent room temperatures.','Shared sensor counted once in temperature analysis. Rooms, loops and hydraulic adjustments remain separate.'),
        ('      for(const [rep,ids] of Object.entries(a.measurement_groups||{}))names.set(rep,ids.map(rid=>entry.topology.rooms.find(r=>r.id===rid)?.name||rid).join(" + ")+this.t(" (grup comun)"," (shared group)"));','      // Keep physical room labels distinct, even with a common temperature reference.'),
        ('Echilibru relativ validat pe 24 h între referințele termice independente; camerele cu senzor comun sunt evaluate ca grup.','Echilibru relativ al referințelor de temperatură pe 24 h; nu certifică echilibrul individual al camerelor cu senzor comun.'),
        ('Relative balance validated over 24 h across independent thermal references; shared-sensor rooms are evaluated as a group.','Relative balance of temperature references over 24 h; does not certify individual balance of rooms with a shared sensor.'),
        ('Recomandare colectivă pentru circuitele grupului. Nu este identificat un circuit individual ca fiind cauza dezechilibrului.','Senzor comun: debitmetrele acestei camere rămân separate. Nu recomandăm un reglaj fără dovadă termică individuală.'),
        ('Collective advice for group loops. No individual circuit is identified as the cause of imbalance.','Shared sensor: this room’s flow meters remain separate. No adjustment is recommended without independent thermal evidence.'),
        ('Reglaj într-un grup comun: efectul individual nu poate fi separat.','Reglaj la o cameră cu senzor comun: efectul individual nu poate fi separat.'),
        ('Adjustment in a shared group: individual effect cannot be isolated.','Adjustment in a room with a shared sensor: individual effect cannot be isolated.')
    ])
