// Initial dependency-free custom element; local assets only.
// User-defined labels are inserted through textContent, not HTML.
class IrpatEfficiencyPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({mode:"open"});
    this.entries = [];
    this.error = false;
    this.loaded = false;
    this.busy = false;
    this.displayMode = 'heating';
    this.viewMode = 'simple';
    this.dashboardPage = 'home';
    this.demo = null;
    this.historyHours = '24';
    this.timer = null;
    this.journalDrafts = new Map();
    this.exportUrls = new Set();
    this.journalSaving = false;
    this.setup = null;
    this.setupBusy = false;
    this.setupStep = 0;
    this.setupMessage = '';
    this.setupError = '';
    this.reviewedWindows = new Set();
    this.balanceMessage = '';
    this.panelLanguage = "ro";
    try { if(localStorage.getItem("thermelyvo.language")==="en") this.panelLanguage="en"; } catch(e) {}
  }

  set hass(value) {
    this._hass = value;
    if (!this.loaded && !this.busy && this.isConnected && value) this.refresh();
    else if (value && this.isConnected) this.updateLiveFlowmeters();
  }

  connectedCallback() {
    this.render();
    if (this._hass && !this.busy) this.refresh();
    if (this.timer === null) this.timer = setInterval(() => { if (!document.hidden) this.refresh(true); }, 30000);
    // Live flow: floats follow the real Modbus total every second,
    // in normal operation and during adjustments alike. Only the
    // tagged live elements are touched, never the whole page/form.
    if (!this.liveTimer) this.liveTimer = setInterval(() => { if (!document.hidden) this.updateLiveFlowmeters(); }, 1000);
  }

  disconnectedCallback() {
    this.clearExportUrls();
    if (this.timer !== null) clearInterval(this.timer);
    this.timer = null;
    if (this.liveTimer) clearInterval(this.liveTimer);
    this.liveTimer = null;
  }

  hasUnsavedForm() {
    return Boolean(this.shadowRoot.querySelector("form[data-unsaved=true]"));
  }

  confirmDiscard() {
    return !this.hasUnsavedForm() || window.confirm(this.t("Ai modificări nesalvate. Continui fără salvare?","You have unsaved changes. Continue without saving?"));
  }

  async refresh(quiet = false) {
    if (this.demo || !this._hass || this.busy || this.journalSaving || this.setup || this.setupBusy || (quiet && (this.hasUnsavedForm() || this.shadowRoot.querySelector('details.journal[open], details.room-detail[open], .help-topic[open], .help-search:focus') || this.shadowRoot.activeElement?.closest?.('.balance-form')))) return;
    this.busy = true;
    if (!quiet) this.render();
    try {
      this.entries = await this._hass.callWS({type:"hyundai_controller_thermelyvo/overview"});
      this.error = false;
    } catch (err) {
      this.entries = [];
      this.error = true;
    } finally {
      this.loaded = true;
      this.busy = false;
      if (this.isConnected && (!quiet || !this.hasUnsavedForm())) this.render();
    }
  }

  t(ro, en) { return this.panelLanguage === "en" ? en : ro; }

  reportActionError(error,action){
    this.dispatchEvent(new CustomEvent("termic-hub-action-error",{detail:{error,action},bubbles:true,composed:true}));
  }

  node(tag, text, cls) {
    const e = document.createElement(tag);
    if (text !== undefined) e.textContent = String(text);
    if (cls) e.className = cls;
    return e;
  }

  recordedFlow(entry, manifold, circuit) {
    // Use the latest observation of this manifold, not a mixture of readings
    // from different dates. Missing is unknown; zero is a measured value.
    const records=(entry.journal||[]).filter(r=>r.manifold_id===manifold.id &&
      Number.isFinite(Date.parse(r.timestamp)));
    const latest=records.reduce((a,b)=>!a||Date.parse(b.timestamp)>=Date.parse(a.timestamp)?b:a,null);
    const value=latest?.flows_lmin?.[circuit.id];
    return {value:Number.isFinite(value)&&value>=0?value:null,timestamp:latest?.timestamp||null};
  }

  parseFlowValue(value) {
    if(value===null||value===undefined||String(value).trim()==="")return null;
    const parsed=Number(String(value).trim().replace(",","."));
    return Number.isFinite(parsed)?parsed:null;
  }

  stateAgeSeconds(state) {
    const stamp=Date.parse(state?.last_reported||state?.last_updated||"");
    return Number.isFinite(stamp)?(Date.now()-stamp)/1000:null;
  }

  liveTotalFromStates(entry, manifold) {
    // The overview response is refreshed every 30 s and cached 15 s;
    // the live total must not wait for it. HA pushes state changes to
    // the panel, so compute the same cumulative total the backend
    // computes (direct manifold meter, else every source serving the
    // zone: heat-pump pump + boiler in AHS) from the current states.
    // An unchanged Modbus value is still current while the entity is
    // available and a moving sensor on the same source reported
    // within 15 minutes; a dead link yields no live total.
    const topology=entry.topology||{}, telemetry=topology.telemetry||[];
    const flowValue=(entityId)=>{
      const state=this._hass?.states?.[entityId];
      const value=this.journalFlowValue(state);
      if(value===null)return null;
      const age=this.stateAgeSeconds(state);
      if(age===null||age<0)return null;
      if(age<=90)return value;
      const owners=new Set(telemetry.filter(b=>b.entity_id===entityId&&b.role==="flow").map(b=>b.owner_id));
      const alive=telemetry.some(b=>owners.has(b.owner_id)&&b.entity_id!==entityId&&
        ["supply_temperature","return_temperature","compressor_frequency"].includes(b.role)&&
        this._hass?.states?.[b.entity_id]&&!["unknown","unavailable"].includes(this._hass.states[b.entity_id].state)&&
        (this.stateAgeSeconds(this._hass.states[b.entity_id])??Infinity)<=900);
      return alive?value:null;
    };
    const direct=telemetry.filter(b=>b.group==="manifolds"&&b.owner_id===manifold.id&&b.role==="flow"&&b.entity_id);
    if(direct.length){
      const value=flowValue(direct[0].entity_id);
      return value===null?null:{m3h:value,cumulative:true,field:"states.manifold_meter"};
    }
    const sourceIds=new Set((topology.sources||[]).filter(src=>(src.zone_ids||[]).includes(manifold.zone_id)).map(src=>src.id));
    const entities=[...new Set(telemetry.filter(b=>b.group==="sources"&&sourceIds.has(b.owner_id)&&b.role==="flow"&&b.entity_id).map(b=>b.entity_id))];
    if(!entities.length)return null;
    let total=0;
    for(const entityId of entities){
      const value=flowValue(entityId);
      if(value===null)return null;
      total+=value;
    }
    return {m3h:total,cumulative:true,field:"states.cumulative_sources"};
  }

  // Proportional live estimate for one loop: it keeps its manual share
  // of the live total, whatever the loop count (10, 20, ...). Total
  // 1.5 -> 1.0 m3/h scales every loop by the same 2/3 factor.
  liveEstimate(share, liveM3h) { return share*liveM3h*1000/60; }

  updateLiveFlowmeters() {
    if(!this.shadowRoot||!this.entries?.length)return;
    for(const el of this.shadowRoot.querySelectorAll("[data-live-manifold]")){
      const entry=this.entries.find(e=>e.entry_id===el.dataset.liveEntry);
      const manifold=entry?.topology?.manifolds?.find(m=>m.id===el.dataset.liveManifold);
      if(!entry||!manifold)continue;
      const live=this.liveTotalFromStates(entry,manifold)||this.liveManifoldTotal(entry,manifold);
      if(!live)continue;
      const liveLmin=live.m3h*1000/60;
      if(el.dataset.liveTotal!==undefined){
        const m3hEl=el.querySelector("[data-live-m3h]");
        if(m3hEl){
          m3hEl.textContent=live.m3h.toFixed(2);
          const lminEl=el.querySelector("[data-live-lmin]");
          if(lminEl)lminEl.textContent=liveLmin.toFixed(1)+" l/min";
          const caption=el.querySelector("[data-live-caption]");
          if(caption)caption.textContent=live.cumulative?this.t("cumulat pompă + centrală","heat-pump pump + boiler combined"):
            this.t("sursa de căldură","heat source");
        }else{
          el.textContent=(live.cumulative?this.t("Debit total live folosit (cumulat pompă + centrală): ","Live total flow used (heat-pump pump + boiler combined): "):
            this.t("Debit sursă live folosit pentru plutitoare: ","Live source flow used for the floats: "))+
            live.m3h.toFixed(2)+" m³/h ("+liveLmin.toFixed(1)+" l/min)";
        }
      }
      const share=Number(el.dataset.liveShare);
      if(Number.isFinite(share)){
        const estimated=this.liveEstimate(share,live.m3h);
        const float=el.querySelector(".meter-float");
        if(float)float.style.top="calc("+this.floatTopPercent(estimated).toFixed(1)+"% - 2px)";
        const label=el.querySelector("[data-live-estimated]");
        if(label)label.textContent="≈ "+estimated.toFixed(2)+this.t(" l/min acum (estimat)"," l/min now (estimated)");
      }
    }
    this.persistJournalDrafts();
  }

  liveManifoldTotal(entry, manifold) {
    // Prefer an explicitly cumulative live total (heat-pump pump + boiler in
    // AHS). source_live_m3h is the single recorded source sensor, so it is
    // used for the floats but never presented as a confirmed AHS total.
    const fromStates=this.liveTotalFromStates(entry,manifold);
    if(fromStates)return fromStates;
    const hydraulic=entry.hub_hydraulic?.[manifold.id]||{};
    const cumulative=[["hub_hydraulic.total_live_m3h",hydraulic.total_live_m3h],
      ["hub_hydraulic.manifold_total_live_m3h",hydraulic.manifold_total_live_m3h],
      ["hub_hydraulic.live_total_m3h",hydraulic.live_total_m3h],
      ["hub_hydraulic.source_total_live_m3h",hydraulic.source_total_live_m3h],
      ["hub_hydraulic.water_flow_m3h",hydraulic.water_flow_m3h],
      ["total_live_m3h",entry.total_live_m3h],["water_flow_m3h",entry.water_flow_m3h]];
    for(const [field,value] of cumulative)
      if(Number.isFinite(value)&&value>=0)return {m3h:value,cumulative:true,field};
    if(Number.isFinite(hydraulic.source_live_m3h)&&hydraulic.source_live_m3h>=0)
      return {m3h:hydraulic.source_live_m3h,cumulative:false,field:"hub_hydraulic.source_live_m3h"};
    return null;
  }

  adviceEvidence(a) {
    const rooms=[...Object.values(a?.rooms||{}),...Object.values(a?.night_previous?.rooms||{})];
    const nights=key=>{const values=[a?.[key],a?.night_review?.[key],
      ...rooms.map(r=>r?.night_evidence?.[key]??r?.evidence?.[key])].filter(Number.isFinite);
      return values.length?Math.max(...values):null;};
    const confidence=[a?.confidence,a?.confidence_score,a?.night_review?.confidence,
      a?.night_review?.confidence_score].find(v=>Number.isFinite(v)||(typeof v==="string"&&v.trim()!==""));
    return {comparableNights:nights("comparable_nights"),validNights:nights("valid_nights"),
      confidence:confidence??null};
  }

  confidenceLabel(value) {
    if(typeof value==="string")return value;
    if(!Number.isFinite(value))return null;
    return Math.round(value<=1?value*100:value)+"%";
  }

  appendAdviceEvidence(parent,a) {
    const evidence=this.adviceEvidence(a),confidence=this.confidenceLabel(evidence.confidence);
    if(confidence!==null)parent.append(this.node("small",
      this.t("Scor de încredere: ","Confidence score: ")+confidence,"muted"));
    if(evidence.comparableNights!==null)parent.append(this.node("small",
      this.t("Concluzie din ","Conclusion from ")+evidence.comparableNights+
      this.t(" nopți comparabile"," comparable nights")+
      (evidence.validNights!==null?" · "+evidence.validNights+this.t(" nopți valide"," valid nights"):""),"muted"));
    const journal=a?.before_after||a?.journal_before_after||a?.before_after_journal;
    const rows=Array.isArray(journal)?journal:(journal?[journal]:[]);
    for(const row of rows){
      if(!row||typeof row!=="object")continue;
      const parts=[];
      if(row.label||row.name)parts.push(row.label||row.name);
      const pair=(before,after,unit)=>{if(Number.isFinite(before)&&Number.isFinite(after))
        parts.push(before.toFixed(2)+" → "+after.toFixed(2)+" "+unit);};
      pair(row.flow_before_lmin??row.before_lmin,row.flow_after_lmin??row.after_lmin,"l/min");
      pair(row.error_before_c??row.before_error_c,row.error_after_c??row.after_error_c,"°C");
      if(row.outcome)parts.push(row.outcome);
      if(parts.length)parent.append(this.node("small",
        this.t("Jurnal înainte/după: ","Before/after journal: ")+parts.join(" · "),"muted"));
    }
    const effect=a?.adjustment_effect;
    if(effect?.flow&&Number.isFinite(effect.flow.before_lmin)&&Number.isFinite(effect.flow.normalized_after_lmin))
      parent.append(this.node("small",this.t("Jurnal înainte/după · debit: ","Before/after journal · flow: ")+
        effect.flow.before_lmin.toFixed(2)+" → "+effect.flow.normalized_after_lmin.toFixed(2)+" l/min"+
        (Number.isFinite(effect.before_error_c)&&Number.isFinite(effect.after_error_c)?
          " · "+this.t("abatere ","error ")+effect.before_error_c.toFixed(2)+" → "+effect.after_error_c.toFixed(2)+" °C":""),"muted"));
  }

  nightBlockerText(a) {
    // Exact cause, never a generic "insufficient coverage": when the
    // temperatures are collected but the operating-mode evidence is
    // missing, the panel says precisely that.
    const n=a?.night_review||{};
    const counts=n.nights_by_reason||{};
    if(n.reason==="operating_evidence_missing"||(!n.reason&&counts.operating_evidence_missing))
      return this.t("Temperaturile sunt colectate, dar lipsește dovada regimului pompei (Heating/compresor) și debitul stocat pentru nopți, deci nopțile nu pot fi validate încă. Acum: verifică senzorul de regim și debitul pompei (comunicația Modbus); colectarea continuă fără expirare și nopțile deja colectate se validează retroactiv din debit, dacă debitul există.",
        "Temperatures are collected, but the heat-pump operating-mode evidence (Heating/compressor) and the stored flow for the nights are missing, so the nights cannot be validated yet. Now: check the operating-mode and flow sensors (Modbus communication); collection continues without expiry and already-collected nights are validated retroactively from flow when flow exists.");
    if(n.reason==="temperature_coverage")
      return this.t("Lipsesc citiri de temperatură comune (camere/exterior) pe nopți. Acum: verifică senzorii de cameră și cel exterior; colectarea continuă fără expirare.",
        "Common temperature readings (rooms/outdoor) are missing on the nights. Now: check the room and outdoor sensors; collection continues without expiry.");
    if(n.reason==="conflicting_operation")
      return this.t("Nopțile colectate au alt regim sau altă sursă activă (de exemplu centrala), deci nu sunt comparabile pentru echilibrare. Acum: lasă încălzirea normală; monitorizarea continuă fără expirare.",
        "The collected nights had another operating mode or another active source (for example the boiler), so they are not comparable for balancing. Now: keep normal heating; monitoring continues without expiry.");
    return null;
  }

  appendAdviceStatus(parent,entry,a) {
    // Never leave the user with a bare "insufficient data": always state what
    // is missing, since when data is collected, when a decision is possible
    // and what can be done right now. Monitoring never expires.
    const evidence=this.adviceEvidence(a);
    const since=a.collection_started_at??a.night_cycle?.anchor_at??a.last_adjustment_at??a.window_start;
    const elapsed=a.elapsed_hours??a.night_cycle?.elapsed_hours;
    const earliest=a.earliest_review_at??a.night_cycle?.earliest_review_at;
    if(a.status==="review_conditions"){
      parent.append(this.node("p",this.t("Recomandări vizibile nonstop lângă debitmetrele de mai sus","Advice stays visible beside the flow meters above")+
        (evidence.comparableNights!==null?this.t(", din ",", from ")+evidence.comparableNights+this.t(" nopți comparabile"," comparable nights"):
          this.t(", din ultimele nopți complete disponibile",", from the latest complete nights available"))+"."));
    }else{
      const missing={
        adjustment_in_progress:this.t("Reglaje în desfășurare: lipsește salvarea tuturor citirilor noi. Acum: termină reglajele fizice, recitește toate debitmetrele și salvează; atunci pornește automat următorul ciclu de 48 h.","Adjustments in progress: the complete new readings are not saved yet. Now: finish the physical adjustments, reread every meter and save; the next 48 h cycle then starts automatically."),
        collecting:this.t("Se colectează date: mai e nevoie de nopți comparabile (minimum 48 h). Acum: nu modifica debitele după temperaturile instantanee; lasă încălzirea normală și verifică debitmetrele de mai sus.","Collecting data: more comparable nights are needed (at least 48 h). Now: do not adjust flows from instantaneous temperatures; keep normal heating and check the meters above."),
        settling:this.t("Stabilizare după ultimul reglaj: mai e nevoie de nopți comparabile după schimbare. Acum: nu regla din nou; monitorizarea continuă și recomandarea apare aici și lângă debitmetre.","Settling after the last adjustment: more comparable nights after the change are needed. Now: do not adjust again; monitoring continues and advice will appear here and beside the meters."),
        insufficient_data:this.t("Acoperire insuficientă: lipsesc nopți comparabile/valide sau citiri comune suficiente. Acum: verifică dacă senzorii de cameră și cel exterior raportează; nu regla pe baza zilei. Concluzia vine din nopți (18:00–08:00), imediat ce sunt destule.","Insufficient coverage: comparable/valid nights or enough common readings are missing. Now: check that room and outdoor sensors report; do not adjust from daytime data. The conclusion comes from nights (18:00–08:00) as soon as there are enough."),
        insufficient_block_data:this.t("Acoperire insuficientă într-un interval: lipsesc citiri comune într-o parte a nopții. Acum: verifică senzorii care nu raportează; colectarea continuă fără expirare.","Insufficient coverage in one interval: common readings are missing in part of the night. Now: check sensors that do not report; collection continues without expiry."),
        weather_not_comparable:this.t("Vreme necomparabilă sau sarcină termică mică: nopțile nu pot fi comparate corect încă. Acum: nu regla; monitorizarea continuă și reevaluarea e orară.","Non-comparable weather or low heating demand: nights cannot be compared fairly yet. Now: do not adjust; monitoring continues with hourly reassessment."),
        sensor_quality_review:this.t("Unele citiri trebuie verificate, dar asta nu blochează restul casei: o valoare constantă 24 h e normală la pardoseală (inerție termică). Acum: confirmă mai jos citirile care corespund temperaturii simțite; camerele cu date suficiente își păstrează recomandările.","Some readings need review, but that does not block the rest of the house: a flat 24 h value is normal with floor heating (thermal inertia). Now: confirm below the readings that match the felt temperature; rooms with enough data keep their advice."),
        initial_flow_reference_required:this.t("Lipsesc debitele inițiale. Acum: înregistrează debitele tuturor circuitelor în formularul de sub distribuitor (zecimale acceptate, ex. 1,2); apoi colectarea de 48 h pornește automat.","Initial flows are missing. Now: record every circuit flow in the form under the manifold (decimals accepted, e.g. 1,2); the 48 h collection then starts automatically."),
        collection_blocked:this.t("Colectare blocată de asociere/configurație. Acum: verifică asocierea camerelor și circuitelor în configurator; debitmetrele de mai sus rămân vizibile.","Collection blocked by mapping/configuration. Now: review room and loop mapping in setup; the meters above stay visible."),
        configure_rooms:this.t("Lipsește asocierea completă camere–circuite. Acum: completeaz-o în configurator, apoi înregistrează debitele inițiale.","Complete room–loop mapping is missing. Now: complete it in setup, then record the initial flows."),
        configure_outdoor:this.t("Lipsește senzorul exterior. Acum: alege-l în configurator; fără el nopțile nu pot fi comparate.","The outdoor sensor is missing. Now: choose it in setup; nights cannot be compared without it."),
        configure_operation:this.t("Regimul de încălzire nu e confirmat. Acum: confirmă-l în configurator; colectarea pornește după confirmare.","Heating operation is not confirmed. Now: confirm it in setup; collection starts after confirmation."),
        shared_reference_incompatible:this.t("Referințe de temperatură incompatibile. Acum: verifică țintele și calibrarea camerelor cu senzor comun.","Incompatible temperature references. Now: check targets and calibration of rooms sharing a sensor."),
        night_cycle_expired:this.t("Cele 48 h au trecut: monitorizarea continuă fără expirare, cu reevaluare orară. Acum: urmărește recomandările lângă debitmetre; dacă nu poți regla fizic azi, ele rămân vizibile și se actualizează.","The 48 h have passed: monitoring continues without expiry, reassessed hourly. Now: follow the advice beside the meters; if you cannot adjust physically today, it stays visible and keeps updating.")
      };
      const blocker=a.status==="insufficient_data"?this.nightBlockerText(a):null;
      parent.append(this.node("p",blocker||missing[a.status]||this.t("Încă nu există un verdict ferm (stare: ","No firm verdict yet (status: ")+a.status+this.t("). Monitorizarea continuă; verifică debitmetrele de mai sus și detaliile analizei mai jos.","). Monitoring continues; check the meters above and the analysis details below.")));
    }
    for(const change of (a.sensor_changes||[])){
      const when=Number.isFinite(change.observed_at)?new Date(change.observed_at*1000).toLocaleString():"";
      let text=this.t("Senzor schimbat","Sensor changed")+(change.room_name?" · "+change.room_name:"")+(when?" · "+when:"")+
        this.t(": ciclul și recomandările rămân, istoricul camerei continuă cu noul senzor; încrederea acestei camere e temporar redusă până la nopți noi cu noul senzor.",
               ": the cycle and recommendations stay, the room history continues with the new sensor; this room's confidence is temporarily reduced until new nights with the new sensor.");
      if(change.large_difference&&Number.isFinite(change.difference_c))
        text+=" "+this.t("Atenție: noul senzor citește în medie cu ","Warning: the new sensor reads on average ")+
          Math.abs(change.difference_c).toFixed(2)+" °C "+(change.difference_c>0?this.t("mai mult","more"):this.t("mai puțin","less"))+
          this.t(" decât senzorul vechi în aceeași perioadă; verifică amplasarea/calibrarea, recomandările nu au fost aruncate.",
                 " than the old sensor over the same period; check placement/calibration, the recommendations were not discarded.");
      parent.append(this.node("p",text));
    }
    if(Number.isFinite(since))parent.append(this.node("small",
      this.t("Colectează de la: ","Collecting since: ")+new Date(since*1000).toLocaleString()+
      (Number.isFinite(elapsed)?" · "+elapsed.toFixed(1)+this.t(" h scurse"," h elapsed"):""),"muted"));
    else if(Number.isFinite(elapsed))parent.append(this.node("small",
      this.t("Timp de colectare scurs: ","Collection elapsed: ")+elapsed.toFixed(1)+" h","muted"));
    if(Number.isFinite(earliest)){
      const past=earliest*1000<=Date.now();
      parent.append(this.node("small",past?
        this.t("Termenul minim de 48 h a trecut; reevaluare orară, fără ciclu nou obligatoriu.","The 48 h minimum has passed; hourly reassessment, no new cycle required."):
        this.t("Poate decide cel mai devreme: ","Earliest decision: ")+new Date(earliest*1000).toLocaleString(),"muted"));
    }
    if(a.collection_progress)parent.append(this.node("small",
      this.t("Observații comune: ","Common observations: ")+a.collection_progress.observed_slots+"/"+a.collection_progress.required_slots,"muted"));
  }

  card(title, value) {
    const e = this.node("div", undefined, "card metric");
    e.append(this.node("div", title, "muted"), this.node("strong", value));
    return e;
  }

  // Physical meters: 1-6 l/min on one side, 0.25-1.5 US GPM on the
  // other (1 GPM = 3.78541 l/min). Entry may use either scale per loop;
  // storage and totals stay l/min, GPM shown alongside.
  flowToLmin(value, unit) { return value===null?null:(unit==="gpm"?value*3.78541:value); }
  lminToGpm(value) { return value===null?null:value/3.78541; }
  // Real scale reads top to bottom: small flow at the top, large flow
  // at the bottom. Opening the valve increases flow and the float
  // SINKS. Position is % from the top of the 0-6 l/min tube.
  floatTopPercent(flowLmin) { return Math.min(100,Math.max(0,flowLmin/6*100)); }

  flowSummary(circuits, flows, units={}) {
    const values=circuits.map(c=>this.flowToLmin(this.parseFlowValue(flows[c.id]),units[c.id])).filter(v=>v!==null&&v>=0);
    const total=values.reduce((a,b)=>a+b,0);
    return {count:values.length,total,totalGpm:this.lminToGpm(total),complete:circuits.length>0&&values.length===circuits.length};
  }

  journalFlowValue(state) {
    const factors={"m³/h":1,"m3/h":1,"L/min":0.06,"l/min":0.06,"L/h":0.001,"l/h":0.001};
    const unit=state?.attributes?.unit_of_measurement,raw=state?.state;
    if(!Object.prototype.hasOwnProperty.call(factors,unit)||raw==null||String(raw).trim()==="")return null;
    const value=Number(raw)*factors[unit];
    return Number.isFinite(value)&&value>=0?value:null;
  }

  async adjustmentSessionAction(entry,manifold,action,button) {
    if(this.journalSaving||this.busy||!this._hass)return;
    const session=entry.adjustment_session;
    if(action==="cancel"&&!window.confirm(this.t("Confirmi că nu ai modificat fizic niciun debitmetru? Dacă ai reglat, finalizează citirile.","Confirm no physical valves changed? If adjusted, complete the readings.")))return;
    if(action==="continue"&&!window.confirm(this.t("Confirmi că distribuitorul nu a fost modificat? Monitorizarea continuă.","Confirm the manifold has not been adjusted? Monitoring continues.")))return;
    this.journalSaving=true;button.disabled=true;
    try{
      const response=await this._hass.callWS({type:"hyundai_controller_thermelyvo/adjustment_session",entry_id:entry.entry_id,manifold_id:manifold.id,action,confirmed:action!=="start",...(session?{token:session.token}:{})});
      entry.adjustment_session=response.session;entry.unchanged_at=response.unchanged_at;
      this.journalDrafts.delete(entry.entry_id+":"+manifold.id);
      if(action==="start"||action==="ready")this.dashboardPage="flows";
    }catch(error){this.reportActionError(error?.message||this.t("Sesiunea nu a fost salvată.","Session not saved."),"adjustment_session");return;}
    finally{this.journalSaving=false;button.disabled=false;}
    await this.refresh();
    this.render();
    if(action==="start"||action==="ready")this.shadowRoot.querySelector('[data-hub-manifold="'+manifold.id+'"]')?.scrollIntoView({block:"start"});
  }

  persistJournalDrafts() {
    try {
      for(const [key,draft] of this.journalDrafts){
        if(draft&&Object.keys(draft.flows||{}).length)
          sessionStorage.setItem("termic-hub.journal-draft:"+key,JSON.stringify(draft));
      }
    } catch(e) {}
  }

  restoreJournalDraft(key, active) {
    try {
      const raw=sessionStorage.getItem("termic-hub.journal-draft:"+key);
      if(!raw)return null;
      const draft=JSON.parse(raw);
      if(!draft||typeof draft!=="object")return null;
      if(active&&draft.sessionToken!==active.token)return null;
      if(!active&&draft.sessionToken)return null;
      return draft;
    } catch(e) { return null; }
  }

  forgetJournalDraft(key) {
    this.journalDrafts.delete(key);
    try { sessionStorage.removeItem("termic-hub.journal-draft:"+key); } catch(e) {}
  }

  circuitRecommendation(entry, manifold, circuit) {
    const session=entry.adjustment_session;
    const frozen=session?.manifold_id===manifold.id?session.advice?.rooms:null;
    const rooms=frozen||entry.balance_advice?.[manifold.zone_id]?.rooms||{};
    for(const row of Object.values(rooms)){
      const found=(row.circuits||[]).find(c=>c.id===circuit.id);
      if(found)return {direction:row.direction,
        candidate:row.review_candidate?.direction||null,
        confidence:row.confidence,directionLimit:found.direction_limit||null,
        frozen:!!frozen};
    }
    return null;
  }

  recommendationLabel(rec) {
    if(!rec)return null;
    const direction=["increase","decrease"].includes(rec.direction)?rec.direction:
      ["increase","decrease"].includes(rec.candidate)?rec.candidate:rec.direction;
    const labels={increase:this.t("Crește debitul","Increase flow"),
      decrease:this.t("Scade debitul","Decrease flow"),
      hold:this.t("Lasă așa","Leave as is"),
      observe:this.t("Neclar încă","Not clear yet")};
    let text=(rec.frozen?this.t("Recomandare la începerea reglajului: ","Recommendation when adjustment started: "):
      this.t("Recomandare: ","Recommendation: "))+(labels[direction]||direction||"—");
    if(rec.directionLimit==="fully_open")
      text+=this.t(" · deschis complet, nu mai poate crește"," · fully open, cannot increase further");
    const confidence=this.confidenceLabel(rec.confidence);
    if(confidence)text+=this.t(" · încredere "," · confidence ")+confidence;
    return text;
  }

  journalForm(entry, manifold, circuits) {
    const key = entry.entry_id+":"+manifold.id;
    const ids=new Set(circuits.map(c=>c.id)),validRef=r=>r&&ids.size&&Object.keys(r.flows_lmin||{}).length===ids.size&&[...ids].every(id=>Number.isFinite(r.flows_lmin[id]));
    const ref=entry.hub_hydraulic?.[manifold.id]?.reference||(!entry.hub_hydraulic?(entry.journal||[]).filter(r=>r.manifold_id===manifold.id&&validRef(r)).at(-1):null);
    const session=entry.adjustment_session;
    const active=session?.manifold_id===manifold.id?session:null;
    const savedOpen=circuits.filter(c=>entry.valve_positions?.[c.id]?.fully_open===true).map(c=>c.id);
    let draft=this.journalDrafts.get(key)||this.restoreJournalDraft(key,active);
    if(active&&draft?.sessionToken!==active.token)draft={sessionToken:active.token,flows:{},adjusted:{},phase:"adjustment",previous_id:active.reference_id,total:"",source:"",note:"",open:true,message:"",editing:active.stage==="reading"};
    if(!active&&draft?.sessionToken)draft=null;
    draft=draft||{flows:{},phase:ref?"observation":"before",previous_id:"",total:"",source:"",note:"",open:!ref,message:"",editing:!ref};
    if(active){draft.open=true;draft.editing=active.stage==="reading";}
    draft.fullyOpen=draft.fullyOpen||Object.fromEntries(savedOpen.map(id=>[id,true]));
    draft.units=draft.units||{};
    if(!ref&&!active){draft.phase="before";draft.editing=true;}
    this.journalDrafts.set(key,draft);
    const box=this.node("details",undefined,"journal");
    box.dataset.hubManifold=manifold.id;box.open=draft.open;
    box.append(this.node("summary",ref?this.t("Debite și intervenții","Flows and adjustments"):this.t("Configurează debitele inițiale","Configure initial flows")));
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
      const action=(code,label)=>{const b=this.node("button",label);b.type="button";b.onclick=()=>this.adjustmentSessionAction(entry,manifold,code,b);box.append(b);};
      if(active){
        box.append(this.node("strong",active.stage==="adjusting"?this.t("Reglaje fizice în desfășurare","Physical adjustments in progress"):this.t("Citiri finale · toate circuitele","Final readings · all loops")));
        box.append(this.node("p",active.stage==="adjusting"?this.t("Reglează întâi toate debitmetrele. Nu introduce citiri intermediare. După ce termini, așteaptă stabilizarea debitului PDC.","Adjust all valves first. Do not enter intermediate readings. Once finished, wait for the heat pump flow to settle."):this.t("Recitește toate debitmetrele, inclusiv cele neatinse. Dacă mai reglezi un circuit, reia măsurarea tuturor.","Reread all meters, including untouched ones. If any valve is adjusted again, restart the complete measurement."),"muted"));
        if(active.stage==="adjusting"){
          const directions={increase:this.t("Crește","Increase"),decrease:this.t("Redu","Reduce"),hold:this.t("Menține","Hold"),observe:this.t("Verifică","Review")};
          for(const [rid,r] of Object.entries(active.advice?.rooms||{})){
            for(const c of (r.circuits||[]).filter(c=>c.manifold_id===manifold.id))box.append(this.node("small","#"+c.position+" · "+(entry.topology.rooms.find(x=>x.id===rid)?.name||rid)+" · "+(c.direction_limit==="fully_open"?this.t("Deschis complet · nu deschide suplimentar","Fully open · do not open further"):(directions[r.review_candidate?.direction||r.direction]||"—")),"muted"));
          }
          action("ready",this.t("Am terminat reglajele fizice","Physical adjustments completed"));
        }
        action("cancel",this.t("Anulează — nu am modificat nimic","Cancel — nothing was adjusted"));
      }else if(!session&&!draft.editing){
        action("start",this.t("Începe reglajele","Start adjustments"));
        action("continue",this.t("Continuă monitorizarea","Continue monitoring"));
        if(entry.unchanged_at?.[manifold.id])box.append(this.node("small",this.t("Fără reglaje confirmat la: ","No adjustments confirmed at: ")+new Date(entry.unchanged_at[manifold.id]).toLocaleString(),"muted"));
        const positions=this.node("details");positions.append(this.node("summary",this.t("Poziții debitmetre · deschis complet","Valve positions · fully open")));
        positions.append(this.node("p",this.t("Marchează numai pozițiile fizice existente. Nu modifica debitmetrele aici; declarația nu resetează monitorizarea.","Declare existing physical positions only. Do not adjust valves here; this does not restart monitoring."),"muted"));
        const checks=circuits.map(c=>{const label=this.node("label","#"+c.position+" · "+c.name+" · "+this.t("Deschis complet","Fully open"));const check=this.node("input");check.type="checkbox";check.checked=savedOpen.includes(c.id);label.prepend(check);positions.append(label);return [c.id,check];});
        const savePositions=this.node("button",this.t("Salvează pozițiile","Save positions"));savePositions.type="button";
        savePositions.onclick=async()=>{if(this.journalSaving)return;this.journalSaving=true;savePositions.disabled=true;
          try{entry.valve_positions=await this._hass.callWS({type:"hyundai_controller_thermelyvo/valve_positions",entry_id:entry.entry_id,manifold_id:manifold.id,fully_open_ids:checks.filter(([,b])=>b.checked).map(([id])=>id),expected_ids:savedOpen,confirmed:true});this.forgetJournalDraft(key);}
          catch(e){this.reportActionError(e?.message||this.t("Poziții nesalvate","Positions not saved"),"valve_positions");return;}
          finally{this.journalSaving=false;savePositions.disabled=false;}
          await this.refresh();this.render();
        };positions.append(savePositions);box.append(positions);
        choose("observation",this.t("Măsurare de calibrare fără reglaj","Calibration reading without adjustment"));
      }else if(session&&!active)box.append(this.node("p",this.t("Finalizează mai întâi sesiunea celuilalt distribuitor.","Finish the other manifold session first."),"muted"));
    }
    box.addEventListener("toggle",()=>{if(box.isConnected) draft.open=box.open;});
    const records=(entry.journal||[]).filter(r=>r.manifold_id===manifold.id).reverse();
    const review=entry.balance_advice?.[manifold.zone_id];
    if(review?.last_adjustment_at!=null){
      const status=this.node("div",undefined,"journal-record");
      status.append(this.node("strong",this.t("Monitorizare după reglaj · zonă","Post-adjustment monitoring · zone")),
        this.node("small",this.t("Ultima referință/reglaj: ","Last baseline/adjustment: ")+new Date(review.last_adjustment_at*1000).toLocaleString()),
        this.node("small",review.elapsed_hours==null?this.t("Fereastra termică neconfirmată","Thermal window unconfirmed"):this.t("Timp de colectare: ","Collection elapsed: ")+review.elapsed_hours.toFixed(1)+" h"),
        this.node("small",review.earliest_review_at==null?this.t("Termen neconfirmat","Unconfirmed deadline"):review.remaining_hours>0?this.t("Reevaluare cel mai devreme: ","Earliest reassessment: ")+new Date(review.earliest_review_at*1000).toLocaleString():this.t("Intervalul minim a trecut; verifică disponibilitatea recomandărilor.","Minimum interval elapsed; check advice availability.")));
      box.append(status);
    }
    const previous=this.node("select");
    previous.append(new Option(this.t("Alege înregistrarea inițială","Choose initial observation"),""));
    const updatePrevious=()=>{
      previous.replaceChildren(new Option(this.t("Alege înregistrarea inițială","Choose initial observation"),""));
      for(const record of records.filter(r=>draft.phase==="adjustment"||r.phase==="before"))previous.append(new Option(new Date(record.timestamp).toLocaleString(),record.id));
      previous.value=draft.previous_id|| (draft.phase==="adjustment"?records[0]?.id||"":"");
      draft.previous_id=previous.value;
    };
    updatePrevious();
    previous.addEventListener("change",()=>{draft.previous_id=previous.value;});
    const phase=this.node("select");
    for(const [value,ro,en] of [["observation","Observație","Observation"],["before","Înainte de reglaj","Before adjustment"],["after","După reglaj","After adjustment"],["adjustment","Am modificat debitmetre","I adjusted flow meters"]]) phase.append(new Option(this.t(ro,en),value));
    phase.value=draft.phase;
    const previousLabel=this.node("label",this.t("Înregistrare inițială","Initial observation"));
    previousLabel.append(previous);
    const adjusting=()=>["after","adjustment"].includes(draft.phase);
    previousLabel.hidden=!adjusting();
    draft.adjusted=draft.adjusted||{};
    const adjustmentHint=this.node("p",this.t("Bifează numai debitmetrele pe care le-ai reglat fizic. Recitește toate circuitele, inclusiv cele neatinse; nu copia automat citirile vechi.","Tick only physically adjusted meters. Remeasure all loops, including untouched ones; do not copy old readings."),"muted");
    adjustmentHint.hidden=!adjusting();
    const adjustmentChecks=[];
    phase.addEventListener("change",()=>{draft.phase=phase.value;previousLabel.hidden=!adjusting();adjustmentHint.hidden=!adjusting();for(const l of adjustmentChecks)l.hidden=!adjusting();draft.previous_id="";updatePrevious();});
    const phaseLabel=this.node("label",this.t("Tip înregistrare","Observation type"));
    phaseLabel.append(phase);
    const form=this.node("form");
    form.append(adjustmentHint);
    if(ref&&draft.editing&&!active){const cancel=this.node("button",this.t("Anulează","Cancel"));cancel.type="button";cancel.onclick=()=>{this.forgetJournalDraft(key);this.render();};form.append(cancel);}
    const fields=this.node("div",undefined,"flow-fields");
    const numeric=(caption,value,update)=>{
      const label=this.node("label",caption);
      const input=this.node("input");input.type="text";input.inputMode="decimal";input.autocomplete="off";
      input.value=value??"";input.placeholder="—";input.title=this.t("Zecimale acceptate: 1,2 sau 1.2","Decimals accepted: 1,2 or 1.2");
      input.addEventListener("input",()=>update(input.value));
      label.append(input);return label;
    };
    const totalLabel=this.node("label",this.t("Debit total distribuitor (l/min · GPM)","Manifold total (l/min · GPM)"));
    const total=this.node("input");total.type="text";total.readOnly=true;total.placeholder="—";
    const coverage=this.node("small",undefined,"muted");
    totalLabel.append(total,coverage);
    let updateReady=()=>{}, starting=false;
    const updateTotal=()=>{
      const sum=this.flowSummary(circuits,draft.flows,draft.units);
      total.value=sum.count?sum.total.toFixed(2)+" l/min · "+sum.totalGpm.toFixed(2)+" GPM":"";
      coverage.textContent=sum.count+"/"+circuits.length+" · "+(sum.complete?this.t("Total calculat automat","Automatically calculated total"):this.t("Sumă parțială — nu este totalul distribuitorului","Partial sum — not manifold total"));
      updateReady();
    };
    for(const circuit of circuits){
      const room=entry.topology?.rooms?.find(r=>r.id===circuit.room_id);
      const caption=circuit.position+". "+(room?.name||circuit.name);
      const item=this.node("div");
      const flag=this.node("label",this.t("Reglat fizic","Physically adjusted"));
      const check=this.node("input");check.type="checkbox";check.checked=!!draft.adjusted[circuit.id];flag.prepend(check);
      check.addEventListener("change",()=>{draft.adjusted[circuit.id]=check.checked;updateReady();});
      flag.hidden=!adjusting();adjustmentChecks.push(flag);
      if(ref)item.append(this.node("small",this.t("Ultima citire: ","Last reading: ")+(ref.flows_lmin[circuit.id]?.toFixed(2)??"—")+" l/min"));
      const recommendation=this.recommendationLabel(this.circuitRecommendation(entry,manifold,circuit));
      if(recommendation&&(adjusting()||active))item.append(this.node("small",recommendation,"muted"));
      const unitSelect=this.node("select");unitSelect.setAttribute("aria-label",this.t("Unitatea citită pe debitmetru","Unit read on the meter"));
      unitSelect.append(new Option("l/min","l/min"),new Option("GPM","gpm"));
      unitSelect.value=draft.units[circuit.id]==="gpm"?"gpm":"l/min";
      const converted=this.node("small",undefined,"muted");
      const showConverted=()=>{const v=this.parseFlowValue(draft.flows[circuit.id]);
        converted.textContent=v===null?"":(unitSelect.value==="gpm"?"= "+this.flowToLmin(v,"gpm").toFixed(2)+" l/min":"= "+this.lminToGpm(v).toFixed(3)+" GPM");};
      unitSelect.addEventListener("change",()=>{draft.units[circuit.id]=unitSelect.value;showConverted();updateTotal();this.persistJournalDrafts();});
      const field=numeric(caption,draft.flows[circuit.id],v=>{draft.flows[circuit.id]=v;showConverted();updateTotal();});
      field.append(unitSelect,converted);showConverted();
      item.append(field);if(adjusting())item.append(flag);
      if(adjusting()||draft.phase==="before"){
        const limit=this.node("label",this.t("Deschis complet","Fully open"));const checked=this.node("input");checked.type="checkbox";checked.checked=!!draft.fullyOpen[circuit.id];limit.prepend(checked);
        checked.addEventListener("change",()=>{draft.fullyOpen[circuit.id]=checked.checked;updateReady();});item.append(limit);
      }
      fields.append(item);
    }
    updateTotal();
    const methodLabel=this.node("label",this.t("Debit sursă termică — metodă","Heat source flow — method"));
    const method=this.node("select");
    method.append(new Option(this.t("Introducere manuală","Manual entry"),"manual"),new Option(this.t("Senzor Home Assistant","Home Assistant sensor"),"sensor"));
    method.value=draft.sourceMethod||"sensor";methodLabel.append(method);form.append(methodLabel);
    const manual=numeric(this.t("Debit sursă termică (m³/h)","Heat source flow (m³/h)"),draft.source,v=>{draft.source=v;updateReady();});
    const sensorLabel=this.node("label",this.t("Entitate debit sursă","Source flow entity"));
    const select=this.node("select");select.append(new Option(this.t("Alege entitatea…","Choose entity…"),""));
    const linkedIds=new Set((entry.topology?.telemetry||[]).filter(b=>b.group==="sources"&&b.role==="flow"&&entry.topology.sources.some(s=>s.id===b.owner_id&&s.zone_ids?.includes(manifold.zone_id))).map(b=>b.entity_id));
    const units=["m³/h","m3/h","L/min","l/min","L/h","l/h"];
    const candidates=Object.entries(this._hass?.states||{}).filter(([id,s])=>id.startsWith("sensor.")&&(linkedIds.has(id)||units.includes(s.attributes?.unit_of_measurement)));
    for(const [id,s] of candidates.sort((a,b)=>Number(linkedIds.has(b[0]))-Number(linkedIds.has(a[0]))||a[0].localeCompare(b[0])))
      select.append(new Option((linkedIds.has(id)?"★ ":"")+(s.attributes?.friendly_name||id)+" ("+id+")",id));
    if(draft.sourceEntity&&!candidates.some(([id])=>id===draft.sourceEntity))select.append(new Option(draft.sourceEntity,draft.sourceEntity));
    const primary=entry.topology.zones.find(z=>z.id===manifold.zone_id)?.hub_primary_source_id;
    const primaryFlow=(entry.topology.telemetry||[]).find(b=>b.group==="sources"&&b.owner_id===primary&&b.role==="flow")?.entity_id;
    select.value=draft.sourceEntity||(primaryFlow&&candidates.some(([id])=>id===primaryFlow)?primaryFlow:"")||ref?.context?.source_flow?.entity_id||(linkedIds.size===1&&candidates.some(([id])=>linkedIds.has(id))?[...linkedIds][0]:"");
    const preview=this.node("small",undefined,"muted");
    sensorLabel.append(select,preview);
    const updateSource=()=>{
      draft.sourceMethod=method.value;draft.sourceEntity=select.value;
      manual.hidden=method.value!=="manual";sensorLabel.hidden=method.value!=="sensor";
      const value=this.journalFlowValue(this._hass?.states?.[select.value]);
      preview.textContent=(value==null?this.t("Citire indisponibilă","Reading unavailable"):value.toFixed(3)+" m³/h")+" · "+this.t("Debitul este monitorizat pe întreaga fereastră de măsurare.","Flow is monitored throughout the measurement window.");
    };
    const start=this.node("button",this.t("Începe măsurarea debitmetrelor","Start flow measurement"));start.type="button";
    const measurementStatus=this.node("p","","muted");measurementStatus.setAttribute("role","status");
    const elapsed=()=>draft.measurement&&Number.isFinite(draft.measurementReceivedAt)?Math.max(0,Math.floor((Date.now()-draft.measurementReceivedAt)/1000)):null;
    const windowOpen=()=>elapsed()!==null&&elapsed()<1200;
    const keepReadings=()=>{updateTotal();};
    const showWindow=()=>{
      const sensor=method.value==="sensor",age=elapsed(),open=windowOpen();
      start.hidden=measurementStatus.hidden=!sensor;
      start.disabled=starting||!select.value||this.journalSaving;
      start.textContent=draft.measurement?this.t("Repornește măsurarea","Restart measurement"):this.t("Începe măsurarea debitmetrelor","Start flow measurement");
      for(const input of fields.querySelectorAll("input[inputmode=decimal]"))input.disabled=starting||(sensor&&!open);
      if(sensor)measurementStatus.textContent=starting?this.t("Se pornește măsurarea…","Starting measurement…"):draft.windowError||(!draft.measurement?this.t("Pasul 1: pornește măsurarea. Pasul 2: citește și introdu toate debitele fără reglaje suplimentare.","Step 1: start measurement. Step 2: enter all flow readings without further adjustments."):!open?this.t("Fereastra a expirat. Repornește și recitește debitmetrele.","The window expired. Restart and reread the meters."):this.t("Măsurare: ","Measurement: ")+age+" s · "+(age<20?this.t("Așteaptă încă ","Wait another ")+(20-age)+" s":this.t("Poți salva după completarea tuturor citirilor; stabilitatea se verifică la salvare.","Save once all readings are complete; stability is checked on save.")));
      updateReady();
    };
    start.onclick=async()=>{
      if(starting||!select.value)return;
      if(this.flowSummary(circuits,draft.flows,draft.units).count&&!window.confirm(this.t("Repornești doar fereastra de măsurare a debitului sursă. Citirile introduse rămân; verifică să nu fi mai reglat între timp.","Only the source-flow measurement window restarts. Entered readings are kept; make sure no valve changed meanwhile.")))return;
      starting=true;draft.windowError="";method.disabled=select.disabled=true;showWindow();
      try{
        draft.measurement=await this._hass.callWS({type:"hyundai_controller_thermelyvo/measurement_start",entry_id:entry.entry_id,manifold_id:manifold.id,entity_id:select.value});
        draft.measurementReceivedAt=Date.now();keepReadings();this.persistJournalDrafts();
      }catch(e){draft.measurement=null;draft.windowError=e.message||"—";}
      finally{starting=false;method.disabled=select.disabled=false;showWindow();}
    };
    const sourceChanged=()=>{draft.measurement=null;draft.measurementReceivedAt=null;draft.windowError="";updateSource();showWindow();};
    method.addEventListener("change",sourceChanged);select.addEventListener("change",sourceChanged);
    updateSource();showWindow();form.append(manual,sensorLabel,start,measurementStatus,fields,totalLabel);
    const noteLabel=this.node("label",this.t("Observații","Notes"));
    const note=this.node("textarea");note.maxLength=2000;note.value=draft.note;
    note.addEventListener("input",()=>{draft.note=note.value;});noteLabel.append(note);form.append(noteLabel);
    form.append(this.node("p",this.t("Citește scala pe care o vezi: 1–6 l/min sau 0,25–1,5 GPM, alege unitatea la fiecare circuit și introdu valoarea cu zecimale estimate între gradații (1,2 sau 1.2). Conversia se face automat; totalul jos e în l/min și GPM.","Read whichever scale you see: 1–6 l/min or 0.25–1.5 GPM, pick the unit per loop and enter decimals estimated between graduations (1,2 or 1.2). Conversion is automatic; the total below is in l/min and GPM."),"muted"));
    form.append(this.node("p",this.t("Completează toate citirile fizice. După reglaj, recitește și circuitele neatinse. Integrarea nu comandă debitmetrele.","Complete all physical readings. After adjustment, reread untouched loops too. The integration does not control flow meters."),"muted"));
    const unchanged=this.node("input");unchanged.type="checkbox";
    if(ref&&draft.phase==="observation"){unchanged.required=true;unchanged.checked=!!draft.unchanged;unchanged.addEventListener("change",()=>{draft.unchanged=unchanged.checked;updateReady();});const label=this.node("label",this.t("Confirm că nu am modificat fizic niciun debitmetru și regimul hidraulic este comparabil.","I confirm no physical valve adjustment and comparable hydraulic conditions."));label.prepend(unchanged);form.append(label);}
    const save=this.node("button",active?this.t("Finalizează reglajele","Finish adjustments"):ref?this.t("Salvează noile citiri","Save new readings"):this.t("Salvează referința inițială","Save initial reference"));save.type="submit";save.disabled=this.journalSaving||!circuits.length;
    const message=this.node("p",draft.message,"muted");message.setAttribute("role","status");
    form.append(save,message);
    updateReady=()=>{const complete=this.flowSummary(circuits,draft.flows,draft.units).complete;const sensor=method.value==="sensor";const sourceValue=this.parseFlowValue(draft.source);const manualOK=active?(sourceValue!==null&&sourceValue>0):draft.source===""||(sourceValue!==null&&sourceValue>=0);const adjustedOK=!adjusting()||(!!draft.previous_id&&circuits.some(c=>draft.adjusted[c.id]));save.disabled=this.journalSaving||starting||!complete||!adjustedOK||(unchanged.required&&!unchanged.checked)||(sensor?(!windowOpen()||elapsed()<20):!manualOK);};
    updateReady();
    if(draft.editing){const tick=()=>{if(!form.isConnected)return;updateSource();showWindow();setTimeout(tick,1000);};setTimeout(tick,1000);}
    form.addEventListener("submit",async event=>{
      event.preventDefault();
      if(this.journalSaving||!this._hass||save.disabled) return;
      const entered=circuits.filter(c=>this.parseFlowValue(draft.flows[c.id])!==null);
      const readings=Object.fromEntries(entered.map(c=>[c.id,this.flowToLmin(this.parseFlowValue(draft.flows[c.id]),draft.units[c.id])]));
      const enteredReadings=Object.fromEntries(entered.map(c=>[c.id,{value:this.parseFlowValue(draft.flows[c.id]),unit:draft.units[c.id]==="gpm"?"gpm":"l/min"}]));
      if(Object.keys(readings).length!==circuits.length|| (adjusting()&&!draft.previous_id)){
        message.textContent=this.t("Introdu toate debitele circuitelor.","Enter every circuit flow reading.");return;
      }
      const request={type:"hyundai_controller_thermelyvo/journal_append",entry_id:entry.entry_id,manifold_id:manifold.id,readings,entered_readings:enteredReadings,phase:draft.phase,note:draft.note,hub_workflow:true,unchanged_valves:unchanged.checked};
      if(active)request.session_token=active.token;
      if(adjusting()||draft.phase==="before")request.fully_open_ids=circuits.filter(c=>draft.fullyOpen[c.id]).map(c=>c.id);
      if(adjusting()){
        request.previous_id=active?.reference_id||draft.previous_id;
        request.adjusted_circuit_ids=circuits.filter(c=>draft.adjusted[c.id]).map(c=>c.id);
        if(draft.phase==="adjustment"&&!request.adjusted_circuit_ids.length){message.textContent=this.t("Bifează debitmetrul reglat fizic.","Tick the physically adjusted meter.");this.reportActionError(message.textContent,"journal_append");return;}
        if(request.adjusted_circuit_ids.some(id=>!(id in readings))){message.textContent=this.t("Introdu debitul nou al fiecărui circuit reglat.","Enter the new reading for each adjusted loop.");this.reportActionError(message.textContent,"journal_append");return;}
        const unmarked=circuits.filter(c=>(savedOpen.includes(c.id)!==!!draft.fullyOpen[c.id])&&!draft.adjusted[c.id]);
        if(unmarked.length){
          const labels=unmarked.map(c=>"#"+c.position+" "+(entry.topology?.rooms?.find(r=>r.id===c.room_id)?.name||c.name)).join(", ");
          message.textContent=this.t("Ai schimbat „Deschis complet” la ","You changed \u201cFully open\u201d on ")+labels+
            this.t(", dar nu ai bifat „Reglat fizic” acolo. Bifează „Reglat fizic” la acele circuite sau revino cu „Deschis complet” cum era. Citirile introduse rămân.",", but did not tick \u201cPhysically adjusted\u201d there. Tick it for those loops or restore \u201cFully open\u201d as it was. Entered readings are kept.");
          this.persistJournalDrafts();
          this.reportActionError(message.textContent,"journal_append");return;
        }
      }
      // The server calculates the manifold total only from complete readings.
      if(draft.sourceMethod==="sensor"){
        if(!draft.sourceEntity){message.textContent=this.t("Alege senzorul de debit.","Choose a flow sensor.");this.reportActionError(message.textContent,"journal_append");return;}
        if(!draft.measurement){message.textContent=this.t("Începe întâi măsurarea.","Start the measurement first.");this.reportActionError(message.textContent,"journal_append");return;}
        request.source_flow_entity_id=draft.sourceEntity;request.measurement_token=draft.measurement.token;
      }else if(draft.source!=="")request.source_total_m3h=this.parseFlowValue(draft.source);
      this.journalSaving=true;save.disabled=true;
      try{
        await this._hass.callWS(request);
        if(active)entry.adjustment_session=null;
        this.forgetJournalDraft(key);
      }catch(error){
        const rawError=String(error?.message||"");
        draft.message=rawError.startsWith("mark_directly_adjusted_valves")?
          this.t("Ai schimbat „Deschis complet” la ","You changed \u201cFully open\u201d on ")+(rawError.split(":").slice(1).join(":")||"")+
            this.t(", dar nu ai bifat „Reglat fizic” acolo. Bifează-l la acele circuite sau revino cu „Deschis complet” cum era, apoi salvează din nou. Citirile rămân introduse.",", but did not tick \u201cPhysically adjusted\u201d there. Tick it for those loops or restore \u201cFully open\u201d as it was, then save again. Readings stay entered."):
          error?.code==="invalid_observation"&&rawError.includes("source_flow")?
          this.t("Debitul sursă nu poate fi dovedit acum (entitate indisponibilă sau comunicație oprită). Citirile rămân introduse: verifică senzorul sau alege introducerea manuală a debitului total, apoi salvează din nou.","The source flow cannot be proven right now (entity unavailable or communication down). Readings stay entered: check the sensor or choose manual entry of the total flow, then save again."):
          this.t("Salvarea nu a fost confirmată. Verifică jurnalul înainte de a reîncerca. Citirile rămân introduse.","Save not confirmed. Check journal before retrying. Readings stay entered.");
        this.persistJournalDrafts();
        message.textContent=draft.message;
        return;
      }finally{this.journalSaving=false;updateReady();}
      await this.refresh();
    });
    if(draft.editing)box.append(form);
    const recent=this.node("div",undefined,"journal-recent");
    recent.append(this.node("h4",this.t("Ultimele observații","Recent observations")));
    for(const record of records.slice(0,5)){
      const row=this.node("div",undefined,"journal-record");
      const phaseLabel={before:this.t("Înainte","Before"),after:this.t("După","After"),observation:this.t("Observație","Observation"),adjustment:this.t("Reglaj efectuat","Adjustment made")};
      row.append(this.node("strong",new Date(record.timestamp).toLocaleString()+" · "+(phaseLabel[record.phase]||record.phase)));
      const labels=new Map(circuits.map(c=>[c.id,c.name]));
      for(const [id,value] of Object.entries(record.flows_lmin||{})){const enteredRow=record.entered_readings?.[id];
        row.append(this.node("small",(labels.get(id)||this.t("Circuit arhivat","Archived circuit"))+": "+(value==null?"—":enteredRow&&enteredRow.unit==="gpm"?enteredRow.value.toFixed(2)+" GPM ("+value.toFixed(2)+" l/min)":value.toFixed(2)+" l/min")));}
      for(const [id,c] of Object.entries(record.flow_changes||{})){
        const diff=c.difference_lmin;
        const kind=c.direct_adjustment===true?this.t("Reglat fizic","Physically adjusted"):c.direct_adjustment===false?this.t("Nereglat direct","Not directly adjusted"):this.t("Reglaj necunoscut","Adjustment unknown");
        const rec=record.recommended_directions?.[id];
        const recText=rec?this.recommendationLabel({direction:rec.direction,candidate:rec.candidate_direction,confidence:rec.confidence,directionLimit:rec.direction_limit,frozen:true}):null;
        row.append(this.node("small",(labels.get(id)||id)+" · "+kind+" · "+c.before_lmin.toFixed(2)+" → "+c.after_lmin.toFixed(2)+" l/min ("+(diff>=0?"+":"")+diff.toFixed(2)+")"+(recText?" · "+recText:"")));
      }
      row.append(this.node("small",this.t("Total distribuitor: ","Manifold total: ")+(record.manifold_total_lmin==null?"—":record.manifold_total_lmin.toFixed(2)+" l/min · "+(record.manifold_total_gpm??this.lminToGpm(record.manifold_total_lmin)).toFixed(2)+" GPM")));
      row.append(this.node("small",this.t("Debit sursă: ","Source flow: ")+(record.source_total_m3h==null?"—":record.source_total_m3h.toFixed(2)+" m³/h")));
      const sourceInfo=record.context?.source_flow;
      if(sourceInfo?.method==="sensor")row.append(this.node("small",this.t("Senzor: ","Sensor: ")+sourceInfo.entity_id,"muted"));
      else if(sourceInfo?.method==="manual")row.append(this.node("small",this.t("Debit sursă introdus manual","Source flow entered manually"),"muted"));
      if(record.note)row.append(this.node("p",record.note));
      recent.append(row);
    }
    if(!records.length)recent.append(this.node("p",this.t("Nicio observație salvată.","No saved observations."),"muted"));
    box.append(recent);
    return box;
  }

  thermalDiagnostics(entry) {
    const box=this.node("section",undefined,"card");
    box.append(this.node("h2",this.t("Analiză termică pe zone · 24 h","Thermal diagnostics by zone · 24 h")));
    const zones=Object.values(entry.thermal_diagnostics?.[this.displayMode]||{});
    const labels={
      configuration_collecting:this.t("Colectare după configurare sau salvare nereușită","Collecting after configuration or save failure"),
      shared_rooms:this.t("Încăperi deservite de mai multe zone; analiză separată suspendată","Rooms served by multiple zones; separate analysis suspended"),
      duplicate_temperature_sensor:this.t("Senzor de temperatură reutilizat; analiza independentă este suspendată","Reused temperature sensor; independent analysis suspended"),
      monitor_only:this.t("Doar monitorizare","Monitoring only"),
      settling:this.t("În stabilizare după observația de reglaj","Settling after adjustment observation"),
      insufficient_data:this.t("Date insuficiente","Insufficient data"),
      observed:this.t("Observație statistică","Statistical observation")
    };
    const patterns={
      mixed:this.t("Abatere comună și diferențe locale","Common error and local differences"),
      distribution:this.t("Diferențe între încăperi","Differences between rooms"),
      common:this.t("Abatere generală","Common error"),
      near_targets:this.t("Medii apropiate de ținte","Means near targets")
    };
    const format=v=>v==null?"—":(v>0?"+":"")+v.toFixed(2)+" °C";
    const names=new Map((entry.topology.rooms||[]).map(r=>[r.id,r.name]));
    for(const zone of zones){
      box.append(this.node("h3",zone.name),this.node("p",labels[zone.status]||zone.status));
      const stable=zone.stability;
      if(stable){
        const progress=this.node("progress");
        progress.max=stable.required_days;progress.value=stable.consecutive_days;
        progress.setAttribute("aria-label",this.t("Zile consecutive în criterii","Consecutive days meeting criteria"));
        const stateLabels={
          stable_observed:this.t("Stabilitate termică observată","Observed thermal stability"),
          criteria_not_met:this.t("Criteriile zilnice nu sunt îndeplinite","Daily criteria not met"),
          collecting:this.t("Colectare pentru confirmare","Collecting for confirmation"),
          settling:this.t("Stabilizare","Settling"),
          monitor_only:this.t("Doar monitorizare","Monitoring only")
        };
        box.append(this.node("p",(stateLabels[stable.status]||stable.status)+" · "+stable.consecutive_days+"/"+stable.required_days+" "+this.t("zile","days")),progress);
        box.append(this.node("small",this.t("Intervale consecutive de 24 h: acoperire comună ≥90%, minimum 95% dintre eșantioanele comune în toleranța ±0,3°C pentru fiecare cameră. Nu confirmă regimul real sau echilibrarea hidraulică.","Consecutive 24 h windows: ≥90% common coverage, at least 95% of common samples within ±0.3°C for each room. Does not confirm actual operating mode or hydraulic balance."),"muted"));
      }
      if(zone.status==="observed"||zone.status==="insufficient_data")
        box.append(this.node("small",this.t("Acoperire comună: ","Common coverage: ")+Math.round(zone.coverage*100)+"%","muted"));
      if(zone.status==="observed"){
        box.append(this.node("p",patterns[zone.pattern]||zone.pattern),
          this.node("p",this.t("Abatere generală: ","Common error: ")+format(zone.common_error_c)));
        box.append(this.node("small",zone.weighting==="area"?this.t("Ponderare după suprafață","Area weighting"):this.t("Ponderare egală pe încăperi","Equal room weighting"),"muted"));
        for(const [id,r] of Object.entries(zone.rooms)){
          const row=this.node("div",undefined,"room");
          row.append(this.node("span",names.get(id)||id),
            this.node("span",this.t("Abatere ","Error ")+format(r.mean_error_c)+" · "+this.t("Rezidual ","Residual ")+format(r.residual_c)+" · "+Math.round(r.within_fraction*100)+"% "+this.t("în toleranță","within tolerance")));
          box.append(row);
        }
      }
    }
    if(!zones.length)box.append(this.node("p",this.t("Nicio zonă disponibilă.","No available zones.")));
    box.append(this.node("p",this.t("Rezultate descriptive pentru ținta selectată; regimul real, vremea și perturbările nu sunt încă validate. Nu reprezintă recomandări de reglaj sau confirmarea echilibrării.","Descriptive results for the selected target; actual operating mode, weather and disturbances are not yet validated. These are not adjustment recommendations or balance confirmation."),"muted"));
    return box;
  }

  referenceProfiles(entry) {
    const box=this.node("section",undefined,"card");
    box.append(this.node("h2",this.t("Profiluri hidraulice de referință","Hydraulic reference profiles")));
    const t=entry.topology;
    const names=new Map((t.circuits||[]).map(c=>[c.id,c.name]));
    const profiles=entry.profiles||[];
    for(const p of profiles){
      const detail=this.node("details",undefined,"journal");
      detail.append(this.node("summary",p.name+" · "+p.mode+" · "+new Date(p.created_at).toLocaleString()));
      for(const [id,v] of Object.entries(p.flows_lmin||{}))
        detail.append(this.node("div",(names.get(id)||id)+": "+v.toFixed(2)+" l/min"));
      detail.append(this.node("small",this.t("Valori istorice; nu reprezintă debite țintă obligatorii. Restaurarea se face doar manual.","Historical values, not mandatory flow targets. Restoration is manual only."),"muted"));
      const observations=(entry.journal||[]).filter(s=>p.references?.[s.manifold_id] && (t.manifolds||[]).some(m=>m.id===s.manifold_id));
      if(observations.length){
        const label=this.node("label",this.t("Compară cu observația","Compare with observation"));
        const select=this.node("select");
        for(const s of observations.slice().reverse()){
          const manifold=(t.manifolds||[]).find(m=>m.id===s.manifold_id);
          select.append(new Option(manifold.name+" · "+new Date(s.timestamp).toLocaleString(),s.id));
        }
        label.append(select);
        const button=this.node("button",this.t("Compară debitele","Compare flows"));button.type="button";
        const output=this.node("div");output.setAttribute("role","status");
        select.addEventListener("change",()=>output.replaceChildren());
        button.addEventListener("click",async()=>{
          if(!this._hass||this.busy||this.journalSaving)return;
          this.journalSaving=true;button.disabled=true;select.disabled=true;output.replaceChildren();
          try{
            const result=await this._hass.callWS({type:"hyundai_controller_thermelyvo/profile_review",entry_id:entry.entry_id,profile_id:p.id,snapshot_id:select.value});
            if(!detail.isConnected)return;
            const fmt=v=>Number.isFinite(v)?v.toFixed(2)+" l/min":"—";
            for(const row of result.rows){
              output.append(this.node("p",row.position+". "+row.name+" · "+this.t("Referință: ","Reference: ")+fmt(row.reference_lmin)+" · "+this.t("Observat: ","Observed: ")+fmt(row.observed_lmin)+" · Δ "+fmt(row.difference_lmin)));
            }
            output.append(this.node("small",this.t("Diferențe brute, fără confirmarea condițiilor comparabile. Nu sunt instrucțiuni de reglaj.","Raw differences without confirmation of comparable conditions. Not adjustment instructions."),"muted"));
          }catch(error){
            if(detail.isConnected)output.textContent=this.t("Comparație indisponibilă: verifică dacă circuitele și zona corespund profilului.","Comparison unavailable: check that circuits and zone match the profile.");
          }finally{this.journalSaving=false;button.disabled=false;select.disabled=false;}
        });
        detail.append(label,button,output);
      }
      box.append(detail);
    }
    const create=this.node("details",undefined,"journal");
    create.append(this.node("summary",this.t("Salvează profil din jurnal","Save a profile from journal")));
    const form=this.node("form");
    const name=this.node("input");name.required=true;name.maxLength=120;name.placeholder=this.t("Denumirea profilului","Profile name");
    const nameLabel=this.node("label",this.t("Denumire","Name"));nameLabel.append(name);
    const zone=this.node("select");zone.required=true;
    for(const z of t.zones||[])zone.append(new Option(z.name,z.id));
    const zoneLabel=this.node("label",this.t("Zonă","Zone"));zoneLabel.append(zone);
    const selectors=this.node("div");const fields=[];
    const rebuild=()=>{
      selectors.replaceChildren();fields.length=0;
      for(const m of (t.manifolds||[]).filter(x=>x.zone_id===zone.value)){
        const label=this.node("label",m.name);
        const select=this.node("select");select.required=true;
        select.append(new Option(this.t("Alege observația","Choose observation"),""));
        const ids=(t.circuits||[]).filter(c=>c.manifold_id===m.id).map(c=>c.id);
        for(const s of (entry.journal||[]).filter(s=>s.manifold_id===m.id).slice().reverse()){
          const flows=s.flows_lmin||{};
          if(ids.length&&Object.keys(flows).length===ids.length&&ids.every(id=>Number.isFinite(flows[id])&&flows[id]>=0))
            select.append(new Option(new Date(s.timestamp).toLocaleString(),s.id));
        }
        label.append(select);selectors.append(label);fields.push(select);
      }
    };
    zone.addEventListener("change",rebuild);rebuild();
    const mode=this.node("select");mode.append(new Option(this.t("Încălzire","Heating"),"heating"),new Option(this.t("Răcire","Cooling"),"cooling"));mode.value=this.displayMode;
    const modeLabel=this.node("label",this.t("Regim de referință","Reference mode"));modeLabel.append(mode);
    const submit=this.node("button",this.t("Salvează profilul","Save profile"));submit.type="submit";
    const msg=this.node("p","");msg.setAttribute("role","status");
    form.append(nameLabel,zoneLabel,modeLabel,selectors,submit,msg);
    form.addEventListener("submit",async ev=>{
      ev.preventDefault();
      if(this.journalSaving||!this._hass)return;
      if(!fields.length||fields.some(f=>!f.value)){msg.textContent=this.t("Sunt necesare observații complete pentru toate distribuitoarele.","Complete observations are required for all manifolds.");return;}
      this.journalSaving=true;submit.disabled=true;
      try{
        await this._hass.callWS({type:"hyundai_controller_thermelyvo/profile_create",entry_id:entry.entry_id,zone_id:zone.value,name:name.value,mode:mode.value,snapshot_ids:fields.map(f=>f.value)});
      }catch(error){msg.textContent=this.t("Salvarea nu a fost confirmată. Verifică lista înainte de reîncercare.","Save not confirmed. Check list before retrying.");return;}
      finally{this.journalSaving=false;submit.disabled=false;}
      await this.refresh();
    });
    create.append(form);box.append(create);
    box.append(this.node("small",this.t("Profilul păstrează măsurători manuale, nu certifică echilibrarea. Observațiile pot fi din momente diferite.","A profile preserves manual readings, not balance certification. Observations may be from different times."),"muted"));
    return box;
  }

  // Reviews use saved data on the server and never write equipment settings.
  reviewButton(entry, form, request, output, show) {
    const button=this.node("button",this.t("Analizează","Analyze"));button.type="submit";
    form.append(button,output);output.setAttribute("role","status");
    form.addEventListener("submit",async ev=>{
      ev.preventDefault();
      if(!this._hass||this.busy||this.journalSaving)return;
      this.journalSaving=true;button.disabled=true;output.replaceChildren();
      try{
        const result=await this._hass.callWS({entry_id:entry.entry_id,...request()});
        if(output.isConnected)show(result);
      }catch(error){
        if(output.isConnected)output.textContent=this.t("Analiză indisponibilă. Verifică perioada, configurația și istoricul intervențiilor.","Analysis unavailable. Check the interval, configuration and adjustment history.")+" ("+String(error?.message||"")+")";
      }finally{this.journalSaving=false;button.disabled=false;}
    });
  }

  reviewCheckbox(form,label) {
    const l=this.node("label"),i=this.node("input");i.type="checkbox";i.required=true;
    l.append(i,document.createTextNode(" "+label));form.append(l);return i;
  }

  weatherObservations(entry) {
    const box=this.node("section",undefined,"card");
    box.append(this.node("h2",this.t("Observații climatice","Weather observations")));
    if(!entry.topology.outdoor_entity_id){
      box.append(this.node("p",this.t("Selectează un senzor exterior în configurare.","Select an outdoor sensor in configuration.")));
      return box;
    }
    const observations=entry.weather_observations||{};
    for(const z of entry.topology.zones||[]){
      box.append(this.node("h3",z.name));
      const rows=observations[z.id]||[];
      if(!rows.length){
        box.append(this.node("p",this.t("Se colectează date sau zona nu poate fi analizată separat.","Collecting data or zone cannot be analyzed separately."),"muted"));continue;
      }
      const detail=this.node("details",undefined,"journal");
      detail.append(this.node("summary",this.t("Selectează perioadele comparabile","Select comparable periods")));
      const form=this.node("form"),choices=[];
      for(const d of rows){
        const label=this.node("label"),check=this.node("input");check.type="checkbox";
        check.disabled=d.coverage<0.9||d.common_error_c==null||d.outdoor_c==null||d.max_residual_c>0.300000001||d.relative_balance_fraction<0.95;
        const temp=v=>v==null?"—":v.toFixed(2)+" °C";
        label.append(check,document.createTextNode(" "+new Date(d.start*1000).toLocaleString()+" — "+new Date(d.end*1000).toLocaleString()+" · "+this.t("Exterior ","Outdoor ")+temp(d.outdoor_c)+" · "+this.t("Abatere ","Error ")+temp(d.common_error_c)+" · "+Math.round(d.coverage*100)+"%"));
        choices.push({check,start:d.start});form.append(label);
      }
      const reviewed=this.reviewCheckbox(form,this.t("Confirm încălzirea continuă, condiții comparabile, aceeași curbă și lipsa intervențiilor neînregistrate în perioadele selectate.","I confirm continuous heating, comparable conditions, unchanged curve and no unrecorded interventions in the selected periods."));
      const output=this.node("div");
      this.reviewButton(entry,form,()=>({type:"hyundai_controller_thermelyvo/curve_review",zone_id:z.id,end:rows[0].end,
        starts:choices.filter(x=>x.check.checked).map(x=>x.start),reviewed:reviewed.checked}),output,r=>{
        const labels={adjustment_review_required:this.t("Evaluează mai întâi reglajul hidraulic","Review hydraulic adjustment first"),balance_required:this.t("Meteoreglare blocată: echilibrează mai întâi încăperile","Weather curve blocked: balance rooms first"),balance_data_required:this.t("Date insuficiente pentru echilibrul întregii surse","Insufficient source-wide balance data"),settling:this.t("Așteaptă stabilizarea după reglaj","Wait for settling after adjustment"),weather_not_comparable:this.t("Condiții meteo necomparabile","Weather conditions not comparable"),no_common_error:this.t("Abatere generală neconfirmată","Common error not confirmed"),common_not_persistent:this.t("Abaterea comună nu persistă pe parcursul zilelor","Common error does not persist across the days"),review_slope:this.t("Verifică panta curbei","Review curve slope"),review_offset:this.t("Verifică deplasarea curbei","Review curve offset"),review_fixed_supply:this.t("Verifică temperatura de tur","Review supply temperature"),near_targets:this.t("Aproape de ținte","Near targets"),insufficient_data:this.t("Date insuficiente","Insufficient data"),monitor_only:this.t("Doar monitorizare","Monitoring only"),weather_changed:this.t("Condiții exterioare diferite","Outdoor conditions changed"),inconclusive:this.t("Rezultat neconcludent","Inconclusive"),duplicate_day:this.t("Perioadă duplicată","Duplicate period")};
        const directions={raise:this.t("Sens de analizat: creștere","Direction to review: increase"),lower:this.t("Sens de analizat: reducere","Direction to review: decrease"),steeper:this.t("Sens de analizat: pantă mai mare","Direction to review: steeper slope"),flatter:this.t("Sens de analizat: pantă mai mică","Direction to review: flatter slope")};
        output.append(this.node("p",labels[r.status]||r.status),this.node("small",this.t("Perioade utilizate: ","Periods used: ")+r.days));
        if(r.direction)output.append(this.node("p",directions[r.direction]||r.direction));
        output.append(this.node("small",this.t("Ipoteză bazată pe observații confirmate manual; nu este o setare calculată sau o comandă.","Hypothesis from manually reviewed observations; not a calculated setting or command."),"muted"));
      });
      detail.append(form);box.append(detail);
    }
    box.append(this.node("small",this.t("Ferestre de 24 h. Sunt necesare minimum 3 perioade eligibile, respectiv 5 pentru pantă și o variație exterioară de minimum 5°C. Regimul real nu este certificat automat.","24-hour windows. At least 3 eligible periods, or 5 with at least 5°C outdoor span for slope review. Actual operation is not automatically certified."),"muted"));
    return box;
  }

  inertiaReview(entry) {
    const detail=this.node("details",undefined,"card journal");
    detail.append(this.node("summary",this.t("Inerție termică – răcire naturală","Thermal inertia – natural cooling")));
    if(!entry.topology.outdoor_entity_id||!(entry.topology.rooms||[]).length){
      detail.append(this.node("p",this.t("Sunt necesare o cameră și temperatura exterioară.","A room and outdoor temperature are required.")));return detail;
    }
    const form=this.node("form"),room=this.node("select");room.required=true;
    for(const r of entry.topology.rooms)room.append(new Option(r.name,r.id));
    const label=this.node("label",this.t("Cameră","Room"));label.append(room);form.append(label);
    const time=(title)=>{
      const l=this.node("label",title),i=this.node("input");i.type="datetime-local";i.step="300";i.required=true;l.append(i);form.append(l);return i;
    };
    const start=time(this.t("Început (ora locală a browserului)","Start (browser local time)"));
    const end=time(this.t("Sfârșit (ora locală a browserului)","End (browser local time)"));
    const off=this.reviewCheckbox(form,this.t("Confirm că nu a existat aport activ de încălzire sau răcire în acest interval.","I confirm there was no active heating or cooling input during this interval."));
    const comparable=this.reviewCheckbox(form,this.t("Am verificat ventilația, aporturile solare, ocuparea și căldura reziduală.","I reviewed ventilation, solar gains, occupancy and residual heat."));
    const output=this.node("div");
    this.reviewButton(entry,form,()=>({type:"hyundai_controller_thermelyvo/inertia_review",room_id:room.value,
      start:new Date(start.value).getTime()/1000,end:new Date(end.value).getTime()/1000,
      heat_off_confirmed:off.checked,comparable:comparable.checked}),output,r=>{
      if(r.status!=="observed"){output.textContent=this.t("Date insuficiente sau interval neconfirmat.","Insufficient data or unreviewed interval.");return;}
      const fmt=(v,u)=>Number.isFinite(v)?v.toFixed(3)+" "+u:"—";
      output.append(this.node("p",this.t("Scădere observată: ","Observed drop: ")+fmt(r.drop_c,"°C")),
        this.node("p",this.t("Rată de răcire: ","Cooling rate: ")+fmt(r.rate_c_per_h,"°C/h")),
        this.node("p",this.t("Indicator normalizat: ","Normalized indicator: ")+fmt(r.normalized_per_h,"1/h")));
    });
    detail.append(this.node("p",this.t("Interval natural de 2 ore–7 zile, aliniat la 5 minute, cu toate măsurătorile. Nu opri instalația pentru test; analiza nu măsoară direct izolația sau capacitatea termică.","Natural interval of 2 hours–7 days, aligned to 5 minutes, with complete measurements. Do not switch equipment off for this test; the analysis does not directly measure insulation or heat capacity."),"muted"),form);
    return detail;
  }

  modeHistory(entry) {
    const box=this.node("section",undefined,"card"),history=entry.mode_history||{};
    if(!Object.keys(history).length)return this.node("div");
    box.append(this.node("h2",this.t("Istoric regimuri raportate","Reported mode history")));
    const labels={heating:this.t("Încălzire","Heating"),cooling:this.t("Răcire","Cooling"),dhw:this.t("ACM","DHW"),standby:this.t("Așteptare","Standby"),defrost:this.t("Degivrare","Defrost"),off:this.t("Oprit","Off")};
    const name=m=>labels[m]||this.t("Necunoscut","Unknown");
    for(const s of entry.topology.sources||[]){
      const h=history[s.id];if(!h)continue;
      box.append(this.node("h3",s.name));
      if(h.save_failed||h.pending_count>0)box.append(this.node("p",this.t("Salvare neconfirmată; evenimente restante: ","Save not confirmed; pending events: ")+(h.pending_count||0),"status-warm"));
      for(const e of (h.recent||[]).slice().reverse()){
        const reasons={evidence_available:this.t("Dovadă disponibilă","Evidence available"),evidence_lost:this.t("Dovadă pierdută","Evidence lost"),mapping_changed:this.t("Mapare schimbată","Mapping changed"),reported_state_changed:this.t("Stare HA schimbată","HA state changed")};
        box.append(this.node("p",new Date(e.observed_at*1000).toLocaleString()+" · "+name(e.previous_mode)+" → "+name(e.mode)+" · "+(reasons[e.reason]||this.t("Observație istorică HA","Historical HA observation"))));
      }
      if(!(h.recent||[]).length)box.append(this.node("p",this.t("Nu există observații salvate.","No saved observations."),"muted"));
    }
    box.append(this.node("small",this.t("Ultimele 20 de observații salvate pe sursă, nu dovada unui regim continuu. Ora afișată este ora observării.","Last 20 saved observations per source, not proof of continuous operation. Time shown is observation time."),"muted"));
    return box;
  }

  liveDiagnostics(entry) {
    const box=this.node("section",undefined,"card");
    box.append(this.node("h2",this.t("Monitorizare instantanee","Live diagnostics")));
    const live=entry.live_diagnostics||{};
    if(Number.isFinite(entry.live_diagnostics_at))box.append(this.node("small",this.t("Snapshot HA: ","HA snapshot: ")+new Date(entry.live_diagnostics_at*1000).toLocaleString(),"muted"));
    const audit=entry.configuration_audit;
    if(audit?.status==="tracked"){
      const last=audit.last_transition;
      if(last){
        const reasons={initial_or_untracked_configuration:this.t("Prima configurație observată","First observed configuration"),previous_fields_unknown:this.t("Câmpurile vechi nu sunt cunoscute","Previous fields unknown"),thermal_configuration_changed:this.t("Configurația termică s-a schimbat","Thermal configuration changed"),epoch_timestamp_missing:this.t("Timestampul ferestrei lipsește","Missing epoch timestamp")};
        box.append(this.node("small",this.t("Ultima tranziție observată: ","Last observed transition: ")+(reasons[last.reason]||this.t("Necunoscut","Unknown"))+" · "+new Date(last.observed_at*1000).toLocaleString(),"muted"));
        if(this.viewMode==="expert"&&last.changed_fields?.length)box.append(this.node("small",this.t("Câmpuri normalizate modificate: ","Changed normalized fields: ")+last.changed_fields.join(", "),"muted"));
      }
    }
    const fmt=(v,unit)=>v==null?"—":v.toFixed(2)+" "+unit;
    const labels={
      boundary_unconfirmed:this.t("Limitele măsurătorilor neconfirmate","Measurement boundary unconfirmed"),
      insufficient_data:this.t("Date insuficiente","Insufficient data"),
      not_heat_pump:this.t("Nu este pompă de căldură","Not a heat pump"),
      observed_signed_ratio:this.t("Raport instantaneu semnat, nu COP pe interval","Instantaneous signed ratio, not period COP"),
      review_risk:this.t("Verifică riscul de condens","Review condensation risk"),
      surface_above_margin:this.t("Suprafață măsurată peste marjă; nu garantează siguranța","Measured surface above margin; safety not guaranteed"),
      proxy_only:this.t("Numai indicator din temperatura apei","Water temperature proxy only"),
      unknown:this.t("Date insuficiente","Insufficient data")
    };
    for(const source of entry.topology.sources||[]){
      const s=live.sources?.[source.id];
      if(!s)continue;
      box.append(this.node("h3",source.name));
      const reported=entry.reported_modes?.[source.id];
      if(reported){
        const modes={heating:this.t("Încălzire","Heating"),cooling:this.t("Răcire","Cooling"),dhw:this.t("ACM","Domestic hot water"),standby:this.t("Așteptare","Standby"),defrost:this.t("Degivrare","Defrost"),off:this.t("Oprit","Off")};
        const status={reported:this.t("raportat","reported"),stale:this.t("expirat","stale"),unavailable:this.t("indisponibil","unavailable"),unmapped:this.t("stare nemapată","unmapped state"),not_configured:this.t("neconfigurat","not configured")};
        box.append(this.node("p",this.t("Regim raportat: ","Reported mode: ")+(modes[reported.mode]||this.t("Necunoscut","Unknown"))+" · "+(status[reported.status]||"—")+(Number.isFinite(reported.report_age_seconds)?" · "+reported.report_age_seconds.toFixed(0)+" s":""),"muted"));
        box.append(this.node("small",this.t("Regimul raportat nu certifică funcționarea continuă.","Reported mode does not certify continuous operation."),"muted"));
      }
      const grid=this.node("div",undefined,"grid diagnostic-grid");
      grid.append(this.card("ΔT",fmt(s.delta_t_c,"°C")),
        this.card(this.t("Putere termică măsurată","Measured thermal power"),fmt(s.thermal_measured_w,"W")),
        this.card(this.t("Putere termică calculată","Calculated thermal power"),fmt(s.thermal_calculated_w,"W")),
        this.card(this.t("Putere electrică","Electrical power"),fmt(s.electrical_w,"W")));
      if(source.source_type==="heat_pump")grid.append(this.card(this.t("Raport instantaneu semnat","Signed instantaneous ratio"),fmt(s.signed_power_ratio,"")));
      box.append(grid);
      if(source.source_type==="heat_pump")box.append(this.node("small",labels[s.cop_status]||s.cop_status,"muted"));
      const alignment=s.hydraulic_alignment;
      if(alignment){
        const labels={aligned:this.t("sincronizate","aligned"),not_synchronized:this.t("nesincronizate","not synchronized"),missing_or_stale:this.t("lipsă / vechi / invalide","missing / stale / invalid")};
        const line=(label,q)=>label+": "+(labels[q.status]||"—")+(q.skew_seconds==null?"":" · "+q.skew_seconds.toFixed(0)+" s");
        box.append(this.node("small",line("ΔT",alignment.temperature_pair),alignment.temperature_pair.status==="aligned"?"muted":"status-warm"),
          this.node("small",line(this.t("Tur / retur / debit","Supply / return / flow"),alignment.heat_triplet),alignment.heat_triplet.status==="aligned"?"muted":"status-warm"));
        {
          const roles={supply_temperature:this.t("Tur","Supply"),return_temperature:this.t("Retur","Return"),flow:this.t("Debit","Flow")};
          const roleLabels={reported:this.t("raportat","reported"),stale:this.t("expirat","stale"),unavailable:this.t("indisponibil","unavailable"),invalid:this.t("invalid","invalid"),missing:this.t("entitate lipsă","missing entity"),unmapped:this.t("neasociat","unmapped")};
          box.append(this.node("small",Object.entries(alignment.report_ages_seconds).map(([k,v])=>roles[k]+": "+(roleLabels[alignment.role_status?.[k]]||"—")+(v==null?"":" · "+v.toFixed(0)+" s")).join(" · "),"muted"));
          box.append(this.node("small",this.t("Vechimea raportului HA nu confirmă o citire fizică Modbus nouă.","HA report age does not prove a new physical Modbus read."),"muted"));
          if(this.viewMode==="expert")box.append(this.node("small",Object.entries(alignment.report_basis||{}).map(([k,v])=>roles[k]+": "+(v==="ha_last_reported"?"last_reported":v==="ha_last_updated"?"last_updated":"—")).join(" · "),"muted"));
          box.append(this.node("small",this.t("Decalaj maxim: ","Maximum skew: ")+alignment.maximum_skew_seconds+" s · "+this.t("Vechime maximă: ","Maximum age: ")+alignment.maximum_age_seconds+" s","muted"));
        }
      }
      if(s.equipment_reference)this.equipmentReferenceDetails(box,s.equipment_reference);
    }
    if(this.displayMode==="cooling"){
      box.append(this.node("h3",this.t("Monitorizare condens","Condensation monitoring")));
      for(const room of entry.topology.rooms||[]){
        const c=live.condensation?.[room.id];
        if(!c)continue;
        const line=this.node("div",undefined,"room");
        const details=this.node("div");
        details.append(this.node("strong",room.name),
          this.node("div",this.t("Punct de rouă: ","Dew point: ")+fmt(c.dew_point_c,"°C")),
          this.node("div",this.t("Marjă avertizare: ","Warning margin: ")+fmt(c.configured_margin_c??2,"°C")),
          this.node("div",this.t("Marjă suprafață: ","Surface margin: ")+fmt(c.surface?.margin_c,"°C")),
          this.node("div",this.t("Marjă apă (indicator): ","Water margin (proxy): ")+fmt(c.supply_proxy?.margin_c,"°C")));
        line.append(details,this.node("span",labels[c.status]||c.status));
        box.append(line);
      }
      box.append(this.node("p",this.t("Evaluare orientativă. Protecția fizică independentă rămâne obligatorie.","Advisory assessment. Independent hardware protection is required."),"muted"));
    }
    return box;
  }

  defrostHistory(entry) {
    const history=entry.defrost||{};
    if(!Object.keys(history).length)return this.node("div");
    const box=this.node("section",undefined,"card");
    box.append(this.node("h2",this.t("Istoric degivrări","Defrost history")));
    for(const source of entry.topology.sources||[]){
      const h=history[source.id];
      if(!h)continue;
      box.append(this.node("h3",source.name));
      if(h.save_failed)box.append(this.node("p",this.t("Salvarea istoricului a eșuat.","History save failed."),"status-warm"));
      if(h.pending_count>0)box.append(this.node("p",this.t("Evenimente în așteptarea salvării: ","Events awaiting storage: ")+h.pending_count,"status-warm"));
      const q=h.observation_quality;
      if(q?.status){
        const statuses={observed_ha_state:this.t("Stare HA observată","Observed HA state"),unavailable:this.t("Stare indisponibilă","Unavailable state"),interrupted:this.t("Observație întreruptă","Interrupted observation")};
        const cycle=q.active===true?(q.cycle_start_observed?this.t("Ciclu în observație","Cycle being observed"):this.t("Ciclu fără început observat","Cycle without observed start")):q.active===false?this.t("Degivrare inactivă în HA","Defrost inactive in HA"):this.t("Stare necunoscută","Unknown state");
        box.append(this.node("small",(statuses[q.status]||"—")+" · "+cycle+(Number.isFinite(q.report_age_seconds)?" · "+this.t("Raport HA: ","HA report: ")+q.report_age_seconds.toFixed(0)+" s":""),"muted"));
        box.append(this.node("small",this.t("Întreruperi de observație de la inițializarea monitorului/mapării: ","Observation interruptions since monitor/mapping initialization: ")+q.interruptions_since_monitor_start+" · "+this.t("Continuitate fizică neconfirmată","Physical continuity unconfirmed"),q.status==="observed_ha_state"?"muted":"status-warm"));
      }
      if(h.today){
        const d=h.today, grid=this.node("div",undefined,"grid");
        const metric=(label,key,unit,scale=1)=>{const n=d[key+"_count"]||0,v=d[key];const card=this.card(label,v==null?"—":(v/scale).toFixed(scale===60?1:3)+" "+unit);card.append(this.node("small",n+"/"+d.count+" "+this.t("cicluri cu date","cycles with data"),"muted"));return card;};
        grid.append(this.card(this.t("Cicluri încheiate azi","Cycles ended today"),String(d.count)),
          metric(this.t("Durată totală observată","Observed total duration"),"duration_s","min",60),
          metric(this.t("Consum electric","Electricity used"),"electric_kwh","kWh"),
          metric(this.t("Căldură extrasă","Heat extracted"),"thermal_extracted_kwh","kWh"));
        const recovery=this.card(this.t("Recuperare medie observată","Mean observed recovery"),d.recovery_s_count?(d.recovery_s/d.recovery_s_count/60).toFixed(1)+" min":"—");recovery.append(this.node("small",(d.recovered_count||0)+"/"+d.count+" "+this.t("cicluri recuperate","recovered cycles"),"muted"));grid.append(recovery,metric(this.t("Electricitate în recuperare","Recovery electricity"),"recovery_electric_kwh","kWh"));box.append(grid);
      }
      if(!h.recent.length)box.append(this.node("p",this.t("Niciun ciclu complet observat.","No complete cycle observed."),"muted"));
      for(const e of h.recent.slice().reverse()){
        const row=this.node("div",undefined,"room");
        row.append(this.node("span",new Date(e.start*1000).toLocaleString()),
          this.node("span",this.t("Durată ~","Duration ~")+(e.duration_s/60).toFixed(1)+" min · "+(e.electric_kwh==null?"—":e.electric_kwh.toFixed(3)+" kWh")+" · "+this.t("Scădere tur ","Supply drop ")+(e.observed_supply_drop_c==null?"—":e.observed_supply_drop_c.toFixed(1)+" °C")));
        const status={pending:this.t("În observație","Observing"),recovered:this.t("Recuperat","Recovered"),timeout:this.t("Nerecuperat în 60 min","Not recovered within 60 min"),next_defrost:this.t("Altă degivrare","Next defrost"),interrupted:this.t("Date întrerupte","Data interrupted"),interrupted_restart:this.t("Repornire","Restart"),configuration_changed:this.t("Configurație schimbată","Configuration changed"),binary_observation_interrupted:this.t("Observație binară întreruptă","Binary observation interrupted"),missing_reference:this.t("Referință lipsă","Missing reference")};
        const details=this.node("div",undefined,"muted");
        details.append(this.node("small",this.t("Căldură extrasă: ","Heat extracted: ")+(e.thermal_extracted_kwh==null?"—":e.thermal_extracted_kwh.toFixed(3)+" kWh")));
        details.append(this.node("small",this.t("Recuperare tur: ","Supply recovery: ")+(e.recovery_s==null?(status[e.recovery_status]||"—"):(e.recovery_s/60).toFixed(1)+" min")));
        details.append(this.node("small",this.t("Electricitate în recuperare: ","Recovery electricity: ")+(e.recovery_electric_kwh==null?"—":e.recovery_electric_kwh.toFixed(3)+" kWh")));
        box.append(row,details);
      }
    }
    box.append(this.node("small",this.t("Ultimele 20 de cicluri complete pentru fiecare sursă. Eșantionare la 30 s; valorile sunt estimări, iar ciclurile incomplete nu sunt numărate.","Last 20 complete cycles per source. Sampled every 30 s; values are estimates and incomplete cycles are not counted."),"muted"));
    box.append(this.node("p",this.t("Căldura extrasă integrează numai puterea termică negativă confirmată. Recuperarea este atingerea turului anterior degivrării minus 0,3°C, în maximum 60 min. Nu demonstrează recuperarea energiei sau a temperaturii casei. În hibrid pot contribui alte surse. Totaluri după data încheierii ciclului; energia de recuperare este consum observat, nu consum suplimentar demonstrat.","Extracted heat integrates confirmed negative thermal power only. Recovery means reaching pre-defrost supply minus 0.3°C within 60 min. It is not proof of recovered energy or room temperature. Other hybrid sources may contribute. Totals by cycle end date; recovery electricity is observed consumption, not proven extra consumption."),"muted"));
    return box;
  }

  manualEnergy(entry) {
    const ledger=entry.manual_energy;
    if(!ledger)return this.node("div");
    const box=this.node("section",undefined,"card");
    box.append(this.node("h2",this.t("Consum și cheltuieli manuale","Manual consumption and expenses")));
    box.append(this.node("small",this.t("Adaugă o factură, o cantitate consumată sau o alimentare când dorești. Nu este necesar un contor inteligent. Nu adunăm aceste date cu senzorii.","Add a bill, consumed quantity or purchase whenever you want. No smart meter required. These records are not added to sensor totals."),"muted"));
    const fuels={electricity:this.t("Electricitate","Electricity"),gas:this.t("Gaz natural","Natural gas"),lpg:"GPL / LPG"};
    const kinds={consumption:this.t("Consum / factură","Consumption / bill"),purchase:this.t("Achiziție / alimentare","Purchase / refill")};
    const detail=this.node("details",undefined,"journal");
    detail.append(this.node("summary",this.t("Adaugă o înregistrare","Add record")));
    const form=this.node("form",undefined,"balance-form");
    form.dataset.manualLedger="true";
    let editId=null;
    const field=(caption,type)=>{const label=this.node("label",caption),v=this.node("input");v.type=type;v.setAttribute("aria-label",caption);label.append(v);form.append(label);return v;};
    const select=(caption,options)=>{const label=this.node("label",caption),v=this.node("select");v.setAttribute("aria-label",caption);for(const [k,n] of Object.entries(options))v.append(new Option(n,k));label.append(v);form.append(label);return v;};
    const day=field(this.t("Data înregistrării / facturii","Record / bill date"),"date");day.required=true;day.value=entry.manual_energy_today;day.max=entry.manual_energy_today;
    const source=select(this.t("Sursă de căldură","Heat source"),{"":this.t("Instalație / neatribuit","Installation / unassigned"),...Object.fromEntries(entry.topology.sources.map(s=>[s.id,s.name]))});
    const fuel=select(this.t("Tip energie","Energy type"),fuels);
    const kind=select(this.t("Tip înregistrare","Record type"),kinds);
    const qty=field(this.t("Cantitate (opțional)","Quantity (optional)"),"number");qty.min="0";qty.max="1000000000";qty.step="any";
    const unit=select(this.t("Unitate","Unit"),{kWh:"kWh"});
    const cost=field(this.t("Cost total (opțional)","Total cost (optional)"),"number");cost.min="0";cost.max="1000000000";cost.step="any";
    const currency=select(this.t("Monedă","Currency"),{RON:"Lei (RON)",EUR:"Euro (EUR)"});
    const first=field(this.t("Perioadă de la (opțional)","Period start (optional)"),"date");
    const last=field(this.t("Perioadă până la (opțional)","Period end (optional)"),"date");
    first.max=last.max=entry.manual_energy_today;
    const note=field(this.t("Notițe / număr factură","Notes / bill number"),"text");note.maxLength=500;
    const updateUnits=()=>{const prev=unit.value;const units=fuel.value==="electricity"?["kWh"]:fuel.value==="gas"?["kWh","m3"]:["kWh","m3","L","kg"];unit.replaceChildren(...units.map(u=>new Option(u==="m3"?"m³":u,u)));if(units.includes(prev))unit.value=prev;};
    const updateKind=()=>{first.disabled=last.disabled=kind.value==="purchase";if(first.disabled)first.value=last.value="";};
    fuel.addEventListener("change",updateUnits);kind.addEventListener("change",updateKind);
    const save=this.node("button",this.t("Salvează","Save"));save.type="submit";
    const cancel=this.node("button",this.t("Anulează editarea","Cancel edit"));cancel.type="button";cancel.hidden=true;
    const message=this.node("p",undefined,"muted");form.append(save,cancel,message);detail.append(form);box.append(detail);
    const reset=()=>{editId=null;delete form.dataset.unsaved;form.reset();day.value=entry.manual_energy_today;updateUnits();updateKind();cancel.hidden=true;save.textContent=this.t("Salvează","Save");};
    cancel.addEventListener("click",reset);
    const mutate=async(action,recordId,fields)=>{
      if(this.busy||this.journalSaving||!this._hass)return;
      this.journalSaving=true;save.disabled=true;message.textContent="";
      let saved=false;
      try{
        const result=await this._hass.callWS({type:"hyundai_controller_thermelyvo/manual_energy",entry_id:entry.entry_id,action,revision:ledger.revision,...(recordId?{record_id:recordId}:{}),...(fields?{fields}:{})});
        entry.manual_energy=result;saved=true;
      }catch(e){message.textContent=this.t("Salvarea nu a fost confirmată. Verifică datele, eventualele duplicate și reîncarcă pagina înainte de a reîncerca.","Save not confirmed. Check values and duplicates, then refresh before retrying.");detail.open=true;}
      finally{this.journalSaving=false;save.disabled=false;}
      if(saved)this.render();
    };
    form.addEventListener("submit",event=>{
      event.preventDefault();
      if(qty.value===""&&cost.value===""){message.textContent=this.t("Introdu cantitatea sau costul.","Enter a quantity or cost.");return;}
      if(Boolean(first.value)!==Boolean(last.value)||first.value>last.value){message.textContent=this.t("Verifică perioada.","Check the period.");return;}
      mutate(editId?"edit":"add",editId,{date:day.value,source_id:source.value||null,fuel:fuel.value,kind:kind.value,
        quantity:qty.value===""?null:Number(qty.value),unit:qty.value===""?null:unit.value,
        cost:cost.value===""?null:Number(cost.value),currency:cost.value===""?null:currency.value,
        period_start:first.value||null,period_end:last.value||null,note:note.value});
    });
    const filter=this.node("select");const dates=ledger.records.map(r=>r.date.slice(0,7));
    filter.append(new Option(this.t("Toate înregistrările","All records"),"all"),...([...new Set(dates)].sort().reverse().map(d=>new Option(d,d))));
    const filterLabel=this.node("label",this.t("Filtru după luna înregistrării","Filter by record month"));filterLabel.append(filter);box.append(filterLabel);
    const sourceFilter=this.node("select");sourceFilter.setAttribute("aria-label",this.t("Filtru după sursă","Filter by source"));sourceFilter.append(new Option(this.t("Toate sursele","All sources"),"all"),new Option(this.t("Neatribuit","Unassigned"),""));
    const sourceNames=new Map([...ledger.records.filter(r=>r.source_id).map(r=>[r.source_id,r.source_name]),...entry.topology.sources.map(s=>[s.id,s.name])]);
    for(const [sid,name] of sourceNames)sourceFilter.append(new Option(name,sid));box.append(sourceFilter);
    const listing=this.node("div");box.append(listing);
    const show=()=>{
      listing.replaceChildren();
      const rows=ledger.records.filter(r=>(filter.value==="all"||r.date.startsWith(filter.value))&&(sourceFilter.value==="all"||(r.source_id||"")===sourceFilter.value)).sort((a,b)=>b.date.localeCompare(a.date));
      const sums=new Map();
      for(const r of rows)for(const [field,u] of [["quantity","unit"],["cost","currency"]]){
        if(r[field]===null)continue;const key=JSON.stringify([r.fuel,r.kind,r[u],field]);sums.set(key,(sums.get(key)||0)+r[field]);
      }
      const grid=this.node("div",undefined,"grid");
      for(const [key,value] of sums){const [f,k,u]=JSON.parse(key);grid.append(this.card(fuels[f]+" · "+kinds[k],new Intl.NumberFormat(undefined,{maximumFractionDigits:3}).format(value)+" "+(u==="m3"?"m³":u)));}
      listing.append(grid,this.node("small",this.t("Totaluri după data înregistrării, nu repartizare pe zile. Nu introduce aceeași factură de două ori. Achiziția nu înseamnă consum; monedele și unitățile nu se convertesc automat.","Totals by record date, not daily allocation. Do not enter the same bill twice. Purchase is not consumption; currencies and units are not automatically converted."),"muted"));
      for(const r of rows){
        const line=this.node("div",undefined,"journal-record");
        line.append(this.node("strong",r.date+" · "+(sourceNames.get(r.source_id)||this.t("Neatribuit","Unassigned"))+" · "+fuels[r.fuel]+" · "+kinds[r.kind]));
        const vals=[];if(r.quantity!==null)vals.push(r.quantity+" "+(r.unit==="m3"?"m³":r.unit));if(r.cost!==null)vals.push(r.cost+" "+r.currency);line.append(this.node("p",vals.join(" · ")));
        if(r.period_start)line.append(this.node("small",r.period_start+" – "+r.period_end,"muted"));
        if(r.note)line.append(this.node("p",r.note));
        const edit=this.node("button",this.t("Editează","Edit"));edit.type="button";
        edit.addEventListener("click",()=>{editId=r.id;form.dataset.unsaved="true";day.value=r.date;if(r.source_id&&!Array.from(source.options).some(o=>o.value===r.source_id))source.append(new Option(r.source_name,r.source_id));source.value=r.source_id||"";fuel.value=r.fuel;updateUnits();kind.value=r.kind;updateKind();qty.value=r.quantity??"";if(r.unit)unit.value=r.unit;cost.value=r.cost??"";if(r.currency)currency.value=r.currency;first.value=r.period_start||"";last.value=r.period_end||"";note.value=r.note;cancel.hidden=false;save.textContent=this.t("Salvează modificările","Save changes");detail.open=true;detail.scrollIntoView({block:"start"});});
        const del=this.node("button",this.t("Șterge","Delete"));del.type="button";del.addEventListener("click",()=>{if(window.confirm(this.t("Ștergi această înregistrare?","Delete this record?")))mutate("delete",r.id);});
        line.append(edit,del);listing.append(line);
      }
      if(!rows.length)listing.append(this.node("p",this.t("Nicio înregistrare.","No records."),"muted"));
    };
    filter.addEventListener("change",show);sourceFilter.addEventListener("change",show);show();return box;
  }

  recorderPoints(rows,entity,start,end) {
    const points=[];
    for(const row of Array.isArray(rows)?rows:[]){
      const t=Number.isFinite(row.lu)?row.lu:Date.parse(row.last_updated)/1000;
      const a=row.a??row.attributes??{},state=row.s??row.state;
      if(!Number.isFinite(t)||t<start||t>end||["unknown","unavailable"].includes(state))continue;
      const raw=entity.startsWith("climate.")?a.current_temperature:state;
      const unit=entity.startsWith("climate.")?a.temperature_unit:a.unit_of_measurement;
      if(raw===null||raw===undefined||typeof raw==="boolean"||String(raw).trim()==="")continue;
      let v=Number(raw);if(!Number.isFinite(v))continue;
      if(["°F","F"].includes(unit))v=(v-32)*5/9;
      else if(unit==="K")v-=273.15;
      else if(!["°C","C"].includes(unit))continue;
      if(v>=-60&&v<=100)points.push([t,v]);
    }
    return points.sort((a,b)=>a[0]-b[0]);
  }

  recorderHistory(entry,room) {
    const bindings=(entry.topology.bindings||[]).filter(b=>b.room_id===room.id);
    if(!bindings.length)return this.node("div");
    const box=this.node("details",undefined,"journal recorder-history");
    box.append(this.node("summary",this.t("Istoric din HA Recorder","History from HA Recorder")));
    box.append(this.node("p",this.t("Citiri brute deja existente în HA, inclusiv dinainte de instalare. Separat de istoricul THERMELYVO; nu se aplică offsetul actual și nu se folosesc pentru recomandări.","Existing raw HA readings, including before installation. Separate from THERMELYVO history; current offsets are not applied and readings are not used for advice."),"muted"));
    const sensor=this.node("select");sensor.setAttribute("aria-label",this.t("Senzor Recorder","Recorder sensor"));
    for(const b of bindings)sensor.append(new Option(b.name+" ("+b.entity_id+")",b.entity_id));
    const period=this.node("select");period.setAttribute("aria-label",this.t("Interval Recorder","Recorder period"));
    for(const h of [24,48,72,168])period.append(new Option(h===168?this.t("7 zile","7 days"):h+" h",h));
    const btn=this.node("button",this.t("Citește istoricul HA","Read HA history"));btn.type="button";
    const output=this.node("div");box.append(sensor,period,btn,output);
    let seq=0;
    const invalidate=()=>{seq++;output.replaceChildren();};
    sensor.addEventListener("change",invalidate);period.addEventListener("change",invalidate);
    btn.addEventListener("click",async()=>{
      if(btn.disabled)return;
      const id=++seq,eid=sensor.value,end=Date.now()/1000,start=end-Number(period.value)*3600;
      btn.disabled=true;output.replaceChildren(this.node("p",this.t("Se citesc datele…","Reading history…")));
      try{
        const result=await this._hass.callWS({type:"history/history_during_period",start_time:new Date(start*1000).toISOString(),
          end_time:new Date(end*1000).toISOString(),entity_ids:[eid],include_start_time_state:false,
          significant_changes_only:true,minimal_response:false,no_attributes:false});
        if(id!==seq||!box.isConnected)return;
        const points=this.recorderPoints(result?.[eid],eid,start,end);
        if(!points.length){output.replaceChildren(this.node("p",this.t("Nu există citiri compatibile în Recorder. Verifică retenția, unitatea istorică și excluderile.","No compatible Recorder readings. Check retention, historical unit and exclusions."),"muted"));return;}
        const svgNode=(tag,attrs,txt)=>{const e=document.createElementNS("http://www.w3.org/2000/svg",tag);for(const [k,v] of Object.entries(attrs))e.setAttribute(k,String(v));if(txt!==undefined)e.textContent=txt;return e;};
        let lo=Infinity,hi=-Infinity;for(const [,v] of points){lo=Math.min(lo,v);hi=Math.max(hi,v);}
        const low=Math.floor(lo)-.5,high=Math.ceil(hi)+.5,x=t=>40+280*(t-start)/(end-start),y=v=>8+100*(high-v)/(high-low);
        const svg=svgNode("svg",{viewBox:"0 0 334 132",role:"img","aria-label":this.t("Citiri brute Recorder","Raw Recorder readings")});
        for(const v of [low,(low+high)/2,high])svg.append(svgNode("line",{x1:40,x2:320,y1:y(v),y2:y(v),stroke:"var(--divider-color)"}),svgNode("text",{x:35,y:y(v)+3,"text-anchor":"end","font-size":10,fill:"currentColor"},v.toFixed(1)+"°"));
        // Bounded display sampling only; extrema/count use all compatible records.
        const stride=Math.max(1,Math.ceil(points.length/2000));
        for(let i=0;i<points.length;i+=stride)svg.append(svgNode("circle",{cx:x(points[i][0]),cy:y(points[i][1]),r:1.6,fill:"var(--ir-accent)"}));
        svg.append(svgNode("text",{x:40,y:125,fill:"currentColor","font-size":10},new Date(start*1000).toLocaleDateString()),svgNode("text",{x:320,y:125,fill:"currentColor","font-size":10,"text-anchor":"end"},new Date(end*1000).toLocaleDateString()));
        const plot=this.node("div",undefined,"temperature-plot");plot.append(svg);
        output.replaceChildren(plot,this.node("p",this.t("Citiri compatibile: ","Compatible records: ")+points.length+" · Min / Max: "+lo.toFixed(1)+" / "+hi.toFixed(1)+" °C"),
          this.node("small",this.t("Puncte de schimbare a stării, nu eșantioane regulate sau dovadă de acoperire. Graficul nu unește golurile; la multe puncte afișarea este redusă.","State-change records, not regular samples or proof of coverage. Gaps are not connected; dense displays are reduced."),"muted"));
      }catch(error){if(id===seq&&box.isConnected)output.replaceChildren(this.node("p",this.t("Recorder/History indisponibil sau acces refuzat. Istoricul local rămâne disponibil.","Recorder/History unavailable or access denied. Local history remains available."),"muted"));}
      finally{btn.disabled=false;}
    });
    return box;
  }

  roomChart(entry,room) {
    const box=this.node("details",undefined,"journal temperature-chart");
    box.append(this.node("summary",this.t("Grafic temperaturi","Temperature chart")));
    const controls=this.node("div",undefined,"chart-controls");
    const period=this.node("select");period.setAttribute("aria-label",this.t("Perioadă grafic","Chart period"));
    for(const h of [24,48,72,168,720,8760])period.append(new Option(h>=168?h/24+" "+this.t("zile","days"):h+" h",h));
    const refresh=this.node("button",this.t("Reîncarcă graficul","Refresh chart"));refresh.type="button";
    controls.append(period,refresh);box.append(controls);
    const output=this.node("div");box.append(output);
    const mode=this.displayMode;
    let sequence=0;
    const load=async()=>{
      const id=++sequence;output.replaceChildren(this.node("p",this.t("Se încarcă istoricul…","Loading history…"),"muted"));
      try{
        const data=await this._hass.callWS({type:"hyundai_controller_thermelyvo/room_chart",entry_id:entry.entry_id,room_id:room.id,revision:entry.revision,hours:Number(period.value),mode});
        if(id===sequence&&box.isConnected){output.replaceChildren(this.drawTemperatureChart(data));}
      }catch(e){if(id===sequence&&box.isConnected)output.replaceChildren(this.node("p",this.t("Istoric indisponibil. Reîncarcă pagina.","History unavailable. Refresh the page."),"muted"));}
    };
    box.addEventListener("toggle",()=>{if(box.open)load();else sequence++;});
    period.addEventListener("change",load);refresh.addEventListener("click",load);
    return box;
  }

  drawTemperatureChart(data) {
    const result=this.node("div");
    const points=Array.isArray(data.points)?data.points:[];
    const svgNode=(tag,attrs,text)=>{const e=document.createElementNS("http://www.w3.org/2000/svg",tag);for(const [k,v] of Object.entries(attrs))e.setAttribute(k,String(v));if(text!==undefined)e.textContent=text;return e;};
    const fmt=v=>Number.isFinite(v)?v.toFixed(1)+" °C":"—";
    const pct=v=>Number.isFinite(v)?Math.round(v*100)+"%":"—";
    if(!points.length||!Number.isFinite(data.start)||!Number.isFinite(data.end)||data.end<=data.start)return this.node("p",this.t("Fără date.","No data."));
    const x=t=>42+280*(t-data.start)/(data.end-data.start);
    const draw=(idx,title,color,target)=>{
      const section=this.node("div",undefined,"temperature-plot");
      section.append(this.node("strong",title));
      const values=points.map(p=>p[idx]).filter(Number.isFinite);
      if(!values.length){section.append(this.node("p",this.t("Nu există citiri pentru interval.","No readings for this period."),"muted"));return section;}
      const domain=Number.isFinite(target)?[...values,target]:values;
      let low=Math.floor(Math.min(...domain)),high=Math.ceil(Math.max(...domain));
      if(high-low<2){low-=1;high+=1;}
      const y=v=>10+100*(high-v)/(high-low);
      const svg=svgNode("svg",{viewBox:"0 0 334 143",role:"img","aria-label":title});
      for(let i=0;i<3;i++){const v=low+(high-low)*i/2;svg.append(svgNode("line",{x1:42,y1:y(v),x2:322,y2:y(v),stroke:"var(--divider-color)"}),svgNode("text",{x:36,y:y(v)+3,"text-anchor":"end",fill:"currentColor","font-size":10},v.toFixed(1)+"°"));}
      if(Number.isFinite(target))svg.append(svgNode("line",{x1:42,y1:y(target),x2:322,y2:y(target),stroke:"#d97706","stroke-width":1.5,"stroke-dasharray":"5 4"}));
      let run=[],previous=null;
      const flush=()=>{if(run.length===1){const p=run[0];svg.append(svgNode("circle",{cx:x(p[0]),cy:y(p[idx]),r:2,fill:color}));}else if(run.length>1){svg.append(svgNode("polyline",{points:run.map(p=>x(p[0]).toFixed(2)+","+y(p[idx]).toFixed(2)).join(" "),fill:"none",stroke:color,"stroke-width":1.7,"stroke-linejoin":"round"}));}run=[];};
      for(const p of points){if(!Number.isFinite(p[idx])||(previous!==null&&p[0]-previous!==data.step_seconds))flush();if(Number.isFinite(p[idx]))run.push(p);previous=p[0];}flush();
      const label=t=>new Date(t*1000).toLocaleString(undefined,data.daily_archive?{month:"numeric",day:"numeric",timeZone:"UTC"}:{month:"numeric",day:"numeric",hour:"2-digit",minute:"2-digit"});
      svg.append(svgNode("text",{x:42,y:128,fill:"currentColor","font-size":9},label(data.start)),svgNode("text",{x:322,y:128,fill:"currentColor","font-size":9,"text-anchor":"end"},label(data.end)));
      section.append(svg,this.node("small",(data.daily_archive?this.t("Min / Max medii zilnice: ","Min / Max daily means: "):this.t("Min / Max: ","Min / Max: "))+fmt(Math.min(...values))+" / "+fmt(Math.max(...values)),"muted"));return section;
    };
    result.append(draw(1,this.t("Interior","Indoor"),"var(--ir-accent)",data.target_c));
    result.append(this.node("small",(data.daily_archive?"":this.t("Ținta actuală (linie punctată): ","Current target (dashed line): ")+fmt(data.target_c)+" · ")+this.t("Acoperire: ","Coverage: ")+pct(data.room_coverage),"muted"));
    result.append(draw(2,this.t("Exterior","Outdoor"),"#22a094",null));
    result.append(this.node("small",this.t("Acoperire exterior: ","Outdoor coverage: ")+pct(data.outdoor_coverage),"muted"),
      this.node("p",data.daily_archive?this.t("Medii observate pe zile UTC încheiate. Golurile și zilele schimbării configurației nu sunt completate. Zile din configurații anterioare: ","Observed means for completed UTC days. Gaps and configuration transition days are not filled. Days from previous configurations: ")+(data.historical_configuration_days||0)+". "+this.t("Nu sunt folosite pentru recomandări.","Not used for advice."):this.t("Citiri la 5 minute, doar configurația actuală. Golurile rămân vizibile. Exteriorul are scară separată; orele sunt afișate în fusul browserului.","Five-minute readings, current configuration only. Gaps remain visible. Outdoor uses a separate scale; times use the browser timezone."),"muted"));
    return result;
  }

  dailyEnergyRows(rows) {
    return (Array.isArray(rows)?rows:[]).filter(r=>r&&/^\d{4}-\d{2}-\d{2}$/.test(r.date))
      .map(r=>({date:r.date,value:r.status!=="shared_meter"&&Number.isFinite(r.electric_kwh)&&r.electric_kwh>=0?r.electric_kwh:null,
        coverage:Number.isFinite(r.coverage)&&r.coverage>=0&&r.coverage<=1?r.coverage:null,
        complete:r.status==="complete"}));
  }

  dailyEnergyChart(entry,source) {
    const rows=this.dailyEnergyRows(entry.energy_daily?.[source.id]);
    if(!rows.length)return this.node("div");
    const detail=this.node("details",undefined,"energy-chart journal");
    detail.append(this.node("summary",this.t("Consum zilnic · ultimele 14 zile","Daily consumption · last 14 days")));
    const max=Math.max(0,...rows.map(r=>r.value??0));
    const chart=this.node("div",undefined,"energy-chart-rows");
    for(const r of rows){
      const row=this.node("div",undefined,"energy-chart-row");
      row.append(this.node("span",r.date.slice(8,10)+"."+r.date.slice(5,7)));
      const track=this.node("div",undefined,"energy-chart-track");
      if(r.value!==null){
        const bar=this.node("div",undefined,r.complete?"energy-chart-bar":"energy-chart-bar partial");
        bar.style.width=(max>0?100*r.value/max:0)+"%";track.append(bar);
      }else track.classList.add("missing");
      track.setAttribute("aria-hidden","true");row.append(track);
      const value=this.node("span",r.value===null?"—":r.value.toFixed(2)+" kWh","energy-chart-value");
      row.append(value);
      row.append(this.node("small",r.coverage===null?"—":Math.round(r.coverage*100)+"%","energy-chart-coverage"));
      row.title=r.date+" · "+this.t("Acoperire","Coverage")+": "+(r.coverage===null?"—":(r.coverage*100).toFixed(1)+"%");
      chart.append(row);
    }
    detail.append(chart,this.node("p",this.t("Barele reprezintă energia observată, nu estimarea unei zile complete. Acoperirea este raportată la perioada scursă pentru ziua curentă. — = fără date; 0 = consum zero observat.","Bars show observed energy, not estimates of complete days. Today's coverage refers to elapsed time. — = missing data; 0 = observed zero consumption."),"muted"));
    return detail;
  }

  alertSettings(entry) {
    const box=this.node("section",undefined,"card");
    box.append(this.node("h2",this.t("Notificări locale","Local notifications")));
    box.append(this.node("p",this.t("Opțional: notificări persistente în HA pentru senzori de cameră indisponibili și trecerea la analiza eligibilă după colectare/stabilizare. Nu sunt notificări push și nu înlocuiesc alarmele de siguranță.","Optional persistent HA notifications for unavailable room sensors and transition to eligible advice after collection/settling. Not push notifications or safety alarms."),"muted"));
    const label=this.node("label",this.t("Activează notificările","Enable notifications")),flag=this.node("input");
    flag.type="checkbox";flag.checked=entry.local_alerts===true;label.prepend(flag);box.append(label);
    const save=this.node("button",this.t("Salvează notificările","Save notifications"));save.type="button";box.append(save);
    const status=this.node("p",undefined,"muted");box.append(status);
    save.addEventListener("click",async()=>{
      if(this.busy||this.setupBusy||this.journalSaving)return;
      this.journalSaving=true;save.disabled=true;flag.disabled=true;
      try{
        const r=await this._hass.callWS({type:"hyundai_controller_thermelyvo/local_alerts",entry_id:entry.entry_id,
            revision:entry.revision,previous:entry.local_alerts===true,enabled:flag.checked});
        entry.local_alerts=r.enabled;flag.checked=r.enabled;
        status.textContent=this.t("Setare salvată.","Setting saved.");
      }catch(e){status.textContent=this.t("Salvarea nu a fost confirmată. Actualizează pagina.","Save not confirmed. Refresh the page.");}
      finally{this.journalSaving=false;save.disabled=false;flag.disabled=false;}
    });
    return box;
  }

  areaMetrics(entry) {
    const rows=entry.area_metrics||{};
    if(!Object.keys(rows).length)return this.node("div");
    const box=this.node("section",undefined,"card");
    box.append(this.node("h2",this.t("Indicatori pe m²","Per-area metrics")));
    for(const s of entry.topology.sources){
      const r=rows[s.id];if(!r)continue;
      box.append(this.node("h3",s.name));
      if(!Number.isFinite(r.area_m2)||r.area_m2<=0){box.append(this.node("p",this.t("Completează suprafețele camerelor și legăturile circuitelor/zonelor.","Complete room areas and circuit/zone mappings."),"muted"));continue;}
      box.append(this.node("small",this.t("Suprafață deservită configurată acum: ","Currently configured served area: ")+r.area_m2.toFixed(2)+" m²","muted"));
      const g=this.node("div",undefined,"grid");
      const fmt=(v,u)=>Number.isFinite(v)?v.toFixed(2)+" "+u:"—";
      g.append(this.card(this.t("Putere termică măsurată","Measured heat power"),fmt(r.thermal_measured_w_m2,"W/m²")),
        this.card(this.t("Putere termică estimată","Estimated heat power"),fmt(r.thermal_calculated_w_m2,"W/m²")),
        this.card(this.t("Putere electrică","Electric power"),fmt(r.electrical_w_m2,"W/m²")));
      for(const [k,ro,en] of [["daily","Astăzi","Today"],["monthly","Luna curentă","This month"],["annual","Anul curent","This year"]]){
        const v=r.periods?.[k];if(!v)continue;
        const card=this.card(this.t(ro,en),fmt(v.electric_kwh_m2,"kWh/m²"));
        card.append(this.node("small",this.t("Acoperire electrică: ","Electric coverage: ")+(Number.isFinite(v.coverage)?(v.coverage*100).toFixed(1)+"%":"—"),"muted"));g.append(card);
      }
      box.append(g);
    }
    box.append(this.node("p",this.t("Raportare la suprafața configurată acum, nu necesar termic de proiectare sau certificat energetic. În hibrid aceeași suprafață poate apărea la mai multe surse; nu aduna suprafețele sau indicatorii. Consum observat, fără extrapolare.","Normalized by currently configured area, not design heat load or energy certification. In hybrid systems the same area may appear for several sources; do not sum areas or indicators. Observed consumption, no extrapolation."),"muted"));return box;
  }

  energyHistory(entry) {
    const history=entry.energy_history||{};
    const box=this.node("section",undefined,"card");
    if(!Object.keys(history).length)return this.node("div");
    box.append(this.node("h2",this.t("Istoric consum electric","Electricity consumption history")));
    if(entry.energy_save_failed)box.append(this.node("p",this.t("Salvarea istoricului energetic a eșuat.","Energy history save failed."),"status-warm"));
    const names={daily:this.t("Astăzi","Today"),weekly:this.t("Săptămâna curentă","This week"),monthly:this.t("Luna curentă","This month"),annual:this.t("Anul curent","This year")};
    for(const source of entry.topology.sources||[]){
      const periods=history[source.id];
      if(!periods)continue;
      box.append(this.node("h3",source.name));
      if(periods.daily?.status==="shared_meter"){
        box.append(this.node("p",this.t("Contor comun mai multor surse: consumul individual nu poate fi atribuit.","Meter shared by multiple sources: individual consumption cannot be attributed."),"status-warm"));
        continue;
      }
      const grid=this.node("div",undefined,"grid");
      for(const key of Object.keys(names)){
        const row=periods[key];
        if(!row)continue;
        const value=row.electric_kwh==null?"—":row.electric_kwh.toFixed(2)+" kWh";
        const card=this.card(names[key],value);
        card.append(this.node("small",this.t("Acoperire: ","Coverage: ")+(row.coverage==null?"—":(100*row.coverage).toFixed(1)+"%"),"muted"));
        if(row.current_tariff_cost){
          const c=row.current_tariff_cost;
          card.append(this.node("small",this.t("Estimare la tariful actual: ","Estimate at current tariff: ")+c.amount.toFixed(2)+" "+c.currency,"muted"));
        }
        if(source.source_type==="heat_pump"){
          for(const mode of ["heating","cooling"]){
            const m=row.modes?.[mode];
            if(!m||!m.seconds)continue;
            const label=mode==="heating"?this.t("Încălzire","Heating"):this.t("Răcire","Cooling");
            const ratio=m.cop==null?"—":m.cop.toFixed(2);
            card.append(this.node("small",label+" · "+this.t("Raport parțial Q/E: ","Partial Q/E ratio: ")+ratio,"muted"),
              this.node("small",this.t("Energie termică estimată / electrică asociată: ","Estimated heat / matched electricity: ")+m.thermal_kwh.toFixed(2)+" / "+m.electric_kwh.toFixed(2)+" kWh","muted"),
              this.node("small",this.t("Acoperire din perioada calendaristică: ","Share of calendar period: ")+(100*m.coverage).toFixed(1)+"%","muted"));
          }
        }
        grid.append(card);
      }
      box.append(grid,this.dailyEnergyChart(entry,source));
    }
    box.append(this.node("p",this.t("Doar consumul observat din contorul configurat. Golurile nu sunt estimate. Totalurile folosesc calendarul local și alocarea aproximativă la intervale de 5 minute; după schimbarea contorului se afișează segmentul curent. Raportul Q/E utilizează numai configurația de măsurare confirmată curentă. Raportul Q/E folosește numai intervalele asociate și căldura estimată din puterea termică. Exclude ACM, standby, tranzițiile și degivrarea raportată separat; nu reprezintă COP-ul integral al perioadei.","Only observed consumption from the configured meter. Gaps are not estimated. Totals use local calendar dates and approximate five-minute allocation; after meter replacement the current segment is shown. Q/E uses only the current confirmed measurement configuration. The Q/E ratio uses matched intervals and heat estimated from thermal power. DHW, standby, transitions and separately reported defrost are excluded; this is not the full-period COP."),"muted"));
    return box;
  }

  hybridCost(entry) {
    const pairs=entry.hybrid_pairs||[];
    if(!pairs.length)return this.node("div");
    const box=this.node("section",undefined,"card");
    box.append(this.node("h2",this.t("Costuri sistem hibrid","Hybrid system costs")));
    box.append(this.node("small",this.t("Compară costul variabil pentru 1 kWh termic util, fără a comanda echipamentele. Valorile sunt ipoteze, nu facturi sau măsurători ale randamentului.","Compare variable cost for 1 useful thermal kWh, without controlling equipment. Values are assumptions, not bills or efficiency measurements."),"muted"));
    const observed=this.node("details",undefined,"journal");
    observed.append(this.node("summary",this.t("Cost observat PDC (date parțiale)","Observed heat pump cost (partial data)")));
    const hpIds=[...new Set(pairs.map(p=>p.heat_pump_id))];
    for(const id of hpIds){
      const hp=entry.topology.sources.find(s=>s.id===id),r=entry.hybrid_observed?.[id]?.monthly;
      observed.append(this.node("strong",hp.name+" · "+this.t("Luna curentă","This month")));
      if(!r){observed.append(this.node("p",this.t("Nu există încă intervale eligibile de încălzire cu energie asociată.","No eligible matched heating intervals yet."),"muted"));continue;}
      const g=this.node("div",undefined,"grid");
      g.append(this.card(this.t("Raport Q/E parțial","Partial Q/E ratio"),r.cop.toFixed(2)),
        this.card(this.t("Cost la tariful actual","Cost at current tariff"),r.cost_per_kwh_heat==null?"—":r.cost_per_kwh_heat.toFixed(3)+" "+r.currency+"/kWh"),
        this.card(this.t("Acoperire calendaristică","Calendar coverage"),(r.coverage*100).toFixed(1)+"%"));
      observed.append(g,this.node("small",r.thermal_kwh.toFixed(2)+" kWh "+this.t("termic","heat")+" / "+r.electric_kwh.toFixed(2)+" kWh "+this.t("electric asociat","matched electricity"),"muted"));
    }
    observed.append(this.node("p",this.t("Numai intervalele eligibile de încălzire. Nu reprezintă COP integral, factură sau comparație măsurată cu centrala; nu se adună la consumul total.","Eligible heating intervals only. Not a full-period COP, bill or measured boiler comparison; do not add to total energy."),"muted"));box.append(observed);
    const detail=this.node("details",undefined,"journal");detail.append(this.node("summary",this.t("Calculator cost PDC / centrală","Heat pump / boiler cost calculator")));
    const form=this.node("form",undefined,"balance-form");detail.append(form);box.append(detail);
    const sources=new Map(entry.topology.sources.map(s=>[s.id,s]));
    const field=(caption,type,options)=>{const label=this.node("label",caption),v=this.node(type==="select"?"select":"input");v.setAttribute("aria-label",caption);if(type==="select"){for(const [k,n] of options)v.append(new Option(n,k));}else{v.type="number";v.step="any";v.min="0";}v.required=true;label.append(v);form.append(label);return v;};
    const pair=field(this.t("Echipamente comparate","Compared equipment"),"select",pairs.map((p,i)=>[String(i),sources.get(p.heat_pump_id).name+" / "+sources.get(p.fuel_source_id).name]));
    const currency=field(this.t("Monedă comună","Common currency"),"select",[["",this.t("Alege","Choose")],["RON","Lei (RON)"],["EUR","Euro (EUR)"]]);
    const electric=field(this.t("Preț electricitate / kWh","Electricity price / kWh"),"number");
    const cop=field(this.t("COP estimat PDC","Assumed heat pump COP"),"number");cop.min=".1";cop.max="20";
    const tariff=field(this.t("Preț combustibil / unitate","Fuel price / unit"),"number");
    const unit=field(this.t("Unitate combustibil","Fuel unit"),"select",[["kWh","kWh"],["m3","m³"],["L","L"],["kg","kg"]]);
    const conversion=field(this.t("Energie combustibil (kWh/unitate)","Fuel energy (kWh/unit)"),"number");
    const basis=field(this.t("Baza energiei și randamentului","Energy and efficiency basis"),"select",[["",this.t("Alege aceeași bază","Choose the same basis")],["HHV",this.t("PCS (superioară)","HHV (gross)")],["LHV",this.t("PCI (inferioară)","LHV (net)")]]);
    const eta=field(this.t("Randament centrală (%)","Boiler efficiency (%)"),"number");eta.min=".1";eta.max="120";
    const aux=field(this.t("Electricitate auxiliară (kWh electric/kWh termic)","Auxiliary electricity (electric kWh/thermal kWh)"),"number");aux.max="10";
    form.append(this.node("small",this.t("Folosește prețurile variabile în aceeași monedă și puterea calorifică de pe factură sau fișa combustibilului. Introdu 0 la consum auxiliar numai dacă îl excluzi explicit din scenariu. Nu convertim automat moneda.","Use variable prices in the same currency and fuel calorific value from the bill or fuel sheet. Enter 0 auxiliary consumption only if explicitly excluding it from the scenario. No automatic currency conversion."),"muted"));
    const btn=this.node("button",this.t("Compară costurile","Compare costs"));btn.type="submit";form.append(btn);
    const output=this.node("div");detail.append(output);
    const updateUnit=()=>{conversion.disabled=unit.value==="kWh";if(conversion.disabled)conversion.value="1";else conversion.value="";};
    const prefill=()=>{
      const p=pairs[Number(pair.value)],hp=sources.get(p.heat_pump_id),boiler=sources.get(p.fuel_source_id),f=boiler.fuel||{};
      currency.value=hp.currency===f.currency&&["RON","EUR"].includes(hp.currency)?hp.currency:"";
      electric.value=currency.value?hp.tariff??"":"";
      cop.value=hp.scenario_cop??"";tariff.value=currency.value?f.tariff??"":"";
      unit.value=["kWh","m3","L","kg"].includes(f.billing_unit)?f.billing_unit:"kWh";updateUnit();
      if(unit.value!=="kWh")conversion.value=f.billing_kwh_per_unit??"";
      basis.value=["HHV","LHV"].includes(f.basis)?f.basis:"";
      eta.value=f.efficiency_percent??"";aux.value=f.auxiliary_kwh_per_heat_kwh??"";
      output.replaceChildren();
    };
    pair.addEventListener("change",prefill);unit.addEventListener("change",updateUnit);prefill();
    let requestId=0;
    form.addEventListener("input",()=>{requestId++;output.replaceChildren();});
    form.addEventListener("submit",async e=>{
      e.preventDefault();const p=pairs[Number(pair.value)],id=++requestId;
      btn.disabled=true;output.replaceChildren(this.node("p",this.t("Calcul…","Calculating…")));
      try{
        const r=await this._hass.callWS({type:"hyundai_controller_thermelyvo/hybrid_cost",entry_id:entry.entry_id,revision:entry.revision,heat_pump_id:p.heat_pump_id,fuel_source_id:p.fuel_source_id,
          fields:{electric_tariff:Number(electric.value),currency:currency.value,cop:Number(cop.value),fuel_tariff:Number(tariff.value),fuel_unit:unit.value,fuel_kwh_per_unit:Number(conversion.value),basis:basis.value,efficiency_percent:Number(eta.value),auxiliary_kwh_per_heat_kwh:Number(aux.value)}});
        if(id!==requestId||!box.isConnected)return;
        const grid=this.node("div",undefined,"grid"),fmt=v=>v==null?"—":v.toFixed(3)+" "+r.currency+"/kWh";
        grid.append(this.card(sources.get(p.heat_pump_id).name,fmt(r.hp_per_kwh_heat)),this.card(sources.get(p.fuel_source_id).name,fmt(r.fuel_per_kwh_heat)),
          this.card(this.t("COP de egalitate","Break-even COP"),r.break_even_cop==null?"—":r.break_even_cop.toFixed(2)));
        const lower=r.lower_cost==="equal"?this.t("Costuri egale în scenariu","Equal scenario costs"):(r.lower_cost==="heat_pump"?sources.get(p.heat_pump_id).name:sources.get(p.fuel_source_id).name)+" · "+this.t("cost variabil mai mic în scenariu","lower scenario variable cost");
        output.replaceChildren(grid,this.node("strong",lower),this.node("small",this.t("Nu este o temperatură de comutare. Nu include costuri fixe sau pierderi neintroduse.","Not a switching temperature. Fixed costs and undeclared losses are excluded."),"muted"));
      }catch(error){if(id===requestId)output.replaceChildren(this.node("p",this.t("Verifică valorile, baza calorifică și configurația.","Check values, calorific basis and configuration."),"status-warm"));}
      finally{btn.disabled=false;}
    });
    return box;
  }

  fuelEconomics(entry) {
    const history=entry.fuel_history||{}, econ=entry.economics||{}, sources=entry.topology.sources||[];
    const box=this.node("section",undefined,"card");
    if(!sources.some(s=>s.fuel||s.raw_fuel_meter||s.scenario_cop!=null)&&!(econ.comparisons||[]).length)return this.node("div");
    box.append(this.node("h2",this.t("Combustibil și cost termic","Fuel and heat cost")));
    if(entry.fuel_save_failed)box.append(this.node("p",this.t("Salvarea istoricului combustibilului a eșuat.","Fuel history save failed."),"status-warm"));
    const periods={daily:this.t("Astăzi","Today"),weekly:this.t("Săptămâna curentă","This week"),monthly:this.t("Luna curentă","This month"),annual:this.t("Anul curent","This year")};
    for(const s of sources){
      const modeled=econ.modeled?.[s.id], rows=history[s.id];
      if(!s.fuel&&!s.raw_fuel_meter&&!modeled)continue;
      box.append(this.node("h3",s.name));
      if(s.fuel)box.append(this.node("p",this.t("Tarif combustibil: ","Fuel tariff: ")+s.fuel.tariff+" "+s.fuel.currency+"/"+s.fuel.billing_unit+" · "+s.fuel.basis));
      if(modeled)box.append(this.node("p",this.t("Scenariu estimat: ","Estimated scenario: ")+modeled.amount.toFixed(3)+" "+modeled.currency+"/kWh "+this.t("termic util","useful heat")+(modeled.complete?"":" · "+this.t("electricitate auxiliară necuantificată","auxiliary electricity unknown"))));
      if(rows){
        if(rows.daily?.status==="shared_meter"){box.append(this.node("p",this.t("Contor comun: atribuirea consumului este blocată.","Shared meter: consumption attribution blocked."),"status-warm"));continue;}
        const grid=this.node("div",undefined,"grid");
        for(const [key,label] of Object.entries(periods)){
          const r=rows[key];if(!r)continue;
          const val=r.raw_unit?(r.raw_quantity==null?"—":r.raw_quantity.toFixed(3)+" "+(r.raw_unit==="m3"?"m³":r.raw_unit)):(r.fuel_kwh==null?"—":r.fuel_kwh.toFixed(2)+" kWh "+this.t("intrare","input"));
          const card=this.card(label,val);
          if(r.raw_unit){
            card.append(this.node("small",this.t("Diferențe de index după data raportării: ","Counter differences by report date: ")+(r.raw_report_count||0),"muted"));
            if(r.raw_cross_date_count)card.append(this.node("small",this.t("Include diferențe care traversează miezul nopții; nu este consumul exact al zilei.","Includes differences spanning midnight; not exact daily consumption."),"muted"));
          }else card.append(this.node("small",this.t("Acoperire: ","Coverage: ")+(r.coverage==null?"—":(100*r.coverage).toFixed(1)+"%"),"muted"));
          if(r.current_tariff_cost){const c=r.current_tariff_cost;card.append(this.node("small",c.quantity.toFixed(3)+" "+c.unit+" · "+c.amount.toFixed(2)+" "+c.currency+" ("+this.t("tarif actual","current tariff")+")","muted"));}
          grid.append(card);
        }
        box.append(grid);
      }
    }
    for(const r of econ.comparisons||[]){
      const hp=sources.find(s=>s.id===r.heat_pump_id),fuel=sources.find(s=>s.id===r.fuel_source_id);
      box.append(this.node("p",(hp?.name||"")+" / "+(fuel?.name||"")+" · "+this.t("COP de egalitate economică: ","Break-even COP: ")+r.break_even_cop.toFixed(2)));
    }
    for(const z of entry.topology.zones||[]){
      if(z.source_strategy)box.append(this.node("small",z.name+" · "+this.t("Strategie declarată: ","Declared strategy: ")+z.source_strategy+(z.declared_switch_c==null?"":" · "+z.declared_switch_c+" °C"),"muted"));
    }
    box.append(this.node("p",this.t("Costurile combustibilului și electricității sunt separate, nu totaluri de factură. Scenariile nu reprezintă măsurători ale randamentului. COP-ul de egalitate nu este temperatura de comutare; integrarea nu comandă sursele.","Fuel and electricity costs are separate, not bill totals. Scenarios are not efficiency measurements. Break-even COP is not a switching temperature; the integration does not control sources."),"muted"));
    return box;
  }

  weeklyReport(entry) {
    const box=this.node("details",undefined,"card journal");
    box.append(this.node("summary",this.t("Raport săptămânal","Weekly report")));
    box.append(this.node("p",this.t("Ultimele șapte zile calendaristice încheiate în fusul Home Assistant. Confortul este raportat la țintele și toleranțele configurației actuale, numai pentru date eligibile. Nu se completează golurile.","Last seven completed calendar dates in the Home Assistant time zone. Comfort is assessed against current targets and tolerances using eligible data only. Gaps are not filled."),"muted"));
    const button=this.node("button",this.t("Actualizează raportul","Refresh report"));button.type="button";
    const output=this.node("div");box.append(button,output);
    const fmt=(v,u="")=>Number.isFinite(v)?v.toFixed(2)+u:"—";
    const pct=v=>Number.isFinite(v)?(100*v).toFixed(1)+"%":"—";
    const build=async()=>{
      if(button.disabled||this.busy||this.setupBusy||this.journalSaving)return;
      button.disabled=true;this.journalSaving=true;
      output.replaceChildren(this.node("p",this.t("Se calculează…","Calculating…")));
      try{
        const r=await this._hass.callWS({type:"hyundai_controller_thermelyvo/weekly_report",entry_id:entry.entry_id,mode:this.displayMode});
        if(!box.isConnected)return;
        output.replaceChildren(this.node("strong",r.first+" — "+r.last+" · "+r.timezone));
        if(Object.values(r.storage_warnings||{}).some(Boolean))output.append(this.node("p",this.t("Există erori de salvare; categoria afectată este omisă.","Storage errors exist; affected categories are omitted."),"status-warm"));
        output.append(this.node("h3",this.t("Confort pe camere","Room comfort")));
        for(const room of entry.topology.rooms){
          const x=r.rooms?.[room.id]||{};
          const row=this.node("div",undefined,"journal-record");
          row.append(this.node("strong",room.name),this.node("small",this.t("Medie / min / max: ","Mean / min / max: ")+[x.mean_c,x.min_c,x.max_c].map(v=>fmt(v,"°C")).join(" / ")),
            this.node("small",this.t("În toleranță din citirile valide: ","Within tolerance of valid samples: ")+pct(x.within_observed)+" · "+this.t("Acoperire: ","Coverage: ")+pct(x.coverage)));
          output.append(row);
        }
        output.append(this.node("p",this.t("Exterior mediu: ","Mean outdoors: ")+fmt(r.outdoor?.mean_c,"°C")+" · "+this.t("Acoperire: ","Coverage: ")+pct(r.outdoor?.coverage),"muted"));
        output.append(this.node("h3",this.t("Energie pe surse","Energy by source")));
        for(const source of entry.topology.sources){
          const e=r.electricity?.[source.id]?.week,f=r.fuel?.[source.id]?.week;
          const row=this.node("div",undefined,"journal-record");row.append(this.node("strong",source.name));
          row.append(this.node("small",this.t("Electricitate observată: ","Observed electricity: ")+fmt(e?.electric_kwh," kWh")+" · "+this.t("Acoperire: ","Coverage: ")+pct(e?.coverage)));
          const cost=e?.current_tariff_cost;
          if(cost)row.append(this.node("small",this.t("Estimare la tariful actual: ","Estimate at current tariff: ")+fmt(cost.amount," "+cost.currency)));
          const m=e?.modes?.[r.mode];
          if(m&&Number.isFinite(m.cop))row.append(this.node("small",this.t("Raport termic/electric asociat (parțial): ","Matched thermal/electric ratio (partial): ")+fmt(m.cop)+" · "+this.t("Acoperire: ","Coverage: ")+pct(m.coverage)));
          if(f){
            if(f.raw_unit)row.append(this.node("small",this.t("Diferențe la data raportării contorului: ","Counter differences by report date: ")+fmt(f.raw_quantity," "+f.raw_unit)+" · "+this.t("Nu este consum exact al săptămânii.","Not exact weekly consumption.")));
            else row.append(this.node("small",this.t("Combustibil observat: ","Observed fuel input: ")+fmt(f.fuel_kwh," kWh")+" · "+this.t("Acoperire: ","Coverage: ")+pct(f.coverage)));
            if(f.current_tariff_cost)row.append(this.node("small",this.t("Estimare combustibil la tariful actual: ","Fuel estimate at current tariff: ")+fmt(f.current_tariff_cost.amount," "+f.current_tariff_cost.currency)));
          }
          output.append(row);
        }
        output.append(this.node("h3",this.t("Înregistrări manuale după data înscrisă","Manual records by entry date")));
        const manual=r.manual_records||[];
        if(!manual.length)output.append(this.node("p",this.t("Nicio înregistrare.","No records."),"muted"));
        for(const x of manual){
          const row=this.node("div",undefined,"journal-record");row.append(this.node("strong",x.date+" · "+x.fuel+" · "+(x.kind==="purchase"?this.t("Alimentare","Purchase"):this.t("Consum","Consumption"))),
            this.node("small",(x.source_name||this.t("Fără sursă asociată","Unassigned source"))+" · "+fmt(x.quantity," "+(x.unit||""))+" · "+fmt(x.cost," "+(x.currency||""))));
          if(x.period_start)row.append(this.node("small",x.period_start+" — "+x.period_end));
          output.append(row);
        }
        output.append(this.node("p",this.t("Înregistrările manuale și contoarele nu se însumează. Raportul parțial Q/E nu este COP integral. Estimările nu sunt facturi.","Manual entries and meters are not summed. Partial Q/E is not full-period COP. Estimates are not bills."),"muted"));
      }catch(e){if(box.isConnected)output.replaceChildren(this.node("p",this.t("Raport indisponibil. Încearcă din nou.","Report unavailable. Try again."),"muted"));}
      finally{this.journalSaving=false;button.disabled=false;}
    };
    button.addEventListener("click",build);box.addEventListener("toggle",()=>{if(box.open&&!output.children.length)build();});
    return box;
  }

  configurationBackup(entry) {
    const box=this.node("details",undefined,"card journal");box.append(this.node("summary",this.t("Backup și restaurare configurație","Configuration backup and restore")));
    box.append(this.node("p",this.t("Exportă configurația completă a topologiei (fără istoric). Restaurarea locală permite numai setări compatibile ale aceleiași instalări, cu aceleași ID-uri, asocieri și senzori. Pentru reinstalare, structură schimbată sau istoric folosește backup-ul complet HA.","Export the complete topology configuration (without history). Local restore allows only compatible settings of the same installation, IDs, mappings and sensors. For reinstall, changed structure or history use a full HA backup."),"muted"));
    const download=this.node("button",this.t("Pregătește backup configurație","Prepare configuration backup"));download.type="button";
    const links=this.node("div"),status=this.node("p",undefined,"muted");status.setAttribute("role","status");
    const file=this.node("input");file.type="file";file.accept=".json,application/json";file.setAttribute("aria-label",this.t("Fișier configurație","Configuration file"));
    const preview=this.node("button",this.t("Verifică fișierul","Review file"));preview.type="button";
    const changes=this.node("div"),apply=this.node("button",this.t("Restaurează setările verificate","Restore reviewed settings"));apply.type="button";apply.disabled=true;
    box.append(download,links,file,preview,changes,apply,status);
    let checked=null;
    const invalidate=()=>{checked=null;apply.disabled=true;changes.replaceChildren();};
    file.addEventListener("change",invalidate);
    const perform=async(fn)=>{
      if(this.busy||this.setupBusy||this.journalSaving)return;
      this.journalSaving=true;download.disabled=true;preview.disabled=true;file.disabled=true;apply.disabled=true;
      try{await fn();}catch(e){invalidate();status.textContent=this.t("Operație neconfirmată: ","Operation not confirmed: ")+String(e?.message||"");}
      finally{this.journalSaving=false;download.disabled=false;preview.disabled=false;file.disabled=false;apply.disabled=!checked;}
    };
    const ws=fields=>this._hass.callWS({type:"hyundai_controller_thermelyvo/configuration_backup",entry_id:entry.entry_id,revision:entry.revision,...fields});
    download.addEventListener("click",()=>perform(async()=>{
      const f=await ws({action:"export"});
      for(const link of links.querySelectorAll("a")){URL.revokeObjectURL(link.href);this.exportUrls.delete(link.href);}
      const url=URL.createObjectURL(new Blob([f.content],{type:"application/json"}));this.exportUrls.add(url);
      const a=this.node("a",this.t("Descarcă backup configurație","Download configuration backup"),"action");a.href=url;a.download=f.filename;links.replaceChildren(a);
      status.textContent=this.t("Fișier pregătit; păstrează-l local, conține ID-uri private.","File ready; keep it private, it contains private IDs.");
    }));
    preview.addEventListener("click",()=>perform(async()=>{
      invalidate();const selected=file.files?.[0];if(!selected||selected.size>262144)throw new Error(this.t("Alege un JSON de cel mult 256 KiB.","Choose a JSON up to 256 KiB."));
      const content=await selected.text(),r=await ws({action:"preview",content});
      changes.append(this.node("strong",r.count+" "+this.t("modificări compatibile","compatible changes")));
      for(const x of r.changes.slice(0,100))changes.append(this.node("p",x.collection+" / "+(x.id||"")+" / "+x.field+": "+JSON.stringify(x.before)+" → "+JSON.stringify(x.after),"muted"));
      if(r.count>100)changes.append(this.node("p",this.t("Prea multe modificări pentru revizuire în panou. Restaurarea este blocată.","Too many changes for panel review. Restore is blocked.")));
      if(r.count>0&&r.count<=100)checked={content,token:r.token};
      status.textContent=this.t("Verificare finalizată. Nicio setare modificată.","Review complete. No setting changed.");
    }));
    apply.addEventListener("click",()=>{
      if(!checked||!window.confirm(this.t("Ai păstrat un backup actual și confirmi restaurarea setărilor afișate?","Have you kept a current backup and confirm restoring the displayed settings?")))return;
      perform(async()=>{await ws({action:"restore",...checked,confirmed:true});invalidate();status.textContent=this.t("Setări restaurate. Reîncarcă panoul pentru a vedea configurația actuală.","Settings restored. Refresh the panel to see current configuration.");await this.refresh();});
    });
    return box;
  }

  exportData(entry) {
    const box=this.node("details",undefined,"card journal");
    box.append(this.node("summary",this.t("Export date","Export data")));
    box.append(this.node("p",this.t("Fișierele includ date private despre instalație. Exportul JSON este o arhivă de analiză, nu un backup restaurabil. În CSV, energia asociată este un subset al consumului total; nu aduna aceste rânduri.","Files include private installation information. JSON is an analysis archive, not a restorable backup. Matched energy in CSV is a subset of total consumption; do not add these rows together."),"muted"));
    box.append(this.node("p",this.t("Backup restaurabil: deschide Settings → System → Backups în Home Assistant și include setările Home Assistant. Restaurarea poate înlocui și alte setări ale sistemului; efectueaz-o numai după verificarea conținutului și păstrarea unui backup actual.","Restorable backup: open Settings → System → Backups in Home Assistant and include Home Assistant settings. Restoration may replace other system settings; restore only after reviewing the contents and keeping a current backup."),"muted"));
    const select=this.node("select");
    for(const [value,ro,en] of [
      ["json","Arhivă JSON","JSON archive"],["temperatures","Temperaturi CSV","Temperatures CSV"],
      ["energy","Energie CSV","Energy CSV"],["fuel","Combustibil CSV","Fuel CSV"],["hydraulics","Debite CSV","Hydraulics CSV"],
      ["profiles","Profiluri CSV","Profiles CSV"],["observations","Observații CSV","Observations CSV"],
      ["comparisons","Comparații CSV","Comparisons CSV"],["manual_energy","Consum manual CSV","Manual consumption CSV"],["defrost","Degivrări CSV","Defrost CSV"],
      ["modes","Regimuri CSV","Modes CSV"],["daily_temperatures","Temperaturi zilnice CSV","Daily temperatures CSV"],["interventions","Intervenții CSV","Building interventions CSV"]
    ])select.append(new Option(this.t(ro,en),value));
    const label=this.node("label",this.t("Format și categorie","Format and category"));label.append(select);
    const button=this.node("button",this.t("Pregătește exportul","Prepare export"));button.type="button";
    const status=this.node("p","");status.setAttribute("role","status");
    const result=this.node("div");
    box.append(label,button,status,result);
    const clear=()=>{
      for(const link of result.querySelectorAll("a[data-export-url]")){
        URL.revokeObjectURL(link.href);this.exportUrls.delete(link.href);
      }
      result.replaceChildren();status.textContent="";
    };
    select.addEventListener("change",clear);
    button.addEventListener("click",async()=>{
      if(!this._hass||this.busy||this.journalSaving)return;
      clear();this.journalSaving=true;button.disabled=true;select.disabled=true;
      try{
        const selection=select.value;
        const file=await this._hass.callWS({type:"hyundai_controller_thermelyvo/export_data",entry_id:entry.entry_id,
          format:selection==="json"?"json":"csv",...(selection==="json"?{}:{section:selection})});
        if(!box.isConnected)return;
        const url=URL.createObjectURL(new Blob([file.content],{type:file.mime+";charset=utf-8"}));
        this.exportUrls.add(url);
        const link=this.node("a",this.t("Descarcă fișierul","Download file"),"action");
        link.href=url;link.download=file.filename;link.dataset.exportUrl="true";result.append(link);
        const warnings=Object.values(file.storage_status||{}).some(v=>v===true||(typeof v==="number"&&v>0));
        status.textContent=warnings?this.t("Export pregătit. Există salvări eșuate sau evenimente nesalvate excluse.","Export ready. Failed saves or excluded pending events exist."):this.t("Export pregătit.","Export ready.");
      }catch(error){
        if(box.isConnected)status.textContent=this.t("Exportul a eșuat. Dacă fișierul depășește 4 MiB, încearcă o categorie CSV.","Export failed. If the file exceeds 4 MiB, try a CSV category.")+" ("+String(error?.message||"")+")";
      }finally{this.journalSaving=false;button.disabled=false;select.disabled=false;}
    });
    return box;
  }

  clearExportUrls() {
    for(const url of this.exportUrls)URL.revokeObjectURL(url);
    this.exportUrls.clear();
  }

  buildingReports(entry) {
    const box=this.node("section",undefined,"card");
    box.append(this.node("h2",this.t("Rapoarte comparative ale clădirii","Building comparison reports")));
    const data=entry.building_reports||{};
    const observations=data.observations||[];
    const format=v=>Number.isFinite(v)?v.toFixed(2):"—";
    const when=v=>new Date(v*1000).toLocaleString();
    const input=(form,label,type,required=true)=>{
      const l=this.node("label",label), i=this.node("input");
      i.type=type;i.required=required;
      if(type==="number"){i.min="0";i.step="any";}
      if(type==="datetime-local")i.step="300";
      if(type==="text")i.maxLength=120;
      l.append(i);form.append(l);return i;
    };
    const check=(form,label)=>{
      const l=this.node("label"),i=this.node("input");
      i.type="checkbox";i.required=true;l.append(i,document.createTextNode(" "+label));form.append(l);return i;
    };
    const notes=form=>{
      const l=this.node("label",this.t("Observații","Notes")),i=this.node("textarea");
      i.maxLength=2000;l.append(i);form.append(l);return i;
    };
    const submit=(form,label,request)=>{
      const button=this.node("button",label);button.type="submit";
      const message=this.node("p","");message.setAttribute("role","status");form.append(button,message);
      form.addEventListener("submit",async ev=>{
        ev.preventDefault();
        if(this.journalSaving||this.busy||!this._hass)return;
        this.journalSaving=true;button.disabled=true;
        try{await this._hass.callWS({entry_id:entry.entry_id,...request()});}
        catch(error){
          message.textContent=this.t("Salvarea nu a fost confirmată. Verifică datele și lista înainte de reîncercare.","Save not confirmed. Check input and list before retrying.")+" ("+String(error?.message||"")+")";
          return;
        }finally{this.journalSaving=false;button.disabled=false;}
        await this.refresh();
      });
    };
    const seconds=i=>new Date(i.value).getTime()/1000;
    const interventions=data.interventions||[];
    const categories={wall:this.t("Izolație pereți","Wall insulation"),roof:this.t("Izolație tavan/acoperiș","Roof insulation"),floor:this.t("Izolație pardoseală","Floor insulation"),windows:this.t("Ferestre","Windows"),airtightness:this.t("Etanșare","Airtightness"),heating:this.t("Modificare încălzire","Heating change"),other:this.t("Altele","Other")};
    const works=this.node("details",undefined,"journal");works.append(this.node("summary",this.t("Jurnal intervenții clădire","Building intervention journal")+" · "+interventions.length));
    for(const i of interventions.slice().reverse()){const row=this.node("div",undefined,"journal-record");row.append(this.node("strong",i.name),this.node("small",(categories[i.kind]||i.kind)+" · "+when(i.start)+" — "+when(i.end)));if(i.note)row.append(this.node("p",i.note));works.append(row);}
    const wf=this.node("form"),wn=input(wf,this.t("Denumire lucrare","Work name"),"text");
    const wk=this.setupField(wf,this.t("Tip intervenție","Intervention type"),"select","wall",Object.entries(categories));wk.setAttribute("aria-label",this.t("Tip intervenție","Intervention type"));
    const ws=input(wf,this.t("Începere lucrare","Work started"),"datetime-local"),we=input(wf,this.t("Finalizare lucrare","Work completed"),"datetime-local");ws.step=60;we.step=60;
    const wnote=notes(wf);submit(wf,this.t("Înregistrează intervenția","Record intervention"),()=>({type:"hyundai_controller_thermelyvo/intervention_add",fields:{name:wn.value,kind:wk.value,start:seconds(ws),end:seconds(we),note:wnote.value}}));
    works.append(wf,this.node("p",this.t("Înregistrează lucrarea după finalizare; pentru comparație alege perioade complet înainte și după lucrări. Jurnalul nu schimbă automat izolația configurată.","Record completed work; select periods wholly before and after the work. The journal does not automatically change configured insulation."),"muted"));box.append(works);
    box.append(this.node("p",this.t("Perioade de 24 h–7 zile, cu date complete. Datele și orele sunt în fusul orar al browserului. Energia termică netă se introduce manual dintr-o măsurare verificată, inclusiv pierderile la degivrare; nu utiliza raportul Q/E parțial. Limita de măsurare trebuie să fie aceeași înainte și după.","Periods of 24 h–7 days with complete data. Dates and times use the browser time zone. Enter reviewed measured net heat manually, including defrost losses; do not use partial Q/E. Use the same measurement boundary before and after."),"muted"));
    for(const o of observations.slice().reverse()){
      const row=this.node("div",undefined,"journal-record");
      row.append(this.node("strong",o.name),this.node("small",when(o.start)+" — "+when(o.end)),
        this.node("small",this.t("Necesar aparent: ","Apparent heat input: ")+format(o.apparent_w_per_k)+" W/K · "+format(o.thermal_kwh)+" kWh"),
        this.node("small",this.t("Limită măsurare: ","Measurement boundary: ")+o.boundary_id));
      if(o.note)row.append(this.node("p",o.note));box.append(row);
    }
    const capture=this.node("details",undefined,"journal");
    capture.append(this.node("summary",this.t("Salvează perioada analizată","Save observed period")));
    const form=this.node("form");
    const name=input(form,this.t("Denumire","Name"),"text");
    const start=input(form,this.t("Început (multiplu de 5 minute)","Start (5-minute boundary)"),"datetime-local");
    const end=input(form,this.t("Sfârșit (multiplu de 5 minute)","End (5-minute boundary)"),"datetime-local");
    const boundary=input(form,this.t("Identificator limită de măsurare (același la ambele perioade)","Measurement boundary identifier (same for both periods)"),"text");
    const thermal=input(form,this.t("Energie termică netă măsurată (kWh)","Measured net thermal energy (kWh)"),"number");thermal.min="0.000001";
    const electric=input(form,this.t("Energie electrică (kWh, opțional)","Electricity (kWh, optional)"),"number",false);
    const note=notes(form);
    const reviewed=check(form,this.t("Confirm încălzirea, limita întregii clădiri, reprezentativitatea camerelor și energia netă pentru intervalul ales.","I confirm heating, whole-building boundary, representative rooms and net heat for this interval."));
    submit(form,this.t("Salvează observația","Save observation"),()=>({
      type:"hyundai_controller_thermelyvo/report_capture",name:name.value,start:seconds(start),end:seconds(end),
      boundary_id:boundary.value,thermal_kwh:Number(thermal.value),
      ...(electric.value!==""?{electric_kwh:Number(electric.value)}:{}),reviewed:reviewed.checked,note:note.value
    }));
    capture.append(form);box.append(capture);
    if(observations.length>=2){
      const detail=this.node("details",undefined,"journal");detail.append(this.node("summary",this.t("Compară înainte și după intervenție","Compare before and after intervention")));
      const form=this.node("form");
      const name=input(form,this.t("Denumire intervenție","Intervention name"),"text");
      const select=label=>{
        const l=this.node("label",label),s=this.node("select");s.required=true;
        s.append(new Option(this.t("Alege perioada","Choose period"),""));
        for(const o of observations)s.append(new Option(o.name+" · "+when(o.start),o.id));
        l.append(s);form.append(l);return s;
      };
      const before=select(this.t("Înainte","Before")),after=select(this.t("După","After"));
      const date=input(form,this.t("Moment intervenție","Intervention time"),"datetime-local");date.step="60";
      const work=this.setupField(form,this.t("Lucrare din jurnal (opțional)","Logged work (optional)"),"select","",[["",this.t("Dată manuală","Manual date")],...interventions.map(i=>[i.id,i.name+" · "+when(i.end)])]);
      work.addEventListener("change",()=>{date.disabled=Boolean(work.value);date.required=!work.value;});
      const note=notes(form);
      const comparable=check(form,this.t("Am verificat confortul, ventilația, aporturile, ocuparea și stocarea termică; perioadele sunt comparabile.","I reviewed comfort, ventilation, gains, occupancy and thermal storage; periods are comparable."));
      submit(form,this.t("Salvează comparația","Save comparison"),()=>({
        type:"hyundai_controller_thermelyvo/report_compare",name:name.value,before_id:before.value,after_id:after.value,
        intervention_at:work.value?interventions.find(i=>i.id===work.value).end:seconds(date),...(work.value?{intervention_id:work.value}:{}),comparable:comparable.checked,note:note.value
      }));
      detail.append(form);box.append(detail);
    }
    for(const r of (data.reports||[]).slice().reverse()){
      const row=this.node("div",undefined,"journal-record");
      row.append(this.node("strong",r.name+" · "+when(r.intervention_at)),
        this.node("small",r.before.name+" → "+r.after.name),
        this.node("small",format(r.before.apparent_w_per_k)+" → "+format(r.after.apparent_w_per_k)+" W/K"),
        this.node("strong",this.t("Variație normalizată observată: ","Observed normalized change: ")+format(r.normalized_change_pct)+"%"),
        this.node("small",this.t("Nu dovedește o economie cauzată de intervenție.","Does not prove savings caused by the intervention.")));
      if(r.intervention)row.append(this.node("small",this.t("Lucrare înregistrată: ","Logged work: ")+r.intervention.name));
      if(r.note)row.append(this.node("p",r.note));box.append(row);
    }
    return box;
  }

  // Local vector icons, no network or emoji font dependency.
  icon(name) {
    const paths={home:"M3 10 12 3l9 7v10h-6v-7H9v7H3z",rooms:"M3 19V7m0 8h18m0 4V9h-9v6M3 11h5a3 3 0 0 1 3 3v1",sensor:"M10 14.5V5a2 2 0 0 1 4 0v9.5a4 4 0 1 1-4 0ZM12 8v8",loops:"M3 5h18M3 19h18M6 5v14M12 5v14M18 5v14",heat:"M12 3c1 5 6 6 6 12a6 6 0 0 1-12 0c0-3 2-5 3-6 0 4 3 4 3 4 2-3 0-7 0-10Z",check:"m5 12 4 4L19 6",weather:"M12 3v2m0 14v2M3 12h2m14 0h2M5.6 5.6 7 7m10 10 1.4 1.4M18.4 5.6 17 7M7 17l-1.4 1.4M12 7a5 5 0 1 0 0 10 5 5 0 0 0 0-10",target:"M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18m0 5a4 4 0 1 0 0 8 4 4 0 0 0 0-8",settings:"M4 7h16M4 17h16M8 4v6m8 4v6",up:"M12 20V4m-6 6 6-6 6 6",down:"M12 4v16m-6-6 6 6 6-6",clock:"M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18m0 4v5l3 2",energy:"m13 2-9 12h7l-1 8 10-12h-7z",analysis:"M3 3v18h18M6 16l5-6 4 3 5-7",help:"M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18m-3 6a3 3 0 1 1 4 3l-1 1v1m0 3h.01"};
    const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");
    svg.setAttribute("viewBox","0 0 24 24");svg.setAttribute("width","24");svg.setAttribute("height","24");svg.setAttribute("fill","none");svg.setAttribute("stroke","currentColor");svg.setAttribute("stroke-width","1.7");svg.setAttribute("stroke-linecap","round");svg.setAttribute("stroke-linejoin","round");svg.setAttribute("aria-hidden","true");svg.classList.add("line-icon");
    const p=document.createElementNS("http://www.w3.org/2000/svg","path");p.setAttribute("d",paths[name]||paths.settings);svg.append(p);return svg;
  }

  async quickTargets(entry, roomIds, value) {
    if(this.busy||this.setupBusy||this.journalSaving)return;
    this.setupBusy=true;this.balanceMessage='';
    try {
      const current=entry.revision || (await this._hass.callWS({type:"hyundai_controller_thermelyvo/configuration",entry_id:entry.entry_id})).revision;
      await this._hass.callWS({type:"hyundai_controller_thermelyvo/configuration_action",entry_id:entry.entry_id,revision:current,action:"targets",payload:{mode:this.displayMode,room_ids:roomIds,value}});
      this.balanceMessage=this.t("Țintă salvată. Colectarea pentru recomandări reîncepe.","Target saved. Advice data collection starts again.");
    } catch(e) {this.balanceMessage=this.t("Nu s-a salvat. Actualizează și încearcă din nou.","Not saved. Refresh and try again.")+" "+String(e?.message||"");}
    finally {this.setupBusy=false;await this.refresh();}
  }

  roomComfortBounds(room) {
    const lo=room.comfort_lower_c,hi=room.comfort_upper_c;
    if(Number.isFinite(lo)&&Number.isFinite(hi)&&lo>=-3&&lo<=0&&hi>=0&&hi<=3)return [lo,hi];
    const old=room.comfort_tolerance_c??.3;return [-old,old];
  }
  comfortNumber(value,min,max) {
    const raw=String(value).trim().replace(",",".");
    if(!/^[+-]?(?:\d+(?:\.\d)?|\.\d)$/.test(raw))throw Error(this.t("Introdu o valoare cu maximum o zecimală.","Enter a value with at most one decimal."));
    const n=Number(raw);
    if(!Number.isFinite(n)||n<min||n>max)throw Error(this.t("Valoare în afara limitelor.","Value outside limits."));
    return n;
  }
  comfortFields(form,lo,hi) {
    const lower=this.setupField(form,this.t("Abatere inferioară (−3…0 °C)","Lower deviation (−3…0 °C)"),"text",lo);
    const upper=this.setupField(form,this.t("Abatere superioară (0…+3 °C)","Upper deviation (0…+3 °C)"),"text",hi);
    for(const input of [lower,upper]){input.inputMode="decimal";input.required=true;}
    return [lower,upper];
  }
  async quickComfort(entry,ids,lower,upper) {
    if(this.busy||this.setupBusy||this.journalSaving)return;
    this.setupBusy=true;this.balanceMessage="";
    try {
      const lo=this.comfortNumber(lower,-3,0),hi=this.comfortNumber(upper,0,3);
      const current=entry.revision||(await this._hass.callWS({type:"hyundai_controller_thermelyvo/configuration",entry_id:entry.entry_id})).revision;
      await this._hass.callWS({type:"hyundai_controller_thermelyvo/configuration_action",entry_id:entry.entry_id,revision:current,action:"comfort_bounds",payload:{room_ids:ids,lower_c:lo,upper_c:hi}});
      this.balanceMessage=this.t("Limite salvate. Țintele rămân neschimbate.","Limits saved. Targets are unchanged.");
    } catch(e){this.balanceMessage=this.t("Nu s-a salvat: ","Not saved: ")+String(e?.message||"");}
    finally{this.setupBusy=false;await this.refresh();}
  }

  balanceHeader(entry) {
    const t=entry.topology, mode=this.displayMode;
    const box=this.node("section",undefined,"balance-hero card");
    const readings=t.rooms.map(r=>entry.room_temperatures?.[r.id]?.[mode]);
    const known=readings.filter(v=>v?.temperature_c!=null&&v.valid_count===v.configured_count);
    const targets=known.filter(v=>v.target_c!=null);
    const within=targets.filter(v=>v.status==="within").length;
    const heading=this.node("div",undefined,"hero-heading");heading.append(this.icon("home"),this.node("h2",this.t("Echilibrul casei","Home comfort")));box.append(heading);
    const stats=this.node("div",undefined,"comfort-grid");
    const metric=(icon,label,value,sub)=>{const e=this.node("div",undefined,"comfort-metric tone-"+icon);const title=this.node("div",undefined,"metric-title");title.append(this.icon(icon),this.node("small",label));e.append(title,this.node("strong",value),this.node("small",sub,"metric-sub"));return e;};
    const weighted=t.rooms.length>0&&known.length===t.rooms.length&&t.rooms.every(r=>Number.isFinite(r.area_m2)&&r.area_m2>0);
    const aggregate=entry.hub_comfort?.[mode];
    const mean=aggregate?aggregate.temperature_c:weighted?t.rooms.reduce((a,r,i)=>a+r.area_m2*readings[i].temperature_c,0)/t.rooms.reduce((a,r)=>a+r.area_m2,0):known.length?known.reduce((a,v)=>a+v.temperature_c,0)/known.length:null;
    const basis=aggregate?.basis||(weighted?"area_weighted":"equal_rooms");
    const referenceLabel=aggregate&&aggregate.configured_sources!==aggregate.configured_rooms?this.t("referințe termice","thermal references"):this.t("camere","rooms");
    const count=aggregate?aggregate.valid_sources:known.length,total=aggregate?aggregate.configured_sources:t.rooms.length;
    const weighting=basis==="area_weighted"?this.t("ponderat m²","area weighted"):this.t("medie simplă","equal mean");
    stats.append(metric("sensor",this.t("Interior","Inside"),mean==null?"—":mean.toFixed(1)+"°",count+"/"+total+" "+referenceLabel+" · "+weighting),metric("target",this.t("În toleranță","On target"),(aggregate?.within_count??within)+"/"+(aggregate?.target_count??targets.length),this.t("Referințe cu ținte compatibile · acum","References with compatible targets · now")));
    if(aggregate?.conflicting_room_ids?.length)box.append(this.node("p",this.t("Unele referințe termice sunt incompatibile; verifică senzorii, calibrarea și țintele. Media exclude observațiile ambigue.","Some thermal references are incompatible; review sensors, offsets and targets. Ambiguous observations are excluded."),"status-warm"));
    const out=entry.outdoor?.reading, hist=entry.outdoor?.history?.windows?.["24"];
    stats.append(metric("weather",this.t("Exterior","Outside"),out?.temperature_c==null?"—":out.temperature_c.toFixed(1)+"°",!out?this.t("Alege referința","Select a reference"):out.status==="reported"?out.name:this.t("Citire indisponibilă","Reading unavailable")));
    box.append(stats);
    if(out){box.append(this.node("small",this.t("Referință climatică: ","Weather reference: ")+out.entity_id+" · "+this.t("Media 24 h: ","24 h mean: ")+(hist?.mean_c==null?"—":hist.mean_c.toFixed(1)+" °C")+" · "+this.t("Acoperire: ","Coverage: ")+(hist?.coverage==null?"—":Math.round(hist.coverage*100)+"%"),"muted"));}
    const control=this.node("details",undefined,"room-detail");control.append(this.node("summary",this.t("Setează ținta pentru toate camerele","Set a target for all rooms")));
    if(t.rooms.length){
      const f=this.setupForm(control,this.t("Aplică tuturor camerelor","Apply to all rooms"),()=>this.quickTargets(entry,t.rooms.map(r=>r.id),Number(target.value)));
      f.form.classList.add("balance-form");
      const vals=t.rooms.map(r=>r[mode+"_target_c"]);
      const same=vals.every(v=>v!=null&&v===vals[0]);
      const target=this.setupField(f.form,this.t("Temperatură dorită (°C)","Desired temperature (°C)"),"number",same?vals[0]:22);target.min=5;target.max=40;target.step=.1;target.required=true;
      f.form.append(this.node("small",this.t("Schimbă doar țintele analizei, nu termostatele fizice.","Changes analysis targets only, not physical thermostats.")));f.finish();
    }else control.append(this.node("p",this.t("Importă mai întâi camerele.","Import rooms first.")));
    box.append(control);
    const limits=this.node("details",undefined,"room-detail");
    limits.append(this.node("summary",this.t("Setează toleranța pentru toate camerele","Set comfort limits for all rooms")));
    if(t.rooms.length){
      const pairs=t.rooms.map(r=>this.roomComfortBounds(r)),same=pairs.every(p=>p[0]===pairs[0][0]&&p[1]===pairs[0][1]);
      const f=this.setupForm(limits,this.t("Aplică limitele tuturor camerelor","Apply limits to all rooms"),()=>this.quickComfort(entry,t.rooms.map(r=>r.id),lo.value,hi.value));
      const [lo,hi]=this.comfortFields(f.form,same?pairs[0][0]:"",same?pairs[0][1]:"");
      f.form.append(this.node("small",this.t("Ținta fiecărei camere rămâne obiectivul. Limitele sunt abateri acceptabile față de țintă (încălzire și răcire).","Each room target remains the objective. Limits are acceptable deviations from target (heating and cooling).")));
      f.finish();
    }else limits.append(this.node("p",this.t("Importă mai întâi camerele.","Import rooms first.")));
    box.append(limits);if(this.balanceMessage)box.append(this.node("p",this.balanceMessage));
    return box;
  }

  intelligencePanel(entry) {
    const box=this.node("details",undefined,"card journal");
    box.append(this.node("summary",this.t("Jurnal inteligent · rapoarte orare","Intelligence journal · hourly reports")));
    box.append(this.node("p",this.t("Rapoarte salvate fără deschiderea aplicației. Istoric orar: 90 zile. Datele lipsă și debitele manuale nu reprezintă măsurători live.","Reports are saved without opening the app. Hourly history: 90 days. Missing data and manual flows are not live readings."),"muted"));
    const body=this.node("div");
    const period=this.node("select");period.setAttribute("aria-label",this.t("Perioada sintezei","Summary period"));
    for(const [v,ro,en] of [["24h","24 ore","24 hours"],["7d","7 zile","7 days"],["30d","30 zile","30 days"],["all","Tot istoricul reținut","All retained history"]])period.append(new Option(this.t(ro,en),v));
    const refresh=this.node("button",this.t("Actualizează jurnalul","Refresh journal"));refresh.type="button";
    const previous=this.node("button",this.t("Rapoarte mai noi","Newer reports"));previous.type="button";previous.disabled=true;
    const next=this.node("button",this.t("Rapoarte mai vechi","Older reports"));next.type="button";next.disabled=true;
    const actions=this.node("div");actions.append(period,refresh,previous,next);box.append(actions,body);
    let data=null,offset=0,loading=false;
    const format=v=>Number.isFinite(v)?v.toFixed(2):"—";
    const time=v=>new Date(typeof v==="number"?v*1000:v).toLocaleString(this.panelLanguage==="ro"?"ro-RO":"en-GB");
    const direction=v=>({increase:this.t("Crește debitul","Increase flow"),decrease:this.t("Redu debitul","Reduce flow"),raise:this.t("Crește turul","Raise supply"),lower:this.t("Redu turul","Lower supply"),raise_pending:this.t("Creșterea turului de analizat după evaluarea reglajului","Review raising supply after adjustment evaluation"),lower_pending:this.t("Reducerea turului de analizat după evaluarea reglajului","Review lowering supply after adjustment evaluation"),hold:this.t("Menține","Hold"),observe:this.t("Monitorizează","Observe")}[v]||this.t("Fără recomandare","No recommendation"));
    const state=v=>({sensor_quality_review:this.t("Citiri suspecte","Suspect readings"),review_conditions:this.t("Verifică condițiile","Review conditions"),collecting:this.t("Colectare date","Collecting data"),settling:this.t("Stabilizare","Settling"),configure_operation:this.t("Configurează regimul","Configure operation"),configure_rooms:this.t("Configurează camerele","Configure rooms"),configure_outdoor:this.t("Configurează exteriorul","Configure outdoor"),insufficient_data:this.t("Date insuficiente","Insufficient data"),insufficient_block_data:this.t("Date insuficiente pe interval","Insufficient block data"),weather_not_comparable:this.t("Vreme necomparabilă","Weather not comparable"),balance_required:this.t("Echilibrare necesară","Balancing required"),balance_data_required:this.t("Date de echilibru insuficiente","Insufficient balance evidence"),eligible:this.t("Echilibru 24h, verifică turul","24h balance, review supply"),near_targets:this.t("În barem","Within target"),common_not_persistent:this.t("Abaterea comună nu persistă","Common error not persistent"),adjustment_review_required:this.t("Evaluarea reglajului necesară","Adjustment review required")}[v]||this.t("Stare neconfirmată","Unconfirmed status"));
    const draw=()=>{
      if(!data)return;
      body.replaceChildren();
      if(data.save_failed)body.append(this.node("p",this.t("Ultima salvare a eșuat.","Last save failed."),"status-warm"));
      const s=data.summary[period.value];
      body.append(this.node("h3",this.t("Sinteză","Summary")),this.node("p",s.hours+"/"+s.expected_hours+this.t(" ore cu raport · "," hours with report · ")+s.manual_events+this.t(" observații manuale"," manual observations")));
      for(const r of s.rooms.filter(r=>r.mode===this.displayMode))body.append(this.node("p",r.name+" · "+this.t("țintă ","target ")+format(r.target_c)+" °C · "+format(r.mean_c)+" °C · "+(r.within_fraction==null?"—":Math.round(r.within_fraction*100)+"%")+this.t(" în barem · acoperire "," within target · coverage ")+Math.round((r.coverage||0)*100)+"%"));
      const roles={supply_temperature:this.t("Tur","Supply"),return_temperature:this.t("Retur","Return"),flow:this.t("Debit","Flow"),electrical_power:this.t("Putere electrică","Electric power"),electrical_energy:this.t("Index energie","Energy counter"),thermal_power:this.t("Putere termică","Thermal power"),thermal_energy:this.t("Index termic","Thermal counter"),humidity:this.t("Umiditate","Humidity"),surface_temperature:this.t("Suprafață","Surface"),pressure:this.t("Presiune","Pressure"),target_supply_temperature:this.t("Țintă tur raportată","Reported supply target"),compressor_frequency:this.t("Frecvență compresor","Compressor frequency"),requested_compressor_frequency:this.t("Frecvență compresor cerută","Requested compressor frequency"),pump_pwm:this.t("Semnal PWM circulator","Circulator PWM signal"),auxiliary_heat_request:this.t("Cerere sursă auxiliară","Auxiliary heat request"),compressor:this.t("Compresor","Compressor"),defrost:this.t("Degivrare","Defrost"),burner:this.t("Arzător","Burner"),pump:this.t("Pompă","Pump")};
      const modeNames={heating:this.t("Încălzire","Heating"),cooling:this.t("Răcire","Cooling"),dhw:this.t("Apă caldă","DHW"),standby:this.t("Așteptare","Standby"),defrost:this.t("Degivrare","Defrost"),off:this.t("Oprit","Off"),unknown:this.t("Necunoscut","Unknown")};
      body.append(this.node("h3",this.t("Sinteză hidraulică și surse","Hydraulics and sources")));
      for(const v of s.telemetry||[]){const result=v.count?format(v.mean)+" "+(v.unit||"")+" · "+this.t("min/max ","min/max ")+format(v.min)+"/"+format(v.max):v.on||v.off?this.t("pornit/oprit ","on/off ")+v.on+"/"+v.off:"—";body.append(this.node("p",v.owner+" · "+(roles[v.role]||this.t("Senzor","Sensor"))+" · "+result+" · "+(v.count+v.on+v.off)+"/"+v.expected));}
      for(const v of s.source_modes||[])body.append(this.node("p",v.name+" · "+Object.entries(v.samples).map(([m,n])=>(modeNames[m]||modeNames.unknown)+": "+n).join(" · ")));
      for(const [k,n] of Object.entries(s.diagnostic_statuses||{}))body.append(this.node("p",state(k)+" · "+n+" "+this.t("analize","analyses")));
      this.thermalResponseDetails(body,s.thermal_response);
      this.roomModelDetails(body,s.room_model);
      this.roomPhysicsDetails(body,s.room_physics);
      this.adaptiveEvidenceDetails(body,s.adaptive_evidence);
      this.contextEvidenceDetails(body,s.advanced_context);
      this.weatherPredictionDetails(body,s.weather_predictions);
      this.predictiveComfort(body,data.hub_prediction);
      this.sourceOptimizationDetails(body,s.source_optimization);
      this.dynamicRoomDetails(body,s.dynamic_rooms);
      body.append(this.node("h3",this.t("Evaluarea și învățarea reglajelor","Adjustment evaluation and learning")));
      for(const e of s.adjustment_effects||[])body.append(this.node("p",(e.room||e.zone)+" · "+({improved:this.t("Echilibru îmbunătățit","Improved balance"),worsened:this.t("Echilibru agravat","Worsened balance"),overshot:this.t("Reglaj excesiv","Overshot"),inconclusive:this.t("Neconcludent","Inconclusive")}[e.outcome]||this.t("Necunoscut","Unknown"))+" · "+(e.saved_review?this.t("Evaluare salvată","Saved review"):this.t("Necesită confirmare","Needs confirmation"))));
      body.append(this.node("h3",this.t("Recomandări distincte","Distinct recommendations")));
      for(const r of s.recommendations)body.append(this.node("p",(r.room||r.zone)+" · "+direction(r.direction)+(r.basis==="adaptive_relative"?this.t(" · adaptiv experimental"," · experimental adaptive"):"")+" · "+r.hours+this.t(" rapoarte · ultima: "," reports · last: ")+time(r.last)));
      if(!s.recommendations.length)body.append(this.node("p",this.t("Nu există recomandări salvate în perioada selectată.","No saved recommendations in selected period.")));
      body.append(this.node("h3",this.t("Istoric orar","Hourly history")));
      for(const r of data.reports){
        const d=this.node("details",undefined,"journal-record");
        if(this.viewMode==="expert"&&r.hub_climate)d.append(this.node("small",this.t("Context climatic · ","Climate context · ")+Object.entries(r.hub_climate.modeled||{}).map(([k,v])=>k+": "+v+" "+(r.hub_climate.units[k]||"")).join(" · "),"muted"));
        d.append(this.node("summary",time(r.start)+" — "+r.sample_count+"/12 "+this.t("eșantioane","samples")));
        if(r.configuration_changed)d.append(this.node("p",this.t("Configurație schimbată în această oră; analiza este parțială.","Configuration changed this hour; analysis is partial.")));
        for(const v of Object.values(r.rooms)){const x=v[this.displayMode];d.append(this.node("p",v.name+" · "+format(x.mean)+" °C · "+x.count+"/12 · "+(x.within==null?"—":x.within)+this.t(" în barem"," within target")));}
        d.append(this.node("p",this.t("Exterior: ","Outdoor: ")+format(r.outdoor.mean)+" °C"));
        for(const x of r.telemetry){const val=x.numeric.count?format(x.numeric.mean)+" "+(x.unit||"")+" · "+x.numeric.count+"/12":x.on||x.off?this.t("pornit/oprit ","on/off ")+x.on+"/"+x.off:"—";d.append(this.node("p",x.owner+" · "+({supply_temperature:this.t("Tur","Supply"),return_temperature:this.t("Retur","Return"),flow:this.t("Debit","Flow"),electrical_power:this.t("Putere electrică","Electric power"),electrical_energy:this.t("Index energie","Energy counter"),thermal_power:this.t("Putere termică","Thermal power"),thermal_energy:this.t("Index termic","Thermal counter"),humidity:this.t("Umiditate","Humidity"),surface_temperature:this.t("Suprafață","Surface"),pressure:this.t("Presiune","Pressure"),target_supply_temperature:this.t("Țintă tur raportată","Reported supply target"),compressor_frequency:this.t("Frecvență compresor","Compressor frequency"),requested_compressor_frequency:this.t("Frecvență compresor cerută","Requested compressor frequency"),pump_pwm:this.t("Semnal PWM circulator","Circulator PWM signal"),auxiliary_heat_request:this.t("Cerere sursă auxiliară","Auxiliary heat request"),compressor:this.t("Compresor","Compressor"),defrost:this.t("Degivrare","Defrost"),burner:this.t("Arzător","Burner"),pump:this.t("Pompă","Pump")}[x.role]||this.t("Senzor","Sensor"))+" · "+val));}
        for(const v of Object.values(r.source_modes)){const labels={heating:this.t("Încălzire","Heating"),cooling:this.t("Răcire","Cooling"),dhw:this.t("Apă caldă","DHW"),standby:this.t("Așteptare","Standby"),defrost:this.t("Degivrare","Defrost"),off:this.t("Oprit","Off"),unknown:this.t("Necunoscut","Unknown")};d.append(this.node("p",v.name+" · "+Object.entries(v.samples).map(([m,n])=>(labels[m]||labels.unknown)+": "+n).join(" · ")));}
        for(const v of Object.values(r.source_metrics))d.append(this.node("p",v.name+" · ΔT "+format(v.delta_t_c.mean)+" °C · "+this.t("Raport termic/electric ","Heat/electric ratio ")+format(v.signed_power_ratio.mean)));
        for(const v of Object.values(r.hydraulics))d.append(this.node("p",v.name+" · "+(v.last_manual?this.t("Ultima citire manuală: ","Last manual reading: ")+time(v.last_manual.timestamp):this.t("Fără citire manuală","No manual reading"))+" · "+v.events.length+this.t(" înregistrări"," records")));
        for(const a of Object.values(r.diagnostics)){this.qualityAndAdaptiveDetails(d,a,new Map(Object.entries(r.rooms).map(([id,v])=>[id,v.name])));if(a.weather_diagnostics){const w=a.weather_diagnostics;d.append(this.node("small",this.t("Diferență meteo 24 h: ","24 h weather difference: ")+format(w.daily_difference_c)+" °C · "+this.t("prag ","limit ")+format(w.max_change_c)+" °C"));for(const b of w.block_pairs||[])if(b.exceeds_limit)d.append(this.node("small",this.t("Interval ","Block ")+(b.index+1)+" · "+format(b.difference_c)+" °C"));}for(const [rid,v] of Object.entries(a.relative_observations||{}))d.append(this.node("small",(r.rooms[rid]?.name||rid)+" · "+this.t("abatere relativă observată: ","observed relative error: ")+format(v.median_relative_error_c)+" °C"));d.append(this.node("p",a.name+" · "+state(a.status)+(a.curve_gate?" · "+state(a.curve_gate):"")+(a.supply_direction?" · "+direction(a.supply_direction+(a.supply_pending_adjustment?"_pending":"")):"")));for(const [rid,v] of Object.entries(a.rooms)){d.append(this.node("p",(r.rooms[rid]?.name||this.t("Cameră","Room"))+" · "+direction(v.direction)+" · "+this.t("abatere relativă ","relative error ")+format(v.relative_error_c)+" °C"));if(v.learning)d.append(this.node("small",this.t("Reglaje comparabile confirmate: ","Comparable reviewed adjustments: ")+v.learning.reviewed_count+" · "+this.t("îmbunătățite: ","improved: ")+v.learning.improved_kept_count));}if(a.adjustment_effect.status)d.append(this.node("p",this.t("Evaluarea reglajului: ","Adjustment evaluation: ")+({observed_effect:this.t("Efect observat","Observed effect"),awaiting_effect:this.t("În monitorizare","Monitoring"),no_adjustment:this.t("Fără reglaj","No adjustment")}[a.adjustment_effect.status]||this.t("Rezultat neconfirmat","Unconfirmed result"))));}
        body.append(d);
      }
      body.append(this.node("h3",this.t("Comparații debite · actual față de toate observațiile","Flow comparisons · current versus all observations")));
      for(const m of data.flow_history||[]){const d=this.node("details",undefined,"journal-record");d.append(this.node("summary",m.name+" · "+m.total_previous+this.t(" observații anterioare"," earlier observations")));d.append(this.node("p",this.t("Referința actuală manuală: ","Current manual reference: ")+time(m.current_at)));d.append(this.node("p",m.current.map(c=>"#"+c.position+": "+format(c.value)+" l/min").join(" · ")));for(const r of [...m.comparisons].reverse()){const row=this.node("details",undefined,"journal-record");row.append(this.node("summary",time(r.timestamp)+(r.confirmed_adjustment?this.t(" · reglaj confirmat"," · confirmed adjustment"):this.t(" · observație"," · observation"))));for(const c of r.circuits)row.append(this.node("p","#"+c.position+" · "+format(c.before)+" → "+format(c.current)+" l/min · Δ "+format(c.difference)));d.append(row);}body.append(d);}
      previous.disabled=offset===0;next.disabled=data.next_offset==null;
    };
    const load=async()=>{if(loading||!this._hass)return;loading=true;refresh.disabled=true;body.replaceChildren(this.node("p",this.t("Se încarcă…","Loading…")));try{data=await this._hass.callWS({type:"hyundai_controller_thermelyvo/intelligence",entry_id:entry.entry_id,offset});if(box.isConnected)draw();}catch(e){if(box.isConnected)body.replaceChildren(this.node("p",this.t("Jurnalul nu a putut fi încărcat.","Could not load journal.")));}finally{loading=false;refresh.disabled=false;}};
    box.addEventListener("toggle",()=>{if(box.open&&!data)load();});refresh.addEventListener("click",()=>{offset=0;load();});period.addEventListener("change",draw);
    previous.addEventListener("click",()=>{offset=Math.max(0,offset-24);load();});next.addEventListener("click",()=>{if(data?.next_offset!=null){offset=data.next_offset;load();}});
    return box;
  }

  equipmentReferenceDetails(parent,v) {
    const d=this.node("details",undefined,"journal-record");
    d.append(this.node("summary",this.t("Referințe documentate · ","Documented references · ")+v.model));
    if(v.fuel_reference){
      d.append(this.node("p",v.model+" · "+v.product_code+" · "+this.t("Referință gaz natural","Natural gas reference")+" "+v.fuel_reference));
      d.append(this.node("p",this.t("Putere utilă 80/60°C: ","Output 80/60°C: ")+v.output_80_60_kw.join("–")+" kW · 50/30°C: "+v.output_50_30_kw.join("–")+" kW"));
      d.append(this.node("p",this.t("Regim tur jos / înalt: ","Low / high supply range: ")+v.low_temperature_range_c.join("–")+" / "+v.high_temperature_range_c.join("–")+" °C"));
      d.append(this.node("small",this.t("Valorile G20 nu se aplică automat la GPL G30/G31. Pentru costuri folosește măsurători și randament confirmat; nu configura arzătorul din integrare.","G20 ratings are not automatically applicable to LPG G30/G31. Use measured fuel and confirmed efficiency for costs; no burner configuration."),"muted"));
      for(const s of v.sources||[]){const link=this.node("a",s.title);link.href=s.url;link.target="_blank";link.rel="noopener noreferrer";d.append(link);}
      parent.append(d);return;
    }
    for(const x of v.nominal_heating||[])d.append(this.node("p","A"+x.outdoor_c+"/W"+x.supply_c+" · "+x.thermal_kw+" kW / "+x.electric_kw+" kW · COP "+x.cop+" · ΔT "+(x.supply_c-x.return_c)+" °C"));
    d.append(this.node("p",this.t("Interval de debit publicat: ","Published flow range: ")+v.published_flow_range_m3h.join("–")+" m³/h · Hmax "+v.pump_max_head_m+" m"));
    d.append(this.node("small",this.t("Puncte nominale, nu limite simultane și nu ținte de funcționare. COP real depinde de condiții, putere și agent termic.","Rated points, not simultaneous limits or operating targets. Actual COP depends on conditions, load and fluid."),"muted"));
    const curveLink=this.node("a",this.t("Tabele curbe meteo 1–8","Weather curve tables 1–8"));curveLink.href=v.curve_table_source;curveLink.target="_blank";curveLink.rel="noopener noreferrer";d.append(curveLink);
    if(v.capacity_reference_info){const q=v.capacity_reference_info;d.append(this.node("p",q.model+" · "+q.points+this.t(" puncte de capacitate importate"," imported capacity points")+" · "+q.source));}
    if(v.circulator_reference){const p=v.circulator_reference;d.append(this.node("p",p.model+" · Hmax "+p.head_max_m+" m · "+this.t("PWM mai mic: curbă hidraulică mai înaltă; nu reprezintă RPM sau presiunea reală.","Lower duty: higher hydraulic curve; not RPM or actual pressure.")));const a=this.node("a",this.t("Curbele circulatorului, pagina 24","Circulator curves, page 24"));a.href=p.source;a.target="_blank";a.rel="noopener noreferrer";d.append(a);}
    const values=Object.entries(v.controller_reference||{});
    if(values.length)d.append(this.node("p",this.t("Setări declarate manual (nu citire din echipament): ","Manually declared settings (not device readback): ")+values.map(([k,n])=>k+"="+n).join(" · ")));
    if(v.ahs_thresholds_differ)d.append(this.node("p",this.t("T4HMIN și T4_AHS_ON diferă. Verifică dacă acesta este regimul hibrid intenționat; pragurile nu dovedesc pornirea centralei.","T4HMIN and T4_AHS_ON differ. Review intended hybrid strategy; thresholds do not prove boiler activation."),"muted"));
    for(const s of v.sources||[]){const link=this.node("a",s.title);link.href=s.url;link.target="_blank";link.rel="noopener noreferrer";d.append(link);}
    parent.append(d);
  }

  dynamicRoomDetails(parent,data) {
    if(!data?.length)return;
    const fmt=v=>Number.isFinite(v)?v.toFixed(2):"—";
    const box=this.node("details",undefined,"journal-record");
    box.append(this.node("summary",this.t("Model dinamic șapă–pereți–aer și necesar observat","Dynamic slab–wall–air model and observed load")));
    for(const v of data){
      const o=v.last_observation||{};
      box.append(this.node("h4",v.room));
      box.append(this.node("p",this.t("Aport estimat / necesar la țintă: ","Estimated input / target load: ")+fmt(o.heat_w)+" / "+fmt(o.target_loss_w)+" W · "+this.t("schimb cu vecinii ","neighbor exchange ")+fmt(o.neighbor_exchange_w)+" W"));
      for(const q of v.environment_associations||[])box.append(this.node("small",q.role+" · "+this.t("diferență asociată de ritm ","associated rate difference ")+fmt(q.rate_difference_c_h)+" °C/h · "+q.low_count+"/"+q.high_count+this.t(" observații · nu cauzalitate"," observations · not causality"),"muted"));
      for(const q of v.load_observations||[])box.append(this.node("small",this.t("Exterior ","Outdoor ")+q.outdoor_band_start_c+"…"+(q.outdoor_band_start_c+5)+"°C · "+fmt(q.median_heat_w)+" W · "+q.windows+this.t(" ferestre aproape staționare"," near-steady windows"),"muted"));
      box.append(this.node("small",(v.status==="holdout_passed"?this.t("Model validat temporal (condițional)","Temporally validated model (conditional)"):v.status==="not_validated"?this.t("Model nevalidat","Model not validated"):this.t("Date în colectare","Collecting evidence"))+" · n="+(v.eligible_examples||0),"muted"));
      if(v.test)box.append(this.node("small","MAE "+fmt(v.test.mae_c)+" °C · "+this.t("persistență ","persistence ")+fmt(v.test.persistence_mae_c)+" °C","muted"));
      if(v.next_hour)box.append(this.node("p",this.t("Scenariu oră următoare, aer / șapă / pereți: ","Next-hour scenario, air / slab / walls: ")+fmt(v.next_hour.air_c)+" / "+fmt(v.next_hour.slab_c)+" / "+fmt(v.next_hour.wall_c)+" °C"));
    }
    box.append(this.node("small",this.t("Model cu trei noduri, coeficienți declarați, aport estimat; senzorii de masă sunt opționali, stările latente necesită stabilizare. Nu este necesar certificat și nu recomandă comenzi.","Three-node model, declared coefficients, estimated heat input; optional mass sensors, latent states require spin-up. Not certified design load or a control recommendation."),"muted"));parent.append(box);
  }

  sourceOptimizationDetails(parent,data) {
    if(!data?.length)return;
    const box=this.node("details",undefined,"journal-record");
    box.append(this.node("summary",this.t("Diagnostic surse, curbe și praguri hibride","Source diagnostics, curves and hybrid thresholds")));
    const fmt=v=>Number.isFinite(v)?v.toFixed(2):"—";
    const labels={persistent_supply_deficit:this.t("Deficit persistent tur față de ținta raportată","Persistent supply target deficit"),requested_frequency_not_reached:this.t("Frecvență solicitată neatingibilă în observații","Requested frequency not reached in observations"),near_or_above_lab_capacity_reference:this.t("Aport calculat apropiat/deasupra capacității de laborator","Calculated output near/above laboratory reference"),flow_below_documented_reference:this.t("Debit sub referința documentată","Flow below documented reference"),flow_above_documented_reference:this.t("Debit peste referința documentată","Flow above documented reference")};
    for(const v of data){
      box.append(this.node("h4",v.source+" · "+new Date(v.last_hour*1000).toLocaleString()));
      for(const f of v.findings||[])box.append(this.node("p",labels[f]||f));
      if(Number.isFinite(v.mean_gap_c))box.append(this.node("small",this.t("Abatere medie tur 3h: ","Three-hour mean supply gap: ")+fmt(v.mean_gap_c)+" °C","muted"));
      if(v.curve_reference){const q=v.curve_reference;box.append(this.node("p",q.closest_reference?this.t("Curba cea mai apropiată de funcționarea echilibrată observată: ","Curve closest to previously balanced operation: ")+q.closest_reference.curve+" · MAE "+fmt(q.closest_reference.mae_c)+" °C":this.t("Nicio curbă nu se potrivește criteriilor.","No curve meets criteria.")));box.append(this.node("small",this.t("Potrivire istorică, nu optim de consum demonstrat.","Historical match, not a proven energy optimum."),"muted"));}
      if(v.curve_trial_comparison){const q=v.curve_trial_comparison;for(const c of q.scores)box.append(this.node("small",this.t("Curbă declarată ","Declared curve ")+c.curve+" · "+fmt(c.sampled_electric_per_heat)+" kWh electric/kWh termic · n="+c.hours,"muted"));box.append(this.node("p",q.best_observed?this.t("Referința cu cel mai mic raport electric/termic observat: ","Lowest observed electric/heat ratio reference: ")+q.best_observed.curve:this.t("Diferența nu depășește pragul de 5%.","Difference does not exceed 5%.")));box.append(this.node("small",this.t("Comparație eșantioane de încălzire, nu energie totală cu degivrări sau optim certificat.","Heating-sample comparison, not total energy including defrost or a certified optimum."),"muted"));}
      if(v.hybrid_scenario){const q=v.hybrid_scenario;box.append(this.node("p",this.t("Scenariu necesar la țintă vs capacitate maximă de laborator, fără aporturi/degivrări.","Target load vs maximum laboratory capacity scenario, without gains/defrost.")));
        for(const a of q.rows||[])box.append(this.node("small","A"+a.outdoor_c+"/W"+fmt(a.curve_supply_c)+" · "+fmt(a.loss_kw)+" / "+fmt(a.max_lab_kw)+" kW · COP "+fmt(a.normal_lab_cop)+(Number.isFinite(a.hp_cost)?" · "+fmt(a.hp_cost)+" "+(q.currency||"")+"/kWh":""),"muted"));
        for(const b of q.thermal_crossing_bands_c||[])box.append(this.node("p",this.t("Interval posibil prag termic: ","Possible thermal crossing band: ")+b.join("…")+" °C"));
        for(const a of q.economic_crossings||[])box.append(this.node("p",a.name+" · "+fmt(a.per_kwh)+" "+(q.currency||"")+"/kWh · "+this.t("intervale posibile prag economic: ","possible economic crossing bands: ")+(a.crossing_bands_c.map(b=>b.join("…")+" °C").join(", ")||"—")));
      }
    }
    box.append(this.node("small",this.t("Indicii, nu cauze dovedite sau comenzi. Degivrările măsurate și recuperarea sunt în istoricul dedicat; nu se presupune penalizare fără măsurători.","Evidence, not proven causes or commands. Measured defrost/recovery remain in the dedicated history; no assumed penalty."),"muted"));parent.append(box);
  }

  weatherPredictionDetails(parent,data) {
    if(!data?.length)return;
    const box=this.node("details",undefined,"journal-record");
    box.append(this.node("summary",this.t("Predicții meteo condiționate · 1/3/6/12/24 h","Conditional weather forecasts · 1/3/6/12/24 h")));
    const labels={collecting:this.t("Colectare date","Collecting data"),out_of_domain:this.t("În afara domeniului","Outside domain"),not_validated:this.t("Nevalidat","Not validated"),holdout_passed:this.t("Test temporal trecut","Temporal test passed")};
    const fmt=v=>Number.isFinite(v)?v.toFixed(2):"—";
    for(const v of data){
      box.append(this.node("p",v.room+" · "+v.horizon_h+" h · "+(labels[v.status]||v.status)+" · n="+v.eligible_examples));
      if(v.test)box.append(this.node("small","MAE "+fmt(v.test.mae_c)+" °C · "+this.t("persistență/tendință ","persistence/trend ")+fmt(v.test.persistence_mae_c)+"/"+fmt(v.test.trend_mae_c)+" °C","muted"));
      if(Number.isFinite(v.conditional_temperature_c))box.append(this.node("p",fmt(v.conditional_temperature_c)+" °C · "+new Date(v.target_hour_start*1000).toLocaleString()));
    }
    box.append(this.node("small",this.t("Predicția privește media orară sub comportamentul istoric, nu efectul unor reglaje viitoare. Necesită prognoze arhivate, date noi și validare independentă; vizibilă în sintezele 30 zile / tot istoricul.","Predicts hourly mean under historical behavior, not the effect of future adjustments. Requires archived forecasts and independent validation; shown in 30-day/all summaries."),"muted"));
    parent.append(box);
  }

  contextEvidenceDetails(parent,data) {
    if(!data?.length)return;
    const box=this.node("details",undefined,"journal-record");
    box.append(this.node("summary",this.t("Aporturi și context de mediu","Gains and environmental context")));
    const labels={window_open:this.t("Aerisire observată","Window open observed"),slab_temperature:this.t("Șapă","Slab"),wall_temperature:this.t("Perete","Wall"),internal_gain:this.t("Aport intern","Internal gain"),solar_gain:this.t("Aport solar","Solar gain"),solar_irradiance:this.t("Iradiere","Irradiance"),humidity:this.t("Umiditate interioară","Indoor humidity"),outdoor_humidity:this.t("Umiditate exterioară","Outdoor humidity"),ground_temperature:this.t("Sol","Ground"),wind_speed:this.t("Vânt","Wind")};
    for(const v of data)box.append(this.node("p",v.owner+" · "+(labels[v.role]||v.role)+" · "+(v.role==="window_open"?v.open_observed_hours+this.t(" ore cu cel puțin o citire deschis"," hours with at least one open reading"):Number.isFinite(v.last?.mean)?v.last.mean.toFixed(2):"—")+" · "+v.hours+this.t(" ore observate"," observed hours")));
    box.append(this.node("small",this.t("O fereastră observată deschisă nu stabilește durata aerisirii. Aporturile necesită senzori expliciți, fără deducere din fotovoltaice.","An observed open window does not establish ventilation duration. Gains require explicit sensors, not inferred from PV."),"muted"));
    parent.append(box);
  }

  adaptiveEvidenceDetails(parent,data) {
    if(!data)return;
    const fmt=v=>Number.isFinite(v)?v.toFixed(2):"—";
    const box=this.node("details",undefined,"journal-record");
    box.append(this.node("summary",this.t("Ritm senzori și distribuție estimată · RC5","Sensor cadence and estimated distribution · RC5")));
    box.append(this.node("small",this.t("Raportări distincte HA, prag adaptiv pentru analiză descriptivă. Nu relaxează validarea puterii, degivrării sau echilibrării.","Distinct HA reports, adaptive descriptive review age. Does not relax power, defrost or balancing validation."),"muted"));
    for(const v of data.cadence||[])box.append(this.node("p",v.entity_id+" · "+v.distinct_reports+this.t(" raportări · mediană "," reports · median ")+fmt(v.median_gap_s==null?null:v.median_gap_s/60)+" min · "+this.t("prag orientativ ","review age ")+fmt(v.review_age_s/60)+" min · "+(v.within_review_age?this.t("în interval","within age"):this.t("vechi","aged"))));
    for(const v of data.comparisons||[])box.append(this.node("small",this.t("Tur orientativ: țintă / real / abatere ","Descriptive supply: target / actual / gap ")+fmt(v.target_c)+" / "+fmt(v.supply_c)+" / "+fmt(v.gap_c)+" °C · "+fmt(v.separation_s/60)+this.t(" min între raportări; nu este probă de limitare."," min between reports; not proof of limitation."),"muted"));
    const reasons={source_topology_or_strict_heating_missing:this.t("Lipsește topologia sau o oră completă de încălzire sincronizată","Missing topology or complete aligned heating hour"),variable_or_unknown_circuit_control:this.t("Circuite cu comandă variabilă sau necunoscută","Variable or unknown circuit control"),incomplete_circuit_mapping:this.t("Circuite neasociate complet","Incomplete circuit mapping"),source_isolation_or_room_data_missing:this.t("Izolarea sursei sau datele camerelor lipsesc","Missing source isolation or room evidence"),manual_observation_this_hour:this.t("Observație manuală în ora curentă","Manual observation in current hour"),manual_total_mismatch:this.t("Total debitmetre diferit de debitul sursei raportat la măsurare","Manual flow total differs from source reference at measurement"),need_two_complete_profiles_with_source_total:this.t("Sunt necesare două profile complete cu debitul sursei la măsurare","Two complete profiles with source flow at measurement required"),latest_manual_profile_incomplete_or_incompatible:this.t("Ultimul profil incomplet sau incompatibil","Latest profile incomplete or incompatible"),profiles_too_close:this.t("Profile prea apropiate în timp","Profiles too close in time"),current_source_flow_outside_observed_band:this.t("Debit sursă în afara benzii observate","Source flow outside observed band"),manual_shares_not_stable:this.t("Proporțiile debitelor manuale variază","Manual flow shares vary"),insufficient_evidence:this.t("Date insuficiente","Insufficient evidence")};
    for(const v of data.distribution_review||[])if(v.status!=="conditional_distribution")box.append(this.node("p",v.name+" · "+(reasons[v.status]||v.status)+(Number.isFinite(v.manual_sum_m3h)?" · "+fmt(v.manual_sum_m3h)+" / "+fmt(v.reported_source_reference_m3h)+" m³/h":"")));
    for(const v of data.distribution||[]){
      box.append(this.node("p",v.profiles+this.t(" profile manuale comparabile · vechime "," comparable manual profiles · age ")+fmt(v.age_h)+" h"));
      for(const [id,q] of Object.entries(v.rooms||{}))box.append(this.node("small",(v.room_names?.[id]||id)+" · "+fmt(q.estimated_lmin)+" L/min · "+this.t("interval proporții observate ","observed share range ")+(q.observed_share_range_lmin||[]).map(fmt).join("…")+" L/min","muted"));
    }
    box.append(this.node("small",this.t("Distribuție condiționată de reglaje neschimbate; amplitudinea istorică nu este interval de încredere. Fără comenzi.","Distribution conditional on unchanged settings; historical spread is not a confidence interval. No commands."),"muted"));
    parent.append(box);
  }

  roomPhysicsDetails(parent,data) {
    if(!data?.length)return;
    const fmt=v=>Number.isFinite(v)?v.toFixed(2):"—";
    parent.append(this.node("h3",this.t("Inerție și bilanț termic fizic · experimental","Thermal mass and physical balance · experimental")));
    for(const r of data){
      const inv=r.inventory, o=r.last_observation;
      const d=this.node("details",undefined,"journal-record");d.append(this.node("summary",r.room+" · "+this.t("date la ","data at ")+new Date(r.last_hour*1000).toLocaleString()));
      const names={air:this.t("Aer","Air"),screed:this.t("Șapă","Screed"),wall:this.t("Pereți","Walls")};
      for(const [k,v] of Object.entries(inv.capacity_wh_k||{}))d.append(this.node("p",names[k]+": "+fmt(v/1000)+" kWh/K"));
      d.append(this.node("p",this.t("Capacitate declarată totală aer + șapă + pereți: ","Declared air + screed + wall storage: ")+fmt(inv.declared_storage_wh_k==null?null:inv.declared_storage_wh_k/1000)+" kWh/K"));
      d.append(this.node("small",this.t("Capacitate pentru încălzirea uniformă a maselor declarate, nu inerție efectivă măsurată.","Uniform heating storage of declared masses, not measured effective inertia."),"muted"));
      d.append(this.node("p",this.t("Conductanță exterior / sol: ","Outdoor / ground conductance: ")+fmt(inv.outdoor_h_w_k)+" / "+fmt(inv.ground_h_w_k)+" W/K · "+this.t("pierdere calculată ","calculated loss ")+fmt(o.declared_loss_w)+" W"));
      d.append(this.node("p",this.t("R finisaj / șapă integrală: ","Finish / full screed R: ")+fmt(inv.finish_r_m2k_w)+" / "+fmt(inv.screed_r_m2k_w)+" m²K/W · "+inv.circuit_count+this.t(" circuite · lungime "," circuits · length ")+fmt(inv.pipe_length_m)+" m"));
      d.append(this.node("p",this.t("R izolație tavan / pardoseală: ","Ceiling / floor insulation R: ")+fmt(inv.ceiling_insulation_r_m2k_w)+" / "+fmt(inv.floor_insulation_r_m2k_w)+" m²K/W"));
      d.append(this.node("small",this.t("Scări teoretice: difuzie șapă / RC finisaj ","Theoretical scales: screed diffusion / finish RC ")+fmt(inv.screed_diffusion_scale_h)+" / "+fmt(inv.finish_lumped_scale_h)+" h · "+this.t("nu sunt întârzieri măsurate.","not measured delays."),"muted"));
      if(Number.isFinite(o.allocated_heat_w))d.append(this.node("p",this.t("Aport estimat prin proporția debitului manual: ","Estimated heat by manual flow share: ")+fmt(o.allocated_heat_w)+" W · "+fmt(o.manual_flow_lmin)+" L/min · "+new Date(o.snapshot_at*1000).toLocaleString()));
      else d.append(this.node("small",this.t("Aport neestimat: necesită debite manuale complete și recente, debit sursă compatibil, proprietăți agent și încălzire izolată confirmată.","Heat not estimated: requires recent complete manual flows, compatible source flow, fluid properties and confirmed isolated heating."),"muted"));
      if(r.natural_decay)d.append(this.node("p",this.t("Răcire naturală observată: ","Observed natural cooling: ")+fmt(r.natural_decay.apparent_time_h)+" h · n="+r.natural_decay.count+this.t(" · indicator aparent, nu constantă fizică"," · apparent indicator, not physical constant")));
      for(const m of r.models||[]){
        d.append(this.node("p",m.eligible_examples+this.t(" exemple eligibile · "," eligible examples · ")+({collecting:this.t("Colectare","Collecting"),not_validated:this.t("Nevalidat","Not validated"),out_of_domain:this.t("În afara domeniului învățat","Outside training domain"),holdout_passed:this.t("Test temporal trecut","Temporal test passed")}[m.status]||m.status)));
        if(Number.isFinite(m.test_mae_c))d.append(this.node("small","MAE "+fmt(m.test_mae_c)+" °C · "+this.t("persistență ","persistence ")+fmt(m.persistence_mae_c)+" °C · "+this.t("tendință ","trend ")+fmt(m.trend_mae_c)+" °C · n="+m.test_count,"muted"));
        if(m.calibrated_reference){const q=m.calibrated_reference;d.append(this.node("p",this.t("Model calibrat: capacitate efectivă ","Calibrated model: effective storage ")+fmt(q.effective_storage_wh_k/1000)+" kWh/K · "+this.t("conductanță ","conductance ")+fmt(q.effective_loss_w_k)+" W/K · "+this.t("scară aparentă ","apparent time scale ")+fmt(q.apparent_model_time_h)+" h"));d.append(this.node("small",this.t("Parametri ajustați pe date, nu măsurarea directă a materialelor sau pierderilor.","Data-fitted parameters, not direct measurements of materials or losses."),"muted"));}
        if(Number.isFinite(m.conditional_next_hour_c))d.append(this.node("p",this.t("Estimare orară condiționată: ","Conditional hourly estimate: ")+fmt(m.conditional_next_hour_c)+" °C"));
      }
      parent.append(d);
    }
  }

  roomModelDetails(parent,data) {
    if(!data)return;
    const fmt=v=>Number.isFinite(v)?v.toFixed(2):"—";
    parent.append(this.node("h3",this.t("Model termic experimental pe cameră","Experimental room thermal model")));
    parent.append(this.node("small",this.t("Validare cronologică separată de învățare. Întârzierea selectată este asociativă, nu timpul fizic al șapei. Nicio recomandare automată.","Chronological validation separate from training. Selected lag is associative, not the physical slab time constant. No automatic adjustment."),"muted"));
    const statuses={collecting:this.t("Colectare date","Collecting evidence"),insufficient_variation:this.t("Variație insuficientă","Insufficient variation"),out_of_domain:this.t("Condiții în afara datelor de învățare","Conditions outside training domain"),not_validated:this.t("Nu depășește modelele simple","Does not outperform simple baselines"),holdout_passed:this.t("Test temporal independent trecut (experimental)","Temporal holdout passed (experimental)")};
    for(const m of data.models||[]){
      parent.append(this.node("p",m.room+" · "+m.eligible_examples+this.t(" exemple eligibile · "," eligible examples · ")+(statuses[m.status]||m.status)));
      if(m.test)parent.append(this.node("small",this.t("Întârziere candidată ","Candidate lag ")+m.candidate_lag_h+" h · MAE "+fmt(m.test.mae_c)+" °C · "+this.t("bază persistență ","persistence baseline ")+fmt(m.test.persistence_mae_c)+" °C · "+this.t("bază tendință ","trend baseline ")+fmt(m.test.trend_mae_c)+" °C · n="+m.test.count,"muted"));
      if(m.conditional_next_hour){const q=m.conditional_next_hour;parent.append(this.node("p",this.t("Estimare condiționată pentru ora următoare: ","Conditional next-hour estimate: ")+fmt(q.mean_temperature_c)+" °C · "+new Date(q.start*1000).toLocaleString()+this.t(" · numai dacă regimul rămâne comparabil."," · only if operating conditions remain comparable.")));}
    }
    if(!data.models?.length)parent.append(this.node("p",this.t("Nu există încă ferestre complete pentru model.","No complete model windows yet."),"muted"));
    for(const v of data.daylight_associations||[])parent.append(this.node("p",v.room+" · "+this.t("Încălzire relativă mai mare ziua: ","Greater relative warming in daylight: ")+fmt(v.difference_c_h)+" °C/h · "+v.day_count+"/"+v.night_count+this.t(" ore zi/noapte. Verifică soarele și aporturile interne; cauza nu este confirmată."," day/night hours. Review sunlight and internal gains; cause is unconfirmed.")));
  }

  thermalResponseDetails(parent,data) {
    if(!data)return;
    const fmt=v=>Number.isFinite(v)?v.toFixed(2):"—";
    parent.append(this.node("h3",this.t("Răspuns termic observat · RC3","Observed thermal response · RC3")));
    parent.append(this.node("p",this.t("Observații pe intervale de 3 ore, fără predicții sau reglaje automate. Se separă regimurile, sursele și condițiile hidraulice.","Three-hour observations, not predictions or automatic adjustments. Operating modes, sources and hydraulic conditions are separated."),"muted"));
    const modes={heating:this.t("Încălzire","Heating"),heating_defrost_unverified:this.t("Încălzire, degivrare neconfirmată","Heating, defrost unverified"),off:this.t("Oprit","Off"),defrost:this.t("Degivrare","Defrost"),cooling:this.t("Răcire","Cooling"),dhw:this.t("Apă caldă","DHW"),standby:this.t("Așteptare","Standby"),unknown:this.t("Necunoscut","Unknown")};
    for(const s of data.sources||[]){
      parent.append(this.node("p",s.name+" · "+Object.entries(s.regimes||{}).map(([m,n])=>(modes[m]||m)+": "+n).join(" · ")+" · "+this.t("eșantioane hidraulice sincronizate ","aligned hydraulic samples ")+s.matched_heating_slots));
      const capacity=s.latest_capacity_context;
      if(capacity){
        parent.append(this.node("p",capacity.model+" · A"+fmt(capacity.outdoor_c)+"/W"+fmt(capacity.supply_c)+" · "+(capacity.basis==="table_point"?this.t("Punct documentat","Documented point"):this.t("Interpolare orientativă","Illustrative interpolation"))+" · "+new Date(s.latest_capacity_at*1000).toLocaleString()));
        const modes={minimum:this.t("Minim","Minimum"),normal:this.t("Normal","Normal"),maximum:this.t("Maxim","Maximum")};
        for(const [k,v] of Object.entries(capacity.modes||{}))parent.append(this.node("small",modes[k]+" · "+fmt(v.thermal_kw)+" kW "+this.t("termic","thermal")+" / "+fmt(v.electric_kw)+" kW "+this.t("electric","electric")+" · COP "+fmt(v.cop),"muted"));
        parent.append(this.node("small",this.t("Referințe de laborator, nu puteri reale măsurate sau limite ale compresorului.","Laboratory references, not measured output or compressor limits."),"muted"));
      }
      const ctx=s.latest_controller_context;
      if(ctx){
        if(Number.isFinite(ctx.illustrative_curve_c))parent.append(this.node("small",this.t("Curba declarată ","Declared curve ")+ctx.declared_curve+" · "+fmt(ctx.illustrative_curve_c)+" °C · "+this.t("referință ilustrativă, nu țintă citită","illustrative reference, not target readback"),"muted"));
        const flags={floor_heating_high_curve_declared:this.t("IPAT cu regim de curbă înalt declarat: verifică setarea","Floor heating with high curve declared: review setting"),review_temperature_control_mode:this.t("Verifică regimul apă/aer/termostat declarat","Review declared water/room/thermostat mode"),below_declared_heating_threshold:this.t("Exterior sub pragul inferior declarat de încălzire","Outdoor below declared heating threshold"),above_declared_heating_threshold:this.t("Exterior peste pragul superior declarat de încălzire","Outdoor above declared heating threshold"),within_declared_ahs_outdoor_condition:this.t("Condiție exterioară AHS îndeplinită; pornirea nu este confirmată","AHS outdoor condition met; operation not confirmed")};
        for(const f of ctx.findings||[])parent.append(this.node("small",flags[f]||f,"muted"));
      }
      const c=s.controller_observations;
      const controlLabels={target_supply_gap_c:[this.t("Țintă tur − tur real","Supply target − actual"),"°C"],frequency_gap_hz:[this.t("Frecvență cerută − reală","Requested − actual frequency"),"Hz"],pump_pwm_pct:[this.t("Semnal PWM raportat","Reported PWM signal"),"%"]};
      for(const [k,m] of Object.entries(c?.heating||{})){const label=controlLabels[k];if(label)parent.append(this.node("small",label[0]+" · "+fmt(m.mean)+" "+label[1]+" · "+m.count+this.t(" eșantioane"," samples"),"muted"));}
      const aux=c?.auxiliary_request_samples;
      if(aux&&(aux.requested||aux.not_requested))parent.append(this.node("small",this.t("Cerere AHS / fără cerere: ","AHS requested / not requested: ")+(aux.requested||0)+"/"+(aux.not_requested||0)+this.t(" · nu confirmă funcționarea sursei auxiliare."," · does not confirm auxiliary source operation."),"muted"));
      if(c?.heating?.pump_pwm_pct)parent.append(this.node("small",this.t("PWM este semnal raportat, nu turație calculată. Sensul și curba depind de circulator.","PWM is a reported signal, not calculated speed. Polarity and curve depend on the pump."),"muted"));
      for(const [k,b] of Object.entries(c?.pwm_flow_bands||{}))parent.append(this.node("small",this.t("PWM raportat ","Reported PWM ")+k+"–"+(Number(k)+10)+"% · "+fmt(b.mean_flow_m3h)+" m³/h · n="+b.count+this.t(" · asociere, nu curbă de pompă măsurată"," · association, not a measured pump curve"),"muted"));
      const q=s.equipment_flow_review;
      if(q)parent.append(this.node("small",q.model+" · "+this.t("Debit publicat ","Published flow ")+q.range_m3h.join("–")+" m³/h · "+this.t("sub / în / peste: ","below / within / above: ")+q.below+"/"+q.within+"/"+q.above+this.t(" eșantioane. Verifică măsurarea, nu modifica automat debitul."," samples. Review measurement; do not adjust flow automatically."),"muted"));
    }
    for(const v of data.room_responses||[]){
      const label=v.regime==="observed_heating"?this.t("Încălzire","Heating"):this.t("Oprire raportată","Reported off");
      const band=(n,step,unit)=>Number.isFinite(n)?fmt(n)+"–"+fmt(n+step)+" "+unit:"—";
      const text=v.room+" · "+label+" · "+fmt(v.median_rate_c_h)+" °C/h · "+v.windows+this.t(" intervale"," windows")+" · "+this.t("exterior ","outdoor ")+band(v.outdoor_band_start_c,5,"°C")+" · "+this.t("tur ","supply ")+band(v.supply_band_start_c,5,"°C")+" · "+this.t("debit ","flow ")+band(v.flow_band_start_m3h,.25,"m³/h")+" · "+(v.status==="observed_pattern"?this.t("Tipar observat","Observed pattern"):this.t("Date în colectare","Collecting evidence"));
      parent.append(this.node("p",text));
    }
    if(!data.room_responses?.length)parent.append(this.node("p",this.t("Date insuficiente pentru compararea răspunsului camerelor.","Insufficient evidence to compare room responses."),"muted"));
    for(const v of data.sensor_cadence||[])parent.append(this.node("small",v.room+" · "+v.entity_id+" · "+v.distinct_reports+this.t(" raportări observate · interval median "," observed reports · median gap ")+fmt(v.median_observed_gap_min)+" min","muted"));
  }

  qualityAndAdaptiveDetails(parent,a,names) {
    if(a.directional_reassessment?.status==="manual_review")parent.append(this.node("p",this.t("48 h reevaluate: direcții noi de verificat manual. Învățarea efectului anterior este separată; fără calcul numeric de debit.","48 h reassessed: new directions for manual review. Previous-effect learning is separate; no numerical flow calculation."),"muted"));
    const labels={isolated_spike:this.t("Salt izolat de minimum 3°C","Isolated jump of at least 3°C"),flat_with_changing_peers:this.t("Valoare constantă 24 h — notă informativă, normală la pardoseală (inerție termică)","Flat for 24 h — informative note, normal with floor heating (thermal inertia)"),large_room_excursion:this.t("Variație mare față de celelalte camere","Large excursion relative to other rooms"),insufficient_room_coverage:this.t("Date insuficiente pentru această cameră","Insufficient observations for this room")};
    for(const [rid,q] of Object.entries(a.sensor_quality||{})){
      const flatOnly=(q.flags||[]).length>0&&(q.flags||[]).every(f=>f==="flat_with_changing_peers");
      parent.append(this.node("p",(names.get(rid)||rid)+" · "+(q.flags||[]).map(f=>labels[f]||f).join(" · ")+
        (flatOnly?this.t(" · nu blochează recomandările"," · does not block advice"):
         q.directional_status==="warning"?this.t(" · Avertisment, analiza continuă"," · Warning, analysis continues"):
         q.directional_status==="excluded"?this.t(" · Cameră exclusă temporar, restul casei continuă"," · Room temporarily excluded, the rest of the house continues"):""),"muted"));
    }
    if(Object.keys(a.sensor_quality||{}).length)parent.append(this.node("small",this.t("O valoare constantă 24 h poate fi temperatura reală a unei pardoseli cu inerție mare: e o notă informativă, nu un defect confirmat și nu blochează reglajul celorlalte camere. Istoricul original rămâne neschimbat.","A flat 24 h value can be the real temperature of a high-inertia floor: it is an informative note, not a confirmed fault, and does not block adjustments for the other rooms. Original history is unchanged."),"muted"));
    const q=a.primary_review;
    const gaps=a.observation_gaps;
    if(gaps?.missing_slots)parent.append(this.node("small",this.t("Intervale fără date: ","Missing slots: ")+gaps.missing_slots+" · "+this.t("gol maxim: ","longest gap: ")+gaps.longest_gap_minutes+" min. "+this.t("Nu sunt completate sau interpretate ca debit zero.","Not filled or interpreted as zero flow."),"muted"));
    if(q?.primary_source_name){
      parent.append(this.node("p",this.t("Sursă principală: ","Primary source: ")+q.primary_source_name+" · "+this.t("reglaj manual consultativ, nu izolare hidraulică demonstrată","advisory manual adjustment, not proven hydraulic isolation"),"muted"));
      if(q.used_blocks_per_day)parent.append(this.node("small",this.t("Intervale folosite pe zi: ","Blocks used per day: ")+q.used_blocks_per_day.map(n=>n+"/4").join(" · ")+" · "+this.t("confirmare sursă necesară","source confirmation required"),"muted"));
      if(q.recovery_excluded_slots)parent.append(this.node("small",this.t("Eșantioane excluse pentru stabilizare după goluri: ","Samples excluded for recovery after gaps: ")+q.recovery_excluded_slots,"muted"));
      const reasons={insufficient_comparable_blocks:this.t("Prea puține intervale comparabile după excluderi.","Too few comparable blocks after exclusions."),awaiting_recovery:this.t("Așteaptă revenirea și stabilizarea după lipsa datelor.","Wait for observation recovery and settling."),relative_error_not_persistent:this.t("Abaterile relative nu sunt suficient de persistente.","Relative errors are not sufficiently persistent."),insufficient_daily_coverage:this.t("Acoperire zilnică insuficientă.","Insufficient daily coverage.")};
      if(q.status==="blocked"&&reasons[q.reason])parent.append(this.node("small",reasons[q.reason],"muted"));
      if(this.viewMode==="expert"&&q.blocks)for(const b of q.blocks)parent.append(this.node("small",new Date(b.start*1000).toLocaleString()+" · "+({used:this.t("folosit","used"),other_operation:this.t("alt regim / sursă","other mode/source"),insufficient_or_recovery:this.t("date insuficiente / stabilizare","insufficient data/recovery"),low_heating_load:this.t("sarcină mică","low heating load")}[b.status]||b.status)+(Number.isFinite(b.outdoor_c)?" · "+b.outdoor_c.toFixed(1)+" °C":""),"muted"));
    }
    if(a.advice_basis==="adaptive_relative"){
      parent.append(this.node("p",q?.status==="eligible"?this.t("Abateri relative persistente în condiții comparabile. Verifică un singur reglaj manual reversibil; fără valoare calculată în L/min.","Persistent relative errors under comparable conditions. Review one reversible manual trial; no calculated L/min."):this.t("Analiză adaptivă experimentală: abatere relativă stabilă în toate cele 8 intervale. Verifică regimul real și aporturile de căldură. Fără calcul de debit.","Experimental adaptive review: stable relative error in all eight blocks. Review actual operation and heat gains. No quantitative flow calculation."),"muted"));
      if(Number.isFinite(a.weather_diagnostics?.daily_difference_c))parent.append(this.node("small",this.t("Diferența mediilor de 24 h: ","Difference between 24 h means: ")+a.weather_diagnostics.daily_difference_c.toFixed(2)+" °C","muted"));
    }else if(a.adaptive_review?.status==="blocked"){
      parent.append(this.node("small",a.adaptive_review.reason==="source_or_mode_unconfirmed"?this.t("Analiza adaptivă necesită regim meteo și sursă confirmată.","Adaptive review requires weather compensation and confirmed source."):this.t("Dovezile relative sau condițiile termice nu permit analiza adaptivă.","Relative evidence or heating conditions do not qualify for adaptive review."),"muted"));
    }
  }

  adviceReviewKey(entry,id,a) {
    return entry.entry_id+":"+entry.revision+":"+id+":"+a.window_end+":"+JSON.stringify(a.rooms)+":"+(a.advice_basis||"standard")+":"+JSON.stringify(a.primary_review||null);
  }

  appendAdviceConfirmation(zone,key,a) {
        const review=this.node("label",this.t("Confirm că în intervalul analizat a funcționat încălzirea normal, fără reglaje neînregistrate, ferestre deschise prelungit sau aporturi neobișnuite de căldură.","I confirm normal heating during this interval, without unlogged adjustments, prolonged open windows or unusual heat gains."));
        const cb=this.node("input");cb.type="checkbox";review.prepend(cb);zone.append(review);
        let sourceCheck=null;
        if(a?.primary_review?.status==="eligible"){
          const label=this.node("label",this.t("Confirm că în intervalele folosite a încălzit sursa principală ","I confirm the primary source heated during the used blocks: ")+a.primary_review.primary_source_name+this.t(", fără aportul altei surse; verific debitul și limitele înainte de orice reglaj.",", without heat from another source; I will check flow and limits before any adjustment."));
          sourceCheck=this.node("input");sourceCheck.type="checkbox";label.prepend(sourceCheck);zone.append(label);
        }
        const ready=()=>cb.checked&&(!sourceCheck||sourceCheck.checked);
        const b=this.setupButton(zone,this.t("Verifică recomandările","Review suggestions"),()=>{if(ready()){this.reviewedWindows.add(key);this.render();}});b.disabled=true;
        const update=()=>{b.disabled=!ready();};cb.addEventListener("change",update);sourceCheck?.addEventListener("change",update);
  }

  flowAdviceGate(entry) {
    // Rendered AFTER the manifolds: meters and per-loop advice come first on
    // the flows page; this card carries the actionable status plus the
    // folded analysis details (day/night means, quality notes).
    const box=this.node("section",undefined,"card advice-card flow-advice-gate");
    box.append(this.node("h3",this.t("Analiză și pași următori","Analysis and next steps")));
    if(this.displayMode!=="heating"){
      box.append(this.node("p",this.t("Reglajele consultative sunt disponibile doar pentru încălzire.","Advisory adjustments are available for heating only.")));
      return box;
    }
    const rows=Object.entries(entry.balance_advice||{});
    if(!rows.length)box.append(this.node("p",this.t("Încă nu există o analiză pentru această zonă. Acum: verifică distribuitorul, circuitele și camerele de mai sus și înregistrează debitele inițiale în formularul de sub distribuitor; colectarea de 48 h (nopți comparabile) pornește automat, iar recomandările vor apărea lângă fiecare debitmetru, vizibile nonstop.","No analysis exists for this zone yet. Now: check the manifold, loops and rooms above and record the initial flows in the form under the manifold; the 48 h collection (comparable nights) starts automatically and advice will appear beside every meter, visible at all times.")));
    for(const [id,a] of rows){
      const zone=this.node("div",undefined,"advice-zone");
      zone.append(this.node("strong",a.name||this.t("Zonă de încălzire","Heating zone")));
      this.appendAdviceStatus(zone,entry,a);
      this.appendAdviceEvidence(zone,a);
      const details=this.node("details",undefined,"analysis-details");
      details.append(this.node("summary",this.t("Detalii analiză · medii zi/noapte, avertismente","Analysis details · day/night means, warnings")));
      this.appendBalanceReference(details,a);
      this.qualityAndAdaptiveDetails(details,a,new Map((entry.topology.rooms||[]).map(r=>[r.id,r.name])));
      if(details.childNodes.length>1)zone.append(details);
      if(a.status==="review_conditions"){
        const key=this.adviceReviewKey(entry,id,a);
        if(a.advice_basis==="night_relative")zone.append(this.node("p",this.t("Indicații actualizate automat din nopți comparabile; verifică fizic înainte de reglaj. Reglajul îl poți face ziua: recomandarea rămâne vizibilă.","Directions update automatically from comparable nights; verify locally before adjusting. You can adjust during the day: the advice stays visible.")));
        else if(this.reviewedWindows.has(key))zone.append(this.node("p",this.t("Analiză confirmată. Indicațiile apar lângă circuitele de mai sus.","Analysis confirmed. Directions appear beside the loops above.")));
        else this.appendAdviceConfirmation(zone,key,a);
        for(const [rid,q] of Object.entries(a.sensor_quality||{})){
          if(q.directional_status!=="warning")continue;
          const name=entry.topology.rooms.find(r=>r.id===rid)?.name||rid;
          const qualityKey="quality:"+key+":"+rid;
          if(this.reviewedWindows.has(qualityKey))zone.append(this.node("small",this.t("Citire confirmată pentru această analiză: ","Reading acknowledged for this analysis: ")+name,"muted"));
          else {const save=async decision=>{try{entry.room_quality_overrides=await this._hass.callWS({type:"hyundai_controller_thermelyvo/room_quality_override",entry_id:entry.entry_id,room_id:rid,decision,confirmed:true});this.reviewedWindows.add(qualityKey);}catch(e){this.reportActionError(e?.message||this.t("Decizie nesalvată","Decision not saved"),"room_quality_override");return;}await this.refresh();this.render();};
            const b=this.node("button",this.t("Senzorul e bun, asta e temperatura: ","Sensor is fine, this is the temperature: ")+name);b.type="button";b.onclick=()=>save("confirmed_ok");zone.append(b);
            const x=this.node("button",this.t("Exclude camera din calcul: ","Exclude room from calculation: ")+name);x.type="button";x.onclick=()=>save("excluded");zone.append(x);}
        }
      }
      if(!entry.adjustment_session&&a.status==="review_conditions"){
        for(const m of entry.topology.manifolds.filter(m=>m.zone_id===id&&entry.hub_hydraulic?.[m.id]?.reference)){
          const controls=this.node("div");
          const start=this.node("button",this.t("Începe reglajele","Start adjustments"));start.type="button";
          start.onclick=()=>this.adjustmentSessionAction(entry,m,"start",start);
          const keep=this.node("button",this.t("Continuă monitorizarea","Continue monitoring"));keep.type="button";
          keep.onclick=()=>this.adjustmentSessionAction(entry,m,"continue",keep);
          controls.append(start);if(a.advice_basis!=="night_relative")controls.append(keep);zone.append(controls);
        }
      }
      box.append(zone);
    }
    return box;
  }
  loopAdvice(entry,manifold,circuit) {
    const a=entry.balance_advice?.[manifold.zone_id];
    const r=a?.rooms?.[circuit.room_id];
    if(this.displayMode!=="heating")return null;
    if(a?.status!=="review_conditions"||
       !r?.circuits?.some(c=>c.id===circuit.id&&c.manifold_id===manifold.id))
      return {status:"pending",row:r||null,zone:a||null};
    const key=this.adviceReviewKey(entry,manifold.zone_id,a);
    if(a.advice_basis!=="night_relative"&&!this.reviewedWindows.has(key))return {status:"review"};
    const shared=!!r.shared_room_ids?.length;
    const candidate=r.direction==="observe"&&!r.effect_guard?r.review_candidate:null;
    const c=r.circuits.find(c=>c.id===circuit.id);
    const direction=r.effect_guard?"observe":candidate?.direction||(r.persistence_guard?"observe":r.direction);
    if(c?.direction_limit==="fully_open"||(direction==="increase"&&entry.valve_positions?.[circuit.id]?.fully_open===true))return {status:"fully_open",row:r,zone:a};
    if(!["increase","decrease","hold","observe"].includes(direction))return null;
    const count=r.circuits.length;
    const reference=(r.shared_room_ids||[]).find(id=>a.sensor_quality?.[id]?.directional_status==="warning")||circuit.room_id;
    const qualityConfirmed=this.reviewedWindows.has("quality:"+key+":"+reference);
    return {status:direction,shared,count,candidate,row:r,zone:a,qualityConfirmed};
  }

  appendLoopAdvice(loop,advice) {
    if(!advice)return;
    const labels={
      review:this.t("Confirmă analiza","Confirm analysis"),
      increase:this.t("Crește debitul","Increase flow"),
      decrease:this.t("Redu debitul","Reduce flow"),
      hold:this.t("Menține debitul","Keep flow"),
      observe:this.t("Continuă analiza","Continue analysis"),
      pending:this.t("În analiză","Analysing"),
      fully_open:this.t("Deschis complet","Fully open")
    };
    const multi=advice.count>1&&["increase","decrease"].includes(advice.status);
    const label=advice.status==="observe"&&advice.row?.sensor_quality_status==="excluded"?this.t("Verifică senzorul","Review sensor"):advice.status==="observe"&&advice.row?.effect_guard?this.t("Evaluează reglajul","Review adjustment"):labels[advice.status];
    const mark=this.node("div",undefined,"loop-advice");mark.dataset.adviceStatus=advice.status;
    mark.append(this.node("strong",label));
    if(advice.status==="review"){loop.append(mark);return;}
    if(advice.status==="pending"){
      const evidence=advice.zone?this.adviceEvidence(advice.zone):{comparableNights:null};
      mark.append(this.node("small",evidence.comparableNights!==null?
        evidence.comparableNights+this.t(" nopți comparabile · pașii sunt sub distribuitoare"," comparable nights · next steps are below the manifolds"):
        this.t("Colectare în curs · pașii sunt sub distribuitoare","Collecting · next steps are below the manifolds")));
      loop.append(mark);return;
    }
    if(advice.candidate)mark.append(this.node("small",advice.candidate.prior_effect_unresolved?
      this.t("Pas mic recomandat · efectul reglajului anterior încă neevaluat","Small step recommended · prior adjustment effect not yet reviewed"):
      this.t("Probă manuală","Manual trial")));
    if(advice.status==="fully_open")mark.append(this.node("small",this.t("Redistribuire","Redistribution")));
    const delta=advice.row?.balance_reference_delta_c??advice.row?.relative_error_c;
    if(Number.isFinite(delta))mark.append(this.node("small",(delta>0?"+":"")+delta.toFixed(2)+"°C"));
    // Confidence and evidence size belong beside the meter, visible
    // without opening details: the user must see how firm the direction
    // is at the moment he decides to touch the flowmeter.
    const visibleConfidence=this.confidenceLabel(advice.row?.confidence??advice.candidate?.confidence);
    const visibleNights=advice.row?.comparable_nights??advice.row?.night_evidence?.comparable_nights;
    if(visibleConfidence!==null||Number.isFinite(visibleNights))
      mark.append(this.node("small",(visibleConfidence!==null?this.t("Încredere ","Confidence ")+visibleConfidence:"")+
        (visibleConfidence!==null&&Number.isFinite(visibleNights)?" · ":"")+
        (Number.isFinite(visibleNights)?this.t("din ","from ")+visibleNights+this.t(" nopți comparabile"," comparable nights"):"")));
    if(advice.status==="observe"&&!advice.candidate){
      // Exact reason, never a vague "continue analysis": what is
      // missing and when this room can become actionable.
      const reason=advice.row?.observe_reason;
      const residuals=advice.row?.night_evidence?.night_residuals_c;
      const spread=Array.isArray(residuals)&&residuals.length?
        " ("+residuals.map(v=>(v>0?"+":"")+v.toFixed(2)).join(" / ")+"°C)":"";
      const text=reason==="nights_disagree_around_tolerance"?
          this.t("Diferență neclară între nopți","Unclear difference between nights")+spread+
          this.t(" · prag ±0,50°C; reevaluare orară, următoarea noapte comparabilă poate decide"," · ±0.50°C threshold; hourly reassessment, the next comparable night may decide"):
        reason==="prior_effect_review"||advice.row?.effect_guard?
          this.t("Evaluează efectul ultimului reglaj înainte de alt reglaj pe acest circuit","Review the last adjustment effect before adjusting this loop again"):
        reason==="sensor_quality_excluded"||advice.row?.sensor_quality_status==="excluded"?
          this.t("Verifică senzorul acestei camere; restul casei își păstrează recomandările","Review this room sensor; the rest of the house keeps its advice"):
        reason==="current_sensor_missing"?
          this.t("Senzorul camerei nu raportează acum; recomandarea revine când raportează din nou","The room sensor is not reporting now; advice returns when it reports again"):
          this.t("Mai e nevoie de nopți comparabile; reevaluare orară, fără expirare","More comparable nights are needed; hourly reassessment, no expiry");
      mark.append(this.node("small",text));
    }
    const detail=this.node("details");detail.append(this.node("summary",this.t("Detalii","Details")));
    if(advice.status==="fully_open")detail.append(this.node("small",this.t("Nu mai deschide. Verifică redistribuirea debitului prin celelalte circuite.","Do not open further. Review redistribution through the other loops.")));
    if(advice.shared)detail.append(this.node("small",this.t("Senzor comun · direcție comună","Shared sensor · shared direction")));
    else if(multi)detail.append(this.node("small",this.t("Direcția camerei · o buclă pe rând","Room direction · one loop at a time")));
    if(advice.candidate)detail.append(this.node("small",advice.candidate.prior_effect_unresolved?this.t("Reevaluare cumulativă · efect anterior neizolat","Cumulative reassessment · previous effect not isolated"):advice.candidate.basis==="comfort"?this.t("Candidat: abatere de la țintă","Candidate: target deviation"):this.t("Candidat: abatere relativă","Candidate: relative deviation")));
    if(["increase","decrease"].includes(advice.status))detail.append(this.node("small",this.t("Verifică debitul · fără pas numeric","Check flow · no numerical step")));
    if(Number.isFinite(advice.row?.mean_error_c))detail.append(this.node("small",this.t("Față de țintă: ","From target: ")+(advice.row.mean_error_c>0?"+":"")+advice.row.mean_error_c.toFixed(2)+"°C"));
    const loopConfidence=this.confidenceLabel(advice.row?.confidence??advice.row?.confidence_score??advice.zone?.confidence??advice.zone?.confidence_score);
    if(loopConfidence!==null)detail.append(this.node("small",this.t("Scor de încredere: ","Confidence score: ")+loopConfidence));
    const loopNights=advice.row?.night_evidence?.comparable_nights??advice.row?.comparable_nights;
    if(Number.isFinite(loopNights))detail.append(this.node("small",this.t("Din ","From ")+loopNights+this.t(" nopți comparabile"," comparable nights")));
    if(advice.row?.sensor_quality_status==="warning")detail.append(this.node("small",advice.qualityConfirmed?this.t("Citire confirmată de tine","Reading acknowledged by you"):this.t("Valoare constantă 24 h · notă informativă (inerție pardoseală), nu blochează reglajul","Flat 24 h value · informative note (floor inertia), does not block adjustment"),"muted"));
    if(advice.status==="observe"&&!advice.candidate)detail.append(this.node("small",advice.row?.sensor_quality_status==="excluded"?this.t("Verifică senzorul acestei camere","Review this room sensor"):advice.row?.effect_guard?this.t("Evaluează ultimul reglaj","Review prior adjustment"):this.t("Direcție insuficient susținută","Direction not sufficiently supported")));
    mark.append(detail);
    loop.append(mark);
  }

  appendNightReview(parent,a) {
    if(a.status==="adjustment_in_progress")return;
    const c=a.night_cycle||{}, n=a.night_review||{}, settings=a.night_settings||{};
    const box=this.node("div",undefined,"journal-record");
    const hour=h=>String(h).padStart(2,"0")+":00";
    box.append(this.node("strong",this.t("Analiză nocturnă prioritară","Night-first review")+" · "+hour(settings.start??n.start_hour??18)+"–"+hour(settings.end??n.end_hour??8)));
    if(Number.isFinite(c.elapsed_hours))box.append(this.node("small",this.t("Colectare cumulativă: ","Cumulative collection: ")+c.elapsed_hours.toFixed(1)+this.t(" h · monitorizarea continuă fără expirare; după primele 48 h recomandările se actualizează orar"," h · monitoring continues without expiry; after the first 48 h advice updates hourly"),"muted"));
    const earliest=c.earliest_review_at??a.earliest_review_at;
    if(Number.isFinite(earliest))box.append(this.node("small",earliest*1000<=Date.now()?
      this.t("Termenul minim de 48 h a trecut; reevaluare orară.","The 48 h minimum has passed; hourly reassessment."):
      this.t("Poate decide cel mai devreme: ","Earliest decision: ")+new Date(earliest*1000).toLocaleString(),"muted"));
    const evidence=this.adviceEvidence(a);
    const status=c.status==="expired"?this.t("48 h au trecut: monitorizarea continuă fără expirare și recomandările se actualizează orar; un ciclu nou începe după un reglaj manual confirmat și salvarea noilor debite.","48 h have passed: monitoring continues without expiry and advice updates hourly; a new cycle starts after a confirmed manual adjustment and saving the new flows."):
      c.status==="collecting"?this.t("Colectare automată · prima analiză după minimum 48 h (nopți comparabile). Până atunci nu regla după temperaturile de zi.","Automatic collection · first review after at least 48 h (comparable nights). Until then do not adjust from daytime temperatures."):
      c.status==="unconfirmed_intervention"?this.t("Reglaj neconfirmat: verifică jurnalul și salvează citirile, ca monitorizarea să continue pe baza corectă.","Unconfirmed adjustment: review the journal and save the readings so monitoring continues on the right basis."):
      n.status==="observed"?this.t("Recomandări actualizate automat din date nocturne comparabile, vizibile nonstop lângă debitmetre.","Advice updated automatically from comparable nights, visible at all times beside the meters."):
      (this.nightBlockerText(a)||(this.t("Încă nu sunt destule nopți comparabile pentru un verdict","Not enough comparable nights for a verdict yet")+
        (evidence.comparableNights!==null?" ("+evidence.comparableNights+this.t(" până acum"," so far")+")":"")+
        this.t(". Verifică senzorii, lasă încălzirea normală și nu regla după zi. Colectarea continuă fără expirare.",". Check the sensors, keep normal heating and do not adjust from daytime data. Collection continues without expiry.")));
    box.append(this.node("p",status,"muted"));
    if(Number.isFinite(n.flow_validated_nights)&&n.flow_validated_nights>0){
      const threshold=Number.isFinite(n.flow_evidence_threshold_m3h)?n.flow_evidence_threshold_m3h.toFixed(2):"0.30";
      box.append(this.node("small",this.t("Dovadă debit: ","Flow evidence: ")+n.flow_validated_nights+
        this.t(" nopți validate retroactiv cu debitul stocat (≥"," nights validated retroactively with the stored flow (≥")+threshold+
        this.t(" m³/h), nu cu regimul raportat. Marcarea rămâne în jurnal/raport."," m³/h), not with the reported operating mode. The marking stays in the journal/report."),"muted"));
    }
    const retention=c.retention||{};
    if(retention.truncated){
      box.append(this.node("small",this.t("Istoric: datele de la începutul ciclului au ieșit din retenția de ","History: data from the start of the cycle has left the ")+(retention.retention_days||14)+
        this.t(" zile; verdictul folosește doar nopțile recente. Monitorizarea continuă fără expirare.","-day retention; the verdict uses recent nights only. Monitoring continues without expiry."),"status-warm"));
    }else if(retention.warning&&Number.isFinite(retention.truncates_at)){
      box.append(this.node("small",this.t("Avertisment istoric: datele de la începutul ciclului ies din retenția de ","History warning: data from the start of the cycle leaves the ")+(retention.retention_days||14)+
        this.t(" zile la ","-day retention on ")+new Date(retention.truncates_at*1000).toLocaleString()+
        this.t("; după aceea verdictul folosește doar nopțile recente. Dacă vrei concluzia pe tot ciclul, reglează sau înregistrează debitele înainte.","; after that the verdict uses recent nights only. To keep the conclusion over the whole cycle, adjust or record the flows before then."),"status-warm"));
    }
    const nights=n.nights||[];
    if(nights.length){
      const counts=[["temperature_coverage",this.t("Nopți cu temperaturi lipsă","Nights with missing temperatures")],["operating_evidence_missing",this.t("Nopți cu regim neconfirmat","Nights with unconfirmed operation")],["conflicting_operation",this.t("Nopți cu alt regim/sursă","Nights with other operation/source")]];
      for(const [code,label] of counts){const count=nights.filter(x=>x.reason===code).length;if(count)box.append(this.node("small",label+": "+count,"muted"));}
    }
    const fmt=v=>Number.isFinite(v)?v.toFixed(2)+"°C":"—";
    const saved=a.night_previous;
    if(saved){
      box.append(this.node("p",(saved.final?this.t("Raport final salvat","Saved final report"):this.t("Ultimul raport disponibil · final incomplet","Last available report · incomplete final"))+" · "+new Date(saved.report_end*1000).toLocaleString()+" · "+this.t("Istoric, nu recomandare nouă","Historical, not new advice"),"muted"));
    }
    const rows=saved?Object.entries(saved.rooms||{}).map(([id,r])=>[id,{name:r.name,night_evidence:r.evidence}]):Object.entries(a.rooms||{});
    for(const [id,r] of rows){
      const e=r.night_evidence;
      if(!e||!Number.isFinite(e.valid_nights))continue;
      box.append(this.node("small",(r.name||id)+" · "+this.t("Zi ","Day ")+fmt(e.day_mean_c)+" · "+this.t("Noapte ","Night ")+fmt(e.night_mean_c)+" · Δ "+fmt(e.day_minus_night_c)+" · "+this.t("Nopți comparabile/valide: ","Comparable/valid nights: ")+e.comparable_nights+"/"+e.valid_nights,"muted"));
    }
    parent.append(box);
  }

  appendBalanceReference(parent,a) {
    if(a.advice_basis==="night_relative"){this.appendNightReview(parent,a);return;}
    const r=a.balance_reference;
    if(!r||a.status==="adjustment_in_progress")return;
    const box=this.node("div",undefined,"journal-record");
    if(r.mode==="individual_targets"){
      box.append(this.node("small",this.t("Ținte diferite: echilibrare după abaterile față de țintele individuale.","Different targets: balance using deviations from individual targets."),"muted"));
      parent.append(box);return;
    }
    const f=v=>Number.isFinite(v)?v.toFixed(2)+"°C":"—";
    box.append(this.node("strong",this.t("Temperatură de echilibrare calculată: ","Calculated balance temperature: ")+f(r.reference_c)));
    box.append(this.node("small",this.t("Bandă ±0,5°C: ","Band ±0.5°C: ")+f(r.lower_c)+" – "+f(r.upper_c)+" · "+r.within_count+"/"+r.references+this.t(" referințe în bandă"," references in band")));
    box.append(this.node("small",this.t("Țintă finală de confort: ","Final comfort target: ")+f(r.comfort_target_c)+" · "+r.hours.toFixed(1)+" h"));
    box.append(this.node("p",r.status==="balanced"?this.t("Echilibru termic validat pe 24 h. Urmează reglarea sursei, dacă este necesară.","Thermal balance validated over 24 h. Review source temperature if needed."):r.status==="within_band"?this.t("Mediile sunt în bandă; stabilitatea și calitatea datelor trebuie încă validate.","Means are within the band; stability and data quality still need validation."):this.t("Echilibrează întâi camerele. Nu corecta încă temperatura generală a sursei.","Balance rooms first. Do not correct the general source temperature yet."),"muted"));
    if(a.status==="review_conditions"&&a.common_direction==="review_supply"&&a.common_supply_direction)box.append(this.node("strong",a.common_supply_direction==="raise"?this.t("Etapa următoare: crește temperatura de tur","Next stage: raise supply temperature"):this.t("Etapa următoare: redu temperatura de tur","Next stage: lower supply temperature")));
    else if(r.status==="balanced"&&a.supply_pending_adjustment)box.append(this.node("small",this.t("Reglarea sursei așteaptă evaluarea intervenției anterioare.","Source correction awaits review of the previous intervention."),"muted"));
    else if(r.status==="balanced"&&a.curve_gate==="near_targets")box.append(this.node("small",this.t("Confort atins: menține sursa.","Comfort achieved: keep source setting."),"muted"));
    parent.append(box);
  }

  balancePanel(entry) {
    const box=this.node("section",undefined,"card advice-card");
    const head=this.node("div",undefined,"hero-heading");head.append(this.icon("target"),this.node("h2",this.t("Următorul pas","Next step")));box.append(head);
    if(this.displayMode!=="heating"){box.append(this.node("p",this.t("Recomandările direcționale sunt disponibile doar pentru încălzire. Răcirea necesită validări suplimentare.","Directional advice is available for heating only. Cooling requires additional validation.")));return box;}
    if(this.dashboardPage==="analysis"&&this.viewMode==="expert"){
      const common=new Map();
      for(const b of entry.topology.bindings||[]){const ids=common.get(b.entity_id)||new Set();ids.add(b.room_id);common.set(b.entity_id,ids);}
      for(const ids of common.values())if(ids.size>1){
        const names=entry.topology.rooms.filter(r=>ids.has(r.id)).map(r=>r.name);
        box.append(this.node("p",this.t("Referință comună: ","Shared reference: ")+names.join(", ")+". "+this.t("Senzor comun folosit o singură dată în analiza temperaturilor. Camerele, circuitele și reglajele hidraulice rămân separate.","Shared sensor counted once in temperature analysis. Rooms, loops and hydraulic adjustments remain separate."),"status-warm"));
      }
    }
    const rows=Object.entries(entry.balance_advice||{});
    if(!rows.length){box.append(this.node("p",this.t("Configurează distribuitorul, circuitele și sursa de încălzire pentru a începe analiza.","Configure the distributor, loops and heating source to start analysis.")));return box;}
    const labels={collection_blocked:this.t("Validarea datelor comune este blocată; verifică motivul de mai sus.","Common data validation is blocked; review the reason above."),shared_reference_incompatible:this.t("Referințe comune incompatibile: verifică țintele, calibrarea și zona circuitelor.","Incompatible shared references: check targets, calibration and circuit zone."),collecting:this.t("Colectăm date: mai e nevoie de nopți comparabile (minimum 48 h). Nu regla după temperaturile instantanee; recomandările apar lângă debitmetre și rămân vizibile nonstop.","Collecting data: more comparable nights are needed (at least 48 h). Do not adjust from instantaneous temperatures; advice appears beside the meters and stays visible at all times."),configure_operation:this.t("Confirmă tipul de încălzire și reglarea manuală a circuitelor în configurator.","Confirm heating operation and manual loop control in setup."),configure_rooms:this.t("Asociază toate circuitele, senzorii și țintele zonei (minimum două camere).","Link all zone loops, sensors and targets (at least two rooms)."),configure_outdoor:this.t("Alege o referință de temperatură exterioară.","Choose an outdoor temperature reference."),settling:this.t("Stabilizare după ultimul reglaj: mai e nevoie de nopți comparabile. Nu regla din nou; monitorizarea continuă fără expirare, cu reevaluare orară după 48 h.","Settling after the last adjustment: more comparable nights are needed. Do not adjust again; monitoring continues without expiry, reassessed hourly after 48 h."),insufficient_data:this.t("Acoperire insuficientă: lipsesc nopți comparabile sau citiri comune (minimum 90% pe zi). Verifică senzorii; colectarea continuă fără expirare și concluzia vine din nopți, nu din zi.","Insufficient coverage: comparable nights or common readings are missing (at least 90% per day). Check the sensors; collection continues without expiry and the conclusion comes from nights, not daytime."),insufficient_block_data:this.t("Acoperire insuficientă într-un interval de 6 ore (minimum 90% citiri comune). Verifică senzorii care nu raportează; colectarea continuă.","Insufficient coverage in a six-hour block (at least 90% common readings). Check sensors that do not report; collection continues."),weather_not_comparable:this.t("Vreme necomparabilă sau sarcină termică mică: nopțile nu pot fi comparate încă. Nu regla; reevaluarea e orară și monitorizarea nu expiră.","Non-comparable weather or low heating demand: nights cannot be compared yet. Do not adjust; reassessment is hourly and monitoring does not expire.")};
    const names=new Map(entry.topology.rooms.map(r=>[r.id,r.name]));
    for(const [id,a] of rows){
      // Keep physical room labels distinct, even with a common temperature reference.
      const zone=this.node("div",undefined,"advice-zone");zone.append(this.node("h3",a.name));
      if(a.last_adjustment_at!=null){
        zone.append(this.node("small",this.t("Ultima referință/reglaj: ","Last baseline/adjustment: ")+new Date(a.last_adjustment_at*1000).toLocaleString(),"muted"));
        if(a.remaining_hours>0){
          zone.append(this.node("p",this.t("Trecute: ","Elapsed: ")+a.elapsed_hours.toFixed(1)+" h · "+this.t("Rămase minimum: ","Minimum remaining: ")+a.remaining_hours.toFixed(1)+" h"));
          zone.append(this.node("small",this.t("Reevaluare cel mai devreme: ","Earliest reassessment: ")+new Date(a.earliest_review_at*1000).toLocaleString(),"muted"));
        }
      }
      this.appendBalanceReference(zone,a);
      this.appendAdviceEvidence(zone,a);
      const progress=a.collection_progress;
      if(a.collection_blockers?.length){
        const reasons={unsupported_emitters:this.t("Emițătoare necompatibile cu echilibrarea IPAT","Emitters incompatible with floor balancing"),operation_not_eligible:this.t("Regim sau control circuite neeligibil","Ineligible operating mode or circuit control"),unassigned_circuits:this.t("Circuite fără cameră asociată","Loops without a room"),targeted_rooms_without_circuits:this.t("Camere cu țintă, fără circuit asociat","Rooms with targets but no linked loop"),too_few_rooms:this.t("Prea puține camere","Too few rooms"),rooms_without_sensor:this.t("Camere fără senzor","Rooms without sensor"),incompatible_shared_sensor:this.t("Referințe comune incompatibile","Incompatible shared references"),rooms_in_multiple_zones:this.t("Camere în mai multe zone","Rooms in multiple zones"),rooms_without_target:this.t("Camere fără țintă","Rooms without target"),zone_without_rooms:this.t("Zonă fără camere","Zone without rooms"),outdoor_reference_missing:this.t("Referință exterioară lipsă","Outdoor reference missing"),too_few_independent_references:this.t("Prea puține referințe distincte","Too few independent references"),thermal_configuration_unconfirmed:this.t("Configurație termică neconfirmată","Unconfirmed thermal configuration")};
        for(const issue of a.collection_blockers){const roomNames=(issue.room_ids||[]).map(id=>names.get(id)||id);zone.append(this.node("p",(reasons[issue.reason]||this.t("Verifică configurația termică","Review thermal configuration"))+(roomNames.length?": "+roomNames.join(", "):""),"status-warm"));}
        const details=this.node("details",undefined,"room-detail");details.open=true;details.append(this.node("summary",this.t("Asociere camere și circuite fizice","Room and physical loop mapping")));
        for(const room of entry.topology.rooms){const loops=entry.topology.circuits.filter(c=>c.room_id===room.id);details.append(this.node("p",room.name+" · "+loops.length+" "+this.t("circuite","loops")+(loops.length?" · "+loops.map(c=>"#"+c.position).join(", "):" · "+this.t("Verifică asocierea","Review mapping")),loops.length?"muted":"status-warm"));}
        zone.append(details);
      }
      if(progress){
        const meter=this.node("progress");meter.max=progress.required_slots;meter.value=progress.observed_slots;meter.style.width="100%";
        meter.setAttribute("aria-label",this.t("Progres colectare hidraulică 48 h","48 h hydraulic collection progress"));
        zone.append(this.node("small",this.t("Observații comune valide: ","Valid common observations: ")+progress.observed_slots+"/"+progress.required_slots+" · "+(100*progress.fraction).toFixed(1)+"%"),meter,
          this.node("small",this.t("Acoperire din timpul scurs: ","Coverage of elapsed time: ")+(progress.elapsed_coverage==null?"—":(100*progress.elapsed_coverage).toFixed(1)+"%")+this.t(" · intervale lipsă: "," · missing slots: ")+progress.missing_elapsed_slots,"muted"),
          this.node("small",this.t("Fereastra de 48 h nu garantează recomandări: se verifică acoperirea, regimul și echilibrul.","The 48 h window does not guarantee advice: coverage, operating conditions and balance are checked."),"muted"));
      }
      if(a.supply_candidate&&!a.common_direction)zone.append(this.node("p",(a.supply_candidate==="raise"?this.t("Echilibru de 24 h: creșterea turului de analizat.","24 h balance: review raising supply."):this.t("Echilibru de 24 h: reducerea turului de analizat.","24 h balance: review lowering supply."))+(a.supply_pending_adjustment?this.t(" Evaluează mai întâi reglajul hidraulic în curs."," Evaluate the ongoing hydraulic adjustment first."):""),"muted"));
      if(a.status==="initial_flow_reference_required"){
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
      zone.append(this.node("strong",stage,"advice-stage"));
      if(a.balance_hours===24)zone.append(this.node("small",this.t("Echilibru relativ al referințelor de temperatură pe 24 h; nu certifică echilibrul individual al camerelor cu senzor comun.","Relative balance of temperature references over 24 h; does not certify individual balance of rooms with a shared sensor."),"muted"));
      if(a.status!=="review_conditions"){
        zone.append(this.node("p",a.status==="sensor_quality_review"?this.t("Unele citiri trebuie verificate; valoarea constantă 24 h e o notă informativă (inerție pardoseală) și nu blochează restul casei.","Some readings need review; a flat 24 h value is an informative note (floor inertia) and does not block the rest of the house."):(a.status==="insufficient_data"?this.nightBlockerText(a):null)||labels[a.status]||(a.status==="night_cycle_expired"?this.t("48 h au trecut · monitorizare continuă, reevaluare orară","48 h passed · monitoring continues, hourly reassessment"):a.status)));
        this.qualityAndAdaptiveDetails(zone,a,names);
        if(a.status==="weather_not_comparable" && a.weather_diagnostics){
          const w=a.weather_diagnostics, fmt=v=>Number.isFinite(v)?v.toFixed(2)+" °C":"—";
          const reasons=new Set(w.reasons||[]);
          if(reasons.has("daily_weather_change"))zone.append(this.node("p",this.t("Diferența mediilor de 24 h: ","Difference between 24 h means: ")+fmt(w.daily_difference_c)+this.t(" · limită "," · limit ")+fmt(w.max_change_c)));
          if(reasons.has("low_heating_load"))zone.append(this.node("p",this.t("Sarcină termică mică: media exterioară maximă ","Low heating demand: highest outdoor mean ")+fmt(Math.max(...w.daily_means_c))+this.t(" · prag "," · threshold ")+fmt(w.heating_limit_c)));
          zone.append(this.node("small",this.t("Medii exterioare: ","Outdoor means: ")+(w.daily_means_c||[]).map(fmt).join(" / "),"muted"));
          for(const pair of w.block_pairs||[]){
            if(!pair.exceeds_limit)continue;
            const start=new Date((a.window_start+pair.index*21600)*1000),end=new Date(start.getTime()+21600000);
            const time=d=>d.toLocaleTimeString(this.panelLanguage==="ro"?"ro-RO":"en-GB",{hour:"2-digit",minute:"2-digit",hour12:false});
            zone.append(this.node("small",time(start)+"–"+time(end)+" · "+fmt(pair.first_c)+" / "+fmt(pair.second_c)+this.t(" · diferență "," · difference ")+fmt(pair.difference_c)+this.t(" · limită "," · limit ")+fmt(w.max_change_c),"muted"));
          }
          if(!w.blocks_complete)zone.append(this.node("small",this.t("Date insuficiente pentru compararea tuturor intervalelor de 6 h.","Insufficient data to compare all six-hour blocks."),"muted"));
          const observations=Object.entries(a.relative_observations||{});
          if(observations.length){
            zone.append(this.node("h4",this.t("Dezechilibru relativ observat (fără recomandare de reglaj)","Observed relative imbalance (no adjustment advice)")));
            for(const [rid,r] of observations){
              const label=r.status==="persistently_above"?this.t("Persistent mai cald relativ la țintă","Persistently warmer relative to target"):r.status==="persistently_below"?this.t("Persistent mai rece relativ la țintă","Persistently cooler relative to target"):this.t("Abatere nepersistentă sau mică","Nonpersistent or small deviation");
              zone.append(this.node("p",(names.get(rid)||rid)+" · "+label+" · "+fmt(r.median_relative_error_c)));
            }
            zone.append(this.node("small",this.t("Mediana abaterilor relative pe 8 intervale de 6 h. Diferențele nu dovedesc o cauză hidraulică; nu modifica debitele pe baza acestei observații.","Median of relative errors across eight six-hour blocks. Differences do not prove a hydraulic cause; do not change flows based on this observation."),"muted"));
          }
        }
        box.append(zone);continue;
      }
      this.qualityAndAdaptiveDetails(zone,a,names);
      const key=this.adviceReviewKey(entry,id,a);
      zone.append(this.node("p",this.t("Analiză: ","Analysis: ")+(a.hours||48)+this.t(" h · exterior "," h · outdoor ")+a.outdoor_means_c.map(v=>v.toFixed(1)+"°C").join(" / ")+" · "+Math.round(a.coverage*100)+"%"));
      if(a.curve_gate==="common_not_persistent")zone.append(this.node("p",this.t("Meteoreglare în așteptare: abaterea comună nu persistă pe parcursul zilelor.","Weather curve pending: common error does not persist across the days."),"muted"));
      if(a.curve_gate==="adjustment_review_required")zone.append(this.node("p",this.t("Meteoreglare blocată până la evaluarea reglajului anterior.","Weather curve blocked until the prior adjustment is evaluated."),"muted"));
      if(a.curve_gate==="balance_required")zone.append(this.node("p",this.t("Meteoreglare blocată: echilibrează mai întâi toate încăperile alimentate de sursă.","Weather curve blocked: balance all rooms served by the source first."),"muted"));
      else if(a.curve_gate==="settling"||a.curve_gate==="balance_data_required")zone.append(this.node("p",this.t("Meteoreglare în așteptare: stabilizare sau date complete pentru toate zonele sursei.","Weather curve pending: settling or complete data for all source zones."),"muted"));
      if(a.advice_basis!=="night_relative"&&!this.reviewedWindows.has(key)){
        this.appendAdviceConfirmation(zone,key,a);
      }else{
        if(a.common_direction)zone.append(this.node("p",a.common_supply_direction==="raise"?this.t("Echilibru relativ de 24 h; verifică o creștere a temperaturii de tur sau a curbei meteo.","24 h relative balance; review raising supply temperature or weather curve."):a.common_supply_direction==="lower"?this.t("Echilibru relativ de 24 h; verifică o reducere a temperaturii de tur sau a curbei meteo.","24 h relative balance; review lowering supply temperature or weather curve."):this.t("Analizează temperatura de tur.","Review supply temperature."),"muted"));
        const desc={decrease:this.t("Verifică o mică reducere a debitului","Review a small flow reduction"),increase:this.t("Verifică o mică creștere a debitului","Review a small flow increase"),hold:this.t("Menține reglajul","Keep adjustment"),observe:this.t("Continuă monitorizarea","Continue monitoring")};
        for(const [rid,r] of Object.entries(a.rooms)){
          const line=this.node("div",undefined,"advice-line");line.append(this.icon(r.direction==="increase"?"up":r.direction==="decrease"?"down":r.direction==="hold"?"check":"clock"));
          const allLimited=r.circuits.length>0&&r.circuits.every(c=>c.direction_limit==="fully_open");
          const text=this.node("div");text.append(this.node("strong",names.get(rid)||rid),this.node("p",(allLimited?this.t("Deschis complet · verifică redistribuirea","Fully open · review redistribution"):desc[r.direction])+(Number.isFinite(r.mean_error_c)?" · "+(r.mean_error_c>0?"+":"")+r.mean_error_c.toFixed(2)+" °C":"")));
          if(r.sensor_quality_status)text.append(this.node("small",r.sensor_quality_status==="excluded"?this.t("Date excluse numai pentru această cameră; restul casei continuă.","Data excluded for this room only; the rest of the house continues."):this.t("Valoare constantă 24 h: notă informativă, normală la pardoseală; nu blochează reglajul.","Flat 24 h value: informative note, normal with floor heating; does not block adjustment."),"muted"));
          if(r.shared_room_ids?.length>1)text.append(this.node("small",this.t("Senzor comun: debitmetrele acestei camere rămân separate. Direcția se aplică grupului; verifică o buclă pe rând, fără a atribui individual efectul.","Shared sensor: this room’s flow meters remain separate. Direction applies to the group; review one loop at a time without claiming individual effect."),"muted"));
          if(r.circuits.some(c=>c.direction_limit==="fully_open"))text.append(this.node("small",this.t("Circuite la maxim: ","Fully open loops: ")+r.circuits.filter(c=>c.direction_limit==="fully_open").map(c=>"#"+c.position).join(", ")+". "+this.t("Debitul poate varia indirect.","Flow may change indirectly."),"muted"));
          if(r.review_candidate&&!r.effect_guard&&!allLimited)text.append(this.node("p",(r.review_candidate.direction==="increase"?this.t("Candidat de verificat: creștere","Candidate to review: increase"):this.t("Candidat de verificat: reducere","Candidate to review: decrease"))+" · "+(r.review_candidate.basis==="comfort"?this.t("abatere de la țintă","target deviation"):this.t("abatere relativă","relative deviation"))+" · "+this.t("dovezi mai slabe, nu reglaj validat","weaker evidence, not a validated adjustment"),"muted"));
          if(Number.isFinite(r.relative_error_c))text.append(this.node("small",this.t("Abatere relativă: ","Relative error: ")+r.relative_error_c.toFixed(2)+" °C","muted"));
          const locations=r.circuits.map(c=>(entry.topology.manifolds.find(m=>m.id===c.manifold_id)?.name||"")+" #"+c.position);
          text.append(this.node("small",locations.join(" · "),"muted"));
          if(r.supporting_blocks_per_day)text.append(this.node("small",this.t("Intervale de 6 h care susțin direcția: ","Six-hour blocks supporting direction: ")+r.supporting_blocks_per_day.map(n=>n+"/4").join(" · "),"muted"));
          if(r.persistence_guard)text.append(this.node("small",this.t("Abatere variabilă pe parcursul zilei. Nu propunem reglaj pe baza mediei zilnice.","Error varies during the day. No adjustment based on daily mean alone."),"muted"));
          if(r.review_candidate?.prior_effect_unresolved)text.append(this.node("small",this.t("Direcție din analiza cumulativă; efectul reglajului precedent nu este validat individual.","Direction from cumulative review; previous adjustment effect is not individually validated."),"muted"));
          if(r.effect_guard)text.append(this.node("small",this.t("Nu repeta și nu inversa reglajul înainte de verificarea efectului anterior.","Do not repeat or reverse the adjustment before reviewing its previous effect."),"muted"));
          if(r.learning){
            const m=r.learning;
            text.append(this.node("small",this.t("Reglaje comparabile revizuite: ","Comparable reviewed adjustments: ")+m.reviewed_count+" · "+this.t("îmbunătățite: ","improved: ")+m.improved_kept_count,"muted"));
            if(m.consistent && Number.isFinite(m.median_observed_step_lmin))text.append(this.node("small",this.t("Pas median observat (nu recomandare): ","Historical median step (not a recommendation): ")+m.median_observed_step_lmin.toFixed(2)+" L/min","muted"));
          }
          if(!allLimited && !r.shared_room_ids && r.learning?.consistent && r.circuits.length===1 && a.adjustment_effect?.saved_review?.decision==="keep" && a.adjustment_effect?.outcome==="improved"){
            const simple=entry.topology.sources.length>=1 && entry.topology.manifolds.length===1 && entry.topology.zones.length===1;
            if(simple && a.advice_basis!=="adaptive_relative"&&!a.quality_limited)text.append(this.flowTrialForm(entry,id,rid));
            else text.append(this.node("small",this.t("Propunerea cantitativă nu este disponibilă pentru mai multe zone sau distribuitoare.","Quantitative trials are unavailable for multi-zone or multi-manifold systems."),"muted"));
          }
          if(!allLimited&&["increase","decrease"].includes(r.direction)){
            const mids=[...new Set(r.circuits.map(c=>c.manifold_id))];
            for(const mid of mids){
              const manifold=entry.topology.manifolds.find(m=>m.id===mid);
              if(!manifold)continue;
              const reference=entry.hub_hydraulic?.[mid]?.reference;
              const button=this.node("button",reference?this.t("Începe reglajele","Start adjustments"):this.t("Configurează debitele inițiale","Configure initial flows"));button.type="button";
              button.onclick=()=>{
                if(this.journalSaving||this.busy||!this.confirmDiscard())return;
                if(reference){this.adjustmentSessionAction(entry,manifold,"start",button);return;}
                const draftKey=entry.entry_id+":"+mid;
                this.journalDrafts.set(draftKey,{flows:{},adjusted:{},phase:"before",previous_id:"",source:"",note:"",open:true,message:"",editing:true});
                this.dashboardPage="flows";this.render();
                this.shadowRoot.querySelector('[data-hub-manifold="'+mid+'"]')?.scrollIntoView({block:"start"});
              };
              text.append(button);
            }
          }
          line.append(text);zone.append(line);
        }
        const effect=a.adjustment_effect;
        if(effect && effect.room_id){
          const review=this.node("div",undefined,"journal-record");
          review.append(this.node("strong",this.t("Efectul ultimului reglaj","Effect of the last adjustment")+" · "+(names.get(effect.room_id)||effect.room_id)));
          const states={shared_reference_adjustment:this.t("Reglaj la o cameră cu senzor comun: efectul individual nu poate fi separat.","Adjustment in a room with a shared sensor: individual effect cannot be isolated."),observed_effect:this.t("Observație neconfirmată; verifică ambele perioade de 24 h.","Unconfirmed observation; review both 24 h periods."),awaiting_effect:this.t("Așteptăm 48 h de stabilizare și 24 h de observație.","Waiting for 48 h settling and 24 h observation."),insufficient_effect_history:this.t("Istoric insuficient pentru evaluarea efectului.","Insufficient history to evaluate the effect."),effect_weather_not_comparable:this.t("Vremea nu este comparabilă între perioade.","Weather is not comparable between periods."),hybrid_source_not_comparable:this.t("Sursa activă s-a schimbat sau lipsesc dovezile de izolare.","Source changed or isolation evidence is missing."),incomplete_flows:this.t("Lipsesc debite complete ale distribuitorului.","Complete manifold readings are missing."),overlapping_adjustments:this.t("Alte reglaje împiedică izolarea efectului.","Other adjustments prevent isolating the effect.")};
          const decisions={keep:this.t("Păstrez reglajul","Keep setting"),consider_revert:this.t("Analizez revenirea manuală","Consider manual reversal"),uncertain:this.t("Rezultat incert","Uncertain result")};
          review.append(this.node("p",effect.saved_review?this.t("Rezultat salvat: ","Saved review: ")+decisions[effect.saved_review.decision]:(states[effect.status]||this.t("Efectul nu poate fi evaluat în siguranță.","Effect cannot be evaluated safely."))));
          if(effect.flow)review.append(this.node("small",this.t("Debit înainte / după normalizat: ","Flow before / normalized after: ")+effect.flow.before_lmin.toFixed(2)+" / "+effect.flow.normalized_after_lmin.toFixed(2)+" L/min","muted"));
          if(effect.evaluation_basis==="shared_reference_response")review.append(this.node("small",this.t("Efect observat la referința comună, nu contribuție individuală a buclei.","Observed shared-reference response, not an individual loop contribution."),"muted"));
          if(effect.status==="observed_effect"){
            const outcomes={improved:this.t("Dezechilibru relativ redus","Reduced relative imbalance"),worsened:this.t("Dezechilibru agravat sau răspuns invers","Worsened imbalance or reverse response"),overshot:this.t("Echilibru relativ depășit","Relative balance overshot"),inconclusive:this.t("Efect neconcludent","Inconclusive effect")};
            review.append(this.node("p",outcomes[effect.outcome]+" · "+this.t("Abatere absolută: ","Absolute error: ")+effect.before_error_c.toFixed(2)+" → "+effect.after_error_c.toFixed(2)+" °C"));
            if(Number.isFinite(effect.before_relative_error_c)&&Number.isFinite(effect.after_relative_error_c))review.append(this.node("p",this.t("Abatere relativă față de celelalte camere: ","Relative error versus other rooms: ")+effect.before_relative_error_c.toFixed(2)+" → "+effect.after_relative_error_c.toFixed(2)+" °C"));
            review.append(this.node("small",this.t("Exterior înainte / după: ","Outdoor before / after: ")+effect.outdoor_before_c.toFixed(1)+" / "+effect.outdoor_after_c.toFixed(1)+" °C · "+Math.round(effect.coverage*100)+"%","muted"));
            review.append(this.node("small",this.t("Nu dovedește cauzalitatea. Verifică regimul sursei, aporturile și ferestrele în ambele perioade.","Does not prove causality. Check source operation, heat gains and windows in both periods."),"muted"));
            if(effect.saved_review?.decision==="consider_revert")review.append(this.node("p",this.t("Referința veche este informativă. Verifică debitul minim al sursei și măsoară toate circuitele; nu există revenire automată.","The old reference is informational. Check source minimum flow and remeasure all loops; no automatic reversal.")));
            if(!effect.saved_review && effect.review_token){
              const form=this.node("div",undefined,"balance-form");
              const cb=this.node("input");cb.type="checkbox";
              const label=this.node("label",this.t("Am verificat ambele intervale, încălzirea, lipsa altor reglaje și comparabilitatea debitelor.","I reviewed both intervals, heating, absence of other changes and flow comparability."));label.prepend(cb);
              const select=this.node("select");
              for(const [value,caption] of Object.entries(decisions)){const opt=this.node("option",caption);opt.value=value;select.append(opt);}
              select.value="uncertain";
              const msg=this.node("p",undefined,"muted");
              const save=this.node("button",this.t("Salvează evaluarea","Save review"));save.type="button";save.disabled=true;
              cb.addEventListener("change",()=>{save.disabled=!cb.checked||this.journalSaving;});
              save.addEventListener("click",async()=>{
                if(!cb.checked||this.journalSaving||this.busy||!this._hass)return;
                this.journalSaving=true;save.disabled=true;
                try{
                  await this._hass.callWS({type:"hyundai_controller_thermelyvo/adjustment_review",entry_id:entry.entry_id,zone_id:id,snapshot_id:effect.snapshot_id,revision:entry.revision,token:effect.review_token,confirmed:true,decision:select.value});
                }catch(e){msg.textContent=this.t("Evaluarea nu a fost confirmată. Reîncarcă pentru verificare.","Review not confirmed. Refresh to check.");return;}
                finally{this.journalSaving=false;save.disabled=!cb.checked;}
                await this.refresh();
              });
              form.append(label,select,save,msg);review.append(form);
            }
          }
          zone.append(review);
        }
        zone.append(this.node("small",this.t("Ipoteze, nu valori de debit calculate. Verifică limitele producătorului și debitul minim total; modifică gradual un singur reglaj, înregistrează înainte/după și așteaptă stabilizarea.","Hypotheses, not calculated flow values. Check manufacturer limits and minimum total flow; change one adjustment gradually, log before/after and wait for stabilization."),"muted"));
      }
      box.append(zone);
    }
    if(entry.adjustment_reviews?.length){
      const memory=this.node("details",undefined,"journal");
      memory.append(this.node("summary",this.t("Istoricul evaluărilor salvate","Saved adjustment reviews")+" ("+entry.adjustment_reviews.length+")"));
      const decisions={keep:this.t("Păstrat","Kept"),consider_revert:this.t("Revenire de analizat","Review reversal"),uncertain:this.t("Incert","Uncertain")};
      for(const r of [...entry.adjustment_reviews].reverse()){
        const line=this.node("div",undefined,"journal-record");
        line.append(this.node("strong",(names.get(r.room_id)||r.room_id)+" · "+(decisions[r.decision]||r.decision)));
        if(Number.isFinite(r.reviewed_at))line.append(this.node("small",new Date(r.reviewed_at*1000).toLocaleString(),"muted"));
        if(Number.isFinite(r.effect?.before_error_c)&&Number.isFinite(r.effect?.after_error_c))line.append(this.node("p",this.t("Abatere înainte / după: ","Error before / after: ")+r.effect.before_error_c.toFixed(2)+" / "+r.effect.after_error_c.toFixed(2)+" °C"));
        memory.append(line);
      }
      box.append(memory);
    }
    return box;
  }

  flowTrialForm(entry,zoneId,roomId) {
    const box=this.node("details",undefined,"balance-form journal");
    box.append(this.node("summary",this.t("Calculează un reglaj de probă","Calculate a trial adjustment")));
    box.append(this.node("p",this.t("Salvează mai întâi o observație completă, recentă, a tuturor debitmetrelor. Introdu limitele confirmate pentru sursă și circuit, în L/min. Nu ghici valorile.","First save a recent, complete manifold observation. Enter verified source and circuit limits in L/min. Do not guess values.")));
    const form=this.node("form");
    const sourceSelect=this.node("select");
    const sourceLabel=this.node("label",this.t("Sursa activă pentru care introduci limitele","Active source whose limits you enter"));
    const empty=this.node("option",this.t("Alege sursa","Select source"));empty.value="";sourceSelect.append(empty);
    for(const source of entry.topology.sources){const option=this.node("option",source.name);option.value=source.id;sourceSelect.append(option);}
    sourceSelect.required=true;sourceSelect.value=entry.topology.sources.length===1?entry.topology.sources[0].id:"";sourceLabel.append(sourceSelect);form.append(sourceLabel);
    if(entry.topology.sources.length>1)box.append(this.node("p",this.t("Sursele alternative necesită senzori independenți de regim și debit; o singură sursă trebuie să încălzească, iar celelalte să fie oprite, cu debit zero. Nu comuta sursele în timpul probei.","Alternate sources require independent mode and flow sensors; only one source may heat, all others must be off with zero flow. Do not switch sources during the trial."),"muted"));
    const fields={source_min:this.t("Debit minim sursă","Minimum source flow"),source_max:this.t("Debit maxim sursă","Maximum source flow"),loop_min:this.t("Debit minim circuit","Minimum loop flow"),loop_max:this.t("Debit maxim circuit","Maximum loop flow")};
    const inputs={};
    for(const [key,caption] of Object.entries(fields)){
      const label=this.node("label",caption+" (L/min)");
      const input=this.node("input");input.type="text";input.inputMode="decimal";input.required=true;
      label.append(input);form.append(label);inputs[key]=input;
    }
    const cb=this.node("input");cb.type="checkbox";cb.required=true;
    const label=this.node("label",this.t("Confirm sistem direct, încălzire stabilă, fără bypass sau amestec, limitele și măsurătorile verificate și fără alte reglaje planificate simultan.","I confirm a direct system, stable heating, no bypass or mixing, verified limits and readings, and no simultaneous adjustments."));
    label.prepend(cb);form.append(label);
    const button=this.node("button",this.t("Calculează","Calculate"));button.type="submit";
    const output=this.node("div",undefined,"journal-record");form.append(button,output);
    const statuses={nonindependent_history:this.t("Evaluările istorice nu sunt independente sau se suprapun.","Historical reviews are not independent or overlap."),source_isolation_required:this.t("Sursa activă nu este confirmată sau cealaltă sursă are debit.","Active source not confirmed or another source has flow."),source_history_required:this.t("Lipsesc 48 h de observații fără comutarea sursei.","48 h of observations without source switching are required."),review_required:this.t("Confirmarea este necesară.","Confirmation required."),limits_required:this.t("Introdu limitele verificate.","Enter verified limits."),invalid_limits:this.t("Limitele introduse nu sunt valide.","Invalid limits."),unsupported_boundary:this.t("Sistemul nu este eligibil.","Unsupported hydraulic boundary."),advice_not_ready:this.t("Evaluarea termică nu permite încă acest reglaj.","Thermal evaluation does not permit this trial yet."),fresh_readings_required:this.t("Înregistrează toate debitmetrele ca observație în ultimele 15 minute.","Log every loop as an observation within the last 15 minutes."),source_flow_required:this.t("Senzorul debitului sursei lipsește sau nu este sincronizat.","Source flow sensor missing or not synchronized."),flow_boundary_mismatch:this.t("Debitul sursei diferă prea mult de suma circuitelor.","Source flow differs too much from loop sum."),outside_limits:this.t("Debitul actual nu are rezervă suficientă față de limite.","Current flow has insufficient headroom."),conflicting_history:this.t("Reglajele anterioare au rezultate contradictorii.","Prior adjustments have conflicting outcomes."),learning_required:this.t("Sunt necesare două reglaje reușite la debite și vreme comparabile.","Two successful trials at comparable flow and weather are required."),step_too_small:this.t("Pasul calculat este prea mic pentru o propunere.","Calculated step is too small for a trial.")};
    form.addEventListener("input",()=>output.replaceChildren());
    form.addEventListener("submit",async event=>{
      event.preventDefault();
      if(this.busy||this.journalSaving||!cb.checked||!this._hass)return;
      const values=Object.fromEntries(Object.entries(inputs).map(([k,v])=>[k,this.parseFlowValue(v.value)]));
      this.journalSaving=true;button.disabled=true;output.replaceChildren();
      try{
        const r=await this._hass.callWS({type:"hyundai_controller_thermelyvo/flow_trial",entry_id:entry.entry_id,zone_id:zoneId,room_id:roomId,revision:entry.revision,selected_source_id:sourceSelect.value,confirmed:true,...values});
        if(r.status!=="manual_trial"){output.append(this.node("p",statuses[r.status]||this.t("Propunere indisponibilă.","Trial unavailable.")));return;}
        output.append(this.node("strong",this.t("Reglaj de probă: ","Trial adjustment: ")+r.current_lmin.toFixed(2)+" → "+r.trial_lmin.toFixed(2)+" L/min ("+(r.change_lmin>0?"+":"")+r.change_lmin.toFixed(2)+")"));
        output.append(this.node("p",this.t("Scenariu debit sursă (nu predicție): ","Source flow scenario (not a prediction): ")+r.source_scenario_lmin.toFixed(2)+" L/min"));
        output.append(this.node("small",this.t("Valabil doar pentru citirile curente. Modifică cel mult un circuit; verifică imediat debitul real al sursei și toate debitmetrele, respectă limitele și înregistrează înainte/după. Nu există garanție a debitului sau a rezultatului termic.","Valid only for current readings. Change at most one loop; immediately recheck actual source flow and all meters, follow limits and log before/after. No guarantee of flow or thermal outcome."),"muted"));
      }catch(e){output.append(this.node("p",this.t("Calcul indisponibil. Reîncarcă datele și verifică configurația.","Calculation unavailable. Refresh data and check configuration.")));}
      finally{this.journalSaving=false;button.disabled=false;}
    });
    box.append(form);return box;
  }

  async openSetup(entry) {
    if (this.setupBusy || this.busy || this.journalSaving || !this.confirmDiscard()) return;
    this.setupBusy = true;
    this.setupError = '';
    this.setupMessage = '';
    try {
      this.setup = await this._hass.callWS({type:"hyundai_controller_thermelyvo/configuration",entry_id:entry.entry_id});
      this.setupEntry = entry.entry_id;
      this.setupStep = 0;
    } catch (e) {
      this.setupError = this.t("Configurarea nu a putut fi deschisă.","Could not open setup.")+" "+String(e?.message||"");
      this.reportActionError(e,["Deschidere configurator","Open setup"]);
    } finally { this.setupBusy=false; this.render(); }
  }

  async setupAction(action,payload) {
    if(this.setupBusy || !this.setup) return;
    this.setupBusy=true; this.setupError=''; this.setupMessage='';
    const buttons=[...this.shadowRoot.querySelectorAll(".setup button")];
    buttons.forEach(b=>b.disabled=true);
    try {
      this.setup=await this._hass.callWS({type:"hyundai_controller_thermelyvo/configuration_action",
        entry_id:this.setupEntry,revision:this.setup.revision,action,payload});
      this.setupMessage=this.t("✓ Modificare salvată","✓ Change saved");
    } catch(e) {
      const messages={
        object_in_use:this.t("Elementul are alte legături active. Verifică dispozitivele, circuitele și legăturile termice înainte de eliminare.","The item has other active links. Review devices, loops and thermal links before removal."),
        room_has_circuits:this.t("Camera are circuite fizice asociate. Reasociază-le explicit înainte de eliminare.","The room has physical loops. Explicitly reassign them before removal."),
        duplicate_entity:this.t("Acest senzor este deja folosit.","This sensor is already in use."),
        configuration_changed:this.t("Configurația s-a schimbat. Se încarcă datele actuale; repetă acțiunea.","Configuration changed. Reloading the latest data; repeat the action."),
        invalid_position:this.t("Verifică numărul sau poziția circuitului.","Check circuit count or position."),
        duplicate_position:this.t("Această poziție există deja.","This position already exists."),
        invalid_night_hours:this.t("Alege două ore diferite între 00:00 și 23:00.","Choose two different hours between 00:00 and 23:00."),
        invalid_number:this.t("Verifică valorile numerice.","Check the numeric values."),
        invalid_name:this.t("Introdu un nume valid.","Enter a valid name."),
        invalid_entity:this.t("Entitate indisponibilă sau unitate incompatibilă.","Entity unavailable or incompatible unit."),
        invalid_fluid_properties:this.t("Verifică densitatea și căldura specifică.","Check density and specific heat."),
        invalid_mode_mapping:this.t("Verifică stările exacte ale senzorului.","Check exact sensor states."),
      };
      this.setupError=messages[e?.code]||this.t("Nu s-a putut salva: ","Could not save: ")+String(e?.message||e?.code||"");
      if(e?.code==="configuration_changed") {
        try { this.setup=await this._hass.callWS({type:"hyundai_controller_thermelyvo/configuration",entry_id:this.setupEntry}); } catch {}
      } else {
        // Keep the form and its values available for correction.
        buttons.forEach(b=>b.disabled=false);
        const msg=this.shadowRoot.querySelector(".setup-error");
        if(msg) msg.textContent=this.setupError;
        if(action==="remove"){
          const local=[...this.shadowRoot.querySelectorAll("[data-hub-remove-error]")].find(el=>el.dataset.hubRemoveError===payload.id);
          if(local){local.textContent=this.setupError;local.hidden=false;}
        }
        this.setupBusy=false;
        return;
      }
    }
    this.setupBusy=false; this.render();
  }

  advancedContextForm(topology,room=null) {
    const box=this.node("details",undefined,"setup-item");box.append(this.node("summary",room?this.t("Senzori termici suplimentari și legături între camere","Additional thermal sensors and room links"):this.t("Prognoză și context exterior","Forecast and outdoor context")));
    const p=(room||topology).advanced_context||{}, fields={}, neighbors={};
    const form=this.setupForm(box,this.t("Salvează contextul","Save context"),()=>this.setupAction("advanced_context",{scope:room?"room":"site",id:room?.id,fields:{...Object.fromEntries(Object.entries(fields).map(([k,v])=>[k,v.type==="checkbox"?v.checked:v.value.trim()===""?null:v.type==="number"?Number(v.value):v.value.trim()])),...(room?{neighbors:Object.fromEntries(Object.entries(neighbors).filter(([,v])=>v.value!=="").map(([k,v])=>[k,Number(v.value)]))}:{})}}));
    const roles=room?[["slab_temperature","Temperatura șapei","Slab temperature"],["wall_temperature","Temperatura masei peretelui","Wall mass temperature"],["window_open","Contact fereastră (binary_sensor)","Window contact (binary_sensor)"],["internal_gain","Aport intern termic (W)","Internal heat gain (W)"],["solar_gain","Aport solar termic (W)","Solar heat gain (W)"],["humidity","Umiditate (%)","Humidity (%)"]]:[["forecast_entity","Prognoză orară (weather.*)","Hourly forecast (weather.*)"],["wind_speed","Vânt","Wind speed"],["outdoor_humidity","Umiditate exterioară","Outdoor humidity"],["ground_temperature","Temperatura solului","Ground temperature"],["solar_irradiance","Iradiere solară W/m² (opțional)","Solar irradiance W/m² (optional)"]];
    for(const [k,ro,en] of roles)fields[k]=this.setupField(form.form,this.t(ro,en),"text",p[k]||"");
    if(room){
      for(const [k,ro,en] of [["slab_air_h_w_k","Conductanță șapă–aer (W/K)","Slab–air conductance (W/K)"],["wall_air_h_w_k","Conductanță perete–aer (W/K)","Wall–air conductance (W/K)"],["slab_capacity_fraction","Fracție activă șapă (0–1)","Active slab fraction (0–1)"],["wall_capacity_fraction","Fracție activă pereți (0–1)","Active wall fraction (0–1)"],["solar_to_slab_fraction","Fracție aport solar spre șapă (0–1)","Solar gain fraction to slab (0–1)"]]){fields[k]=this.setupField(form.form,this.t(ro,en),"number",p[k]??"");fields[k].step="any";}
      for(const [k,ro,en] of [["use_adaptive_distribution","Accept distribuția istorică estimată pentru modelul dinamic","Accept estimated historical distribution in dynamic model"],["zero_gain_scenario","Accept scenariul zero pentru aporturi nemăsurate (nu valori reale)","Accept zero scenario for unmeasured gains (not actual values)"]]){const label=this.node("label"),input=this.node("input");input.type="checkbox";input.checked=p[k]===true;fields[k]=input;label.append(input,this.node("span",this.t(ro,en)));form.form.append(label);}
      for(const other of topology.rooms.filter(r=>r.id!==room.id)){neighbors[other.id]=this.setupField(form.form,this.t("Conductanță către ","Conductance to ")+other.name+" (W/K)","number",p.neighbors?.[other.id]??"");neighbors[other.id].step="any";}
    }
    form.form.append(this.node("small",this.t("Introdu ID-uri HA reale și parametri cunoscuți; gol = necunoscut. Nu se inventează valori și nu se comandă echipamente.","Enter real HA entity IDs and known parameters; blank = unknown. No invented values or equipment commands."),"muted"));
    form.finish();return box;
  }

  roomPhysicsForm(room,preview) {
    const box=this.node("details",undefined,"setup-item");box.append(this.node("summary",this.t("Construcție, inerție și pierderi (opțional)","Construction, thermal mass and losses (optional)")));
    const p=room.room_physics||{}, fields={};
    if(preview){const fmt=v=>Number.isFinite(v)?(v/1000).toFixed(2):"—";box.append(this.node("p",this.t("Capacitate declarată: șapă / pereți / total ","Declared storage: screed / walls / total ")+fmt(preview.capacity_wh_k?.screed)+" / "+fmt(preview.capacity_wh_k?.wall)+" / "+fmt(preview.declared_storage_wh_k)+" kWh/K"));}
    const form=this.setupForm(box,this.t("Salvează modelul fizic","Save physical model"),()=>this.setupAction("room_physics",{id:room.id,fields:Object.fromEntries(Object.entries(fields).map(([k,v])=>[k,v.type==="checkbox"?v.checked:v.value.trim()===""?null:Number(v.value)]))}));
    const groups=[
      ["Geometrie","Geometry",[["height_m","Înălțime (m)","Height (m)"],["heated_floor_m2","Suprafață IPAT (m²)","Heated floor area (m²)"]]],
      ["Șapă","Screed",[["screed_cm","Grosime (cm)","Thickness (cm)"],["screed_density","Densitate (kg/m³)","Density (kg/m³)"],["screed_cp","Căldură specifică (J/kgK)","Specific heat (J/kgK)"],["screed_lambda","Conductivitate (W/mK)","Conductivity (W/mK)"],["finish_r_m2k_w","Rezistența finisajului (m²K/W), dacă este cunoscută","Finish resistance (m²K/W), if known"],["finish_cm","Grosime finisaj (cm)","Finish thickness (cm)"],["finish_lambda","Conductivitate finisaj (W/mK)","Finish conductivity (W/mK)"]]],
      ["Pereți","Walls",[["wall_mass_area_m2","Suprafață masă pereți alocată camerei, fără dublare (m²)","Wall mass area assigned to room, no double count (m²)"],["wall_external_area_m2","Pereți exteriori net, fără goluri (m²)","Net exterior walls (m²)"],["wall_cm","Grosime zidărie (cm)","Masonry thickness (cm)"],["wall_density","Densitate (kg/m³)","Density (kg/m³)"],["wall_cp","Căldură specifică (J/kgK)","Specific heat (J/kgK)"],["wall_lambda","Conductivitate (W/mK)","Conductivity (W/mK)"],["wall_insulation_cm","Izolație pereți (cm)","Wall insulation (cm)"],["wall_insulation_lambda","Conductivitate izolație (W/mK)","Insulation conductivity (W/mK)"]]],
      ["Anvelopă și ventilare","Envelope and ventilation",[["ceiling_area_m2","Tavan spre exterior echivalent (m²)","Outdoor-equivalent ceiling area (m²)"],["ceiling_u","U tavan echivalent (W/m²K), dacă este cunoscut","Ceiling equivalent U (W/m²K), if known"],["ceiling_insulation_cm","Izolație tavan (cm)","Ceiling insulation (cm)"],["ceiling_insulation_lambda","Conductivitate izolație tavan (W/mK)","Ceiling insulation conductivity (W/mK)"],["ceiling_other_r_m2k_w","R rest ansamblu, pod și suprafețe (m²K/W), dacă U lipsește","Remaining assembly, attic and surface R (m²K/W), if U unavailable"],["window_area_m2","Geamuri și uși exterioare (m²)","External windows and doors (m²)"],["window_u","U mediu geamuri/uși (W/m²K)","Mean windows/doors U (W/m²K)"],["ground_area_m2","Pardoseală spre sol (m²)","Ground floor area (m²)"],["ground_u","U echivalent pardoseală spre sol (W/m²K)","Equivalent ground floor U (W/m²K)"],["floor_insulation_cm","Izolație pardoseală (cm)","Floor insulation (cm)"],["floor_insulation_lambda","Conductivitate izolație pardoseală (W/mK)","Floor insulation conductivity (W/mK)"],["ground_temperature_c","Temperatură echivalentă sol (°C)","Equivalent ground temperature (°C)"],["air_changes_h","Schimburi de aer (1/h)","Air changes (1/h)"],["other_outdoor_h_w_k","Alte pierderi/punți termice (W/K)","Other losses/thermal bridges (W/K)"]]]
    ];
    for(const [ro,en,items] of groups){form.form.append(this.node("h4",this.t(ro,en)));for(const [k,a,b] of items){fields[k]=this.setupField(form.form,this.t(a,b),"number",p[k]??"");fields[k].step="any";}}
    for(const [label,vals,url] of [[this.t("Referință șapă ciment","Cement screed reference"),{screed_density:2000,screed_cp:840,screed_lambda:1.4},"https://doi.org/10.3390/su132413531"],[this.t("Referință cărămidă plină","Solid brick reference"),{wall_density:1800,wall_cp:880,wall_lambda:.77},"https://www.mdpi.com/1996-1073/16/23/7698"]]){
      const button=this.node("button",label);button.type="button";button.addEventListener("click",()=>{for(const [k,v] of Object.entries(vals))fields[k].value=String(v);});
      const a=this.node("a",this.t("Sursă","Source"));a.href=url;a.target="_blank";a.rel="noopener noreferrer";form.form.append(button,a);
    }
    for(const [k,ro,en] of [["envelope_confirmed","Confirm anvelopa completă și temperaturile echivalente","I confirm complete envelope and equivalent temperatures"],["allocation_confirmed","Accept estimarea aportului proporțional cu debitele manuale (ΔT similar, distribuție neschimbată)","I accept heat allocation by manual flow share (similar delta-T, unchanged distribution)"]]){
      const label=this.node("label");const input=this.node("input");input.type="checkbox";input.checked=p[k]===true;fields[k]=input;label.append(input,this.node("span",this.t(ro,en)));form.form.append(label);
    }
    form.form.append(this.node("small",this.t("Gol = necunoscut; 0 numai unde componenta lipsește. Rezistența izolației pardoselii nu determină singură pierderea spre sol. Referințele materiale sunt orientative. Schimbarea configurației începe o nouă perioadă de învățare. Nu se modifică echipamentele.","Blank = unknown; zero only for absent components. Floor insulation resistance alone does not determine ground heat loss. Material references are illustrative. Configuration changes start a new learning epoch. No equipment changes."),"muted"));
    form.finish();return box;
  }

  buildingDetailsForm(topology) {
    const box=this.node("details",undefined,"setup-item");box.append(this.node("summary",this.t("Construcție și izolație (opțional)","Building and insulation (optional)")));
    const current=topology.building_details||{}, fields={};
    const form=this.setupForm(box,this.t("Salvează datele clădirii","Save building details"),()=>{
      const values={};
      for(const [key,f] of Object.entries(fields))values[key]=f.value.trim()===""?null:f.type==="number"?Number(f.value):f.value;
      this.setupAction("building_details",values);
    });
    for(const [key,ro,en,min,max] of [["heated_area_m2","Suprafață încălzită (m²)","Heated area (m²)",1,100000],["ceiling_height_m","Înălțime medie (m)","Average ceiling height (m)",1,20],["wall_insulation_cm","Izolație pereți (cm)","Wall insulation (cm)",0,100],["roof_insulation_cm","Izolație tavan/acoperiș (cm)","Ceiling/roof insulation (cm)",0,100],["floor_insulation_cm","Izolație pardoseală (cm)","Floor insulation (cm)",0,100]]){
      const f=this.setupField(form.form,this.t(ro,en),"number",current[key]);f.min=min;f.max=max;fields[key]=f;
    }
    for(const [key,ro,en] of [["wall_material","Material pereți","Wall material"],["wall_insulation_material","Material izolație pereți","Wall insulation material"],["roof_insulation_material","Material izolație tavan","Roof insulation material"],["floor_insulation_material","Material izolație pardoseală","Floor insulation material"],["windows","Tâmplărie și geamuri","Windows and glazing"],["floor_finish","Finisaje pardoseală","Floor finishes"],["notes","Observații / zone cu izolații diferite","Notes / different insulation areas"]]){
      const f=this.setupField(form.form,this.t(ro,en),"text",current[key]);f.maxLength=key==="notes"?1000:120;fields[key]=f;
    }
    form.form.append(this.node("p",this.t("Completează doar ce cunoști. 0 cm înseamnă fără izolație; gol înseamnă necunoscut. Date descriptive, nu calcul certificat al pierderilor sau al necesarului termic. Salvarea modifică configurația de analiză.","Enter known values only. 0 cm means no insulation; blank means unknown. Descriptive data, not certified heat-loss or design-load calculations. Saving changes the analysis configuration."),"muted"));
    form.finish();return box;
  }

  setupField(form,label,type,value="",options=[]) {
    const wrap=this.node("label",label);
    const field=this.node(type==="select"?"select":"input");
    if(type==="select") for(const [id,name] of options){const o=this.node("option",name);o.value=id;field.append(o);}
    else {field.type=type; if(type==="number")field.step="any";}
    field.value=value??"";
    wrap.append(field);form.append(wrap);return field;
  }

  // Search is local, scoped to compatible entities; only the select is saved.
  entityField(form,label,value="",options=[]) {
    const group=this.node("div",undefined,"entity-picker");
    const top=this.node("div",undefined,"entity-picker-head");
    const caption=this.node("span",label);
    const field=this.node("select");
    const toggle=this.node("button",undefined,"entity-search-toggle secondary");
    toggle.type="button";toggle.setAttribute("aria-expanded","false");
    const glass=document.createElementNS("http://www.w3.org/2000/svg","svg");
    glass.setAttribute("viewBox","0 0 24 24");glass.setAttribute("width","16");glass.setAttribute("height","16");glass.setAttribute("fill","none");glass.setAttribute("stroke","currentColor");glass.setAttribute("stroke-width","2");glass.setAttribute("aria-hidden","true");
    const path=document.createElementNS("http://www.w3.org/2000/svg","path");path.setAttribute("d","M21 21l-6-6M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0Z");glass.append(path);
    toggle.append(glass,this.node("span",this.t("Caută ID","Search ID")));
    toggle.setAttribute("aria-label",this.t("Caută ID: ","Search ID: ")+label);
    field.setAttribute("aria-label",label);
    top.append(caption,toggle);group.append(top);
    const searchBox=this.node("div",undefined,"entity-search-box");searchBox.hidden=true;
    const search=this.node("input");search.type="search";search.placeholder=this.t("ID sau nume senzor…","Entity ID or name…");search.autocomplete="off";search.spellcheck=false;search.setAttribute("aria-label",this.t("Filtrează: ","Filter: ")+label);
    const count=this.node("small",undefined,"muted");count.setAttribute("aria-live","polite");
    const results=this.node("div",undefined,"entity-results");
    results.setAttribute("role","group");results.setAttribute("aria-label",this.t("Sugestii entități","Entity suggestions"));
    searchBox.append(search,count,results);group.append(searchBox,field);form.append(group);
    const all=new Map(options.map(([id,name])=>[id,name]));
    if(value&&!all.has(value))all.set(value,value);
    const normalize=v=>String(v??"").normalize("NFD").replace(/[\u0300-\u036f]/g,"").toLowerCase();
    let limit=20;
    const choose=id=>{
      field.value=id;
      field.dispatchEvent(new Event("change",{bubbles:true}));
      search.value="";limit=20;searchBox.hidden=true;toggle.setAttribute("aria-expanded","false");
      refill(id);toggle.focus();
    };
    const refill=(selected)=>{
      const terms=normalize(search.value).trim().split(/\s+/).filter(Boolean);
      const matches=[...all].filter(([id,name])=>id&&terms.every(term=>normalize(id+" "+name).includes(term)));
      const query=normalize(search.value).trim();
      if(query)matches.sort((a,b)=>Number(normalize(b[0])===query)-Number(normalize(a[0])===query)||Number(normalize(b[0]).startsWith(query))-Number(normalize(a[0]).startsWith(query)));
      const ids=new Set(matches.map(([id])=>id));
      field.replaceChildren();
      for(const [id,name] of all){
        if(!id||id===selected||ids.has(id)){
          const o=this.node("option",name);o.value=id;field.append(o);
        }
      }
      field.value=selected;
      count.textContent=matches.length?matches.length+" "+this.t("rezultate","matches"):this.t("Niciun rezultat compatibil","No compatible matches");
      results.replaceChildren();
      if(searchBox.hidden)return;
      for(const [id,name] of matches.slice(0,limit)){
        const option=this.node("button",undefined,"entity-result");
        option.type="button";option.dataset.entityId=id;option.setAttribute("aria-pressed",String(id===selected));
        const displayName=String(name).replace(" ("+id+")","");
        option.append(this.node("strong",displayName),this.node("small",id,"entity-result-id"));
        option.addEventListener("click",()=>choose(id));results.append(option);
      }
      if(matches.length>limit){
        const more=this.node("button",this.t("Mai multe rezultate","Show more results"),"secondary entity-more");
        more.type="button";more.addEventListener("click",()=>{const old=limit;limit+=20;refill(field.value);results.querySelectorAll(".entity-result")[old]?.focus();});results.append(more);
      }
    };
    refill(value??"");
    toggle.addEventListener("click",()=>{
      searchBox.hidden=!searchBox.hidden;toggle.setAttribute("aria-expanded",String(!searchBox.hidden));
      limit=20;if(searchBox.hidden){search.value="";refill(field.value);}else {refill(field.value);search.focus();}
    });
    search.addEventListener("input",()=>{limit=20;refill(field.value);});
    search.addEventListener("keydown",e=>{
      if(e.key==="Enter"){e.preventDefault();const first=results.querySelector(".entity-result");if(first&&normalize(first.dataset.entityId)===normalize(search.value).trim())choose(first.dataset.entityId);else first?.focus();}
      else if(e.key==="ArrowDown"){e.preventDefault();results.querySelector(".entity-result")?.focus();}
      else if(e.key==="Escape"){e.preventDefault();search.value="";searchBox.hidden=true;toggle.setAttribute("aria-expanded","false");refill(field.value);toggle.focus();}
    });
    field.addEventListener("change",()=>{if(search.value){search.value="";refill(field.value);}});
    return field;
  }

  setupForm(parent,caption,action) {
    const form=this.node("form",undefined,"setup-form");
    const button=this.node("button",caption);button.type="submit";
    form.addEventListener("submit",e=>{e.preventDefault();action();});
    parent.append(form);
    return {form,finish:()=>form.append(button)};
  }

  setupButton(parent,label,action,secondary=false) {
    const button=this.node("button",label,secondary?"secondary":"");button.type="button";
    button.addEventListener("click",action);parent.append(button);return button;
  }

  setupRemove(parent,collection,id,name) {
    const details=this.node("details",undefined,"remove-confirm");
    details.append(this.node("summary",this.t("Elimină","Remove")));
    details.append(this.node("p",this.t("Elimini din Termic Hub: ","Remove from Termic Hub: ")+name));
    const err=this.node("p",undefined,"status-warm");err.dataset.hubRemoveError=id;err.hidden=true;err.setAttribute("role","alert");
    if(collection==="rooms"){
      const topology=this.setup?.topology||{},loops=(topology.circuits||[]).filter(c=>c.room_id===id);
      const bindings=(topology.bindings||[]).filter(b=>b.room_id===id);
      if(loops.length){
        details.append(this.node("p",this.t("Camera are circuite fizice: ","Physical loops: ")+loops.map(c=>"#"+c.position).join(", ")+". "+this.t("Reasociază-le în configurarea circuitelor înainte de eliminare.","Reassign them in loop setup before removal."),"status-warm"),err);
        parent.append(details);return;
      }
      details.append(this.node("p",this.t("Se elimină numai camera și asocierile ei din Termic Hub. Entitățile HA, circuitele și istoricul existent nu sunt șterse.","Only the room and its associations in Termic Hub are removed. HA entities, loops and existing history are not deleted.")));
      if(bindings.length)details.append(this.node("small",this.t("Senzori asociați: ","Associated sensors: ")+bindings.map(b=>b.name+" ("+b.entity_id+")").join(", "),"muted"));
      const target=this.setupField(details,this.t("Transferă un senzor către altă cameră (opțional)","Transfer one sensor to another room (optional)"),"select","",[["",this.t("Nu transfera senzori","Do not transfer sensors")],...(bindings.length?(topology.rooms||[]).filter(r=>r.id!==id).map(r=>[r.id,r.name]):[])]);
      const binding=this.setupField(details,this.t("Senzorul care va fi păstrat","Temperature sensor to keep"),"select",bindings.length===1?bindings[0].id:"",[["",this.t("Alege senzorul","Choose sensor")],...bindings.map(b=>[b.id,b.name+" ("+b.entity_id+")"])]);
      const warning=this.node("p",this.t("Transferul înlocuiește lista senzorilor de temperatură a camerei alese. Istoricul vechi rămâne arhivat; validarea termică pornește cu configurația corectată.","The transfer replaces the selected room's temperature sensor list. Old history remains archived; thermal validation starts with the corrected configuration."),"status-warm");
      const button=this.setupButton(details,this.t("Confirmă eliminarea","Confirm removal"),()=>{
        const payload={collection,id,confirmed:true};
        if(target.value){if(!binding.value)return;payload.sensor_target=target.value;payload.binding_id=binding.value;}
        err.hidden=true;this.setupAction("remove",payload);
      },true);
      const refresh=()=>{
        binding.parentElement.hidden=!target.value;warning.hidden=!target.value;
        button.disabled=!!target.value&&!binding.value;
        button.textContent=target.value?this.t("Elimină dublura și transferă senzorul","Remove duplicate and transfer sensor"):this.t("Confirmă eliminarea","Confirm removal");
      };
      target.addEventListener("change",refresh);binding.addEventListener("change",refresh);
      details.insertBefore(warning,button);refresh();
    }else{
      this.setupButton(details,this.t("Confirmă eliminarea","Confirm removal"),
        ()=>this.setupAction("remove",{collection,id,confirmed:true}),true);
    }
    details.append(err);parent.append(details);
  }

  emitterConfiguration(room,t,d) {
    const box=this.node("details",undefined,"remove-confirm");box.append(this.node("summary",this.t("Terminale termice","Heat emitters")));
    const checks={};const f=this.setupForm(box,this.t("Salvează terminalele","Save emitters"),()=>this.setupAction("advanced_emitters",{id:room.id,emitters:Object.keys(checks).filter(k=>checks[k].checked)}));
    for(const [k,ro,en] of [["floor_water","Pardoseală cu apă","Hydronic floor"],["radiator","Calorifere","Radiators"],["fan_coil","Ventiloconvectoare","Fan coils"],["wall_radiant","Pereți radianți","Radiant walls"],["ceiling_radiant","Tavan radiant","Radiant ceiling"],["floor_electric","Pardoseală electrică","Electric floor"],["other","Alt tip","Other"]]){
      const label=this.node("label",this.t(ro,en));const check=this.node("input");check.type="checkbox";check.checked=(room.hub_emitters||[]).includes(k);label.append(check);f.form.append(label);checks[k]=check;
    }
    f.form.append(this.node("small",this.t("Salvează tipurile, apoi configurează zona și datele terminalelor mai jos. Algoritmul IPAT rămâne separat.","Save types, then configure the zone and emitter data below. The floor algorithm stays separate."),"muted"));
    f.finish();if(!(room.hub_emitters||[]).length)return box;
    const old=room.hub_terminal||{},profiles={},labels={floor_water:["IPAT apă","Hydronic floor"],radiator:["Calorifer","Radiator"],fan_coil:["Ventiloconvector","Fan coil"],wall_radiant:["Perete radiant","Radiant wall"],ceiling_radiant:["Tavan radiant","Radiant ceiling"],floor_electric:["Pardoseală electrică","Electric floor"],other:["Alt terminal","Other emitter"]};
    const specs={radiator:[["rated_w","Putere nominală W","Rated output W"],["rated_delta_c","ΔT nominal K","Rated ΔT K"],["exponent","Exponent documentat","Documented exponent"]],fan_coil:[["low_delta_c","ΔT inferior K","Lower ΔT K"],["high_delta_c","ΔT superior K","Upper ΔT K"],["low_w","Putere inferioară W","Lower output W"],["high_w","Putere superioară W","Upper output W"]],wall_radiant:[["area_m2","Suprafață m²","Area m²"],["coefficient_w_m2k","Coeficient W/m²K declarat","Declared coefficient W/m²K"]],ceiling_radiant:[["area_m2","Suprafață m²","Area m²"],["coefficient_w_m2k","Coeficient W/m²K declarat","Declared coefficient W/m²K"]],floor_electric:[["rated_w","Putere nominală W","Rated input W"]]};
    const sensors={radiator:["supply","return"],fan_coil:["supply","return","fan_state"],wall_radiant:["surface"],ceiling_radiant:["surface"],floor_electric:["electric_power"]},sensorLabels={supply:["Tur local","Local supply"],return:["Retur local","Local return"],surface:["Suprafață locală","Local surface"],fan_state:["Treaptă ventilator raportată","Reported fan speed"],electric_power:["Putere electrică măsurată","Measured electric input"]};
    const form=this.setupForm(box,this.t("Salvează configurarea terminalelor","Save emitter configuration"),()=>this.setupAction("advanced_terminal",{id:room.id,terminal:{zone_id:zone.value,reference:reference.value,profiles:Object.fromEntries(Object.entries(profiles).map(([k,fields])=>[k,Object.fromEntries(Object.entries(fields).map(([p,e])=>[p,e.value===""?null:e.type==="number"?Number(e.value):e.value]))]))}}));
    const zone=this.setupField(form.form,this.t("Zonă termică asociată","Linked thermal zone"),"select",old.zone_id||"",[["",this.t("Selectează","Select")],...(t.zones||[]).map(z=>[z.id,z.name])]);zone.required=true;
    const reference=this.setupField(form.form,this.t("Sursă date tehnice (opțional)","Technical reference (optional)"),"text",old.reference||"");
    for(const k of room.hub_emitters){form.form.append(this.node("strong",this.t(...labels[k])));const fields=profiles[k]={},prev=old.profiles?.[k]||{};
      for(const [key,ro,en] of specs[k]||[]){const e=fields[key]=this.setupField(form.form,this.t(ro,en),"number",prev[key]??"");e.step="any";e.min=".01";}
      for(const key of sensors[k]||[]){const options=[["",this.t("Neasociat","Not linked")],...Object.values(this._hass.states||{}).filter(s=>key==="fan_state"?["sensor","select"].includes(s.entity_id?.split(".")[0]):s.entity_id?.startsWith("sensor.")&&(key==="electric_power"?["W","kW"]:["°C","°F","K","C","F"]).includes(s.attributes?.unit_of_measurement)).map(s=>[s.entity_id,s.attributes?.friendly_name||s.entity_id])];if(prev[key]&&!options.some(x=>x[0]===prev[key]))options.push([prev[key],prev[key]]);fields[key]=this.entityField(form.form,this.t(...sensorLabels[key]),prev[key]||"",options);}
      if(k==="fan_coil")fields.fan_setting=this.setupField(form.form,this.t("Treaptă pentru tabelul declarat","Fan setting for declared table"),"text",prev.fan_setting||"");
    }
    form.form.append(this.node("small",this.t("Datele de catalog sunt opționale. Nu sunt puteri termice măsurate. Pentru camere mixte nu atribui automat căldura fiecărui terminal.","Catalogue data are optional. They are not measured thermal output. Mixed rooms are not automatically apportioned."),"muted"));form.finish();
    if(old.zone_id){this.setupButton(box,this.t("Am modificat manual un terminal — începe o observație nouă","I manually adjusted an emitter — start a new observation"),()=>{if(window.confirm(this.t("Confirmi intervenția? Fereastra de analiză se reia.","Confirm intervention? The analysis window restarts.")))this.setupAction("advanced_terminal_intervention",{id:room.id,confirmed:true});},true);}
    return box;
  }

  universalEmitterPanel(entry){
    const box=this.node("section",undefined,"card"),mode=this.displayMode||"heating",rows=entry.universal_emitters?.[mode]||{};if(!Object.keys(rows).length)return this.node("div");
    box.append(this.node("h2",this.t("Analiză terminale universale","Universal emitter analysis")));
    const labels={configure_terminal:["Configurează terminalele și zona","Configure emitters and zone"],configure_rooms:["Completează asocierea camerelor și senzorilor","Complete room and sensor mapping"],collecting:["Colectare 24 h","Collecting 24 h"],collecting_48h:["Colectare 48 h înainte de reglaje locale","Collecting 48 h before local adjustments"],sensor_quality_review:["Verifică senzorii","Review sensors"],insufficient_data:["Date insuficiente","Insufficient data"],near_targets:["Echilibru și confort observate","Observed balance and comfort"],review_cooling_and_condensation:["Verifică răcirea și condensul","Review cooling and condensation"],review_common_delivery:["Revizuiește aportul termic comun","Review common heat delivery"],common_not_persistent:["Abaterea comună nu este persistentă","Common deviation is not persistent"],weather_not_comparable:["Vreme necomparabilă","Weather not comparable"],review_local_delivery:["Verifică aportul termic local","Review local heat delivery"],imbalance_not_persistent:["Dezechilibru nepersistent","Imbalance is not persistent"]};
    const guidance={review_floor_balance:["Echilibrare IPAT","Floor balancing"],review_radiator_valve_and_delivery:["Verifică robinetul, returul și aportul caloriferului","Review valve, return and radiator output"],review_fan_stage_filter_and_delivery:["Verifică treapta ventilatorului, filtrul și aportul","Review fan speed, filter and output"],review_wall_circuit_and_surface:["Verifică circuitul și temperatura peretelui","Review circuit and wall temperature"],review_ceiling_circuit_and_surface:["Verifică circuitul și temperatura tavanului","Review circuit and ceiling temperature"],review_thermostat_and_floor_limit:["Verifică termostatul și limita pardoselii","Review thermostat and floor limit"],review_documented_terminal:["Verifică terminalul conform documentației","Review documented emitter"]};
    for(const [id,r] of Object.entries(rows)){const room=entry.topology.rooms.find(x=>x.id===id);if(!room)continue;const line=this.node("article",undefined,"room-tile");line.append(this.node("strong",room.name),this.node("p",this.t(...(labels[r.status]||[r.status,r.status]))));if(Number.isFinite(r.mean_error_c))line.append(this.node("p",this.t("Abatere medie: ","Mean deviation: ")+r.mean_error_c.toFixed(2)+" °C"));if(r.direction)line.append(this.node("p",this.t("Direcție ipotetică: ","Hypothetical direction: ")+(["raise","increase"].includes(r.direction)?this.t("creștere aport","increase delivery"):this.t("reducere aport","reduce delivery"))));if(r.common_supply_candidate)line.append(this.node("p",this.t("Candidat de revizuire tur comun după confirmarea regimului","Candidate for common supply review after operating conditions are confirmed")));for(const k of r.guidance||[])if(guidance[k])line.append(this.node("small",this.t(...guidance[k])));for(const [k,v] of Object.entries(r.references||{}))line.append(this.node("p",k+" · "+(Number.isFinite(v.reference_w)?this.t("Scenariu declarat ","Declared scenario ")+v.reference_w.toFixed(0):this.t("Intrare electrică măsurată ","Measured electric input ")+v.electric_w.toFixed(0))+" W"));box.append(line);}
    box.append(this.node("small",this.t("Direcții consultative, nu comenzi. Verifică regimul real și intervențiile înaintea reglajelor.","Advisory directions, not commands. Review actual operation and interventions before adjustment."),"muted"));return box;
  }

  advancedTelemetry(group,item,t,d) {
    const box=this.node("details",undefined,"remove-confirm");
    box.append(this.node("summary",this.t("Senzori suplimentari","Additional sensors")));
    const roles=group==="rooms"?[["humidity","Umiditate","Humidity"],["surface_temperature","Temperatura suprafeței","Surface temperature"]]:[["supply_temperature","Tur","Supply temperature"],["return_temperature","Retur","Return temperature"],["flow","Debit","Flow"],["pressure","Presiune","Pressure"],["pump","Pompă","Pump"]];
    const fields={},entities=d.advanced_entities||[];
    const f=this.setupForm(box,this.t("Salvează senzorii suplimentari","Save additional sensors"),()=>this.setupAction("advanced_telemetry",{group,id:item.id,bindings:Object.fromEntries(Object.entries(fields).map(([k,v])=>[k,v.value||null]))}));
    for(const [role,ro,en] of roles){
      const current=(t.telemetry||[]).find(b=>b.group===group&&b.owner_id===item.id&&b.role===role)?.entity_id||"";
      const options=[["",this.t("Neasociat","Not linked")],...entities.filter(e=>e.roles.includes(role)).map(e=>[e.entity_id,e.name+" · "+e.entity_id])];
      if(current&&!options.some(x=>x[0]===current))options.push([current,current]);
      fields[role]=this.entityField(f.form,this.t(ro,en),current,options);
    }
    f.finish();return box;
  }
  advancedEconomics(source,d) {
    const box=this.node("details",undefined,"remove-confirm");
    box.append(this.node("summary",this.t("Costuri și randament · Expert","Costs and efficiency · Expert")));
    const num=x=>x.value===""?null:Number(x.value);
    const plan=source.hub_tariff||{mode:"fixed"},tf=this.setupForm(box,this.t("Salvează tariful comun","Save shared tariff"),()=>this.setupAction("advanced_tariff_plan",{id:source.id,plan:mode.value==="fixed"?{mode:"fixed",price:num(fixed),currency:currency.value}:mode.value==="day_night"?{mode:"day_night",currency:currency.value,day_start:day.value,night_start:night.value,day_price:num(dayPrice),night_price:num(nightPrice)}:{mode:"dynamic",currency:currency.value,entity_id:entity.value}}));
    const mode=this.setupField(tf.form,this.t("Tip tarif electric","Electric tariff type"),"select",plan.mode,[["fixed",this.t("Fix","Fixed")],["day_night",this.t("Zi/noapte","Day/night")],["dynamic",this.t("Dinamic","Dynamic")]]);
    const currency=this.setupField(tf.form,this.t("Monedă","Currency"),"text",plan.currency||source.currency||"RON");
    const fixed=this.setupField(tf.form,this.t("Tarif fix / kWh","Fixed tariff / kWh"),"number",source.tariff??"");fixed.step="any";fixed.min=0;
    const day=this.setupField(tf.form,this.t("Început zi","Day starts"),"time",plan.day_start||"07:00");
    const night=this.setupField(tf.form,this.t("Început noapte","Night starts"),"time",plan.night_start||"23:00");
    const dayPrice=this.setupField(tf.form,this.t("Tarif zi / kWh","Day price / kWh"),"number",plan.day_price??"");dayPrice.step="any";dayPrice.min=0;
    const nightPrice=this.setupField(tf.form,this.t("Tarif noapte / kWh","Night price / kWh"),"number",plan.night_price??"");nightPrice.step="any";nightPrice.min=0;
    const candidates=[["",this.t("Selectează","Select")],...Object.values(this._hass.states||{}).filter(s=>s.entity_id?.startsWith("sensor.")&&["kWh","MWh"].includes((s.attributes?.unit_of_measurement||"").split("/")[1])).map(s=>[s.entity_id,s.attributes?.friendly_name||s.entity_id])];if(plan.entity_id&&!candidates.some(x=>x[0]===plan.entity_id))candidates.push([plan.entity_id,plan.entity_id]);
    const entity=this.entityField(tf.form,this.t("Senzor tarif dinamic","Dynamic tariff sensor"),plan.entity_id||"",candidates);
    const update=()=>{for(const [e,m] of [[fixed,"fixed"],[day,"day_night"],[night,"day_night"],[dayPrice,"day_night"],[nightPrice,"day_night"],[entity,"dynamic"]]){e.parentElement.hidden=mode.value!==m;e.required=mode.value===m&&e!==fixed;}};mode.addEventListener("change",update);update();tf.finish();
    if(["heat_pump","electric"].includes(source.source_type)){
      const p=source.hub_solar_plan||{},sale=source.hub_export_price||{};
      const sf=this.setupForm(box,this.t("Salvează scenariul PV/baterie","Save PV/battery scenario"),()=>this.setupAction("advanced_solar_plan",{id:source.id,plan:watts.value===""?null:{additional_w:num(watts),reserve_w:num(reserve),min_soc:num(soc)},export_price:{price:num(exportPrice),currency:exportCurrency.value}}));
      const watts=this.setupField(sf.form,this.t("Putere suplimentară W","Additional input W"),"number",p.additional_w??"");watts.step="any";watts.min=1;
      const reserve=this.setupField(sf.form,this.t("Rezervă export W","Export reserve W"),"number",p.reserve_w??0);reserve.step="any";reserve.min=0;
      const soc=this.setupField(sf.form,this.t("SOC minim %","Minimum SOC %"),"number",p.min_soc??0);soc.step="any";soc.min=0;soc.max=100;
      const exportPrice=this.setupField(sf.form,this.t("Compensație export / kWh","Export compensation / kWh"),"number",sale.price??"");exportPrice.step="any";
      const exportCurrency=this.setupField(sf.form,this.t("Monedă export","Export currency"),"text",sale.currency||plan.currency||source.currency||"RON");sf.finish();
    }
    if(["heat_pump","electric"].includes(source.source_type)){
      const f=this.setupForm(box,this.t("Salvează COP de scenariu","Save scenario COP"),()=>this.setupAction("advanced_cop",{id:source.id,cop:num(cop)}));
      const cop=this.setupField(f.form,this.t("COP ipotetic (nu COP măsurat)","Scenario COP (not measured COP)"),"number",source.scenario_cop??"");cop.min=.1;cop.max=20;cop.step=.01;
      f.finish();
    }else if(["gas","biomass","district","other"].includes(source.source_type)){
      const old=source.fuel||{},fields={};
      const f=this.setupForm(box,this.t("Salvează combustibilul și randamentul","Save fuel and efficiency"),()=>this.setupAction("advanced_fuel",{id:source.id,fields:Object.fromEntries(Object.entries(fields).map(([k,v])=>[k,v.type==="number"?num(v):v.value||null]))}));
      const select=(k,ro,en,value,opts)=>fields[k]=this.setupField(f.form,this.t(ro,en),"select",value,opts);
      const number=(k,ro,en,value,min,max)=>{const a=fields[k]=this.setupField(f.form,this.t(ro,en),"number",value??"");a.min=min;a.max=max;a.step="any";return a;};
      const units=["kWh","MWh","Gcal","m3","L","kg","t","cylinder","bag"].map(x=>[x,x]);
      select("kind","Combustibil","Fuel",old.kind||({gas:"natural_gas",biomass:"pellets",district:"district_heat"}[source.source_type]||"other"),[["natural_gas",this.t("Gaz natural","Natural gas")],["lpg","GPL / LPG"],["pellets",this.t("Peleți","Pellets")],["wood",this.t("Lemn","Wood")],["district_heat",this.t("Termoficare","District heat")],["other",this.t("Altul","Other")]]);
      select("basis","Bază calorifică","Energy basis",old.basis||(source.source_type==="district"?"delivered_heat":"HHV"),[["HHV",this.t("Putere calorifică superioară (PCS)","Higher heating value")],["LHV",this.t("Putere calorifică inferioară (PCI)","Lower heating value")],["delivered_heat",this.t("Căldură livrată","Delivered heat")]]);
      select("billing_unit","Unitate facturată","Billing unit",old.billing_unit||"kWh",units);
      number("tariff","Preț / unitate facturată","Price / billing unit",old.tariff,0,1000000).required=true;
      fields.fuel_currency=this.setupField(f.form,this.t("Monedă","Currency"),"text",old.currency||source.currency||"RON");fields.fuel_currency.required=true;
      number("billing_kwh_per_unit","Conversie kWh/unitate facturată","Billing conversion kWh/unit",old.billing_kwh_per_unit,.000001,1e9);
      const sensors=[["",this.t("Fără contor","No meter")],...(d.advanced_entities||[]).filter(e=>e.entity_id.startsWith("sensor.")).map(e=>[e.entity_id,e.name+" · "+(e.unit||"")+" · "+e.entity_id])];
      if(old.meter_entity&&!sensors.some(x=>x[0]===old.meter_entity))sensors.push([old.meter_entity,old.meter_entity]);
      fields.meter_entity=this.entityField(f.form,this.t("Contor combustibil","Fuel meter"),old.meter_entity||"",sensors);
      select("meter_unit","Unitate contor","Meter unit",old.meter_unit||"",[["",this.t("Neconfigurat","Not configured")],...units]);
      number("meter_kwh_per_unit","Conversie kWh/unitate contor","Meter conversion kWh/unit",old.meter_kwh_per_unit,.000001,1e9);
      number("efficiency_percent","Randament declarat (%)","Declared efficiency (%)",old.efficiency_percent,.1,120);
      number("auxiliary_kwh_per_heat_kwh","Electricitate auxiliară (kWh/kWh util)","Auxiliary electricity (kWh/useful kWh)",old.auxiliary_kwh_per_heat_kwh,0,10);
      f.form.append(this.node("small",this.t("Completează conversiile și randamentul conform documentației și facturilor tale. Valorile nu sunt presupuse. Pentru kWh și MWh conversia este fixă.","Use conversions and efficiency from your documentation and bills. Values are not assumed. kWh and MWh use fixed conversions."),"muted"));
      f.finish();
    }
    return box;
  }
  advancedHybrid(zone) {
    const box=this.node("details",undefined,"remove-confirm");
    box.append(this.node("summary",this.t("Strategie hibridă declarată","Declared hybrid strategy")));
    const f=this.setupForm(box,this.t("Salvează strategia","Save strategy"),()=>this.setupAction("advanced_hybrid",{id:zone.id,strategy:strategy.value,threshold_c:threshold.value===""?null:Number(threshold.value)}));
    const strategy=this.setupField(f.form,this.t("Cum lucrează sursele","How sources operate"),"select",zone.source_strategy||"unknown",[["unknown",this.t("Necunoscut","Unknown")],["alternate",this.t("Alternativ","Alternate")],["parallel",this.t("În paralel","Parallel")],["cascade",this.t("Cascadă","Cascade")],["manual",this.t("Manual","Manual")]]);
    const threshold=this.setupField(f.form,this.t("Prag exterior declarat (°C)","Declared outdoor threshold (°C)"),"number",zone.declared_switch_c??"");threshold.min=-60;threshold.max=50;
    f.form.append(this.node("small",this.t("Doar analiză. Nu modifică pragurile AHS sau echipamentele.","Advisory only. Does not change AHS thresholds or equipment."),"muted"));
    f.finish();return box;
  }

  sharedEnergyPanel(entry){
    const box=this.node("section",undefined,"card"),data=entry.hub_energy||{},econ=data.economics||{},fmt=(v,u="")=>Number.isFinite(v)?v.toFixed(3)+(u?" "+u:""):"—";
    box.append(this.node("h2",this.t("Energie și tarife comune Termic Hub","Termic Hub shared energy and tariffs")));
    for(const s of entry.topology.sources||[]){const d=this.node("details");d.append(this.node("summary",s.name));const rate=econ.tariffs?.[s.id],cost=econ.costs?.[s.id],solar=data.solar_advice?.[s.id];if(rate)d.append(this.node("p",this.t("Tarif actual: ","Current tariff: ")+fmt(rate.price,(rate.currency||"")+"/kWh")));if(cost)d.append(this.node("p",this.t("Cost util de scenariu: ","Scenario useful heat cost: ")+fmt(cost.amount,cost.currency+"/kWh")));for(const [k,row] of Object.entries(data.interval_costs?.[s.id]||{})){const label={daily:["Astăzi","Today"],weekly:["Săptămână","Week"],monthly:["Lună","Month"],annual:["An","Year"]}[k]||[k,k];d.append(this.node("p",this.t(...label)+": "+(row?Object.entries(row.costs||{}).map(([c,v])=>fmt(v,c)).join(", ")+" · "+fmt(row.priced_kwh,"kWh")+" / "+fmt(row.kwh,"kWh"):"—")));}if(solar)d.append(this.node("p",this.t("Scenariu PV: ","PV scenario: ")+(solar.status==="opportunity"?this.t("oportunitate consultativă","advisory opportunity"):this.t("condiții incomplete","conditions not met"))+" · "+fmt(solar.available_w,"W")));box.append(d);}
    const grid=data.installation_summary?.grid,context=data.installation_summary?.energy_context;if(grid?.status==="measured")box.append(this.node("p",this.t("Import / export: ","Import / export: ")+fmt(grid.import_w,"W")+" / "+fmt(grid.export_w,"W")));if(context)box.append(this.node("p",this.t("Producție PV / SOC baterie: ","PV output / battery SOC: ")+fmt(context.pv_w,"W")+" / "+fmt(context.battery_soc,"%")));
    this.predictiveComfort(box,data.prediction);
    // Detailed joint/cooling models appear under Analysis > Expert.
    for(const s of entry.topology.sources||[]){const opt=data.prediction?.supply_optimization?.[s.id];if(!opt)continue;const d=this.node("details");d.append(this.node("summary",s.name+" · "+this.t("Scenarii tur învățate · 3 h","Learned supply scenarios · 3 h")));const labels={collecting:["Colectare","Collecting"],unsupported_topology:["Topologie neconfirmată","Unsupported topology"],isolation_sensors_missing:["Mapează modurile și debitele independente ale surselor","Map independent source modes and flows"],configure_forecast:["Configurează prognoza meteo","Configure weather forecast"],current_regime_missing:["Lipsește ora completă de încălzire","Full heating hour missing"],forecast_missing:["Prognoză incompletă","Incomplete forecast"],model_not_validated:["Modelul necesită date și variații ale turului","Model needs data and supply variation"],validated_association:["Model observațional validat","Validated observational model"],outside_observed_domain:["În afara domeniului observat","Outside observed domain"],current_regime_changed:["Regimul actual s-a schimbat","Current regime changed"]};d.append(this.node("p",this.t(...(labels[opt.status]||[opt.status,opt.status]))));const names={baseline:["Actual","Baseline"],lower:["Tur -1°C","Supply -1°C"],higher:["Tur +1°C","Supply +1°C"],preheat:["Preîncălzire","Preheat"],defer:["Amânare","Defer"],optimized_economic_candidate:["Tur orar optimizat economic","Economically optimized hourly supply"],optimized_pv_candidate:["Tur orar optimizat PV","PV-optimized hourly supply"],optimized_comfort_candidate:["Recuperare confort","Comfort recovery"]};for(const q of opt.scenarios||[]){d.append(this.node("p",this.t(...names[q.name])+" · "+q.steps.map(h=>h.supply_c.toFixed(1)+"°C").join(" → ")+(q.all_comfort?" · OK":" · "+this.t("confort neconfirmat","comfort not confirmed"))));for(const [rid,v] of Object.entries(q.steps.at(-1).rooms)){const room=entry.topology.rooms.find(r=>r.id===rid);d.append(this.node("p",(room?.name||rid)+" · "+v.temperature_c.toFixed(2)+" ± "+v.margin_c.toFixed(2)+"°C"+(q.first_comfort_hour?.[rid]?" · "+this.t("prima oră confort ","first comfort hour ")+q.first_comfort_hour[rid]:"")));}if(Number.isFinite(q.cost))d.append(this.node("p",this.t("Cost scenariu: ","Scenario cost: ")+q.cost.toFixed(3)+" "+q.currency));if(Number.isFinite(q.pv_scenario_cost))d.append(this.node("p",this.t("Cost PV condiționat: ","Conditional PV cost: ")+q.pv_scenario_cost.toFixed(3)+" "+q.currency));}if(Number.isFinite(opt.minimum_supported_supply_c))d.append(this.node("p",this.t("Tur minim susținut: ","Lowest supported supply: ")+opt.minimum_supported_supply_c.toFixed(1)+"°C"));if(opt.comfort_candidate)d.append(this.node("p",this.t("Candidat confort: ","Comfort candidate: ")+this.t(...names[opt.comfort_candidate])));if(Number.isFinite(opt.supported_scenario_count))d.append(this.node("p",this.t("Combinații orare susținute: ","Supported hourly combinations: ")+opt.supported_scenario_count+"/27"));for(const p of opt.curve_points||[])d.append(this.node("p",this.t("Scenariu curbă locală: ","Local curve scenario: ")+p.outdoor_c+"°C → "+p.supply_c+"°C"));if(opt.economic_candidate)d.append(this.node("p",this.t("Candidat economic: ","Economic candidate: ")+this.t(...names[opt.economic_candidate])));if(opt.pv_candidate)d.append(this.node("p",this.t("Candidat PV: ","PV candidate: ")+this.t(...names[opt.pv_candidate])));d.append(this.node("small",this.t("Asociere condiționată, nu dovadă cauzală. Fără comenzi automate.","Conditional association, not causal proof. No automatic commands."),"muted"));box.append(d);}
    for(const s of entry.topology.sources||[]){const schedule=data.prediction?.sources?.[s.id]?.tariff_schedule;if(!schedule)continue;
      const d=this.node("details");d.append(this.node("summary",s.name+" · "+this.t("Scenariu tarife următoarele 24 h","Next 24 h tariff scenario")));
      if(schedule.status==="scheduled_scenario"){const first=schedule.hours[0],fmt=v=>v.toFixed(3);
        d.append(this.node("p",this.t("Diferență maximă per kWh electric: ","Maximum difference per electrical kWh: ")+fmt(schedule.difference_per_kwh)+" "+first.currency));
        for(const h of schedule.hours)d.append(this.node("p",new Date(h.start*1000).toLocaleString()+" · "+fmt(h.amount)+" "+h.currency+"/kWh"));
      }else d.append(this.node("p",schedule.status==="future_tariff_unavailable"?this.t("Senzorul dinamic nu furnizează tarife viitoare.","The dynamic sensor does not supply future tariffs."):this.t("Tarif neconfigurat.","Tariff not configured.")));
      d.append(this.node("small",this.t("Compară aceeași energie electrică, nu aceeași căldură. Nu recomandă mutarea consumului.","Compares identical electricity, not identical heat. Does not recommend shifting consumption."),"muted"));box.append(d);
    }
    box.append(this.node("small",this.t("Aceleași date ca în Surse de căldură. Costurile pe intervale observate nu sunt factură; scenariile nu comandă echipamente.","Same data as Heating sources. Observed interval costs are not a bill; scenarios do not control equipment."),"muted"));return box;
  }

  predictiveComfort(parent,data){
    if(!data)return;
    const box=this.node("details");box.append(this.node("summary",this.t("Prognoză confort · regim neschimbat","Comfort forecast · unchanged operation")));
    const states={hourly_forecast_unavailable:["Sursa meteo nu oferă prognoză orară","Weather source has no hourly forecast"],collecting:["Colectare / model nevalidat","Collecting / model not validated"],room_data_missing:["Date cameră insuficiente","Room data missing"],configure_forecast:["Configurează prognoza meteo","Configure weather forecast"],screened:["Prognoză analizată","Forecast screened"],cold_risk:["Risc de temperatură scăzută","Low temperature risk"],warm_risk:["Risc de temperatură ridicată","High temperature risk"],both_risks:["Abatere posibilă în ambele direcții","Possible deviation in both directions"],within_screen:["În limitele analizei","Within screening limits"]};
    for(const r of Object.values(data.rooms||{})){box.append(this.node("p",r.room+" · "+this.t(...(states[r.status]||[r.status,r.status]))));for(const h of r.horizons||[])box.append(this.node("small",new Date(h.at*1000).toLocaleString()+" · "+h.temperature_c.toFixed(2)+" °C · MAE "+h.test_mae_c.toFixed(2)+" °C · "+this.t(...states[h.status])));}
    box.append(this.node("p",this.t("Prognoza se analizează la finalul fiecărei ore sau la actualizarea Jurnalului inteligent. MAE este eroarea medie a testului, nu un interval de încredere. Prognoza presupune regim neschimbat; nu autorizează oprirea, preîncălzirea sau modificarea turului.","Forecast is analyzed at each completed hour or on journal refresh. MAE is mean test error, not a confidence interval. Forecast assumes unchanged behavior; it does not authorize stopping, preheating or changing supply temperature."),"muted"));parent.append(box);
  }

  extendedPrediction(parent,data,roomName){
    const en=this.uiLanguage==="en"||this.panelLanguage==="en";
    const tr=(ro,english)=>en?english:ro;
    const node=(tag,label)=>{const n=document.createElement(tag);if(label!==undefined)n.textContent=label;return n;};
    const labels={collecting:["Colectare date","Collecting data"],configure_forecast:["Asociază prognoza meteo","Link weather forecast"],configure_humidity_surface:["Asociază umiditate și suprafețe","Link humidity and surfaces"],room_data_missing:["Date cameră insuficiente","Missing room data"],current_cooling_missing:["Lipsește ora completă de răcire","Full cooling hour missing"],forecast_missing:["Prognoză incompletă","Incomplete forecast"],model_not_validated:["Modelul necesită date și variații independente","Model needs data and independent variation"],validated_association:["Model observațional validat","Validated observational model"],outside_observed_domain:["În afara domeniului măsurat","Outside observed domain"],current_regime_changed:["Regim schimbat","Operating regime changed"],cooling_inactive:["Răcirea nu este activă","Cooling inactive"],condensation_screen_blocked:["Recomandări blocate: risc condens/date insuficiente","Advice blocked: condensation risk/missing data"],independent_meters_missing:["Necesită contoare independente și limite confirmate","Independent meters and confirmed boundaries needed"],current_regime_missing:["Lipsește regimul orar complet","Full operating hour missing"],screen_clear:["Screening fără risc detectat","No risk detected by screen"],humidity_missing:["Umiditate/temperatură indisponibilă","Humidity/temperature unavailable"],surface_or_supply_missing:["Suprafață/tur indisponibil","Surface/supply unavailable"],condensation_risk:["Risc condens","Condensation risk"]};
    const status=x=>(labels[x]||[x,x])[en?1:0];
    const add=(box,text)=>box.append(node("p",text));
    for(const [sid,row] of Object.entries(data?.cooling_optimization||{})){
      const d=node("details");d.append(node("summary",tr("Răcire predictivă și condens","Predictive cooling and condensation")+" · "+(roomName(sid)||sid)));add(d,status(row.status));
      for(const [rid,q] of Object.entries(row.condensation||{})){add(d,(roomName(rid)||rid)+" · "+status(q.status)+(Number.isFinite(q.dew_point_c)?" · "+tr("Punct de rouă","Dew point")+" "+q.dew_point_c.toFixed(1)+" °C":""));}
      if(Number.isFinite(row.minimum_screen_supply_c))add(d,tr("Prag minim de screening al turului: ","Minimum screened supply: ")+row.minimum_screen_supply_c.toFixed(1)+" °C");
      if(Number.isFinite(row.highest_supported_cooling_supply_c))add(d,tr("Tur maxim susținut în scenarii: ","Highest supported scenario supply: ")+row.highest_supported_cooling_supply_c.toFixed(1)+" °C");
      for(const q of row.scenarios||[]){const chosen=q.name===row.economic_candidate;add(d,(chosen?"★ ":"")+(q.name==="baseline"?tr("Referință","Baseline"):tr("Scenariu","Scenario"))+" · "+q.steps.map(h=>h.supply_c.toFixed(1)+"°C").join(" → ")+" · "+(q.all_comfort?"OK":tr("confort neconfirmat","comfort not confirmed"))+(Number.isFinite(q.cost)?" · "+q.cost.toFixed(3)+" "+q.currency:""));for(const [rid,v] of Object.entries(q.steps.at(-1).rooms))add(d,(roomName(rid)||rid)+" · "+v.temperature_c.toFixed(2)+" ± "+v.margin_c.toFixed(2)+" °C");}
      d.append(node("small",tr("Marja configurată (2–5 K) peste punctul de rouă este screening, nu protecție fizică sau prognoză de umiditate. Nu înlocuiește protecțiile producătorului.","Configured margin (2–5 K) above dew point is screening, not a physical interlock or humidity forecast. Does not replace manufacturer protections.")));parent.append(d);
    }
    for(const row of Object.values(data?.joint_optimization||{})){
      const d=node("details");d.append(node("summary",tr("Răspuns la puteri măsurate","Measured-input response")+" · "+row.names.join(" + ")));add(d,status(row.status));add(d,row.names.map((n,i)=>n+" ("+(row.types[i]==="electric"?tr("electric kW","electrical kW"):tr("termic kW","thermal kW"))+")").join(" · "));
      for(const q of row.scenarios||[]){add(d,(q.name===row.economic_candidate?"★ ":"")+(q.name==="baseline"?tr("Referință","Baseline"):tr("Scenariu","Scenario"))+" · "+q.steps.map(h=>h.inputs_kw.map(v=>v.toFixed(2)).join(" / ")).join(" → ")+" kW · "+(q.all_comfort?"OK":tr("confort neconfirmat","comfort not confirmed"))+(Number.isFinite(q.cost)?" · "+q.cost.toFixed(3)+" "+q.currency:""));for(const [rid,v] of Object.entries(q.steps.at(-1).rooms))add(d,(roomName(rid)||rid)+" · "+v.temperature_c.toFixed(2)+" ± "+v.margin_c.toFixed(2)+" °C");}
      d.append(node("small",tr("Puteri măsurate, nu comenzi sau capacități garantate; costul mixt nu este estimat din electricitatea auxiliară.","Measured inputs, not commands or guaranteed capacity; mixed fuel cost is not inferred from auxiliary electricity.")));parent.append(d);
    }
  }

  renderSourceSelection(section,t) {
    section.append(this.node("p",this.t("Alege echipamentele din catalogul Surse de căldură. Senzorii și parametrii se configurează o singură dată, în acel tab.","Choose equipment from the Heat sources catalog. Sensors and parameters are configured once in that tab.")));
    this.setupButton(section,this.t("Deschide configuratorul surselor","Open source catalog"),()=>this.dispatchEvent(new CustomEvent("termic-hub-open-source-catalog",{bubbles:true,composed:true})),true);
    if(!t.sources.length)section.append(this.node("p",this.t("Nu există surse în catalog. Adaugă mai întâi echipamentele.","No sources in the catalog. Add equipment first."),"muted"));
    if(!t.zones.length){const f=this.setupForm(section,this.t("Adaugă sistem de încălzire","Add heating system"),()=>this.setupAction("add_zone",{name:name.value}));const name=this.setupField(f.form,this.t("Nume sistem","System name"),"text",this.t("Sistem principal","Main system"));name.required=true;f.finish();}
    const opts=[["",this.t("Nicio sursă","No source")],...t.sources.map(s=>[s.id,s.name])];
    for(const z of t.zones){
      const row=this.node("div",undefined,"setup-item");row.append(this.node("h3",z.name));
      const assigned=t.sources.filter(s=>s.zone_ids?.includes(z.id));
      const existingPrimary=assigned.find(s=>s.id===z.hub_primary_source_id);
      const f=this.setupForm(row,this.t("Salvează asocierea surselor","Save source assignment"),()=>{
        const selected=primary.value||null;
        const aux=checks.filter(c=>c.checked&&c.value!==selected).map(c=>c.value);
        this.setupAction("hub_assignment",{id:z.id,strategy:strategy.value,primary:selected,auxiliaries:aux});
      });
      const strategy=this.setupField(f.form,this.t("Cum funcționează sistemul?","How does the system operate?"),"select",z.source_strategy||"unknown",[["unknown",this.t("Neconfigurat / fără surse","Unconfigured / no sources")],["single",this.t("Sursă unică","Single source")],["alternate",this.t("Alternativ (principală + auxiliară)","Alternate (primary + auxiliary)")],["cascade",this.t("Cascadă de pompe de căldură","Heat pump cascade")],["parallel",this.t("Surse simultane","Simultaneous sources")],["manual",this.t("Selecție manuală","Manual selection")]]);
      const primary=this.setupField(f.form,this.t("Sursă principală","Primary source"),"select",existingPrimary?.id||"",opts);
      const group=this.node("div",undefined,"setup-item");group.append(this.node("strong",this.t("Surse auxiliare / membri ai cascadei","Auxiliary sources / cascade members")));
      const checks=t.sources.map(s=>{const label=this.node("label",s.name),c=this.node("input");c.type="checkbox";c.value=s.id;c.checked=assigned.some(a=>a.id===s.id)&&s.id!==existingPrimary?.id;label.prepend(c);group.append(label);return c;});
      const sync=()=>{group.hidden=["unknown","single"].includes(strategy.value);primary.disabled=strategy.value==="unknown";if(primary.disabled)primary.value="";for(const c of checks){c.disabled=c.value===primary.value||group.hidden;if(c.disabled)c.checked=false;}};
      strategy.onchange=primary.onchange=sync;
      // Preserve current relationships while opening an unconfigured old zone.
      if(assigned.length&&strategy.value==="unknown"){strategy.value=assigned.length===1?"single":"manual";if(assigned.length===1)primary.value=assigned[0].id;}
      sync();f.form.append(group,this.node("small",this.t("Alegerea descrie instalația pentru analiză; nu trimite comenzi și nu schimbă controlerul cascadei.","This describes the installation for analysis; it sends no commands and does not change the cascade controller."),"muted"));f.finish();
      const zf=this.setupForm(row,this.t("Confirmă modul de lucru","Confirm operating setup"),()=>this.setupAction("zone_settings",{id:z.id,operating_mode:op.value,circuit_control:cc.value}));
      const op=this.setupField(zf.form,this.t("Cum este reglată temperatura apei?","How is water temperature controlled?"),"select",z.operating_mode,[["unknown",this.t("Nu știu","Not sure")],["weather",this.t("Automat după vreme","Weather compensation")],["fixed",this.t("Temperatură fixă","Fixed temperature")],["onoff",this.t("Pornit/oprit după termostat","Thermostat on/off")]]);
      const cc=this.setupField(zf.form,this.t("Cum sunt reglate circuitele?","How are the loops controlled?"),"select",z.circuit_control,[["unknown",this.t("Nu știu","Not sure")],["manual",this.t("Manual, de la debitmetre","Manual flow meters")],["open",this.t("Permanent deschise","Always open")],["automatic",this.t("Automat, cu actuatoare","Automatic actuators")]]);
      zf.finish();section.append(row);
    }
    for(const s of t.sources){
      if(!s.zone_ids?.length)continue;
      this.setupButton(section,this.t("Dezasociază din Termoreglare: ","Unlink from thermal regulation: ")+s.name,()=>{
        if(window.confirm(this.t("Elimini asocierea din analiză? Echipamentul și senzorii rămân în catalog.","Remove this analysis association? Equipment and sensors remain in the catalog.")))this.setupAction("hub_unlink_source",{id:s.id,confirmed:true});
      },true);
    }
  }

  renderEquipmentDetails(section,t,d) {
    const num=field=>field.value===""?null:Number(field.value);
      const types=[["heat_pump",this.t("Pompă de căldură","Heat pump")],["gas",this.t("Centrală pe gaz","Gas boiler")],["electric",this.t("Electric","Electric")],["biomass",this.t("Lemne / peleți","Wood / pellets")],["district",this.t("Termoficare","District heating")],["hybrid",this.t("Hibrid","Hybrid")],["other",this.t("Altă sursă","Other source")],["unintegrated",this.t("Fără integrare","Not integrated")]];
      for(const source of t.sources.filter(s=>s.id===this.hubEquipmentSource)){
        const row=this.node("div",undefined,"setup-item");row.append(this.node("strong","♨️ "+source.name+" · "+(types.find(x=>x[0]===source.source_type)?.[1]||source.source_type)));
        const f=this.setupForm(row,this.t("Aplică numele","Apply name"),()=>this.setupAction("rename",{collection:"sources",id:source.id,name:name.value}));
        const name=this.setupField(f.form,this.t("Nume sursă","Source name"),"text",source.name);name.required=true;f.finish();
        if(source.source_type==="heat_pump"){
          const ref=this.node("details",undefined,"remove-confirm");ref.append(this.node("summary",this.t("Model și parametri documentați","Model and documented parameters")));
          const fields={};
          const form=this.setupForm(ref,this.t("Salvează referința","Save reference"),()=>this.setupAction("equipment_reference",{id:source.id,profile:model.value||null,settings:Object.fromEntries(Object.entries(fields).filter(([,v])=>v.value!=="").map(([k,v])=>[k,Number(v.value)]))}));
          const model=this.setupField(form.form,this.t("Model confirmat","Confirmed model"),"select",source.equipment_profile||"",[["",this.t("Generic / neconfirmat","Generic / unconfirmed")],["hyundai_r32_mono_6_be30","Hyundai HYHC-V6W/D2N8-BE30"]]);
          form.form.append(this.node("small",this.t("Selectează doar modelul exact de pe etichetă. Parametrii sunt opționali, copiați manual din controler; nu sunt comenzi. Schimbarea pornește o nouă perioadă de analiză.","Select the exact nameplate model. Optional parameters are manually copied from the controller, not commands. Changes start a new analysis epoch."),"muted"));
          for(const [k,ro,en] of [["T4HMIN","Prag inferior încălzire (°C)","Heating lower threshold (°C)"],["T4_AHS_ON","Prag exterior AHS (°C)","AHS outdoor threshold (°C)"],["T1SETH1","Curba 9 · tur la rece (°C)","Curve 9 · cold supply (°C)"],["T1SETH2","Curba 9 · tur la cald (°C)","Curve 9 · warm supply (°C)"],["T4H1","Curba 9 · exterior rece (°C)","Curve 9 · cold outdoor (°C)"],["T4H2","Curba 9 · exterior cald (°C)","Curve 9 · warm outdoor (°C)"],["dT1SH","Histerezis tur (°C)","Supply hysteresis (°C)"],["t_INTERVAL_H","Pauză compresor (min)","Compressor pause (min)"],["t_DELAY_PUMP","Postcirculație (min)","Pump overrun (min)"],["dT1_AHS_ON","Diferență tur AHS (°C)","AHS supply difference (°C)"],["t_AHS_DELAY","Întârziere AHS (min)","AHS delay (min)"]]){
            fields[k]=this.setupField(form.form,k+" · "+this.t(ro,en),"number",source.controller_reference?.[k]??"");fields[k].step="any";
          }
          for(const [k,ro,en] of [["T4HMAX","Prag superior încălzire (°C)","Heating upper threshold (°C)"],["t_T4_FRESH_H","Actualizare meteo (ore)","Weather refresh (hours)"],["dTSH","Histerezis aer (°C)","Room hysteresis (°C)"]]){
            fields[k]=this.setupField(form.form,k+" · "+this.t(ro,en),"number",source.controller_reference?.[k]??"");fields[k].step="any";
          }
          for(const [k,ro,en,opts] of [
            ["circulator_pwm1_verified","SHIMGE APM25-9-130 PWM1 și semnal duty PWM confirmate","SHIMGE APM25-9-130 PWM1 and duty signal confirmed",[["0",this.t("Neconfirmate","Unconfirmed")],["1",this.t("Confirmate","Confirmed")]]],
            ["declared_curve","Curba de încălzire declarată","Declared heating curve",Array.from({length:9},(_,i)=>[String(i+1),String(i+1)])],
            ["curve_regime","Regim curbă","Curve regime",[["0",this.t("Joasă","Low")],["1",this.t("Înaltă","High")]]],
            ["emitter_type","Terminale zona 1","Zone 1 emitters",[["0","VCV"],["1",this.t("Calorifere","Radiators")],["2","IPAT"]]],
            ["water_control","Control temperatură apă","Water temperature control",[["0",this.t("Nu","No")],["1",this.t("Da","Yes")]]],
            ["room_control","Control temperatură cameră","Room temperature control",[["0",this.t("Nu","No")],["1",this.t("Da","Yes")]]],
            ["external_thermostat","Mod termostat extern","External thermostat mode",[["0",this.t("Nu","No")],["1",this.t("Comutare mod","Mode switch")],["2","ON/OFF Z1"],["3","ON/OFF Z1+Z2"]]]]){
            fields[k]=this.setupField(form.form,k+" · "+this.t(ro,en),"select",String(source.controller_reference?.[k]??""),[["",this.t("Necunoscut","Unknown")],...opts]);
          }
          form.finish();row.append(ref);
          if(source.equipment_profile==="hyundai_r32_mono_6_be30"){
            const cap=this.node("details",undefined,"remove-confirm");cap.append(this.node("summary",this.t("Import tabel capacitate documentat","Import documented capacity grid")));
            const grid=source.capacity_reference;
            if(grid)cap.append(this.node("p",grid.model+" · "+grid.source));
            const imp=this.setupForm(cap,this.t("Importă referința JSON","Import JSON reference"),()=>this.setupAction("capacity_reference",{id:source.id,content:area.value}));
            const area=this.node("textarea");area.rows=5;area.required=true;area.setAttribute("aria-label",this.t("Tabel capacitate JSON","JSON capacity table"));imp.form.append(area,this.node("small",this.t("Import local din documentația proprie, nu descărcare automată. Tabelul nu comandă echipamentul și nu stabilește limite de siguranță.","Local import from your own documentation, not an automatic download. The grid does not control equipment or define safety limits."),"muted"));imp.finish();
            if(grid){const remove=this.setupForm(cap,this.t("Elimină referința","Remove reference"),()=>this.setupAction("capacity_reference",{id:source.id,content:null}));remove.finish();}
            row.append(cap);
          }
        }
        if(source.source_type==="gas"){
          const ref=this.node("details",undefined,"remove-confirm");ref.append(this.node("summary",this.t("Model documentat centrală","Documented boiler model")));
          const form=this.setupForm(ref,this.t("Salvează referința","Save reference"),()=>this.setupAction("equipment_reference",{id:source.id,profile:model.value||null,settings:{}}));
          const model=this.setupField(form.form,this.t("Model confirmat","Confirmed model"),"select",source.equipment_profile||"",[["",this.t("Generic / neconfirmat","Generic / unconfirmed")],["ariston_genus_one_plus_wifi_24","Ariston GENUS ONE+ WI-FI 24 · 3301018"]]);
          form.form.append(this.node("small",this.t("Confirmă codul de pe etichetă. Datele nominale G20 nu sunt date GPL.","Confirm nameplate code. G20 nominal data are not LPG data."),"muted"));form.finish();row.append(ref);
        }
        const roles=[
          ["supply_temperature","Temperatură tur","Supply temperature"],["return_temperature","Temperatură retur","Return temperature"],
          ["flow","Debit","Flow"],["electrical_power","Putere electrică","Electrical power"],
          ["electrical_energy","Energie electrică","Electrical energy"],["thermal_power","Putere termică","Thermal power"],
          ["thermal_energy","Energie termică","Thermal energy"],["compressor","Compresor","Compressor"],
          ["defrost","Degivrare","Defrost"],["burner","Arzător","Burner"],["pump","Pompă de circulație","Circulation pump"],
          ["pressure","Presiune","Pressure"],["target_supply_temperature","Țintă tur raportată","Reported supply target"],["compressor_frequency","Frecvență compresor","Compressor frequency"],["requested_compressor_frequency","Frecvență compresor cerută","Requested compressor frequency"],["pump_pwm","Semnal PWM circulator","Circulator PWM signal"],["auxiliary_heat_request","Cerere sursă auxiliară","Auxiliary heat request"]];
        const entities=d.source_entities||[], bindings=(t.telemetry||[]).filter(b=>b.group==="sources"&&b.owner_id===source.id);
        const readings=(d.source_readings||[]).filter(b=>b.owner_id===source.id);
        const sensorBox=this.node("div",undefined,"setup-item");
        sensorBox.append(this.node("h3",this.t("Senzorii echipamentului","Equipment sensors")),
          this.node("small",this.t("Selectează entitățile existente; valorile sunt cele raportate la deschiderea formularului. Poți lăsa câmpurile necompletate.","Select existing entities; values are snapshots at form load. Fields can be left blank.")));
        const fields={};
        const sf=this.setupForm(sensorBox,this.t("Salvează senzorii","Save sensors"),()=>this.setupAction("source_bindings",{id:source.id,bindings:Object.fromEntries(Object.entries(fields).map(([role,field])=>[role,field.value||null]))}));
        const isPump=source.source_type==="heat_pump";
        const tokens=source.name.toLowerCase().split(/[^a-z0-9]+/).filter(x=>x.length>=4);
        const score=e=>tokens.reduce((n,w)=>n+Number((e.name+" "+e.entity_id).toLowerCase().includes(w)),0);
        const optionsFor=role=>entities.filter(e=>e.roles.includes(role)).sort((a,b)=>score(b)-score(a)||a.name.localeCompare(b.name))
          .map(e=>[e.entity_id,(score(e)?"★ ":"")+e.name+" · "+(e.state??"—")+(e.unit?" "+e.unit:"")+" ("+e.entity_id+")"]);
        for(const [role,ro,en] of roles){
          const current=bindings.find(b=>b.role===role)?.entity_id||"";
          if(!current&&((isPump&&role==="burner")||(!isPump&&["compressor","defrost","compressor_frequency","requested_compressor_frequency","pump_pwm","auxiliary_heat_request"].includes(role))))continue;
          const options=[["",this.t("Neasociat","Not linked")],...optionsFor(role)];
          if(current&&!options.some(x=>x[0]===current))options.push([current,current+" · "+this.t("Verifică entitatea","Review entity")]);
          fields[role]=this.entityField(sf.form,this.t(ro,en),current,options);
          const reading=readings.find(x=>x.role===role);
          if(current)sf.form.append(this.node("small",reading?.status==="reported"?String(reading.value)+(reading.unit?" "+reading.unit:""):this.t("Citire indisponibilă sau invalidă","Unavailable or invalid reading"),"muted"));
        }
        sf.finish();row.append(sensorBox);
        if(["gas","other","hybrid","unintegrated"].includes(source.source_type)){
          const fuelBox=this.node("details",undefined,"remove-confirm");fuelBox.append(this.node("summary",this.t("Contor consum gaz / GPL din HA","Gas / LPG consumption meter from HA")));
          if(source.fuel?.meter_entity){fuelBox.append(this.node("p",this.t("Există deja un contor de combustibil configurat în setările avansate. Nu adăuga un al doilea pentru același consum.","A fuel meter is already configured in advanced settings. Do not add a second meter for the same consumption.")));}
          else{
            const current=source.raw_fuel_meter||{};
            const ff=this.setupForm(fuelBox,this.t("Salvează contorul","Save meter"),()=>this.setupAction("raw_fuel_meter",{id:source.id,kind:kind.value,entity_id:meter.value||null}));
            const kind=this.setupField(ff.form,this.t("Combustibil","Fuel"),"select",current.kind||"natural_gas",[["natural_gas",this.t("Gaz natural","Natural gas")],["lpg","GPL / LPG"]]);
            const options=[["",this.t("Fără contor (manual)","No meter (manual)")],...entities.filter(e=>["kWh","m3","L","kg"].includes(e.counter_unit)).map(e=>[e.entity_id,e.name+" · "+e.counter_unit+" ("+e.entity_id+")"])];
            if(current.entity_id&&!options.some(x=>x[0]===current.entity_id))options.push([current.entity_id,current.entity_id]);
            const meter=this.entityField(ff.form,this.t("Contor cumulativ","Cumulative meter"),current.entity_id||"",options);
            ff.form.append(this.node("small",this.t("Alege un contor cumulativ de consum, nu nivelul rezervorului sau puterea instantanee. Unitatea se preia din HA. Nu este necesară conversia în kWh.","Select a cumulative consumption meter, not tank level or instantaneous power. Unit is read from HA; no kWh conversion is needed.")));ff.finish();
          }
          row.append(fuelBox);
        }
        const props=this.node("details",undefined,"remove-confirm");props.append(this.node("summary",this.t("Agent termic și măsurători","Fluid and measurements")));
        const pf=this.setupForm(props,this.t("Salvează proprietățile","Save properties"),()=>this.setupAction("source_properties",{id:source.id,fluid_type:source.fluid_type||"unknown",density_kg_m3:source.density_kg_m3??null,cp_j_kgk:source.cp_j_kgk??null,tariff:num(tariff),currency:currency.value||null,power_boundary_confirmed:power.checked,energy_boundary_confirmed:energy.checked}));
        const tariff=this.setupField(pf.form,this.t("Tarif electric / kWh","Electric tariff / kWh"),"number",source.tariff??"");
        const currency=this.setupField(pf.form,this.t("Monedă (RON, EUR)","Currency (RON, EUR)"),"text",source.currency||"");
        const check=(label,value)=>{const l=this.node("label",label),c=this.node("input");c.type="checkbox";c.checked=value===true;l.prepend(c);pf.form.append(l);return c;};
        const power=check(this.t("Confirm limitele măsurătorilor de putere","Confirm compatible power boundaries"),source.power_boundary_confirmed);
        const energy=check(this.t("Confirm limitele contoarelor de energie","Confirm compatible energy boundaries"),source.energy_boundary_confirmed);
        pf.form.append(this.node("small",this.t("Agentul termic se configurează separat în Surse de căldură. Confirmă limitele numai dacă măsurătorile sunt compatibile.","Configure the heat transfer fluid separately in Heat sources. Confirm boundaries only for compatible measurements."),"muted"));pf.finish();row.append(props);
        if(["heat_pump","hybrid"].includes(source.source_type)){
          const signed=this.node("details",undefined,"remove-confirm");signed.append(this.node("summary",this.t("Măsurarea pierderilor la degivrare","Defrost heat loss measurement")));
          const powerBinding=bindings.find(b=>b.role==="thermal_power")?.entity_id;
          const df=this.setupForm(signed,this.t("Salvează confirmarea","Save confirmation"),()=>this.setupAction("defrost_signed_power",{id:source.id,confirmed:flag.checked}));
          const label=this.node("label",this.t("Confirm: puterea termică este pozitivă către instalație și negativă când se extrage căldură","Confirm: thermal power is positive toward the system and negative when heat is extracted"));
          const flag=this.node("input");flag.type="checkbox";flag.checked=Boolean(powerBinding&&source.defrost_signed_power_entity===powerBinding);flag.disabled=!powerBinding;label.prepend(flag);df.form.append(label,this.node("small",this.t("Necesită un senzor termic cu semn și contur termic verificat. Nu confirma pentru senzori care afișează numai valori pozitive.","Requires signed thermal power and a verified thermal boundary. Do not confirm for unsigned sensors."),"muted"));df.finish();row.append(signed);
        }
        const modes=this.node("details",undefined,"remove-confirm");modes.append(this.node("summary",this.t("Regim de funcționare raportat","Reported operating mode")));
        const modeFields={}, existing=source.mode_binding||{};
        const mof=this.setupForm(modes,this.t("Salvează regimurile","Save operating modes"),()=>this.setupAction("source_mode",{id:source.id,entity_id:modeSensor.value||null,states:Object.fromEntries(Object.entries(modeFields).map(([k,v])=>[k,v.value]))}));
        const modeOptions=[["",this.t("Neasociat","Not linked")],...entities.filter(e=>e.entity_id.startsWith("sensor.")).sort((a,b)=>score(b)-score(a)||a.name.localeCompare(b.name)).map(e=>[e.entity_id,e.name+" · "+(e.state??"—")])];
        if(existing.entity_id&&!modeOptions.some(x=>x[0]===existing.entity_id))modeOptions.push([existing.entity_id,existing.entity_id]);
        const modeSensor=this.entityField(mof.form,this.t("Senzor regim","Mode sensor"),existing.entity_id||"",modeOptions);
        for(const [k,ro,en] of [["heating","Încălzire","Heating"],["cooling","Răcire","Cooling"],["dhw","ACM","Domestic hot water"],["standby","Așteptare","Standby"],["defrost","Degivrare","Defrost"],["off","Oprit","Off"]]){
          modeFields[k]=this.setupField(mof.form,this.t(ro,en),"text",Object.keys(existing.mapping||{}).find(raw=>existing.mapping[raw]===k)||"");
        }
        mof.form.append(this.node("small",this.t("Introdu exact stările raportate de senzor; nu sunt comenzi.","Enter exact reported sensor states; these are not commands."),"muted"));mof.finish();row.append(modes);
        row.append(this.advancedEconomics(source,d));
        section.append(row);
      }
  }
  externalMeterPanel(entry){
    const box=this.node("section",undefined,"card");
    box.append(this.node("h2",this.t("Contoare externe de energie","External energy meters")));
    const rows=entry.hub_energy?.external_meters||{};
    if(!Object.keys(rows).length){
      box.append(this.node("p",this.t("Asociază un contor extern din configuratorul Surse de căldură.","Associate an external meter from the Heat Sources catalog.")));
      this.setupButton(box,this.t("Configurează contoarele","Configure meters"),()=>this.dispatchEvent(new CustomEvent("termic-hub-open-source-catalog",{bubbles:true,composed:true})),true);
    }
    const labels={daily:["Zi","Day"],weekly:["Săptămână","Week"],monthly:["Lună","Month"],annual:["An","Year"]},fmt=v=>Number.isFinite(v)?v.toFixed(2)+" kWh":"—";
    const periodValue=v=>!v?"—":v.unallocated_boundary_kwh>0?"≥ "+fmt(v.kwh):fmt(v.kwh);
    for(const [sid,row] of Object.entries(rows)){
      const d=this.node("details");d.append(this.node("summary",(row.source_name||entry.topology.sources.find(s=>s.id===sid)?.name||sid)+(row.archived?this.t(" · Arhivat"," · Archived"):"")));
      d.append(this.node("small",row.entity_id,"muted"),this.node("p",this.t("Contorizare începută: ","Metering started: ")+(row.started_at?new Date(row.started_at*1000).toLocaleString():this.t("Așteptăm prima citire validă","Waiting for first valid reading"))));
      if(row.archived)d.append(this.node("small",this.t("Contor înlocuit sau dezasociat; istoricul rămâne separat.","Meter replaced or detached; history is retained separately.")+(row.ended_at?" · "+new Date(row.ended_at*1000).toLocaleString():""),"muted"));
      const grid=this.node("div",undefined,"grid");
      for(const [p,label] of Object.entries(labels))grid.append(this.card(this.t(...label),periodValue(row.current[p])));
      d.append(grid);
      const select=this.node("select");select.setAttribute("aria-label",this.t("Perioadă consum","Consumption period"));
      for(const [p,label] of Object.entries(labels))select.append(new Option(this.t(...label),p));
      const history=this.node("div",undefined,"energy-chart-rows");
      const draw=()=>{
        history.replaceChildren();const all=row.history[select.value]||[],values=all.slice(-60).reverse(),max=Math.max(0,...values.map(v=>v.kwh));
        for(const v of values){const r=this.node("div",undefined,"journal-record"),track=this.node("div",undefined,"energy-chart-track"),bar=this.node("div",undefined,"energy-chart-bar");bar.style.width=(max>0?v.kwh/max*100:0)+"%";track.append(bar);r.append(this.node("strong",v.period+" · "+periodValue(v)),track,this.node("small",Object.entries(v.costs||{}).map(([c,n])=>n.toFixed(2)+" "+c).join(" · ")||this.t("Cost neconfirmat","Cost unconfirmed"),"muted"));if(v.unallocated_boundary_kwh>0)r.append(this.node("small",this.t("Consum la granița perioadei, nealocat exact: până la ","Boundary consumption, exact allocation unknown: up to ")+fmt(v.unallocated_boundary_kwh),"muted"));history.append(r);}
        if(!values.length)history.append(this.node("p",this.t("Nu există încă intervale contorizate.","No recorded intervals yet.")));
        if(all.length>values.length)history.append(this.node("small",this.t("Se afișează ultimele 60 perioade.","Showing the latest 60 periods.")));
      };select.onchange=draw;draw();
      d.append(select,history,this.node("small",this.t("Consum observat după configurare, nu index total. Golurile și resetările nu sunt completate artificial. Intervalul de la miezul nopții este inclus doar în perioadele care îl cuprind integral. ","Observed consumption after setup, not total meter index. Gaps and resets are not filled. Midnight intervals are included only in periods containing the entire interval. ")+this.t("Discontinuități: ","Discontinuities: ")+row.discontinuities,"muted"));box.append(d);
    }
    return box;
  }
  climatePanel(entry){
    const box=this.node("section",undefined,"card"),cfg=entry.topology.hub_climate,data=entry.hub_climate;
    box.append(this.node("h2",this.t("Climă și prognoză","Climate and forecast")));
    const options=entry.hub_weather_options||[],active=cfg?.provider==="meteo_romania"?cfg.entity_id:"";
    const selected=options.find(o=>o.entity_id===active),name=data?.location_name||selected?.name;
    if(name)box.append(this.node("h3",name.replace(/^Meteo România\s*[-–·:]\s*/i,"")));
    if(active)box.append(this.node("p",data?.status==="modeled"?this.t("Sursă: Meteo România (ANM) · Home Assistant","Source: Meteo Romania (ANM) · Home Assistant"):this.t("Sursa meteo selectată nu are încă date valide.","Selected weather source has no valid data yet.")));
    else box.append(this.node("p",this.t("Alege entitatea Meteo România pentru localitatea ta.","Choose the Meteo Romania entity for your locality.")));
    const fields=[["temperature_2m","Temperatură exterioară","Outdoor temperature"],["relative_humidity_2m","Umiditate exterioară","Outdoor humidity"],["dew_point_2m","Punct de rouă exterior (calculat)","Outdoor dew point (calculated)"],["shortwave_radiation","Radiație solară","Solar radiation"],["wind_speed_10m","Vânt","Wind"],["wind_direction_10m","Direcție vânt","Wind direction"],["cloud_cover","Nebulozitate","Cloud cover"],["precipitation","Precipitații","Precipitation"],["soil_temperature","Temperatură sol","Soil temperature"],["soil_moisture","Umiditate sol","Soil moisture"]];
    if(data?.status==="modeled"){
      const grid=this.node("div",undefined,"grid");
      for(const [id,ro,en] of fields)if(Number.isFinite(data.modeled[id]))grid.append(this.card(this.t(ro,en),data.modeled[id].toFixed(id==="soil_moisture"?3:1)+" "+data.units[id]));
      box.append(grid,this.node("p",this.t("Raportat în Home Assistant: ","Reported in Home Assistant: ")+new Date(data.valid_at*1000).toLocaleString(),"muted"));
      if(data.hourly_supported===false)box.append(this.node("p",this.t("Prognoza orară nu este disponibilă de la această entitate. Echilibrarea termică și analiza hidraulică continuă normal; scenariile care necesită prognoză orară rămân indisponibile.","Hourly forecasts are unavailable from this entity. Thermal balancing and hydraulic analysis continue; hourly forecast scenarios remain unavailable."),"muted"));
    }
    const settings=this.node("details");settings.open=!active;settings.append(this.node("summary",this.t("Locație și sursă meteo","Location and weather source")));
    const form=this.node("form",undefined,"setup-form"),select=this.node("select");select.setAttribute("aria-label",this.t("Entitate Meteo România","Meteo Romania entity"));
    select.append(new Option(this.t("Alege localitatea…","Choose locality…"),""),new Option(this.t("Dezactivat","Disabled"),"off"));
    for(const o of options)select.append(new Option(o.name+(o.available?"":this.t(" · indisponibil"," · unavailable")),o.entity_id));
    if(active&&!selected)select.append(new Option(active+this.t(" · indisponibil"," · unavailable"),active));
    select.value=active||"";
    if(!options.length)form.append(this.node("p",this.t("Instalează și configurează integrarea Meteo România în Home Assistant.","Install and configure Meteo Romania in Home Assistant.")));
    const save=this.node("button",this.t("Salvează sursa meteo","Save weather source"));save.type="submit";save.disabled=!select.value;
    select.onchange=()=>{save.disabled=!select.value;};
    const status=this.node("p","","muted");form.append(select,save,status);
    form.onsubmit=async e=>{e.preventDefault();if(!select.value)return;save.disabled=true;try{const payload=select.value==="off"?{enabled:false}:{enabled:true,entity_id:select.value};await this._hass.callWS({type:"hyundai_controller_thermelyvo/configuration_action",entry_id:entry.entry_id,revision:entry.revision,action:"hub_climate",payload});await this.refresh();}catch(e){status.textContent=e.message||"—";}finally{save.disabled=!select.value;}};
    settings.append(form);box.append(settings);
    if(this.viewMode==="expert"&&data?.status==="modeled")box.append(this.node("p",this.t("Datele meteo externe sunt context pentru învățare; pentru condens se folosesc măsurători interioare reale. Adâncimea solului nu este presupusă.","External weather is learning context; condensation requires real indoor measurements. Soil depth is not assumed."),"muted"));
    return box;
  }

  renderSetup(main) {
    const d=this.setup,t=d.topology;
    const box=this.node("section",undefined,"setup");
    main.append(box);
    if(this.hubEquipmentSource){
      if(this.setupError)box.append(this.node("p",this.setupError,"status-warm"));
      if(this.setupMessage)box.append(this.node("p",this.setupMessage,"status-within"));
      this.renderEquipmentDetails(box,t,d);return;
    }
    const head=this.node("div",undefined,"setup-head");
    head.append(this.node("h2",this.t("Configurează casa","Set up your home")));
    this.setupButton(head,this.t("Înapoi la dashboard","Back to dashboard"),()=>{this.setup=null;this.setupMessage='';this.setupError='';this.refresh();},true);
    box.append(head,this.node("p",this.t("Fiecare modificare confirmată se salvează automat. Nu trimitem comenzi instalației.","Every confirmed change is saved automatically. No equipment commands are sent."),"muted"));
    const steps=[
      ["🏠",this.t("Casa","Home"),t.floors.length>0],
      ["🛏️",this.t("Camere","Rooms"),t.rooms.length>0],
      ["🌡️",this.t("Senzori","Sensors"),t.rooms.length>0&&t.rooms.every(r=>t.bindings.some(b=>b.room_id===r.id))],
      ["🔧",this.t("Circuite","Loops"),t.manifolds.length>0&&t.circuits.length>0&&t.circuits.every(c=>c.room_id)],
      ["♨️",this.t("Încălzire","Heating"),t.sources.length>0],
      ["✓",this.t("Verificare","Review"),false],
    ];
    const nav=this.node("nav",undefined,"setup-nav");
    steps.forEach(([icon,label,done],i)=>{
      const b=this.setupButton(nav,label,()=>{this.setupStep=i;this.setupError='';this.render();},true);
      b.replaceChildren(this.icon(["home","rooms","sensor","loops","heat","check"][i]),this.node("span",label),this.node("small",done?this.t("Configurat","Configured"):this.t("De verificat","Review")));
      b.setAttribute("aria-current",i===this.setupStep?"step":"false");b.dataset.complete=String(done);b.setAttribute("aria-label",(i+1)+". "+label+" · "+(done?this.t("Configurat","Configured"):this.t("De verificat","Review")));
    });
    box.append(nav);
    const status=this.node("p",this.setupMessage,"status-within");
    status.setAttribute("role","status");box.append(status);
    const error=this.node("p",this.setupError,"setup-error status-warm");error.setAttribute("role","alert");box.append(error);
    const section=this.node("section",undefined,"card");
    const blank=this.t("Alege…","Choose…");
    const choices=(items)=>items.map(x=>[x.id,x.name]);
    const num=(field)=>field.value===""?null:Number(field.value);
    const floorOptions=choices(t.floors),roomOptions=choices(t.rooms);
    const sensorOptions=(room, outdoor=false)=>{
      const area=t.rooms.find(r=>r.id===room)?.ha_area_id;
      const used=new Set([...t.bindings.filter(b=>outdoor||b.room_id===room).map(b=>b.entity_id),...(t.telemetry||[]).map(b=>b.entity_id),t.outdoor_entity_id]);
      return d.entities.filter(e=>!used.has(e.entity_id)&&(outdoor?/^(sensor|weather)\./.test(e.entity_id):/^(sensor|climate)\./.test(e.entity_id)))
        .sort((a,b)=>Number(!!area&&b.area_id===area)-Number(!!area&&a.area_id===area)||a.name.localeCompare(b.name))
        .map(e=>{const shared=t.bindings.filter(b=>b.entity_id===e.entity_id&&b.room_id!==room).map(b=>t.rooms.find(r=>r.id===b.room_id)?.name).filter(Boolean);
          return [e.entity_id,(area&&e.area_id===area?"★ ":"")+e.name+" · "+(e.temperature_c==null?"—":e.temperature_c.toFixed(1)+" °C")+(shared.length?" · "+this.t("Comun cu ","Shared with ")+shared.join(", "):"")+" ("+e.entity_id+")"];});
    };
    const stepHeading=this.node("div",undefined,"hero-heading");stepHeading.append(this.icon(["home","rooms","sensor","loops","heat","check"][this.setupStep]),this.node("h2",steps[this.setupStep][1]));section.append(stepHeading);
    if(this.setupStep===0) {
      {
      const night=this.node("details",undefined,"setup-item");night.append(this.node("summary",this.t("Interval nocturn de echilibrare","Night balancing interval")));
      const cfg=d.night_review_hours||{start:18,end:8};
      const opts=Array.from({length:24},(_,h)=>[String(h),String(h).padStart(2,"0")+":00"]);
      const f=this.setupForm(night,this.t("Salvează intervalul nocturn","Save night interval"),()=>this.setupAction("night_review_hours",{start:Number(from.value),end:Number(to.value)}));
      const from=this.setupField(f.form,this.t("Început (ora locală HA)","Start (HA local time)"),"select",String(cfg.start),opts);
      const to=this.setupField(f.form,this.t("Sfârșit (ora locală HA)","End (HA local time)"),"select",String(cfg.end),opts);
      f.form.append(this.node("small",this.t("Se aplică datelor existente din ciclul curent. Nu resetează colectarea (monitorizarea continuă fără expirare) și nu schimbă debitele.","Applies to available data in the current cycle. Does not reset collection (monitoring continues without expiry) or change flows."),"muted"));
      f.finish();section.append(night);
      }
      section.append(this.buildingDetailsForm(t),this.advancedContextForm(t));
      section.append(this.node("p",this.t("Selectează explicit camerele pe care vrei să le monitorizezi. Zonele HA neimportate nu participă la termoreglare. Camerele existente și circuitele lor rămân neschimbate.","Explicitly select the rooms to monitor. Unimported HA areas do not participate in thermal regulation. Existing rooms and their circuits are unchanged.")));
      const areas=Object.entries(d.native_areas),nativeFloors=Object.entries(d.native_floors);
      if(areas.length){
        const f=this.setupForm(section,this.t("Importă camerele selectate","Import selected rooms"),()=>{
          const value=dest.value, selected=checks.filter(x=>x.checked&&!x.disabled).map(x=>x.value);
          if(!selected.length){this.setupError=this.t("Selectează cel puțin o cameră neimportată.","Select at least one room not yet imported.");this.reportActionError(this.setupError,["Import camere","Import rooms"]);this.render();return;}
          const payload={area_ids:selected};
          if(value.startsWith("local:"))Object.assign(payload,{single_floor:true,fallback_floor:value.slice(6)});
          else if(value.startsWith("native:"))Object.assign(payload,{single_floor:true,single_native_floor:value.slice(7)});
          else if(value==="new")Object.assign(payload,{single_floor:true,fallback_name:newName.value});
          this.setupAction("import",payload);
        });
        const destinations=[...t.floors.map(x=>["local:"+x.id,x.name]),...nativeFloors.filter(([id])=>!t.floors.some(f=>f.ha_floor_id===id)).map(([id,name])=>["native:"+id,name]),["new",this.t("Un etaj nou","One new floor")],["native",this.t("Păstrează etajele din HA (omite camerele fără etaj)","Keep HA floors (skip rooms without a floor)")]];
        const dest=this.setupField(f.form,this.t("Pe ce etaj vrei să fie camerele?","Where should the rooms be placed?"),"select",destinations[0][0],destinations);
        const newName=this.setupField(f.form,this.t("Nume etaj nou pentru import","New import floor name"),"text",this.t("Parter","Ground floor"));newName.parentElement.hidden=dest.value!=="new";dest.addEventListener("change",()=>{newName.parentElement.hidden=dest.value!=="new";});
        const list=this.node("details",undefined,"import-list");list.open=true;list.append(this.node("summary",areas.length+" "+this.t("camere disponibile · selectează ce păstrezi","available rooms · choose what to keep")));
        const imported=new Set(t.rooms.map(r=>r.ha_area_id).filter(Boolean));
        const checks=areas.map(([id,a])=>{const present=imported.has(id),label=this.node("label",a.name+(d.native_floors[a.floor_id]?" · "+d.native_floors[a.floor_id]:"")+(present?this.t(" · deja importată"," · already imported"):""));const cb=this.node("input");cb.type="checkbox";cb.value=id;cb.checked=present;cb.disabled=present;label.prepend(cb);list.append(label);return cb;});
        f.form.append(list);f.finish();
      }
      if(t.floors.length>1){
        const merge=this.node("div",undefined,"setup-item");
        merge.append(this.node("h3",this.t("Elimină un etaj prin comasare","Remove a floor by merging")),
          this.node("p",this.t("Alege etajul de păstrat și etajul de eliminat. Camerele și distribuitoarele vor fi mutate; Home Assistant nu este modificat.","Choose the floor to keep and the floor to remove. Rooms and distributors move; Home Assistant is not changed.")));
        const mf=this.setupForm(merge,this.t("Confirmă comasarea","Confirm merge"),()=>this.setupAction("merge_floor",{id:remove.value,target_id:keep.value,confirmed:true}));
        const keep=this.setupField(mf.form,this.t("Etaj de păstrat","Floor to keep"),"select","",[["",blank],...floorOptions]);keep.required=true;
        const remove=this.setupField(mf.form,this.t("Etaj de eliminat","Floor to remove"),"select","",[["",blank]]);remove.required=true;
        keep.addEventListener("change",()=>{remove.replaceChildren();for(const [id,label] of [["",blank],...floorOptions.filter(x=>x[0]!==keep.value)]){const o=this.node("option",label);o.value=id;remove.append(o);}remove.value="";});
        mf.finish();section.append(merge);
      }
      for(const floor of t.floors){
        const row=this.node("details",undefined,"setup-item");row.append(this.node("summary",floor.name+" · "+t.rooms.filter(r=>r.floor_id===floor.id).length+" "+this.t("camere","rooms")));
        const f=this.setupForm(row,this.t("Aplică numele","Apply name"),()=>this.setupAction("rename",{collection:"floors",id:floor.id,name:name.value}));
        const name=this.setupField(f.form,this.t("Nume etaj","Floor name"),"text",floor.name);name.required=true;f.finish();
        row.append(this.node("small",t.rooms.filter(r=>r.floor_id===floor.id).length+" "+this.t("camere","rooms"),"muted"));
        if(t.floors.length>1){
          const merge=this.node("details",undefined,"remove-confirm");merge.append(this.node("summary",this.t("Combină cu alt etaj","Merge into another floor")));
          const mf=this.setupForm(merge,this.t("Mută camerele și elimină acest etaj","Move rooms and remove this floor"),()=>this.setupAction("merge_floor",{id:floor.id,target_id:to.value,confirmed:true}));
          const opts=floorOptions.filter(x=>x[0]!==floor.id);
          const to=this.setupField(mf.form,this.t("Etajul pe care îl păstrezi","Floor to keep"),"select",opts[0][0],opts);
          mf.form.append(this.node("small",this.t("Camerele și distribuitoarele sunt mutate; legăturile și istoricul arhivat rămân.","Rooms and distributors are moved; links and archived history are retained.")));mf.finish();row.append(merge);
        }
        this.setupRemove(row,"floors",floor.id,floor.name);section.append(row);
      }
      const f=this.setupForm(section,this.t("Adaugă etaj","Add floor"),()=>this.setupAction("add_floor",{name:name.value}));
      const name=this.setupField(f.form,this.t("Nume etaj nou","New floor name"),"text");name.required=true;f.finish();
    }
    if(this.setupStep===1){
      section.append(this.node("p",this.t("Adaugă camere și stabilește temperaturile dorite. Suprafața este opțională.","Add rooms and set desired temperatures. Floor area is optional.")));
      for(const room of t.rooms){
        const row=this.node("details",undefined,"setup-item");
        const temp=d.room_temperatures[room.id]?.heating?.temperature_c;
        row.append(this.node("summary","🛏️ "+room.name+" · "+(temp==null?"—":temp.toFixed(1)+" °C")));
        const f=this.setupForm(row,this.t("Aplică modificările","Apply changes"),()=>this.setupAction("edit_room",{id:room.id,name:name.value,area_m2:num(area),heating_target_c:num(heat),cooling_target_c:num(cool)}));
        const name=this.setupField(f.form,this.t("Nume","Name"),"text",room.name);name.required=true;
        const area=this.setupField(f.form,this.t("Suprafață (m²)","Area (m²)"),"number",room.area_m2);
        const heat=this.setupField(f.form,this.t("Temperatură dorită iarna (°C)","Desired winter temperature (°C)"),"number",room.heating_target_c);
        const cool=this.setupField(f.form,this.t("Temperatură dorită vara (°C)","Desired summer temperature (°C)"),"number",room.cooling_target_c);
        f.finish();
        row.append(this.emitterConfiguration(room,t,d),this.roomPhysicsForm(room,d.room_physics_preview?.[room.id]),this.advancedContextForm(t,room),this.advancedTelemetry('rooms',room,t,d));
        const cf=this.setupForm(row,this.t("Salvează toleranța","Save tolerance"),()=>{
          try{this.setupAction("comfort_bounds",{room_ids:[room.id],lower_c:this.comfortNumber(lo.value,-3,0),upper_c:this.comfortNumber(hi.value,0,3)});}
          catch(e){this.setupError=String(e.message);this.reportActionError(e,["Toleranță confort","Comfort tolerance"]);this.render();}
        });
        const [low,high]=this.roomComfortBounds(room),[lo,hi]=this.comfortFields(cf.form,low,high);
        cf.form.append(this.node("small",this.t("Limite de confort, nu ținte noi. Echilibrarea hidraulică și protecția la condens rămân independente.","Comfort limits, not new targets. Hydraulic balancing and condensation protection remain independent."),"muted"));cf.finish();
        const mfCond=this.setupForm(row,this.t("Salvează marja anti-condens","Save condensation margin"),()=>this.setupAction("condensation_margin",{id:room.id,value:Number(cm.value)}));
        const cm=this.setupField(mfCond.form,this.t("Marjă avertizare condens (°C)","Condensation warning margin (°C)"),"number",room.condensation_margin_c??2);cm.min=2;cm.max=5;cm.step=.1;cm.required=true;mfCond.form.append(this.node("small",this.t("Prag informativ, nu protecție fizică. Respectă cerințele producătorului.","Advisory threshold, not physical protection. Follow manufacturer requirements."),"muted"));mfCond.finish();
        if(t.floors.length>1){const mf=this.setupForm(row,this.t("Mută camera","Move room"),()=>this.setupAction("move_room",{id:room.id,floor_id:floor.value}));const floor=this.setupField(mf.form,this.t("Etaj","Floor"),"select",room.floor_id,floorOptions);mf.finish();}
        this.setupRemove(row,"rooms",room.id,room.name);section.append(row);
      }
      if(t.floors.length){
        const f=this.setupForm(section,this.t("Adaugă cameră","Add room"),()=>this.setupAction("add_room",{name:name.value,floor_id:floor.value}));
        const name=this.setupField(f.form,this.t("Nume cameră nouă","New room name"),"text");name.required=true;
        const floor=this.setupField(f.form,this.t("Etaj","Floor"),"select",t.floors[0].id,floorOptions);f.finish();
      }else section.append(this.node("p",this.t("Adaugă mai întâi un etaj în pasul Casa.","Add a floor in the Home step first.")));
    }
    if(this.setupStep===2){
      section.append(this.node("p",this.t("Alege senzorul care măsoară temperatura reală. ★ indică un senzor din aceeași încăpere Home Assistant.","Choose the sensor measuring the actual temperature. ★ indicates a sensor in the same Home Assistant area.")));
      for(const room of t.rooms){
        const row=this.node("details",undefined,"setup-item sensor-item");
        const current=d.room_temperatures[room.id]?.heating?.temperature_c;
        const bindings=t.bindings.filter(b=>b.room_id===room.id);row.dataset.linked=String(bindings.length>0);row.append(this.node("summary",room.name+" · "+(current==null?"—":current.toFixed(1)+" °C")+" · "+bindings.length+" "+this.t("senzori","sensors")));
        if(!bindings.length)row.append(this.node("p",this.t("Niciun senzor asociat","No sensor linked"),"muted"));
        for(const binding of bindings){
          const reading=d.room_temperatures[room.id]?.readings?.find(x=>x.entity_id===binding.entity_id);
          row.append(this.node("p",binding.name+" · "+(reading?.temperature_c==null?this.t("Citire indisponibilă","Reading unavailable"):reading.temperature_c.toFixed(1)+" °C")));
          const cal=this.setupForm(row,this.t("Salvează calibrarea","Save calibration"),()=>this.setupAction("sensor_offset",{id:binding.id,value:Number(offset.value)}));
          const offset=this.setupField(cal.form,this.t("Corecție locală (°C)","Local correction (°C)"),"number",binding.offset_c??0);offset.min=-5;offset.max=5;offset.step=.1;offset.required=true;
          cal.form.append(this.node("small",this.t("Citire brută: ","Raw reading: ")+(reading?.raw_temperature_c==null?"—":reading.raw_temperature_c.toFixed(2)+" °C")+" · "+this.t("Nu schimbă senzorul HA; analiza reîncepe după modificare.","Does not change the HA sensor; analysis restarts after change."),"muted"));cal.finish();
          const shared=t.bindings.filter(b=>b.entity_id===binding.entity_id&&b.room_id!==room.id).map(b=>t.rooms.find(r=>r.id===b.room_id)?.name).filter(Boolean);
          if(shared.length)row.append(this.node("p",this.t("Senzor comun cu: ","Shared sensor with: ")+shared.join(", "), "status-warm"));
          const replace=this.setupForm(row,this.t("Înlocuiește senzorul","Replace sensor"),()=>this.setupAction("replace_sensor",{id:binding.id,entity_id:replacement.value}));
          const replacement=this.entityField(replace.form,this.t("Senzor nou","New sensor"),"",[["",blank],...sensorOptions(room.id)]);
          replacement.required=true;replace.form.append(this.node("small",this.t("Păstrează camera, circuitele și istoricul; corecția vechiului senzor nu se transferă.","Keeps the room, loops and history; the old sensor offset is not transferred."),"muted"));replace.finish();
          this.setupRemove(row,"bindings",binding.id,binding.name);
        }
        const f=this.setupForm(row,this.t("Asociază senzor","Link sensor"),()=>this.setupAction("bind",{room_id:room.id,entity_id:sel.value}));
        const sel=this.entityField(f.form,this.t("Senzor temperatură","Temperature sensor"),"",[["",blank],...sensorOptions(room.id)]);sel.required=true;f.finish();section.append(row);
      }
      const f=this.setupForm(section,this.t("Aplică senzorul exterior","Apply outdoor sensor"),()=>this.setupAction("outdoor",{entity_id:out.value||null}));
      const existing=d.entities.find(e=>e.entity_id===t.outdoor_entity_id);
      const out=this.entityField(f.form,this.t("Temperatură exterioară (opțional)","Outdoor temperature (optional)"),t.outdoor_entity_id||"",[["",this.t("Niciunul","None")],...(t.outdoor_entity_id?[[t.outdoor_entity_id,existing?.name||t.outdoor_entity_id]]:[]),...sensorOptions(null,true)]);f.finish();
    }
    if(this.setupStep===3){
      section.append(this.node("p",this.t("Distribuitorul este piesa din care pleacă țevile către camere. Alege camera pentru fiecare circuit; nu ghicim traseele.","The distributor is where the floor pipes branch to rooms. Choose the room for each loop; pipe routes are never guessed.")));
      for(const m of t.manifolds){
        const row=this.node("div",undefined,"setup-item");
        row.append(this.node("h3",m.name));
        const rename=this.setupForm(row,this.t("Aplică numele","Apply name"),()=>this.setupAction("rename",{collection:"manifolds",id:m.id,name:mn.value}));
        const mn=this.setupField(rename.form,this.t("Nume distribuitor","Distributor name"),"text",m.name);mn.required=true;rename.finish();
        const circuits=t.circuits.filter(c=>c.manifold_id===m.id).sort((a,b)=>a.position-b.position);
        const diagram=this.node("div",undefined,"loops setup-diagram");
        for(const c of circuits){
          const loop=this.node("div",undefined,"loop");loop.append(this.node("strong",String(c.position)),this.node("div",undefined,"meter"),this.node("div",undefined,"supply"),this.node("div",undefined,"pipe"),this.node("div",undefined,"return"),this.node("small",t.rooms.find(r=>r.id===c.room_id)?.name||this.t("Neasociat","Unassigned")));diagram.append(loop);
        }
        row.append(diagram,this.advancedTelemetry('manifolds',m,t,d));
        for(const c of circuits){
          const f=this.setupForm(row,this.t("Aplică asocierea","Apply mapping"),()=>this.setupAction("map_circuit",{id:c.id,room_id:sel.value||null}));
          f.form.classList.add("inline-form");const sel=this.setupField(f.form,this.t("Circuit ","Loop ")+c.position,"select",c.room_id||"",[["",this.t("Neasociat","Unassigned")],...roomOptions]);f.finish();
          const details=this.node("details",undefined,"remove-confirm");
          details.append(this.node("summary",this.t("Date circuit","Loop details")));
          const cf=this.setupForm(details,this.t("Salvează datele circuitului","Save loop details"),()=>this.setupAction("advanced_circuit",{id:c.id,name:cn.value,position:Number(cp.value),length_m:cl.value===""?null:Number(cl.value)}));
          const cn=this.setupField(cf.form,this.t("Nume","Name"),"text",c.name);cn.required=true;
          const cp=this.setupField(cf.form,this.t("Poziție","Position"),"number",c.position);cp.required=true;cp.min=1;cp.step=1;
          const cl=this.setupField(cf.form,this.t("Lungime (m)","Length (m)"),"number",c.length_m??"");cl.min=0.01;
          if(Number.isFinite(c.hub_legacy_flow_lmin))details.append(this.node("p",this.t("Debit declarat AHS (nu măsurare actuală): ","Declared AHS flow (not current measurement): ")+c.hub_legacy_flow_lmin+" L/min","muted"));
          cf.finish();row.append(details);
          this.setupRemove(row,"circuits",c.id,this.t("Circuit ","Loop ")+c.position);
        }
        row.append(this.node("small",this.t("Schimbarea camerei păstrează istoricul vechi separat.","Changing a room keeps the old history separate."),"muted"));
        const f=this.setupForm(row,this.t("Adaugă circuit","Add loop"),()=>this.setupAction("add_circuit",{manifold_id:m.id,position:Number(pos.value)}));
        const pos=this.setupField(f.form,this.t("Poziție circuit nou","New loop position"),"number",Math.max(0,...circuits.map(c=>c.position))+1);pos.required=true;pos.min=1;pos.step=1;f.finish();
        this.setupRemove(row,"manifolds",m.id,m.name);section.append(row);
      }
      if(t.floors.length){
        const f=this.setupForm(section,this.t("Creează distribuitorul și circuitele","Create distributor and loops"),()=>this.setupAction("add_manifold",{name:name.value,floor_id:floor.value,count:Number(count.value),zone_id:zone?.value||null,zone_name:this.t("Încălzire principală","Main heating")}));
        const name=this.setupField(f.form,this.t("Nume distribuitor nou","New distributor name"),"text");name.required=true;
        const floor=this.setupField(f.form,this.t("Etaj","Floor"),"select",t.floors[0].id,floorOptions);
        const count=this.setupField(f.form,this.t("Câte circuite are?","How many loops?"),"number",1);count.min=1;count.max=100;count.step=1;count.required=true;
        let zone=null;
        if(t.zones.length)zone=this.setupField(f.form,this.t("Sistem de încălzire","Heating system"),"select",t.zones[0].id,choices(t.zones));
        else f.form.append(this.node("small",this.t("Se creează automat un sistem de încălzire principal.","A main heating system will be created automatically.")));
        f.finish();
      }else section.append(this.node("p",this.t("Adaugă mai întâi un etaj.","Add a floor first.")));
    }
    if(this.setupStep===4)this.renderSourceSelection(section,t);
    if(this.setupStep===5){
      section.append(this.node("p",this.t("Poți încheia configurarea chiar dacă nu ai toți senzorii sau circuitele. Analizele care au nevoie de date lipsă rămân indisponibile.","You can finish without every sensor or loop. Analyses that require missing data remain unavailable.")));
      for(const [icon,label,done] of steps.slice(0,5))section.append(this.node("p",icon+" "+label+" — "+(done?this.t("Configurat","Configured"):this.t("De verificat","Review needed"))));
      this.setupButton(section,this.t("Finalizează","Finish"),()=>{this.setup=null;this.setupError='';this.setupMessage='';this.refresh();});
    }
    box.append(section);
    const foot=this.node("div",undefined,"setup-head");
    if(this.setupStep>0)this.setupButton(foot,this.t("← Anterior","← Previous"),()=>{this.setupStep--;this.render();},true);
    if(this.setupStep<5)this.setupButton(foot,this.t("Continuă →","Continue →"),()=>{this.setupStep++;this.render();});
    box.append(foot);
    const advanced=this.node("p",this.t("Toate formularele native sunt disponibile și în Configure → Termic Hub → ThermelYVO · configurare avansată.","All native forms are also available in Configure → Termic Hub → ThermelYVO · advanced configuration."),"muted");box.append(advanced);
  }

  helpCenter() {
    const box=this.node("section",undefined,"card");
    box.append(this.node("h2",this.t("Ajutor și tutoriale","Help and tutorials")));
    const search=this.node("input");search.type="search";search.placeholder=this.t("Caută în ghid…","Search the guide…");search.setAttribute("aria-label",this.t("Caută în ghid","Search the guide"));search.className="help-search";box.append(search);
    const topics=[
      ["Primii pași","Getting started","Configurează etaje, camere, senzori de temperatură, zone, distribuitoare și circuite. Asociază sursele dacă ai senzori disponibili. Definește țintele de analiză, nu setpointurile termostatelor. Nu este necesar un contor inteligent.","Configure floors, rooms, temperature sensors, zones, distributors and loops. Link sources if sensors are available. Define analysis targets, not thermostat setpoints. Smart meters are optional."],
      ["Echilibrare hidraulică","Hydraulic balancing","Notează toate debitele reale într-o observație inițială. Respectă limitele de debit și presiune ale producătorului; nu opri protecțiile. Un debit egal nu garantează un necesar egal. Când modifici fizic un debitmetru, recitește toate circuitele și înregistrează reglajul.","Record all actual flows in an initial observation. Follow manufacturer flow and pressure limits; never disable safeguards. Equal flow does not imply equal demand. After physically adjusting a flow meter, remeasure every loop and log the change."],
      ["Recomandări și stabilizare","Advice and settling","Algoritmul solicită minimum 48 h de observație și 90% citiri comune pe fiecare interval de 6 ore; direcția trebuie susținută în minimum 3 din 4 intervale pe zi, fără abatere inversă semnificativă. Nu regla repetat în perioada de stabilizare. Compară abaterile relative și condițiile meteo. Valorile de probă sunt orientative, nu comenzi sau garanții.","The algorithm requires at least 48 h of observation and 90% common readings per six-hour block; direction must be supported by at least 3 of 4 blocks per day, with no significant reversal. Avoid repeated adjustments during settling. Compare relative errors and weather. Trial values are advisory, not commands or guarantees."],
      ["Curba de compensare meteo","Weather compensation curve","Dacă toate camerele sunt aproximativ echilibrate, dar prea reci sau prea calde, verifică nivelul curbei în condiții comparabile. O singură cameră rece nu justifică ridicarea curbei pentru toată casa. Nu interpreta o abatere de 1°C ca o modificare obligatorie de 1°C pe tur.","If rooms are relatively balanced but all too cold or warm, review curve level under comparable conditions. One cold room does not justify raising the whole-house curve. A 1°C error does not imply a mandatory 1°C supply adjustment."],
      ["Senzori, calibrare și toleranță","Sensors, calibration and tolerance","Folosește temperatura reală, nu ținta termostatului. Corecția locală se adaugă după conversia în °C, fără modificarea entității HA. Verifică senzorul cu o referință adecvată. Limitele individuale sunt abateri acceptabile în analiza confortului; ținta rămâne obiectivul. Modificările de configurație reiau colectarea eligibilă.","Use actual temperature, not the thermostat target. Local correction is added after °C conversion without modifying HA entities. Verify with a suitable reference. Individual limits are acceptable deviations in comfort analysis; the target remains the objective. Configuration changes restart eligible collection."],
      ["Istoric și acoperirea datelor","History and coverage","Datele lipsă nu sunt zero. Istoricul detaliat păstrează 8 zile, iar mediile zilnice eligibile până la 365 zile UTC încheiate. Nu se inventează date anterioare instalării. Citirile brute din Recorder pot fi consultate separat. Mediile pe termen lung pot proveni din configurații diferite și nu sunt folosite la reglaje.","Missing data is not zero. Detailed history retains eight days and eligible daily means up to 365 completed UTC days. No invented pre-installation readings. Existing raw Recorder readings can be viewed separately. Long-term means can span configurations and are not used for adjustments."],
      ["Consum electric, gaz și GPL","Electricity, gas and LPG","În Energie poți salva facturi sau cantități oricând. Alege kWh, m³, litri sau kg conform combustibilului, și lei/euro. Alimentarea rezervorului nu înseamnă consum. Contoarele HA trebuie să reprezinte indexul cumulativ, nu puterea sau nivelul rezervorului. Datele manuale și automate nu se însumează.","In Energy you can record bills or quantities whenever you choose. Select kWh, m³, liters or kg as applicable, and RON/EUR. A refill is not consumption. HA counters must represent cumulative consumption, not power or tank level. Manual and automatic records are not summed."],
      ["COP, putere și energie","COP, power and energy","Puterea se exprimă în W/kW, energia în kWh. Raportul Q/E agregat este energia termică asociată împărțită la energia electrică asociată. Acoperirea redusă sau excluderea ACM, standby și degivrare înseamnă că raportul nu este COP integral. Nu media rapoarte instantanee pentru consumul lunar.","Power is W/kW; energy is kWh. Aggregated Q/E is matched thermal energy divided by matched electricity. Low coverage or excluding DHW, standby and defrost means the ratio is not full-period COP. Do not average instantaneous ratios for monthly performance."],
      ["Sistem hibrid","Hybrid system","Asociază fiecare sursă cu zonele și contoarele sale. Calculatorul compară ipoteze de tarif, COP, putere calorifică și randament pe aceeași bază. Nu stabilește automat temperatura de comutare. Reglajele cantitative hibride cer dovezi de funcționare alternativă și izolare; nu se aplică funcționării simultane.","Link each source to its zones and meters. The calculator compares tariff, COP, calorific value and efficiency assumptions on consistent bases. It does not choose a switching temperature automatically. Quantitative hybrid trials require alternate-operation isolation evidence; simultaneous operation is unsupported."],
      ["Degivrări și recuperare","Defrost and recovery","Pentru căldura extrasă confirmă un senzor de putere termică negativă în degivrare. Urmărim revenirea temperaturii turului la referința anterioară în limita provizorie de 60 min și 0,3°C. Consumul observat la recuperare nu demonstrează energie suplimentară sau revenirea temperaturii casei.","For extracted heat, confirm a sensor reporting negative thermal power during defrost. Supply recovery is observed against the previous reference within provisional 60 min and 0.3°C limits. Observed recovery electricity does not prove excess energy or recovered room temperature."],
      ["Răcire și condens","Cooling and condensation","Punctul de rouă depinde de temperatură și umiditate. Temperatura turului nu este temperatura pardoselii. Lipsa avertizării nu certifică siguranța; păstrează protecțiile fizice anti-condens. Optimizarea automată a curbei de răcire nu este disponibilă.","Dew point depends on temperature and humidity. Supply temperature is not floor surface temperature. No warning does not certify safety; retain physical condensation protection. Automatic cooling-curve optimization is unavailable."],
      ["Backup, export și actualizări","Backup, export and updates","Fă backup din Settings → System → Backups înainte de actualizare. Nu șterge integrarea sau configurația. Exporturile CSV/JSON sunt pentru analiză, nu restaurare directă. La revenirea la versiuni mai vechi poate fi necesară restaurarea unui backup compatibil.","Back up via Settings → System → Backups before updating. Do not delete the integration or reset configuration. CSV/JSON exports are for analysis, not direct restoration. Downgrading may require restoring a compatible backup."]
    ];
    const list=this.node("div");box.append(list);
    const normalize=s=>s.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g,"");
    const render=()=>{
      list.replaceChildren();const q=normalize(search.value.trim());
      for(const [ro,en,bodyRo,bodyEn] of topics){
        if(q&&!normalize([ro,en,bodyRo,bodyEn].join(" ")).includes(q))continue;
        const d=this.node("details",undefined,"help-topic");d.append(this.node("summary",this.t(ro,en)),this.node("p",this.t(bodyRo,bodyEn)));list.append(d);
      }
      if(!list.children.length)list.append(this.node("p",this.t("Niciun rezultat.","No results."),"muted"));
    };
    search.addEventListener("input",render);render();
    const links=this.node("div",undefined,"help-links");
    for(const [ro,en,href] of [["Documentație","Documentation","https://github.com/mirel2505/irpat-efficiency"],["Raportează o problemă","Report an issue","https://github.com/mirel2505/irpat-efficiency/issues"]]){
      const a=this.node("a",this.t(ro,en));a.href=href;a.target="_blank";a.rel="noopener noreferrer";links.append(a);
    }
    box.append(links);return box;
  }

  startDemo() {
    if(this.demo||this.busy||this.setupBusy||this.journalSaving||this.setup||!this.confirmDiscard())return;
    this.demo={page:"home",rooms:[
      {name:this.t("Living","Living room"),area:30,temp:21.8,target:22,flow:1.2},
      {name:this.t("Dormitor","Bedroom"),area:18,temp:20.8,target:22,flow:.9},
      {name:this.t("Bucătărie","Kitchen"),area:16,temp:22.1,target:22,flow:1.1},
      {name:this.t("Baie","Bathroom"),area:8,temp:23.1,target:23,flow:.8}
    ],observations:0};
    this.render();
  }

  renderDemo(main) {
    // Separate local state and renderer: never call the real forms or WS APIs.
    const demo=this.demo;
    const banner=this.node("section",undefined,"card demo-banner");
    banner.setAttribute("role","status");
    banner.append(this.node("h2",this.t("MOD DEMONSTRATIV","DEMO MODE")),
      this.node("p",this.t("Toate datele sunt fictive. Modificările sunt temporare și nu afectează Home Assistant, istoricul sau echipamentele reale.","All data are fictional. Changes are temporary and do not affect Home Assistant, history or real equipment.")));
    const exit=this.node("button",this.t("Ieși din demo","Exit demo"));exit.type="button";
    exit.addEventListener("click",()=>{this.demo=null;this.render();this.refresh(true);});
    banner.append(exit);main.append(banner);
    const nav=this.node("nav",undefined,"dashboard-nav demo-nav");
    nav.setAttribute("aria-label",this.t("Secțiuni demo","Demo sections"));
    for(const [key,icon,ro,en] of [["home","home","Acasă","Home"],["flows","loops","Circuite","Circuits"],["energy","energy","Energie","Energy"],["analysis","analysis","Analiză","Analysis"]]){
      const b=this.node("button");b.type="button";b.dataset.demoPage=key;b.append(this.icon(icon),this.node("span",this.t(ro,en)));
      if(demo.page===key)b.setAttribute("aria-current","page");
      b.addEventListener("click",()=>{demo.page=key;this.render();this.shadowRoot.querySelector('button[data-demo-page="'+key+'"]')?.focus();});nav.append(b);
    }
    main.append(nav);
    const box=this.node("section",undefined,"card");
    main.append(box);
    const title=(ro,en)=>box.append(this.node("h2",this.t(ro,en)));
    const metrics=(rows)=>{const grid=this.node("div",undefined,"grid");for(const [label,value] of rows)grid.append(this.card(label,value));box.append(grid);};
    if(demo.page==="home"){
      title("Confort demonstrativ","Demo comfort");
      const mean=demo.rooms.reduce((s,r)=>s+r.temp*r.area,0)/demo.rooms.reduce((s,r)=>s+r.area,0);
      metrics([[this.t("Interior","Inside"),mean.toFixed(1)+" °C"],[this.t("Exterior","Outside"),"2.0 °C"],
        [this.t("În toleranță","On target"),demo.rooms.filter(r=>Math.abs(r.temp-r.target)<=.3+1e-9).length+"/"+demo.rooms.length]]);
      const rooms=this.node("div",undefined,"room-grid");
      for(const r of demo.rooms){
        const tile=this.node("article",undefined,"room-tile");const delta=r.temp-r.target;
        tile.dataset.status=Math.abs(delta)<=.3+1e-9?"within":delta<0?"cold":"warm";
        const detail=this.node("details",undefined,"room-detail");const head=this.node("summary");
        const line=this.node("div",undefined,"room");const label=this.node("div",undefined,"label");label.append(this.node("strong",r.name),this.node("small",r.area+" m²"));
        const reading=this.node("div",undefined,"temperature");reading.append(this.node("strong",r.temp.toFixed(1)+" °C"),this.node("small",this.t("Țintă ","Target ")+r.target.toFixed(1)+" °C"));line.append(this.icon("rooms"),label,reading);head.append(line);detail.append(head);
        const form=this.node("form",undefined,"balance-form");
        const target=this.setupField(form,this.t("Țintă demo (°C)","Demo target (°C)"),"number",r.target);target.min=15;target.max=30;target.step=.1;target.required=true;
        const save=this.node("button",this.t("Aplică în demo","Apply in demo"));save.type="submit";form.append(save);
        form.addEventListener("submit",e=>{e.preventDefault();const n=Number(target.value);if(Number.isFinite(n)&&n>=15&&n<=30){r.target=n;this.render();}});
        detail.append(form);tile.append(detail);rooms.append(tile);
      }
      box.append(rooms,this.node("p",this.t("Țintele schimbă numai indicatorii demo; temperaturile fictive nu sunt simulate dinamic.","Targets change demo indicators only; fictional temperatures are not dynamically simulated."),"muted"));
    }else if(demo.page==="flows"){
      title("Distribuitor demonstrativ","Demo manifold");
      const loops=this.node("div",undefined,"loops");
      for(const [i,r] of demo.rooms.entries()){
        const loop=this.node("div",undefined,"loop");loop.append(this.node("strong",String(i+1)),this.node("div",undefined,"meter"),this.node("div",undefined,"supply"),this.node("div",undefined,"pipe"),this.node("div",undefined,"return"),this.node("small",r.name),this.node("div",r.flow.toFixed(2)+" l/min"));loops.append(loop);
      }
      box.append(loops);
      metrics([[this.t("Debit total manual","Manual total flow"),demo.rooms.reduce((s,r)=>s+r.flow,0).toFixed(2)+" l/min"],[this.t("Observații demo","Demo observations"),String(demo.observations)]]);
      const form=this.node("form",undefined,"balance-form");
      const fields=demo.rooms.map(r=>{const f=this.setupField(form,r.name+" (l/min)","number",r.flow);f.min=0;f.max=5;f.step=.05;f.required=true;return f;});
      const save=this.node("button",this.t("Înregistrează observația demo","Record demo observation"));save.type="submit";form.append(save);box.append(form);
      form.addEventListener("submit",e=>{e.preventDefault();const vals=fields.map(f=>Number(f.value));if(vals.every(v=>Number.isFinite(v)&&v>=0&&v<=5)){demo.rooms.forEach((r,i)=>r.flow=vals[i]);demo.observations++;this.render();}});
      box.append(this.node("p",this.t("Exercițiu de introducere a debitelor, fără recomandări fizice sau simulare hidraulică.","Practice entering flows, without physical recommendations or hydraulic simulation."),"muted"));
    }else if(demo.page==="energy"){
      title("Energie demonstrativă","Demo energy");
      metrics([[this.t("Electricitate observată","Observed electricity"),"14.00 kWh"],[this.t("Cost estimat · tarif fictiv 1,20","Estimated cost · fictional tariff 1.20"),"16.80 RON"],[this.t("Raport termic/electric parțial","Partial thermal/electric ratio"),"3.50"],[this.t("Acoperire","Coverage"),"80%"]]);
      const form=this.node("form",undefined,"balance-form");
      const tariff=this.setupField(form,this.t("Tarif demo (lei/kWh)","Demo tariff (RON/kWh)"),"number",1.2);tariff.min=0;tariff.max=10;tariff.step=.01;
      const cost=this.node("p");const calc=()=>{cost.textContent=tariff.value!==""&&Number.isFinite(Number(tariff.value))&&Number(tariff.value)>=0&&Number(tariff.value)<=10?this.t("Estimare pentru 14 kWh: ","Estimate for 14 kWh: ")+(14*Number(tariff.value)).toFixed(2)+" RON":"—";};
      tariff.addEventListener("input",calc);form.addEventListener("submit",e=>e.preventDefault());form.append(cost);calc();box.append(form);
      box.append(this.node("p",this.t("Exemplu de cost la tarif constant. Nu reprezintă o factură sau măsurători reale.","Constant-tariff cost example. Not a bill or real measurements."),"muted"));
    }else{
      title("Diagnostic demonstrativ","Demo diagnostics");
      metrics([[this.t("Tur","Supply"),"34 °C"],[this.t("Retur","Return"),"29 °C"],["ΔT","5 °C"],[this.t("Degivrări observate","Observed defrosts"),"3"],[this.t("Recuperare tur","Supply recovery"),"8 min"]]);
      box.append(this.node("p",this.t("În instalația reală, diagnosticul și recomandările depind de senzori, acoperire și condiții verificate. Valorile de aici nu sunt recomandări.","In the real installation, diagnostics and advice depend on sensors, coverage and verified conditions. These values are not recommendations."),"muted"));
    }
  }

  dashboardNavigation() {
    const nav=this.node("nav",undefined,"dashboard-nav");
    nav.setAttribute("aria-label",this.t("Secțiuni THERMELYVO","THERMELYVO sections"));
    for(const [key,icon,ro,en] of [["home","home","Acasă","Home"],["flows","loops","Circuite","Circuits"],["energy","energy","Energie","Energy"],["analysis","analysis","Analiză","Analysis"],["help","help","Ajutor","Help"]]){
      const button=this.node("button");button.type="button";button.dataset.page=key;
      button.append(this.icon(icon),this.node("span",this.t(ro,en)));
      if(this.dashboardPage===key)button.setAttribute("aria-current","page");
      button.disabled=this.busy||this.setupBusy||this.journalSaving;
      button.addEventListener("click",()=>{
        if(this.busy||this.setupBusy||this.journalSaving||this.dashboardPage===key)return;
        if(!this.confirmDiscard())return;
        this.dashboardPage=key;this.render();
        this.shadowRoot.querySelector('button[data-page="'+key+'"]')?.focus({preventScroll:true});
        this.scrollIntoView({block:"start",behavior:"auto"});
      });
      nav.append(button);
    }
    return nav;
  }

  render() {
    this.clearExportUrls();
    const root = this.shadowRoot;
    root.replaceChildren();
    const style = this.node("style");
    style.textContent = `
      :host{display:block;color:var(--primary-text-color);background:var(--primary-background-color);min-height:100%}
      main{padding:20px;max-width:1200px;margin:auto;box-sizing:border-box}
      header{display:flex;gap:12px;align-items:center;flex-wrap:wrap}
      h1{font-size:1.5rem;flex:1;margin:0}h2{font-size:1.2rem}h3{font-size:1rem}
      .muted{color:var(--secondary-text-color)}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(125px,1fr));gap:10px}
      .card{border:1px solid var(--divider-color);background:var(--card-background-color);border-radius:14px;padding:14px;margin-bottom:12px;box-sizing:border-box}
      .metric strong{font-size:1.7rem;display:block;margin-top:5px}
      button,a.action{background:var(--primary-color);color:var(--text-primary-color,#fff);border:0;border-radius:8px;padding:10px 14px;font:inherit;cursor:pointer;text-decoration:none}
      button:disabled{opacity:.6;cursor:default}button:focus-visible,a:focus-visible{outline:3px solid var(--primary-text-color)}
      .loops{overflow-x:auto;display:flex;gap:8px;padding:10px 4px 6px}
      .loop{flex:0 0 105px;min-width:0;text-align:center}
      .meter{width:20px;height:54px;border:2px solid #8796a5;border-radius:5px;margin:5px auto;background:repeating-linear-gradient(to bottom,transparent 0 8px,#8796a5 8px 9px)}
      .supply,.return{height:8px;border-radius:4px}.supply{background:#e57345}.return{background:#2196d3}
      .pipe{height:18px;width:4px;background:#8796a5;margin:auto}
      .status-within{color:var(--success-color,#22a06b)}.status-warm{color:var(--error-color,#e57345)}.status-cold{color:#2196d3}
      .history{display:grid;grid-template-columns:repeat(auto-fit,minmax(100px,1fr));gap:6px;margin:8px 0 14px;padding:8px;border-radius:8px;background:var(--secondary-background-color)}.history small{display:block}.history select{font:inherit;color:var(--primary-text-color);background:var(--card-background-color)}
      .temperature{text-align:right;flex-shrink:0}.temperature strong{font-size:1.2rem}.temperature small{display:block}
      .mode{display:flex;gap:8px;margin:16px 0}.mode button[aria-pressed="false"]{background:var(--secondary-background-color);color:var(--primary-text-color)}
      .label{overflow-wrap:anywhere}.room{display:flex;justify-content:space-between;gap:10px;padding:8px 0;border-top:1px solid var(--divider-color)}
      .journal{margin:12px 0}.journal form{display:grid;gap:10px;padding:10px 0}.journal label{display:grid;gap:4px;overflow-wrap:anywhere}.journal input,.journal select,.journal textarea{width:100%;box-sizing:border-box;min-width:0;padding:8px;border:1px solid var(--divider-color);border-radius:6px;background:var(--card-background-color);color:var(--primary-text-color);font:inherit}.journal label[hidden]{display:none}.flow-fields{display:grid;grid-template-columns:repeat(auto-fit,minmax(125px,1fr));gap:8px}.journal-record{border-top:1px solid var(--divider-color);padding:8px 0}.journal-record small{display:block}.journal-record p{white-space:pre-wrap;overflow-wrap:anywhere}
      .journal label:has(input[type="checkbox"]){display:flex;align-items:flex-start;gap:8px}.journal input[type="checkbox"]{width:18px;height:18px;flex:0 0 18px;accent-color:var(--primary-color)}.journal summary{cursor:pointer;padding:8px 0;overflow-wrap:anywhere}select:focus-visible,input:focus-visible,textarea:focus-visible,summary:focus-visible{outline:2px solid var(--primary-color);outline-offset:2px}.mode{flex-wrap:wrap}.room>div{min-width:0}.loop small{display:block;overflow-wrap:anywhere}
      .setup{max-width:760px;margin:16px auto}.setup-head{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin:12px 0}.setup-head h2{flex:1}.setup-nav{display:grid;grid-template-columns:repeat(auto-fit,minmax(105px,1fr));gap:8px;margin:12px 0}.setup button{min-height:48px;white-space:normal;overflow-wrap:anywhere}.setup .secondary{background:var(--secondary-background-color);color:var(--primary-text-color);border:1px solid var(--divider-color)}.setup-nav button[aria-current=step]{border:2px solid var(--primary-color);font-weight:bold}.setup-form{display:grid;gap:10px;margin:12px 0}.setup-form label{display:grid;gap:5px;font-size:1rem;overflow-wrap:anywhere}.setup-form input,.setup-form select{min-width:0;width:100%;box-sizing:border-box;min-height:46px;padding:8px;font:inherit;color:var(--primary-text-color);background:var(--card-background-color);border:1px solid var(--divider-color);border-radius:8px}.setup-form input[type=checkbox]{width:24px;min-height:24px}.setup-item{padding:14px 0;border-top:1px solid var(--divider-color);overflow-wrap:anywhere}.setup-item summary,.remove-confirm summary{cursor:pointer;padding:10px 0;min-height:24px}.remove-confirm{margin:8px 0}.setup-error:empty{display:none}.setup-diagram{max-width:100%}.setup .action{display:inline-block;margin-top:16px}
      :host{--ir-accent:var(--primary-color,#4f70db);--ir-surface:color-mix(in srgb,var(--card-background-color,#fff) 88%,transparent);--ir-edge:color-mix(in srgb,var(--primary-text-color,#222) 10%,transparent)}
      main{background:radial-gradient(ellipse at top right,color-mix(in srgb,var(--ir-accent) 10%,transparent),transparent 42%);min-height:100vh}
      .card{background:var(--ir-surface);border:1px solid var(--ir-edge);border-radius:20px;box-shadow:0 4px 20px #00000008;backdrop-filter:blur(12px)}
      button,a.action{border-radius:12px;font-weight:600;min-height:44px;transition:filter .15s}button:hover{filter:brightness(.95)}
      .line-icon{flex:none;color:var(--ir-accent)}.hero-heading{display:flex;align-items:center;gap:10px}.hero-heading h2{margin:8px 0}
      .comfort-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(115px,1fr));gap:10px;margin:14px 0}.comfort-metric{min-width:0;display:grid;gap:6px;border:1px solid var(--ir-edge);border-radius:16px;padding:12px;background:color-mix(in srgb,var(--ir-accent) 6%,transparent);overflow-wrap:anywhere}.comfort-metric strong{font-size:1.9rem;line-height:1.1;font-variant-numeric:tabular-nums}.comfort-metric small{color:var(--secondary-text-color)}
      .room-tile{border:1px solid var(--ir-edge);border-radius:16px;padding:12px;margin:10px 0;background:color-mix(in srgb,var(--card-background-color) 80%,var(--ir-accent) 3%)}.room-tile .room{border:0;padding:0}.room-tile .temperature strong{font-size:1.6rem}.room-detail{margin:10px 0 0}.room-detail summary{cursor:pointer;color:var(--ir-accent);font-weight:600;padding:8px 0}.advice-zone{border-top:1px solid var(--ir-edge);padding:12px 0}.advice-zone label{display:flex;align-items:flex-start;gap:10px;margin:10px 0}.advice-zone input[type=checkbox]{flex:none;width:22px;height:22px;accent-color:var(--ir-accent)}.advice-line{display:flex;align-items:flex-start;gap:12px;padding:12px 0;border-top:1px solid var(--ir-edge)}.advice-line p{margin:5px 0}
      .setup-nav button{display:grid;justify-items:center;gap:5px;padding:12px 6px;border-radius:16px;min-height:92px}.setup-nav small{font-size:.72rem;font-weight:400;color:var(--secondary-text-color)}.setup-nav button[aria-current=step]{background:color-mix(in srgb,var(--ir-accent) 12%,var(--card-background-color));box-shadow:0 3px 12px #0000000a}.setup-item{border:1px solid var(--ir-edge);border-radius:16px;padding:14px;margin:12px 0}.setup-form label[hidden]{display:none}.setup-form input,.setup-form select{border-radius:12px;border:1px solid var(--ir-edge);background:color-mix(in srgb,var(--card-background-color) 90%,var(--ir-accent) 5%)}.import-list label{display:flex;align-items:center;gap:10px;padding:7px 0}.import-list input[type=checkbox]{width:22px;height:22px;flex:none;accent-color:var(--ir-accent)}
      /* Dense dashboard: metrics are read-only, controls retain touch targets. */
      :host{font-size:14px;line-height:1.4}
      main{padding:12px}
      header{gap:8px}
      h1{font-size:1.3rem}h2{font-size:1.05rem;margin:8px 0}h3{font-size:.95rem;margin:8px 0 5px}h4{margin:8px 0 4px}
      p{margin:6px 0}
      .grid{gap:6px;grid-template-columns:repeat(auto-fit,minmax(112px,1fr));margin:6px 0}
      .card{padding:10px;margin-bottom:8px;border-radius:12px;box-shadow:none;backdrop-filter:none;min-width:0}
      .grid>.card{margin:0}
      .temperature-chart{min-width:0;max-width:100%;overflow:hidden}
      .temperature-plot{margin-top:8px;min-width:0}
      .temperature-plot svg{display:block;width:100%;max-height:210px;color:var(--secondary-text-color)}
      .chart-controls{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin:6px 0}
      .metric>small{display:block;margin-top:3px}
      .energy-chart{margin:8px 0 14px;padding:8px;border:1px solid var(--divider-color);border-radius:10px}
      .energy-chart-rows{display:grid;gap:6px;margin-top:10px}
      .energy-chart-row{display:grid;grid-template-columns:38px minmax(20px,1fr) 82px 36px;gap:6px;align-items:center;font-size:.78rem}
      .energy-chart-track{height:10px;background:var(--divider-color);border-radius:4px;overflow:hidden}
      .energy-chart-bar{height:100%;background:var(--primary-color);border-radius:4px}
      .energy-chart-bar.partial{opacity:.55}
      .energy-chart-track.missing{background:transparent;border:1px dashed var(--divider-color);box-sizing:border-box}
      .energy-chart-value,.energy-chart-coverage{text-align:right;font-variant-numeric:tabular-nums}
      .metric{padding:7px 9px;overflow-wrap:anywhere}
      .metric>.muted{font-size:.79rem;line-height:1.25}
      .metric strong{font-size:1.2rem;line-height:1.2;margin-top:3px;font-variant-numeric:tabular-nums}
      .topology-grid{grid-template-columns:repeat(6,minmax(0,1fr));gap:5px}
      .topology-grid .metric{display:flex;align-items:center;justify-content:space-between;gap:4px}
      .topology-grid .metric strong{margin:0;font-size:1.12rem}
      .diagnostic-grid{display:grid;grid-template-columns:minmax(0,1fr);gap:0;margin:4px 0}
      .diagnostic-grid>.metric{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:6px 0;border:0;border-bottom:1px solid var(--ir-edge);border-radius:0;background:none}
      .diagnostic-grid>.metric:last-child{border-bottom:0}
      .diagnostic-grid .metric strong{margin:0;font-size:1rem;text-align:right;white-space:nowrap}
      .diagnostic-grid .metric>.muted{font-size:.85rem}
      .comfort-grid{gap:6px;margin:8px 0;grid-template-columns:repeat(auto-fit,minmax(100px,1fr))}
      .comfort-metric{padding:7px;gap:3px;border-radius:10px}
      .comfort-metric strong{font-size:1.35rem}
      .room-tile{padding:8px;margin:5px 0;border-radius:10px}
      .room-tile .temperature strong{font-size:1.25rem}
      .room{gap:6px;padding:5px 0}
      .room-detail{margin:4px 0 0}.room-detail summary{padding:5px 0}
      .history{margin:5px 0 7px;padding:6px;gap:4px}
      .mode{margin:8px 0;gap:5px}
      .advice-zone,.advice-line{padding:7px 0;gap:6px}.advice-zone>small,.advice-stage{display:block;overflow-wrap:anywhere}.advice-stage{margin-top:8px}.journal [hidden]{display:none!important}.journal button:disabled{opacity:.55;cursor:not-allowed}
      .journal{margin:6px 0}.journal form{gap:7px;padding:6px 0}.journal-record{padding:6px 0}
      .journal input:not([type=checkbox]),.journal select,.journal textarea{padding:6px;min-height:44px}
      .flow-fields{gap:6px}
      .setup{margin:8px auto}.setup-head{margin:6px 0;gap:6px}
      .setup-nav{gap:5px;margin:6px 0;grid-template-columns:repeat(6,minmax(0,1fr))}
      .setup-nav button{padding:6px 3px;min-height:64px;border-radius:10px;gap:2px;font-size:.78rem}
      .setup-nav small{font-size:.66rem}
      .setup-item{padding:8px;margin:6px 0;border-radius:10px}
      .setup-form{gap:6px;margin:6px 0}.setup-form label{gap:3px;font-size:.9rem}
      .setup-form input,.setup-form select{min-height:44px;padding:6px}
      .setup-form input[type=checkbox]{min-height:24px}
      .setup button{min-height:44px}.setup-item summary,.remove-confirm summary{padding:6px 0}
      @media(max-width:720px){.topology-grid,.setup-nav{grid-template-columns:repeat(3,minmax(0,1fr))}}
      @media(max-width:600px){main{padding:8px}.room{flex-wrap:nowrap}.temperature{text-align:right}.journal button,.mode button{min-height:44px}.flow-fields{grid-template-columns:repeat(2,minmax(0,1fr))}}
      @media(max-width:340px){.topology-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.room{flex-wrap:wrap}}

      /* dev3: compact rows and semantic color accents */
      :host{--ir-violet:#8b83e8;--ir-warm:#f09a50;--ir-cold:#55a9e9;--ir-good:#38b99a;--ir-accent:var(--ir-violet);font-size:14px;line-height:1.35}
      main{padding:8px;max-width:1180px;background:radial-gradient(ellipse at 100% 0,color-mix(in srgb,var(--ir-violet) 12%,transparent),transparent 44%)}
      header{gap:6px;margin-bottom:5px;flex-wrap:nowrap}.brand{display:flex;align-items:center;gap:6px;flex:1;min-width:0}.brand h1{font-size:1.05rem;line-height:1.2;flex:none}.brand .line-icon{width:20px;height:20px}.version-label{font-size:.66rem;color:var(--secondary-text-color);white-space:nowrap}
      header button,button,a.action{padding:7px 10px;min-height:44px;border-radius:9px;font-size:.85rem}
      .dashboard-controls{display:grid;gap:5px;margin:4px 0 7px}.setup-launch{width:fit-content;max-width:100%;background:color-mix(in srgb,var(--ir-violet) 19%,var(--card-background-color));color:var(--primary-text-color);border:1px solid color-mix(in srgb,var(--ir-violet) 45%,transparent)}
      .dashboard-toggles{display:flex;gap:6px;flex-wrap:wrap}.dashboard-toggles>.mode{flex:1;display:flex;flex-wrap:nowrap;margin:0;gap:3px;background:color-mix(in srgb,var(--primary-text-color) 5%,transparent);border:1px solid var(--ir-edge);border-radius:10px;padding:2px;min-width:0}
      .dashboard-toggles .mode button{flex:1;min-width:0;padding:5px 4px;white-space:nowrap;font-size:.78rem;background:transparent;color:var(--primary-text-color)}
      .dashboard-toggles .mode button[aria-pressed=true]{background:color-mix(in srgb,var(--ir-violet) 24%,var(--card-background-color));box-shadow:inset 0 0 0 1px color-mix(in srgb,var(--ir-violet) 55%,transparent)}
      .thermal-mode button[aria-pressed=true]:first-child{background:color-mix(in srgb,var(--ir-warm) 22%,var(--card-background-color));box-shadow:inset 0 0 0 1px color-mix(in srgb,var(--ir-warm) 50%,transparent)}
      .thermal-mode button[aria-pressed=true]:last-child{background:color-mix(in srgb,var(--ir-cold) 22%,var(--card-background-color));box-shadow:inset 0 0 0 1px color-mix(in srgb,var(--ir-cold) 50%,transparent)}
      .demo-banner{border:2px solid #b7791f}.demo-banner h2{color:var(--primary-text-color);margin:0}.demo-nav{grid-template-columns:repeat(4,minmax(0,1fr))!important}
      .dashboard-nav{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:4px;margin:6px 0 9px;padding:3px;border:1px solid var(--ir-edge);border-radius:11px;background:var(--card-background-color)}
      .dashboard-nav button{display:flex;align-items:center;justify-content:center;flex-direction:column;gap:3px;min-height:48px;min-width:0;padding:4px 2px;font-size:.78rem;line-height:1.15;background:transparent;color:var(--secondary-text-color);overflow-wrap:anywhere}
      .dashboard-nav .line-icon{width:19px;height:19px;color:inherit}
      .dashboard-nav button[aria-current=page]{color:var(--primary-text-color);background:color-mix(in srgb,var(--ir-violet) 21%,var(--card-background-color));box-shadow:inset 0 0 0 1px color-mix(in srgb,var(--ir-violet) 55%,transparent)}
      .dashboard-nav button[aria-current=page] .line-icon{color:var(--ir-accent)}
      .help-search{box-sizing:border-box;width:100%;min-height:44px;padding:8px;color:var(--primary-text-color);background:var(--card-background-color);border:1px solid var(--ir-edge);border-radius:8px;font:inherit}
      .help-topic{border-bottom:1px solid var(--ir-edge);padding:6px 0}.help-topic summary{cursor:pointer;min-height:28px;font-weight:600}.help-topic p{line-height:1.55}.help-links{display:flex;gap:14px;flex-wrap:wrap;margin:12px 0}.help-links a{color:var(--primary-color)}
      .page-intro{font-size:.8rem;margin:3px 2px 8px;color:var(--secondary-text-color)}
      .installation-title{font-size:.83rem;margin:4px 2px;color:var(--secondary-text-color);font-weight:600}
      .card{padding:8px;margin-bottom:7px;border-radius:12px;background:var(--ir-surface)}
      .hero-heading{gap:6px}.hero-heading .line-icon{width:19px;height:19px}.hero-heading h2{margin:3px 0;font-size:1rem}
      .balance-hero{border-top:2px solid var(--ir-violet)}.comfort-grid{grid-template-columns:repeat(3,minmax(0,1fr));gap:5px;margin:6px 0}
      .comfort-metric{--tone:var(--ir-violet);padding:6px;gap:3px;min-width:0;border:1px solid color-mix(in srgb,var(--tone) 30%,transparent);background:linear-gradient(135deg,color-mix(in srgb,var(--tone) 15%,transparent),color-mix(in srgb,var(--tone) 4%,transparent));border-radius:9px}
      .tone-sensor{--tone:var(--ir-warm)}.tone-target{--tone:var(--ir-good)}.tone-weather{--tone:var(--ir-cold)}
      .metric-title{display:flex;align-items:center;gap:3px;min-width:0}.metric-title .line-icon{color:var(--tone);width:15px;height:15px}.metric-title small{font-size:.75rem;font-weight:600;color:var(--primary-text-color)}
      .comfort-metric strong{font-size:1.35rem;line-height:1.15;color:var(--primary-text-color)}.metric-sub{font-size:.68rem;line-height:1.2;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
      .advice-card{border-left:3px solid var(--ir-violet)}.advice-card p{font-size:.86rem;margin:4px 0}.advice-zone{padding:5px 0}.advice-zone h3{margin:4px 0}.advice-line{padding:5px 0}.advice-line .line-icon{width:19px;height:19px}
      .room-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,285px),1fr));gap:5px;margin:5px 0}.room-tile{--tone:var(--ir-violet);padding:0;margin:0;border:1px solid color-mix(in srgb,var(--tone) 23%,var(--ir-edge));border-inline-start:3px solid var(--tone);border-radius:9px;background:color-mix(in srgb,var(--tone) 7%,var(--card-background-color));min-width:0}
      .room-tile[data-status=warm]{--tone:var(--ir-warm)}.room-tile[data-status=cold]{--tone:var(--ir-cold)}.room-tile[data-status=within]{--tone:var(--ir-good)}
      .room-tile .room-detail{margin:0}.room-tile .room-detail>summary{display:block;list-style:none;padding:7px;min-height:48px;box-sizing:border-box;color:var(--primary-text-color);font-weight:400}.room-tile summary::-webkit-details-marker{display:none}
      .room-tile .room{display:grid;grid-template-columns:19px minmax(0,1fr) auto;align-items:center;gap:6px;min-width:0}.room-tile .room>.line-icon{width:19px;height:19px;color:var(--tone)}.room-tile .label strong{font-size:.88rem}.room-tile .label small{display:block;font-size:.72rem;line-height:1.2}
      .room-tile .temperature strong{font-size:1.15rem;line-height:1.2;font-variant-numeric:tabular-nums}.room-tile .temperature small{font-size:.69rem;line-height:1.2}.room-tile .temperature{text-align:right}.room-tile .room-detail> :not(summary){margin:6px 8px}.room-tile .room-detail[open]>summary{border-bottom:1px solid var(--ir-edge)}
      .status-within{color:color-mix(in srgb,var(--ir-good) 72%,var(--primary-text-color))}.status-warm{color:color-mix(in srgb,var(--ir-warm) 72%,var(--primary-text-color))}.status-cold{color:color-mix(in srgb,var(--ir-cold) 72%,var(--primary-text-color))}
      .loops{padding:5px 2px;gap:5px}.loop{flex-basis:76px;font-size:.78rem}.meter{width:16px;height:34px;margin:3px auto}.supply,.return{height:5px}.pipe{height:9px}.loop small{font-size:.68rem}
      .loop-advice{border-top:1px solid var(--ir-edge);margin-top:5px;padding:4px 2px;line-height:1.25;overflow-wrap:anywhere;color:var(--secondary-text-color)}
      .loop-advice strong{display:block;font-size:.76rem}.loop-advice small{display:block}
      .loop-advice[data-advice-status=increase]{color:var(--ir-cold)}.loop-advice[data-advice-status=decrease]{color:var(--ir-warm)}.loop-advice[data-advice-status=hold]{color:var(--ir-good)}
      .meter{position:relative;overflow:hidden}.meter-float{position:absolute;left:1px;right:1px;height:5px;border-radius:2px;background:var(--ir-cold);box-shadow:0 0 4px color-mix(in srgb,var(--ir-cold) 65%,transparent);transition:top .8s ease}.meter-tick{position:absolute;right:1px;font-size:7px;line-height:1;color:var(--secondary-text-color);opacity:.75}
      /* Physical flow meters: pink/violet transparent tube, red float,
         red cap below; l/min scale left, GPM scale right, units above
         each scale, both read top to bottom. */
      .manifold-board{display:flex;gap:10px;align-items:flex-start}
      .manifold-board .loops{flex:1;min-width:0}
      .live-total-card{flex:0 0 118px;box-sizing:border-box;text-align:center;padding:10px 6px;border:1px solid var(--ir-edge);border-radius:12px;background:color-mix(in srgb,var(--ir-cold) 8%,var(--card-background-color))}
      .live-total-card small{display:block;color:var(--secondary-text-color)}
      .live-total-card .live-total-title{font-size:.66rem;font-weight:700;letter-spacing:.07em;text-transform:uppercase;color:var(--ir-warm)}
      .live-total-card strong{display:block;font-size:1.55rem;line-height:1.15;font-variant-numeric:tabular-nums}
      .live-total-card .live-dot{color:var(--ir-good);font-size:.7rem}
      .loop{flex-basis:98px}
      .meter-wrap{display:flex;justify-content:center;align-items:flex-start;gap:2px;margin:3px auto 0}
      .meter-scale{display:flex;flex-direction:column;height:118px;font-size:8px;line-height:1;color:var(--secondary-text-color)}
      .meter-scale-unit{height:12px;font-size:8.5px;font-weight:700;white-space:nowrap}
      .meter-scale-marks{flex:1;display:flex;flex-direction:column;justify-content:space-between;padding:2px 0}
      .meter-scale-lmin{text-align:right}.meter-scale-lmin .meter-scale-unit{color:var(--ir-cold)}
      .meter-scale-gpm{text-align:left;color:var(--ir-warm)}.meter-scale-gpm .meter-scale-unit{color:var(--ir-warm)}
      .meter-wrap .meter{width:34px;height:104px;margin:14px 0 0;border:2px solid color-mix(in srgb,var(--primary-text-color) 35%,transparent);border-radius:10px 10px 4px 4px;background:linear-gradient(180deg,rgba(210,80,180,.14),rgba(190,60,160,.42));box-shadow:inset 3px 0 5px rgba(255,255,255,.25),inset -3px 0 5px rgba(0,0,0,.18)}
      .meter-wrap .meter-float{left:2px;right:2px;height:7px;border-radius:3px;background:#e23b2e;box-shadow:0 0 5px rgba(226,59,46,.65)}
      .meter-cap{width:48px;height:22px;margin:2px auto 0;background:linear-gradient(180deg,#d64533,#b52f21);border-radius:5px 5px 10px 10px;box-shadow:inset 0 2px 3px rgba(255,255,255,.3)}
      @media(max-width:600px){.live-total-card{flex-basis:96px}.live-total-card strong{font-size:1.3rem}}
      .analysis-details{margin:6px 0}.analysis-details>summary{cursor:pointer;color:var(--ir-accent);font-weight:600;padding:6px 0;min-height:28px}.live-total{font-weight:600}
      .setup{max-width:900px;margin:4px auto}.setup-nav{grid-template-columns:repeat(3,minmax(0,1fr));gap:4px;margin:5px 0}.setup-nav button{display:flex;align-items:center;justify-content:center;gap:4px;min-height:44px;padding:5px 3px;position:relative}.setup-nav .line-icon{width:16px;height:16px}.setup-nav button small{display:none}.setup-nav button[data-complete=true]::after{content:"✓";color:var(--ir-good);font-size:.8rem}.setup-nav button[aria-current=step]{border:1px solid var(--ir-violet);background:color-mix(in srgb,var(--ir-violet) 17%,var(--card-background-color))}.setup-item{padding:6px 8px;margin:4px 0;border-radius:9px;background:color-mix(in srgb,var(--ir-violet) 4%,transparent)}.setup-item>summary{min-height:32px;box-sizing:border-box;font-weight:600;cursor:pointer}.sensor-item[data-linked=true]{border-inline-start:3px solid var(--ir-good)}.sensor-item[data-linked=false]{border-inline-start:3px solid var(--ir-warm)}
      .setup .setup-form{gap:5px;margin:5px 0}.setup .inline-form{grid-template-columns:minmax(0,1fr) auto;align-items:end;gap:5px}.setup .inline-form button{max-width:124px}.setup .remove-confirm{margin:3px 0}.setup .remove-confirm summary{font-size:.78rem}.setup [role=status]:empty{display:none}
      @media(min-width:720px){.setup-nav{grid-template-columns:repeat(6,minmax(0,1fr))}.dashboard-controls{grid-template-columns:auto minmax(0,1fr);align-items:center}.dashboard-toggles{justify-self:end;width:min(100%,440px)}.room-grid{grid-template-columns:repeat(auto-fit,minmax(275px,1fr))}}
      @media(max-width:340px){.brand h1{font-size:.92rem}.brand .line-icon{display:none}.dashboard-toggles .mode button{font-size:.71rem}.comfort-metric strong{font-size:1.18rem}.room-tile .room{grid-template-columns:minmax(0,1fr) auto}.room-tile .room>.line-icon{display:none}}
      .entity-picker{display:grid;gap:4px;min-width:0}.entity-picker-head{display:flex;align-items:center;justify-content:space-between;gap:6px;font-size:.9rem}.entity-picker-head>span{min-width:0;overflow-wrap:anywhere}.setup .entity-search-toggle{display:inline-flex;align-items:center;gap:4px;padding:4px 7px;min-height:36px;font-size:.76rem;white-space:nowrap;color:var(--primary-text-color);background:color-mix(in srgb,var(--ir-violet) 14%,var(--card-background-color));border:1px solid color-mix(in srgb,var(--ir-violet) 40%,transparent)}.entity-search-box{display:grid;gap:3px}.entity-search-box[hidden]{display:none}.entity-search-box small{font-size:.72rem}.entity-picker select{max-width:100%}
      .entity-results{display:grid;gap:3px;max-height:245px;overflow-y:auto;overscroll-behavior:contain;min-width:0;padding:2px}.entity-results:empty{display:none}.setup .entity-result{display:grid;gap:2px;text-align:left;justify-items:start;min-height:44px;padding:6px 8px;min-width:0;width:100%;font-weight:400;background:color-mix(in srgb,var(--ir-violet) 7%,var(--card-background-color));color:var(--primary-text-color);border:1px solid var(--ir-edge);overflow-wrap:anywhere;white-space:normal}.entity-result strong{font-size:.82rem;line-height:1.25}.entity-result-id{font-family:monospace;font-size:.72rem;line-height:1.25;color:var(--secondary-text-color);overflow-wrap:anywhere}.setup .entity-result[aria-pressed=true]{border-color:var(--ir-violet);background:color-mix(in srgb,var(--ir-violet) 15%,var(--card-background-color))}.setup .entity-more{min-height:40px}
    `;
    root.append(style);
    const main = this.node("main");
    const header = this.node("header");
    const brand=this.node("div",undefined,"brand");brand.append(this.icon("home"),this.node("h1","Termoreglare"));
    const version=this.entries[0]?.integration_version;
    if(typeof version==="string"&&version)brand.append(this.node("small",version,"version-label"));
    header.append(brand);
    const refresh = this.node("button",this.t("Actualizează","Refresh"));
    refresh.disabled = this.busy || this.journalSaving;
    refresh.addEventListener("click",()=>{if(this.confirmDiscard())this.refresh();});
    header.append(refresh);
    main.append(header);
    if(this.demo){refresh.hidden=true;this.renderDemo(main);root.append(main);return;}
    if(this.setup){refresh.disabled=true;this.renderSetup(main);root.append(main);return;}
    if(this.setupError)main.append(this.node("p",this.setupError,"status-warm"));
    const controls=this.node("div",undefined,"dashboard-controls");main.append(controls);
    const lang=this.node("button",this.panelLanguage==="ro"?"English":"Română");lang.type="button";
    lang.setAttribute("aria-label",this.t("Schimbă limba","Change language"));
    lang.addEventListener("click",()=>{if(!this.confirmDiscard())return;this.panelLanguage=this.panelLanguage==="ro"?"en":"ro";try{localStorage.setItem("thermelyvo.language",this.panelLanguage);}catch(e){}this.render();this.dispatchEvent(new CustomEvent("termic-hub-language",{detail:{language:this.panelLanguage},bubbles:true,composed:true}));});controls.append(lang);
    // Demo launch removed from Termic Hub production interface.
    if(!this.entries.length){
      const link=this.node("a",this.t("Adaugă integrarea","Add integration"),"action");link.href="/config/integrations";main.append(link);
    }
    for(const entry of this.entries){
      const setup=this.node("button","⚙ "+this.t("Configurează casa","Set up home")+" · "+entry.name);
      setup.disabled=this.busy||this.setupBusy||this.journalSaving;
      setup.classList.add("setup-launch");setup.addEventListener("click",()=>this.openSetup(entry));controls.append(setup);
    }
    const modes = this.node("div",undefined,"mode");
    for (const [key,ro,en] of [["heating","Încălzire","Heating"],["cooling","Răcire","Cooling"]]) {
      const button=this.node("button",this.t(ro,en));
      button.setAttribute("aria-pressed",String(this.displayMode===key));
      button.disabled=this.busy||this.journalSaving;
      button.addEventListener("click",()=>{if(this.busy||this.journalSaving||this.displayMode===key||!this.confirmDiscard())return;this.displayMode=key;this.render();});
      modes.append(button);
    }
    modes.classList.add("thermal-mode");modes.setAttribute("aria-label",this.t("Regim afișat, fără comandă instalație","Display mode, no equipment control"));
    const view=this.node("div",undefined,"mode");
    view.setAttribute("role","group");view.setAttribute("aria-label",this.t("Nivelul interfeței","Interface level"));
    for(const [key,ro,en] of [["simple","Utilizator","User"],["expert","Expert","Expert"]]){
      const button=this.node("button",this.t(ro,en));button.type="button";
      button.setAttribute("aria-pressed",String(this.viewMode===key));
      button.disabled=this.busy||this.journalSaving;
      button.addEventListener("click",()=>{if(this.busy||this.journalSaving||this.viewMode===key||!this.confirmDiscard())return;this.viewMode=key;this.render();});
      view.append(button);
    }
    const toggles=this.node("div",undefined,"dashboard-toggles");toggles.append(modes,view);controls.append(toggles);
    if(this.entries.length)main.append(this.dashboardNavigation());
    if (this.busy) main.append(this.node("p",this.t("Se încarcă…","Loading…")));
    if (this.error) main.append(this.node("p",this.t("Nu s-a putut încărca configurația. Încearcă din nou.","Could not load configuration. Try again.")));
    if (!this.busy && !this.error && !this.entries.length) main.append(this.node("p",this.t("Nu există o configurație activă.","No active configuration.")));
    if(this.dashboardPage==="help"){main.append(this.helpCenter());root.append(main);return;}
    for (const entry of this.entries) {
      const t = entry.topology;
      main.append(this.node("h2",entry.name,"installation-title"));
      if(entry.history_save_failed) main.append(this.node("p",this.t("Istoricul nu a putut fi salvat pe disc.","History could not be saved to disk."),"status-warm"));
      const period=this.node("select");
      period.setAttribute("aria-label",this.t("Interval istoric","History interval"));
      for(const h of ["24","48","72","168"]){const option=this.node("option",h+" h");option.value=h;period.append(option);}
      period.value=this.historyHours;
      period.disabled=this.busy||this.journalSaving;
      period.addEventListener("change",()=>{if(this.busy||this.journalSaving||!this.confirmDiscard()){period.value=this.historyHours;return;}this.historyHours=period.value;this.render();});
      const periodLabel=this.node("label",this.t("Interval statistic: ","Statistics interval: "));periodLabel.append(period);if(this.dashboardPage==="home"&&this.viewMode==="expert")main.append(periodLabel);
      const grid = this.node("div",undefined,"grid topology-grid");
      for (const [key,ro,en] of [["floors","Niveluri","Floors"],["rooms","Încăperi","Rooms"],["manifolds","Distribuitoare","Manifolds"],["circuits","Circuite","Circuits"],["zones","Zone","Zones"],["sources","Surse","Sources"]])
        grid.append(this.card(this.t(ro,en),(t[key]||[]).length));
      if(this.dashboardPage==="energy"){
        if(entry.energy_save_failed)main.append(this.node("p",this.t("Istoricul electric nu a putut fi salvat.","Electricity history could not be saved."),"status-warm"));
        main.append(this.externalMeterPanel(entry),this.sharedEnergyPanel(entry),this.weeklyReport(entry),this.energyHistory(entry),this.fuelEconomics(entry),this.manualEnergy(entry),this.hybridCost(entry));
        if(this.viewMode==='expert')main.append(this.areaMetrics(entry));
        if(this.viewMode==="expert")main.append(this.exportData(entry),this.configurationBackup(entry));
        continue;
      }
      if(this.dashboardPage==="analysis"){
        main.append(this.balanceHeader(entry),this.balancePanel(entry),this.climatePanel(entry));
        this.predictiveComfort(main,entry.hub_energy?.prediction);
        if(this.viewMode==="expert")this.extendedPrediction(main,entry.hub_energy?.prediction,id=>[...(entry.topology.rooms||[]),...(entry.topology.sources||[])].find(x=>x.id===id)?.name);
        main.append(this.intelligencePanel(entry),this.liveDiagnostics(entry),this.defrostHistory(entry),this.modeHistory(entry),this.alertSettings(entry));
        if(this.viewMode==="expert")main.append(grid,this.thermalDiagnostics(entry),this.weatherObservations(entry),this.inertiaReview(entry),this.buildingReports(entry),this.exportData(entry),this.configurationBackup(entry));
        else main.append(this.node("p",this.t("Activează Expert pentru analiza curbei meteo, inerției, rapoarte și export.","Select Expert for weather curve, inertia, reports and export."),"page-intro"));
        continue;
      }
      const showRooms=this.dashboardPage==="home";
      if(showRooms)main.append(this.balanceHeader(entry),this.balancePanel(entry),this.universalEmitterPanel(entry));
      // Flows page: manifolds with live meters and per-loop advice first;
      // the analysis/next-steps card is appended after the manifolds below.
      const rooms = new Map((t.rooms||[]).map(r=>[r.id,r]));
      for (const floor of t.floors||[]) {
        const floorRooms=(t.rooms||[]).filter(r=>r.floor_id===floor.id);
        const floorManifolds=(t.manifolds||[]).filter(m=>m.floor_id===floor.id);
        if(showRooms&&!floorRooms.length||!showRooms&&!floorManifolds.length)continue;
        const section = this.node("section",undefined,"card");
        const floorTitle=this.node("div",undefined,"hero-heading");floorTitle.append(this.icon(showRooms?"rooms":"loops"),this.node("h2",floor.name));section.append(floorTitle);const roomGrid=this.node("div",undefined,"room-grid");if(showRooms)section.append(roomGrid);
        for (const room of showRooms?floorRooms:[]) {
          const roomCard=this.node("article",undefined,"room-tile");
          const row = this.node("div",undefined,"room");
          const sample = entry.room_temperatures?.[room.id];
          const value = sample?.[this.displayMode];
          const target = room[this.displayMode+"_target_c"];
          const left = this.node("div",undefined,"label");
          left.append(this.node("strong",room.name));
          const details = this.node("details");
          details.append(this.node("summary",this.t("Senzori","Sensors")+" "+(value?.valid_count??0)+"/"+(value?.configured_count??0)));
          for(const reading of sample?.readings||[]){
            const label = reading.name+": "+(reading.temperature_c==null?"—":reading.temperature_c.toFixed(1)+" °C");
            const age = reading.status==="future"?this.t(" · timestamp în viitor"," · future timestamp"):
              reading.status==="stale"?this.t(" · citire expirată"," · stale reading"):
              reading.status==="unavailable"?this.t(" · indisponibil"," · unavailable"):
              reading.status==="invalid"?this.t(" · valoare sau unitate invalidă"," · invalid value or unit"):
              reading.age_seconds==null?"":this.t(" · raportat acum "," · reported ")+Math.floor(reading.age_seconds/60)+this.t(" min"," min ago");
            details.append(this.node("div",label+age,"muted"));
          }
          const right = this.node("div",undefined,"temperature");
          const partial = value?.valid_count>0 && value.valid_count<value.configured_count;
          const status = partial?"unknown":value?.status||"unknown";
          const labels = {within:this.t("În toleranță","Within tolerance"),warm:this.t("Peste țintă","Above target"),cold:this.t("Sub țintă","Below target"),unknown:this.t("Date insuficiente","Insufficient data")};
          const delta = value?.deviation_c;
          roomCard.dataset.status=status;
          left.append(this.node("small",(target==null?this.t("Țintă nesetată","No target"):this.t("Țintă ","Target ")+target.toFixed(1)+"°")+" · "+(value?.valid_count??0)+"/"+(value?.configured_count??0)+" "+this.t("senzori","sensors"),"muted"));
          const ages=(sample?.readings||[]).map(r=>r.age_seconds).filter(Number.isFinite);
          if((sample?.readings||[]).some(r=>r.status!=="reported"))left.append(this.node("small",this.t("Verifică senzorii","Check sensors"),"status-warm"));
          else if(ages.length)left.append(this.node("small",this.t("Vechime maximă citiri: ","Oldest reading: ")+Math.floor(Math.max(...ages)/60)+this.t(" min"," min"),"muted"));
          right.append(this.node("strong",value?.temperature_c==null?"—":value.temperature_c.toFixed(1)+" °C","status-"+status),this.node("small",partial?this.t("Citiri parțiale","Partial readings"):labels[status]+(delta==null?"":" · "+(delta>0?"+":"")+delta.toFixed(1)+"°"),"status-"+status));
          row.append(this.icon("rooms"),left,right);
          const detail=this.node("details",undefined,"room-detail");const summary=this.node("summary");summary.append(row);detail.append(summary,details);summary.setAttribute("aria-label",room.name+" · "+this.t("Țintă și istoric","Target and history"));
          const tf=this.setupForm(detail,this.t("Aplică ținta","Apply target"),()=>this.quickTargets(entry,[room.id],Number(targetInput.value)));
          tf.form.classList.add("balance-form");
          const targetInput=this.setupField(tf.form,this.t("Temperatură dorită (°C)","Desired temperature (°C)"),"number",target??22);targetInput.min=5;targetInput.max=40;targetInput.step=.1;targetInput.required=true;tf.finish();
          detail.append(this.roomChart(entry,room),this.recorderHistory(entry,room));
          const hist=entry.history?.[room.id];
          const stats=hist?.windows?.[this.historyHours];
          if(hist){
            const format=v=>v==null?"—":v.toFixed(1)+" °C";
            const prev=hist.yesterday_same_slot_c;
            const readings=sample?.readings||[];
            const fresh=readings.length>0&&readings.every(r=>r.status==="reported"&&r.temperature_c!=null);
            const historyBox=this.node("div",undefined,"history");
            const cells=[[this.t("Ieri, aceeași oră (5 min)","Yesterday, same time (5 min)"),format(prev)],
              [this.t("Diferență față de ieri","Difference from yesterday"),!fresh||prev==null||value?.temperature_c==null?"—":format(value.temperature_c-prev)],
              [this.t("Medie eșantioane","Sample mean"),format(stats?.mean_c)],
              [this.t("Min. / Max.","Min. / Max."),format(stats?.min_c)+" / "+format(stats?.max_c)],
              [this.t("Acoperire","Coverage"),stats?.coverage==null?"—":Math.round(stats.coverage*100)+"% ("+stats.count+"/"+stats.expected+")"]];
            for(const [caption,val] of cells){const cell=this.node("div");cell.append(this.node("small",caption,"muted"),this.node("strong",val));historyBox.append(cell);}
            detail.append(historyBox);
          }
          roomCard.append(detail);roomGrid.append(roomCard);
        }
        for (const manifold of showRooms?[]:floorManifolds) {
          section.append(this.node("h3",manifold.name));
          const loops = this.node("div",undefined,"loops");
          const circuits = (t.circuits||[]).filter(c=>c.manifold_id===manifold.id).sort((a,b)=>a.position-b.position);
          const readings=new Map(circuits.map(c=>[c.id,this.recordedFlow(entry,manifold,c)]));
          const manualValues=circuits.map(c=>readings.get(c.id).value).filter(v=>v!==null);
          const manualSum=manualValues.reduce((sum,v)=>sum+v,0);
          const manualComplete=circuits.length>0&&manualValues.length===circuits.length;
          const live=this.liveManifoldTotal(entry,manifold);
          const liveLmin=live?live.m3h*1000/60:null;
          const board=this.node("div",undefined,"manifold-board");
          const liveCard=this.node("div",undefined,"live-total-card");
          liveCard.dataset.liveEntry=entry.entry_id;liveCard.dataset.liveManifold=manifold.id;liveCard.dataset.liveTotal="";
          const liveM3h=this.node("strong",live?live.m3h.toFixed(2):"—");liveM3h.dataset.liveM3h="";
          const liveLminEl=this.node("small",live?liveLmin.toFixed(1)+" l/min":"— l/min");liveLminEl.dataset.liveLmin="";
          const liveCaption=this.node("small",live?(live.cumulative?this.t("cumulat pompă + centrală","heat-pump pump + boiler combined"):this.t("sursa de căldură","heat source")):this.t("indisponibil · plutitoarele arată ultima citire manuală","unavailable · floats show the latest manual reading"));liveCaption.dataset.liveCaption="";
          liveCard.append(this.node("small",this.t("Debit total live","Live total flow"),"live-total-title"),liveM3h,this.node("small","m³/h"),liveLminEl,liveCaption,this.node("small","● live Modbus","live-dot"));
          if(live&&!manualComplete)liveCard.append(this.node("small",this.t("citiri manuale incomplete, ponderi parțiale","manual readings incomplete, partial shares")));
          board.append(liveCard);
          const trialForms=[];
          for (const circuit of circuits) {
            const loop = this.node("div",undefined,"loop");
            const label = this.node("strong",String(circuit.position));
            const meter = this.node("div",undefined,"meter");
            const reading=readings.get(circuit.id);
            // Live float: each loop keeps its manual share of the live total.
            // The physical scale reads top to bottom (1 at the top, 6 at
            // the bottom): more flow makes the float SINK, like the real
            // meter. Without a live total it stays at the manual reading.
            const estimated=reading.value!==null&&live&&manualSum>0?this.liveEstimate(reading.value/manualSum,live.m3h):null;
            if(reading.value!==null&&manualSum>0){loop.dataset.liveEntry=entry.entry_id;loop.dataset.liveManifold=manifold.id;loop.dataset.liveShare=String(reading.value/manualSum);}
            const shown=estimated??reading.value;
            const meterWrap=this.node("div",undefined,"meter-wrap");
            const scaleLmin=this.node("div",undefined,"meter-scale meter-scale-lmin");
            const marksLmin=this.node("div",undefined,"meter-scale-marks");
            for(const mark of [1,2,3,4,5,6])marksLmin.append(this.node("span",String(mark)));
            scaleLmin.append(this.node("span","l/min","meter-scale-unit"),marksLmin);
            const scaleGpm=this.node("div",undefined,"meter-scale meter-scale-gpm");
            const marksGpm=this.node("div",undefined,"meter-scale-marks");
            for(const mark of ["0,25","0,5","0,75","1","1,25","1,5"])marksGpm.append(this.node("span",mark));
            scaleGpm.append(this.node("span","GPM","meter-scale-unit"),marksGpm);
            meterWrap.append(scaleLmin,meter,scaleGpm);
            if(shown!==null){
              const float=this.node("div",undefined,"meter-float");
              float.style.top="calc("+this.floatTopPercent(shown).toFixed(1)+"% - 2px)";
              meter.append(float);
            }
            const recorded=reading.value===null?this.t("Debit neînregistrat","Flow not recorded"):
              estimated!==null?this.t("Debit manual înregistrat; plutitor estimat din debitul total live","Recorded manual flow; float estimated from the live total flow"):
              this.t("Debit manual înregistrat","Recorded manual flow");
            meter.setAttribute("aria-label",recorded);
            loop.append(label,meterWrap,this.node("div",undefined,"meter-cap"),this.node("div",undefined,"supply"),this.node("div",undefined,"pipe"),this.node("div",undefined,"return"),this.node("div",circuit.name,"label"),this.node("small",rooms.get(circuit.room_id)?.name||this.t("Neasociat","Unassigned"),"muted"),this.node("div",reading.value===null?"— l/min":reading.value.toFixed(2)+" l/min","muted"));
            if(estimated!==null){const estimatedLabel=this.node("small","≈ "+estimated.toFixed(2)+this.t(" l/min acum (estimat)"," l/min now (estimated)"),"muted");estimatedLabel.dataset.liveEstimated="";loop.append(estimatedLabel);}
            loop.append(this.node("small",reading.timestamp?new Date(reading.timestamp).toLocaleString():"","muted"));
            if(entry.valve_positions?.[circuit.id]?.fully_open===true)loop.append(this.node("small",this.t("Poziție: deschis complet","Position: fully open"),"muted"));
            const advice=this.loopAdvice(entry,manifold,circuit);
            this.appendLoopAdvice(loop,advice);
            const r=advice?.row,a=advice?.zone;
            if(["increase","decrease"].includes(advice?.status)&&!advice.candidate&&!r.shared_room_ids&&r.learning?.consistent&&r.circuits.length===1&&
               a.adjustment_effect?.saved_review?.decision==="keep"&&a.adjustment_effect?.outcome==="improved"&&
               t.sources.length>=1&&t.manifolds.length===1&&t.zones.length===1&&a.advice_basis!=="adaptive_relative"&&!a.quality_limited){
              const trial=this.flowTrialForm(entry,manifold.zone_id,circuit.room_id);
              trial.querySelector("summary").textContent="#"+circuit.position+" · "+this.t("Calculează un reglaj de probă","Calculate a trial adjustment");
              trialForms.push(trial);
            }
            loops.append(loop);
          }
          if (!circuits.length) section.append(this.node("p",this.t("Nu există circuite adăugate.","No circuits added."),"muted"));
          board.append(loops);
          section.append(this.node("small",live?this.t("Valorile l/min sunt ultima observație manuală; plutitorul și valoarea ≈ sunt estimate proporțional din debitul total live și ponderile manuale. Lipsa unei citiri este afișată cu —.","The l/min values are the latest manual observation; the float and ≈ value are estimated proportionally from the live total flow and manual shares. Missing readings are shown as —."):this.t("Ultima observație manuală din jurnal, nu debit live. Lipsa unei citiri este afișată cu —.","Latest manual journal observation, not live flow. Missing readings are shown as —."),"muted"),board,...trialForms,this.journalForm(entry,manifold,circuits));
        }
        main.append(section);
      }
      if(!showRooms){
        if(!t.manifolds.length)main.append(this.node("p",this.t("Nu există distribuitoare configurate.","No distributors configured."),"muted"));
        main.append(this.flowAdviceGate(entry));
        if(this.viewMode==="expert")main.append(this.referenceProfiles(entry));
        else main.append(this.node("p",this.t("Activează Expert pentru profilurile de referință.","Select Expert for reference profiles."),"page-intro"));
      }
    }
    main.append(this.node("p",this.t("Temperaturile sunt instantanee, cu limite individuale de confort (implicit −0,3/+0,3°C). Pragurile recomandărilor hidraulice rămân separate. Citirile expirate (peste 2 ore) sau cu timestamp în viitor sunt excluse. Istoricul local eșantionează la 5 minute, păstrează 8 zile și exclude rapoartele HA mai vechi de 2 ore; golurile rămân vizibile. Debitele se înregistrează manual în jurnal; nu sunt citiri live. Nu se transmit comenzi instalației.","Temperatures are snapshots, with individual comfort limits (default −0.3/+0.3°C). Hydraulic advice thresholds remain separate. Stale reports (over 2 hours old) and future timestamps are excluded. Local history samples every 5 minutes, retains 8 days and excludes HA reports older than 2 hours; gaps remain visible. Flows are recorded manually in the journal; they are not live readings. No commands are sent to equipment."),"muted"));
    main.addEventListener('input',event=>{const form=event.target?.closest?.('form');if(form)form.dataset.unsaved='true';});
    main.addEventListener('submit',event=>{if(event.target?.dataset&&!event.target.dataset.manualLedger)delete event.target.dataset.unsaved;});
    root.append(main);
  }
}

if (!customElements.get("termic-hub-thermelyvo-panel")) customElements.define("termic-hub-thermelyvo-panel",IrpatEfficiencyPanel);
