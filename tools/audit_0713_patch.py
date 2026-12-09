"""Reproducible post-deployment audit corrections."""

def apply(target):
    edits={
        "dashboard_config.py":[
            ("        if p[\"confirmed\"] and (not meter or source.get(\"power_boundary_confirmed\") is not True):", "        if p[\"confirmed\"] and not meter:"),
        ],
        "journal_store.py":[
            ("    def recent(self, limit=100):", "    async def async_migrate_hydraulic_identity(self, topology):\n        \"\"\"Persist only provably compatible legacy rows; never guess topology.\"\"\"\n        from .thermal_scope import legacy_fingerprint, hydraulic_fingerprint\n        async with self.lock:\n            old=legacy_fingerprint(topology)\n            new=hydraulic_fingerprint(topology)\n            rows=deepcopy(self.entries)\n            count=0\n            for row in rows:\n                info=row.get(\"context\",{}).get(\"source_flow\",{})\n                if info.get(\"topology_signature\")==old:\n                    info[\"legacy_topology_signature\"]=old\n                    info[\"topology_signature\"]=new\n                    count+=1\n            if count:\n                await self.store.async_save({\"entries\":rows,\"reviews\":self.reviews})\n                self.entries=rows\n            return count\n\n    def recent(self, limit=100):"),
        ],
        "__init__.py":[
            ("            await getattr(component, start)()", "            await getattr(component, start)()\n            if key==\"journals\":\n                try:\n                    await component.async_migrate_hydraulic_identity(entry.options.get(\"topology\",{}))\n                except Exception:\n                    _LOGGER.exception(\"Hydraulic reference identity migration failed; retained original journal\")"),
        ],
        "defrost_monitor.py":[
            ("thermal_confirmed = (source.get('power_boundary_confirmed') is True and signature[3] is not None", "thermal_confirmed = (signature[3] is not None"),
            ("                if self.signatures.get(sid) != signature:\n                    interrupt(sid, 'configuration_changed')\n                    self.states.pop(sid, None)\n                    self.binary_states.pop(sid, None)\n                    self.signatures[sid] = signature", "                previous_signature=self.signatures.get(sid)\n                if previous_signature!=signature:\n                    # Changes to electrical energy accounting invalidate only\n                    # the electrical delta, not the physical defrost/recovery.\n                    thermal_indices=(0,2,3,5)\n                    if previous_signature is None or any(previous_signature[i]!=signature[i] for i in thermal_indices):\n                        interrupt(sid, 'configuration_changed')\n                        self.states.pop(sid,None)\n                        self.binary_states.pop(sid,None)\n                    else:\n                        active=self.states.get(sid) or {}\n                        if active.get(\"start\"):active[\"start\"][\"energy_valid\"]=False\n                        if sid in self.recoveries:self.recoveries[sid][\"energy_valid\"]=False\n                    self.signatures[sid]=signature"),
            ("and sum(b['entity_id'] == signature[3] for b in bindings) == 1)", "and sum(b['entity_id'] == signature[3] for b in bindings if b['role'] not in ('electrical_power','electrical_energy')) == 1)"),
        ],
        "source_settings.py":[
            ("    if not power_boundary_confirmed:\n        source.pop('defrost_signed_power_entity', None)\n", ""),
        ],
        "frontend/panel.js":[
            ("flag.checked=Boolean(powerBinding&&source.defrost_signed_power_entity===powerBinding&&source.power_boundary_confirmed);flag.disabled=!powerBinding||source.power_boundary_confirmed!==true;", "flag.checked=Boolean(powerBinding&&source.defrost_signed_power_entity===powerBinding);flag.disabled=!powerBinding;"),
            ("Necesită senzor de putere termică și limite de măsurare confirmate. Nu confirma pentru senzori care afișează numai valori pozitive.", "Necesită un senzor termic cu semn și contur termic verificat. Nu confirma pentru senzori care afișează numai valori pozitive."),
            ("Requires thermal power sensor and confirmed measurement boundaries. Do not confirm for unsigned sensors.", "Requires signed thermal power and a verified thermal boundary. Do not confirm for unsigned sensors."),
        ],
        "intelligence_monitor.py":[
            ("            self.hub_forecast_cache=None\n            self.hub_supply_cache=None\n            self.hub_extended_cache=None", "            self.hub_forecast_cache=None\n            self.hub_supply_cache=None\n            self.hub_extended_cache=None\n            weather_identity=climate_context.forecast_identity(topology)"),
            ("self.hub_extended_cache={\"epoch\":epoch,\"hour\":hour,**result}", "self.hub_extended_cache={\"epoch\":epoch,\"hour\":hour,\"weather_identity\":weather_identity,**result}"),
            ("self.hub_supply_cache={\"epoch\":epoch,\"hour\":hour,\"sources\":result}", "self.hub_supply_cache={\"epoch\":epoch,\"hour\":hour,\"weather_identity\":weather_identity,\"sources\":result}"),
            ("forecasts=await self.hass.async_add_executor_job(analyze_forecast, [r for r in updated[-720:] if r.get(\"epoch\")==epoch],stamp)", "forecasts=await self.hass.async_add_executor_job(analyze_forecast, [r for r in updated[-720:] if r.get(\"epoch\")==epoch and (r.get(\"weather_forecast\") or {}).get(\"entity_id\")==weather_identity],stamp)"),
            ("self.hub_forecast_cache={\"epoch\":epoch,\"hour\":hour,\"forecasts\":forecasts}", "self.hub_forecast_cache={\"epoch\":epoch,\"hour\":hour,\"weather_identity\":weather_identity,\"forecasts\":forecasts}"),
            ("        if self.forecast_hour!=weather_key:\n            self.forecast_hour=weather_key", "        if self.forecast_hour!=weather_key:\n            if self.forecast_hour and self.forecast_hour[2]!=weather_key[2]:\n                self.hub_forecast_cache=None\n                self.hub_supply_cache=None\n                self.hub_extended_cache=None\n            self.forecast_hour=weather_key"),
        ],
        "intelligence.py":[
            ("    forecast=max(forecasts,key=lambda x:x[\"issued_at\"]) if forecasts and not configuration_changed else None", "    from ..climate_context import forecast_identity\n    forecasts=[f for f in forecasts if f.get(\"entity_id\")==forecast_identity(topology)]\n    forecast=max(forecasts,key=lambda x:x[\"issued_at\"]) if forecasts and not configuration_changed else None"),
        ],
    }
    for path,pairs in edits.items():
        file=target/path
        text=file.read_text()
        for old,new in pairs:
            if text.count(old)!=1:raise RuntimeError("Unexpected audit anchor: "+path+" "+old[:100])
            text=text.replace(old,new)
        file.write_text(text)
