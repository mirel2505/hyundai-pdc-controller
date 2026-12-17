"""Allow intentional shared room temperature references without claiming independent evidence."""
def apply(target):
    def edit(path, pairs):
        p=target/path
        s=p.read_text()
        for old,new in pairs:
            if s.count(old)!=1:
                raise RuntimeError("Shared sensor patch anchor: "+path+" "+old[:100])
            s=s.replace(old,new)
        p.write_text(s)

    edit("topology.py",[
        ('if entity == data.get("outdoor_entity_id") or any(b["entity_id"] == entity for b in data["bindings"]):',
         'if entity == data.get("outdoor_entity_id") or any(b["entity_id"] == entity and b["room_id"] == room for b in data["bindings"]):')
    ])
    # Retain temperature_conflicts: shared readings cannot independently validate
    # room balancing or a source-wide temperature correction.
    edit("dashboard_config.py",[
        ('    if action == "bind":','    if action in ("bind", "replace_sensor"):'),
        ('        return add_item(data, "bindings", entity["name"][:120], room_id=p["room_id"],\n                        entity_id=p["entity_id"])[0]',
         '''        if action == "replace_sensor":
            binding=next((b for b in data["bindings"] if b["id"]==p["id"]),None)
            if binding is None:
                raise TopologyError("invalid_reference")
            if binding["entity_id"]==p["entity_id"]:
                return data
            return edit_item(data,"bindings",binding["id"],entity["name"][:120],entity_id=p["entity_id"])
        return add_item(data, "bindings", entity["name"][:120], room_id=p["room_id"],
                        entity_id=p["entity_id"])[0]''')
    ])
    edit("temperature_reader.py",[
        ('    readings = {}\n    for binding in topology["bindings"]:', '''    readings = {}
    owners={}
    for binding in topology["bindings"]:
        owners.setdefault(binding["entity_id"],set()).add(binding["room_id"])
    for binding in topology["bindings"]:'''),
        ('        readings.setdefault(binding["room_id"], []).append(read_binding(hass, binding))',
         '''        reading=read_binding(hass,binding)
        reading["shared_room_ids"]=sorted(owners[binding["entity_id"]]-{binding["room_id"]})
        reading["independent"]=not reading["shared_room_ids"]
        readings.setdefault(binding["room_id"], []).append(reading)''')
    ])
    edit("frontend/panel.js",[
        ('''      const used=new Set([...t.bindings.map(b=>b.entity_id),...(t.telemetry||[]).map(b=>b.entity_id),t.outdoor_entity_id]);''',
         '''      const used=new Set([...t.bindings.filter(b=>outdoor||b.room_id===room).map(b=>b.entity_id),...(t.telemetry||[]).map(b=>b.entity_id),t.outdoor_entity_id]);'''),
        ('''        .map(e=>[e.entity_id,(area&&e.area_id===area?"★ ":"")+e.name+" · "+(e.temperature_c==null?"—":e.temperature_c.toFixed(1)+" °C")+" ("+e.entity_id+")"]);''',
         '''        .map(e=>{const shared=t.bindings.filter(b=>b.entity_id===e.entity_id&&b.room_id!==room).map(b=>t.rooms.find(r=>r.id===b.room_id)?.name).filter(Boolean);
          return [e.entity_id,(area&&e.area_id===area?"★ ":"")+e.name+" · "+(e.temperature_c==null?"—":e.temperature_c.toFixed(1)+" °C")+(shared.length?" · "+this.t("Comun cu ","Shared with ")+shared.join(", "):"")+" ("+e.entity_id+")"];});'''),
        ('''          this.setupRemove(row,"bindings",binding.id,binding.name);''',
         '''          const shared=t.bindings.filter(b=>b.entity_id===binding.entity_id&&b.room_id!==room.id).map(b=>t.rooms.find(r=>r.id===b.room_id)?.name).filter(Boolean);
          if(shared.length)row.append(this.node("p",this.t("Senzor comun cu: ","Shared sensor with: ")+shared.join(", "), "status-warm"));
          const replace=this.setupForm(row,this.t("Înlocuiește senzorul","Replace sensor"),()=>this.setupAction("replace_sensor",{id:binding.id,entity_id:replacement.value}));
          const replacement=this.entityField(replace.form,this.t("Senzor nou","New sensor"),"",[["",blank],...sensorOptions(room.id)]);
          replacement.required=true;replace.form.append(this.node("small",this.t("Păstrează camera, circuitele și istoricul; corecția vechiului senzor nu se transferă.","Keeps the room, loops and history; the old sensor offset is not transferred."),"muted"));replace.finish();
          this.setupRemove(row,"bindings",binding.id,binding.name);'''),
        ('''    const rows=Object.entries(entry.balance_advice||{});''',
         '''    const common=new Map();
    for(const b of entry.topology.bindings||[]){const ids=common.get(b.entity_id)||new Set();ids.add(b.room_id);common.set(b.entity_id,ids);}
    for(const ids of common.values())if(ids.size>1){
      const names=entry.topology.rooms.filter(r=>ids.has(r.id)).map(r=>r.name);
      box.append(this.node("p",this.t("Referință comună: ","Shared reference: ")+names.join(", ")+". "+this.t("Nu sunt măsurători independente. Validarea echilibrului și recomandările individuale pentru grupul hidraulic afectat necesită senzori independenți.","These are not independent measurements. Balance validation and individual advice for the affected hydraulic group require independent sensors."),"status-warm"));
    }
    const rows=Object.entries(entry.balance_advice||{});''')
    ])
