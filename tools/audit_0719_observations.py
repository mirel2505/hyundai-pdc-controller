"""0.7.19: distinguish reported operation transitions from evidence interruptions."""
from pathlib import Path
from shutil import copy2


def apply(target):
    copy2(Path(__file__).with_name("observation_quality.py"), target/"observation_quality.py")
    edits={
        "defrost_monitor.py":[
            ("from .telemetry_reader import read_telemetry","from .telemetry_reader import read_telemetry\nfrom .observation_quality import binary_quality"),
            ("        self.binary_states = {}","        self.binary_states = {}\n        self.observation_quality = {}"),
            ("                self.signatures.pop(sid, None)","                self.signatures.pop(sid, None)\n                self.observation_quality.pop(sid,None)"),
            ("                        self.binary_states.pop(sid,None)","                        self.binary_states.pop(sid,None)\n                        self.observation_quality.pop(sid,None)"),
            ("                self.states[sid] = state","                self.states[sid] = state\n                self.observation_quality[sid] = binary_quality(self.observation_quality.get(sid),old,observed,continuity,binary,stamp,state)"),
            ("            row = self.journal.overview(sid)","            row = self.journal.overview(sid)\n            row['observation_quality']=dict(self.observation_quality.get(sid,{}))"),
        ],
        "mode_history.py":[
            ("    return {'observed_at': now, 'previous_mode': previous['mode'] if previous else None,",
             """    reason = ('evidence_available' if previous is None else 'evidence_lost' if current is None
              else 'mapping_changed' if previous['signature'] != current['signature']
              else 'reported_state_changed')
    return {'observed_at': now, 'reason':reason, 'previous_mode': previous['mode'] if previous else None,"""),
        ],
        "hybrid_evidence.py":[
            ('        result[source["id"]] = classify_mode(binding, state.state if state else None,\n                                              stamp.timestamp() if stamp else None, now)',
             """        row = classify_mode(binding, state.state if state else None,
                            stamp.timestamp() if stamp else None, now)
        row["report_age_seconds"]=now-stamp.timestamp() if stamp else None
        row["report_basis"]="ha_last_reported" if state and getattr(state,"last_reported",None) else "ha_last_updated" if stamp else None
        result[source["id"]]=row"""),
        ],
        "panel.py":[
            ("""        modes = {}
        for source in topology["sources"]:
            binding = source.get("mode_binding")
            if not binding:
                continue
            state = hass.states.get(binding["entity_id"])
            reported = (getattr(state, "last_reported", None) or state.last_updated) if state else None
            modes[source["id"]] = classify_mode(
                binding, state.state if state else None,
                reported.timestamp() if reported else None, snapshot_at.timestamp())""",
             "        modes = read_modes(hass, topology, snapshot_at.timestamp())"),
        ],
        "frontend/panel.js":[
            ('        box.append(this.node("p",new Date(e.observed_at*1000).toLocaleString()+" · "+name(e.previous_mode)+" → "+name(e.mode)));',
             """        const reasons={evidence_available:this.t("Dovadă disponibilă","Evidence available"),evidence_lost:this.t("Dovadă pierdută","Evidence lost"),mapping_changed:this.t("Mapare schimbată","Mapping changed"),reported_state_changed:this.t("Stare HA schimbată","HA state changed")};
        box.append(this.node("p",new Date(e.observed_at*1000).toLocaleString()+" · "+name(e.previous_mode)+" → "+name(e.mode)+" · "+(reasons[e.reason]||this.t("Observație istorică HA","Historical HA observation"))));"""),
            ('        box.append(this.node("p",this.t("Regim raportat: ","Reported mode: ")+(modes[reported.mode]||this.t("Necunoscut","Unknown")),"muted"));',
             """        const status={reported:this.t("raportat","reported"),stale:this.t("expirat","stale"),unavailable:this.t("indisponibil","unavailable"),unmapped:this.t("stare nemapată","unmapped state"),not_configured:this.t("neconfigurat","not configured")};
        box.append(this.node("p",this.t("Regim raportat: ","Reported mode: ")+(modes[reported.mode]||this.t("Necunoscut","Unknown"))+" · "+(status[reported.status]||"—")+(Number.isFinite(reported.report_age_seconds)?" · "+reported.report_age_seconds.toFixed(0)+" s":""),"muted"));
        box.append(this.node("small",this.t("Regimul raportat nu certifică funcționarea continuă.","Reported mode does not certify continuous operation."),"muted"));"""),
            ('      if(h.pending_count>0)box.append(this.node("p",this.t("Evenimente în așteptarea salvării: ","Events awaiting storage: ")+h.pending_count,"status-warm"));\n      if(h.today){',
             """      if(h.pending_count>0)box.append(this.node("p",this.t("Evenimente în așteptarea salvării: ","Events awaiting storage: ")+h.pending_count,"status-warm"));
      const q=h.observation_quality;
      if(q?.status){
        const statuses={observed_ha_state:this.t("Stare HA observată","Observed HA state"),unavailable:this.t("Stare indisponibilă","Unavailable state"),interrupted:this.t("Observație întreruptă","Interrupted observation")};
        const cycle=q.active===true?(q.cycle_start_observed?this.t("Ciclu în observație","Cycle being observed"):this.t("Ciclu fără început observat","Cycle without observed start")):q.active===false?this.t("Degivrare inactivă în HA","Defrost inactive in HA"):this.t("Stare necunoscută","Unknown state");
        box.append(this.node("small",(statuses[q.status]||"—")+" · "+cycle+(Number.isFinite(q.report_age_seconds)?" · "+this.t("Raport HA: ","HA report: ")+q.report_age_seconds.toFixed(0)+" s":""),"muted"));
        box.append(this.node("small",this.t("Întreruperi de observație de la inițializarea monitorului/mapării: ","Observation interruptions since monitor/mapping initialization: ")+q.interruptions_since_monitor_start+" · "+this.t("Continuitate fizică neconfirmată","Physical continuity unconfirmed"),q.status==="observed_ha_state"?"muted":"status-warm"));
      }
      if(h.today){"""),
            ('configuration_changed:this.t("Configurație schimbată","Configuration changed"),missing_reference:', 'configuration_changed:this.t("Configurație schimbată","Configuration changed"),binary_observation_interrupted:this.t("Observație binară întreruptă","Binary observation interrupted"),missing_reference:'),
        ],
    }
    for filename,replacements in edits.items():
        path=target/filename
        text=path.read_text()
        for before,after in replacements:
            if text.count(before)!=1:
                raise RuntimeError(f"0.7.19 observation anchor mismatch: {filename}: {before[:80]}")
            text=text.replace(before,after,1)
        path.write_text(text)
