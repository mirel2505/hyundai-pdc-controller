"""Patch the pinned embedded engine's measurement workflow."""
from pathlib import Path
import shutil


def apply(target):
    root=Path(__file__).parent
    for name in ("hydraulic_workflow.py","hydraulic_runtime.py"):
        shutil.copy2(root/name,target/name)

    def edit(path, replacements):
        p=target/path
        s=p.read_text()
        for old,new in replacements:
            if s.count(old)!=1:
                raise RuntimeError("Unexpected hydraulic patch anchor: "+path+" "+old[:100])
            s=s.replace(old,new)
        p.write_text(s)

    edit("journal_store.py",[
        ("from .journal import make_snapshot", "from .journal import make_snapshot\nfrom .hydraulic_workflow import current_reference, complete, circuit_ids\nfrom .hydraulic_runtime import close_windows"),
        ("context=None, **kwargs):","context=None, hub_workflow=False, **kwargs):"),
        ("            snapshot[\"context\"] = deepcopy(context or {})",
         """            if hub_workflow:
                ids=circuit_ids(topology,manifold_id)
                ref=current_reference(topology,manifold_id,self.entries)
                if not complete(snapshot,ids):
                    raise ValueError("all_circuit_readings_required")
                if ref is None and snapshot["phase"]!="before":
                    raise ValueError("initial_reference_required")
                if ref is not None and snapshot["phase"]=="before":
                    raise ValueError("reference_exists")
                if snapshot["phase"]=="observation" and not (context or {}).get("source_flow",{}).get("unchanged_valves"):
                    raise ValueError("unchanged_valves_confirmation_required")
                if snapshot["phase"]=="adjustment" and previous_id!=(ref or {}).get("id"):
                    raise ValueError("reference_changed")
            snapshot["context"] = deepcopy(context or {})"""),
        ("            self.closed = True","            self.closed = True\n            close_windows(self)")
    ])
    edit("panel.py",[
        ("from .journal", "from .journal") # removed below; no ambiguous import replacement
    ] if False else [
        ("from .balance_advice import recommendations","from .balance_advice import recommendations\nfrom . import hydraulic_runtime"),
        ('"journal": journal.recent() if journal else [],','"journal": journal.recent() if journal else [],\n                         "hub_hydraulic": hydraulic_runtime.overview(hass,topology,journal) if journal else {},'),
        ('    vol.Optional("source_flow_entity_id"): str,','    vol.Optional("source_flow_entity_id"): str,\n    vol.Optional("hub_workflow",default=False): bool,\n    vol.Optional("measurement_token"): str,\n    vol.Optional("unchanged_valves",default=False): bool,'),
        ('        elif source_total is not None:\n            context["source_flow"] = {"method": "manual", "value_m3h": source_total}',
         '''            if msg["hub_workflow"]:
                window,signature=hydraulic_runtime.finish_window(hass,journal,topology,msg["manifold_id"],source_entity,msg.get("measurement_token"))
                source_total=window["median_m3h"]
                context["source_flow"].update(value_m3h=source_total,window=window,topology_signature=signature,
                                              unchanged_valves=msg["unchanged_valves"] and msg["phase"]=="observation")
        elif source_total is not None:
            context["source_flow"] = {"method": "manual", "value_m3h": source_total,
                                      "window":{"status":"manual_unverified"}, "unchanged_valves":msg["unchanged_valves"] and msg["phase"]=="observation"}
        elif msg["hub_workflow"]:
            context["source_flow"] = {"method":"unknown","window":{"status":"unavailable"}, "unchanged_valves":msg["unchanged_valves"] and msg["phase"]=="observation"}'''),
        ('            note=msg["note"], context=context,','            note=msg["note"], context=context, hub_workflow=msg["hub_workflow"],'),
        ('    connection.send_result(msg["id"], result)\n\n\n@websocket_api.websocket_command({\n    vol.Required("type"): f"{DOMAIN}/profile_create",',
         '''    if msg["hub_workflow"]:
        hydraulic_runtime.cancel_window(journal,msg["manifold_id"])
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/measurement_start",
    vol.Required("entry_id"): str,
    vol.Required("manifold_id"): str,
    vol.Required("entity_id"): str,
})
@websocket_api.require_admin
@callback
def ws_measurement_start(hass,connection,msg):
    entry=resolve_entry(hass,msg["entry_id"])
    journal=hass.data.get(DOMAIN,{}).get("journals",{}).get(msg["entry_id"])
    if entry is None or journal is None:
        connection.send_error(msg["id"],"not_found","No active journal")
        return
    try:
        result=hydraulic_runtime.start_window(hass,journal,entry.options.get("topology",empty_topology()),msg["manifold_id"],msg["entity_id"])
    except ValueError as exc:
        connection.send_error(msg["id"],"invalid_observation",str(exc))
        return
    connection.send_result(msg["id"],result)


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/profile_create",'''),
        ("        websocket_api.async_register_command(hass, ws_journal_append)","        websocket_api.async_register_command(hass, ws_journal_append)\n        websocket_api.async_register_command(hass, ws_measurement_start)")
    ])
    # Keep old observation semantics for legacy snapshots. Explicitly unchanged
    # hand-valve observations in the new workflow are calibration, not intervention.
    edit("flow_observations.py",[
        ('        if row.get("phase")!="observation" or not old:', '        if row.get("phase")!="observation" or not old or row.get("context",{}).get("source_flow",{}).get("unchanged_valves") is True:')
    ])
    edit("balance_advice.py",[
        ('from .curve_gate import gate, coupled_zones, floor_compatible','from .curve_gate import gate, coupled_zones, floor_compatible\nfrom .hydraulic_workflow import missing_references'),
        ('        gate_status, sign, group_rooms, _ = gate(topology, series, journal, zid, now, since)',
         '''        missing=missing_references(topology,group,journal)
        if missing:
            row.update(status="initial_flow_reference_required",curve_gate="initial_flow_reference_required",missing_manifolds=missing)
            continue
        gate_status, sign, group_rooms, _ = gate(topology, series, journal, zid, now, since)''')
    ])
    edit("curve_gate.py",[
        ('from .flow_observations import intervention_events','from .flow_observations import intervention_events\nfrom .hydraulic_workflow import missing_references'),
        ('    rooms, last = group_inputs(topology, zone_id, journal)',
         '''    if missing_references(topology,coupled_zones(topology,zone_id),journal):
        return "initial_flow_reference_required", None, None, None
    rooms, last = group_inputs(topology, zone_id, journal)'''),
        ('            if any(abs(v-common)>TOLERANCE+EPS for v in e):','            if max(e)-min(e)>.5+EPS or any(abs(v-common)>TOLERANCE+EPS for v in e):')
    ])
    # Do not make previously incomplete/manual references prove stability.
    edit("frontend/panel.js",[
        ('    const draft = this.journalDrafts.get(key)||{flows:{},phase:"observation",previous_id:"",total:"",source:"",note:"",open:false,message:""};',
         '''    const ids=new Set(circuits.map(c=>c.id)),validRef=r=>r&&ids.size&&Object.keys(r.flows_lmin||{}).length===ids.size&&[...ids].every(id=>Number.isFinite(r.flows_lmin[id]));
    const ref=entry.hub_hydraulic?.[manifold.id]?.reference||(!entry.hub_hydraulic?(entry.journal||[]).filter(r=>r.manifold_id===manifold.id&&validRef(r)).at(-1):null);
    const draft = this.journalDrafts.get(key)||{flows:{},phase:ref?"observation":"before",previous_id:"",total:"",source:"",note:"",open:!ref,message:"",editing:!ref};
    if(!ref){draft.phase="before";draft.editing=true;}'''),
        ('    box.append(this.node("summary",this.t("Înregistrează debitele manual","Record manual flow readings")));',
         '''    box.append(this.node("summary",ref?this.t("Debite și intervenții","Flows and adjustments"):this.t("Configurează debitele inițiale","Configure initial flows")));
    if(ref){
      box.open=draft.open;
      const measured=this.node("p",this.t("Referință salvată: ","Saved reference: ")+new Date(ref.timestamp).toLocaleString());
      box.append(measured);
      const model=entry.hub_hydraulic?.[manifold.id]?.model;
      const source=entry.hub_hydraulic?.[manifold.id]?.source_live_m3h;
      if(Number.isFinite(source))box.append(this.node("p",this.t("Debit sursă acum: ","Current source flow: ")+source.toFixed(3)+" m³/h"));
      if(model?.status==="observational_interpolation"){
        box.append(this.node("p",this.t("Estimare din măsurători la debite diferite, nu citire live.","Estimate from measurements at different flows, not a live reading."),"muted"));
        for(const c of circuits)if(Number.isFinite(model.estimated_lmin[c.id]))box.append(this.node("small",c.position+". "+c.name+" · "+model.estimated_lmin[c.id].toFixed(2)+" l/min"));
      }else box.append(this.node("small",this.t("Estimare individuală indisponibilă până la calibrare comparabilă.","Individual estimate unavailable until comparable calibration."),"muted"));
      const choose=(phase,label)=>{const b=this.node("button",label);b.type="button";b.onclick=()=>{draft.phase=phase;draft.editing=true;draft.open=true;draft.flows={};draft.adjusted={};draft.previous_id=phase==="adjustment"?ref.id:"";draft.measurement=null;this.render();};box.append(b);};
      if(!draft.editing){choose("adjustment",this.t("Modifică manual debitele / înregistrează reglajele","Edit flows manually / log adjustments"));choose("observation",this.t("Măsurare de calibrare fără reglaj","Calibration reading without adjustment"));}
    }'''),
        ('    const phase=this.node("select");','    const phase=this.node("select");'),
        ('    form.append(phaseLabel,previousLabel,adjustmentHint);','    form.append(adjustmentHint);\n    if(ref&&draft.editing){const cancel=this.node("button",this.t("Anulează","Cancel"));cancel.type="button";cancel.onclick=()=>{this.journalDrafts.delete(key);this.render();};form.append(cancel);}'),
        ('      item.append(numeric(caption,draft.flows[circuit.id],v=>{draft.flows[circuit.id]=v;updateTotal();}),flag);fields.append(item);',
         '''      if(ref)item.append(this.node("small",this.t("Ultima citire: ","Last reading: ")+(ref.flows_lmin[circuit.id]?.toFixed(2)??"—")+" l/min"));
      item.append(numeric(caption,draft.flows[circuit.id],v=>{draft.flows[circuit.id]=v;updateTotal();}),flag);fields.append(item);'''),
        ('    method.value=draft.sourceMethod||"manual";','    method.value=draft.sourceMethod||"sensor";'),
        ('    select.value=draft.sourceEntity||(linkedIds.size===1&&candidates.some(([id])=>linkedIds.has(id))?[...linkedIds][0]:"");',
         '''    select.value=draft.sourceEntity||ref?.context?.source_flow?.entity_id||(linkedIds.size===1&&candidates.some(([id])=>linkedIds.has(id))?[...linkedIds][0]:"");'''),
        ('    method.addEventListener("change",updateSource);select.addEventListener("change",updateSource);\n    updateSource();form.append(manual,sensorLabel);',
         '''    const start=this.node("button",this.t("Începe măsurarea debitmetrelor","Start flow measurement"));start.type="button";
    const measurementStatus=this.node("p","","muted");
    const showWindow=()=>{start.hidden=method.value!=="sensor";measurementStatus.textContent=draft.measurement?this.t("Fereastră pornită. Citește toate debitmetrele fără să le reglezi, apoi salvează după minimum 20 secunde.","Window started. Read all meters without adjusting them, then save after at least 20 seconds."):this.t("Pornește măsurarea înainte să citești debitmetrele.","Start the measurement before reading the flow meters.");};
    start.onclick=async()=>{if(!select.value)return;start.disabled=true;try{draft.measurement=await this._hass.callWS({type:"hyundai_controller_thermelyvo/measurement_start",entry_id:entry.entry_id,manifold_id:manifold.id,entity_id:select.value});draft.flows={};for(const input of fields.querySelectorAll("input[type=number]"))input.value="";updateTotal();showWindow();}catch(e){draft.measurement=null;measurementStatus.textContent=e.message||"—";}finally{start.disabled=false;}};
    method.addEventListener("change",()=>{draft.measurement=null;updateSource();showWindow();});select.addEventListener("change",()=>{draft.measurement=null;updateSource();showWindow();});
    updateSource();showWindow();form.append(manual,sensorLabel,start,measurementStatus);'''),
        ('    form.append(this.node("p",this.t("Lasă necompletate măsurătorile necunoscute. Introdu doar valori citite fizic. Nu se comandă debitmetrele.","Leave unknown readings blank. Enter physical observations only. Flow meters are not controlled."),"muted"));',
         '''    form.append(this.node("p",this.t("Completează toate citirile fizice. După reglaj, recitește și circuitele neatinse. Integrarea nu comandă debitmetrele.","Complete all physical readings. After adjustment, reread untouched loops too. The integration does not control flow meters."),"muted"));
    const unchanged=this.node("input");unchanged.type="checkbox";
    if(ref&&draft.phase==="observation"){unchanged.required=true;const label=this.node("label",this.t("Confirm că nu am modificat fizic niciun debitmetru și regimul hidraulic este comparabil.","I confirm no physical valve adjustment and comparable hydraulic conditions."));label.prepend(unchanged);form.append(label);}'''),
        ('    const save=this.node("button",this.t("Salvează observația","Save observation"));','    const save=this.node("button",ref?this.t("Salvează noile citiri","Save new readings"):this.t("Salvează referința inițială","Save initial reference"));'),
        ('      if(!Object.keys(readings).length|| (adjusting()&&!draft.previous_id)){','      if(Object.keys(readings).length!==circuits.length|| (adjusting()&&!draft.previous_id)){'),
        ('        message.textContent=this.t("Introdu cel puțin un debit și alege referința pentru reglajul ulterior.","Enter at least one reading and select a reference for an after observation.");return;',
         '        message.textContent=this.t("Introdu toate debitele circuitelor.","Enter every circuit flow reading.");return;'),
        ('phase:draft.phase,note:draft.note};','phase:draft.phase,note:draft.note,hub_workflow:true,unchanged_valves:unchanged.checked};'),
        ('        request.source_flow_entity_id=draft.sourceEntity;','        if(!draft.measurement){message.textContent=this.t("Începe întâi măsurarea.","Start the measurement first.");return;}\n        request.source_flow_entity_id=draft.sourceEntity;request.measurement_token=draft.measurement.token;'),
        ('      }else if(draft.source!=="")request.source_total_m3h=Number(draft.source);','      }else if(draft.source!=="")request.source_total_m3h=Number(draft.source);'),
        ('    box.append(form);\n    const recent=', '    if(draft.editing)box.append(form);\n    const recent='),
        ('      if(a.status!=="review_conditions"){',
         '''      if(a.status==="initial_flow_reference_required"){
        zone.append(this.node("p",this.t("Etapa 1 · Configurează debitele inițiale ale tuturor distribuitoarelor înainte de echilibrare.","Stage 1 · Configure all initial manifold flows before balancing.")));
        for(const mid of a.missing_manifolds||[]){
          const m=entry.topology.manifolds.find(x=>x.id===mid);
          if(!m)continue;
          this.setupButton(zone,this.t("Configurează: ","Configure: ")+m.name,()=>{
            if(this.busy||this.journalSaving||!this.confirmDiscard())return;
            this.dashboardPage="flows";this.render();
            this.shadowRoot.querySelector('[data-hub-manifold="'+mid+'"]')?.scrollIntoView({block:"start"});
          });
        }
        box.append(zone);continue;
      }
      const stage=a.curve_gate==="eligible"&&!a.supply_pending_adjustment?this.t("Etapa 3 · Corectarea temperaturii de tur","Stage 3 · Supply correction"):
        a.curve_gate==="near_targets"?this.t("Etapa 4 · Menținerea confortului","Stage 4 · Maintain comfort"):
        a.balance_hours===24?this.t("Echilibru validat · verifică intervenția precedentă","Balance validated · review previous adjustment"):
        this.t("Etapa 2 · Echilibrare termică / colectare date","Stage 2 · Thermal balancing / data collection");
      zone.append(this.node("strong",stage));
      if(a.balance_hours===24)zone.append(this.node("small",this.t("Echilibru relativ validat pe 24 h; abaterile față de ținta fiecărei camere sunt evaluate separat.","Relative balance validated over 24 h; deviations from each room target are evaluated separately."),"muted"));
      if(a.status!=="review_conditions"){'''),
        ('          line.append(text);zone.append(line);',
         '''          if(["increase","decrease"].includes(r.direction)){
            const mids=[...new Set(r.circuits.map(c=>c.manifold_id))];
            for(const mid of mids){
              const manifold=entry.topology.manifolds.find(m=>m.id===mid);
              if(!manifold)continue;
              const reference=entry.hub_hydraulic?.[mid]?.reference;
              const button=this.node("button",reference?this.t("Înregistrează reglajele efectuate","Log completed adjustments"):this.t("Configurează debitele inițiale","Configure initial flows"));button.type="button";
              button.onclick=()=>{
                if(this.journalSaving||this.busy||!this.confirmDiscard())return;
                const draftKey=entry.entry_id+":"+mid;
                this.journalDrafts.set(draftKey,{flows:{},adjusted:{},phase:reference?"adjustment":"before",previous_id:reference?.id||"",source:"",note:"",open:true,message:"",editing:true});
                this.dashboardPage="flows";this.render();
                this.shadowRoot.querySelector('[data-hub-manifold="'+mid+'"]')?.scrollIntoView({block:"start"});
              };
              text.append(button);
            }
          }
          line.append(text);zone.append(line);'''),
        ('    const box=this.node("details",undefined,"journal");\n    box.open=draft.open;', '    const box=this.node("details",undefined,"journal");\n    box.dataset.hubManifold=manifold.id;box.open=draft.open;'),
        ('    this.extendedPrediction(box,data.prediction,id=>[...(entry.topology.rooms||[]),...(entry.topology.sources||[])].find(x=>x.id===id)?.name);','    // Detailed joint/cooling models appear under Analysis > Expert.'),
        ('        main.append(this.intelligencePanel(entry),this.liveDiagnostics(entry),this.defrostHistory(entry),this.modeHistory(entry),this.alertSettings(entry));',
         '''        main.append(this.balanceHeader(entry),this.balancePanel(entry));
        this.predictiveComfort(main,entry.hub_energy?.prediction);
        if(this.viewMode==="expert")this.extendedPrediction(main,entry.hub_energy?.prediction,id=>[...(entry.topology.rooms||[]),...(entry.topology.sources||[])].find(x=>x.id===id)?.name);
        main.append(this.intelligencePanel(entry),this.liveDiagnostics(entry),this.defrostHistory(entry),this.modeHistory(entry),this.alertSettings(entry));''')
    ])
