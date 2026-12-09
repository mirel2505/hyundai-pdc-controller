"""Use measurement groups in the heating balance and curve advice pipeline."""
from pathlib import Path
from shutil import copy2

def apply(target):
    copy2(Path(__file__).parent/"shared_thermal_groups.py",target/"shared_thermal_groups.py")
    def edit(path,pairs):
        p=target/path
        s=p.read_text()
        for a,b in pairs:
            if s.count(a)!=1:raise RuntimeError("Shared balance patch anchor: "+path+" "+a[:100])
            s=s.replace(a,b)
        p.write_text(s)
    edit("curve_gate.py",[
        ('from .topology import temperature_conflicts','from .topology import temperature_conflicts\nfrom .shared_thermal_groups import project'),
        ('    zones = coupled_zones(topology, zone_id)\n    if not floor_compatible(topology,zone_id):','    topology,_,_=project(topology)\n    zones = coupled_zones(topology, zone_id)\n    if not floor_compatible(topology,zone_id):'),
        ('if (not rooms or not ids <= bound or ids & temperature_conflicts(topology)','if (len(rooms)<2 or not ids <= bound or ids & temperature_conflicts(topology)'),
        ('def gate(topology, series, journal, zone_id, now, since):\n','def gate(topology, series, journal, zone_id, now, since):\n    topology,series,_=project(topology,series)\n')
    ])
    edit("balance_advice.py",[
        ('from .topology import temperature_conflicts','from .topology import temperature_conflicts\nfrom .shared_thermal_groups import project'),
        ('def recommendations(topology, series, now, journal, since, reviews=()):',
         '''def recommendations(topology, series, now, journal, since, reviews=()):
    projected,observations,groups=project(topology,series)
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
    return result


def _recommendations(topology, series, now, journal, since, reviews=()):'''),
        ('    zones=coupled_zones(topology,zone_id)\n    mids=', '    topology,series,_=project(topology,series)\n    zones=coupled_zones(topology,zone_id)\n    mids='),
        ('if not weather_changed and len(room["circuits"]) == 1:', 'if not weather_changed and len(room["circuits"]) == 1:')
    ])
    edit("adjustment_effect.py",[
        ('from .curve_gate import coupled_zones','from .curve_gate import coupled_zones\nfrom .shared_thermal_groups import project'),
        ('    zones = coupled_zones(topology, zone_id)\n    mids =', '    topology,series,groups=project(topology,series)\n    zones = coupled_zones(topology, zone_id)\n    mids ='),
        ('    context.update(room_id=rid, circuit_id=cid)','    context.update(room_id=rid, circuit_id=cid)\n    if rid in groups:\n        return result("shared_reference_adjustment", **context)')
    ])
    edit("thermal_review.py",[
        ('from .topology import temperature_conflicts','from .topology import temperature_conflicts\nfrom .shared_thermal_groups import project'),
        ('    if not topology.get(\'outdoor_entity_id\') or not finite(since):','    topology,series,_=project(topology,series)\n    if not topology.get(\'outdoor_entity_id\') or not finite(since):'),
        ('    if reviewed is not True:','    topology,series,_=project(topology,series)\n    if reviewed is not True:')
    ])
    edit("frontend/panel.js",[
        ('Nu sunt măsurători independente. Validarea echilibrului și recomandările individuale pentru grupul hidraulic afectat necesită senzori independenți.',
         'O singură referință termică pentru camerele cu aceeași configurație. Echilibrăm grupul, nu presupunem temperaturi independente.'),
        ('These are not independent measurements. Balance validation and individual advice for the affected hydraulic group require independent sensors.',
         'One thermal reference for rooms with identical configuration. Balance the group; do not assume independent room temperatures.'),
        ('const labels={collecting:this.t("Colectăm 48 h de date după configurare.","Collecting 48 h of data after setup."),',
         'const labels={shared_reference_incompatible:this.t("Referințe comune incompatibile: verifică țintele, calibrarea și zona circuitelor.","Incompatible shared references: check targets, calibration and circuit zone."),collecting:this.t("Colectăm 48 h de date după configurare.","Collecting 48 h of data after setup."),'),
        ('    for(const [id,a] of rows){\n      const zone=this.node("div",undefined,"advice-zone");',
         '''    for(const [id,a] of rows){
      for(const [rep,ids] of Object.entries(a.measurement_groups||{}))names.set(rep,ids.map(rid=>entry.topology.rooms.find(r=>r.id===rid)?.name||rid).join(" + ")+this.t(" (grup comun)"," (shared group)"));
      const zone=this.node("div",undefined,"advice-zone");'''),
        ('Echilibru relativ validat pe 24 h; abaterile față de ținta fiecărei camere sunt evaluate separat.',
         'Echilibru relativ validat pe 24 h între referințele termice independente; camerele cu senzor comun sunt evaluate ca grup.'),
        ('Relative balance validated over 24 h; deviations from each room target are evaluated separately.',
         'Relative balance validated over 24 h across independent thermal references; shared-sensor rooms are evaluated as a group.'),
        ('          if(Number.isFinite(r.relative_error_c))text.append',
         '''          if(r.shared_room_ids?.length>1)text.append(this.node("small",this.t("Recomandare colectivă pentru circuitele grupului. Nu este identificat un circuit individual ca fiind cauza dezechilibrului.","Collective advice for group loops. No individual circuit is identified as the cause of imbalance."),"muted"));
          if(Number.isFinite(r.relative_error_c))text.append'''),
        ('if(r.learning?.consistent && r.circuits.length===1','if(!r.shared_room_ids && r.learning?.consistent && r.circuits.length===1'),
        ('const states={observed_effect:this.t("Observație neconfirmată;','const states={shared_reference_adjustment:this.t("Reglaj într-un grup comun: efectul individual nu poate fi separat.","Adjustment in a shared group: individual effect cannot be isolated."),observed_effect:this.t("Observație neconfirmată;')
    ])
