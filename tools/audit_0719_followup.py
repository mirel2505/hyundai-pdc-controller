"""0.7.19: coherent snapshots and informational measurement identity."""
def apply(target):
    edits = {
        "telemetry_reader.py": [
            ("    return result\n", """    return result


def restrict_age(rows, max_age=900):
    \"\"\"Apply the strict age gate to a slower snapshot without re-reading HA.\"\"\"
    result = []
    for row in rows:
        item = dict(row)
        age = item.get("age_seconds")
        if age is not None and not 0 <= age <= max_age:
            item.update(value=None, status="stale")
        result.append(item)
    return result
"""),
        ],
        "intelligence_monitor.py": [
            ("from .telemetry_reader import read_telemetry", "from .telemetry_reader import read_telemetry, restrict_age"),
            ("""        telemetry=read_telemetry(self.hass,topology)
        slow_telemetry=read_telemetry(self.hass,topology,max_age=7200)
        modes=read_modes(self.hass,topology,dt_util.utcnow().timestamp())
        captured_at=dt_util.utcnow().timestamp()""",
             """        snapshot_at=dt_util.utcnow()
        captured_at=snapshot_at.timestamp()
        slow_telemetry=read_telemetry(self.hass,topology,max_age=7200,now=snapshot_at)
        telemetry=restrict_age(slow_telemetry)
        modes=read_modes(self.hass,topology,captured_at)"""),
            ('"metrics":live_diagnostics(topology,telemetry,rooms,stamp)["sources"]}', '"metrics":live_diagnostics(topology,telemetry,rooms,captured_at)["sources"]}'),
        ],
        "history_store.py": [
            ("            if monitor and journal:", "            if monitor and journal and self.configuration_hash == fingerprint and self.configuration_since is not None:"),
        ],
        "defrost_monitor.py": [
            ("""            stamp = dt_util.utcnow().timestamp()
            readings = read_telemetry(self.hass, topology) if enabled else []""",
             """            snapshot_at = dt_util.utcnow()
            stamp = snapshot_at.timestamp()
            readings = read_telemetry(self.hass, topology, now=snapshot_at) if enabled else []"""),
        ],
        "panel.py": [
            ("        telemetry = read_telemetry(hass, topology)\n        modes = {}",
             "        snapshot_at = dt_util.utcnow()\n        telemetry = read_telemetry(hass, topology, now=snapshot_at)\n        modes = {}"),
            ("reported.timestamp() if reported else None, dt_util.utcnow().timestamp())", "reported.timestamp() if reported else None, snapshot_at.timestamp())"),
            ("        live = live_diagnostics(topology, telemetry, rooms, dt_util.utcnow().timestamp())",
             "        live = live_diagnostics(topology, telemetry, rooms, snapshot_at.timestamp())\n        from .epoch_audit import public_summary"),
            ('                         "live_diagnostics": live,', '                         "live_diagnostics": live,\n                         "live_diagnostics_at": snapshot_at.timestamp(),\n                         "configuration_audit": public_summary(getattr(history,"configuration_audit",None)),'),
        ],
        "thermal_response.py": [
            ('            paired=[]\n            for stamp in slots:',
             '            paired=[]\n            expected={b["role"]:b["entity_id"] for b in bindings}\n            for stamp in slots:'),
            ('                q=value(row,sid,"thermal_power",at,"W");e=value(row,sid,"electrical_power",at,"W")',
             '                if any(sample(row,sid,role).get("entity_id")!=entity for role,entity in expected.items()):continue\n                q=value(row,sid,"thermal_power",at,"W");e=value(row,sid,"electrical_power",at,"W")'),
        ],
        "intelligence.py": [
            ("""        metrics[sid]={"name":s["name"],**{k:stats([x["metrics"].get(sid,{}).get(k) for x in rows])
            for k in ("delta_t_c","thermal_measured_w","thermal_calculated_w","electrical_w","signed_power_ratio")}}""",
             """        # Electrical metrics remain informational and cannot mix meter identities
        # inside an otherwise unchanged thermal epoch.
        expected={b["role"]:b["entity_id"] for b in topology.get("telemetry",[])
                  if b["group"]=="sources" and b["owner_id"]==sid}
        def matches(row, role):
            return role in expected and row.get("telemetry",{}).get("sources:"+sid+":"+role,{}).get("entity_id")==expected[role]
        def metric(row,k):
            if k in ("electrical_w","signed_power_ratio") and not matches(row,"electrical_power"):return None
            if k=="signed_power_ratio" and (s.get("power_boundary_confirmed") is not True or not matches(row,"thermal_power")):return None
            return row["metrics"].get(sid,{}).get(k)
        metrics[sid]={"name":s["name"],"electrical_entity_id":expected.get("electrical_power"),
                      **{k:stats([metric(x,k) for x in rows])
            for k in ("delta_t_c","thermal_measured_w","thermal_calculated_w","electrical_w","signed_power_ratio")}}"""),
        ],
        "frontend/panel.js": [
            ('    const live=entry.live_diagnostics||{};',
             """    const live=entry.live_diagnostics||{};
    if(Number.isFinite(entry.live_diagnostics_at))box.append(this.node("small",this.t("Snapshot HA: ","HA snapshot: ")+new Date(entry.live_diagnostics_at*1000).toLocaleString(),"muted"));
    const audit=entry.configuration_audit;
    if(audit?.status==="tracked"){
      const last=audit.last_transition;
      if(last){
        const reasons={initial_or_untracked_configuration:this.t("Prima configurație observată","First observed configuration"),previous_fields_unknown:this.t("Câmpurile vechi nu sunt cunoscute","Previous fields unknown"),thermal_configuration_changed:this.t("Configurația termică s-a schimbat","Thermal configuration changed"),epoch_timestamp_missing:this.t("Timestampul ferestrei lipsește","Missing epoch timestamp")};
        box.append(this.node("small",this.t("Ultima tranziție observată: ","Last observed transition: ")+(reasons[last.reason]||this.t("Necunoscut","Unknown"))+" · "+new Date(last.observed_at*1000).toLocaleString(),"muted"));
        if(this.viewMode==="expert"&&last.changed_fields?.length)box.append(this.node("small",this.t("Câmpuri normalizate modificate: ","Changed normalized fields: ")+last.changed_fields.join(", "),"muted"));
      }
    }"""),
            ('        if(this.viewMode==="expert"){\n          const roles={supply_temperature:',
             '        {\n          const roles={supply_temperature:'),
            ('          box.append(this.node("small",Object.entries(alignment.report_ages_seconds).map(([k,v])=>roles[k]+": "+(v==null?"—":v.toFixed(0)+" s")).join(" · "),"muted"));',
             """          const roleLabels={reported:this.t("raportat","reported"),stale:this.t("expirat","stale"),unavailable:this.t("indisponibil","unavailable"),invalid:this.t("invalid","invalid"),missing:this.t("entitate lipsă","missing entity"),unmapped:this.t("neasociat","unmapped")};
          box.append(this.node("small",Object.entries(alignment.report_ages_seconds).map(([k,v])=>roles[k]+": "+(roleLabels[alignment.role_status?.[k]]||"—")+(v==null?"":" · "+v.toFixed(0)+" s")).join(" · "),"muted"));
          box.append(this.node("small",this.t("Vechimea raportului HA nu confirmă o citire fizică Modbus nouă.","HA report age does not prove a new physical Modbus read."),"muted"));
          if(this.viewMode==="expert")box.append(this.node("small",Object.entries(alignment.report_basis||{}).map(([k,v])=>roles[k]+": "+(v==="ha_last_reported"?"last_reported":v==="ha_last_updated"?"last_updated":"—")).join(" · "),"muted"));"""),
        ],
    }
    for filename, replacements in edits.items():
        path = target / filename
        text = path.read_text()
        for before, after in replacements:
            if text.count(before) != 1:
                raise RuntimeError(f"0.7.19 snapshot anchor mismatch: {filename}: {before[:80]}")
            text = text.replace(before, after, 1)
        path.write_text(text)
