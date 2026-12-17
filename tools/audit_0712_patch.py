"""Reproducible audit corrections on the pinned engine."""
from pathlib import Path
from shutil import copy2


def apply(target):
    copy2(Path(__file__).with_name("thermal_scope.py"),target/"thermal_scope.py")
    edits={
        "source_optimization.py":[
            ("            item[\"hybrid_scenario\"]={**grid,\"thermal_crossing_bands_c\":thermal,\"economic_crossings\":economics}", "            item[\"hybrid_scenario\"]={**grid,\"thermal_crossing_bands_c\":thermal,\"economic_crossings\":[] if thermal_only else economics}\n            if thermal_only:\n                item[\"hybrid_scenario\"][\"rows\"]=[{**r,\"hp_cost\":None,\"fuel_costs\":[]} for r in grid[\"rows\"]]"),
            ("        if last.get(\"curve_trial\"):", "        if not thermal_only and last.get(\"curve_trial\"):"),
            ("def summarize(reports):", "def summarize(reports,*,thermal_only=False):"),
            ("        tariff=s.get(\"tariff\")", "        tariff=None if thermal_only else s.get(\"tariff\")\n        if thermal_only:fuel_costs=[]"),
            ("                    trial=curve_trial(topology,s,v,hydraulics or {},start,r[\"outdoor_c\"])", "                    trial=None if thermal_only else curve_trial(topology,s,v,hydraulics or {},start,r[\"outdoor_c\"])"),
            ("def hourly_review(topology,observation,physics,diagnostics,context,start,hydraulics=None):", "def hourly_review(topology,observation,physics,diagnostics,context,start,hydraulics=None,*,thermal_only=False):"),
        ],
        "history_store.py":[
            ("from .telemetry_reader import read_telemetry", "from .telemetry_reader import read_telemetry\nfrom .thermal_scope import fingerprint as thermal_fingerprint, legacy_fingerprint"),
            ("return hashlib.sha256(json.dumps(topology, sort_keys=True, separators=(\",\", \":\")).encode()).hexdigest()", "return thermal_fingerprint(topology)"),
            ("            self.configuration_since = stored.get(\"configuration_since\")", "            self.configuration_since = stored.get(\"configuration_since\")\n            # Migrate only if the previous full hash proves the exact current configuration.\n            # Otherwise retain the archive and require a new verified window.\n            topology=self.entry.options.get(\"topology\",empty_topology())\n            if self.configuration_hash==legacy_fingerprint(topology):\n                old=self.configuration_hash\n                self.configuration_hash=self.fingerprint(topology)\n                for days in self.daily_archive.values():\n                    for row in days.values():\n                        if row.get(\"configuration_hash\")==old:row[\"configuration_hash\"]=self.configuration_hash"),
        ],
        "hydraulic_runtime.py":[
            ("from .telemetry_reader import read_telemetry", "from .telemetry_reader import read_telemetry\nfrom .thermal_scope import hydraulic_fingerprint, legacy_fingerprint"),
            ("return sha256(dumps(topology, sort_keys=True, separators=(\",\",\":\"), default=str).encode()).hexdigest()", "return hydraulic_fingerprint(topology)"),
            ("if info.get(\"topology_signature\")==topology_signature(topology) else", "if info.get(\"topology_signature\") in (topology_signature(topology),legacy_fingerprint(topology)) else"),
        ],
        "panel.py":[
            ("        rooms = read_rooms(hass, topology)\n        telemetry = read_telemetry(hass, topology)", "        rooms = read_rooms(hass, topology)\n        from .thermal_scope import room_reference_summary\n        comfort={mode:room_reference_summary(topology,rooms,mode) for mode in (\"heating\",\"cooling\")}\n        telemetry = read_telemetry(hass, topology)"),
            ("\"room_temperatures\": rooms, \"universal_emitters\":", "\"room_temperatures\": rooms, \"hub_comfort\": comfort, \"universal_emitters\":"),
        ],
        "frontend/panel.js":[
            ("const states={collecting:[\"Colectare / model nevalidat\",\"Collecting / model not validated\"],", "const states={hourly_forecast_unavailable:[\"Sursa meteo nu oferă prognoză orară\",\"Weather source has no hourly forecast\"],collecting:[\"Colectare / model nevalidat\",\"Collecting / model not validated\"],"),
            ("    const mean=weighted?t.rooms.reduce((a,r,i)=>a+r.area_m2*readings[i].temperature_c,0)/t.rooms.reduce((a,r)=>a+r.area_m2,0):known.length?known.reduce((a,v)=>a+v.temperature_c,0)/known.length:null;", "    const aggregate=entry.hub_comfort?.[mode];\n    const mean=aggregate?aggregate.temperature_c:weighted?t.rooms.reduce((a,r,i)=>a+r.area_m2*readings[i].temperature_c,0)/t.rooms.reduce((a,r)=>a+r.area_m2,0):known.length?known.reduce((a,v)=>a+v.temperature_c,0)/known.length:null;"),
            ("    stats.append(metric(\"sensor\",this.t(\"Interior\",\"Inside\"),mean==null?\"—\":mean.toFixed(1)+\"°\",known.length+\"/\"+t.rooms.length+\" \"+this.t(\"camere\",\"rooms\")+\" · \"+(weighted?this.t(\"ponderat m²\",\"area weighted\"):this.t(\"medie simplă\",\"equal rooms\"))),metric(\"target\",this.t(\"În toleranță\",\"On target\"),within+\"/\"+targets.length,this.t(\"Toleranțe individuale · acum\",\"Individual tolerances · now\")));", "    const basis=aggregate?.basis||(weighted?\"area_weighted\":\"equal_rooms\");\n    const referenceLabel=aggregate&&aggregate.configured_sources!==aggregate.configured_rooms?this.t(\"referințe termice\",\"thermal references\"):this.t(\"camere\",\"rooms\");\n    const count=aggregate?aggregate.valid_sources:known.length,total=aggregate?aggregate.configured_sources:t.rooms.length;\n    const weighting=basis===\"area_weighted\"?this.t(\"ponderat m²\",\"area weighted\"):this.t(\"medie simplă\",\"equal mean\");\n    stats.append(metric(\"sensor\",this.t(\"Interior\",\"Inside\"),mean==null?\"—\":mean.toFixed(1)+\"°\",count+\"/\"+total+\" \"+referenceLabel+\" · \"+weighting),metric(\"target\",this.t(\"În toleranță\",\"On target\"),(aggregate?.within_count??within)+\"/\"+(aggregate?.target_count??targets.length),this.t(\"Referințe cu ținte compatibile · acum\",\"References with compatible targets · now\")));\n    if(aggregate?.conflicting_room_ids?.length)box.append(this.node(\"p\",this.t(\"Unele referințe termice sunt incompatibile; verifică senzorii, calibrarea și țintele. Media exclude observațiile ambigue.\",\"Some thermal references are incompatible; review sensors, offsets and targets. Ambiguous observations are excluded.\"),\"status-warm\"));"),
            ("          right.append(this.node(\"strong\",value?.temperature_c==null?\"—\":value.temperature_c.toFixed(1)+\" °C\",\"status-\"+status),", "          const ages=(sample?.readings||[]).map(r=>r.age_seconds).filter(Number.isFinite);\n          if((sample?.readings||[]).some(r=>r.status!==\"reported\"))left.append(this.node(\"small\",this.t(\"Verifică senzorii\",\"Check sensors\"),\"status-warm\"));\n          else if(ages.length)left.append(this.node(\"small\",this.t(\"Vechime maximă citiri: \",\"Oldest reading: \")+Math.floor(Math.max(...ages)/60)+this.t(\" min\",\" min\"),\"muted\"));\n          right.append(this.node(\"strong\",value?.temperature_c==null?\"—\":value.temperature_c.toFixed(1)+\" °C\",\"status-\"+status),"),
            ("              reading.age_seconds==null?\"\":this.t(\" · raportat acum \",\" · reported \")+Math.floor(reading.age_seconds/60)+this.t(\" min\",\" min ago\");", "              reading.status===\"unavailable\"?this.t(\" · indisponibil\",\" · unavailable\"):\n              reading.status===\"invalid\"?this.t(\" · valoare sau unitate invalidă\",\" · invalid value or unit\"):\n              reading.age_seconds==null?\"\":this.t(\" · raportat acum \",\" · reported \")+Math.floor(reading.age_seconds/60)+this.t(\" min\",\" min ago\");"),
        ],
        "zone_analysis.py":[
            ("from .topology import temperature_conflicts", "from .topology import temperature_conflicts\nfrom .shared_thermal_groups import project, reference_rooms, unresolved_conflicts"),
            ("    conflicts = temperature_conflicts(topology)", "    _,projected,groups=project(topology,series)\n    if mode==\"cooling\":\n        by_id={r[\"id\"]:r for r in topology[\"rooms\"]}\n        groups={rep:ids for rep,ids in groups.items() if all(by_id[i].get(\"cooling_target_c\")==by_id[rep].get(\"cooling_target_c\") for i in ids)}\n    series=projected\n    conflicts=unresolved_conflicts(topology,groups)"),
            ("        shared = [rid for rid, membership in room_zones.items()", "        rooms=reference_rooms(rooms,groups)\n        shared = [rid for rid, membership in room_zones.items()"),
        ],
        "intelligence_monitor.py":[
            ("evaluate_supply,deepcopy(topology),updated[-720:],epoch,stamp)", "evaluate_supply,deepcopy(topology),updated[-720:],epoch,stamp,True)"),
            ("return {\"cooling\":cooling_optimizer.evaluate(topology,updated,epoch,stamp),\"joint\":joint_optimizer.evaluate(topology,updated,epoch,stamp)}", "return {\"cooling\":cooling_optimizer.evaluate(topology,updated,epoch,stamp,thermal_only=True),\"joint\":joint_optimizer.evaluate(topology,updated,epoch,stamp,thermal_only=True)}"),
            ("        if self.forecast_hour!=(hour,epoch):\n            self.forecast_hour=(hour,epoch)", "        weather_key=(hour,epoch,climate_context.forecast_identity(topology))\n        if self.forecast_hour!=weather_key:\n            self.forecast_hour=weather_key"),
            ("            self.hub_climate_cache=await climate_context.fetch(self.hass,topology)", "            self.hub_climate_cache=await climate_context.fetch(self.hass,topology)"),
            ("            self.pending={}\n        telemetry=read_telemetry(self.hass,topology)", "            self.pending={}\n        self.topology=deepcopy(topology)\n        telemetry=read_telemetry(self.hass,topology)"),
            ("for k in (\"value\",\"unit\",\"status\",\"timestamp\")} for s in telemetry", "for k in (\"entity_id\",\"value\",\"unit\",\"status\",\"timestamp\")} for s in telemetry"),
        ],
        "intelligence.py":[
            ("summarize_optimization(rows),", "summarize_optimization(rows,thermal_only=True),"),
            ("hourly_review(topology,observation,physics,diagnostics,context,start,hydraulics) if not configuration_changed", "hourly_review(topology,observation,physics,diagnostics,context,start,hydraulics,thermal_only=True) if not configuration_changed"),
            ("{\"cooling\":cooling_optimizer.hour(topology,samples,start),\"joint\":joint_optimizer.hour(topology,samples,start)}", "{\"cooling\":cooling_optimizer.hour(topology,samples,start,thermal_only=True),\"joint\":joint_optimizer.hour(topology,samples,start,thermal_only=True)}"),
            ("        readings=[x[\"telemetry\"].get(key,{}) for x in rows]", "        readings=[x[\"telemetry\"].get(key,{}) for x in rows]\n        # Never mix two informational meter identities after a non-thermal edit.\n        if b[\"role\"] in (\"electrical_power\",\"electrical_energy\"):\n            readings=[r if r.get(\"entity_id\")==b[\"entity_id\"] else {} for r in readings]"),
            ("\"role\":b[\"role\"],\"unit\":next((r[\"unit\"] for r in readings if r.get(\"unit\")),None),", "\"role\":b[\"role\"],\"entity_id\":b[\"entity_id\"],\"unit\":next((r[\"unit\"] for r in readings if r.get(\"unit\")),None),"),
            ("k=(r[\"epoch\"],t[\"group\"],t[\"owner_id\"],t[\"role\"],t[\"unit\"])", "k=(r[\"epoch\"],t[\"group\"],t[\"owner_id\"],t[\"role\"],t[\"unit\"],t.get(\"entity_id\"))"),
        ],
    }
    for path,pairs in edits.items():
        file=target/path
        text=file.read_text()
        for old,new in pairs:
            if text.count(old)!=1:raise RuntimeError("Unexpected audit anchor: "+path+" "+old[:100])
            text=text.replace(old,new)
        file.write_text(text)
