"""Materialize the pinned public GPL-3.0 ThermelYVO engine at build time.
No runtime downloads. Fail on unexpected upstream changes.
"""
from pathlib import Path
import argparse
import hashlib
import shutil
import subprocess

PIN = "d0c682d0bbc7e274f93ec8e4fccc7840553f349b"
ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "custom_components/hyundai_controller/thermelyvo_engine"


def replace(text, old, new, *, count=None):
    if old not in text or (count is not None and text.count(old) != count):
        raise RuntimeError("Unexpected upstream interface: " + old)
    return text.replace(old, new)


def build(upstream):
    upstream = Path(upstream).resolve()
    actual = subprocess.check_output(["git", "-C", str(upstream), "rev-parse", "HEAD"], text=True).strip()
    if actual != PIN:
        raise RuntimeError("Wrong upstream revision")
    source = upstream / "custom_components/irpat_efficiency"
    if TARGET.exists():
        shutil.rmtree(TARGET)
    shutil.copytree(source, TARGET, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    shutil.copy2(upstream / "LICENSE", TARGET / "LICENSE")
    shutil.copy2(ROOT / "tools/embedded_entry.py", TARGET / "embedded_entry.py")
    shutil.copy2(ROOT / "tools/unified_options.py", TARGET / "unified_options.py")
    shutil.copy2(ROOT / "tools/advanced_config.py", TARGET / "advanced_config.py")
    shutil.copy2(ROOT / "tools/universal_emitters.py", TARGET / "universal_emitters.py")
    shutil.copy2(ROOT / "tools/source_assignment.py", TARGET / "source_assignment.py")
    shutil.copy2(ROOT / "LICENSE", TARGET.parent / "LICENSE")
    shutil.copy2(ROOT / "NOTICE.md", TARGET.parent / "NOTICE.md")
    # Keep all pure calculations, history, stores and frontend. Isolate HA
    # runtime and WebSocket namespace; the original integration may coexist.
    path = TARGET / "const.py"
    path.write_text(replace(path.read_text(), 'DOMAIN = "irpat_efficiency"',
                            'DOMAIN = "hyundai_controller_thermelyvo"', count=1))
    path = TARGET / "panel.py"
    text = path.read_text()
    text = replace(text, "from .const import DOMAIN",
                   "from .const import DOMAIN\nfrom .embedded_entry import resolve_entry, runtime_entries, update_options", count=1)
    text = replace(text, "from .balance_advice import recommendations", "from .balance_advice import recommendations\nfrom .universal_emitters import overview as emitter_overview\nfrom ..shared_energy import snapshot as shared_energy_snapshot", count=1)
    text = replace(text, '"room_temperatures": rooms,\n                         "telemetry": telemetry,', '"room_temperatures": rooms, "universal_emitters": emitter_overview(hass, topology, history, rooms, journal.entries if journal else []),\n                         "hub_energy": shared_energy_snapshot(hass, entry, topology),\n                         "telemetry": telemetry,', count=1)
    text = replace(text, "    data[\"summary\"]=await hass.async_add_executor_job(intelligence_summary,rows,now)", "    initial_revision=revision(entry)\n    data[\"summary\"]=await hass.async_add_executor_job(intelligence_summary,rows,now)\n    # Cache only the latest analyzed forecast from this exact configuration.\n    if revision(entry)==initial_revision and not monitor.save_failed:\n        history=runtime.get(\"histories\",{}).get(entry.entry_id)\n        topology=entry.options.get(\"topology\",empty_topology())\n        if history and not history.save_failed and history.configuration_hash==history.fingerprint(topology):\n            monitor.hub_forecast_cache={\"epoch\":f\"{history.configuration_hash}:{history.configuration_since}\",\"hour\":int(now)//3600*3600,\n                                        \"forecasts\":data[\"summary\"].get(\"30d\",{}).get(\"weather_predictions\",[])}\n        else:monitor.hub_forecast_cache=None\n        from ..predictive_advice import snapshot as predictive_snapshot\n        data[\"hub_prediction\"]=predictive_snapshot(hass,entry,topology)", count=1)
    text = replace(text, "hass.config_entries.async_get_entry(", "resolve_entry(hass, ")
    text = replace(text, "hass.config_entries.async_entries(DOMAIN)", "runtime_entries(hass)", count=1)
    text = replace(text, "hass.config_entries.async_update_entry(", "update_options(hass, ")
    text = replace(text, '/irpat_efficiency_assets/', '/hyundai_controller/thermelyvo/')
    start = text.index('    if not runtime.get("panel_registered"):')
    stop = text.index("\n\n@callback\ndef async_remove", start)
    # Nested component only: no second sidebar registration/unregistration.
    text = text[:start] + "    # Termic Hub mounts the native custom element itself.\n" + text[stop:]
    start = text.index("@callback\ndef async_remove")
    text = text[:start] + '@callback\ndef async_remove(hass):\n    """No separate sidebar panel to remove."""\n    return None\n'
    text = replace(text, "            updated = apply_action(hass, entry.options.get(\"topology\", empty_topology()),\n                                   msg[\"action\"], msg[\"payload\"])", "            if resolve_entry(hass,msg[\"entry_id\"]) is not entry:\n                raise TopologyError(\"configuration_changed\")\n            p=msg[\"payload\"]\n            if msg[\"action\"]==\"remove\" and p.get(\"collection\")==\"sources\":\n                primary=entry.owner.data.get(\"prefix\")\n                if primary and any(s[\"id\"]==p.get(\"id\") and s.get(\"hub_source\",{}).get(\"prefix\")==primary for s in entry.options.get(\"topology\",{}).get(\"sources\",[])):\n                    raise TopologyError(\"legacy_primary\")\n            updated = apply_action(hass, entry.options.get(\"topology\", empty_topology()),\n                                   msg[\"action\"], msg[\"payload\"])", count=1)
    path.write_text(text)
    path = TARGET / "thermal_response.py"
    text = path.read_text()
    text = replace(text, "        zones={mids.get(c[\"manifold_id\"]) for c in topology.get(\"circuits\",[]) if c.get(\"room_id\")==rid}", "        zones={mids.get(c[\"manifold_id\"]) for c in topology.get(\"circuits\",[]) if c.get(\"room_id\")==rid}\n        terminal_zone=room.get(\"hub_terminal\",{}).get(\"zone_id\")\n        if terminal_zone in {z[\"id\"] for z in topology[\"zones\"]}:zones.add(terminal_zone)", count=1)
    path.write_text(text)
    path = TARGET / "intelligence_monitor.py"
    text = path.read_text()
    text = replace(text, "            self.reports=updated\n            self.save_failed=False\n            self.pending={}", "            self.reports=updated\n            self.save_failed=False\n            # Fit only once per completed hour, off the HA event loop.\n            self.hub_forecast_cache=None\n            self.hub_supply_cache=None\n            self.hub_extended_cache=None\n            if same and hour==end and stamp-end<SLOT and not history.save_failed:\n                try:\n                    from .. import cooling_optimizer,joint_optimizer\n                    def calculate_extended():\n                        return {\"cooling\":cooling_optimizer.evaluate(topology,updated,epoch,stamp),\"joint\":joint_optimizer.evaluate(topology,updated,epoch,stamp)}\n                    result=await self.hass.async_add_executor_job(calculate_extended)\n                    self.hub_extended_cache={\"epoch\":epoch,\"hour\":hour,**result}\n                except Exception:\n                    self.hub_extended_cache=None\n            if same and hour==end and stamp-end<SLOT and not history.save_failed:\n                try:\n                    from ..supply_optimizer import evaluate as evaluate_supply\n                    result=await self.hass.async_add_executor_job(evaluate_supply,deepcopy(topology),updated[-720:],epoch,stamp)\n                    self.hub_supply_cache={\"epoch\":epoch,\"hour\":hour,\"sources\":result}\n                except Exception:\n                    self.hub_supply_cache=None\n            if same and hour==end and stamp-end<SLOT and not history.save_failed:\n                try:\n                    from .forecast_model import analyze as analyze_forecast\n                    forecasts=await self.hass.async_add_executor_job(analyze_forecast, [r for r in updated[-720:] if r.get(\"epoch\")==epoch],stamp)\n                    self.hub_forecast_cache={\"epoch\":epoch,\"hour\":hour,\"forecasts\":forecasts}\n                except Exception:\n                    # Optional prediction failure never prevents observation storage.\n                    self.hub_forecast_cache=None\n            self.pending={}", count=1)
    path.write_text(text)
    path = TARGET / "intelligence.py"
    text = path.read_text()
    text = replace(text, "    return {\"start\":start,\"end\":end,\"epoch\":epoch,\"sample_count\":len(rows),\"expected\":12,", "    from .. import cooling_optimizer,joint_optimizer\n    extended={} if configuration_changed else {\"cooling\":cooling_optimizer.hour(topology,samples,start),\"joint\":joint_optimizer.hour(topology,samples,start)}\n    return {\"start\":start,\"end\":end,\"epoch\":epoch,\"sample_count\":len(rows),\"expected\":12,\"hub_extended\":extended,", count=1)
    path.write_text(text)
    path = TARGET / "intelligence_monitor.py"
    text = path.read_text()
    text = replace(text, "        self.pending[str(int(stamp)//SLOT*SLOT)]={", "        from ..cooling_optimizer import capture as capture_cooling\n        self.pending[str(int(stamp)//SLOT*SLOT)]={\n            \"hub_cooling_context\":capture_cooling(self.hass,topology,captured_at),", count=1)
    path.write_text(text)
    path = TARGET / "options_flow.py"
    text = path.read_text()
    text = replace(text, "from .const import DOMAIN, OPERATING_MODES, CIRCUIT_CONTROLS",
                   "from .const import DOMAIN, OPERATING_MODES, CIRCUIT_CONTROLS\nfrom .embedded_entry import update_options", count=1)
    text = replace(text, "self.config_entry", "self.thermal_entry")
    text = replace(text, "self.hass.config_entries.async_update_entry(", "update_options(self.hass, ")
    start = text.index("                    # Runtime monitors capture configuration at startup.")
    stop = text.index("                return True", start)
    # The embedded runtime reads current options; native edits must not reload AHS.
    text = text[:start] + "                    # Embedded monitors use the live entry facade.\n" + text[stop:]
    path.write_text(text)
    path = TARGET / "dashboard_config.py"
    text = path.read_text()
    text = replace(text, "from .topology import TopologyError, add_item, empty_topology",
                   "from .topology import TopologyError, add_item, empty_topology\nfrom . import advanced_config", count=1)
    text = replace(text, '"source_entities": source_entities(hass),',
                   '"source_entities": source_entities(hass), "advanced_entities": advanced_config.candidates(hass),', count=1)
    text = replace(text, '    data = deepcopy(topology)\n    if action == "advanced_context":',
                   '    if action in advanced_config.EXTRA_ACTIONS:\n        return advanced_config.apply(hass, topology, action, p)\n    data = deepcopy(topology)\n    if action == "advanced_context":', count=1)
    path.write_text(text)
    path = TARGET / "curve_gate.py"
    text = path.read_text()
    text = replace(text, 'def group_inputs(topology, zone_id, journal):', "def floor_compatible(topology, zone_id):\n    \"\"\"Only legacy/declared hydronic floor circuits can use the existing floor algorithm.\"\"\"\n    zones=coupled_zones(topology,zone_id)\n    mids={m[\"id\"]:m[\"zone_id\"] for m in topology[\"manifolds\"]}\n    room_ids={c.get(\"room_id\") for c in topology[\"circuits\"] if mids.get(c[\"manifold_id\"]) in zones}\n    return all(not r.get(\"hub_emitters\") or set(r[\"hub_emitters\"])=={\"floor_water\"}\n               for r in topology[\"rooms\"] if r[\"id\"] in room_ids or (valid(r.get(\"heating_target_c\")) and not any(c.get(\"room_id\")==r[\"id\"] for c in topology[\"circuits\"])))\n\n\ndef group_inputs(topology, zone_id, journal):", count=1)
    text = replace(text, '    zones = coupled_zones(topology, zone_id)\n    if not zones', '    zones = coupled_zones(topology, zone_id)\n    if not floor_compatible(topology,zone_id):\n        return None,None\n    if not zones', count=1)
    path.write_text(text)
    path = TARGET / "balance_advice.py"
    text = path.read_text()
    text = replace(text, 'from .curve_gate import gate, coupled_zones', 'from .curve_gate import gate, coupled_zones, floor_compatible', count=1)
    text = replace(text, '        if balancing_capability(zone["operating_mode"], zone["circuit_control"]) == "monitor_only":', '        if not floor_compatible(topology,zid) or balancing_capability(zone["operating_mode"], zone["circuit_control"]) == "monitor_only":', count=1)
    path.write_text(text)
    path = TARGET / "source_settings.py"
    text = path.read_text()
    text = replace(text, "    if not power_boundary_confirmed:\n", "    if tariff is not None:\n        source.pop(\"hub_tariff\", None)\n    if not power_boundary_confirmed:\n", count=1)
    path.write_text(text)
    path = TARGET / "room_physics.py"
    text = path.read_text()
    text = replace(text, '    zones=set(s["zone_ids"])\n    if any(z.get("circuit_control")', '    zones=set(s["zone_ids"])\n    from .curve_gate import floor_compatible\n    if any(not floor_compatible(topology,z) for z in zones):return None\n    if any(z.get("circuit_control")', count=1)
    path.write_text(text)
    path = TARGET / "dynamic_room.py"
    text = path.read_text()
    text = replace(text, 'def hourly(topology,observation,physics,context,distribution):', 'def hourly(topology,observation,physics,context,distribution):\n    # The existing slab model is not a universal emitter model.\n    excluded={r["id"] for r in topology.get("rooms",[]) if set(r.get("hub_emitters",[]))-{"floor_water"}}\n    physics={k:v for k,v in physics.items() if k not in excluded}', count=1)
    path.write_text(text)
    # Prefix native step translations; retain all original error/selector text.
    import json
    for parent_file in [TARGET.parent / "strings.json", *sorted((TARGET.parent / "translations").glob("*.json"))]:
        original_file = TARGET / parent_file.relative_to(TARGET.parent)
        if not original_file.exists():
            continue
        host = json.loads(parent_file.read_text())
        original = json.loads(original_file.read_text())
        ro = parent_file.name == "ro.json"
        opts = host.setdefault("options", {})
        original_opts = original["options"]
        steps = opts.setdefault("step", {})
        for key, value in original_opts["step"].items():
            value = dict(value)
            if "menu_options" in value:
                value["menu_options"] = {"thermelyvo_native_" + k: v for k, v in value["menu_options"].items()}
            steps["thermelyvo_native_" + key] = value
        steps["init"].setdefault("menu_options", {})["thermelyvo_native"] = "ThermelYVO · configurare avansată" if ro else "ThermelYVO · advanced configuration"
        for section in ("error", "abort"):
            for key, value in original_opts.get(section, {}).items():
                opts.setdefault(section, {}).setdefault(key, value)
        opts.setdefault("abort", {}).update({
            "thermelyvo_saved": "Configurare ThermelYVO salvată." if ro else "ThermelYVO configuration saved.",
            "thermelyvo_unavailable": "Motorul ThermelYVO intern nu este activ." if ro else "Embedded ThermelYVO is not active."})
        for key, value in original.get("selector", {}).items():
            host.setdefault("selector", {}).setdefault(key, value)
        host["title"] = "Termic Hub"
        parent_file.write_text(json.dumps(host, ensure_ascii=False, indent=2) + "\n")
    path = TARGET / "topology_remove.py"
    text = path.read_text()
    text = replace(text, "    if collection == 'zones' and any(identifier in s.get('zone_ids', []) for s in topology['sources']):", "    if collection == 'zones' and any(r.get('hub_terminal', {}).get('zone_id') == identifier for r in topology['rooms']):\n        raise TopologyError('object_in_use')\n    if collection == 'zones' and any(identifier in s.get('zone_ids', []) for s in topology['sources']):", count=1)
    text = replace(text, "    sources = [s['name'] for s in topology['sources']", "    if collection == 'zones':\n        blockers.extend(r['name'] for r in topology['rooms'] if r.get('hub_terminal', {}).get('zone_id') in chosen)\n    sources = [s['name'] for s in topology['sources']", count=1)
    text = replace(text, "    if collection == 'zones' and any(r.get('hub_terminal', {}).get('zone_id') == identifier for r in topology['rooms']):", "    linked={'sources':'source_id','zones':'zone_id','rooms':'room_id'}.get(collection)\n    if linked and any(d.get(linked)==identifier for d in topology.get('hub_devices',[])):\n        raise TopologyError('object_in_use')\n    if collection=='sources' and any(s.get('hub_source',{}).get('parent_id')==identifier for s in topology['sources']):\n        raise TopologyError('object_in_use')\n    if collection == 'zones' and any(r.get('hub_terminal', {}).get('zone_id') == identifier for r in topology['rooms']):", count=1)
    text = replace(text, "    if collection == 'rooms':\n        blockers.extend(r['name']", "    linked={'sources':'source_id','zones':'zone_id','rooms':'room_id'}.get(collection)\n    if linked: blockers.extend(d['name'] for d in topology.get('hub_devices',[]) if d.get(linked) in chosen)\n    if collection=='sources': blockers.extend(s['name'] for s in topology['sources'] if s.get('hub_source',{}).get('parent_id') in chosen)\n    if collection == 'rooms':\n        blockers.extend(r['name']", count=1)
    path.write_text(text)
    path = TARGET / "frontend/panel.js"
    text = path.read_text()
    text = replace(text, "  renderSetup(main) {", (ROOT / "tools/advanced_ui.js").read_text() + "\n  renderSetup(main) {", count=1)
    text = replace(text, "row.append(this.roomPhysicsForm(room,d.room_physics_preview?.[room.id]),this.advancedContextForm(t,room));",
                   "row.append(this.emitterConfiguration(room,t,d),this.roomPhysicsForm(room,d.room_physics_preview?.[room.id]),this.advancedContextForm(t,room),this.advancedTelemetry('rooms',room,t,d));", count=1)
    text = replace(text, 'main.append(this.weeklyReport(entry),this.energyHistory(entry),this.fuelEconomics(entry),this.manualEnergy(entry),this.hybridCost(entry));', 'main.append(this.sharedEnergyPanel(entry),this.weeklyReport(entry),this.energyHistory(entry),this.fuelEconomics(entry),this.manualEnergy(entry),this.hybridCost(entry));', count=1)
    text = replace(text, '      this.weatherPredictionDetails(body,s.weather_predictions);', '      this.weatherPredictionDetails(body,s.weather_predictions);\n      this.predictiveComfort(body,data.hub_prediction);', count=1)
    text = replace(text, 'if(showRooms)main.append(this.balanceHeader(entry),this.balancePanel(entry));', 'if(showRooms)main.append(this.balanceHeader(entry),this.balancePanel(entry),this.universalEmitterPanel(entry));', count=1)
    text = replace(text, "row.append(diagram);\n        for(const c of circuits){",
                   "row.append(diagram,this.advancedTelemetry('manifolds',m,t,d));\n        for(const c of circuits){", count=1)
    text = replace(text, '          this.setupRemove(row,"circuits",c.id,this.t("Circuit ","Loop ")+c.position);',
                   """          const details=this.node("details",undefined,"remove-confirm");
          details.append(this.node("summary",this.t("Date circuit","Loop details")));
          const cf=this.setupForm(details,this.t("Salvează datele circuitului","Save loop details"),()=>this.setupAction("advanced_circuit",{id:c.id,name:cn.value,position:Number(cp.value),length_m:cl.value===""?null:Number(cl.value)}));
          const cn=this.setupField(cf.form,this.t("Nume","Name"),"text",c.name);cn.required=true;
          const cp=this.setupField(cf.form,this.t("Poziție","Position"),"number",c.position);cp.required=true;cp.min=1;cp.step=1;
          const cl=this.setupField(cf.form,this.t("Lungime (m)","Length (m)"),"number",c.length_m??"");cl.min=0.01;
          if(Number.isFinite(c.hub_legacy_flow_lmin))details.append(this.node("p",this.t("Debit declarat AHS (nu măsurare actuală): ","Declared AHS flow (not current measurement): ")+c.hub_legacy_flow_lmin+" L/min","muted"));
          cf.finish();row.append(details);
          this.setupRemove(row,"circuits",c.id,this.t("Circuit ","Loop ")+c.position);""", count=1)
    text = replace(text, '        this.setupRemove(row,"sources",source.id,source.name);section.append(row);',
                   '        row.append(this.advancedEconomics(source,d));\n        this.setupRemove(row,"sources",source.id,source.name);section.append(row);', count=1)
    text = replace(text, 'zf.finish();section.append(row);', 'zf.finish();row.append(this.advancedHybrid(zone));section.append(row);', count=1)
    text = replace(text, 'const advanced=this.node("a",this.t("Setări avansate / Expert în Home Assistant","Advanced / Expert settings in Home Assistant"),"action");advanced.href="/config/integrations";box.append(advanced);',
                   'const advanced=this.node("p",this.t("Toate formularele native sunt disponibile și în Configure → Termic Hub → ThermelYVO · configurare avansată.","All native forms are also available in Configure → Termic Hub → ThermelYVO · advanced configuration."),"muted");box.append(advanced);', count=1)
    text = replace(text, 'this.node("h1","THERMELYVO")', 'this.node("h1","Termoreglare")', count=1)
    text = replace(text, '["simple","Simplu","Simple"]', '["simple","Utilizator","User"]', count=1)
    text = replace(text, "localStorage.setItem(\"thermelyvo.language\",this.panelLanguage);}catch(e){}this.render();", "localStorage.setItem(\"thermelyvo.language\",this.panelLanguage);}catch(e){}this.render();this.dispatchEvent(new CustomEvent(\"termic-hub-language\",{detail:{language:this.panelLanguage},bubbles:true,composed:true}));", count=1)
    text = replace(text, "    const demoButton=this.node(\"button\",this.t(\"Explorează demo\",\"Explore demo\"));demoButton.type=\"button\";demoButton.disabled=this.busy||this.setupBusy||this.journalSaving;demoButton.addEventListener(\"click\",()=>this.startDemo());controls.append(demoButton);", '    // Demo launch removed from Termic Hub production interface.', count=1)
    text = replace(text, "irpat_efficiency/", "hyundai_controller_thermelyvo/")
    text = replace(text, '"irpat-efficiency-panel"', '"termic-hub-thermelyvo-panel"')
    path.write_text(text)
    from comfort_limits_patch import apply as apply_comfort_limits
    apply_comfort_limits(TARGET)
    # Catalog configuration belongs to Heat sources. Thermal setup only selects
    # existing identities; no duplicate source creation or sensor mapping.
    path = TARGET / "frontend/panel.js"
    text = path.read_text()
    start = text.index("    if(this.setupStep===4){")
    end = text.index("    if(this.setupStep===5){", start)
    old = text[start:end]
    # Preserve the detailed native equipment editor for the equipment-only view.
    begin = old.index("      const types=")
    finish = old.index("      for(const zone of t.zones){",begin)
    details = old[begin:finish]
    details = details.replace("for(const source of t.sources){", "for(const source of t.sources.filter(s=>s.id===this.hubEquipmentSource)){",1)
    details = details.replace('        this.setupRemove(row,"sources",source.id,source.name);section.append(row);','        section.append(row);',1)
    # Fluid declarations are edited in the separate hydraulic configuration.
    details = replace(details,"fluid_type:fluid.value,density_kg_m3:num(density),cp_j_kgk:num(cp)","fluid_type:source.fluid_type||\"unknown\",density_kg_m3:source.density_kg_m3??null,cp_j_kgk:source.cp_j_kgk??null",count=1)
    first = details.index("        const fluid=this.setupField(pf.form")
    last = details.index("        const tariff=this.setupField(pf.form", first)
    details = details[:first] + details[last:]
    details = replace(details,"Introdu densitatea și căldura specifică împreună, din datele agentului termic. Confirmă limitele numai dacă măsurătorile sunt compatibile.","Agentul termic se configurează separat în Surse de căldură. Confirmă limitele numai dacă măsurătorile sunt compatibile.",count=1)
    details = replace(details,"Enter density and specific heat together from the fluid data. Confirm boundaries only for compatible measurements.","Configure the heat transfer fluid separately in Heat sources. Confirm boundaries only for compatible measurements.",count=1)

    text = text[:start] + "    if(this.setupStep===4)this.renderSourceSelection(section,t);\n" + text[end:]
    text = replace(text, "  renderSetup(main) {", (ROOT / "tools/source_selection_ui.js").read_text() + "\n  renderEquipmentDetails(section,t,d) {\n    const num=field=>field.value===\"\"?null:Number(field.value);\n"+details+"  }\n  renderSetup(main) {",count=1)
    text = replace(text, "    main.append(box);\n    const head=this.node", """    main.append(box);
    if(this.hubEquipmentSource){
      if(this.setupError)box.append(this.node("p",this.setupError,"status-warm"));
      if(this.setupMessage)box.append(this.node("p",this.setupMessage,"status-within"));
      this.renderEquipmentDetails(box,t,d);return;
    }
    const head=this.node""", count=1)
    path.write_text(text)
    path = TARGET / "fuel_economics.py"
    path.write_text(replace(path.read_text(),'STRATEGIES = ("unknown", "alternate", "parallel", "cascade", "manual")','STRATEGIES = ("unknown", "single", "alternate", "parallel", "cascade", "manual")',count=1))

    from hydraulic_patch import apply as apply_hydraulic_workflow
    apply_hydraulic_workflow(TARGET)
    from climate_energy_patch import apply as apply_climate_energy
    apply_climate_energy(TARGET)
    from shared_sensor_patch import apply as apply_shared_sensors
    apply_shared_sensors(TARGET)
    from shared_balance_patch import apply as apply_shared_balance
    apply_shared_balance(TARGET)
    from separate_hydraulics_patch import apply as apply_separate_hydraulics
    apply_separate_hydraulics(TARGET)
    from ui_0711_patch import apply as apply_ui_0711
    apply_ui_0711(TARGET)
    from audit_0712_patch import apply as apply_audit_0712
    apply_audit_0712(TARGET)
    from audit_0713_patch import apply as apply_audit_0713
    apply_audit_0713(TARGET)
    from audit_0714_patch import apply as apply_audit_0714
    apply_audit_0714(TARGET)
    from audit_0715_patch import apply as apply_audit_0715
    apply_audit_0715(TARGET)
    from audit_0716_patch import apply as apply_audit_0716
    apply_audit_0716(TARGET)
    from audit_0717_patch import apply as apply_audit_0717
    apply_audit_0717(TARGET)
    from audit_0718_patch import apply as apply_audit_0718
    apply_audit_0718(TARGET)
    from audit_0719_patch import apply as apply_audit_0719
    apply_audit_0719(TARGET)
    from audit_0719_followup import apply as apply_audit_0719_followup
    apply_audit_0719_followup(TARGET)
    from audit_0719_observations import apply as apply_audit_0719_observations
    apply_audit_0719_observations(TARGET)
    from audit_0720_patch import apply as apply_audit_0720
    apply_audit_0720(TARGET)
    from loop_advice_0721_patch import apply as apply_loop_advice_0721
    apply_loop_advice_0721(TARGET)
    from primary_review_0723_patch import apply as apply_primary_review_0723
    apply_primary_review_0723(TARGET)
    from shared_direction_0724_patch import apply as apply_shared_direction_0724
    apply_shared_direction_0724(TARGET)
    from reassessment_0725_patch import apply as apply_reassessment_0725
    apply_reassessment_0725(TARGET)
    from adjustment_session_0726_patch import apply as apply_adjustment_session_0726
    apply_adjustment_session_0726(TARGET)
    from adjustment_ui_0726_patch import apply as apply_adjustment_ui_0726
    apply_adjustment_ui_0726(TARGET)
    from directional_quality_0727_patch import apply as apply_directional_quality_0727
    apply_directional_quality_0727(TARGET)
    from valve_limits_0728_patch import apply as apply_valve_limits_0728
    apply_valve_limits_0728(TARGET)
    from balance_reference_0728_patch import apply as apply_balance_reference_0728
    apply_balance_reference_0728(TARGET)
    from night_review_patch import apply as apply_night_review
    apply_night_review(TARGET)
    from night_activation_patch import apply as apply_night_activation
    apply_night_activation(TARGET)
    from night_report_patch import apply as apply_night_report
    apply_night_report(TARGET)
    from night_conditions_patch import apply as apply_night_conditions
    apply_night_conditions(TARGET)
    from night_cache_patch import apply as apply_night_cache
    apply_night_cache(TARGET)

    # Keep the upstream manifest for the embedded version displayed by panel.py;
    # HA does not register nested directories as independent integrations.
    (TARGET / "UPSTREAM.md").write_text(
        "# ThermelYVO embedded source\n\n"
        "Source: https://github.com/mirel2505/irpat-efficiency/tree/" + PIN +
        "\n\nGPL-3.0; original license included. Termic Hub adapts only the entry facade, "
        "runtime/API namespace, static path, custom-element identity, native options and advanced graphical configuration.\n")
    print("Bundled", len(list(TARGET.rglob("*.py"))), "Python files, pinned", PIN)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("upstream")
    build(parser.parse_args().upstream)
