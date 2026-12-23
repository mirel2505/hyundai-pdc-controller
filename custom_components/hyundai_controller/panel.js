import { catalog } from "./catalog-0.7.36.js";
const fields = {
  mode: ["select", "operational_mode"], weather: ["switch", "weather_compensation_zone_1"],
  manual: ["number", "set_water_temperature_t1s_zone_1"], curve: ["number", "weather_compensation_curve_zone_1"],
  calculated: ["sensor", "climate_curve_t1s_calculated_value_1"], flow: ["sensor", "water_outlet_temperature"],
  back: ["sensor", "water_inlet_temperature"], outside: ["sensor", "outdoor_ambient_temperature"],
  freq: ["sensor", "compressor_operating_frequency"], freq_target: ["sensor", "compressor_target_frequency"], compressor: ["binary_sensor", "compressor_running"],
  defrost: ["binary_sensor", "status_bit_1_defrosting"], ahs: ["binary_sensor", "load_output_auxiliary_heat_source"],
  min: ["sensor", "temperature_lower_limit_of_t1s_heating_zone_1"], max: ["sensor", "temperature_upper_limit_of_t1s_heating_zone_1"]
};
const labels = {mode:"Mod de funcționare", manual:"Temperatură de tur", weather:"Compensare meteo", curve:"Curba meteo"};
const guide = {
  mode: "Alege cum lucrează pompa: încălzire, răcire sau selecție automată.",
  manual: "Stabilește temperatura apei trimise spre instalație în zona 1.",
  weather: "Când este activă, pompa calculează turul cerut în funcție de temperatura de afară.",
  curve: "Selectează curba folosită de pompă pentru încălzirea zonei 1.",
  t4h1: "Temperatura de afară pentru primul punct. Se citește împreună cu temperatura de tur T1SETH1.",
  t4h2: "Temperatura de afară pentru al doilea punct. Se citește împreună cu temperatura de tur T1SETH2.",
  t1seth1: "Turul cerut la temperatura exterioară din primul punct T4H1.",
  t1seth2: "Turul cerut la temperatura exterioară din al doilea punct T4H2.",
  dt1sh: "Controllerul folosește diferența dintre turul cerut și turul măsurat pentru a decide repornirea în încălzire.",
  t4hmin: "Limita exterioară inferioară pentru încălzirea cu pompa. Sursa auxiliară are propriile condiții de pornire.",
  ambient_temperature_trigger_for_ahs: "Condiția de temperatură exterioară pentru autorizarea sursei auxiliare, de exemplu centrala pe gaz.",
  temperature_return_difference_for_enabling_the_hydraulic_module_auxiliary_ibh: "Compară turul cerut cu turul măsurat pentru autorizarea rezistenței electrice de rezervă."
};
const translate = {Heat:"Încălzire", Cool:"Răcire", Auto:"Automat", on:"Activată", off:"Oprită"};
const usable = state => state != null && !["","unknown","unavailable"].includes(state);
const number = state => usable(state) && Number.isFinite(Number(state)) ? Number(state) : null;
const display = (value, unit) => value === null ? "—" : value.toLocaleString("ro-RO",{maximumFractionDigits:1})+" "+unit;


// One decision, one reason, one next step. Old observations are diagnostic only.
function learningOverview(health, now=Date.now()/1000){
  const t=health?.thermal_model,errors=health?.learning_errors||{},archive=health?.thermal_archive;
  const rooms=Array.isArray(t?.rooms)?t.rooms:[];
  const ready=rooms.filter(r=>Number.isFinite(r.temp)&&Number.isFinite(r.target));
  const result={title:"Încă strângem date",reason:"Nu avem încă suficiente observații comparabile pentru un reglaj.",next:"Păstrează setările actuale. Verifică progresul învățării.",tone:"waiting",rooms:ready,cold:[],warm:[]};
  result.cold=ready.filter(r=>r.temp-r.target<-.300001);
  result.warm=ready.filter(r=>r.temp-r.target>.300001);
  if(health?.learning_enabled===false)return {...result,title:"Învățare în pauză",reason:"Istoricul este păstrat, dar nu se colectează date noi.",next:"Reactivează învățarea din opțiunile integrării când dorești.",tone:"waiting"};
  if(errors.sample||errors.thermal||errors.storage_load)return {...result,title:"Datele nu pot fi validate",reason:"Modelul termic sau citirea datelor a întâmpinat o eroare.",next:"Nu schimba reglajele pe baza acestui raport. Verifică Expert.",tone:"warning"};
  if(!t)return result;
  if(!Number.isFinite(t.reported_at)||now-t.reported_at>180||t.reported_at-now>60)return {...result,title:"Raport în așteptare",reason:"Rezultatul termic nu este suficient de recent.",next:"Verifică dacă integrarea primește date. Nu folosi un raport vechi pentru reglaje.",tone:"waiting"};
  if(!ready.length||ready.length!==t.configured||t.status==="missing")return {...result,title:"Verifică senzorii",reason:"Nu sunt disponibile toate temperaturile camerelor monitorizate.",next:"Restabilește senzorii lipsă; nu modifica turul sau debitul pe baza acestui raport.",tone:"warning"};
  if(t.status==="settings_pending"||t.settings_ready===false)return {...result,title:"Se confirmă setările",reason:"Controlerul a pornit sau raportează o configurație încă neconfirmată.",next:"Păstrează reglajele până la confirmarea comunicației.",tone:"waiting"};
  const decisions={
    balance:{title:"Verifică echilibrarea camerelor",reason:"Există diferențe persistente între camere, raportate la țintele lor, în ultimele 6 ore.",next:"Verifică senzorii, aporturile de căldură și circuitele IPAT indicate mai jos. Nu mări turul încă.",tone:"warning"},
    capacity:{title:"Verifică sursa și debitul",reason:"Camerele sunt reci, iar temperatura apei trimise spre instalație rămâne sub cea cerută.",next:"Verifică puterea disponibilă, circulația și degivrările înainte de a crește temperatura cerută.",tone:"warning"},
    raise_flow:{title:"Testează un tur cu 1°C mai mare",reason:"Camerele monitorizate sunt echilibrate 24 h, rămân sub țintă și temperatura apei urmărește cererea.",next:"Modifică manual numai dacă alegi să faci testul. Respectă limitele instalației și compară minimum 24 h fără alte reglaje.",tone:"action"},
    lower_flow:{title:"Testează un tur cu 1°C mai mic",reason:"Camerele monitorizate sunt echilibrate 24 h, rămân peste țintă și temperatura apei urmărește cererea.",next:"Modifică manual numai dacă alegi să faci testul. Compară minimum 24 h fără alte reglaje.",tone:"action"},
    comfort:{title:"Păstrează reglajele",reason:"Confortul și echilibrul camerelor monitorizate sunt confirmate.",next:"Nu este necesar un reglaj acum.",tone:"good"},
    settling:{title:"Casa încă se stabilizează",reason:"Temperaturile continuă să evolueze sau ritmul nu este încă verificat.",next:"Continuă observarea fără o nouă modificare.",tone:"waiting"},
    review:{title:"Mai verificăm instalația",reason:"Avem observații de echilibru, dar datele sursei sau abaterile nu justifică un reglaj unic.",next:"Consultă verificările din Expert; nu modifica automat turul.",tone:"waiting"}
  };
  if(decisions[t.status]){
    // Fail closed on incompatible or incomplete evidence, even if a stale
    // decision code is accidentally present.
    if(["raise_flow","lower_flow","capacity"].includes(t.status)){
      const c=t.checks||{};
      if(!(c.coverage_24h&&c.relative_balance_24h&&c.distinct_reports&&c.settled&&c.pdc_comparable&&(t.status==="capacity"?c.target_low:c.target_following)))return {...result,reason:"Condițiile necesare pentru un reglaj al turului nu sunt toate confirmate."};
    }
    return {...result,...decisions[t.status]};
  }
  if(t.configured<2)result.reason="Sunt necesare cel puțin două camere monitorizate pentru compararea echilibrului.";
  else if(result.cold.length&&result.cold.length<ready.length)result.reason="Unele camere sunt sub țintă. Încă verificăm dacă diferențele persistă; nu este stabilită cauza.";
  else if(result.cold.length===ready.length)result.reason="Camerele monitorizate sunt sub țintă. Verificăm dacă se mai încălzesc și dacă turul urmărește cererea.";
  else if(result.warm.length)result.reason="Unele camere depășesc ținta. Urmărim stabilizarea înainte de un reglaj.";
  else result.reason="Temperaturile actuale sunt aproape de ținte; echilibrul pe 24 h nu este încă validat.";
  return result;
}


// Only the native advisory API is available to the nested component.
// HA remains the authority for authentication and authorization.
const TERMIC_HUB_THEME = "\n/* Termic Hub / AHS Control shared visual identity. Presentation only. */\n:host{\n  --primary-background-color:#0a242d;--primary-text-color:#eff7f4;\n  --secondary-text-color:#a9bfc4;--card-background-color:#15333d;\n  --secondary-background-color:#24434d;--divider-color:#42636d;\n  --primary-color:#fac381;--text-primary-color:#09232c;\n  --ir-violet:#fac381;--ir-accent:#fac381;--ir-edge:#42636d;--ir-surface:#15333d;\n  --ir-warm:#fac381;--ir-cold:#90d3fa;--ir-good:#88d3ae;\n  --success-color:#88d3ae;--error-color:#f3a979;\n  background:transparent;color:#eff7f4;font-family:var(--paper-font-body1_-_font-family,system-ui);\n  font-size:14px;line-height:1.45;display:block;min-width:0;color-scheme:dark;\n}\nmain{background:none;min-height:0;padding:0 0 16px;max-width:100%;box-sizing:border-box}\nheader{padding:0 6px;gap:8px;margin:6px 0 12px;flex-wrap:wrap}\n.brand h1{font-size:clamp(16px,4.6vw,22px);font-weight:700;letter-spacing:-.3px}\n.brand .line-icon,.line-icon{color:#fac381}\nh2,.hero-heading h2{font-size:1.08rem;font-weight:650;line-height:1.3}\nh3{font-size:1rem;font-weight:650;color:#fac381}\n.card,.setup-item,.room-tile,.comfort-metric,.energy-chart{\n  background:radial-gradient(ellipse at 15% 0,#294b55,#102e39 75%);\n  border:1px solid #42636d;border-radius:16px;box-shadow:inset 0 1px 0 #ffffff09,0 6px 16px #0002;\n  min-width:0;box-sizing:border-box;backdrop-filter:none;\n}\n.card{padding:12px;margin-bottom:10px}\n.grid>.card{margin:0}.metric{padding:9px}\n.grid,.comfort-grid,.room-grid{gap:8px}\n.metric strong,.comfort-metric strong,.room-tile .temperature strong{font-variant-numeric:tabular-nums;color:#eff7f4}\n.comfort-metric{padding:9px;border-color:#43636d}\n.comfort-metric .metric-title .line-icon{color:var(--tone,#fac381)}\n.balance-hero{border-top:2px solid #fac381}\n.advice-card{border-left:3px solid #fac381}\n.room-tile{padding:0;border-inline-start:3px solid var(--tone,#fac381)}\n.room-tile .room-detail>summary{padding:10px;min-height:52px}\n.room-tile .room>.line-icon{color:var(--tone,#fac381)}\n.room-tile .room-detail[open]>summary{border-color:#42636d}\n.status-within{color:#88d3ae}.status-warm{color:#fac381}.status-cold{color:#90d3fa}\nbutton,a.action{box-sizing:border-box;min-height:44px;border-radius:10px;border:1px solid #69848c;\n  background:linear-gradient(135deg,#3b5961,#1d3b45);color:#eff7f4;font-family:inherit;font-weight:600;white-space:normal;overflow-wrap:anywhere}\nbutton:hover,a.action:hover{filter:brightness(1.09)}\nbutton:disabled{opacity:.52}\nbutton:focus-visible,a.action:focus-visible,select:focus-visible,input:focus-visible,textarea:focus-visible,summary:focus-visible{outline:2px solid #fac381;outline-offset:2px}\n.setup-form button[type=submit],.journal form button[type=submit],header>button,.setup-launch{\n  background:linear-gradient(180deg,#ffd59a,#efac5d);color:#09232c;border-color:#fac381;font-weight:650\n}\n.dashboard-nav{background:transparent;border:0;border-bottom:1px solid #41616a;border-radius:0;padding:0;gap:3px;margin:10px 0 14px}\n.dashboard-nav button{background:transparent;border:0;border-bottom:3px solid transparent;border-radius:0;color:#a9bfc4;padding:8px 3px;box-shadow:none}\n.dashboard-nav button[aria-current=page]{background:none;box-shadow:none;border-bottom:3px solid #fac381;color:#fac381;font-weight:700}\n.dashboard-nav button[aria-current=page] .line-icon{color:#fac381}\n.dashboard-toggles>.mode{background:#0d2933;border:1px solid #42636d;border-radius:12px;padding:4px;gap:4px}\n.dashboard-toggles .mode button{background:transparent;color:#a9bfc4;border:1px solid transparent;border-radius:9px}\n.dashboard-toggles .mode button[aria-pressed=true],.mode button[aria-pressed=true]{\n  background:#36515a;color:#fac381;border:1px solid #fac381;box-shadow:none\n}\n.thermal-mode button[aria-pressed=true]:last-child{color:#90d3fa;border-color:#90d3fa;background:#234b5e;box-shadow:none}\n.setup{max-width:900px;margin:8px auto}\n.setup-nav{gap:7px;margin:10px 0 12px}\n.setup-nav button{background:radial-gradient(ellipse at 15% 0,#294b55,#102e39 75%);border:1px solid #43636d;border-radius:14px;min-height:64px;flex-direction:column;gap:5px;padding:8px 4px;font-size:.81rem;white-space:normal}\n.setup-nav .line-icon{width:24px;height:24px;color:#fac381}\n.setup-nav button[aria-current=step]{border:2px solid #fac381;background:#36515a;color:#fac381}\n.setup-nav button[data-complete=true]::after{color:#88d3ae}\n.setup-item{padding:10px;margin:8px 0}\n.setup-item>summary,.remove-confirm summary,.help-topic summary{color:#fac381;font-weight:650;overflow-wrap:anywhere;min-height:34px}\n.remove-confirm{padding:4px 8px;border:1px solid #42636d;border-radius:10px;background:#102e39}\n.setup-form,.journal form{gap:9px;min-width:0}\n.setup-form label,.journal label{font-size:.88rem;color:#eff7f4}\n.setup-form input:not([type=checkbox]),.setup-form select,.setup-form textarea,.journal input:not([type=checkbox]),.journal select,.journal textarea,.help-search,.history select{\n  color:#eff7f4;background:#15333d;border:1px solid #42636d;border-radius:9px;min-height:44px;max-width:100%;box-sizing:border-box\n}\nselect option{background:#15333d;color:#eff7f4}input[type=checkbox]{accent-color:#fac381}\n.setup .secondary,.setup .entity-search-toggle,.setup .entity-result{background:#24434d;color:#eff7f4;border:1px solid #42636d}\n.setup .entity-result[aria-pressed=true]{border-color:#fac381;color:#fac381;background:#36515a}\n.energy-chart-track{background:#42636d}.energy-chart-bar{background:#fac381}\n.temperature-plot svg{color:#a9bfc4}.history{background:#24434d}\n.help-links a,a:not(.action){color:#fac381}\n.muted,small,.page-intro,.installation-title,.version-label{color:#a9bfc4}\n@media(max-width:600px){main{padding:0 0 16px}.card{padding:10px}.grid,.comfort-grid,.room-grid{gap:6px}.setup-item{padding:8px}.dashboard-nav button{font-size:.72rem}.dashboard-toggles .mode button{font-size:.76rem;white-space:normal}.setup .inline-form{grid-template-columns:minmax(0,1fr) auto}.setup-nav{gap:5px}.setup-nav button{min-height:60px}}\n@media(max-width:340px){.dashboard-nav button{font-size:.68rem}.comfort-metric{padding:6px}.comfort-metric strong{font-size:1.1rem}.setup .inline-form{grid-template-columns:minmax(0,1fr)}.setup .inline-form button{max-width:none}}\n";
function applyTermicHubTheme(child){
  const root=child.shadowRoot;
  if(!root)throw Error("Interfața ThermelYVO nu are rădăcină nativă.");
  const normalizeLabels=()=>{const title=root.querySelector(".brand h1");const titleText=child.panelLanguage==="en"?"Thermal regulation":"Termoreglare";if(title&&title.textContent!==titleText)title.textContent=titleText;for(const b of root.querySelectorAll(".dashboard-controls button")){if(["Explorează demo","Explore demo"].includes(b.textContent)||b.classList.contains("setup-launch"))b.hidden=true;if(b.textContent==="Simplu")b.textContent=child.panelLanguage==="en"?"User":"Utilizator";}const version=root.querySelector(".version-label");if(version)version.hidden=true;};
  const labelObserver=new MutationObserver(normalizeLabels);labelObserver.observe(root,{childList:true,subtree:true});normalizeLabels();
  // Constructable sheets survive every upstream render without changing its DOM.
  if(typeof CSSStyleSheet==="function"&&"adoptedStyleSheets" in root){
    try{
      const sheet=new CSSStyleSheet();sheet.replaceSync(TERMIC_HUB_THEME);
      root.adoptedStyleSheets=[...root.adoptedStyleSheets,sheet];
      return ()=>{labelObserver.disconnect();root.adoptedStyleSheets=root.adoptedStyleSheets.filter(s=>s!==sheet);};
    }catch(_error){/* fallback for older WebViews */}
  }
  const install=()=>{
    if(root.querySelector("style[data-termic-hub-theme]"))return;
    const style=document.createElement("style");style.dataset.termicHubTheme="";style.textContent=TERMIC_HUB_THEME;root.append(style);
  };
  install();
  const observer=new MutationObserver(install);observer.observe(root,{childList:true});
  return ()=>{labelObserver.disconnect();observer.disconnect();root.querySelector("style[data-termic-hub-theme]")?.remove();};
}

const THERMELYVO_COMMANDS=new Set("configuration configuration_action overview journal_append adjustment_session valve_positions measurement_start profile_create report_capture report_compare export_data profile_review curve_review inertia_review adjustment_review flow_trial manual_energy room_quality_override room_chart hybrid_cost local_alerts intervention_add configuration_backup weekly_report intelligence".split(" "));
function thermelyvoProvider(info){
  if(!info||!["legacy","embedded"].includes(info.mode))return null;
  const legacy=info.mode==="legacy";
  const pattern=legacy?/^\/irpat_efficiency_assets\/[a-f0-9]{16}\/panel\.js$/:/^\/hyundai_controller\/thermelyvo\/[a-f0-9]{16}\/panel\.js$/;
  const tag=legacy?"irpat-efficiency-panel":"termic-hub-thermelyvo-panel";
  if(typeof info.asset!=="string"||!pattern.test(info.asset)||info.tag!==tag)return null;
  return {asset:info.asset,tag,prefix:legacy?"irpat_efficiency":"hyundai_controller_thermelyvo"};
}

// Action failures only: passive inventory, charts and overview never open a modal.
const THERMAL_ACTION_ERRORS=new Set("configuration_action room_quality_override journal_append adjustment_session valve_positions measurement_start profile_create report_capture report_compare export_data profile_review curve_review inertia_review adjustment_review flow_trial manual_energy hybrid_cost local_alerts intervention_add configuration_backup".split(" "));
function actionErrorInfo(error,language="ro"){
  const en=language==="en",t=(ro,english)=>en?english:ro;
  const messages={
    object_in_use:t("Elementul are asocieri active. Verifică legăturile înainte de eliminare.","The item still has active links. Review them before removal."),
    room_has_circuits:t("Camera are circuite fizice. Reasociază-le explicit înainte de eliminare.","The room has physical loops. Reassign them explicitly before removal."),
    configuration_changed:t("Configurația s-a schimbat între timp. Reîncarcă datele înainte de a repeta acțiunea.","The configuration changed. Reload before repeating the action."),
    duplicate_entity:t("Senzorul este deja asociat sau incompatibil cu asocierea aleasă.","The sensor is already associated or incompatible with the selected mapping."),
    duplicate_position:t("Poziția circuitului există deja.","The circuit position already exists."),
    invalid_position:t("Verifică poziția și numărul circuitelor.","Review the loop position and count."),
    invalid_number:t("Verifică valorile numerice și limitele admise.","Review numeric values and allowed limits."),
    invalid_reference:t("Verifică elementele selectate și configurația curentă.","Review the selected items and current configuration."),
    invalid_entity:t("Entitatea selectată este indisponibilă sau incompatibilă.","The selected entity is unavailable or incompatible."),
    invalid_observation:t("Observația nu a putut fi validată. Verifică debitele și fereastra de măsurare.","The observation could not be validated. Check flows and the measurement window."),
    remove_confirmation_required:t("Confirmarea eliminării este obligatorie.","Removal must be confirmed."),
    unauthorized:t("Acțiunea necesită permisiunile corespunzătoare în Home Assistant.","The action requires the appropriate Home Assistant permissions."),
    storage_error:t("Salvarea nu a fost confirmată. Verifică starea înainte de repetare.","The save was not confirmed. Check the current state before retrying.")
  };
  const clean=value=>String(value??"").replace(/\bBearer\s+\S+/gi,"Bearer [redacted]").replace(/\b(token|password|api[_-]?key|authorization)\s*[:=]\s*[^\s,;]+/gi,"$1=[redacted]").replace(/(https?:\/\/[^\s?]+)\?[^\s]+/gi,"$1?[redacted]").slice(0,600);
  const raw=clean(typeof error==="string"?error:error?.message);
  const code=clean(error?.code||((Object.hasOwn(messages,raw))?raw:""));
  // Exact, actionable text for the two adjustment-save failures: which
  // circuit lacks the tick, or that the source flow cannot be proven.
  // The entered readings stay in the form either way.
  let exact="";
  if(raw.startsWith("mark_directly_adjusted_valves"))
    exact=t("Ai schimbat „Deschis complet” la ","You changed “Fully open” on ")+(raw.split(":").slice(1).join(":")||"")+
      t(", dar nu ai bifat „Reglat fizic” acolo. Bifează-l la acele circuite sau revino cu „Deschis complet” cum era, apoi salvează din nou. Citirile rămân introduse.",", but did not tick “Physically adjusted” there. Tick it for those loops or restore “Fully open” as it was, then save again. Readings stay entered.");
  else if(raw.includes("source_flow"))
    exact=t("Debitul sursă nu poate fi dovedit acum (entitate indisponibilă sau comunicație oprită). Citirile rămân introduse: verifică senzorul sau alege introducerea manuală a debitului total, apoi salvează din nou.","The source flow cannot be proven right now (entity unavailable or communication down). Readings stay entered: check the sensor or choose manual entry of the total flow, then save again.");
  return {code,message:exact||messages[code]||raw||t("Acțiunea nu a fost confirmată.","The action was not confirmed."),detail:messages[code]&&raw&&raw!==code?raw:"",
    guidance:t("Verifică starea sau configurația înainte de a repeta acțiunea. Nu se reîncearcă automat.","Check the state or configuration before retrying. No automatic retry is performed.")};
}

function thermelyvoHass(hass,provider,language,onError){
  return {states:hass.states,language:language||hass.language,config:hass.config,
    callWS:request=>{
      const type=request?.type;
      const allowed=type==="history/history_during_period"||
        (typeof type==="string"&&type.startsWith(provider.prefix+"/")&&THERMELYVO_COMMANDS.has(type.slice(provider.prefix.length+1)));
      const action=typeof type==="string"&&THERMAL_ACTION_ERRORS.has(type.split("/").pop());
      const report=error=>{if(action&&onError)onError(error,request.action||type.split("/").pop());throw error;};
      if(!hass.user?.is_admin||!allowed)return Promise.reject(Error("Comandă ThermelYVO nepermisă")).catch(report);
      // Preserve the original rejection so each existing form retains its
      // validation, busy flags and unsaved draft behavior.
      return Promise.resolve().then(()=>hass.callWS(request)).catch(report);
    }};
}

const UI_EN=Object.freeze({
  "Contor extern":"External meter",
  "Contoare externe de energie":"External energy meters",
  "Fără contor extern":"No external meter",
  "Salvează contorul":"Save meter",
  "Confirmi că acest contor măsoară exclusiv consumul sursei selectate? La schimbarea contorului începe o referință nouă.":"Confirm that this meter measures only the selected source. Changing meters starts a new baseline.",
  "Recitire solicitată. Se afișează ultimele valori raportate de integrări.":"Refresh requested. Showing the latest reported integration values.",
  "Recitire neconfirmată: ":"Refresh not confirmed: ",
  "Încălzirea era pornită, dar s-a oprit în timpul modificării curbei. Reactivezi încălzirea zonei 1?":"Heating was on but stopped during the curve change. Re-enable zone 1 heating?",
  "Se verifică stabilizarea și starea încălzirii…":"Checking stabilization and heating status…",
  "Temperatură exterioară de verificat":"Outdoor temperature to inspect",
  "Compară cu curba 1 · încălzire joasă Hyundai R32":"Compare with curve 1 · Hyundai R32 low-temperature heating",
  "Referință: tabel Hyundai R32, temperatură joasă. Curba 9: interpolare calculată; rotunjirea controlerului nu este confirmată.":"Reference: Hyundai R32 low-temperature table. Curve 9: calculated interpolation; controller rounding is not confirmed.",
  "Tur cerut °C":"Requested supply °C",
  "Curba 9 · calculat":"Curve 9 · calculated",
  "Curba 1 · tabel":"Curve 1 · table",
  "Diferență":"Difference",
  "Detectat automat":"Automatically detected",
  "Agent termic · circuite hidraulice":"Heat transfer fluid · hydraulic circuits",
  "Concentrație declarată (%)":"Declared concentration (%)",
  "Densitate (kg/m³)":"Density (kg/m³)",
  "Salvează agentul termic":"Save heat transfer fluid",
  "Agent termic salvat.":"Heat transfer fluid saved.",
  "Selectează sursele care folosesc același circuit hidraulic. Pentru circuite separate, salvează grupurile separat.":"Select sources sharing the same hydraulic circuit. Save separate circuits separately.",
  "Proprietățile se introduc împreună din fișa agentului termic; concentrația nu este convertită automat în proprietăți.":"Enter both properties from the fluid data sheet; concentration is not automatically converted to properties.",
  "Senzori și mapări":"Sensors and mappings",
  "Comenzi și control · Expert":"Commands and control · Expert",
  "Tarife și randament":"Tariffs and efficiency",
  "Măsurători și stări · Expert":"Measurements and states · Expert",
  "Verifică valoarea câmpului indicat.":"Check the indicated field.",
  "Selectează cel puțin o sursă.":"Select at least one source.",
  "Se salvează…":"Saving…",
  "Tarife energetice":"Energy tariffs",
  "Setări Termic Hub":"Termic Hub settings",
  "Configurează curba 9":"Configure curve 9",
  "Exterior rece (°C)":"Cold outdoor temperature (°C)",
  "Tur la rece (°C)":"Cold-point supply (°C)",
  "Exterior cald (°C)":"Warm outdoor temperature (°C)",
  "Tur la cald (°C)":"Warm-point supply (°C)",
  "Salvează punctele curbei 9":"Save curve 9 points",
  "Previzualizare curbă meteo":"Weather curve preview",
  "Exterior °C":"Outdoor °C",
  "Referințe și parametri avansați":"Advanced references and parameters",
  "Înapoi la configurator":"Back to equipment catalog",
  "Asocierea zonelor, sursa principală și strategia se configurează în Termoreglare.":"Zone assignment, primary source and strategy are configured in Thermal regulation.",
  "Senzorii interiori se configurează exclusiv în Termoreglare.":"Indoor sensors are configured only in Thermal regulation.",
  "Catalogul echipamentelor este indisponibil. Reîncarcă integrarea și verifică jurnalul.":"Equipment catalog unavailable. Reload the integration and inspect the log.",
  "Elimini sursa din catalog și din Termoreglare? Istoricul nu este șters și echipamentul fizic nu este oprit.":"Remove the source from the catalog and thermal regulation? History is retained and physical equipment is not stopped.",
  "Dezasociezi și componentele dependente, fără să le ștergi?":"Detach linked components without deleting them?",
  "Configurează întâi echipamentele. Termoreglarea le va prelua ulterior. Comenzile sunt opționale și explicite.":"Configure equipment first. Thermal regulation uses it later. Commands are optional and explicit.",
  "Surse de căldură": "Heating sources",
  "Termoreglare": "Thermal regulation",
  "Setări": "Settings",
  "Înapoi": "Back",
  "Salvează": "Save",
  "Anulează": "Cancel",
  "Adaugă": "Add",
  "Șterge": "Delete",
  "Comenzi echipament": "Equipment commands",
  "Configurare surse": "Source configuration",
  "Denumire": "Name",
  "Tip sursă": "Source type",
  "Producător": "Manufacturer",
  "Model": "Model",
  "Putere nominală": "Rated power",
  "Pompă de căldură": "Heat pump",
  "Centrală pe gaz": "Gas boiler",
  "Rezistență electrică": "Electric heater",
  "Altă sursă": "Other source",
  "Încălzire": "Heating",
  "Răcire": "Cooling",
  "Necunoscut": "Unknown",
  "Indisponibil": "Unavailable",
  "Activ": "Active",
  "Inactiv": "Inactive",
  "Temperatură": "Temperature",
  "Temperatură tur": "Supply temperature",
  "Temperatură retur": "Return temperature",
  "Consum": "Consumption",
  "Energie": "Energy",
  "Putere": "Power",
  "Debit": "Flow",
  "Cost": "Cost",
  "Cost total": "Total cost",
  "Tarif": "Tariff",
  "Tarif fix": "Fixed tariff",
  "Zi/noapte": "Day/night",
  "Dinamic": "Dynamic",
  "Tarif zi": "Day tariff",
  "Tarif noapte": "Night tariff",
  "Monedă": "Currency",
  "Componente auxiliare": "Auxiliary components",
  "Țintă controler": "Controller target",
  "Prioritate ACM": "DHW priority",
  "Cerere turație": "Speed request",
  "Mod controler": "Controller mode",
  "Autorizează comenzi explicite": "Authorize explicit commands",
  "Meniu Home Assistant": "Home Assistant menu",
  "Secțiuni": "Sections",
  "Configurare": "Configuration",
  "Diagnostic": "Diagnostics",
  "Învățare": "Learning",
  "Istoric": "History",
  "Utilizator": "User",
  "Expert": "Expert",
  "Automat": "Automatic",
  "Manual": "Manual",
  "Centrală": "Boiler",
  "Compensare meteo": "Weather compensation",
  "Temperatură exterioară": "Outdoor temperature",
  "Temperatură interioară": "Indoor temperature",
  "Nume": "Name",
  "Sursă de căldură": "Heat source",
  "Entitate": "Entity",
  "Senzor": "Sensor",
  "Tip componentă": "Component type",
  "Alege entitate": "Select entity",
  "Fără entitate": "No entity",
  "Restaurare": "Restore",
  "Export": "Export",
  "Import": "Import",
  "Confirmă": "Confirm",
  "Arhivează și restaurează": "Archive and restore",
  "Date insuficiente": "Insufficient data",
  "Detalii": "Details",
  "Rezumat": "Summary",
  "Baterie": "Battery",
  "Fotovoltaice": "Photovoltaics",
  "Autoconsum": "Self-consumption",
  "Surplus": "Surplus",
  "Stare": "Status",
  "Deschis": "Open",
  "Închis": "Closed",
  "Pornit": "On",
  "Oprit": "Off",
  "Eroare": "Error",
  "Actualizează": "Refresh",
  "Adaugă sursă": "Add source",
  "Adaugă componentă": "Add component",
  "Exportă configurația": "Export configuration",
  "Importă configurația": "Import configuration",
  "Salvează sursa": "Save source",
  "Salvează componenta": "Save component",
  "⚙ Setări surse de căldură": "⚙ Heating source settings",
  "⚙ Setări termoreglare": "⚙ Thermal regulation settings",
  "Setări termoreglare": "Thermal regulation settings",
  "Configurează instalația": "Configure installation",
  "Reconfigurează de la zero": "Reset configuration",
  "Camerele, etajele, zonele, circuitele, senzorii camerelor și setările de analiză vor fi resetate. Echipamentele configurate în catalog și senzorii lor rămân păstrați.": "Rooms, floors, zones, circuits, room sensors and analysis settings will reset. Catalogue equipment and its sensors remain.",
  "Păstrează istoricul în arhivă": "Archive existing history",
  "Începe o învățare nouă": "Start a new learning session",
  "‹ Setări": "‹ Settings",
  "⚙ Configurează echipamentele": "⚙ Configure equipment",
  "Curba": "Curve",
  "Mod funcționare": "Operating mode",
  "Tur cerut": "Requested supply",
  "Decalare curbă": "Curve offset",
  "↻ Recitește valorile raportate": "↻ Refresh reported values",
  "Energie electrică totală": "Total electrical energy",
  "Configurează contorul": "Configure meter",
  "Comenzi · zona 1": "Controls · zone 1",
  "Configurator surse de căldură": "Heating source configurator",
  "Configurare comună cu Termoreglare. Comenzile sunt opționale, explicite și disponibile numai pentru entitățile compatibile.": "Shared configuration with Thermal regulation. Commands are optional, explicit and limited to compatible entities.",
  "＋ Adaugă sursă": "＋ Add source",
  "Componente instalație": "Installation components",
  "＋ Adaugă componentă": "＋ Add component",
  "Backup catalog": "Catalogue backup",
  "Export local. Restaurarea verifică identitatea și permite denumiri, date nominale și tarife existente; nu schimbă senzori sau comenzi.": "Local export. Restore verifies identity and allows names, ratings and existing tariffs; it does not change sensors or commands.",
  "Exportă JSON": "Export JSON",
  "Verifică restaurarea": "Review restore",
  "‹ Înapoi": "‹ Back",
  "⚙ Configurator surse de căldură": "⚙ Heating source configurator",
  "Dispozitive": "Devices",
  "Parametri": "Parameters",
  "Analiză și învățare": "Analysis and learning",
  "Istoric AHS": "AHS history",
  "Consum și costuri": "Consumption and costs",
  "Contor electric": "Electricity meter",
  "Asistență": "Help",
  "Jurnal": "Journal",
  "Diagnostic avansat": "Advanced diagnostics",
  "Despre integrare": "About integration",
  "Entități expuse de integrarea Ariston NET. Setările neexpuse nu sunt simulate.": "Entities exposed by Ariston NET. Unavailable settings are not simulated.",
  "Învățare · sistem termic": "Learning · heating system",
  "Analiza anterioară și istoricul păstrat": "Previous analysis and retained history",
  "Evoluția temperaturilor": "Temperature history",
  "Țintă": "Target",
  "Tur": "Supply",
  "Retur": "Return",
  "Pe ce se bazează?": "What is the basis?",
  "Senzori interiori": "Indoor sensors",
  "Adaugă senzor interior": "Add indoor sensor",
  "Caută după denumire, cod sau registru": "Search by name, code or register",
  "Doar parametri reglabili în acest catalog": "Only adjustable parameters in this catalogue",
  "Prag comutare automată (°C)": "Automatic switching threshold (°C)",
  "Se aplică doar când confirmi modul Automat.": "Applied only when automatic mode is confirmed.",
  "Schimbi sursa de căldură?": "Change heat source?",
  "Renunță": "Dismiss",
  "Valoare nouă": "New value",
  "Aplică": "Apply",
  "Nicio sursă configurată. Adaugă echipamentele instalației.": "No source configured. Add installation equipment.",
  "Cascadă · ": "Cascade · ",
  "Nespecificată": "Unspecified",
  "Nespecificat": "Unspecified",
  "Unică": "Single",
  "Alternativă": "Alternate",
  "Paralelă": "Parallel",
  "Cascadă": "Cascade",
  "Manuală": "Manual",
  "Strategie declarată": "Declared strategy",
  "Control cascadă": "Cascade control",
  "Pompe active observate": "Observed active pumps",
  "Putere electrică totală": "Total electrical power",
  "Putere termică totală": "Total thermal power",
  "Raport termic/electric instantaneu": "Instant heat/electric ratio",
  "Energie electrică azi (acoperire completă)": "Today's electrical energy (full coverage)",
  "Cost estimat azi": "Today's estimated cost",
  "COP comun încălzire · interval complet": "Combined heating COP · full interval",
  "Documentație declarată": "Declared documentation",
  "Număr unități solicitat": "Requested units",
  "Controler principal · comenzi explicite": "Master controller · explicit commands",
  "Monitorizare · controler indisponibil": "Monitoring · controller unavailable",
  "Strategie controler": "Controller strategy",
  "Activare controler": "Controller enable",
  "Stare echipament": "Equipment status",
  "Arzător": "Burner",
  "Compresor": "Compressor",
  "Degivrare": "Defrost",
  "Putere electrică": "Electrical power",
  "Energie electrică": "Electrical energy",
  "Putere termică": "Thermal power",
  "Energie termică": "Thermal energy",
  "Frecvență compresor": "Compressor frequency",
  "Frecvență cerută": "Requested frequency",
  "Cerere auxiliară": "Auxiliary request",
  "Diagnostic Midea · registre disponibile": "Midea diagnostics · available registers",
  "Rezistență + PDC simultan: ": "Heater + heat pump simultaneous: ",
  "Tarif electric curent: ": "Current electricity tariff: ",
  "Cost util scenariu: ": "Scenario useful heat cost: ",
  "Scenariu redirecționare export: ": "Export diversion scenario: ",
  "Oportunitate pentru încălzire din export": "Heating opportunity using export",
  "Zonă neconfigurată": "Zone not configured",
  "Camere neasociate complet": "Incomplete room mapping",
  "Zone cuplate neclar": "Coupled zones unresolved",
  "Date cameră insuficiente": "Insufficient room data",
  "Limită confort": "Comfort limit",
  "Nu există cerere de încălzire": "No heating demand",
  "Mod încălzire neconfirmat": "Heating mode unconfirmed",
  "Contur energetic neconfirmat": "Energy boundary unconfirmed",
  "Date energetice insuficiente": "Insufficient energy data",
  "Fără export măsurat": "No measured export",
  "Protecție rezervă baterie": "Battery reserve protection",
  "Export insuficient": "Insufficient export",
  "Avantaj economic neconfirmat": "Economic benefit unconfirmed",
  "Optimizare PV · ": "PV optimization · ",
  "Astăzi": "Today",
  "Săptămână": "Week",
  "Lună": "Month",
  "An": "Year",
  "Cost pe intervale observate": "Observed interval costs",
  "Nu reprezintă factura: golurile, schimbările de tarif și contoarele comune sunt excluse.": "Not a bill: gaps, tariff changes and shared meters are excluded.",
  "Observații de astăzi": "Today's observations",
  "Porniri observate": "Observed starts",
  "Durată ON observată": "Observed ON time",
  "Interval acoperit prin citiri": "Observed time coverage",
  "Energie electrică observată": "Observed electricity",
  "Acoperire energie": "Energy coverage",
  "Cost estimat": "Estimated cost",
  "COP încălzire · intervale pereche": "Heating COP · paired intervals",
  "Mod": "Mode",
  "Încălzire zona 1": "Zone 1 heating",
  "Compensare meteo zona 1": "Zone 1 weather compensation",
  "Tur manual zona 1": "Zone 1 manual supply",
  "Curbă meteo zona 1": "Zone 1 weather curve",
  "Încălzire zona 2": "Zone 2 heating",
  "Compensare meteo zona 2": "Zone 2 weather compensation",
  "Tur manual zona 2": "Zone 2 manual supply",
  "Curbă meteo zona 2": "Zone 2 weather curve",
  "ACM": "DHW",
  "Țintă ACM": "DHW target",
  "Țintă cameră": "Room target",
  "Comandă explicită": "Explicit command",
  "Comparație economică · ": "Economic comparison · ",
  "Scenariu la tariful curent și performanța declarată, nu cost facturat sau recomandare de comutare.": "Scenario using current tariff and declared performance, not a bill or switching instruction.",
  "Flux energetic observat": "Observed energy flows",
  "Citiri independente; fără atribuirea exportului exclusiv fotovoltaicelor sau comenzi automate.": "Independent readings; no exclusive attribution of export to PV or automatic commands.",
  "Diferență țintă ACM": "DHW target gap",
  "Comandă controler auxiliar · ": "Auxiliary controller command · ",
  "Comandă controler cascadă · ": "Cascade controller command · ",
  "Valoare controler cascadă": "Cascade controller value",
  "Confirmă comanda": "Confirm command",
  "Trimiți cererea controlerului auxiliar documentat?": "Send request to the documented auxiliary controller?",
  "Trimiți comanda numai controlerului principal? Protecțiile native rămân active.": "Send command to the master controller only? Native protections remain active.",
  "Comandă confirmată de entitate.": "Command confirmed by entity.",
  "Comandă neconfirmată; verifică echipamentul.": "Command unconfirmed; check equipment.",
  "Comandă neconfirmată": "Command unconfirmed",
  "Temperatură țintă": "Target temperature",
  "Temperatură sus": "Top temperature",
  "Temperatură jos": "Bottom temperature",
  "Tur primar": "Primary supply",
  "Retur primar": "Primary return",
  "Tur secundar": "Secondary supply",
  "Retur secundar": "Secondary return",
  "Prioritate raportată": "Reported priority",
  "Presiune": "Pressure",
  "Turație / PWM": "Speed / PWM",
  "Poziție": "Position",
  "Încărcare baterie": "Battery state of charge",
  "Putere încărcare baterie": "Battery charging power",
  "Putere descărcare baterie": "Battery discharging power",
  "Putere import": "Import power",
  "Putere export": "Export power",
  "Energie importată": "Imported energy",
  "Energie exportată": "Exported energy",
  "Comandă indisponibilă": "Command unavailable",
  "Valoarea raportată: ": "Reported value: ",
  "Se așteaptă confirmarea echipamentului.": "Waiting for equipment confirmation.",
  "Valoare confirmată.": "Value confirmed.",
  "Comandă neconfirmată. Verifică echipamentul înainte de repetare.": "Command unconfirmed. Check equipment before repeating.",
  "Comandă neconfirmată: ": "Command unconfirmed: ",
  "Comanda nu este disponibilă: ": "Command unavailable: ",
  "Configurează": "Configure",
  "Elimină": "Remove",
  "Eliminare nereușită": "Removal failed",
  "Backup integral și restaurare portabilă": "Full backup and portable restore",
  "Exportă configurația integrală": "Export full configuration",
  "Fișier configurație integrală": "Full configuration file",
  "Remapare JSON": "JSON remapping",
  "Verifică importul integral": "Review full import",
  "Export nereușit": "Export failed",
  "Înlocuiești configurația cu cea verificată? Istoricul actual va fi arhivat; comenzile importate rămân dezactivate.": "Replace configuration with the reviewed one? Current history will be archived; imported commands stay disabled.",
  "Configurație restaurată în sesiune nouă.": "Configuration restored in a new session.",
  "Restaurare nereușită": "Restore failed",
  "Migrare AHS existent": "Existing AHS migration",
  "Doar sursa principală": "Primary source only",
  "Fără import circuite": "No circuit import",
  "Verifică migrarea AHS": "Review AHS migration",
  "Confirmă migrarea": "Confirm migration",
  "Importă configurația verificată? Istoricul AHS rămâne neschimbat.": "Import the reviewed configuration? AHS history remains unchanged.",
  "Migrare aplicată.": "Migration applied.",
  "Migrare nereușită": "Migration failed",
  "Migrare indisponibilă": "Migration unavailable",
  "Selectează un backup JSON de maximum 256 KiB.": "Select a JSON backup up to 256 KiB.",
  "Confirmă restaurarea": "Confirm restore",
  "Restaurezi aceste denumiri, date nominale și tarife?": "Restore these names, ratings and tariffs?",
  "Centrală Ariston detectată · ": "Ariston boiler detected · ",
  "Configurează centrala detectată": "Configure detected boiler",
  "Configurația componentei a fost salvată.": "Component configuration saved.",
  "Configurație neconfirmată: ": "Configuration unconfirmed: ",
  "Denumire componentă": "Component name",
  "Boiler ACM": "DHW cylinder",
  "Treaptă rezistență": "Heater stage",
  "Puffer": "Buffer",
  "Separator hidraulic": "Hydraulic separator",
  "Circulator": "Circulation pump",
  "Vană amestec": "Mixing valve",
  "Vană cu trei căi": "Three-way valve",
  "Rețea electrică": "Electricity grid",
  "Contor": "Meter",
  "Altă componentă": "Other component",
  "Sursă asociată": "Linked source",
  "Zonă asociată": "Linked zone",
  "Cameră asociată": "Linked room",
  "Putere nominală treaptă (kW)": "Stage rated power (kW)",
  "Documentație controler auxiliar": "Auxiliary controller documentation",
  "Opțiuni autorizate · ": "Authorized options · ",
  "Selectează": "Select",
  "Neasociat": "Not linked",
  "Minim documentat · ": "Documented minimum · ",
  "Maxim documentat · ": "Documented maximum · ",
  "Unitate · ": "Unit · ",
  "Mapează numai cererile controlerului documentat. Opțiunile se separă cu |. Limitele trebuie confirmate din manual. Fără relee directe.": "Map only documented controller requests. Separate options with a vertical bar. Confirm manual limits. No direct relays.",
  "Configurare invalidă": "Invalid configuration",
  "Centrală gaz": "Gas boiler",
  "Electric / rezistență": "Electric / heater",
  "Biomasă": "Biomass",
  "Termoficare": "District heating",
  "Hibrid": "Hybrid",
  "Neintegrată": "Unintegrated",
  "Profil": "Profile",
  "Generic · entități HA": "Generic · HA entities",
  "Modul 3DStar": "3DStar module",
  "Asociază un dispozitiv HA (opțional)": "Link an HA device (optional)",
  "Fără asociere · mapare manuală": "No link · manual mapping",
  "Asociază doar un dispozitiv dedicat unei singure surse. Pentru module comune mai multor echipamente folosește maparea manuală.": "Link a device dedicated to one source. Use manual mapping for shared bridges.",
  "Model / monobloc / split": "Model / monobloc / split",
  "Putere nominală (kW)": "Rated power (kW)",
  "Grup cascadă (opțional)": "Cascade group (optional)",
  "Rol cascadă": "Cascade role",
  "Membru": "Member",
  "Principală": "Leader",
  "Strategie declarată (nu comandă)": "Declared strategy (not a command)",
  "Controler principal documentat · opțional": "Documented master controller · optional",
  "Autorizează comenzi explicite ale controlerului": "Authorize explicit controller commands",
  "Documentație / identificare controler": "Controller documentation / identification",
  "Selector strategie cascadă": "Cascade strategy selector",
  "Activare controler cascadă": "Cascade controller enable",
  "Valoare nativă · ": "Native value · ",
  "Configurează doar entități dedicate controlerului de cascadă, conform documentației. Termic Hub nu secvențiază compresoarele.": "Map dedicated documented cascade controller entities only. Termic Hub does not sequence compressors.",
  "Tip rezistență electrică": "Electric heater type",
  "IBH – încălzire auxiliară": "IBH – auxiliary heating",
  "TBH – boiler ACM": "TBH – DHW cylinder",
  "Rezistență externă": "External heater",
  "PDC asociată rezistenței": "Heat pump linked to heater",
  "Independentă": "Independent",
  "Semnal stare reală echipament (opțional)": "Actual equipment activity signal (optional)",
  "Sursă existentă identificată: ": "Existing source identified: ",
  "Posibilă asociere (verifică senzorii): ": "Possible match (check sensors): ",
  "Configurează sursa existentă": "Configure existing source",
  "Deschizi sursa existentă? Modificările nesalvate ale formularului curent se pierd.": "Open existing source? Unsaved changes in this form will be lost.",
  "Autorizează comenzi explicite prin entitățile configurate": "Authorize explicit commands through mapped entities",
  "Curbă": "Curve",
  "Curbă zona 2": "Zone 2 curve",
  "Comandă · ": "Command · ",
  "Agent termic": "Heat transfer fluid",
  "Apă": "Water",
  "Etilenglicol": "Ethylene glycol",
  "Propilenglicol": "Propylene glycol",
  "Alt agent": "Other fluid",
  "Densitate măsurată/declarată (kg/m³)": "Measured/declared density (kg/m³)",
  "Căldură specifică (J/kgK)": "Specific heat (J/kgK)",
  "Tarif electric / kWh": "Electricity tariff / kWh",
  "Tip tarif electric": "Electric tariff type",
  "Fix": "Fixed",
  "Zi / noapte": "Day / night",
  "Dinamic · senzor HA": "Dynamic · HA sensor",
  "Monedă electricitate": "Electricity currency",
  "Început tarif zi": "Day tariff starts",
  "Început tarif noapte": "Night tariff starts",
  "Tarif zi / kWh": "Day price / kWh",
  "Tarif noapte / kWh": "Night price / kWh",
  "Senzor preț electric": "Electricity price sensor",
  "COP / randament scenariu declarat (kWh util / kWh electric)": "Declared scenario COP / efficiency (useful kWh / electric kWh)",
  "Tarif compensare export / kWh (opțional)": "Export compensation / kWh (optional)",
  "Putere electrică suplimentară estimată (W)": "Estimated additional electrical power (W)",
  "Rezervă export (W)": "Export reserve (W)",
  "SOC minim baterie (%)": "Minimum battery SOC (%)",
  "Scenariu opțional: numai când există cerere de încălzire, export măsurat, baterie fără descărcare și avantaj economic. Nu comandă echipamente.": "Optional scenario: heat demand, measured export, no battery discharge and economic benefit required. No equipment control.",
  "Costurile pe intervale sunt calculate numai pentru delte de contor și tarife observate compatibile. Istoricul vechi nu este recalculat.": "Interval costs use only compatible observed meter deltas and tariffs. Old history is not repriced.",
  "Confirm că măsurarea puterii este independentă și completă pentru această sursă": "I confirm independent and complete power measurement for this source",
  "Confirm că măsurarea energiei este independentă și completă pentru această sursă": "I confirm independent and complete energy measurement for this source",
  "Senzor mod real de funcționare": "Actual operating-mode sensor",
  "Stare exactă raportată · ": "Exact reported state · ",
  "Combustibil": "Fuel",
  "Gaz natural": "Natural gas",
  "GPL": "LPG",
  "Unitate tarif": "Billing unit",
  "Litru": "Litre",
  "Kilogram": "Kilogram",
  "Bază energie": "Energy basis",
  "PCS": "HHV",
  "PCI": "LHV",
  "Tarif combustibil": "Fuel price",
  "Factor kWh / unitate (GPL)": "kWh per billing unit (LPG)",
  "Caută entități după nume sau ID": "Search entities by name or ID",
  "Caută entități": "Search entities",
  "Filtrează după dispozitiv HA": "Filter by HA device",
  "Configurează dispozitivul deja asociat · ": "Configure linked device · ",
  "Deschizi sursa existentă?": "Open existing source?",
  "Salvează echipamentul": "Save equipment",
  "Echipament salvat în configurația comună.": "Equipment saved in shared configuration.",
  "Configurația nu a fost salvată: ": "Configuration not saved: ",
  "Repaus": "Idle",
  "Etaj pentru camerele AHS": "Floor for AHS rooms",
  "Distribuitor pentru circuitele AHS": "Manifold for AHS circuits",
  "Se așteaptă date locale.": "Waiting for local data.",
  "Învățarea este oprită sau senzorul este indisponibil.": "Learning is disabled or the sensor is unavailable.",
  "Cum urmărește pompa ținta?": "How closely does the heat pump track its target?",
  "Cât durează degivrarea?": "How long does defrost take?",
  "Cu cât scade turul?": "How much does the supply temperature drop?",
  "Când revine turul?": "When does the supply temperature recover?",
  "Învățarea este în pauză; istoricul este păstrat.": "Learning is paused; history is retained.",
  "Senzorul de învățare este indisponibil.": "The learning sensor is unavailable.",
  "Așteptăm primele observații.": "Waiting for initial observations.",
  "Stare învățare": "Learning status",
  "Diagnostic motor": "Engine diagnostics",
  "Observare parțială": "Partial observations",
  "Unele analize nu sunt disponibile; verifică Expert.": "Some analyses are unavailable; check Expert mode.",
  "Erori motor": "Engine errors",
  "Analiza surselor de căldură": "Heating source analysis",
  "Observații privind Hyundai, Ariston, degivrări și comutări.": "Observations for Hyundai, Ariston, defrost and switching.",
  "Pentru recomandări de reglaj, deschide tabul Termoreglare.": "For adjustment advice, open the Thermal regulation tab.",
  "OBSERVAȚII SURSE": "SOURCE OBSERVATIONS",
  "Ce ai de făcut: ": "Next step: ",
  "Integrarea doar recomandă. Nu schimbă singură reglajele.": "The integration provides advice only. It does not change settings by itself.",
  "Pompa de căldură încălzește": "Heat pump is heating",
  "Centrala încălzește": "Boiler is heating",
  "Pompa se degivrează": "Heat pump is defrosting",
  "Sursele sunt în repaus": "Sources are idle",
  "Sistemul este în tranziție": "System is switching",
  "Sursa nu poate fi confirmată": "Source cannot be confirmed",
  "Sistemul nu este în încălzire": "System is not heating",
  "Cum funcționează încălzirea": "Heating operation",
  "Starea curentă se actualizează": "Current status is updating",
  "Apa trimisă spre instalație este aproape de temperatura cerută.": "Supply water is close to its target temperature.",
  "Temperatura apei este momentan sub cea cerută; o singură citire nu dovedește o limitare de putere.": "Water temperature is currently below target; one reading does not establish a capacity limit.",
  "Există o abatere momentană față de ținta apei.": "There is a temporary deviation from the water temperature target.",
  "Afară": "Outdoor",
  "Tur real": "Actual supply",
  "Performanța surselor · 24 h": "Source performance · 24 h",
  "Date observate direct. Recomandările de echilibrare și tur se găsesc în Termoreglare.": "Direct observations. Balancing and supply temperature advice is in Thermal regulation.",
  "Degivrări": "Defrost cycles",
  "Comutări AHS": "AHS switches",
  "Durată mediană degivrare: ": "Median defrost duration: ",
  "Vezi datele tehnice în Expert": "View technical data in Expert mode",
  "Calitatea datelor · 24 h": "Data quality · 24 h",
  "Acoperirea reprezintă numărul minutelor cu citire, nu procentul de senzori corecți.": "Coverage is based on minutes with readings, not the percentage of valid sensors.",
  "Sursă neconfirmată": "Unconfirmed source",
  "Tranziție": "Transition",
  "Valabilitatea semnalelor": "Signal validity",
  "Vârsta ultimei raportări, nu vârsta valorii în sine.": "Age of the last report, not of the value itself.",
  "Valoare păstrată · nu este o raportare nouă": "Held value · not a new report",
  "Lipsă / expirat": "Missing / stale",
  "Referințe tehnice Hyundai": "Hyundai technical references",
  "Model de referință": "Reference model",
  "Debit fluxostat orientativ": "Indicative flow switch range",
  "Înălțime pompă maximă": "Maximum pump head",
  "Echivalent apă pură": "Pure-water equivalent",
  "Debitul raportat este în afara intervalului orientativ. Nu înseamnă automat defect; verifică măsurarea și condițiile hidraulice.": "Reported flow is outside the indicative range. This does not establish a fault; check measurement and hydraulic conditions.",
  "Fișă tehnică publică": "Public technical datasheet",
  "Referință hidraulică": "Hydraulic reference",
  "Observații anterioare și context": "Previous observations and context",
  "Aceste observații nu autorizează modificarea turului. Recomandarea curentă este exclusiv în tabul Termoreglare.": "These observations do not authorize a supply temperature change. Current advice is only in Thermal regulation.",
  "Recomandările active sunt prezentate exclusiv în ThermelYVO.": "Active advice is shown only in Thermal regulation.",
  "Hyundai · încălzire": "Hyundai · heating",
  "Medii ale citirilor disponibile în regim activ; consumul măsurat este parțial dacă există lacune.": "Averages of available readings while active; measured consumption is partial if gaps exist.",
  "Abatere tur": "Supply deviation",
  "Putere termică raportată": "Reported thermal power",
  "Energie produsă observată": "Observed heat production",
  "Ariston · încălzire": "Ariston · heating",
  "Gazul și energia electrică provin din contoarele raportate; nu reprezintă căldura livrată.": "Gas and electricity are from reported meters; they are not delivered heat.",
  "Gaz observat": "Observed gas",
  "Electricitate observată": "Observed electricity",
  "Degivrări · 24 h": "Defrost cycles · 24 h",
  "Cicluri noi": "New cycles",
  "Durată mediană": "Median duration",
  "Scădere tur": "Supply temperature drop",
  "Cicluri din modelul vechi": "Legacy model cycles",
  "AHS · comutări observate": "AHS · observed switching",
  "Întârzierea se măsoară de la schimbarea cererii AHS până la confirmarea sursei, nu de la apăsarea butonului.": "Delay is measured from the AHS request change to source confirmation, not the button press.",
  "Comutări urmărite": "Tracked switches",
  "Întârziere mediană": "Median delay",
  "Date lipsă sau respinse per indicator": "Missing or rejected data by metric",
  "O citire poate avea mai multe câmpuri lipsă. Contoarele resetate nu sunt transformate în consum negativ.": "A reading may have multiple missing fields. Meter resets are not converted into negative consumption.",
  "Țintă Hyundai": "Hyundai target",
  "Frecvență": "Frequency",
  "Țintă Ariston": "Ariston target",
  "Sursă necunoscută": "Unknown source",
  "Flacără necunoscută": "Unknown flame state",
  "Evoluție termică · noul model": "Thermal trend · new model",
  "Medii pe 15 minute, fără a uni puncte lipsă.": "15-minute averages without connecting missing points.",
  "Ultima citire: ": "Last reading: ",
  "Așteptăm date.": "Waiting for data.",
  "Ultimele ": "Last ",
  " ore · punct la 15 minute · °C": " hours · 15-minute points · °C",
  "Se așteaptă primele temperaturi valide.": "Waiting for the first valid temperatures.",
  "Consum Hyundai": "Hyundai consumption",
  "Gaz Ariston": "Ariston gas",
  "Citiri": "Readings",
  "Acoperire": "Coverage",
  "Valid": "Valid",
  "ΔT orientativ": "Indicative ΔT",
  "ΔT observat": "Observed ΔT",
  "kW termici": "kW thermal",
  "kW electrici": "kW electric",
  "COP pe intervale pereche": "COP over paired intervals",
  "Revenire": "Recovery",
  "Exterior": "Outdoor",
  "Interior": "Indoor",
  "Tur Hyundai": "Hyundai supply",
  "Retur Hyundai": "Hyundai return",
  "Tur Ariston": "Ariston supply",
  "Retur Ariston": "Ariston return",
  "Citiri Modbus incomplete sau prea vechi. Aștept raportări noi.": "Incomplete or stale Modbus readings. Waiting for new reports.",
  "Repere nominale și interval orientativ de fluxostat, nu limite de capacitate instantanee. Confirmă modelul fizic; nu se comandă circulatorul.": "Rated reference values and indicative flow switch range, not instantaneous capacity limits. Confirm the physical model; the circulation pump is not controlled.",
  "Echivalent apă pură, nu putere termică validată pentru amestec cu antigel.": "Pure-water equivalent, not validated thermal power for an antifreeze mixture.",
  "Hyundai R32 monobloc 6 kW (referință condiționată de model)": "Hyundai R32 monobloc 6 kW (model-dependent reference)",
  "Sistemul este în așteptare sau tranziție": "System is waiting or switching",
  "Sistemul nu este în modul Încălzire": "System is not in heating mode",
  "Jurnal termic": "Thermal journal",
  "Consum observat în ultimele 24 h. Datele incomplete nu sunt totaluri zilnice.": "Observed consumption over the last 24 h. Incomplete data is not a daily total.",
  "Hyundai · electricitate": "Hyundai · electricity",
  "Ariston · gaz": "Ariston · gas",
  "Ariston · electricitate": "Ariston · electricity",
  "Acoperire citiri": "Reading coverage",
  "Costul estimat se calculează cu tariful introdus de tine. Nu schimbă setările echipamentelor.": "Estimated cost uses the tariff you enter. It does not change equipment settings.",
  "Electricitate (lei/kWh)": "Electricity (RON/kWh)",
  "Gaz (lei/kWh)": "Gas (RON/kWh)",
  "Conversie GPL (kWh/litru)": "LPG conversion (kWh/litre)",
  "Tarif combustibil din catalog (": "Catalog fuel tariff (",
  "GPL (lei/litru)": "LPG (RON/litre)",
  "Gaz natural (lei/kWh)": "Natural gas (RON/kWh)",
  "Echivalent GPL: ": "LPG equivalent: ",
  "Combustibil Ariston: ": "Ariston fuel: ",
  "Electricitate Ariston: ": "Ariston electricity: ",
  "Introdu tarifele pentru estimare.": "Enter tariffs for an estimate.",
  "Tariful combustibilului este preluat din catalogul comun; editează-l acolo.": "The fuel tariff comes from the shared catalog; edit it there.",
  "Tariful din acest formular este o estimare temporară. Configurează centrala și combustibilul în catalogul comun pentru salvare.": "The tariff in this form is a temporary estimate. Configure the boiler and fuel in the shared catalog to save it.",
  "Configurare echipamente și tarife": "Equipment and tariff configuration",
  "Selectează contorul care reprezintă energia consumată de pompa de căldură. Configurarea senzorilor interiori rămâne disponibilă în Parametri.": "Select the meter representing heat pump energy consumption. Indoor sensor configuration remains available in Parameters.",
  "Evenimente observate de algoritmul local. Nu reprezintă jurnalul complet Home Assistant.": "Events observed by the local algorithm. This is not the complete Home Assistant log.",
  "Niciun eveniment nou înregistrat.": "No new events recorded.",
  "Degivrare · ": "Defrost · ",
  "Comutare spre ": "Switch to ",
  "Ultima comandă AHS": "Last AHS command",
  "Citiri în 24 h": "Readings in 24 h",
  "Ultima citire": "Last reading",
  "Analiză Expert": "Expert analysis",
  "Diagnostic Hyundai": "Hyundai diagnostics",
  "Diagnostic Ariston": "Ariston diagnostics",
  "Interfață": "Interface",
  "Integrare": "Integration",
  "Control hibrid Hyundai și Ariston. ThermelYVO recomandă; numai comenzile explicite din Surse de căldură comandă echipamentele.": "Hyundai and Ariston hybrid control. Thermal regulation provides advice; only explicit commands in Heating sources control equipment.",
  "Versiuni și modificări": "Versions and changes"
});
const serviceSettings = new Map(catalog.filter(item => item.range).map(item => [item.key, item]));
const normalize = text => String(text).normalize("NFD").replace(/[\u0300-\u036f]/g,"").toLowerCase();
const aligned = (value, base, step) => Math.abs((value-base)/step-Math.round((value-base)/step)) < 0.000001;
for (const item of serviceSettings.values()) fields[item.key] = [item.domain, item.key];

async function bounded(fn,ms,message){
  let timer;
  try{return await Promise.race([Promise.resolve().then(fn),new Promise((_,reject)=>{timer=setTimeout(()=>reject(Error(message)),ms);})]);}
  finally{clearTimeout(timer);}
}
function validTarget(value,lo=5,hi=70){
  return Number.isFinite(value)&&Number.isFinite(lo)&&Number.isFinite(hi)&&lo<=hi&&value>=lo&&value<=hi&&value!==255?value:null;
}
function activityIcon(defrost,compressor,ahs){
  if(defrost==="on")return "defrost";
  if(defrost!=="off")return "unknown";
  if(compressor==="on")return "compressor";
  if(compressor==="off"&&ahs==="on")return "flame";
  return compressor==="off"&&ahs==="off"?"idle":"unknown";
}
function snapDial(value,lo,hi,step){
  return Number(Math.max(lo,Math.min(lo+Math.floor((hi-lo)/step+1e-8)*step,lo+Math.round((value-lo)/step)*step)).toFixed(6));
}
function planAhs(mode, outside, threshold, oldMin, oldAhs) {
  if (![outside,threshold,oldMin,oldAhs].every(Number.isFinite)) throw Error("Date AHS indisponibile.");
  if (!Number.isInteger(threshold)||threshold< -15||threshold>10) throw Error("Prag AHS permis: −15…+10 °C.");
  if (!["weather","gas","pdc"].includes(mode)) throw Error("Mod necunoscut.");
  if (mode==="gas" && outside>=10) throw Error("Peste sau la +10 °C, registrul AHS nu permite forțarea centralei. Nu se trimit comenzi.");
  if (mode==="pdc" && outside<=-15) throw Error("Sub sau la −15 °C, forțarea PDC nu este garantată. Nu se trimit comenzi.");
  const target=mode==="weather"?threshold:mode==="gas"?10:-15;
  const ops=[];
  // Follow the field-tested YAML register order.
  const entries=target>oldMin?[["ambient_temperature_trigger_for_ahs",oldAhs],["t4hmin",oldMin]]:[["t4hmin",oldMin],["ambient_temperature_trigger_for_ahs",oldAhs]];
  for(const [key,old] of entries) if(old!==target)ops.push({key,value:target});
  return ops;
}

class HyundaiPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({mode:"open"});
    this.shadowRoot.innerHTML = `<style>
    :host{display:block;height:100%;overflow:auto;background:var(--primary-background-color);color:var(--primary-text-color);font-family:var(--paper-font-body1_-_font-family,system-ui)}
    main{max-width:760px;margin:auto;padding:20px 16px 76px}header,.row,.foot{display:flex;align-items:center;gap:12px}
    h1{font-size:24px;margin:0}h2{font-size:17px;margin:24px 0 10px}.surface,dialog{background:var(--card-background-color,white);border:1px solid var(--divider-color,#bbb);border-radius:16px}
    .surface{padding:16px}.source{font-size:19px;font-weight:650;margin-bottom:7px}.muted,small{color:var(--secondary-text-color)}.grid{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin-top:12px}.tile{padding:14px}.tile strong{display:block;margin-top:7px;font-size:23px}
    .row{justify-content:space-between;min-height:54px}.row+.row{border-top:1px solid var(--divider-color,#ddd)}button,select,input{font:inherit;color:inherit}button{border:0;border-radius:10px;padding:10px 12px;color:var(--primary-color,#05769a);background:var(--secondary-background-color,#eee);cursor:pointer}button:disabled{opacity:.55;cursor:default}
    #curve9-config{padding:10px;min-width:0}#curve9-config label{display:block;margin:7px 0}#curve9-config .curve9-reference{display:flex;align-items:center;gap:8px;font-size:.86rem}#curve9-config input[type=checkbox]{width:18px;height:18px;min-height:18px;accent-color:#85c9db;flex:none}#curve9-config input[type=range]{width:100%;padding:0;accent-color:#fac381;min-height:26px}.curve9-readout{display:grid;gap:5px;padding:8px 10px;border:1px solid #42636d;border-radius:10px}.curve9-readout>div{display:flex;justify-content:space-between;align-items:center;gap:8px;font-size:.88rem}.curve9-readout strong{font-variant-numeric:tabular-nums;font-size:1.04rem}#editor:has(#curve9-config){max-width:min(500px,calc(100vw - 24px));padding:14px;max-height:calc(100dvh - 30px);margin:auto}dialog{color:inherit;max-width:min(360px,85vw);width:100%;padding:20px}dialog h2{margin-top:0}dialog::backdrop{background:#0007}input,select{box-sizing:border-box;width:100%;padding:10px;background:var(--card-background-color,white);border:1px solid var(--divider-color,#888);border-radius:7px}.foot{justify-content:flex-end;margin-top:16px}#status{min-height:1.4em} @media(max-width:500px){.grid{grid-template-columns:repeat(2,1fr)}}
    nav{display:flex;gap:4px;margin:18px 0;background:var(--secondary-background-color,#eee);border-radius:12px;padding:4px}nav button{flex:1;background:transparent;color:inherit}nav button[aria-pressed=true]{background:var(--card-background-color,white);font-weight:650}summary{cursor:pointer;padding:14px 0;font-weight:650}details{margin:8px 0}details.surface{padding:0 12px}.item-text{flex:1;min-width:0;overflow-wrap:anywhere;padding:8px 0}.item-text small{display:block}.row button{flex-shrink:0}.reading{max-width:45%;overflow-wrap:anywhere;text-align:right}.catalog input{margin:6px 0 12px}.curve-line{font-variant-numeric:tabular-nums;padding-bottom:12px}#status:empty{display:none}.tile button{font:inherit;color:inherit;background:transparent;padding:0;text-align:left;width:100%}.tile button:focus-visible{outline:2px solid var(--primary-color)}[hidden]{display:none!important}
    .controls .row{padding-block:5px}.controls small{display:block;font-size:.81rem;line-height:1.35;margin-top:3px}.filter{display:flex;align-items:center;gap:8px;margin:6px 0 12px}.filter input{width:auto;margin:0}#preview{font-weight:600}dialog p{line-height:1.4}dialog{max-height:85vh;overflow:auto;box-sizing:border-box}
    .console{--accent:#fac381;background:radial-gradient(ellipse at top,#344247,#15232a 75%);color:#eff7f4;padding:18px;border-radius:22px;margin-top:16px}.console small{color:#c0cfd1}.console[data-phase="defrost"]{--accent:#90d3fa}.console[data-phase="ahs"]{--accent:#d9b6ff}.console header{justify-content:space-between}.dial{width:152px;height:152px;border-radius:50%;border:4px solid #51636a;border-top-color:var(--accent);border-right-color:var(--accent);margin:14px auto;display:grid;align-content:center;justify-items:center;gap:4px}.dial strong{font-size:35px;font-variant-numeric:tabular-nums}.console .source{display:block;color:var(--accent);background:transparent;padding:0;text-align:left}.console .grid{grid-template-columns:repeat(3,minmax(0,1fr));border-top:1px solid #506066;padding-top:10px;gap:4px}.console .tile{border:0;background:transparent;padding:4px;box-shadow:none}.console .tile strong{font-size:19px}.console .tile button{color:inherit}.console .tile:first-child{display:none}.console[data-secondary="true"] .tile:first-child{display:block}.console[data-secondary="true"] .tile:nth-child(2){display:none}.graph{display:block;width:100%;height:145px}.periods{display:flex;gap:6px;flex-wrap:wrap}.periods button[aria-pressed=true]{font-weight:bold;outline:1px solid currentColor}.key{display:inline-block;margin:4px 14px 0 0}.key::before{content:"";display:inline-block;width:16px;height:3px;margin:0 6px 3px 0;background:var(--ink)}.insights p{line-height:1.55}.insights h3{margin-bottom:3px;font-size:1rem}.insights section{margin:12px 0}nav{flex-wrap:wrap}nav button{padding-inline:6px}.console button:focus-visible{outline:2px solid white}
    #status:not(:empty){position:sticky;bottom:8px;z-index:5;background:var(--card-background-color,#fff);border:1px solid var(--divider-color,#888);border-radius:12px;padding:12px;box-shadow:0 3px 14px #0002;overflow-wrap:anywhere}#ahs-card select{min-height:44px}#ahs-card button{min-height:44px;width:100%}.console .row{flex-wrap:wrap;gap:6px}.console .row button{min-height:44px;flex:1;white-space:normal}.console .dial[aria-disabled=true]{cursor:default}.console .dial[aria-disabled=false],.boiler .dial:enabled{outline:2px solid #ffffff38;outline-offset:3px}#house{margin-bottom:18px}#house h2{margin-top:0}#house-list .row>span{min-width:0;overflow-wrap:anywhere;flex:1}.boiler{--accent:#f3a979}.boiler .grid .tile:first-child{display:block}.boiler .dial{color:inherit;background:transparent;padding:0}.dial[role=button]{cursor:pointer}.console .row button{color:#eef8f7;background:#40545c}.console .row button:disabled{opacity:.55}.console .dial:disabled{opacity:1;cursor:default}#ahs-card h2{margin-bottom:6px}#ahs-note{font-size:.85rem}#boiler-settings-list .row{gap:8px}#boiler-settings-list button{white-space:normal;text-align:right}#hub h2{margin-top:18px}.source-map{display:grid;grid-template-columns:1fr 48px 1fr;align-items:center;margin:10px 0 14px;gap:6px}.source-node{display:grid;justify-items:center;gap:4px;padding:12px 4px;border:1px solid var(--divider-color,#888);border-radius:14px;min-width:0}.source-node svg{width:34px;height:34px}.source-node[data-active=true]{border:2px solid #45a875;color:var(--primary-text-color);box-shadow:inset 0 0 0 1px #45a87533}.source-node small{font-size:.72rem;text-align:center}.source-link{text-align:center}.source-link span{font-size:25px}.source-link small{display:block}.mode-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:7px}.mode-grid button{padding:9px 3px!important;display:grid;justify-items:center;gap:4px;color:var(--primary-text-color);font-size:.8rem;border:1px solid var(--divider-color,#999)}.mode-grid button span{font-size:25px}.mode-grid button small{font-size:.72rem}.mode-grid button[aria-pressed=true]{border:2px solid var(--primary-color,#05769a);background:var(--secondary-background-color)}#ahs-progress:not(:empty){border-left:3px solid var(--primary-color);padding:8px;margin-top:8px;font-size:.85rem}#ahs-state{font-size:.82rem;margin:5px 0}.target-caption{font-size:.8rem;text-align:center;margin:6px 0;color:#d4e4e6}
    .console{position:relative;padding:16px;background:radial-gradient(ellipse at top,#344247,#15232a 75%)}.equipment-indicator{position:absolute;left:16px;top:58px;color:#fac381;display:flex;align-items:center;gap:4px;min-height:32px}.equipment-indicator svg{width:30px;height:30px;display:block}.equipment-indicator[data-state=off]{color:#8f9ca0}.equipment-indicator[data-state=unknown]{color:#8f9ca0;opacity:.65}.equipment-indicator[data-state=on]{color:#fac381}.equipment-indicator span[hidden]{display:none}.inline-state{display:block;text-align:right;font-size:.72rem;min-height:14px}.dial{position:relative;box-sizing:border-box;width:min(192px,66vw);height:auto;aspect-ratio:1;border:0!important;outline:0!important;isolation:isolate;gap:3px;margin:12px auto}.dial-ring{position:absolute;inset:0;width:100%;height:100%;z-index:-1;overflow:visible}.ring-track,.ring-value{fill:none;stroke-width:6;stroke-linecap:round}.ring-track{stroke:#51636a}.ring-value{stroke:#fac381}.ring-handle{fill:#fac381;stroke:white;stroke-width:2.5}.dial[data-editable=true]{cursor:grab;touch-action:none}.dial[data-editable=true]:active{cursor:grabbing}.dial[data-editable=true]:focus-visible{outline:2px solid #fac381!important;outline-offset:3px}.dial .ring-handle[hidden]{display:none}.dial strong{font-size:34px}.dial small{font-size:.77rem;max-width:70%;text-align:center}.console .tile:first-child{display:none}.console .tile:nth-child(2){display:block!important}.boiler .grid .tile:first-child{display:block}.console .grid{gap:9px 5px}.console .tile strong{font-size:18px}.console .tile small{font-size:.73rem}.integrated-ahs{border-top:1px solid #506066;padding-top:12px;margin-top:12px}.integrated-ahs #ahs-state{display:block;font-size:.72rem;line-height:1.35;color:#c0cfd1;margin:0 0 9px}.integrated-ahs .mode-grid button{color:#eef8f7;background:#40545c;border:1px solid #53666e;min-height:55px;gap:2px;font-size:.8rem;padding:6px 2px!important}.integrated-ahs .mode-grid button span{font-size:20px}.integrated-ahs .mode-grid button[aria-pressed=true]{color:#fac381;background:#fac38116;border:2px solid #fac381}.integrated-ahs .mode-grid button small{color:inherit}.integrated-ahs #ahs-progress:empty,.integrated-ahs #ahs-note:empty{display:none}.integrated-ahs #ahs-progress{font-size:.75rem;margin-top:7px;padding:5px 8px;border-color:#fac381}.integrated-ahs #ahs-note{display:block;font-size:.72rem;margin-top:6px}.console .row button{font-size:.84rem;padding:8px}.console .target-caption{font-size:.75rem}.console .source{font-size:19px}#ahs-confirm-apply{background:var(--primary-color,#05769a);color:white}#status{pointer-events:none}
    
    .uniform-controls{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}.uniform-control{display:flex;align-items:center;text-align:left;gap:7px;width:100%;min-height:64px;border:1px solid #53666e;background:#40545c;color:#eef8f7;padding:8px!important}.uniform-control .control-icon{color:#fac381;font-size:23px;flex-shrink:0}.control-label{flex:1;min-width:0;font-size:.73rem;line-height:1.3}.control-label strong{display:block;color:#fac381;font-size:.84rem;margin-top:3px;overflow-wrap:anywhere}.chevron{color:#c0cfd1;font-size:19px}.choice-sheet{position:fixed;inset:auto 0 0;margin:0 auto;width:min(100%,520px);max-width:100%;border-radius:24px 24px 0 0;padding:20px 16px max(24px,env(safe-area-inset-bottom));box-shadow:0 -8px 36px #0003}.choice-sheet header{justify-content:space-between;margin-bottom:12px}.choice-sheet header h2{margin:0}.choice-sheet header button{font-size:22px;min-width:44px}.choice-item{display:flex;align-items:center;text-align:left;width:100%;min-height:64px;gap:12px;margin:6px 0;color:var(--primary-text-color);background:var(--secondary-background-color);border:1px solid var(--divider-color,#aaa)}.choice-item[aria-pressed=true]{border:2px solid #fac381}.choice-item .choice-icon{font-size:25px;min-width:30px;text-align:center}.choice-item span:nth-child(2){flex:1}.choice-item small{display:block;margin-top:3px}.choice-sheet #choice-help{display:block;margin-top:10px;font-size:.78rem}#ahs-confirm-apply{background:#fac381;color:#17262e;font-weight:650}#details[data-activity=defrost]{color:#90d3fa}#details[data-activity=flame]{color:#f3a979}#details[data-activity=unknown]{color:#aab8bc}#details[data-activity=defrost] svg{width:34px;height:34px}.target-caption:empty{display:none}
    .update-entry{display:flex;align-items:center;gap:12px;margin-bottom:12px}.update-entry img{border-radius:11px;flex-shrink:0}.update-entry>div{flex:1;min-width:0}.update-entry small{display:block;margin-top:3px;font-size:.78rem}.update-entry a{display:flex;gap:5px;align-items:center;min-height:44px;padding:0 12px;border-radius:10px;background:var(--primary-color,#05769a);color:white;text-decoration:none;font-weight:650;flex-shrink:0}.update-entry a:focus-visible{outline:2px solid currentColor;outline-offset:3px}.update-entry a span{font-size:20px}#legacy-controls[hidden],#choice-threshold[hidden]{display:none!important}#choice-threshold{padding:10px 12px;margin:0 0 12px;border:1px solid var(--divider-color,#aaa);border-radius:12px}#choice-threshold label{display:block;font-weight:600}#choice-threshold input{width:100%;margin:7px 0;box-sizing:border-box}#choice-threshold small{display:block;font-size:.75rem}.learn-tabs{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin:12px 0 16px}.learn-tabs button{min-height:44px;border:1px solid var(--divider-color,#aaa);border-radius:12px}.learn-tabs button[aria-pressed=true]{background:#182d36;color:#fac381;border-color:#182d36;font-weight:650}#learn-user[hidden],#learn-expert[hidden]{display:none!important}.learn-card{background:linear-gradient(135deg,#2c4149,#182d36);color:#eff7f4;padding:16px;border-radius:20px;margin:10px 0}.learn-card h3{margin:0 0 10px;color:#fac381;font-size:1.04rem}.learn-card p{margin:8px 0;line-height:1.45}.learn-card small{color:#c0cfd1}.learn-metrics-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;margin-top:8px}.learn-metrics-grid div{background:#ffffff09;border-radius:10px;padding:9px;min-width:0}.learn-metrics-grid strong{display:block;font-size:1.08rem;margin-top:4px;overflow-wrap:anywhere}.learn-track{height:8px;border-radius:8px;background:#ffffff25;overflow:hidden;margin:12px 0}.learn-track span{height:100%;display:block;background:#90d3fa}.learn-card ul{padding-left:20px}.learn-card li{margin:8px 0}.learn-card .reason{display:flex;justify-content:space-between;gap:10px;font-size:.81rem;padding:5px 0}.learn-card .reason span:first-child{overflow-wrap:anywhere}.learn-card .reason strong{flex-shrink:0}
:host{background:radial-gradient(ellipse at 50% 0,#173740 0,#0a242d 42%,#081d26 100%);color:#eff7f4;--card-background-color:#15333d;--primary-text-color:#eff7f4;--secondary-text-color:#a9bfc4;--secondary-background-color:#24434d;--divider-color:#42636d;--primary-color:#fac381}
main{padding:18px 12px 52px;box-sizing:border-box}main>header{gap:16px;padding:0 6px}main>header h1{font-size:clamp(23px,5.9vw,30px);letter-spacing:-.4px}#menu{color:#fac381;background:none;font-size:23px;padding:6px;min-width:38px}nav{background:transparent;border-radius:0;border-bottom:1px solid #41616a;padding:0;margin:12px 0 16px;gap:0}nav button{color:#a7bac0;border-radius:0;border-bottom:3px solid transparent;padding:12px 4px}nav button[aria-pressed=true]{background:none;color:#fac381;border-bottom-color:#fac381;font-weight:700}#sub-back{color:#fac381;background:none;margin:0 0 8px;padding:4px 0;min-height:36px}
.ui-icon{width:24px;height:24px;flex-shrink:0;color:#fac381;vertical-align:middle}.section-title{display:flex;align-items:center;gap:9px;font-size:19px;margin:17px 0 10px;color:#eff7f4}.section-title .ui-icon{width:25px;height:25px}
#hub .update-entry,.device-card,.visual-tile{background:radial-gradient(ellipse at 15% 0,#294b55,#102e39 75%);border:1px solid #43636d;border-radius:16px;box-shadow:inset 0 1px 0 #ffffff09,0 6px 16px #0002}
#hub .update-entry{min-height:76px;padding:12px 10px;gap:10px;position:relative;overflow:hidden;background:radial-gradient(ellipse at 70% 0,#34535b,#102e39 70%)}#hub .update-entry img{width:48px;height:48px;border:1px solid #fac38180;border-radius:12px;object-fit:contain}#hub .update-entry strong{font-size:18px}#hub .update-entry small{color:#a9bfc4}#hub .update-entry a{color:#09232c;background:linear-gradient(180deg,#ffd59a,#efac5d);border-radius:24px;font-size:14px;min-height:38px;padding:0 12px;box-shadow:0 5px 16px #0004}#hub .update-entry a .ui-icon{width:18px;height:18px;color:inherit}
.device-card{display:grid;grid-template-columns:30% minmax(0,1fr);align-items:center;gap:10px;padding:10px;margin-bottom:10px;min-height:92px}.device-picture{border-right:1px solid #62808a66;padding-right:8px;display:grid;place-items:center;overflow:hidden}.device-picture img{width:100%;height:auto;max-height:88px;object-fit:contain;border-radius:8px;mix-blend-mode:lighten}.device-content{min-width:0}.device-content h3{margin:0 0 10px;font-size:clamp(13px,3.8vw,18px);line-height:1.2}.device-actions{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:7px}.device-actions button{display:flex;align-items:center;justify-content:center;gap:4px;background:linear-gradient(135deg,#3b5961,#1d3b45);border:1px solid #69848c;color:#f0f7f6;font-size:clamp(10px,2.9vw,13px);padding:7px 3px;min-height:40px;border-radius:10px;white-space:nowrap}.device-actions .ui-icon{width:17px;height:17px}.device-actions b{font-weight:400;font-size:16px}.visual-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:9px}.visual-tile{position:relative;min-height:96px;display:flex;flex-direction:column;justify-content:space-between;align-items:flex-start;padding:11px 9px;color:#eef8f7;text-align:left;overflow:hidden}.visual-tile::after{content:"";position:absolute;inset:auto -12% -25% -12%;height:55%;background:#c9a76b0c;transform:rotate(-9deg);pointer-events:none}.visual-tile .ui-icon{width:42px;height:34px;margin:0 auto 8px}.visual-tile span{font-size:clamp(11px,3vw,15px);font-weight:600;line-height:1.25;padding-right:9px;overflow-wrap:anywhere}.visual-tile b{position:absolute;bottom:10px;right:7px;font-size:19px;font-weight:400}.visual-tile:focus-visible,.device-actions button:focus-visible{outline:2px solid #fac381}
#extra-page .surface,.catalog .surface,#boiler-settings-list{background:linear-gradient(150deg,#24434d,#122e38);border-color:#42636d}.catalog .category-summary{color:#fac381;list-style:none;padding:14px 0}.catalog .category-summary::before{content:"◇";margin-right:9px}.catalog .category-summary::after{content:"›";float:right}.catalog details[open] .category-summary::after{transform:rotate(90deg)}.catalog .row .item-text,#boiler-settings-list .item-text{font-size:.88rem}.catalog .item-text small{font-size:.72rem}.catalog .reading,#boiler-settings-list button{background:#35535d;border-radius:8px;padding:7px;color:#fac381}.catalog details:not([open]){background:linear-gradient(120deg,#294b55,#102e39)}.tariff-form{display:grid;gap:8px;margin:12px 0}.tariff-form input{margin-top:5px}.cost-total{color:#fac381;font-weight:650}#extra-body button{margin:5px 4px 5px 0}#extra-body a{color:#fac381}#extra-body strong{text-align:right;font-size:.88rem}
.insights .learn-tabs{position:sticky;top:0;z-index:4;background:#0d2933;padding:6px 0;box-shadow:0 5px 10px #0003}.learn-tabs button{color:#b5cbd0}.learn-tabs button[aria-pressed=true]{background:#36515a;border:1px solid #fac381;color:#fac381}.learn-card{border:1px solid #42636d;box-shadow:0 5px 15px #0002}.learn-card h3{font-size:1.08rem}.learn-metrics-grid strong{font-size:1.17rem;color:#eff7f4}.expert-fold{border:1px solid #42636d;background:linear-gradient(120deg,#294b55,#102e39);border-radius:14px;padding:0 12px;margin:8px 0}.expert-fold summary{list-style:none;color:#fac381}.expert-fold summary::before{content:"◇";margin-right:10px}.expert-fold summary::after{content:"›";float:right}.expert-fold[open] summary::after{transform:rotate(90deg)}.expert-fold .learn-card{border:0;box-shadow:none;background:transparent;padding:0 0 12px;margin:0}.expert-fold .learn-card h3{display:none}.insights>div>details>summary{color:#a9bfc4}.status-card{border-left:3px solid #fac381}#freq{white-space:nowrap;font-size:clamp(11px,3.5vw,19px);font-variant-numeric:tabular-nums;letter-spacing:-.25px}
    .learn-decision{border-left:4px solid #90d3fa}.learn-decision[data-tone=warning]{border-left-color:#fac381}.learn-decision[data-tone=action]{border-left-color:#fac381}.learn-decision[data-tone=good]{border-left-color:#88d3ae}.learn-decision h3{font-size:1.32rem;line-height:1.24;color:#eff7f4}.learn-decision .decision-label{display:block;color:#b9d1d6;font-size:.73rem;font-weight:650;letter-spacing:.04em;margin-bottom:8px}.learn-decision .next-step{padding:10px 0 0;border-top:1px solid #ffffff30;margin-top:12px}.learn-decision .next-step strong{color:#fac381}.learn-room-row{padding:10px 0;border-bottom:1px solid #ffffff25}.learn-room-row:last-child{border-bottom:0}.learn-room-head{display:flex;justify-content:space-between;align-items:flex-start;gap:8px}.learn-room-head strong{overflow-wrap:anywhere;min-width:0}.learn-room-head b{white-space:nowrap;font-variant-numeric:tabular-nums}.learn-room-sub{display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;font-size:.8rem;margin-top:5px;color:#c0cfd1}.learn-room-row[data-tone=cold] .learn-room-head b{color:#90d3fa}.learn-room-row[data-tone=warm] .learn-room-head b{color:#fac381}.learn-room-row[data-tone=good] .learn-room-head b{color:#88d3ae}.learn-check{display:flex;justify-content:space-between;align-items:flex-start;gap:10px;padding:8px 0;border-bottom:1px solid #ffffff20;font-size:.87rem}.learn-check:last-child{border:0}.learn-check strong{white-space:nowrap;font-size:.76rem;color:#c0cfd1}.learn-check[data-done=true] strong{color:#88d3ae}.learn-progress-label{display:flex;justify-content:space-between;gap:8px;font-size:.85rem;color:#c0cfd1;margin-top:10px}.learn-card .learn-text-btn{min-height:44px;width:100%;margin-top:10px;background:#ffffff0b;color:#fac381;border:1px solid #6e8d95;border-radius:10px;font-weight:650}.learn-subtle{font-size:.8rem;color:#c0cfd1}
@media(min-width:650px){main{padding:24px}.device-card{grid-template-columns:27% minmax(0,1fr);min-height:125px}.device-picture img{max-height:115px}.visual-tile{min-height:125px}}
@media(max-width:345px){.device-card{grid-template-columns:25% minmax(0,1fr);gap:7px;padding:8px}.device-actions b{display:none}.visual-grid{gap:5px}.visual-tile{padding:8px 5px}.visual-tile span{font-size:11px}}
#refresh-equipment{flex:none;padding:0;width:40px;min-height:44px;background:transparent;color:#fac381;border:0;font-size:26px}#refresh-equipment[hidden]{display:none!important}#refresh-equipment span{display:inline-block}#refresh-equipment[aria-busy=true] span{animation:equipment-spin 1s linear infinite}@keyframes equipment-spin{to{transform:rotate(360deg)}}@media(prefers-reduced-motion:reduce){#refresh-equipment[aria-busy=true] span{animation:none}}#equipment-menu{position:relative;flex:none;margin:0}#equipment-menu[hidden]{display:none!important}#equipment-menu>summary{list-style:none;display:grid;place-items:center;min-width:44px;min-height:44px;cursor:pointer;color:#fac381;font-size:23px}#equipment-menu>summary::-webkit-details-marker{display:none}#equipment-menu-actions{position:fixed;z-index:100;left:var(--equipment-left,12px);top:var(--equipment-top,80px);width:min(270px,calc(100vw - 24px));box-sizing:border-box;padding:8px;display:grid;gap:6px;border:1px solid #42636d;border-radius:12px;background:#15333d;box-shadow:0 6px 20px #0005}#equipment-menu:not([open]) #equipment-menu-actions{display:none}#equipment-menu-actions button{margin:0;width:100%;text-align:left}#thermelyvo-page{min-width:0}#thermelyvo-page[hidden],#source-settings[hidden],#house[hidden],#primary-legacy .console[hidden]{display:none!important}#thermelyvo-status:empty{display:none}#thermelyvo-status{padding:12px;border:1px solid #42636d;border-radius:12px;margin:8px 0;color:var(--primary-text-color);line-height:1.45}#thermelyvo-status button{display:block;width:100%;margin-top:8px;min-height:44px}#thermelyvo-mount{min-width:0;max-width:100%;overflow-x:hidden}#thermelyvo-mount>*{display:block;min-width:0;max-width:100%}#source-settings,#thermal-settings{margin:0 0 12px;color:#fac381;background:#24434d;min-height:44px}#thermal-settings[hidden],#thermal-tools[hidden],#thermal-reset-options[hidden],#boiler[hidden],#primary-legacy[hidden],#universal-sources[hidden],#source-catalog[hidden],#source-catalog label[hidden]{display:none!important}#source-editor select,#source-editor input{width:100%;min-height:44px;box-sizing:border-box;color:var(--primary-text-color);background:#15333d;border:1px solid #42636d;border-radius:8px}#source-editor label{display:grid;gap:4px}#source-editor input[type=checkbox],#hydraulic-fluid input[type=checkbox]{width:20px!important;height:20px!important;min-height:20px!important;accent-color:#fac381;margin:0}#source-editor label:has(>input[type=checkbox]),#hydraulic-fluid label:has(>input[type=checkbox]){display:flex;align-items:center;gap:10px;justify-content:space-between}#source-editor details.editor-fold{padding:10px;border:1px solid #42636d;border-radius:12px;margin:6px 0;min-width:0}#source-editor details.editor-fold>summary{cursor:pointer;color:#fac381;font-weight:650;padding:6px 0}#source-editor details.editor-fold>div{display:grid;gap:10px;padding-top:10px}#source-editor [hidden]{display:none!important}.equipment-row{display:flex;flex-wrap:wrap;align-items:center;gap:8px;padding:12px;border:1px solid #42636d;border-radius:12px;margin:8px 0}.equipment-row>span{flex:1 1 130px;overflow-wrap:anywhere}.equipment-row button{min-height:40px;padding:8px 12px}.equipment-editor-status{overflow-wrap:anywhere;color:#fac381}.editor-actions{display:flex;gap:8px;flex-wrap:wrap;position:sticky;bottom:0;background:#102f39;padding:10px 0;z-index:2}#hydraulic-fluid form{display:grid;gap:10px}#hydraulic-fluid label{display:grid;gap:5px}#hydraulic-fluid input:not([type=checkbox]),#hydraulic-fluid select{width:100%;min-height:40px;box-sizing:border-box}.tariff-form label[hidden]{display:none!important}#source-catalog button{min-height:44px}#thermal-tools{padding:12px;margin:0 0 12px;background:linear-gradient(135deg,#294b55,#102e39);border:1px solid #42636d;border-radius:16px}#thermal-tools button{display:block;width:100%;margin:7px 0;min-height:44px}#thermal-tools-note{display:block;color:#a9bfc4;overflow-wrap:anywhere}#thermal-reset-options{padding:8px;border:1px solid #fac38180;border-radius:10px}#thermal-archives details{padding:8px;border:1px solid #42636d;border-radius:10px;margin:8px 0}#thermal-archives summary{cursor:pointer;color:#fac381}nav button{min-height:48px;min-width:0;white-space:normal}main:has(#thermelyvo-page:not([hidden])){max-width:1200px}
#hub-language{margin-left:auto;max-width:84px;min-height:44px}#source-cards .row{flex-wrap:wrap}#source-editor fieldset{min-width:0}#source-editor input[type=checkbox]{width:auto;min-width:20px}button:focus-visible,select:focus-visible,input:focus-visible{outline:2px solid #fac381;outline-offset:3px}
#dial-power{font-size:clamp(14px,4vw,20px);font-weight:700;color:var(--accent);line-height:1.15;font-variant-numeric:tabular-nums;white-space:nowrap;margin-top:3px;pointer-events:none}#dial-power[data-valid=false]{color:#a9bfc4;font-weight:500}#dial-power-note{text-align:center;margin:0 auto 8px;max-width:100%}#dial-power-note[hidden],#dial-power-configure[hidden]{display:none!important}#dial-power-configure{font-size:.77rem;min-height:36px;margin:5px auto;display:block;background:transparent;color:#fac381;border:1px solid #42636d}#power-meter-editor select{width:100%;min-height:44px}#power-meter-editor p{overflow-wrap:anywhere}
</style><main><header><button id="menu" aria-label="Meniu Home Assistant">☰</button><h1>Termic Hub</h1><button id="refresh-equipment" type="button" aria-label="Actualizează datele" title="Actualizează datele"><span>⟳</span></button><details id="equipment-menu"><summary aria-label="Setări Termic Hub" title="Setări Termic Hub">⚙</summary><div id="equipment-menu-actions"><button id="source-settings" type="button" data-go="hub">Setări surse de căldură</button><button id="manage-sources-home" type="button">Configurează echipamentele</button></div></details><select id="hub-language" aria-label="Language / Limbă"><option value="ro">RO</option><option value="en">EN</option></select></header>
    <nav aria-label="Secțiuni"><button data-page="home">Surse de căldură</button><button data-page="thermelyvo">Termoreglare</button></nav><section id="thermelyvo-page" hidden><button type="button" id="thermal-settings" hidden>⚙ Setări termoreglare</button><div id="thermal-tools" class="surface" hidden><h3>Setări termoreglare</h3><button type="button" id="thermal-configure">Configurează instalația</button><button type="button" id="thermal-reset-toggle">Reconfigurează de la zero</button><div id="thermal-reset-options" hidden><p>Camerele, etajele, zonele, circuitele, senzorii camerelor și setările de analiză vor fi resetate. Echipamentele configurate în catalog și senzorii lor rămân păstrați.</p><button type="button" data-thermal-reset="archive">Păstrează istoricul în arhivă</button><button type="button" data-thermal-reset="fresh">Începe o învățare nouă</button><button type="button" id="thermal-reset-cancel">Anulează</button></div><div id="thermal-archives"></div><small id="thermal-tools-note" role="status"></small></div><div id="thermelyvo-status" role="status"></div><div id="thermelyvo-mount"></div></section><button id="sub-back" data-go="hub" hidden>‹ Setări</button><div id="home"><section id="universal-sources" hidden><div id="source-cards"></div></section><div id="primary-legacy"><section class="console"><button type="button" class="source" id="source" data-setup="pump" title="Modifică numele pompei"></button><div class="equipment-indicator" id="details" aria-live="polite"><span id="compressor-icon" hidden><svg viewBox="0 0 32 32" aria-hidden="true"><rect x="3" y="5" width="26" height="22" rx="4" fill="none" stroke="currentColor" stroke-width="2"/><circle cx="13" cy="16" r="7" fill="none" stroke="currentColor" stroke-width="2"/><path d="M13 9v14M6 16h14M23 11h3M23 16h3M23 21h3" stroke="currentColor" stroke-width="2"/></svg></span><span id="pdc-flame" hidden><svg viewBox="0 0 32 32" aria-hidden="true"><path d="M17 3c3 7 11 11 11 19a12 12 0 0 1-24 0c0-6 4-10 8-14 0 6 2 7 3 8 3-5 3-9 2-13Z" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/></svg></span><span id="defrost-icon" hidden><svg viewBox="0 0 32 32" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14 2v19M5.8 6.7l16.4 9.5M5.8 16.2l16.4-9.5M10 4l4 4 4-4M7 11l4-1-1-4M7 12l4 1-1 4M21 11l-4-1 1-4M21 12l-4 1 1 4"/><path d="M23 18c0 0-5 5.2-5 8a5 5 0 0 0 10 0c0-2.8-5-8-5-8Z"/></svg></span><span id="pdc-unknown" hidden>?</span></div><div class="dial" id="pdc-dial"><svg class="dial-ring" viewBox="0 0 200 200" aria-hidden="true"><circle class="ring-track" cx="100" cy="100" r="87" pathLength="100" transform="rotate(135 100 100)" stroke-dasharray="75 25"/><circle class="ring-value" cx="100" cy="100" r="87" pathLength="100" transform="rotate(135 100 100)" stroke-dasharray="0 100"/><circle class="ring-handle" cx="38.48" cy="161.52" r="7" hidden/></svg><small id="dial-label"></small><strong id="dial-value"></strong><small id="dial-mode"></small><span id="dial-power" aria-label="Putere electrică instantanee">— W</span></div><div id="dial-power-note" hidden><small id="dial-power-status"></small><button type="button" id="dial-power-configure" hidden>Asociază senzorul de putere</button></div>
    <div class="target-caption" id="pdc-target-details"></div><div class="grid"></div><div class="row"><button id="heat-weather">Compensare meteo</button><button id="heat-curve">Curba</button></div><div id="ahs-card" class="integrated-ahs"><small id="ahs-state" aria-live="polite"></small><div class="uniform-controls"><button id="operation-picker" class="uniform-control" type="button"><span class="control-icon" id="operation-icon" aria-hidden="true">☀</span><span class="control-label">Mod funcționare<strong id="operation-value">—</strong></span><span aria-hidden="true" class="chevron">›</span></button><button id="source-picker" class="uniform-control" type="button"><span class="control-icon" aria-hidden="true">⇄</span><span class="control-label">Sursă de căldură<strong id="source-value">—</strong></span><span aria-hidden="true" class="chevron">›</span></button></div><div id="ahs-progress" aria-live="polite"></div><small id="ahs-note"></small></div></section><section class="console boiler" id="boiler"><div class="source">Ariston Genus One+ WiFi</div><div class="equipment-indicator" id="boiler-state" role="img" aria-label="Stare arzător"><svg viewBox="0 0 32 32" aria-hidden="true"><path d="M17 3c3 7 11 11 11 19a12 12 0 0 1-24 0c0-6 4-10 8-14 0 6 2 7 3 8 3-5 3-9 2-13Z" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/></svg></div><small id="boiler-ahs" class="inline-state"></small><div class="dial" id="boiler-dial"><svg class="dial-ring" viewBox="0 0 200 200" aria-hidden="true"><circle class="ring-track" cx="100" cy="100" r="87" pathLength="100" transform="rotate(135 100 100)" stroke-dasharray="75 25"/><circle class="ring-value" cx="100" cy="100" r="87" pathLength="100" transform="rotate(135 100 100)" stroke-dasharray="0 100"/><circle class="ring-handle" cx="38.48" cy="161.52" r="7" hidden/></svg><small id="boiler-dial-label">Tur cerut</small><strong id="boiler-goal">—</strong><small id="boiler-mode"></small></div><div class="target-caption" id="boiler-target-details"></div><div class="grid" id="boiler-grid"></div><div class="row"><button id="boiler-weather">Compensare meteo</button><button id="boiler-curve">Curba</button></div><div class="row" id="boiler-offset-row"><span>Decalare curbă</span><button id="boiler-offset">—</button></div><small id="boiler-note"></small><button id="refresh-targets" type="button" style="margin-top:8px;width:100%;background:#40545c;color:#eef8f7">↻ Recitește valorile raportate</button></section><div class="row" id="meter-row"><span>Energie electrică totală<small id="meter-label" style="display:block"></small></span><button id="meter-value" title="Detalii contor"></button></div><div class="setup-actions"><button data-setup="meter">Configurează contorul</button></div><div id="legacy-controls" hidden><h2>Comenzi · zona 1</h2><section class="surface controls"></section></div></div></div><dialog id="source-command-dialog"></dialog><section id="source-catalog" hidden><h2>Configurator surse de căldură</h2><p>Configurează întâi echipamentele. Termoreglarea le va prelua ulterior. Comenzile sunt opționale și explicite.</p><div id="source-catalog-list"></div><div id="legacy-catalog"></div><button id="source-add" type="button">＋ Adaugă sursă</button><div id="source-editor"></div><details class="surface" id="hydraulic-fluid"><summary>Agent termic · circuite hidraulice</summary><div id="fluid-editor"></div></details><details class="surface" id="installation-components"><summary>Componente instalație</summary><div id="device-list"></div><button id="device-add" type="button">＋ Adaugă componentă</button></details><details class="surface" id="external-meter-config"><summary>Contoare externe de energie</summary><div id="external-meter-sources"></div></details><details class="surface" id="installation-tariffs"><summary>Tarife energetice</summary><div id="tariff-sources"></div></details><div id="catalog-full-backup"></div><details class="surface" id="catalog-backup"><summary>Backup catalog</summary><p>Export local. Restaurarea verifică identitatea și permite denumiri, date nominale și tarife existente; nu schimbă senzori sau comenzi.</p><button id="catalog-export" type="button">Exportă JSON</button><input id="catalog-file" type="file" accept=".json,application/json" aria-label="Fișier backup catalog"><button id="catalog-review" type="button">Verifică restaurarea</button><div id="catalog-review-result"></div></details><small id="source-catalog-note" role="status"></small><button id="source-catalog-back" type="button">‹ Înapoi</button></section><section id="hub" hidden><button type="button" id="manage-sources" style="width:100%;margin-bottom:10px">⚙ Configurator surse de căldură</button><div class="surface update-entry"><img src="/hyundai_controller/brand-icon-0.7.36.png" alt="" width="44" height="44"><div><strong>Termic Hub</strong><small id="update-version">v0.7.36</small></div><a id="open-update" href="/marketplace/repository/1481695598" aria-label="Update Termic Hub în Marketplace"><svg class="ui-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5"/></svg> Update</a></div><div id="settings-controls"><h2 class="section-title"><svg class="ui-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="6" width="15" height="15" rx="3"/><path d="M8 3h11a3 3 0 0 1 3 3v10"/></svg>Dispozitive</h2><article class="device-card"><div class="device-picture"><img alt="" src="data:image/webp;base64,UklGRsADAABXRUJQVlA4ILQDAADQFQCdASp4AFEAPvFqr1MppSQwKBFcAgAeCWcAzS37//qn+qDhao9c93h0Gni/QMcQNzdPWP3hxLoffsyG/d3iS+X95zjBlUAvqVlAXb+JZ8NZnuZ55/PCJ2spHygEdXSEkndYCJpm/rujNjMezZBwsge1iu5/FxaMG/SgkDOb7SghfwTJJEdcAlNMvVHKzXjtGoFTR5NcdlWbqFMcBx3QIfWChP2W61FBP79RMvJPytSHDw0P/fgA/vA/3wZO1bvctFCRFxsb/j8VseJynO8TWUgbt6Gk/d/EfOvSFuM9sQ5AohfCvE5gWm5O2UJkbwJYuuAKLVxNRZDwzqwzmGZfVziGNrYoIcNdy2PsKJSn+Pi31CnEBljNdLBU/jjuN2/8H4gUxBY4p/FLfcY4gpjZ7YyMgtQLjpDPhljRHbVvqCL3C5F4NAnx6Ci9Qy/htfSmKQM7WiH+goq9gPX70ZCcaC4nu/id1aqR9vPJa7zvw81mNJyRkNNsWcwk50HfLs8CluPmtziqBIG1MyjYZXUf6jLqFAQRyGzoWUyIJfPBcidhieQV/wYvnggNzcuFA/mcJpPSoV/cB5gohuu/b0fp6wj3Dr7yN5bzw7Fe5yHiJ0D89SUJP2cAq3vC2wAzjw6kQ3uCi4KoVIU81Fn312SzfVHkEKq48hnRxeMM0ke5cpxeHPvXXEfHs5v+E8WbhqqAhWrNJlE+XIXG4eYIGNzMqptimzoDdxqZjjLysR9QnWOUdZWhXdQUWQJcpQKH7CJ5OuMODnw5E/wrSgdP2yctp9vKWAIzEBFqORQW/00ljoDrBoVSWX+GfDziv5IghJHfQLkHLZO8YrV0gJRpSP/5C0jYXzPjvzWQmEdJB0p4LIthTOABJ8HMML5stMQqvHC4gU36Bp5T4Qdfes/OPz0v+oVofFBy/YuuACXJqWinNd9+gaHAxlr0j3j1n9ydv7PZm4+BXg6bGu0NfiOWjHbQAz/ZoyYm16te9RvqeX8ynGJ8Iy/w/KvbTd2rWoMvgSnANxJHhmOzYzYLE0inEp1bDOW0IGuOUuYGbo+9EqXWG/0Gemww5leWj2TPJIZm5jcD0O7Z1psBOlo1npMcB5YjRH3Q08qS1NUPUi4wy7OEPb6Bb4lqYkt9GQNTn/XNMLrGyQqByuNuxtKIgA0senNPWPSCUJttnXWuNxoq21PLvKdtDsrCw/f7DmgwuJpdTasZBLpbLRqlu4Vf0BvNSssUDHv6cf52a8HA/qLTS3DJt4wAAAA="></div><div class="device-content"><h3>Hyundai Monobloc 6 kW</h3><div class="device-actions"><button data-go="settings"><svg class="ui-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="m9 2 6 0 1 4 3 1 3 3-2 4 1 4-4 3-4-1-4 2-3-3-1-4-3-2 1-4 4-1Z"/></svg><span>Parametri</span><b>›</b></button><button data-go="diagnostics"><svg class="ui-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 12h5l3-9 4 18 3-9h5"/></svg><span>Diagnostic</span><b>›</b></button></div></div></article><article class="device-card"><div class="device-picture"><img alt="" src="data:image/webp;base64,UklGRroCAABXRUJQVlA4IK4CAAAwEwCdASp4AGEAPvFsrlAppi4tq3QLwcAeCWUG+BvYj0/wHYFQ5P9/+j9pf1UpVUfgJB1NloyzZmvTUrKazeNOR55P00bs/S79gEV3KbiPCSXVOjRggZrqdKrsASCOdfoa3sEbC756VEHKUja+z7zHAhkfF2YcEkgzRg0upUgXCjuNquC1thQOYyiGPtLvRh+i3r9txiv8/3oezW4kVhrxuUAA/u8EeV6i8WGK5KGp0/xOBaiSqed7WQdPgdP8Tm3VJdy0Tq+cCCE/l8SZkU1pvPoFUP2tU2y0qTdofn0VKIv3rlQcK93LlLW1bkFZxUi/0vu9PvR4Vqwd6S915Vke7uTsRyJLJeUCIkLi3ZqxvsvzcttD1wit1cBf84KoT1NrVHqsd0Y2DV8sxTVfyzWRNzVvDEGeTVX/E65r93wAaJFz/oect/Uni/Z5GXxWDqdzMwDpkeW0jB5cVKu+FAkIA6aYDgvg/I15t/JAVPrLxKhmqIoI7wvRH15rhpCwLU1rhzkGyGEqj98GyeR4ukKkibTakTWEha4yUADar2QtQLAfE8vV0wVIKjW3DT3FmtqYQoTUn9Xu0KL4PgOJXI6HHXDPlFPSbGSn8sOgq2o3SWY3DYLsCmLf661ZpdiGYEkx5hB8sFSYqhW9Otap1iqEI8r4ydt0l9dSM0088ncE5gTfSzME6FbWXxLjWtc8j8SiPjAckkFERcNHAhRULnm4ioJjj0cRUCORKOofjG4w6VduRd3DRVU9z/bZ5uGOaAdorBpk6bd8v8ZTsZIM/MqhRAKK3uoK7wH5PEdl7MYA19WLaq7yb+obSxBvsAGcggfZMiC6mfp09IStp3FYGefmINkFkIy52OcoS1VdUocHfxe/mB0lAMfhwSl2Alp8vnydAI2ua5gt9j+HG4AAAA=="></div><div class="device-content"><h3>Ariston Genus One+ WiFi</h3><div class="device-actions"><button data-go="boiler-settings"><svg class="ui-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="m9 2 6 0 1 4 3 1 3 3-2 4 1 4-4 3-4-1-4 2-3-3-1-4-3-2 1-4 4-1Z"/></svg><span>Parametri</span><b>›</b></button><button data-go="boiler-diagnostics"><svg class="ui-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 12h5l3-9 4 18 3-9h5"/></svg><span>Diagnostic</span><b>›</b></button></div></div></article><h2 class="section-title"><svg class="ui-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 20v-6m5 6V9m5 11V4m5 16v-9"/></svg>Analiză și învățare</h2><div class="visual-grid"><button class="visual-tile" data-go="learning"><svg class="ui-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 20 8 13l5 2 8-11"/><circle cx="8" cy="13" r="1.5"/><circle cx="13" cy="15" r="1.5"/><circle cx="21" cy="4" r="1.5"/></svg><span>Istoric AHS</span><b aria-hidden="true">›</b></button><button class="visual-tile" data-go="costs"><svg class="ui-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 20v-6m5 6V9m5 11V4m5 16v-9"/></svg><span>Consum și costuri</span><b aria-hidden="true">›</b></button><button class="visual-tile" data-go="meter"><svg class="ui-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 19a10 10 0 1 1 18 0M12 5v3M5 10l2 2M19 10l-2 2M12 14l4-5"/><circle cx="12" cy="14" r="2"/></svg><span>Contor electric</span><b aria-hidden="true">›</b></button></div><h2 class="section-title"><svg class="ui-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14 5a5 5 0 0 0-6 6L2 17a3 3 0 0 0 5 5l6-6a5 5 0 0 0 6-7l-4 4-3-3 4-4Z"/></svg>Asistență</h2><div class="visual-grid"><button class="visual-tile" data-go="journal"><svg class="ui-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="5" y="3" width="14" height="18" rx="2"/><path d="M8 7h8M8 11h8M8 15h5"/></svg><span>Jurnal</span><b aria-hidden="true">›</b></button><button class="visual-tile" data-go="advanced"><svg class="ui-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="3" width="18" height="14" rx="2"/><path d="M1 21h22M6 10h3l2-4 3 8 2-4h3"/></svg><span>Diagnostic avansat</span><b aria-hidden="true">›</b></button><button class="visual-tile" data-go="about"><svg class="ui-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10 14 14 10M8 16l-2 2a4 4 0 0 1-6-6l5-5a4 4 0 0 1 6 0m2 10a4 4 0 0 0 6 0l5-5a4 4 0 0 0-6-6l-2 2" transform="translate(1 1) scale(.9)"/></svg><span>Despre integrare</span><b aria-hidden="true">›</b></button></div></div></section><section id="extra-page" hidden><h2 id="extra-title" class="section-title"></h2><div id="extra-body" class="surface"></div><div id="meter-controls" class="surface" hidden></div></section><section id="boiler-settings" hidden><h2 id="boiler-settings-title"></h2><p class="muted">Entități expuse de integrarea Ariston NET. Setările neexpuse nu sunt simulate.</p><div id="boiler-settings-list" class="surface"></div></section><section class="insights" hidden><h2>Învățare · sistem termic</h2><div class="learn-tabs" role="group" aria-label="Nivel de analiză"><button data-learn="user" aria-pressed="true">Utilizator</button><button data-learn="expert" aria-pressed="false">Expert</button></div><div id="learn-user"></div><div id="learn-expert" hidden><div id="learn-metrics"></div><details><summary>Analiza anterioară și istoricul păstrat</summary><div id="learning-boiler" class="surface"></div><p id="quality"></p><section class="surface" id="chart"><h3>Evoluția temperaturilor</h3><div class="periods"><button>6 h</button><button>24 h</button><button>48 h</button></div><canvas class="graph" aria-label="Temperaturi istorice în grade Celsius"></canvas><div><span class="key" style="--ink:#d28d22">Țintă</span><span class="key" style="--ink:#da704b">Tur</span><span class="key" style="--ink:#3babb0">Retur</span></div><small id="chart-note"></small></section><div id="findings"></div><details><summary>Pe ce se bazează?</summary><p>Comparația folosește ore în regim de încălzire, la exterior apropiat (±2 °C). Pentru abaterea turului contează și ținta, debitul și frecvența. Estimarea pentru casă compară aceeași combinație de senzori și temperaturi de pornire apropiate. Minimul este de trei intervale complete. Media orei și valorile trecute nu garantează evoluția următoare.</p></details></details></div></section><section class="catalog" hidden><section id="house" class="surface" hidden><h2>Senzori interiori</h2><small id="house-count"></small><div id="house-list"></div><button data-setup="temperature">Adaugă senzor interior</button></section><label for="search">Caută după denumire, cod sau registru</label><input id="search" type="search" placeholder="De exemplu: tur, AHS, 7.6"><label class="filter"><input type="checkbox" id="editable">Doar parametri reglabili în acest catalog</label><div id="groups"></div></section><p id="status" role="status"></p></main>
    <dialog class="choice-sheet" id="choice-picker" aria-labelledby="choice-title"><header><h2 id="choice-title"></h2><button id="choice-close" type="button" aria-label="Închide">×</button></header><div id="choice-threshold" hidden><label for="ahs-threshold">Prag comutare automată (°C)</label><input id="ahs-threshold" type="number" min="-15" max="10" step="1" value="-5"><small>Se aplică doar când confirmi modul Automat.</small></div><div id="choice-list"></div><small id="choice-help"></small></dialog><dialog id="ahs-confirm" aria-labelledby="ahs-confirm-title"><h2 id="ahs-confirm-title">Schimbi sursa de căldură?</h2><p id="ahs-confirm-text"></p><div class="foot"><button id="ahs-cancel" type="button">Renunță</button><button id="ahs-confirm-apply" type="button">Confirmă</button></div></dialog><dialog id="setup"><form><h2></h2><label id="choice-label"></label><select id="choice"></select><label id="name-label" for="custom-name"></label><input id="custom-name" maxlength="80"><p role="status"></p><div class="foot"><button type="button" id="close-setup">Renunță</button><button type="submit">Salvează</button></div></form></dialog>
    <dialog id="boiler-editor" aria-labelledby="boiler-edit-title"><form><h2 id="boiler-edit-title"></h2><p id="boiler-edit-hint" class="muted"></p><label for="boiler-edit-value">Valoare nouă</label><div id="boiler-edit-input"></div><p id="boiler-edit-preview" aria-live="polite"></p><div class="foot"><button id="boiler-edit-cancel" type="button">Renunță</button><button id="boiler-edit-apply" type="submit">Aplică</button></div></form></dialog><dialog id="power-meter-editor" aria-labelledby="power-meter-heading"><form><h2 id="power-meter-heading">Senzor putere electrică</h2><p id="power-meter-help"></p><label for="power-meter-select">Entitate Home Assistant</label><select id="power-meter-select"></select><p id="power-meter-result" role="status"></p><div class="foot"><button type="button" id="power-meter-cancel">Renunță</button><button type="submit" id="power-meter-save">Salvează</button></div></form></dialog><dialog id="editor" aria-labelledby="edit-title"><h2 id="edit-title"></h2><p id="explain"></p><label></label><p class="muted" id="hint"></p><p id="preview" aria-live="polite"></p><div class="foot"><button id="cancel">Renunță</button><button id="apply">Aplică</button></div></dialog>`;
    this.$ = selector => this.shadowRoot.querySelector(selector);
    this.$("#dial-power-configure").onclick=()=>this.openDialPowerSettings();
    this.$("#power-meter-cancel").onclick=()=>this.$("#power-meter-editor").close();
    for(const [key,title] of Object.entries({goal:"Tur cerut",flow:"Tur măsurat",back:"Retur",delta:"Diferență tur–retur (ΔT)",outside:"Exterior",freq:"Compresor",indoor:"Temperatură interioară"})){
      const tile=document.createElement("section");tile.className="surface tile";
      tile.innerHTML='<small></small><strong></strong>';tile.firstChild.textContent=title;tile.lastChild.id=key;this.$(".grid").append(tile);
    }
    for(const key of Object.keys(labels)){
      const row=document.createElement("div");row.className="row";row.innerHTML="<span></span><button></button>";
      row.firstChild.className="item-text";row.firstChild.textContent=labels[key];
      const help=document.createElement("small");help.id="help-"+key;row.firstChild.append(help);
      row.lastChild.setAttribute("aria-describedby",help.id);
      row.lastChild.setAttribute("aria-label","Modifică: "+labels[key]);row.lastChild.id="edit-"+key;row.lastChild.onclick=()=>this.edit(key);this.$(".controls").append(row);
    }
    for (const button of this.shadowRoot.querySelectorAll("[data-setup]")) {
      button.onclick = () => this.openSetup(button.dataset.setup);
    }
    this.$("#close-setup").onclick = () => this.$("#setup").close();
    this.$("#setup form").onsubmit = event => { event.preventDefault(); this.saveSetup(); };
    this.hours=6;
    this.learnMode="user";
    this.showArchivedBalance=false;
    for(const button of this.shadowRoot.querySelectorAll("[data-learn]"))button.onclick=()=>{this.learnMode=button.dataset.learn;this.renderLearning(true);};
    for(const button of this.shadowRoot.querySelectorAll(".periods button")){
      button.onclick=()=>{this.hours=parseInt(button.textContent);this.renderLearning(true);};
    }
    this.uiLanguage="ro";
    try{if(localStorage.getItem("termic-hub.language")==="en")this.uiLanguage="en";}catch(e){}
    this.staticLanguageNodes=[];
    const walker=document.createTreeWalker(this.shadowRoot,NodeFilter.SHOW_TEXT);
    while(walker.nextNode()){const n=walker.currentNode,k=n.textContent.trim();if(Object.hasOwn(UI_EN,k))this.staticLanguageNodes.push([n,n.textContent,k]);}
    this.staticLanguageAttrs=[];for(const e of this.shadowRoot.querySelectorAll("[aria-label],[placeholder],[title]"))for(const name of ["aria-label","placeholder","title"]){const value=e.getAttribute(name);if(value&&Object.hasOwn(UI_EN,value))this.staticLanguageAttrs.push([e,name,value]);}
    this.applyStaticLanguage();
    this.$("#hub-language").value=this.uiLanguage;
    this.$("#hub-language").onchange=e=>this.changeUiLanguage(e.target.value);
    this.addEventListener("termic-hub-language",e=>this.changeUiLanguage(e.detail?.language));
    this.addEventListener("termic-hub-action-error",e=>{
      this.showActionError(e.detail?.error,e.detail?.action);
    });
    this.addEventListener("termic-hub-open-source-catalog",()=>this.navigate("source-catalog"));
    this.page="home";
    this.values=new Map();
    for(const button of this.shadowRoot.querySelectorAll("nav button")){
      button.onclick=()=>this.navigate(button.dataset.page);
      button.setAttribute("aria-pressed", String(button.dataset.page==="home"));
    }
    this.$("#editable").onchange=()=>this.buildCatalog();
    this.$("#search").oninput=()=>this.buildCatalog();
    for(const key of ["flow","back","outside","freq"]){
      const tile=this.$("#"+key).parentElement;
      const button=document.createElement("button");
      button.title="Detalii și istoric";
      button.append(...Array.from(tile.childNodes));
      tile.append(button);
      button.onclick=()=>this.moreInfo(this.id(key));
    }
    this.$("#menu").onclick=()=>this.dispatchEvent(new CustomEvent("hass-toggle-menu",{bubbles:true,composed:true}));
    this.$("#cancel").onclick=()=>this.$("#editor").close();
    this.$("#apply").onclick=()=>this.apply();
    this.setupHomeHeat();
    // Do not modify host attributes or navigate inside the custom-element constructor.
  }

  showActionError(error,action=""){
    if(!this.isConnected||!this.shadowRoot)return;
    const en=this.uiLanguage==="en",t=(ro,english)=>en?english:ro,info=actionErrorInfo(error,this.uiLanguage);
    const names={remove:t("Eliminare","Removal"),configuration_action:t("Configurare","Configuration"),targets:t("Temperatură țintă","Target temperature"),comfort_bounds:t("Limite de confort","Comfort limits"),journal_append:t("Salvare debite","Save flow readings"),measurement_start:t("Pornire măsurare","Start measurement"),hub_climate:t("Configurare meteo","Weather setup"),source_command:t("Comandă echipament","Equipment command"),source_save:t("Salvare sursă","Save source"),device_save:t("Salvare componentă","Save component"),manual_energy:t("Înregistrare manuală","Manual record"),configuration_backup:t("Backup / restaurare","Backup / restore"),export_data:t("Export","Export")};
    const context=Array.isArray(action)?action[en?1:0]:names[action]||String(action||"").replaceAll("_"," ");
    let dialog=this.shadowRoot.querySelector("#action-error-popup");
    if(!dialog){
      dialog=document.createElement("dialog");dialog.id="action-error-popup";dialog.setAttribute("role","alertdialog");dialog.setAttribute("aria-modal","true");dialog.setAttribute("aria-labelledby","action-error-title");dialog.setAttribute("aria-describedby","action-error-content");
      dialog.style.cssText="box-sizing:border-box;width:min(420px,calc(100vw - 24px));max-width:calc(100vw - 24px);max-height:calc(100dvh - 24px);padding:20px;margin:auto;border:1px solid #f3a979;border-radius:16px;background:#15333d;color:#eff7f4;overflow:auto;overflow-wrap:anywhere;box-shadow:0 12px 50px #0008";
      const head=document.createElement("h2");head.id="action-error-title";head.style.cssText="margin:0 0 12px;color:#fac381;font-size:1.2rem";const content=document.createElement("div");content.id="action-error-content";
      const close=document.createElement("button");close.type="button";close.id="action-error-close";close.style.cssText="width:100%;margin-top:16px;min-height:44px;background:#fac381;color:#09232c;font-weight:650";close.onclick=()=>dialog.close();
      dialog.append(head,content,close);this.shadowRoot.append(dialog);
    }
    const content=dialog.querySelector("#action-error-content");
    if(!dialog.open)content.replaceChildren();
    dialog.querySelector("#action-error-title").textContent=t("Acțiunea nu a reușit","Action unsuccessful");
    const item=document.createElement("section");item.style.cssText="margin-top:8px;line-height:1.45";
    if(context){const label=document.createElement("strong");label.textContent=context;item.append(label);}
    const msg=document.createElement("p");msg.textContent=info.message;item.append(msg);
    if(info.detail){const detail=document.createElement("p");detail.textContent=info.detail;item.append(detail);}
    if(info.code){const code=document.createElement("small");code.textContent=t("Cod: ","Code: ")+info.code;item.append(code);}
    const guidance=document.createElement("p");guidance.textContent=info.guidance;guidance.style.cssText="font-size:.85em;color:#a9bfc4";item.append(guidance);
    content.append(item);
    const close=dialog.querySelector("#action-error-close");close.textContent=t("Am înțeles","OK");
    if(!dialog.open){
      try{dialog.showModal();close.focus();}
      catch(_error){window.alert([context,info.message,info.detail,info.guidance].filter(Boolean).join("\n"));}
    }
  }

  uiText(value){
    if(this.uiLanguage!=="en"||typeof value!=="string")return value;
    if(Object.hasOwn(UI_EN,value))return UI_EN[value];
    for(const prefix of ["Comandă · ","Stare exactă raportată · ","Opțiuni autorizate · ","Minim documentat · ","Maxim documentat · ","Unitate · ","Valoare nativă · "])if(value.startsWith(prefix))return UI_EN[prefix]+this.uiText(value.slice(prefix.length));
    return value;
  }
  legacyInsightText(value){
    const text=this.uiText(value);
    if(this.uiLanguage!=="en"||typeof text!=="string")return text;
    return text
      .replace(/^(\d+) ore și (\d+) degivrări complete în istoricul local\.$/,"$1 hours and $2 completed defrost cycles in local history.")
      .replace(/^Durată: /,"Duration: ")
      .replace(/^Revenire la cel mult 1 °C sub turul anterior: /,"Recovery to within 1 °C below the previous supply: ")
      .replace(/^Scăderea turului: /,"Supply temperature drop: ")
      .replace(/^Țintă minus tur: ([-\d.]+) °C acum\. Istoric: /,"Target minus supply: $1 °C now. History: ")
      .replace(/Istoric insuficient \((\d+)\/3\)\.$/,"Insufficient history ($1/3).")
      .replace(/Mediană ([-\d.]+) (min|°C) · interval observat ([-\d.]+)–([-\d.]+) (min|°C) · (\d+) cazuri\.$/,"Median $1 $2 · observed range $3–$4 $5 · $6 cases.");
  }
  uiOption(field,value,label){
    // User names, HA entity IDs, raw controller values and device labels stay intact.
    if(value===""||["kind","source_type","profile","cascade_role","cascade_strategy","subtype","fluid","tariff_mode","fuel_kind","billing_unit","basis"].includes(field))return this.uiText(label);
    return label;
  }
  applyStaticLanguage(){for(const [n,original,k] of this.staticLanguageNodes||[])n.textContent=original.replace(k,this.uiText(k));for(const [e,name,value] of this.staticLanguageAttrs||[])e.setAttribute(name,this.uiText(value));}
  changeUiLanguage(value){
    if(!["ro","en"].includes(value)||value===this.uiLanguage)return;
    const editor=this.$("#source-editor");
    if(this.thermelyvoChild?.confirmDiscard&&!this.thermelyvoChild.confirmDiscard()){this.$("#hub-language").value=this.uiLanguage;return;}
    if(editor?.children.length&&!window.confirm(this.uiLanguage==="en"?"Discard unsaved editor changes?":"Renunți la modificările nesalvate?")){this.$("#hub-language").value=this.uiLanguage;return;}
    if(editor?.children.length)editor.replaceChildren();
    this.uiLanguage=value;this.$("#hub-language").value=value;
    try{localStorage.setItem("termic-hub.language",value);localStorage.setItem("thermelyvo.language",value);}catch(e){}
    this.applyStaticLanguage();
    this.learningState=null;this.extraKey=null;
    const child=this.thermelyvoChild;
    if(child&&child.panelLanguage!==value){child.panelLanguage=value;child.render?.();}
    if(this._hass&&this._panel)this.refresh();
    if(this.page==="source-catalog")this.renderInventoryList();
    if(["settings","diagnostics"].includes(this.page))this.buildCatalog();
  }
  connectedCallback(){
    if(this.initializedConnection){if(this.page==="thermelyvo")this.openThermelyvo();return;}
    this.initializedConnection=true;
    if(location.hash==="#senzori-interiori")this.navigate("settings");
  }

  setupHomeHeat(){
    for(const b of this.shadowRoot.querySelectorAll("[data-go]")) b.onclick=()=>this.navigate(b.dataset.go);
    this.$("#manage-sources").onclick=()=>this.navigate("source-catalog");
    this.$("#manage-sources-home").onclick=()=>this.navigate("source-catalog");
    const menu=this.$("#equipment-menu"),summary=menu.querySelector("summary");
    summary.addEventListener("click",()=>{const r=summary.getBoundingClientRect(),width=Math.min(270,window.innerWidth-24);menu.style.setProperty("--equipment-left",Math.max(12,Math.min(window.innerWidth-width-12,r.left+r.width/2-width/2))+"px");menu.style.setProperty("--equipment-top",Math.min(r.bottom+6,window.innerHeight-132)+"px");});
    this.shadowRoot.addEventListener("pointerdown",e=>{if(menu.open&&!e.composedPath().includes(menu))menu.open=false;});
    this.shadowRoot.addEventListener("keydown",e=>{if(e.key==="Escape"&&menu.open){menu.open=false;summary.focus();}});
    this.$("#catalog-export").onclick=()=>this.exportCatalog();
    this.$("#catalog-review").onclick=()=>this.reviewCatalog();
    this.$("#catalog-file").onchange=()=>this.$("#catalog-review-result").replaceChildren();
    this.$("#source-catalog-back").onclick=()=>this.navigate(this._panel?.config?.prefix?"hub":"home");
    this.$("#source-add").onclick=()=>this.editInventorySource();
    this.$("#device-add").onclick=()=>this.editInstallationDevice();
    this.$("#hydraulic-fluid").addEventListener("toggle",()=>{if(this.$("#hydraulic-fluid").open)this.renderFluidEditor();});
    this.$("#source-settings").onclick=()=>this.navigate(this._panel?.config?.prefix?"hub":"source-catalog");
    this.$("#thermal-settings").onclick=()=>{const tools=this.$("#thermal-tools");tools.hidden=!tools.hidden;if(!tools.hidden)this.loadThermalArchives();};
    this.$("#thermal-configure").onclick=async()=>{const child=this.thermelyvoChild,entry=child?.entries?.[0];if(!entry){this.$("#thermal-tools-note").textContent="Așteaptă încărcarea configurației.";return;}await child.openSetup(entry);if(child.setup)this.$("#thermal-tools").hidden=true;};
    this.$("#thermal-reset-toggle").onclick=()=>this.$("#thermal-reset-options").hidden=false;
    this.$("#thermal-reset-cancel").onclick=()=>this.$("#thermal-reset-options").hidden=true;
    for(const b of this.shadowRoot.querySelectorAll("[data-thermal-reset]"))b.onclick=()=>this.resetThermal(b.dataset.thermalReset);
    this.setupDial("pdc");this.setupDial("boiler");
    this.$("#open-update").onclick=e=>{if(e.ctrlKey||e.metaKey||e.shiftKey||e.altKey||e.button!==0)return;e.preventDefault();history.pushState(null,"",this.$("#open-update").getAttribute("href"));window.dispatchEvent(new CustomEvent("location-changed",{detail:{replace:false}}));};
    this.$("#heat-weather").onclick=()=>this.toggleWeather("pdc");
    this.$("#heat-curve").onclick=()=>this.edit("curve");
    this.$("#boiler-weather").onclick=()=>this.toggleWeather("boiler");
    this.$("#boiler-offset").onclick=()=>this.editBoiler("offset");
    this.$("#refresh-targets").onclick=()=>this.refreshTargets();
    this.$("#refresh-equipment").onclick=()=>this.refreshEquipment();
    this.$("#boiler-curve").onclick=null;
    this.$("#boiler-edit-cancel").onclick=()=>this.$("#boiler-editor").close();
    this.$("#boiler-editor form").onsubmit=e=>{e.preventDefault();this.applyBoiler();};
    this.$("#choice-close").onclick=()=>this.$("#choice-picker").close();
    this.$("#operation-picker").onclick=()=>this.showChoices("operation");
    this.$("#source-picker").onclick=()=>this.showChoices("source");
    this.$("#ahs-cancel").onclick=()=>this.$("#ahs-confirm").close();
    this.$("#ahs-confirm-apply").onclick=()=>{const p=this.pendingChoice;this.pendingChoice=null;this.$("#ahs-confirm").close();if(p?.kind==="operation")this.applyOperation(p.value,p.original);else if(p?.kind==="source")this.applyAhs(p.value,p.threshold);};
    this.$("#settings-controls").append(this.$("#legacy-controls"));
    this.$("#meter-controls").append(this.$("#meter-row"),this.$(".setup-actions"));
    this.$("#ahs-threshold").oninput=()=>{this.refreshHomeHeat();if(this.$("#choice-picker").open&&this.choiceKind==="source")this.refreshSourceChoice();};
    for(const [key,label] of [["ch_flow_temp","Tur măsurat"],["ch_return_temp","Retur"],["delta","ΔT"],["outside_temp","Exterior"],["heating_circuit_pressure","Presiune"],["signal_strength","Wi-Fi"]]){
      const tile=document.createElement("section");tile.className="tile";
      const small=document.createElement("small");small.textContent=label;
      const strong=document.createElement("strong");strong.id="boiler-"+key;tile.append(small,strong);this.$("#boiler-grid").append(tile);
    }
  }
  transitionBusy(){return this._hass?.states?.["sensor.homeheat_control_ahs_transition"]?.state==="applying";}
  boilerControl(key){
    const weather=this.boilerState("automatic_thermoregulation","switch");
    const id=key==="weather"?this.boilerId("automatic_thermoregulation","switch"):key==="target"?this.boilerId("heating_flow_temperature_1","number"):key==="offset"?this.boilerId("heating_flow_offset_1","number"):key==="curve"?this.boilerCurveId():null;
    const entity=this._hass?.states?.[id];
    if(key==="curve"||!id||!usable(entity?.state)||key==="target"&&weather!=="off"||key==="offset"&&weather!=="on")return null;
    const domain=id.split(".")[0], attrs=entity.attributes||{};
    if(domain==="number"){
      const lo=number(attrs.min),hi=number(attrs.max),step=number(attrs.step);
      if(lo===null||hi===null||step===null||step<=0||hi<lo)return null;
      return {id,domain,state:entity.state,lo,hi,step};
    }
    const options=domain==="switch"?["on","off"]:domain==="select"&&Array.isArray(attrs.options)?attrs.options:[];
    return options.includes(entity.state)?{id,domain,state:entity.state,options}:null;
  }
  boilerValueAllowed(control,value){
    if(!control||value===""||value===null)return false;
    if(control.domain==="number"){
      const v=number(value);
      return v!==null&&v>=control.lo&&v<=control.hi&&aligned(v,control.lo,control.step);
    }
    return control.options.includes(String(value));
  }
  editBoiler(key){
    if(this.busy||this.transitionBusy()||this.weatherPending?.boiler||this.dialPending?.boiler)return;
    const control=this.boilerControl(key);if(!control)return;
    const dialog=this.$("#boiler-editor"),el=document.createElement(control.domain==="number"?"input":"select");
    this.boilerEdit={key,id:control.id,state:control.state};
    this.$("#boiler-edit-title").textContent=({target:"Ariston · temperatură fixă",weather:"Ariston · compensare meteo",offset:"Ariston · decalarea curbei",curve:"Ariston · curba meteo"})[key];
    if(control.domain==="number"){el.type="number";el.min=control.lo;el.max=control.hi;el.step=control.step;el.required=true;el.value=Number(control.state);}
    else{for(const option of control.options)el.add(new Option(translate[option]||option,option));el.value=key==="weather"?(control.state==="on"?"off":"on"):control.state;}
    el.id="boiler-edit-value";
    this.$("#boiler-edit-input").replaceChildren(el);
    this.$("#boiler-edit-hint").textContent="Se utilizează limitele și opțiunile raportate de integrarea Ariston.";
    const preview=()=>{
      const valid=this.boilerValueAllowed(control,el.value);
      const changed=control.domain==="number"?Number(control.state)!==Number(el.value):control.state!==el.value;
      this.$("#boiler-edit-apply").disabled=!valid||!changed;
      this.$("#boiler-edit-preview").textContent=valid?(translate[control.state]||control.state)+" → "+(translate[el.value]||el.value):"Valoare neacceptată.";
    };
    el.oninput=preview;el.onchange=preview;preview();dialog.showModal();
  }
  async applyBoiler(){
    if(this.busy||this.transitionBusy()||this.weatherPending?.boiler||this.dialPending?.boiler||!this.boilerEdit)return;
    const {key,id,state}=this.boilerEdit,control=this.boilerControl(key),el=this.$("#boiler-edit-value");
    const status=this.$("#status");
    if(!control||control.id!==id||control.state!==state||!el.reportValidity()||!this.boilerValueAllowed(control,el.value)){
      this.$("#boiler-editor").close();status.textContent="Starea centralei s-a schimbat; redeschide comanda.";this.showActionError("configuration_changed",["Comandă centrală","Boiler command"]);return;
    }
    const value=control.domain==="number"?Number(el.value):el.value;
    this.$("#boiler-editor").close();
    if(key==="weather")return this.writeWeather("boiler",id,value,state);
    this.busy=true;status.textContent="Se așteaptă confirmarea Ariston NET.";
    try{this.refresh();await this.confirmedWrite(id,value,state);status.textContent="Valoarea este confirmată în Home Assistant. Turul efectiv este raportat separat de controler.";}

    catch(e){this.showActionError(e,["Comandă centrală","Boiler command"]);status.textContent="Comandă neconfirmată: "+e.message;}
    finally{this.busy=false;this.refresh();}
  }
  boilerRoot(){
    const ids=Object.keys(this._hass?.states||{}).filter(id=>id.startsWith("sensor.")&&id.endsWith("_ariston_ch_flow_temp"));
    return ids.length===1?ids[0].slice(7,-"_ch_flow_temp".length):null;
  }
  boilerId(suffix,domain="sensor"){
    const root=this.boilerRoot();if(!root)return null;
    const direct=domain+"."+root+"_"+suffix;
    if(this._hass.states[direct])return direct;
    const matches=Object.keys(this._hass.states).filter(id=>id.startsWith(domain+".")&&id.endsWith(root+"_"+suffix));
    return matches.length===1?matches[0]:null;
  }
  boilerCurveId(){
    const root=this.boilerRoot();if(!root)return null;
    // Do not mistake the curve offset for the curve itself.
    const matches=Object.keys(this._hass.states).filter(id=>/^(number|select)\./.test(id)&&id.includes(root)&&/_(heating_curve_1|heating_curve|weather_compensation_curve_1)$/.test(id));
    return matches.length===1?matches[0]:null;
  }
  boilerState(suffix,domain="sensor"){return this._hass.states[this.boilerId(suffix,domain)]?.state;}
  reportedMetric(state,unit,now=Date.now()){
    const en=this.uiLanguage==="en";
    const v=state?.attributes?.unit_of_measurement===unit?number(state?.state):null;
    const stamp=Date.parse(state?.last_reported||state?.last_updated);
    const age=now-stamp;
    const status=v===null?"unavailable":!Number.isFinite(age)||age<0?"unverified":age>900000?"stale":"reported";
    const note=status==="reported"?(en?"Recent HA report":"Raportare HA recentă"):status==="stale"?(en?"Old HA reading":"Valoare HA veche"):status==="unverified"?(en?"HA report time unverified":"Ora raportării HA neconfirmată"):(en?"Unavailable or incompatible unit":"Indisponibil sau unitate incompatibilă");
    const time=Number.isFinite(stamp)?" · "+new Date(stamp).toLocaleString():"";
    return {text:display(v,unit)+(v!==null&&status!=="reported"?" *":""),status,title:note+time};
  }
  // Match the existing engine age/skew gates without creating new sensor reports.
  reportedTemperatureDelta(supply,ret,now=Date.now()){
    const age=s=>now-Date.parse(s?.last_reported||s?.last_updated);
    const valid=s=>s?.attributes?.unit_of_measurement==="°C"&&number(s.state)!==null&&Number.isFinite(age(s))&&age(s)>=0&&age(s)<=900000;
    if(!valid(supply)||!valid(ret)||Math.abs(age(supply)-age(ret))>300000)return null;
    return number(supply.state)-number(ret.state);
  }
  refreshHomeHeat(){
    if(!this._hass||!this._panel?.config?.prefix)return;
    const root=this.boilerRoot(),b=(k,d)=>this.boilerState(k,d),n=k=>number(b(k)),set=(id,value)=>{this.$("#"+id).textContent=value;};
    this.$("#boiler").hidden=!root||!!(this.sourceInventory?.catalog_initialized&&!this.sourceInventory.legacy_boiler_ids?.length);
    const weather=b("automatic_thermoregulation","switch"), flame=b("is_flame_on","binary_sensor");
    const indicator=this.$("#boiler-state");indicator.dataset.state=["on","off"].includes(flame)?flame:"unknown";indicator.setAttribute("aria-label",flame==="on"?"Flacără activă":flame==="off"?"Flacără oprită":"Stare flacără indisponibilă");indicator.title=indicator.getAttribute("aria-label");
    set("boiler-ahs",this.state("ahs")==="on"?"AHS · cerere activă":"AHS · sursă auxiliară");
    const fixed=validTarget(number(b("heating_flow_temperature_1","number"))), effective=validTarget(n("ch_flow_setpoint_temp"));
    set("boiler-goal",display(weather==="off"?fixed:effective,"°C"));
    set("boiler-target-details","");
    set("pdc-target-details","");
    set("boiler-dial-label",weather==="off"?"Țintă manuală":"Tur cerut");
    set("boiler-mode",weather==="on"?"Compensare meteo":weather==="off"?"Temperatură fixă":"Mod indisponibil");
    for(const [key,unit] of [["ch_flow_temp","°C"],["ch_return_temp","°C"],["outside_temp","°C"],["heating_circuit_pressure","bar"],["signal_strength","%"]]){
      const metric=this.reportedMetric(this._hass.states[this.boilerId(key)],unit),node=this.$("#boiler-"+key);
      node.textContent=metric.text;node.title=metric.title;node.dataset.reportStatus=metric.status;
    }
    const delta=this.reportedTemperatureDelta(this._hass.states[this.boilerId("ch_flow_temp")],this._hass.states[this.boilerId("ch_return_temp")]);
    set("boiler-delta",display(delta,"°C"));this.$("#boiler-delta").title=delta===null?(this.uiLanguage==="en"?"Missing, old or unaligned HA temperatures":"Temperaturi HA lipsă, vechi sau nealiniate"):"";
    const curve=this.boilerCurveId(),curveValue=this._hass.states[curve]?.state;
    this.renderDial("boiler",weather==="off"?fixed:effective);
    this.$("#boiler-weather").disabled=!!this.busy||this.transitionBusy()||!this.boilerControl("weather");
    this.$("#boiler-weather").textContent="Compensare meteo: "+(translate[weather]||"—");
    this.$("#boiler-curve").hidden=weather!=="on";
    this.$("#boiler-curve").disabled=true;
    this.$("#boiler-curve").textContent="Curba: setată la centrală";
    this.$("#boiler-offset-row").hidden=weather!=="on";
    this.$("#boiler-offset").disabled=!!this.busy||this.transitionBusy()||!!this.weatherPending?.boiler||!!this.dialPending?.boiler||!this.boilerControl("offset");
    set("boiler-offset",display(number(b("heating_flow_offset_1","number")),"°C"));
    set("boiler-note",weather==="on"?"Curba se configurează pe centrală; din Termic Hub se reglează decalarea.":"Date Ariston NET; actualizarea poate întârzia.");
    const pweather=this.state("weather");
    this.$("#heat-weather").disabled=this.busy||this.transitionBusy()||!this.allowed("weather");
    set("heat-weather","Compensare meteo: "+(translate[pweather]||"—"));
    this.$("#heat-curve").hidden=pweather!=="on";
    this.$("#heat-curve").disabled=this.busy||this.transitionBusy()||!!this.weatherPending?.pdc||!!this.dialPending?.pdc||!this.allowed("curve");
    set("heat-curve","Curba "+(number(this.state("curve"))??"—"));
    this.$("#heat-weather").disabled ||= !!this.weatherPending?.pdc||!!this.dialPending?.pdc;
    this.$("#boiler-weather").disabled ||= !!this.weatherPending?.boiler||!!this.dialPending?.boiler;
    for(const [kind,id,actual] of [["pdc","#heat-weather",pweather],["boiler","#boiler-weather",weather]]){
      const p=this.weatherPending?.[kind];
      if(p)this.$(id).textContent="Compensare meteo: "+(p.value==="on"?"activare":"dezactivare")+" în curs…";
    }
    const min=number(this.state("t4hmin")),a=number(this.state("ambient_temperature_trigger_for_ahs"));
    const source=this.state("ahs")==="on"?"Cerere Ariston":this.state("compressor")==="on"?"Compresor Hyundai activ":"Așteptare / tranziție";
    const actual=min===null||a===null?"Necunoscut":min!==a?"Praguri diferite":a===10?"Centrală":a===-15?"PDC":"Automat";
    set("ahs-state","Configurat: "+actual+" · "+source+" · 3.4 "+display(min,"°C")+" · 7.6 "+display(a,"°C"));
    if(!this.ahsInitialized&&min!==null&&min===a){if(a!==10&&a!==-15)this.$("#ahs-threshold").value=a;this.ahsInitialized=true;}
    const transition=this._hass.states["sensor.homeheat_control_ahs_transition"], running=transition?.state==="applying";
    set("ahs-progress",running?"Comutare în curs…":transition?.state==="error"?(transition.attributes?.message||"Comutare neconfirmată"):"");
    const op=this.state("mode");
    set("operation-value",({Heat:"Încălzire",Cool:"Răcire",Auto:"Auto"})[op]||"Indisponibil");
    set("operation-icon",({Heat:"☀",Cool:"❄",Auto:"◉"})[op]||"—");
    set("source-value",min!==null&&min===a?actual+" · "+display(a,"°C"):actual);
    this.$("#operation-picker").disabled=!!this.busy||running||!!this.weatherPending?.pdc||!!this.dialPending?.pdc||!this.allowed("mode")||this.state("defrost")!=="off";
    this.$("#source-picker").disabled=!!this.busy||running||this.state("mode")!=="Heat"||this.state("defrost")!=="off";
    const heat=this._hass.states["switch."+this._panel.config.prefix+"_water_flow_temperature_control_zone_1"]?.state;
    set("ahs-note",min!==a?"Praguri diferite · sincronizează prin selectarea sursei.":heat==="off"?"Încălzire Hyundai OFF · selectează sursa pentru reactivare.":"");
    if(this.page==="learning"){
      const area=this.$("#learning-boiler"),model=this._hass.states[this._panel.config.learning_entity]?.attributes?.system_insights;
      area.replaceChildren();
      const current=document.createElement("p");current.textContent="Ariston acum · tur "+display(n("ch_flow_temp"),"°C")+" · retur "+display(n("ch_return_temp"),"°C")+" · "+(flame==="on"?"flacără activă":flame==="off"?"flacără oprită":"stare necunoscută");area.append(current);
      for(const source of ["PDC","AHS"]){
        const title=document.createElement("h3");title.textContent=source==="PDC"?"Învățare · Hyundai":"Învățare · Ariston";area.append(title);
        const rows=model?.[source]||[];
        if(!rows.length){const line=document.createElement("p");line.textContent="Istoric comparabil insuficient.";area.append(line);}
        for(const row of rows){
          const line=document.createElement("p");line.textContent=row.regime+" · "+row.hours+" ore observate · ΔT median "+row.delta+" °C · abatere tur "+row.gap+" °C · eșantioane active "+row.observed_active_percent+"%"+(row.room_rate==null?"":" · ritm interior "+row.room_rate+" °C/h");area.append(line);
        }
      }
    }
    if(this.page.startsWith("boiler-"))this.refreshBoilerSettings();
  }
  buildBoilerSettings(){
    const root=this.$("#boiler-settings-list");root.replaceChildren();this.boilerRows=[];
    const key=this.boilerRoot(),settings=this.page==="boiler-settings";
    this.$("#boiler-settings-title").textContent=settings?"Ariston · Parametri":"Ariston · Diagnostic";
    if(!key){root.textContent="Centrala Ariston nu este asociată univoc.";return;}
    for(const [id,s] of Object.entries(this._hass.states).sort(([a],[b])=>a.localeCompare(b))){
      const stem=key.replace(/_ariston$/,"");
      const name=id.split(".")[1];
      if(!id.includes(key+"_")&&!([ "climate","water_heater"].includes(id.split(".")[0])&&(name===stem||/^\d+$/.test(name.slice(stem.length+1))&&name.startsWith(stem+"_"))))continue;
      const domain=id.split(".")[0],writable=["number","select","switch","climate","water_heater"].includes(domain);
      if(settings!==writable)continue;
      const row=document.createElement("div");row.className="row";
      const label=document.createElement("span");label.className="item-text";label.textContent=s.attributes.friendly_name||id;
      const button=document.createElement("button");button.onclick=()=>this.moreInfo(id);
      row.append(label,button);root.append(row);this.boilerRows.push([id,button]);
    }
    if(!this.boilerRows.length)root.textContent="Nicio entitate disponibilă.";
    this.refreshBoilerSettings();
  }
  refreshBoilerSettings(){
    for(const [id,node] of this.boilerRows||[]){
      const s=this._hass.states[id];node.textContent=usable(s?.state)?(translate[s.state]||s.state)+(s.attributes.unit_of_measurement?" "+s.attributes.unit_of_measurement:""):"—";
      node.disabled=!usable(s?.state);
    }
  }
  async confirmedWrite(id,value,expected,options={}){
    const ha=this._hass,domain=id.split(".")[0];
    const current=await bounded(()=>ha.callApi("GET","states/"+id),10000,"Citire HA expirată.");
    if(!usable(current?.state))throw Error("Entitate indisponibilă: "+id);
    if(expected!==undefined&&current.state!==expected)throw Error("Valoarea a fost modificată între timp: "+id);
    if(domain==="number"&&(!Number.isFinite(value)||!Number.isFinite(Number(current.attributes.min))||!Number.isFinite(Number(current.attributes.max))||value<Number(current.attributes.min)||value>Number(current.attributes.max)))throw Error("Valoare neacceptată: "+id);
    if(domain==="number"&&(!Number.isFinite(Number(current.attributes.step))||Number(current.attributes.step)<=0||!aligned(value,Number(current.attributes.min),Number(current.attributes.step))))throw Error("Pas numeric neacceptat: "+id);
    if(domain==="switch"&&!["on","off"].includes(value))throw Error("Stare invalidă.");
    if(domain==="select"&&(!Array.isArray(current.attributes.options)||!current.attributes.options.includes(value)))throw Error("Opțiune invalidă.");
    if(String(current.state)===String(value)||(domain==="number"&&Number(current.state)===value))return;
    const call=domain==="number"?()=>ha.callService(domain,"set_value",{entity_id:id,value}):domain==="switch"?()=>ha.callService(domain,value==="on"?"turn_on":"turn_off",{entity_id:id}):domain==="select"?()=>ha.callService(domain,"select_option",{entity_id:id,option:value}):null;
    if(call)await bounded(call,30000,"Serviciul HA nu a răspuns în 30 s; verifică starea înainte de repetare.");
    else throw Error("Tip de comandă nesuportat.");
    const ariston=id.includes("_ariston_"),start=Date.now(),until=start+(ariston?(options.weather?90000:120000):20000);
    let requestedRefresh=false;
    const matches=s=>domain==="number"?Number(s?.state)===value:s?.state===value;
    while(Date.now()<until){
      if(matches(this._hass.states?.[id]))return;
      const observed=await bounded(()=>this._hass.callApi("GET","states/"+id),10000,"Citire HA expirată.");
      if(matches(observed))return;
      if(ariston&&options.weather&&!requestedRefresh&&Date.now()-start>=5000){
        requestedRefresh=true;
        // Request one native refresh, not repeated cloud polling or another setting write.
        bounded(()=>this._hass.callService("homeassistant","update_entity",{entity_id:id}),10000,"Recitire expirată.").catch(()=>{});
      }
      await new Promise(resolve=>setTimeout(resolve,ariston?3000:1000));
    }
    throw Error("Confirmarea nu a sosit în intervalul de verificare; ultima valoare raportată rămâne afișată. "+id);
  }
  async refreshEquipment(){
    if(this.equipmentRefreshing||this.busy||this.transitionBusy()||this.sourceCommandBusy)return;
    const button=this.$("#refresh-equipment"),status=this.$("#status");
    this.equipmentRefreshing=true;button.disabled=true;button.setAttribute("aria-busy","true");
    const states=this._hass?.states||{},prefix=this._panel?.config?.prefix;
    const ids=new Set(prefix?["flow","back","outside","freq","freq_target","compressor","defrost","ahs","manual","calculated","curve","weather","mode"].map(k=>this.id(k)).filter(id=>states[id]):[]);
    for(const [suffix,domain] of [["ch_flow_temp","sensor"],["ch_return_temp","sensor"],["ch_flow_setpoint_temp","sensor"],["is_flame_on","binary_sensor"],["automatic_thermoregulation","switch"]]){const id=this.boilerId(suffix,domain);if(id&&states[id])ids.add(id);}
    for(const b of this.sourceInventory?.bindings||[])if(states[b.entity_id])ids.add(b.entity_id);
    try{
      // update_entity is a request for telemetry refresh, never a setting write.
      if(ids.size)await bounded(()=>this._hass.callService("homeassistant","update_entity",{entity_id:[...ids]}),30000,"Recitire expirată.");
      this.inventoryCardsKey=null;await this.loadInventory(false);this.refresh();
      status.textContent=this.uiText("Recitire solicitată. Se afișează ultimele valori raportate de integrări.");
    }catch(e){this.showActionError(e,["Recitire","Refresh"]);status.textContent=this.uiText("Recitire neconfirmată: ")+(e.message||"");}
    finally{this.equipmentRefreshing=false;button.disabled=false;button.removeAttribute("aria-busy");}
  }
  async refreshTargets(){
    if(this.busy||this.transitionBusy())return;
    const ids=[this.id("manual"),this.id("calculated"),this.boilerId("heating_flow_temperature_1","number"),this.boilerId("ch_flow_setpoint_temp")].filter(id=>id&&this._hass.states[id]);
    if(!ids.length)return;
    try{await this._hass.callService("homeassistant","update_entity",{entity_id:ids});this.$("#status").textContent="Cerere de recitire trimisă. Valorile se actualizează când integrarea raportează date noi.";}catch(e){this.showActionError(e,["Recitire","Refresh"]);this.$("#status").textContent="Recitire indisponibilă: "+e.message;}
  }
  ahsReason(mode,threshold=number(this.$("#ahs-threshold").value)){
    const outside=number(this.state("outside")),min=number(this.state("t4hmin")),a=number(this.state("ambient_temperature_trigger_for_ahs"));
    try{
      const operations=planAhs(mode,outside,threshold,min,a);
      if(operations.some(op=>!this.validNumber(op.key,String(op.value))))throw Error("Limitele raportate nu permit comanda.");
      if(this.state("mode")!=="Heat")throw Error("Modul Heat este obligatoriu.");
      if(this.state("defrost")!=="off")throw Error("Degivrare activă sau indisponibilă.");
      const heat=this._hass.states["switch."+this._panel.config.prefix+"_water_flow_temperature_control_zone_1"]?.state;
      if(!["on","off"].includes(heat))throw Error("Stare încălzire indisponibilă.");
      const ceiling=number(this._hass.states["number."+this._panel.config.prefix+"_t4hmax"]?.state);
      if(ceiling===null||outside>=ceiling||(mode==="weather"?threshold:mode==="gas"?10:-15)>=ceiling)throw Error("Limită T4HMAX indisponibilă sau depășită.");
      return "";
    }catch(e){return e.message;}
  }
  showChoices(kind){
    if(this.busy||this.transitionBusy())return;
    if(kind==="operation"&&this.$("#operation-picker").disabled||kind==="source"&&this.$("#source-picker").disabled)return;
    const dialog=this.$("#choice-picker"),list=this.$("#choice-list");
    this.choiceKind=kind;this.$("#choice-threshold").hidden=kind!=="source";
    this.$("#choice-title").textContent=kind==="operation"?"Mod de funcționare":"Sursă de căldură";
    this.$("#choice-help").textContent=kind==="operation"?"Modul controlează Hyundai. AHS poate fi selectat numai în încălzire.":"Hyundai rămâne ON. Curbele și temperaturile nu se modifică.";
    const min=number(this.state("t4hmin")),a=number(this.state("ambient_temperature_trigger_for_ahs"));
    const selected=kind==="operation"?this.state("mode"):min===a&&a!==null?(a===10?"gas":a===-15?"pdc":"weather"):null;
    const threshold=number(this.$("#ahs-threshold").value);
    const entries=kind==="operation"?[["Auto","◉","Auto",""],["Cool","❄","Răcire",""],["Heat","☀","Încălzire",""]]:[["weather","☀","Automat",display(threshold,"°C")],["gas","♨","Centrală","+10 °C"],["pdc","▣","Pompă de căldură","−15 °C"]];
    list.replaceChildren();
    for(const [value,icon,label,detail] of entries){
      const reason=kind==="operation"?(!this.options("mode").includes(value)?"Mod neexpus de echipament.":""):this.ahsReason(value);
      const button=document.createElement("button");button.type="button";button.className="choice-item";
      if(kind==="source")button.dataset.ahs=value;else button.dataset.operation=value;
      button.setAttribute("aria-pressed",String(value===selected));button.disabled=!!reason;
      const symbol=document.createElement("span");symbol.className="choice-icon";symbol.textContent=icon;symbol.setAttribute("aria-hidden","true");
      const content=document.createElement("span");content.textContent=label;
      if(detail||reason||kind==="source"){const small=document.createElement("small");small.textContent=reason||detail;content.append(small);}
      const mark=document.createElement("span");mark.textContent=value===selected?"✓":"›";mark.setAttribute("aria-hidden","true");
      button.append(symbol,content,mark);
      button.onclick=()=>{dialog.close();if(kind==="source")this.openAhs(value);else this.openOperation(value);};
      list.append(button);
    }
    dialog.showModal();
  }
  refreshSourceChoice(){
    const threshold=number(this.$("#ahs-threshold").value);
    for(const button of this.shadowRoot.querySelectorAll("[data-ahs]")){
      const mode=button.dataset.ahs,reason=this.ahsReason(mode,threshold);
      button.disabled=!!reason||!!this.busy||this.transitionBusy();
      button.querySelector("small").textContent=reason||(mode==="weather"?display(threshold,"°C"):mode==="gas"?"+10 °C":"−15 °C");
    }
  }
  openOperation(value){
    const original=this.state("mode");
    if(this.busy||this.transitionBusy()||this.weatherPending?.pdc||this.dialPending?.pdc||this.state("defrost")!=="off"||!this.options("mode").includes(value)||!this.allowed("mode")||value===original)return;
    const label=({Heat:"Încălzire",Cool:"Răcire",Auto:"Auto"})[value];
    this.pendingChoice={kind:"operation",value,original};
    this.$("#ahs-confirm-title").textContent="Schimbi modul de funcționare?";
    this.$("#ahs-confirm-text").textContent="Ești sigur că vrei să selectezi modul "+label+"?"+(value!=="Heat"?" Comenzile AHS și reglajul turului de încălzire devin indisponibile.":"");
    this.$("#ahs-confirm").showModal();
  }
  async applyOperation(value,original){
    const report=t=>{this.$("#status").textContent=t;};
    if(this.busy||this.transitionBusy()||this.weatherPending?.pdc||this.dialPending?.pdc||this.state("defrost")!=="off"||!this.options("mode").includes(value)||this.state("mode")!==original||value===original)return;
    this.busy=true;
    try{this.refresh();report("Se schimbă modul Hyundai…");await this.confirmedWrite(this.id("mode"),value,original);report("Mod de funcționare confirmat.");}
    catch(e){this.showActionError(e,["Mod de funcționare","Operating mode"]);report("Mod neconfirmat: "+(e.message||e));}
    finally{this.busy=false;this.refresh();}
  }
  openAhs(mode){
    if(this.busy||this.transitionBusy()||this.ahsReason(mode))return;
    const threshold=number(this.$("#ahs-threshold").value);
    this.pendingChoice={kind:"source",value:mode,threshold};
    const target=mode==="weather"?threshold:mode==="gas"?10:-15;
    this.$("#ahs-confirm-title").textContent="Schimbi sursa de căldură?";
    this.$("#ahs-confirm-text").textContent=({weather:"Automat",gas:"Centrală",pdc:"Pompă de căldură"}[mode])+" · 3.4 și 7.6 = "+target+" °C. Hyundai rămâne ON. Reglajele manual/meteo rămân neschimbate.";
    this.$("#ahs-confirm").showModal();
  }
  async applyAhs(mode,threshold=number(this.$("#ahs-threshold").value)){
    if(this.busy||this.transitionBusy())return;
    const reason=this.ahsReason(mode,threshold),report=t=>{this.$("#status").textContent=t;};
    if(reason){report(reason);this.showActionError(reason,["Comutare sursă","Heat source switching"]);return;}
    this.busy=true;
    try{
      this.refresh();
      await this._hass.callService("hyundai_controller","select_heat_source",{mode,threshold});
      report("Cerere trimisă. Urmărește progresul în cardul Hyundai.");
    }catch(e){this.showActionError(e,["Comutare sursă","Heat source switching"]);report("Comutare neinițiată: "+e.message);}
    finally{this.busy=false;this.refresh();}
  }

  dialConfig(kind){
    if(kind==="boiler"){
      const id=this.boilerId("heating_flow_temperature_1","number"),entity=this._hass.states[id],attrs=entity?.attributes||{};
      return {id,lo:number(attrs.min),hi:number(attrs.max),step:number(attrs.step),state:entity?.state,editable:!!this.boilerControl("target")};
    }
    const [lo,hi]=this.limits(),attrs=this.entity("manual")?.attributes||{},step=number(attrs.step);
    return {id:this.id("manual"),lo,hi,step,state:this.state("manual"),editable:this.allowed("manual")&&this.state("defrost")==="off"};
  }
  dialElement(kind){return this.$(kind==="pdc"?"#pdc-dial":"#boiler-dial");}
  dialEditable(kind,c){
    return c.editable&&!this.busy&&!this.transitionBusy()&&!this.weatherPending?.[kind]&&!this.dialPending?.[kind]&&[c.lo,c.hi,c.step,number(c.state)].every(Number.isFinite)&&c.hi>c.lo&&c.step>0&&Number(c.state)>=c.lo&&Number(c.state)<=c.hi;
  }
  renderDial(kind,value){
    const el=this.dialElement(kind),c=this.dialConfig(kind),editable=this.dialEditable(kind,c);
    const drag=this.dragDial;
    if(drag?.kind===kind&&(!editable||drag.original!==c.state||drag.lo!==c.lo||drag.hi!==c.hi||drag.step!==c.step))this.dragDial=null;
    const pending=this.dialPending?.[kind];
    const current=this.dragDial?.kind===kind?this.dragDial.value:pending&&c.editable?pending.value:value;
    const fraction=Number.isFinite(current)&&Number.isFinite(c.lo)&&Number.isFinite(c.hi)&&c.hi>c.lo?Math.max(0,Math.min(1,(current-c.lo)/(c.hi-c.lo))):0;
    el.querySelector(".ring-value").setAttribute("stroke-dasharray",(fraction*75)+" 100");
    const handle=el.querySelector(".ring-handle"),angle=(135+270*fraction)*Math.PI/180;
    handle.setAttribute("cx",100+87*Math.cos(angle));handle.setAttribute("cy",100+87*Math.sin(angle));handle.toggleAttribute("hidden",!editable);
    el.dataset.editable=String(editable);el.tabIndex=editable?0:-1;el.setAttribute("aria-disabled",String(!editable));
    el.setAttribute("role",editable?"slider":"img");el.setAttribute("aria-label",kind==="pdc"?"Temperatură tur Hyundai":"Temperatură tur Ariston");
    for(const [key,v] of [["aria-valuemin",c.lo],["aria-valuemax",c.hi],["aria-valuenow",current]]){
      if(editable&&Number.isFinite(v))el.setAttribute(key,v);else el.removeAttribute(key);
    }
    if(this.dragDial?.kind===kind||pending&&c.editable)el.querySelector("strong").textContent=display(current,"°C");
    el.toggleAttribute("aria-busy",!!pending);
    el.title=pending?"Se salvează "+display(pending.value,"°C")+"…":editable?"Glisează pentru reglare directă":"";
  }
  pointerValue(kind,e,c){
    const rect=this.dialElement(kind).getBoundingClientRect();
    const x=e.clientX-rect.left-rect.width/2,y=e.clientY-rect.top-rect.height/2;
    let angle=(Math.atan2(y,x)*180/Math.PI-135+360)%360;
    if(angle>270)angle=angle<315?270:0;
    return snapDial(c.lo+angle/270*(c.hi-c.lo),c.lo,c.hi,c.step);
  }
  setupDial(kind){
    const el=this.dialElement(kind);
    el.onpointerdown=e=>{
      const c=this.dialConfig(kind);if(!this.dialEditable(kind,c)||e.button!==0)return;
      const rect=el.getBoundingClientRect(),radius=Math.hypot(e.clientX-rect.left-rect.width/2,e.clientY-rect.top-rect.height/2);
      if(radius<rect.width*.31||radius>rect.width*.53)return;
      e.preventDefault();el.setPointerCapture(e.pointerId);
      this.dragDial={kind,pointer:e.pointerId,original:c.state,lo:c.lo,hi:c.hi,step:c.step,value:this.pointerValue(kind,e,c)};
      this.renderDial(kind,this.dragDial.value);
    };
    el.onpointermove=e=>{const d=this.dragDial;if(d?.kind!==kind||d.pointer!==e.pointerId)return;d.value=this.pointerValue(kind,e,d);this.renderDial(kind,d.value);};
    el.onpointerup=e=>{
      const d=this.dragDial;if(d?.kind!==kind||d.pointer!==e.pointerId)return;
      this.dragDial=null;if(Number(d.original)!==d.value)this.commitDial(kind,d.value,d.original);else this.refresh();
    };
    el.onpointercancel=()=>{this.dragDial=null;this.refresh();};
    el.onlostpointercapture=()=>{if(this.dragDial?.kind===kind){this.dragDial=null;this.refresh();}};
    el.onkeydown=e=>{
      const c=this.dialConfig(kind);if(!this.dialEditable(kind,c))return;
      if(["ArrowUp","ArrowRight","ArrowDown","ArrowLeft","Home","End"].includes(e.key)){
        e.preventDefault();const n=Number(c.state),v=e.key==="Home"?c.lo:e.key==="End"?c.hi:n+(["ArrowUp","ArrowRight"].includes(e.key)?1:-1)*c.step;
        this.commitDial(kind,snapDial(v,c.lo,c.hi,c.step),c.state);
      }
    };
  }
  async commitDial(kind,value,original){
    const c=this.dialConfig(kind);
    if(!this.dialEditable(kind,c)||c.state!==original||!Number.isFinite(value)||value<c.lo||value>c.hi||!aligned(value,c.lo,c.step)){this.refresh();return;}
    if(Number(original)===value){this.refresh();return;}
    this.dialPending??={};this.dialPending[kind]={value,original};
    const report=t=>{this.$("#status").textContent=t;};
    const weatherId=kind==="pdc"?this.id("weather"):this.boilerId("automatic_thermoregulation","switch");
    try{
      this.refresh();report("Se salvează temperatura "+display(value,"°C")+"…");
      const mode=await bounded(()=>this._hass.callApi("GET","states/"+weatherId),10000,"Citire regim expirată.");
      if(mode?.state!=="off")throw Error("Regimul manual nu mai este activ.");
      await this.confirmedWrite(c.id,value,original);
      report("Temperatură confirmată: "+display(value,"°C"));
    }catch(e){this.showActionError(e,["Temperatură tur","Supply target"]);report("Temperatură neconfirmată: "+(e.message||e));}
    finally{delete this.dialPending[kind];this.refresh();}
  }
  toggleWeather(kind){
    if(this.busy||this.transitionBusy()||this.weatherPending?.[kind]||this.dialPending?.[kind])return;
    if(kind==="pdc"){this.edit("weather");const el=this.$("#editor label").firstChild;if(el&&this.$("#editor").open){el.value=this.state("weather")==="on"?"off":"on";el.oninput();}}
    else this.editBoiler("weather");
  }
  async writeWeather(kind,id,value,original){
    this.weatherPending??={};if(this.weatherPending[kind]||this.dialPending?.[kind])return;
    this.weatherPending[kind]={id,value};
    const report=t=>{this.$("#status").textContent=t;};
    try{
      this.refresh();report("Se schimbă compensarea meteo…");
      await this.confirmedWrite(id,value,original,{weather:true,kind});
      report("Compensare meteo confirmată în Home Assistant.");
    }catch(e){this.showActionError(e,["Compensare meteo","Weather compensation"]);report("Compensare neconfirmată: "+(e.message||e));}
    finally{delete this.weatherPending[kind];this.refresh();}
  }

  primaryPowerSource(){
    const prefix=this._panel?.config?.prefix;
    const matches=(this.sourceInventory?.sources||[]).filter(s=>prefix&&s.hub_source?.prefix===prefix);
    return matches.length===1?matches[0]:null;
  }
  primaryPowerReading(now=Date.now()){
    const source=this.primaryPowerSource();
    if(!source){this.lastDialPower=null;return {watts:null,status:"source_unavailable"};}
    const bindings=(this.sourceInventory?.bindings||[]).filter(b=>b.group==="sources"&&b.owner_id===source.id&&b.role==="electrical_power");
    if(bindings.length!==1){this.lastDialPower=null;return {watts:null,status:bindings.length?"ambiguous":"unmapped",source};}
    const id=bindings[0].entity_id,state=this._hass?.states?.[id];
    const result={watts:null,source,entity_id:id};
    const owner=this._panel?.config?.entry_id;
    if(this.lastDialPower?.entity_id!==id||this.lastDialPower?.source_id!==source.id||this.lastDialPower?.owner!==owner)this.lastDialPower=null;
    const old=()=>this.lastDialPower&&this.lastDialPower.stamp<=now?{last_known_watts:this.lastDialPower.watts,last_known_at:this.lastDialPower.stamp}:{};
    if(!state||!usable(state.state))return {...result,...old(),status:"unavailable"};
    if(!id.startsWith("sensor.")||!["W","kW"].includes(state.attributes?.unit_of_measurement)){this.lastDialPower=null;return {...result,status:"invalid_unit"};}
    const stamp=Date.parse(state.last_reported||state.last_updated);
    if(!Number.isFinite(stamp)||now-stamp< -5000)return {...result,...old(),status:"stale"};
    const raw=number(state.state);
    if(raw===null||raw<0)return {...result,...old(),status:"invalid_value"};
    const watts=raw*(state.attributes.unit_of_measurement==="kW"?1000:1);
    if(!Number.isFinite(watts))return {...result,...old(),status:"invalid_value"};
    if(stamp<=now&&(!this.lastDialPower||stamp>=this.lastDialPower.stamp))this.lastDialPower={owner,source_id:source.id,entity_id:id,stamp,watts:Math.round(watts)};
    if(now-stamp>180000)return {...result,...old(),status:"stale"};
    return {...result,watts:Math.round(watts),status:"reported"};
  }
  primaryElectricalPower(now=Date.now()){return this.primaryPowerReading(now).watts;}
  refreshDialPower(){
    const node=this.$("#dial-power");if(!node)return;
    const reading=this.primaryPowerReading(),watts=reading.watts;
    const historical=watts===null&&Number.isFinite(reading.last_known_watts);
    node.textContent=watts!==null?watts+" W":historical?reading.last_known_watts+" W*":"— W";node.dataset.valid=String(watts!==null);
    node.dataset.historical=String(historical);
    const en=this.uiLanguage==="en",label=en?"Instant electrical power":"Putere electrică instantanee";
    const reasons={source_unavailable:["Catalog surse indisponibil","Source catalog unavailable"],unmapped:["Senzor de putere neasociat","Power sensor not linked"],ambiguous:["Mapare ambiguă","Ambiguous mapping"],unavailable:["Senzor indisponibil","Sensor unavailable"],invalid_unit:["Unitate incompatibilă (necesar W/kW)","Incompatible unit (W/kW required)"],stale:["Citire veche sau timestamp indisponibil","Stale reading or unavailable timestamp"],invalid_value:["Citire invalidă","Invalid reading"]};
    let reason=reasons[reading.status]?.[en?1:0]||label;
    if(reading.entity_id&&watts===null)reason+=" · "+(en?"Sensor remains linked: ":"Senzorul rămâne asociat: ")+reading.entity_id;
    if(historical)reason+=" · "+(en?"* Last reading, not live: ":"* Ultima citire, nu valoare live: ")+new Date(reading.last_known_at).toLocaleString();
    node.setAttribute("aria-label",label+": "+node.textContent);node.title=reason;
    const note=this.$("#dial-power-note"),status=this.$("#dial-power-status"),button=this.$("#dial-power-configure");
    if(!note||!status||!button)return;
    note.hidden=watts!==null;status.textContent=reason;
    button.hidden=!["unmapped","ambiguous","invalid_unit"].includes(reading.status)||!reading.source||!this._hass?.user?.is_admin;
    button.textContent=en?"Select power sensor":"Asociază senzorul de putere";
  }
  openDialPowerSettings(){
    const source=this.primaryPowerSource(),inv=this.sourceInventory;
    if(!source||!this._hass?.user?.is_admin||!inv?.revision)return;
    const dialog=this.$("#power-meter-editor"),select=this.$("#power-meter-select"),save=this.$("#power-meter-save"),status=this.$("#power-meter-result");
    if(dialog.open)return;
    const en=this.uiLanguage==="en",t=(ro,english)=>en?english:ro;
    this.$("#power-meter-heading").textContent=t("Senzor putere electrică","Electrical power sensor");
    this.$("#power-meter-help").textContent=source.name+" · "+t("Doar monitorizare. Nu modifică algoritmul termic, debitele sau comenzile pompei.","Monitoring only. Does not change thermal learning, flows or equipment controls.");
    select.replaceChildren(new Option(t("Fără senzor","No sensor"),""));
    const selected=(inv.bindings||[]).find(b=>b.group==="sources"&&b.owner_id===source.id&&b.role==="electrical_power")?.entity_id||"";
    const excluded=new Set((inv.bindings||[]).filter(b=>b.role==="thermal_power"||(b.role==="electrical_power"&&b.owner_id!==source.id)).map(b=>b.entity_id));
    for(const [id,s] of Object.entries(this._hass.states).filter(([id,s])=>id.startsWith("sensor.")&&!excluded.has(id)&&["W","kW"].includes(s.attributes?.unit_of_measurement)).sort((a,b)=>(a[1].attributes.friendly_name||a[0]).localeCompare(b[1].attributes.friendly_name||b[0])))select.add(new Option((s.attributes.friendly_name||id)+" · "+id,id));
    if(selected&&![...select.options].some(o=>o.value===selected))select.add(new Option(selected+" · —",selected));
    select.value=selected;status.textContent="";save.disabled=false;save.textContent=t("Salvează","Save");
    dialog.querySelector("form").onsubmit=async e=>{
      e.preventDefault();if(save.disabled)return;save.disabled=true;status.textContent="";
      try{
        this.sourceInventory=await this._hass.callWS({type:"hyundai_controller/source_save",entry_id:this._panel.config.entry_id,revision:inv.revision,payload:{power_meter:{source_id:source.id,entity_id:select.value||null}}});
        dialog.close();this.refresh();
      }catch(err){this.showActionError(err,["Asociere contor","Meter mapping"]);status.textContent=t("Asociere neconfirmată: ","Mapping not confirmed: ")+(err.message||"—");}
      finally{save.disabled=false;}
    };
    dialog.showModal();
  }
  pumpTitle() {
    const {pump_name, prefix} = this._panel.config;
    const source=this.sourceInventory?.sources?.find(s=>s.hub_source?.prefix===prefix);
    const name = source?.name || pump_name?.trim() || "Hyundai";
    if (/\d\s*kW\b/i.test(name)) return name;
    const read = suffix => this._hass.states["sensor." + prefix + "_" + suffix]?.state;
    const kw = number(read("unit_capacity"));
    if (read("home_appliance_sub_type") !== "R32" || read("home_appliance_type") !== "Air to water heat pump" ||
        !Number.isInteger(kw) || kw < 4 || kw > 30) return name;
    return name + " " + kw + " kW";
  }
  openSetup(kind, sourceId) {
    const dlg = this.$("#setup"), config = this._panel.config;
    const choice = this.$("#choice"), name = this.$("#custom-name");
    const isPump = kind === "pump", isMeter = kind === "meter";
    this.setupKind = kind;
    this.removeSource = sourceId;
    const removing = kind === "remove";
    dlg.querySelector("[type=submit]").textContent = removing ? "Elimină din medie" : "Salvează";
    dlg.querySelector("h2").textContent = removing ? "Elimini sursa din medie?" : isPump ? "Numele pompei" : isMeter ? "Contor de energie" : "Adaugă senzor interior";
    dlg.querySelector("p").textContent = removing ? config.temperatures[sourceId] + " · " + sourceId : "";
    choice.hidden = this.$("#choice-label").hidden = isPump || removing;
    choice.required = kind === "temperature";
    this.$("#choice-label").htmlFor = "choice";
    this.$("#choice-label").textContent = isMeter ? "Sursa energiei electrice" : "Temperatura măsurată";
    choice.replaceChildren(new Option(isMeter ? "Contorul 3DS Modbus" : "Alege senzorul sau termostatul", ""));
    if (!isPump && !removing) {
      for (const [id, state] of Object.entries(this._hass.states).sort(([a],[b]) => a.localeCompare(b))) {
        const unit = state.attributes.unit_of_measurement;
        const eligible = isMeter ? id.startsWith("sensor.") && ["Wh","kWh","MWh"].includes(unit)
          : id !== config.mean && !Object.hasOwn(config.temperatures || {}, id) &&
            (id.startsWith("climate.") || (id.startsWith("sensor.") && ["°C","°F","K"].includes(unit)));
        if (eligible || (isMeter && id === config.meter)) choice.add(new Option(state.attributes.friendly_name || id, id));
      }
      if (isMeter && config.meter && ![...choice.options].some(o => o.value === config.meter)) choice.add(new Option(config.meter, config.meter));
      choice.value = isMeter ? config.meter || "" : "";
    }
    name.hidden = this.$("#name-label").hidden = isMeter || removing;
    name.required = !isMeter && !removing;
    this.$("#name-label").textContent = isPump ? "Marcă și putere nominală" : "Nume afișat";
    name.placeholder = isPump ? "De exemplu, Hyundai 6 kW" : "De exemplu, Living";
    name.value = isPump ? config.pump_name || "Hyundai" : "";
    dlg.showModal();
  }
  async saveSetup() {
    const dlg = this.$("#setup"), form = dlg.querySelector("form");
    const submit = form.querySelector("[type=submit]");
    if (submit.disabled || !form.reportValidity()) return;
    const kind = this.setupKind, choice = this.$("#choice").value, name = this.$("#custom-name").value.trim();
    const payload = kind === "remove" ? {source: this.removeSource} : kind === "meter" ? (choice ? {meter: choice} : {}) :
      kind === "pump" ? {pump_name: name} : {source: choice, name};
    const endpoint = "config/config_entries/options/flow";
    submit.disabled = true;
    try {
      const flow = await this._hass.callApi("POST", endpoint, {handler: this._panel.config.entry_id});
      if (flow.type !== "menu") throw new Error("Configurarea nu este disponibilă.");
      const path = endpoint + "/" + flow.flow_id;
      const step = await this._hass.callApi("POST", path, {next_step_id: kind});
      if (step.step_id !== kind) throw new Error("Verifică versiunea integrării.");
      const result = await this._hass.callApi("POST", path, payload);
      if (result.type !== "create_entry") throw new Error("Verifică selecția și numele introdus.");
      dlg.close();
      if (kind === "temperature" || kind === "remove") history.replaceState(history.state,"","#senzori-interiori");
      window.location.reload();
    } catch (error) {this.showActionError(error,["Salvare configurare","Save configuration"]);
      dlg.querySelector("p").textContent = error.message || "Salvarea a eșuat. Verifică accesul de administrator.";
    } finally { submit.disabled = false; }
  }

  async loadInventory(showEditor=false){
    if(!this._hass?.user?.is_admin||!this._panel?.config?.entry_id)return;
    if(this.inventoryLoading){
      this.inventoryQueued=true;
      this.inventoryQueuedEditor=!!(this.inventoryQueuedEditor||showEditor);
      return;
    }
    this.inventoryLoading=true;this.inventoryRequested=true;
    const owner=this._panel.config.entry_id, previousInventory=this.sourceInventory;
    const note=this.$("#source-catalog-note");if(showEditor)note.textContent="Se citește configurația…";
    try{
      const inventory=await this._hass.callWS({type:"hyundai_controller/source_inventory",entry_id:owner});
      if(!this._hass?.user?.is_admin||this._panel?.config?.entry_id!==owner)return;
      // A save may have returned a newer mapping while this read was in flight.
      if(this.sourceInventory!==previousInventory){this.inventoryQueued=true;this.inventoryQueuedEditor=!!(this.inventoryQueuedEditor||showEditor);return;}
      this.sourceInventory=inventory;
      this.refreshDialPower();
      this.renderInventoryCards();if(this._panel.config.prefix){this.$("#primary-legacy .console").hidden=!!(inventory.catalog_initialized&&!inventory.sources.some(s=>s.hub_source?.prefix===this._panel.config.prefix));this.$("#boiler").hidden=!this.boilerRoot()||!!(inventory.catalog_initialized&&!inventory.legacy_boiler_ids?.length);}if(showEditor||this.page==="source-catalog")this.renderInventoryList();if(this.page==="costs"){this.extraKey=null;this.renderExtra();}
      note.textContent="";
    }catch(e){if(showEditor||this.page==="source-catalog"){
      note.textContent=this.uiText("Catalogul echipamentelor este indisponibil. Reîncarcă integrarea și verifică jurnalul.")+" "+(e.message||"");
      this.$("#source-catalog-list").replaceChildren();
      for(const id of ["#source-add","#device-add","#catalog-export","#catalog-review"])this.$(id).disabled=true;
    }}finally{
      this.inventoryLoading=false;
      if(this.inventoryQueued){
        const editor=this.inventoryQueuedEditor;
        this.inventoryQueued=false;this.inventoryQueuedEditor=false;
        await this.loadInventory(editor);
      }
    }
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
  // Live source values follow HA state events, not inventory overview requests.
  // Updating text in place preserves focused controls, expanded details and scroll.
  refreshSourceTelemetry(root){
    const en=this.uiLanguage==="en";
    for(const node of root.querySelectorAll("[data-live-source-entity]")){
      const state=this._hass?.states?.[node.dataset.liveSourceEntity];
      const value=state&&usable(state.state)?state.state+(state.attributes?.unit_of_measurement?" "+state.attributes.unit_of_measurement:""):(en?"Unknown":"Necunoscut");
      if(node.textContent!==value)node.textContent=value;
      const stamp=state?.last_reported||state?.last_updated;
      const time=Date.parse(stamp);
      const note=Number.isFinite(time)?(state.last_reported?(en?"Last HA report: ":"Ultima raportare HA: "):(en?"Last HA update: ":"Ultima actualizare HA: "))+new Date(time).toLocaleString(): (en?"HA report timestamp unavailable":"Timestamp raportare HA indisponibil");
      const title=note+" · "+(en?"Not proof of a new Modbus read":"Nu dovedește o citire Modbus nouă");
      if(node.title!==title)node.title=title;
    }
  }
  renderInventoryCards(){
    const area=this.$("#universal-sources"),root=this.$("#source-cards");
    const inv=this.sourceInventory;
    const prefix=this._panel?.config?.prefix;
    const sources=(inv?.sources||[]).filter(s=>!prefix||(s.hub_source?.prefix!==prefix&&!inv?.legacy_boiler_ids?.includes(s.id)));
    area.hidden=false;
    if(prefix&&inv?.catalog_initialized){
      this.$("#primary-legacy .console").hidden=!inv.sources.some(s=>s.hub_source?.prefix===prefix);
      this.$("#boiler").hidden=!this.boilerRoot()||!inv.legacy_boiler_ids?.length;
    }
    const reading=(id)=>this._hass.states[id];
    const bind=s=>Object.fromEntries((inv?.bindings||[]).filter(b=>b.group==="sources"&&b.owner_id===s.id).map(b=>[b.role,b.entity_id]));
    const key=JSON.stringify([this.uiLanguage,this._hass.states[this._panel?.config?.mean]?.state,inv?.cascades,inv?.cascade_controls,inv?.activity,inv?.energy,inv?.interval_costs,inv?.devices,inv?.auxiliary_controls,inv?.auxiliary_history,inv?.heaters,inv?.installation_summary,inv?.economics,inv?.solar_advice,inv?.prediction,sources.map(s=>[s,inv?.controls?.[s.id],s.hub_source?.profile==="midea"?catalog.map(item=>!!reading(item.domain+"."+s.hub_source.prefix+"_"+item.key)):null,Object.entries(bind(s)),Object.values(inv?.controls?.[s.id]||{}).map(cap=>[cap.entity_id,reading(cap.entity_id)?.state]),[reading(s.hub_source?.activity_entity)?.state,reading(s.hub_source?.activity_entity)?.attributes?.hvac_action]])]);
    if(this.inventoryCardsKey===key){this.refreshSourceTelemetry(root);return;}this.inventoryCardsKey=key;root.replaceChildren();
    // Predictive analysis is presented in Termoreglare, not on the control dashboard.
    if(!prefix){
      const mean=this._hass.states[this._panel?.config?.mean],room=document.createElement("section");room.className="surface";
      const label=document.createElement("span"),value=document.createElement("strong");label.textContent=this.uiText("Temperatură interioară");value.textContent=mean?.attributes?.source==="Termoreglare"?display(number(mean.state),mean.attributes?.unit_of_measurement||"°C"):"—";room.append(label,document.createTextNode(" · "),value);root.append(room);
    }
    if(!inv?.sources?.length&&!this._panel?.config?.prefix){const p=document.createElement("p");p.textContent=this.uiText("Nicio sursă configurată. Adaugă echipamentele instalației.");root.append(p);}
    for(const [name,group] of Object.entries(inv?.cascades||{})){
      const section=document.createElement("section");section.className="surface";section.style.marginBottom="10px";const h=document.createElement("h2");h.textContent=this.uiText("Cascadă · ")+name;section.append(h);
      const line=(label,value)=>{const r=document.createElement("div"),l=document.createElement("span"),v=document.createElement("strong");r.className="row";l.textContent=this.uiText(label);v.textContent=value;r.append(l,v);section.append(r);};
      const strategyNames={unknown:"Nespecificată",single:"Unică",alternate:"Alternativă",parallel:"Paralelă",cascade:"Cascadă",manual:"Manuală"};line("Strategie declarată",strategyNames[group.strategy]||"Nespecificată");const master=inv?.cascade_controls?.[group.leader_id];line("Control cascadă",Object.keys(master?.capabilities||{}).length?"Controler principal · comenzi explicite":"Monitorizare · controler indisponibil");
      line("Pompe active observate",group.active+" / "+group.members.length+(group.unknown?" · "+group.unknown+" necunoscute":""));line("Putere electrică totală",Number.isFinite(group.electrical_w)?display(group.electrical_w,"W"):"Date insuficiente");line("Putere termică totală",Number.isFinite(group.thermal_w)?display(group.thermal_w,"W"):"Date insuficiente");if(Number.isFinite(group.instant_ratio))line("Raport termic/electric instantaneu",group.instant_ratio.toFixed(2));line("Energie electrică azi (acoperire completă)",Number.isFinite(group.daily_electric_kwh)?display(group.daily_electric_kwh,"kWh"):"Date insuficiente");if(group.daily_cost)line("Cost estimat azi",display(group.daily_cost.amount,group.daily_cost.currency));if(Number.isFinite(group.daily_heating_cop))line("COP comun încălzire · interval complet",group.daily_heating_cop.toFixed(2));if(master?.reference)line("Documentație declarată",master.reference);for(const [role,cap] of Object.entries(master?.capabilities||{})){const button=document.createElement("button");button.type="button";button.textContent=({strategy:"Strategie controler",enable:"Activare controler",requested_units:"Număr unități solicitat"})[role]+" · "+cap.value;button.onclick=()=>this.editCascadeCommand(group.leader_id,role);section.append(button);}root.append(section);
    }
    for(const source of sources){
      const section=document.createElement("section");section.className="surface";section.style.marginBottom="10px";
      const head=document.createElement("h2");head.textContent=source.name;section.append(head);
      const meta=source.hub_source||{},caption=document.createElement("p");caption.textContent=[meta.manufacturer,meta.model,meta.capacity_kw?meta.capacity_kw+" kW":"",meta.cascade_group?"Cascadă "+meta.cascade_group:"",meta.subtype?.toUpperCase()].filter(Boolean).join(" · ");section.append(caption);
      const roles=bind(source);
      if(meta.activity_entity){const s=reading(meta.activity_entity),a=meta.activity_entity.startsWith("climate.")?s?.attributes?.hvac_action:s?.state;const row=document.createElement("div");row.className="row";const name=document.createElement("span"),value=document.createElement("strong");name.textContent=this.uiText("Stare echipament");value.textContent=a==="on"?"ON":a==="off"?"OFF":a==="heating"?"Încălzire":a==="cooling"?"Răcire":a==="idle"?"Repaus":"Necunoscut";row.append(name,value);section.append(row);}
      for(const [role,label] of [["compressor","Compresor"],["burner","Arzător"],["pump","Circulator"],["defrost","Degivrare"],["supply_temperature","Tur"],["return_temperature","Retur"],["target_supply_temperature","Tur solicitat"],["flow","Debit"],["electrical_power","Putere electrică"],["electrical_energy","Energie electrică"],["thermal_power","Putere termică"],["thermal_energy","Energie termică"],["compressor_frequency","Frecvență compresor"],["requested_compressor_frequency","Frecvență cerută"],["auxiliary_heat_request","Cerere auxiliară"]]){
        const id=roles[role];if(!id)continue;
        const state=reading(id),row=document.createElement("div"),name=document.createElement("span"),value=document.createElement("button");
        row.className="row";name.textContent=this.uiText(label);
        value.dataset.liveSourceEntity=id;
        value.onclick=()=>this.moreInfo(id);row.append(name,value);section.append(row);
      }
      if(source.fuel?.billing_kwh_per_unit){const p=document.createElement("p");p.textContent="Tarif: "+source.fuel.tariff+" "+source.fuel.currency+"/"+source.fuel.billing_unit+" · "+(source.fuel.tariff/source.fuel.billing_kwh_per_unit).toFixed(3)+" "+source.fuel.currency+"/kWh combustibil";section.append(p);}
      if(meta.profile==="midea"&&meta.prefix){const fold=document.createElement("details"),sum=document.createElement("summary");sum.textContent=this.uiText("Diagnostic Midea · registre disponibile");fold.append(sum);fold.open=this.openSourceDiagnostics?.has(source.id)||false;fold.ontoggle=()=>{this.openSourceDiagnostics??=new Set();if(fold.open)this.openSourceDiagnostics.add(source.id);else this.openSourceDiagnostics.delete(source.id);};const groups=new Map();for(const item of catalog){const id=item.domain+"."+meta.prefix+"_"+item.key,state=this._hass.states[id];if(!state)continue;if(!groups.has(item.group)){const d=document.createElement("details"),title=document.createElement("summary");title.textContent=this.catalogGroup(item);d.append(title);groups.set(item.group,d);fold.append(d);}const row=document.createElement("div"),name=document.createElement("span"),value=document.createElement("button");row.className="row";name.textContent=this.catalogTitle(item);value.dataset.liveSourceEntity=id;value.onclick=()=>this.moreInfo(id);row.append(name,value);groups.get(item.group).append(row);}section.append(fold);}
      const simultaneous=inv?.heaters?.[source.id];if(simultaneous){const p=document.createElement("p");p.textContent=this.uiText("Rezistență + PDC simultan: ")+(simultaneous.simultaneous===true?"DA":simultaneous.simultaneous===false?"NU":"Necunoscut");section.append(p);}
      const currentTariff=inv?.economics?.tariffs?.[source.id],cost=inv?.economics?.costs?.[source.id];if(currentTariff){const p=document.createElement("p");p.textContent=this.uiText("Tarif electric curent: ")+(Number.isFinite(currentTariff.price)?currentTariff.price.toFixed(4)+" "+currentTariff.currency+"/kWh":"Indisponibil · "+currentTariff.status);section.append(p);}if(cost){const p=document.createElement("p");p.textContent=this.uiText("Cost util scenariu: ")+cost.amount.toFixed(4)+" "+cost.currency+"/kWh termic · performanță declarată";section.append(p);}
      const solarScenario=inv?.economics?.export_scenarios?.[source.id];if(solarScenario){const p=document.createElement("p");p.textContent=this.uiText("Scenariu redirecționare export: ")+solarScenario.difference_per_kwh.toFixed(4)+" "+solarScenario.currency+"/kWh electric față de import, dacă energia exportată ar putea înlocui importul ulterior. Fără comandă sau economie garantată.";section.append(p);}
      const solar=inv?.solar_advice?.[source.id];if(solar){const p=document.createElement("p");const labels={opportunity:"Oportunitate pentru încălzire din export",zone_not_configured:"Zonă neconfigurată",room_mapping_incomplete:"Camere neasociate complet",coupled_zone_unresolved:"Zone cuplate neclar",room_data_missing:"Date cameră insuficiente",comfort_limit:"Limită confort",no_heating_demand:"Nu există cerere de încălzire",heating_mode_unconfirmed:"Mod încălzire neconfirmat",energy_boundary_unconfirmed:"Contur energetic neconfirmat",energy_data_missing:"Date energetice insuficiente",no_measured_export:"Fără export măsurat",battery_protection:"Protecție rezervă baterie",insufficient_export:"Export insuficient",economic_advantage_unconfirmed:"Avantaj economic neconfirmat"};p.textContent=this.uiText("Optimizare PV · ")+this.uiText(labels[solar.status]||solar.status)+(Number.isFinite(solar.available_w)?" · "+display(solar.available_w,"W")+" disponibili în scenariu":"")+" · recomandare, nu comandă";section.append(p);}
      const prediction=inv?.prediction?.sources?.[source.id];if(prediction){const p=document.createElement("p");const labels={room_mapping_incomplete:["Camere neasociate complet","Incomplete room mapping"],forecast_incomplete:["Prognoză nevalidată sau incompletă","Unvalidated or incomplete forecast"],comfort_risk:["Risc de abatere de confort","Comfort deviation risk"],no_risk_in_available_horizons:["Fără risc semnalat în orizonturile disponibile","No risk flagged in available horizons"]};p.textContent=(this.uiLanguage==="en"?"Conditional comfort forecast · ":"Prognoză condiționată confort · ")+(labels[prediction.status]?.[this.uiLanguage==="en"?1:0]||prediction.status);section.append(p);const schedule=prediction.tariff_schedule;if(schedule?.status==="scheduled_scenario"){const d=document.createElement("details"),sum=document.createElement("summary");sum.textContent=this.uiLanguage==="en"?"Next 24 h tariff scenario":"Scenariu tarife următoarele 24 h";d.append(sum);for(const h of schedule.hours){const row=document.createElement("p");row.textContent=new Date(h.start*1000).toLocaleString()+" · "+h.amount.toFixed(3)+" "+h.currency+"/kWh";d.append(row);}const note=document.createElement("small");note.textContent=this.uiLanguage==="en"?"Identical electricity, not identical heat; no dispatch advice.":"Aceeași energie electrică, nu aceeași căldură; fără recomandare de comutare.";d.append(note);section.append(d);}else if(schedule?.status==="future_tariff_unavailable"){const note=document.createElement("small");note.textContent=this.uiLanguage==="en"?"Future dynamic prices unavailable.":"Tarife dinamice viitoare indisponibile.";section.append(note);}}
      const opt=inv?.prediction?.supply_optimization?.[source.id];if(opt){const d=document.createElement("details"),sum=document.createElement("summary");const en=this.uiLanguage==="en";sum.textContent=en?"Learned supply scenarios · 3 h":"Scenarii tur învățate · 3 h";d.append(sum);const line=t=>{const p=document.createElement("p");p.textContent=t;d.append(p);};const labels={collecting:["Colectare","Collecting"],unsupported_topology:["Topologie neconfirmată","Unsupported topology"],isolation_sensors_missing:["Mapează modurile și debitele independente ale surselor","Map independent source modes and flows"],configure_forecast:["Configurează prognoza meteo","Configure weather forecast"],current_regime_missing:["Lipsește ora completă de încălzire","Full heating hour missing"],forecast_missing:["Prognoză incompletă","Incomplete forecast"],model_not_validated:["Modelul necesită date și variații ale turului","Model needs data and supply variation"],validated_association:["Model observațional validat","Validated observational model"],outside_observed_domain:["În afara domeniului observat","Outside observed domain"],current_regime_changed:["Regimul actual s-a schimbat","Current regime changed"]};line((labels[opt.status]||[opt.status,opt.status])[en?1:0]+(Number.isFinite(opt.eligible_hours)?" · "+opt.eligible_hours+" h":""));const names={baseline:["Actual","Baseline"],lower:["Tur -1°C","Supply -1°C"],higher:["Tur +1°C","Supply +1°C"],preheat:["Preîncălzire","Preheat"],defer:["Amânare","Defer"],optimized_economic_candidate:["Tur orar optimizat economic","Economically optimized hourly supply"],optimized_pv_candidate:["Tur orar optimizat PV","PV-optimized hourly supply"],optimized_comfort_candidate:["Recuperare confort","Comfort recovery"]};for(const s of opt.scenarios||[]){line(names[s.name][en?1:0]+" · "+s.steps.map(h=>h.supply_c.toFixed(1)+"°C").join(" → ")+(s.all_comfort?" · OK":" · "+(en?"comfort not confirmed":"confort neconfirmat")));for(const [rid,v] of Object.entries(s.steps.at(-1).rooms)){line((inv.rooms||[]).find(r=>r.id===rid)?.name+" · "+v.temperature_c.toFixed(2)+" ± "+v.margin_c.toFixed(2)+"°C"+(s.first_comfort_hour?.[rid]?" · "+(en?"first comfort hour ":"prima oră confort ")+s.first_comfort_hour[rid]:""));}if(Number.isFinite(s.cost))line((en?"Scenario cost: ":"Cost scenariu: ")+s.cost.toFixed(3)+" "+s.currency);if(Number.isFinite(s.pv_scenario_cost))line((en?"Conditional PV cost: ":"Cost PV condiționat: ")+s.pv_scenario_cost.toFixed(3)+" "+s.currency);}if(Number.isFinite(opt.minimum_supported_supply_c))line((en?"Lowest supported supply: ":"Tur minim susținut în scenarii: ")+opt.minimum_supported_supply_c.toFixed(1)+"°C");if(opt.comfort_candidate)line((en?"Comfort candidate: ":"Candidat confort: ")+names[opt.comfort_candidate][en?1:0]);if(Number.isFinite(opt.supported_scenario_count))line((en?"Supported hourly combinations: ":"Combinații orare susținute: ")+opt.supported_scenario_count+"/27");for(const p of opt.curve_points||[])line((en?"Local curve scenario: ":"Scenariu curbă locală: ")+p.outdoor_c+"°C → "+p.supply_c+"°C");if(opt.economic_candidate)line((en?"Economic candidate: ":"Candidat economic: ")+names[opt.economic_candidate][en?1:0]);if(opt.pv_candidate)line((en?"PV candidate: ":"Candidat PV: ")+names[opt.pv_candidate][en?1:0]);line(en?"Conditional association; ± is a historical error margin, not a confidence interval. Curve points are local 3 h scenarios, not controller settings. No automatic commands.":"Asociere condiționată; ± este marja erorii istorice, nu interval de încredere. Punctele curbei sunt scenarii locale de 3 h, nu setări ale controlerului. Fără comenzi automate.");section.append(d);}
      const intervalCosts=inv?.interval_costs?.[source.id];if(intervalCosts){const fold=document.createElement("details"),sum=document.createElement("summary");sum.textContent=this.uiText("Cost pe intervale observate");fold.append(sum);for(const [period,row] of Object.entries(intervalCosts)){const p=document.createElement("p");const label={daily:"Astăzi",weekly:"Săptămână",monthly:"Lună",annual:"An"}[period]||period;p.textContent=label+": "+(row?Object.entries(row.costs).map(([c,v])=>display(v,c)).join(", ")+" · "+display(row.priced_kwh,"kWh")+" din "+display(row.kwh,"kWh")+" observați · "+display(row.coverage_of_observed*100,"%")+" intervale tarifate":"Date insuficiente");fold.append(p);}const note=document.createElement("small");note.textContent=this.uiText("Nu reprezintă factura: golurile, schimbările de tarif și contoarele comune sunt excluse.");fold.append(note);section.append(fold);}
      const activity=inv?.activity?.[source.id],daily=inv?.energy?.[source.id]?.daily;
      if(activity?.entity_id||daily){
        const fold=document.createElement("details"),sum=document.createElement("summary");sum.textContent=this.uiText("Observații de astăzi");fold.append(sum);
        const line=(label,value)=>{const r=document.createElement("div"),l=document.createElement("span"),v=document.createElement("strong");r.className="row";l.textContent=this.uiText(label);v.textContent=value;r.append(l,v);fold.append(r);};
        if(activity?.entity_id){line("Porniri observate",String(activity.observed_starts??"—"));line("Durată ON observată",Number.isFinite(activity.on_seconds)?display(activity.on_seconds/3600,"h"):"—");line("Interval acoperit prin citiri",Number.isFinite(activity.observed_seconds)?display(activity.observed_seconds/3600,"h"):"—");}
        if(daily){line("Energie electrică observată",Number.isFinite(daily.electric_kwh)?display(daily.electric_kwh,"kWh"):"—");line("Acoperire energie",Number.isFinite(daily.coverage)?display(daily.coverage*100,"%"):"—");if(daily.current_tariff_cost)line("Cost estimat",display(daily.current_tariff_cost.amount,daily.current_tariff_cost.currency));if(Number.isFinite(daily.modes?.heating?.cop))line("COP încălzire · intervale pereche",daily.modes.heating.cop.toFixed(2));}
        section.append(fold);
      }
      const controls=inv?.controls?.[source.id]||{};
      if(Object.keys(controls).length){
        const fold=document.createElement("details"),summary=document.createElement("summary");summary.textContent=this.uiText("Comenzi echipament");fold.append(summary);fold.open=this.openSourceControls?.has(source.id)||false;fold.ontoggle=()=>{this.openSourceControls??=new Set();if(fold.open)this.openSourceControls.add(source.id);else this.openSourceControls.delete(source.id);};
        const names={mode:"Mod",heating:"Încălzire zona 1",weather:"Compensare meteo zona 1",target:"Tur manual zona 1",curve:"Curbă meteo zona 1",zone2_heating:"Încălzire zona 2",zone2_weather:"Compensare meteo zona 2",zone2_target:"Tur manual zona 2",zone2_curve:"Curbă meteo zona 2",dhw:"ACM",dhw_target:"Țintă ACM",room_target:"Țintă cameră"};
        for(const [role,cap] of Object.entries(controls)){
          const row=document.createElement("div"),name=document.createElement("span"),button=document.createElement("button");row.className="row";name.textContent=this.uiText(names[role]||role);button.textContent=String(this._hass.states[cap.entity_id]?.state??cap.value??"—");button.disabled=!!this.sourceCommandBusy;button.title=cap.reason||"Comandă explicită";button.onclick=()=>this.editSourceCommand(source,role);row.append(name,button);fold.append(row);
        }
        section.append(fold);
      }
      root.append(section);
    }
    for(const comparison of inv?.economics?.comparisons||[]){const section=document.createElement("section");section.className="surface";const h=document.createElement("h2");h.textContent=this.uiText("Comparație economică · ")+comparison.zone_name;section.append(h);for(const s of comparison.sources){const p=document.createElement("p");p.textContent=s.name+" · "+s.amount.toFixed(4)+" "+s.currency+"/kWh util";section.append(p);}const note=document.createElement("small");note.textContent=this.uiText("Scenariu la tariful curent și performanța declarată, nu cost facturat sau recomandare de comutare.");section.append(note);root.append(section);}
    const grid=inv?.installation_summary?.grid,context=inv?.installation_summary?.energy_context;if(grid?.status==="measured"||Number.isFinite(context?.pv_w)||Number.isFinite(context?.battery_soc)){const section=document.createElement("section");section.className="surface";const h=document.createElement("h2"),p=document.createElement("p");h.textContent=this.uiText("Flux energetic observat");p.textContent=[grid?.status==="measured"?"Import "+display(grid.import_w,"W")+" · Export "+display(grid.export_w,"W"):"",Number.isFinite(context?.pv_w)?"Producție PV "+display(context.pv_w,"W"):"",Number.isFinite(context?.battery_soc)?"Baterie "+display(context.battery_soc,"%"):"","Citiri independente; fără atribuirea exportului exclusiv fotovoltaicelor sau comenzi automate."].filter(Boolean).join(" · ");section.append(h,p);root.append(section);}
    for(const device of inv?.devices||[]){
      const section=document.createElement("section");section.className="surface";section.style.marginBottom="10px";const h=document.createElement("h2");h.textContent=device.name;section.append(h);
      for(const [role,r] of Object.entries(device.readings||{})){const row=document.createElement("div"),name=document.createElement("span"),v=document.createElement("button");row.className="row";name.textContent=this.deviceRoleLabel(role);v.textContent=r.value===null?"Necunoscut":String(r.value)+(r.unit?" "+r.unit:"");v.onclick=()=>this.moreInfo(r.entity_id);row.append(name,v);section.append(row);}const history=inv?.auxiliary_history?.[device.id];if(Number.isFinite(device.nominal_kw)){const p=document.createElement("p");p.textContent="Nominal: "+display(device.nominal_kw,"kW");section.append(p);}if(history){const p=document.createElement("p");p.textContent="Astăzi · porniri "+(history.observed_starts??"—")+" · ON "+(Number.isFinite(history.on_seconds)?display(history.on_seconds/3600,"h"):"—")+" · acoperire "+(Number.isFinite(history.observed_seconds)?display(history.observed_seconds/3600,"h"):"—");section.append(p);if(history.shared_meter){const q=document.createElement("p");q.textContent="Contor comun · consumul nu se atribuie treptei.";section.append(q);}for(const day of history.activity_recent||[]){const q=document.createElement("p");q.textContent=day.date+" · "+(day.observed_starts??"—")+" porniri · "+display(day.on_seconds/3600,"h")+" ON observat";section.append(q);}for(const day of history.energy?.recent||[]){const q=document.createElement("p");q.textContent=day.date+" · "+display(day.kwh,"kWh")+" · "+Object.entries(day.costs||{}).map(([c,v])=>display(v,c)).join(", ")+" · "+display(day.priced_kwh,"kWh")+" evaluați la tarif";section.append(q);}}for(const [role,cap] of Object.entries(inv?.auxiliary_controls?.[device.id]||{})){const b=document.createElement("button");b.type="button";b.textContent="Controler · "+role+" · "+cap.value;b.onclick=()=>this.editCascadeCommand(device.id,role,true);section.append(b);}const diagnostic=inv?.installation_summary?.hydraulic?.[device.id];for(const [k,v] of Object.entries(diagnostic||{})){const p=document.createElement("p");p.textContent=({stratification_c:"Stratificare",primary_delta_c:"ΔT primar",secondary_delta_c:"ΔT secundar",target_gap_c:"Diferență țintă ACM"})[k]+": "+(Number.isFinite(v)?display(v,"°C"):"Date insuficiente");section.append(p);}root.append(section);
    }
    this.refreshSourceTelemetry(root);
  }
  async editCascadeCommand(leader,role,auxiliary=false){
    if(this.sourceCommandBusy)return;try{const inv=await this._hass.callWS({type:"hyundai_controller/source_inventory",entry_id:this._panel.config.entry_id}),cap=auxiliary?inv.auxiliary_controls?.[leader]?.[role]:inv.cascade_controls?.[leader]?.capabilities?.[role];if(!cap)throw Error("Controler indisponibil");const dialog=this.$("#source-command-dialog");dialog.replaceChildren();const form=document.createElement("form"),title=document.createElement("h3");title.textContent=(auxiliary?"Comandă controler auxiliar · ":"Comandă controler cascadă · ")+role;form.append(title);const input=document.createElement(cap.kind==="number"?"input":"select");input.setAttribute("aria-label",this.uiText("Valoare controler cascadă"));if(cap.kind==="number"){input.type="number";input.min=cap.minimum;input.max=cap.maximum;input.step=cap.step;}else for(const v of cap.options)input.add(new Option(v,v));input.value=cap.value;input.required=true;const confirm=document.createElement("button"),cancel=document.createElement("button"),note=document.createElement("p");confirm.textContent=this.uiText("Confirmă comanda");confirm.type="submit";cancel.textContent=this.uiText("Anulează");cancel.type="button";cancel.onclick=()=>dialog.close();form.append(input,note,confirm,cancel);dialog.append(form);form.onsubmit=async e=>{e.preventDefault();if(!form.reportValidity()||this.sourceCommandBusy)return;if(!window.confirm(auxiliary?"Trimiți cererea controlerului auxiliar documentat?":"Trimiți comanda numai controlerului principal? Protecțiile native rămân active."))return;this.sourceCommandBusy=true;confirm.disabled=cancel.disabled=true;try{const r=await this._hass.callWS({type:auxiliary?"hyundai_controller/auxiliary_command":"hyundai_controller/cascade_command",entry_id:this._panel.config.entry_id,revision:inv.revision,...(auxiliary?{device_id:leader}:{leader_id:leader}),role,value:cap.kind==="number"?Number(input.value):input.value,expected:cap.value,confirmed:true});note.textContent=r.confirmed?"Comandă confirmată de entitate.":"Comandă neconfirmată; verifică echipamentul.";if(!r.confirmed)this.showActionError(r.reason||note.textContent,["Comandă controler","Controller command"]);}catch(err){this.showActionError(err,["Comandă controler","Controller command"]);note.textContent=err.message||"Comandă neconfirmată";}finally{this.sourceCommandBusy=false;confirm.disabled=cancel.disabled=false;await this.loadInventory(false);}};dialog.showModal();}catch(e){this.showActionError(e,["Comandă controler","Controller command"]);}
  }
  deviceRoleLabel(role){return this.uiText(({temperature:"Temperatură",target_temperature:"Temperatură țintă",top_temperature:"Temperatură sus",bottom_temperature:"Temperatură jos",supply_temperature:"Tur primar",return_temperature:"Retur primar",secondary_supply:"Tur secundar",secondary_return:"Retur secundar",activity:"Stare",priority_status:"Prioritate raportată",power:"Putere",energy:"Energie",flow:"Debit",pressure:"Presiune",speed:"Turație / PWM",position:"Poziție",soc:"Încărcare baterie",charge_power:"Putere încărcare baterie",discharge_power:"Putere descărcare baterie",import_power:"Putere import",export_power:"Putere export",import_energy:"Energie importată",export_energy:"Energie exportată"})[role]||role);}
  async editSourceCommand(source,role){
    if(this.sourceCommandBusy)return;
    const owner=this._panel.config.entry_id;
    try{
      const inv=await this._hass.callWS({type:"hyundai_controller/source_inventory",entry_id:owner});
      this.sourceInventory=inv;
      const cap=inv.controls?.[source.id]?.[role];if(!cap||cap.reason)throw Error(cap?.reason||"Comandă indisponibilă");
      const dialog=this.$("#source-command-dialog");dialog.replaceChildren();
      const form=document.createElement("form"),title=document.createElement("h3");title.textContent=source.name+" · "+role;form.append(title);
      const old=document.createElement("p");old.textContent=this.uiText("Valoarea raportată: ")+cap.value+(cap.unit?" "+cap.unit:"");form.append(old);
      const input=document.createElement(cap.kind==="number"?"input":"select");
      if(cap.kind==="number"){input.type="number";input.min=cap.minimum;input.max=cap.maximum;input.step=cap.step;input.required=true;}
      else for(const option of cap.options)input.add(new Option(option,option));
      input.value=cap.value;form.append(input);
      const status=document.createElement("p");status.setAttribute("role","status");form.append(status);
      const cancel=document.createElement("button");cancel.type="button";cancel.textContent=this.uiText("Anulează");cancel.onclick=()=>dialog.close();form.append(cancel);
      const submit=document.createElement("button");submit.type="submit";submit.textContent=this.uiText("Confirmă comanda");form.append(submit);dialog.append(form);
      form.onsubmit=async e=>{e.preventDefault();if(!form.reportValidity()||this.sourceCommandBusy)return;const value=cap.kind==="number"?Number(input.value):input.value;
        if(!window.confirm("Confirmi modificarea pentru "+source.name+"? "+cap.value+" → "+value))return;
        this.sourceCommandBusy=true;submit.disabled=true;cancel.disabled=true;status.textContent=this.uiText("Se așteaptă confirmarea echipamentului.");
        try{const r=await this._hass.callWS({type:"hyundai_controller/source_command",entry_id:owner,source_id:source.id,revision:inv.revision,role,value,expected:cap.value,confirmed:true});status.textContent=r.confirmed?"Valoare confirmată.":"Comandă neconfirmată. Verifică echipamentul înainte de repetare.";if(r.confirmed)dialog.close();else this.showActionError(r.reason||status.textContent,["Comandă echipament","Equipment command"]);}
        catch(e){this.showActionError(e,["Comandă echipament","Equipment command"]);status.textContent=this.uiText("Comandă neconfirmată: ")+(e.message||"eroare");}
        finally{this.sourceCommandBusy=false;submit.disabled=false;cancel.disabled=false;await this.loadInventory(false);this.inventoryCardsKey=null;this.renderInventoryCards();}
      };
      dialog.showModal();
    }catch(e){this.showActionError(e,["Comandă echipament","Equipment command"]);}
  }
  renderInventoryList(){
    const root=this.$("#source-catalog-list");root.replaceChildren();
    const backups=this.$("#catalog-full-backup");backups.replaceChildren();
    for(const id of ["#source-add","#device-add","#catalog-export","#catalog-review"])this.$(id).disabled=!this.sourceInventory;
    for(const s of this.sourceInventory?.sources||[]){const row=document.createElement("div");row.className="equipment-row";const name=document.createElement("span"),edit=document.createElement("button"),remove=document.createElement("button");const types={heat_pump:"Pompă de căldură",gas:"Centrală gaz",electric:"Electric / rezistență",biomass:"Biomasă",district:"Termoficare",hybrid:"Hibrid",other:"Altă sursă",unintegrated:"Neintegrată"};name.textContent=s.name+" · "+this.uiText(types[s.source_type]||s.source_type);edit.textContent=this.uiText("Configurează");edit.onclick=()=>this.editInventorySource(s);remove.textContent=this.uiText("Elimină");remove.onclick=async()=>{if(!this.closeEquipmentDetails())return;if(!window.confirm(this.uiText("Elimini sursa din catalog și din Termoreglare? Istoricul nu este șters și echipamentul fizic nu este oprit.")+" "+s.name))return;const linked=(this.sourceInventory.sources||[]).filter(x=>x.hub_source?.parent_id===s.id).map(x=>x.name).concat((this.sourceInventory.devices||[]).filter(x=>x.source_id===s.id).map(x=>x.name));const detach=linked.length>0;if(detach&&!window.confirm(this.uiText("Dezasociezi și componentele dependente, fără să le ștergi?")+" "+linked.join(", ")))return;remove.disabled=true;try{this.sourceInventory=await this._hass.callWS({type:"hyundai_controller/source_remove",entry_id:this._panel.config.entry_id,revision:this.sourceInventory.revision,source_id:s.id,confirmed:true,detach_related:detach});this.$("#source-editor").replaceChildren();this.renderInventoryList();this.renderInventoryCards();this.refresh();}catch(e){this.showActionError(e,["Eliminare sursă","Remove source"]);this.$("#source-catalog-note").textContent=e.message||"Eliminare nereușită";}finally{remove.disabled=false;}};row.append(name,edit,remove);root.append(row);}
    this.renderInstallationDevices();
    this.renderLegacyBoilers();
    this.renderExternalMeterConfig();
    if(this.$("#hydraulic-fluid").open&&!this.$("#fluid-editor").childElementCount)this.renderFluidEditor();
    const tariffs=this.$("#tariff-sources");tariffs.replaceChildren();for(const s of this.sourceInventory?.sources||[]){const b=document.createElement("button");b.type="button";b.textContent=s.name;b.onclick=()=>this.editInventorySource(s,null,"costs");tariffs.append(b);}
    if(this.sourceInventory){
      const section=document.createElement("details"),title=document.createElement("summary");title.textContent=this.uiText("Backup integral și restaurare portabilă");section.append(title);section.className="surface";
      const exp=document.createElement("button"),file=document.createElement("input"),mapping=document.createElement("textarea"),review=document.createElement("button"),out=document.createElement("div");
      exp.type=review.type="button";exp.textContent=this.uiText("Exportă configurația integrală");file.type="file";file.accept=".json,application/json";file.setAttribute("aria-label",this.uiText("Fișier configurație integrală"));mapping.value="{}";mapping.setAttribute("aria-label",this.uiText("Remapare JSON"));review.textContent=this.uiText("Verifică importul integral");
      const note=document.createElement("p");note.textContent='Remapare opțională JSON: {"entities":{"sensor.vechi":"sensor.nou"},"prefixes":{},"devices":{},"floors":{},"areas":{}}. Restaurarea arhivează instalația actuală, recreează identitățile și dezactivează autorizațiile. Istoricul nu se importă.';
      section.append(exp,file,note,mapping,review,out);backups.append(section);
      exp.onclick=async()=>{try{const r=await this._hass.callWS({type:"hyundai_controller/configuration_export",entry_id:this._panel.config.entry_id});const url=URL.createObjectURL(new Blob([r.content],{type:"application/json"})),a=document.createElement("a");a.href=url;a.download="termic-hub-configuration.json";a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}catch(e){this.showActionError(e,["Export","Export"]);out.textContent=e.message||"Export nereușit";}};
      review.onclick=async()=>{review.disabled=true;out.replaceChildren();try{const f=file.files[0];if(!f||f.size>256*1024)throw Error("Alege un JSON de maximum 256 KiB.");const request={type:"hyundai_controller/configuration_restore",entry_id:this._panel.config.entry_id,revision:this.sourceInventory.revision,content:await f.text(),mapping:JSON.parse(mapping.value)};const r=await this._hass.callWS(request);const counts=document.createElement("p");counts.textContent="Obiecte importate: "+JSON.stringify(r.counts)+" · configurația veche va fi arhivată.";out.append(counts);for(const change of r.changes||[]){const p=document.createElement("p");p.textContent=change.field+": "+change.before+" → "+change.after;out.append(p);}const b=document.createElement("button");b.type="button";b.textContent=this.uiText("Arhivează și restaurează");out.append(b);b.onclick=async()=>{if(!window.confirm(this.uiText("Înlocuiești configurația cu cea verificată? Istoricul actual va fi arhivat; comenzile importate rămân dezactivate.")))return;b.disabled=true;try{const result=await this._hass.callWS({...request,confirmed:true,token:r.token});this.sourceInventory=result.inventory;this.renderInventoryList();this.renderInventoryCards();this.$("#source-catalog-note").textContent=this.uiText("Configurație restaurată în sesiune nouă.");}catch(e){this.showActionError(e,["Import / restaurare","Import / restore"]);out.textContent=e.message||"Restaurare nereușită";}};}catch(e){this.showActionError(e,["Import / restaurare","Import / restore"]);out.textContent=e.message||"Import incompatibil";}finally{review.disabled=false;}};
    }
    if(this.sourceInventory?.legacy_primary){
      const section=document.createElement("details");section.className="surface";const title=document.createElement("summary");title.textContent=this.uiText("Migrare AHS existent");section.append(title);
      const floor=document.createElement("select");floor.setAttribute("aria-label",this.uiText("Etaj pentru camerele AHS"));floor.add(new Option("Doar sursa principală",""));for(const f of this.sourceInventory.floors||[])floor.add(new Option(f.name,f.id));
      const manifold=document.createElement("select");manifold.setAttribute("aria-label",this.uiText("Distribuitor pentru circuitele AHS"));manifold.add(new Option("Fără import circuite",""));for(const m of this.sourceInventory.manifolds||[])manifold.add(new Option(m.name,m.id));
      const button=document.createElement("button"),result=document.createElement("div");button.textContent=this.uiText("Verifică migrarea AHS");button.type="button";section.append(floor,manifold,button,result);backups.append(section);
      button.onclick=async()=>{button.disabled=true;result.replaceChildren();try{
        const request={type:"hyundai_controller/legacy_migrate",entry_id:this._panel.config.entry_id,revision:this.sourceInventory.revision};if(floor.value)request.floor_id=floor.value;if(manifold.value)request.manifold_id=manifold.value;
        const review=await this._hass.callWS(request);for(const row of review.operations||[]){const p=document.createElement("p");p.textContent=(row.kind==="primary"?"Pompă: ":row.kind==="circuit"?"Circuit: ":"Cameră: ")+row.name+" · "+JSON.stringify(row.bindings||row.entity_id)+(row.kind==="circuit"?" · debit declarat "+row.legacy_flow_lmin+" L/min":"");result.append(p);}
        for(const note of review.notes||[]){const p=document.createElement("p");p.textContent=note;result.append(p);}
        if(review.count){const apply=document.createElement("button");apply.textContent=this.uiText("Confirmă migrarea");apply.type="button";result.append(apply);apply.onclick=async()=>{if(!window.confirm(this.uiText("Importă configurația verificată? Istoricul AHS rămâne neschimbat.")))return;apply.disabled=true;try{const r=await this._hass.callWS({...request,confirmed:true,token:review.token});this.sourceInventory=r.inventory;this.renderInventoryList();this.renderInventoryCards();this.$("#source-catalog-note").textContent=this.uiText("Migrare aplicată.");}catch(e){this.showActionError(e,["Migrare","Migration"]);result.textContent=e.message||"Migrare nereușită";}};}
      }catch(e){this.showActionError(e,["Migrare","Migration"]);result.textContent=e.message||"Migrare indisponibilă";}finally{button.disabled=false;}};
    }
  }
  async exportCatalog(){
    const note=this.$("#source-catalog-note");
    try{
      const data=await this._hass.callWS({type:"hyundai_controller/catalog_export",entry_id:this._panel.config.entry_id});
      const url=URL.createObjectURL(new Blob([data.content],{type:"application/json"})),a=document.createElement("a");
      a.href=url;a.download="termic-hub-catalog.json";a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
      note.textContent="Backup catalog exportat local.";
    }catch(e){this.showActionError(e,["Export catalog","Export catalog"]);note.textContent=e.message||"Export nereușit";}
  }
  async reviewCatalog(){
    const root=this.$("#catalog-review-result"),file=this.$("#catalog-file").files[0];
    root.replaceChildren();
    try{
      if(!file||file.size>256*1024||!this.sourceInventory)throw Error("Selectează un backup JSON de maximum 256 KiB.");
      const content=await file.text(),request={type:"hyundai_controller/catalog_restore",entry_id:this._panel.config.entry_id,revision:this.sourceInventory.revision,content};
      const review=await this._hass.callWS(request),summary=document.createElement("p");
      summary.textContent=review.count+" modificări acceptate";root.append(summary);
      for(const change of review.changes){const line=document.createElement("p");const item=(this.sourceInventory?.sources||[]).concat(this.sourceInventory?.devices||[]).find(x=>x.id===change.id);line.textContent=(item?.name||change.id)+" · "+change.field+": "+String(change.before??"—")+" → "+String(change.after??"—");root.append(line);}
      if(!review.count)return;
      const button=document.createElement("button");button.type="button";button.textContent=this.uiText("Confirmă restaurarea");root.append(button);
      button.onclick=async()=>{if(!window.confirm(this.uiText("Restaurezi aceste denumiri, date nominale și tarife?")))return;button.disabled=true;try{const result=await this._hass.callWS({...request,token:review.token,confirmed:true});this.sourceInventory=result.inventory;this.renderInventoryList();this.renderInventoryCards();root.textContent="Catalog restaurat."; }catch(e){this.showActionError(e,["Restaurare catalog","Restore catalog"]);root.textContent=e.message||"Restaurare nereușită";}};
    }catch(e){this.showActionError(e,["Backup","Backup"]);root.textContent=e.message||"Backup incompatibil";}
  }
  async quickAddSource(detector,identity,button,status){
    if(!this.sourceInventory||button.disabled)return;
    const revision=this.sourceInventory.revision;button.disabled=true;status.textContent=this.uiText("Se salvează…");
    try{
      this.sourceInventory=await this._hass.callWS({type:"hyundai_controller/source_save",entry_id:this._panel.config.entry_id,revision,payload:{detect:detector,identity}});
      this.$("#fluid-editor").replaceChildren();this.renderInventoryList();this.renderInventoryCards();this.refresh();
      this.$("#source-catalog-note").textContent=this.uiText("Echipament salvat în configurația comună.");
    }catch(e){this.showActionError(e,["Adăugare echipament","Add equipment"]);status.textContent=this.uiText("Configurația nu a fost salvată: ")+(e.message||"eroare");button.disabled=false;}
  }
  renderLegacyBoilers(){
    const root=this.$("#legacy-catalog");root.replaceChildren();
    const candidates=[...(this.sourceInventory?.legacy_boilers||[]).map(c=>({...c,detector:"ariston",identity:c.root})),...(this.sourceInventory?.midea||[]).map(c=>({...c,detector:"midea",identity:c.prefix}))];
    for(const c of candidates){
      const strong=(c.existing_sources||[]).filter(m=>m.strong);if(strong.length)continue;
      const row=document.createElement("div");row.className="equipment-row";const p=document.createElement("span");p.textContent=c.name+" · "+this.uiText("Detectat automat");row.append(p);
      const status=document.createElement("small");status.className="equipment-editor-status";status.setAttribute("role","status");
      const add=document.createElement("button");add.type="button";add.textContent=this.uiText("Adaugă");add.onclick=()=>this.quickAddSource(c.detector,c.identity,add,status);row.append(add);
      if(c.detector==="ariston"){const edit=document.createElement("button");edit.type="button";edit.textContent=this.uiText("Configurează centrala detectată");edit.onclick=()=>this.editInventorySource(null,c);row.append(edit);}
      for(const match of c.existing_sources||[]){const source=this.sourceInventory.sources.find(s=>s.id===match.id);if(!source)continue;const edit=document.createElement("button");edit.type="button";edit.textContent=this.uiText("Asociază ")+source.name;edit.onclick=()=>this.editInventorySource(source,c.detector==="ariston"?c:null);row.append(edit);}
      root.append(row,status);
    }
  }
  renderFluidEditor(){
    const root=this.$("#fluid-editor"),inv=this.sourceInventory;root.replaceChildren();if(!inv)return;
    const form=document.createElement("form"),intro=document.createElement("p");intro.textContent=this.uiText("Selectează sursele care folosesc același circuit hidraulic. Pentru circuite separate, salvează grupurile separat.");form.append(intro);
    const checks=[];for(const s of inv.sources){const label=document.createElement("label"),c=document.createElement("input");c.type="checkbox";c.value=s.id;label.textContent=s.name+" · "+this.uiText(s.fluid_type==="water"?"Apă":s.fluid_type==="ethylene_glycol"?"Etilenglicol":s.fluid_type==="propylene_glycol"?"Propilenglicol":"Necunoscut");label.append(c);form.append(label);checks.push(c);}
    const make=(label,type,value,opts=[])=>{const l=document.createElement("label"),e=document.createElement(type==="select"?"select":"input");l.textContent=this.uiText(label);e.setAttribute("aria-label",this.uiText(label));if(type==="select")for(const [v,t] of opts)e.add(new Option(this.uiText(t),v));else{e.type=type;e.step="any";}e.value=value??"";l.append(e);form.append(l);return e;};
    const fluid=make("Agent termic","select","unknown",[["unknown","Necunoscut"],["water","Apă"],["ethylene_glycol","Etilenglicol"],["propylene_glycol","Propilenglicol"],["other","Alt agent"]]);
    const concentration=make("Concentrație declarată (%)","number",""),density=make("Densitate (kg/m³)","number",""),cp=make("Căldură specifică (J/kgK)","number","");concentration.min=0;concentration.max=100;density.min=1;cp.min=1;
    const update=()=>{concentration.parentElement.hidden=!["ethylene_glycol","propylene_glycol"].includes(fluid.value);if(concentration.parentElement.hidden)concentration.value="";};fluid.onchange=update;update();
    const info=document.createElement("small");info.textContent=this.uiText("Proprietățile se introduc împreună din fișa agentului termic; concentrația nu este convertită automat în proprietăți.");form.append(info);
    const save=document.createElement("button"),status=document.createElement("p");save.type="submit";save.textContent=this.uiText("Salvează agentul termic");status.className="equipment-editor-status";status.setAttribute("role","status");form.append(save,status);root.append(form);
    const selected=()=>checks.filter(c=>c.checked).map(c=>c.value);
    const read=()=>{const list=inv.sources.filter(s=>selected().includes(s.id));if(!list.length)return;const first=list[0],same=k=>list.every(s=>s[k]===first[k]);fluid.value=same("fluid_type")?first.fluid_type||"unknown":"unknown";density.value=same("density_kg_m3")?first.density_kg_m3??"":"";cp.value=same("cp_j_kgk")?first.cp_j_kgk??"":"";concentration.value=same("hub_glycol_percent")?first.hub_glycol_percent??"":"";update();};for(const c of checks)c.onchange=read;
    form.onsubmit=async e=>{e.preventDefault();if(!selected().length){status.textContent=this.uiText("Selectează cel puțin o sursă.");return;}const num=e=>e.value===""?null:Number(e.value);save.disabled=true;try{this.sourceInventory=await this._hass.callWS({type:"hyundai_controller/source_save",entry_id:this._panel.config.entry_id,revision:inv.revision,payload:{hydraulic_fluid:{source_ids:selected(),fluid_type:fluid.value,density_kg_m3:num(density),cp_j_kgk:num(cp),concentration:num(concentration)}}});this.renderFluidEditor();this.renderInventoryList();this.renderInventoryCards();this.$("#source-catalog-note").textContent=this.uiText("Agent termic salvat.");}catch(e){this.showActionError(e,["Agent termic","Heat transfer fluid"]);status.textContent=e.message||"Eroare";}finally{save.disabled=false;}};
  }
  renderExternalMeterConfig(){
    const root=this.$("#external-meter-sources"),inv=this.sourceInventory;if(!root)return;
    root.replaceChildren();if(!inv)return;
    const meters=Object.entries(this._hass.states||{}).filter(([id,s])=>id.startsWith("sensor.")&&["total","total_increasing"].includes(s.attributes?.state_class)&&["Wh","kWh","MWh"].includes(s.attributes?.unit_of_measurement));
    for(const s of inv.sources){
      const form=document.createElement("form"),label=document.createElement("label"),select=document.createElement("select"),button=document.createElement("button"),status=document.createElement("p");
      form.className="tariff-form";label.textContent=s.name;select.setAttribute("aria-label",this.uiText("Contor extern")+" · "+s.name);
      select.add(new Option(this.uiText("Fără contor extern"),""));for(const [id,state] of meters)select.add(new Option((state.attributes.friendly_name||id)+" · "+id,id));
      const cfg=s.hub_external_meter;
      if(cfg?.entity_id&&!meters.some(([id])=>id===cfg.entity_id))select.add(new Option(cfg.entity_id+" · —",cfg.entity_id));
      select.value=cfg?.entity_id||"";label.append(select);button.type="submit";button.textContent=this.uiText("Salvează contorul");form.append(label,button,status);root.append(form);
      form.onsubmit=async e=>{e.preventDefault();if(!window.confirm(this.uiText("Confirmi că acest contor măsoară exclusiv consumul sursei selectate? La schimbarea contorului începe o referință nouă.")))return;button.disabled=true;try{this.sourceInventory=await this._hass.callWS({type:"hyundai_controller/source_save",entry_id:this._panel.config.entry_id,revision:inv.revision,payload:{external_meter:{source_id:s.id,entity_id:select.value||null}}});this.renderInventoryList();this.renderInventoryCards();}catch(e){this.showActionError(e,["Asociere contor","Meter mapping"]);status.textContent=e.message||"—";}finally{button.disabled=false;}};
    }
  }
  renderInstallationDevices(){
    const root=this.$("#device-list");root.replaceChildren();this.$("#device-add").disabled=!this.sourceInventory;
    for(const d of this.sourceInventory?.devices||[]){
      const row=document.createElement("div"),name=document.createElement("span"),edit=document.createElement("button"),remove=document.createElement("button");
      row.className="row";name.textContent=d.name;edit.textContent=this.uiText("Configurează");edit.onclick=()=>this.editInstallationDevice(d);
      remove.textContent=this.uiText("Elimină");remove.onclick=async()=>{if(!window.confirm("Elimini componenta "+d.name+"?"))return;await this.saveInstallationDevice({id:d.id,remove:true,confirmed:true});};row.append(name,edit,remove);root.append(row);
    }
  }
  async saveInstallationDevice(payload,revision=this.sourceInventory.revision){
    const note=this.$("#source-catalog-note");
    try{this.sourceInventory=await this._hass.callWS({type:"hyundai_controller/device_save",entry_id:this._panel.config.entry_id,revision,payload});this.$("#source-editor").replaceChildren();this.renderInventoryList();this.renderInventoryCards();note.textContent=this.uiText("Configurația componentei a fost salvată.");}catch(e){this.showActionError(e,["Salvare componentă","Save component"]);note.textContent=this.uiText("Configurație neconfirmată: ")+(e.message||"eroare");}
  }
  editInstallationDevice(device=null){
    if(!this.sourceInventory)return;
    const root=this.$("#source-editor");root.replaceChildren();
    const inv=this.sourceInventory,form=document.createElement("form"),fields={};
    form.className="tariff-form";
    const field=(k,label,type,val,opts=[])=>{const l=document.createElement("label"),e=document.createElement(type==="select"?"select":"input");l.textContent=this.uiText(label);e.setAttribute("aria-label",this.uiText(label));e.name=k;if(type==="select"){for(const [v,t] of opts)e.add(new Option(this.uiOption(k,v,t),v));}else e.type=type;e.value=val??"";l.append(e);form.append(l);fields[k]=e;return e;};
    field("name","Denumire componentă","text",device?.name||"").required=true;
    const names={dhw_tank:"Boiler ACM",heater_stage:"Treaptă rezistență",buffer:"Puffer",hydraulic_separator:"Separator hidraulic",circulator:"Circulator",mixing_valve:"Vană amestec",three_way_valve:"Vană cu trei căi",actuator:"Actuator",pv:"Fotovoltaice",battery:"Baterie",grid:"Rețea electrică",meter:"Contor",other:"Altă componentă"};
    const kind=field("kind","Tip componentă","select",device?.kind||"buffer",Object.keys(inv.device_types||{}).map(k=>[k,names[k]||k]));kind.disabled=!!device;
    for(const [k,l,collection] of [["source_id","Sursă asociată","sources"],["zone_id","Zonă asociată","zones"],["room_id","Cameră asociată","rooms"]])field(k,l,"select",device?.[k]||"",[["","Neasociat"],...(inv[collection]||[]).map(x=>[x.id,x.name])]);
    const nominal=field("nominal_kw","Putere nominală treaptă (kW)","number",device?.nominal_kw);nominal.min=".01";nominal.step="any";
    const roles={};for(const role of Object.keys(inv.device_units||{})){
      const matches=Object.values(this._hass.states).filter(s=>role==="activity"?s.entity_id?.startsWith("binary_sensor."):role==="priority_status"?["sensor","binary_sensor"].includes(s.entity_id?.split(".")[0]):s.entity_id?.startsWith("sensor.")&&inv.device_units[role].includes(s.attributes.unit_of_measurement)).map(s=>[s.entity_id,(s.attributes.friendly_name||s.entity_id)+" · "+s.entity_id]);const old=device?.bindings?.[role];if(old&&!matches.some(x=>x[0]===old))matches.push([old,old]);roles[role]=field("role_"+role,this.deviceRoleLabel(role),"select",old||"",[["","Neasociat"],...matches]);
    }
    const master=device?.controller||{},controlRoles=inv.auxiliary_control_roles||{};
    const reference=field("controller_reference","Documentație controler auxiliar","text",master.reference||"");
    const enabled=field("controller_enabled","Autorizează comenzi explicite","checkbox","");enabled.checked=master.enabled===true;
    const controlFields={},labels={target:"Țintă controler",priority:"Prioritate ACM",speed_request:"Cerere turație",mode:"Mod controler"};
    for(const [role,domain] of Object.entries(Object.assign({},...Object.values(controlRoles)))){
      const choices=Object.values(this._hass.states).filter(s=>s.entity_id?.startsWith(domain+".")).map(s=>[s.entity_id,(s.attributes.friendly_name||s.entity_id)+" · "+s.entity_id]);
      const old=master.bindings?.[role];if(old&&!choices.some(x=>x[0]===old))choices.push([old,old]);
      const eid=field("controller_"+role,labels[role],"select",old||"",[["","Neasociat"],...choices]);
      const row={eid,domain};if(domain==="select"){
        row.options=field("controller_options_"+role,"Opțiuni autorizate · "+labels[role],"text",(master.options?.[role]||[]).join(" | "));
        row.options.placeholder="Auto | Manual";
      }else{
        row.minimum=field("controller_min_"+role,"Minim documentat · "+labels[role],"number",master.limits?.[role]?.minimum);row.minimum.step="any";
        row.maximum=field("controller_max_"+role,"Maxim documentat · "+labels[role],"number",master.limits?.[role]?.maximum);row.maximum.step="any";
        row.unit=field("controller_unit_"+role,"Unitate · "+labels[role],"select",master.limits?.[role]?.unit||"",[["","Selectează"],...(role==="speed_request"?["%"]:["°C","°F","K"]).map(u=>[u,u])]);
      }
      controlFields[role]=row;
    }
    const help=document.createElement("small");help.textContent=this.uiText("Mapează numai cererile controlerului documentat. Opțiunile se separă cu |. Limitele trebuie confirmate din manual. Fără relee directe.");form.append(help);
    const update=()=>{const available=controlRoles[kind.value]||{};reference.parentElement.hidden=enabled.parentElement.hidden=help.hidden=!Object.keys(available).length;nominal.parentElement.hidden=kind.value!=="heater_stage";for(const [role,e] of Object.entries(roles))e.parentElement.hidden=!(inv.device_types[kind.value]||[]).includes(role);for(const [role,row] of Object.entries(controlFields)){row.eid.parentElement.hidden=!available[role];for(const k of ["options","minimum","maximum","unit"])if(row[k]){row[k].parentElement.hidden=!available[role]||!row.eid.value;row[k].required=!row[k].parentElement.hidden;}}};kind.onchange=()=>{enabled.checked=false;update();};for(const row of Object.values(controlFields))row.eid.onchange=()=>{enabled.checked=false;update();};update();
    const controllerPayload=()=>{const bindings={},options={},limits={};for(const [role,row] of Object.entries(controlFields)){if(!controlRoles[kind.value]?.[role]||!row.eid.value)continue;bindings[role]=row.eid.value;if(row.domain==="select")options[role]=row.options.value.split("|").map(x=>x.trim()).filter(Boolean);else limits[role]={minimum:Number(row.minimum.value),maximum:Number(row.maximum.value),unit:row.unit.value};}return Object.keys(bindings).length?{reference:reference.value,enabled:enabled.checked,bindings,options,limits}:null;};
    const submit=document.createElement("button");submit.type="submit";submit.textContent=this.uiText("Salvează componenta");form.append(submit);root.append(form);
    const cancel=document.createElement("button");cancel.type="button";cancel.textContent=this.uiText("Anulează");cancel.onclick=()=>root.replaceChildren();root.append(cancel);
    form.onsubmit=async e=>{e.preventDefault();if(!form.reportValidity()||submit.disabled)return;submit.disabled=true;try{await this.saveInstallationDevice({id:device?.id||null,kind:kind.value,name:fields.name.value,source_id:fields.source_id.value||null,zone_id:fields.zone_id.value||null,room_id:fields.room_id.value||null,nominal_kw:kind.value==="heater_stage"&&nominal.value!==""?Number(nominal.value):null,controller:controllerPayload(),bindings:Object.fromEntries((inv.device_types[kind.value]||[]).map(r=>[r,roles[r].value||null]))},inv.revision);}catch(err){this.showActionError(err,["Configurare componentă","Configure component"]);this.$("#source-catalog-note").textContent=err.message||"Configurare invalidă";}finally{submit.disabled=false;}};
  }
  editInventorySource(source=null,legacy=null,section=null){
    if(!this.sourceInventory)return;
    const revision=this.sourceInventory.revision;
    if(!this.closeEquipmentDetails())return;
    const root=this.$("#source-editor");root.replaceChildren();
    const form=document.createElement("form");form.className="tariff-form";const fields={},meta=source?.hub_source||{};
    const heading=document.createElement("h3");heading.textContent=source?.name||legacy?.name||this.uiText("Adaugă sursă");root.append(heading);
    const field=(key,label,type,value,opts=[])=>{
      const wrap=document.createElement("label");wrap.textContent=this.uiText(label);const e=document.createElement(type==="select"?"select":"input");e.setAttribute("aria-label",this.uiText(label));e.name=key;
      if(type==="select"){for(const [v,t] of opts)e.add(new Option(this.uiOption(key,v,t),v));}else e.type=type;
      e.value=value??"";wrap.append(e);form.append(wrap);fields[key]=e;return e;
    };
    field("name","Denumire","text",source?.name||legacy?.name||"").required=true;
    const kind=field("source_type","Tip sursă","select",source?.source_type||(legacy?"gas":"heat_pump"),[["heat_pump","Pompă de căldură"],["gas","Centrală gaz"],["electric","Electric / rezistență"],["biomass","Biomasă"],["district","Termoficare"],["hybrid","Hibrid"],["other","Altă sursă"],["unintegrated","Neintegrată"]]);kind.disabled=!!source;
    const profile=field("profile","Profil","select",meta.profile||(legacy||source?.source_type&&source.source_type!=="heat_pump"?"generic":this.sourceInventory.midea.length?"midea":"generic"),[["generic","Generic · entități HA"],["midea","Midea / clone 3DStar"]]);
    const choices=this.sourceInventory.midea.map(x=>[x.prefix,[x.name,x.manufacturer,x.model,x.prefix].filter(Boolean).join(" · ")]);if(meta.prefix&&!choices.some(x=>x[0]===meta.prefix))choices.push([meta.prefix,meta.prefix]);
    const prefix=field("prefix","Modul 3DStar","select",meta.prefix||"",[["","Selectează"],...choices]);
    const registryChoices=(this.sourceInventory.registry_devices||[]).map(d=>[d.id,[d.name,d.manufacturer,d.model,...d.integrations].filter(Boolean).join(" · ")]);
    if(meta.device_id&&!registryChoices.some(x=>x[0]===meta.device_id))registryChoices.push([meta.device_id,meta.device_id+" · indisponibil"]);
    const deviceIdentity=field("device_id","Asociază un dispozitiv HA (opțional)","select",meta.device_id||"",[["","Fără asociere · mapare manuală"],...registryChoices]);deviceIdentity.disabled=!!meta.device_id;
    const identityNote=document.createElement("small");identityNote.textContent=this.uiText("Asociază doar un dispozitiv dedicat unei singure surse. Pentru module comune mai multor echipamente folosește maparea manuală.");form.append(identityNote);
    const deviceAssociation=document.createElement("div");deviceAssociation.setAttribute("aria-live","polite");form.append(deviceAssociation);
    field("manufacturer","Producător","text",meta.manufacturer||legacy?.manufacturer);
    field("model","Model / monobloc / split","text",meta.model||legacy?.model);
    const capacity=field("capacity_kw","Putere nominală (kW)","number",meta.capacity_kw);capacity.min=".01";capacity.step="any";
    field("cascade_group","Grup cascadă (opțional)","text",meta.cascade_group);
    field("cascade_role","Rol cascadă","select",meta.cascade_role||"member",[["member","Membru"],["leader","Principală"]]);
    field("cascade_strategy","Strategie declarată (nu comandă)", "select",meta.cascade_strategy||"unknown",[["unknown","Nespecificată"],["single","Unică"],["alternate","Alternativă"],["parallel","Paralelă"],["cascade","Cascadă"],["manual","Manuală"]]);
    const master=meta.cascade_controller||{},masterFieldset=document.createElement("fieldset"),legend=document.createElement("legend");legend.textContent=this.uiText("Controler principal documentat · opțional");masterFieldset.append(legend);form.append(masterFieldset);
    const masterEnabled=document.createElement("input"),masterLabel=document.createElement("label");masterEnabled.type="checkbox";masterEnabled.checked=master.enabled===true;masterLabel.textContent=this.uiText("Autorizează comenzi explicite ale controlerului");masterLabel.append(masterEnabled);masterFieldset.append(masterLabel);
    const masterField=(label,value,type="text",options=[])=>{const l=document.createElement("label"),e=document.createElement(type==="select"?"select":"input");l.textContent=label;e.setAttribute("aria-label",label);if(type==="select")for(const [v,t] of options)e.add(new Option(t,v));else e.type=type;e.value=value??"";l.append(e);masterFieldset.append(l);return e;};
    const masterRef=masterField("Documentație / identificare controler",master.reference);
    const masterBindings={};for(const [role,domain,label] of [["strategy","select","Selector strategie cascadă"],["enable","switch","Activare controler cascadă"],["requested_units","number","Număr unități solicitat"]]){const opts=Object.values(this._hass.states).filter(s=>s.entity_id?.startsWith(domain+".")).map(s=>[s.entity_id,(s.attributes.friendly_name||s.entity_id)+" · "+s.entity_id]);const old=master.bindings?.[role];if(old&&!opts.some(x=>x[0]===old))opts.push([old,old]);masterBindings[role]=masterField(label,old,"select",[["","Neasociat"],...opts]);}
    const strategyOptions={};for(const mode of ["single","alternate","parallel","cascade","manual"])strategyOptions[mode]=masterField("Valoare nativă · "+mode,master.strategy_options?.[mode]);
    const masterNote=document.createElement("small");masterNote.textContent=this.uiText("Configurează doar entități dedicate controlerului de cascadă, conform documentației. Termic Hub nu secvențiază compresoarele.");masterFieldset.append(masterNote);
    field("subtype","Tip rezistență electrică","select",meta.subtype||"",[["","Nespecificat"],["ibh","IBH – încălzire auxiliară"],["tbh","TBH – boiler ACM"],["external_heater","Rezistență externă"]]);
    field("parent_id","PDC asociată rezistenței","select",meta.parent_id||"",[["","Independentă"],...this.sourceInventory.sources.filter(s=>s.source_type==="heat_pump").map(s=>[s.id,s.name])]);
    const activities=Object.values(this._hass.states).filter(s=>s.entity_id?.startsWith("binary_sensor.")||s.entity_id?.startsWith("climate.")).map(s=>[s.entity_id,(s.attributes.friendly_name||s.entity_id)+" · "+s.entity_id]);
    for(const e of this.sourceInventory.registry_entities||[])if(["binary_sensor","climate"].includes(e.domain)&&!activities.some(x=>x[0]===e.entity_id))activities.push([e.entity_id,e.name+" · offline · "+e.entity_id]);
    if(meta.activity_entity&&!activities.some(x=>x[0]===meta.activity_entity))activities.push([meta.activity_entity,meta.activity_entity]);
    field("activity_entity","Semnal stare reală echipament (opțional)","select",meta.activity_entity||legacy?.bindings?.burner||"",[["","Neasociat"],...activities]);
    const configured=Object.fromEntries(this.sourceInventory.bindings.filter(b=>b.group==="sources"&&b.owner_id===source?.id).map(b=>[b.role,b.entity_id]));
    const mapping={};
    const labels={supply_temperature:"Tur",return_temperature:"Retur",target_supply_temperature:"Tur solicitat",flow:"Debit",electrical_power:"Putere electrică",electrical_energy:"Energie electrică",thermal_power:"Putere termică",thermal_energy:"Energie termică",compressor:"Compresor",defrost:"Degivrare",burner:"Arzător",pump:"Circulator",pressure:"Presiune",compressor_frequency:"Frecvență compresor",requested_compressor_frequency:"Frecvență cerută",pump_pwm:"PWM circulator",auxiliary_heat_request:"Cerere auxiliară"};
    const binaries=new Set(["compressor","defrost","burner","pump","auxiliary_heat_request"]),temperatures=new Set(["supply_temperature","return_temperature","target_supply_temperature"]);
    const units={flow:["m³/h","m3/h","L/min","l/min","L/h","l/h"],electrical_power:["W","kW"],thermal_power:["W","kW"],electrical_energy:["Wh","kWh","MWh"],thermal_energy:["Wh","kWh","MWh"],pressure:["bar","kPa","Pa","MPa"],compressor_frequency:["Hz","kHz"],requested_compressor_frequency:["Hz","kHz"],pump_pwm:["%"]};
    for(const [role,label] of Object.entries(labels)){
      const matches=Object.values(this._hass.states).filter(s=>s.entity_id&&(binaries.has(role)?s.entity_id.startsWith("binary_sensor."):s.entity_id.startsWith("sensor.")&&(temperatures.has(role)?["°C","°F","K","C","F"]:units[role]||[]).includes(s.attributes.unit_of_measurement))).map(s=>[s.entity_id,(s.attributes.friendly_name||s.entity_id)+" · "+s.entity_id]);
      for(const e of this.sourceInventory.registry_entities||[])if(e.roles.includes(role)&&!matches.some(x=>x[0]===e.entity_id))matches.push([e.entity_id,e.name+" · offline (unitate de verificat) · "+e.entity_id]);
      const old=configured[role]||legacy?.bindings?.[role];if(old&&!matches.some(x=>x[0]===old))matches.push([old,old]);
      mapping[role]=field("bind_"+role,label,"select",old||"",[["","Neasociat"],...matches]);
    }
    const auto=()=>{if(profile.value!=="midea")return;const item=this.sourceInventory.midea.find(x=>x.prefix===prefix.value);if(!item)return;if(!fields.name.value)fields.name.value=item.name||item.prefix;if(!fields.manufacturer.value)fields.manufacturer.value=item.manufacturer||"";if(!fields.model.value)fields.model.value=item.model||"";for(const [role,id] of Object.entries(item.bindings))if(mapping[role]&&!mapping[role].value&&Array.from(mapping[role].options).some(o=>o.value===id))mapping[role].value=id;};
    const association=document.createElement("div");association.setAttribute("aria-live","polite");form.insertBefore(association,prefix.parentElement.nextSibling);
    const showAssociation=()=>{
      association.replaceChildren();
      association.hidden=profile.value!=="midea";
      if(association.hidden)return;
      const item=this.sourceInventory.midea.find(x=>x.prefix===prefix.value);
      for(const match of item?.existing_sources||[]){
        if(match.id===source?.id)continue;
        const existing=this.sourceInventory.sources.find(s=>s.id===match.id);if(!existing)continue;
        const p=document.createElement("p");p.textContent=(match.strong?"Sursă existentă identificată: ":"Posibilă asociere (verifică senzorii): ")+match.name+" · "+match.roles.join(", ");
        const button=document.createElement("button");button.type="button";button.textContent=this.uiText("Configurează sursa existentă");
        button.onclick=()=>{if(!window.confirm(this.uiText("Deschizi sursa existentă? Modificările nesalvate ale formularului curent se pierd.")))return;this.editInventorySource(existing);const edit=root.querySelector("select[name=profile]"),bridge=root.querySelector("select[name=prefix]");if(edit&&bridge){edit.value="midea";edit.dispatchEvent(new Event("change"));bridge.value=item.prefix;bridge.dispatchEvent(new Event("change"));}};
        association.append(p,button);
      }
    };
    let autoBindings={},lastBridge=prefix.value;
    prefix.onchange=()=>{
      search.value="";registryFilter.value="";search.dispatchEvent(new Event("input"));
      if(prefix.value!==lastBridge){
        controlEnabled.checked=false;update();
        for(const [role,id] of Object.entries(autoBindings))if(mapping[role]?.value===id)mapping[role].value="";
        autoBindings={};
        const before=Object.fromEntries(Object.entries(mapping).map(([role,field])=>[role,field.value]));
        auto();
        for(const [role,field] of Object.entries(mapping))if(!before[role]&&field.value)autoBindings[role]=field.value;
        lastBridge=prefix.value;
      }else auto();
      showAssociation();
    };
    const controlLabel=document.createElement("label"),controlEnabled=document.createElement("input");controlEnabled.type="checkbox";controlEnabled.checked=meta.control_enabled===true;controlLabel.textContent=this.uiText("Autorizează comenzi explicite prin entitățile configurate");controlLabel.append(controlEnabled);form.append(controlLabel);
    const commandFields={};const roleDomains={mode:["select","climate"],heating:["switch"],weather:["switch"],target:["number"],curve:["number","select"],dhw:["switch"],dhw_target:["number"],zone2_heating:["switch"],zone2_weather:["switch"],zone2_target:["number"],zone2_curve:["number","select"],room_target:["climate"]};
    const commandNames={mode:"Mod",heating:"Încălzire",weather:"Compensare meteo",target:"Tur manual",curve:"Curbă",dhw:"ACM",dhw_target:"Țintă ACM",zone2_heating:"Încălzire zona 2",zone2_weather:"Compensare zona 2",zone2_target:"Tur zona 2",zone2_curve:"Curbă zona 2",room_target:"Țintă cameră"};
    for(const [role,domains] of Object.entries(roleDomains)){
      const choices=Object.values(this._hass.states).filter(s=>domains.includes(s.entity_id?.split(".")[0])&&(!["target","zone2_target","dhw_target"].includes(role)||["°C","°F","K"].includes(s.attributes.unit_of_measurement))).map(s=>[s.entity_id,(s.attributes.friendly_name||s.entity_id)+" · "+s.entity_id]);
      for(const e of this.sourceInventory.registry_entities||[])if(domains.includes(e.domain)&&!choices.some(x=>x[0]===e.entity_id))choices.push([e.entity_id,e.name+" · offline (capabilități neconfirmate) · "+e.entity_id]);
      const old=meta.controls?.[role];if(old&&!choices.some(x=>x[0]===old))choices.push([old,old]);
      commandFields[role]=field("control_"+role,"Comandă · "+commandNames[role],"select",old||"",[["","Neasociat"],...choices]);
    }
    const zoneNote=document.createElement("small");zoneNote.textContent=this.uiText("Asocierea zonelor, sursa principală și strategia se configurează în Termoreglare.");form.append(zoneNote);
    field("fluid","Agent termic","select",source?.fluid_type||"unknown",[["unknown","Necunoscut"],["water","Apă"],["ethylene_glycol","Etilenglicol"],["propylene_glycol","Propilenglicol"],["other","Alt agent"]]);
    const density=field("density","Densitate măsurată/declarată (kg/m³)","number",source?.density_kg_m3);density.step="any";density.min="1";
    const cp=field("cp","Căldură specifică (J/kgK)","number",source?.cp_j_kgk);cp.step="any";cp.min="1";
    const electricTariff=field("electric_tariff","Tarif electric / kWh","number",source?.tariff);electricTariff.min="0";electricTariff.step="any";
    const plan=source?.hub_tariff||{};
    const tariffMode=field("tariff_mode","Tip tarif electric","select",plan.mode||"fixed",[["fixed","Fix"],["day_night","Zi / noapte"],["dynamic","Dinamic · senzor HA"]]);
    const electricCurrency=field("electric_currency","Monedă electricitate","text",plan.currency||source?.currency||"RON");
    const dayStart=field("day_start","Început tarif zi","time",plan.day_start||"");
    const nightStart=field("night_start","Început tarif noapte","time",plan.night_start||"");
    const dayPrice=field("day_price","Tarif zi / kWh","number",plan.day_price);dayPrice.min="0";dayPrice.step="any";
    const nightPrice=field("night_price","Tarif noapte / kWh","number",plan.night_price);nightPrice.min="0";nightPrice.step="any";
    const prices=Object.values(this._hass.states).filter(s=>s.entity_id?.startsWith("sensor.")&&/^[A-Z]{3}$/.test((s.attributes.unit_of_measurement||"").split("/")[0])&&["kWh","MWh"].includes((s.attributes.unit_of_measurement||"").split("/")[1])&&(s.attributes.unit_of_measurement||"").split("/").length===2).map(s=>[s.entity_id,(s.attributes.friendly_name||s.entity_id)+" · "+s.attributes.unit_of_measurement]);
    if(plan.entity_id&&!prices.some(x=>x[0]===plan.entity_id))prices.push([plan.entity_id,plan.entity_id]);
    const priceEntity=field("price_entity","Senzor preț electric","select",plan.entity_id||"",[["","Selectează"],...prices]);
    const scenarioCop=field("scenario_cop","COP / randament scenariu declarat (kWh util / kWh electric)","number",source?.scenario_cop);scenarioCop.min=".1";scenarioCop.max="20";scenarioCop.step="any";
    const exportPrice=field("export_price","Tarif compensare export / kWh (opțional)","number",source?.hub_export_price?.price);exportPrice.step="any";
    const solarWatts=field("solar_watts","Putere electrică suplimentară estimată (W)","number",source?.hub_solar_plan?.additional_w);solarWatts.min="1";solarWatts.step="any";
    const solarReserve=field("solar_reserve","Rezervă export (W)","number",source?.hub_solar_plan?.reserve_w??0);solarReserve.min="0";solarReserve.step="any";
    const solarSoc=field("solar_soc","SOC minim baterie (%)","number",source?.hub_solar_plan?.min_soc??0);solarSoc.min="0";solarSoc.max="100";solarSoc.step="any";
    const solarNote=document.createElement("small");solarNote.textContent=this.uiText("Scenariu opțional: numai când există cerere de încălzire, export măsurat, baterie fără descărcare și avantaj economic. Nu comandă echipamente.");form.append(solarNote);
    const tariffNote=document.createElement("small");tariffNote.textContent=this.uiText("Costurile pe intervale sunt calculate numai pentru delte de contor și tarife observate compatibile. Istoricul vechi nu este recalculat.");form.append(tariffNote);
    const flags={};for(const [k,l] of [["power_boundary_confirmed","Confirm că măsurarea puterii este independentă și completă pentru această sursă"],["energy_boundary_confirmed","Confirm că măsurarea energiei este independentă și completă pentru această sursă"]]){const label=document.createElement("label"),box=document.createElement("input");box.type="checkbox";box.checked=source?.[k]===true;label.textContent=l;label.append(box);form.append(label);flags[k]=box;}
    const modeChoices=Object.values(this._hass.states).filter(s=>s.entity_id?.startsWith("sensor.")).map(s=>[s.entity_id,(s.attributes.friendly_name||s.entity_id)+" · "+s.entity_id]);
    const oldMode=source?.mode_binding?.entity_id;if(oldMode&&!modeChoices.some(x=>x[0]===oldMode))modeChoices.push([oldMode,oldMode]);
    const reported=field("reported_mode","Senzor mod real de funcționare","select",oldMode||"",[["","Neasociat"],...modeChoices]);
    const actualModes={};for(const [mode,label] of [["heating","Încălzire"],["cooling","Răcire"],["dhw","ACM"],["standby","Repaus"],["defrost","Degivrare"],["off","Oprit"]]){
      actualModes[mode]=field("reported_"+mode,"Stare exactă raportată · "+label,"text",Object.keys(source?.mode_binding?.mapping||{}).find(k=>source.mode_binding.mapping[k]===mode)||"");
    }
    const fuel=source?.fuel||{};
    const fuelKind=field("fuel_kind","Combustibil","select",fuel.kind||"natural_gas",[["natural_gas","Gaz natural"],["lpg","GPL"]]);
    const bill=field("billing_unit","Unitate tarif","select",fuel.billing_unit||"kWh",[["kWh","kWh"],["L","Litru"],["kg","Kilogram"]]);
    const basis=field("basis","Bază energie","select",fuel.basis||"HHV",[["HHV","PCS"],["LHV","PCI"]]);
    const tariff=field("tariff","Tarif combustibil","number",fuel.tariff);tariff.min="0";tariff.step="any";
    const currency=field("currency","Monedă","text",fuel.currency||"RON");
    const factor=field("factor","Factor kWh / unitate (GPL)","number",fuel.billing_kwh_per_unit);factor.min=".000001";factor.step="any";
    const equivalent=document.createElement("p");form.append(equivalent);
    const update=()=>{
      const hp=kind.value==="heat_pump",gas=kind.value==="gas";
      for(const k of ["compressor","defrost","compressor_frequency","requested_compressor_frequency","auxiliary_heat_request"])mapping[k].parentElement.hidden=!hp&&!mapping[k].value;
      mapping.burner.parentElement.hidden=!gas&&!mapping.burner.value;
      actualModes.defrost.parentElement.hidden=!hp&&!actualModes.defrost.value;actualModes.cooling.parentElement.hidden=!hp&&!actualModes.cooling.value;
      for(const k of ["fluid","density","cp"])fields[k].parentElement.hidden=true;
      electricTariff.parentElement.hidden=tariffMode.value!=="fixed";
      for(const field of [dayStart,nightStart,dayPrice,nightPrice]){field.parentElement.hidden=tariffMode.value!=="day_night";field.required=tariffMode.value==="day_night";}
      priceEntity.parentElement.hidden=tariffMode.value!=="dynamic";priceEntity.required=tariffMode.value==="dynamic";
      scenarioCop.parentElement.hidden=!["heat_pump","electric"].includes(kind.value);exportPrice.parentElement.hidden=scenarioCop.parentElement.hidden;for(const e of [solarWatts,solarReserve,solarSoc])e.parentElement.hidden=scenarioCop.parentElement.hidden;solarNote.hidden=scenarioCop.parentElement.hidden;
      deviceIdentity.parentElement.hidden=profile.value!=="generic"||kind.value==="unintegrated";identityNote.hidden=deviceIdentity.parentElement.hidden;deviceAssociation.hidden=deviceIdentity.parentElement.hidden;
      controlLabel.hidden=kind.value==="unintegrated";if(controlLabel.hidden)controlEnabled.checked=false;
      for(const key of ["prefix"])fields[key].parentElement.hidden=profile.value!=="midea";
      for(const e of Object.values(commandFields))e.parentElement.hidden=profile.value!=="generic"||!controlEnabled.checked;
      for(const key of ["cascade_group","cascade_role"])fields[key].parentElement.hidden=kind.value!=="heat_pump";
      fields.cascade_strategy.parentElement.hidden=kind.value!=="heat_pump"||!fields.cascade_group.value.trim()||fields.cascade_role.value!=="leader";masterFieldset.hidden=fields.cascade_strategy.parentElement.hidden;
      for(const key of ["subtype","parent_id"])fields[key].parentElement.hidden=kind.value!=="electric";
      for(const key of ["fuel_kind","billing_unit","basis","tariff","currency","factor"])fields[key].parentElement.hidden=kind.value!=="gas";
      if(kind.value==="gas"){if(fuelKind.value==="natural_gas")bill.value="kWh";else if(bill.value==="kWh")bill.value="L";factor.parentElement.hidden=fuelKind.value==="natural_gas";equivalent.textContent=tariff.value!==""&&((fuelKind.value==="natural_gas")||Number(factor.value)>0)?"Echivalent: "+(Number(tariff.value)/(fuelKind.value==="natural_gas"?1:Number(factor.value))).toFixed(3)+" "+currency.value+"/kWh combustibil":"";}else equivalent.textContent="";
    };
    controlEnabled.onchange=update;fields.cascade_group.oninput=update;fields.cascade_role.onchange=update;tariffMode.onchange=update;
    kind.onchange=()=>{if(kind.value!=="heat_pump")profile.value="generic";update();};profile.onchange=()=>{if(profile.value==="midea")kind.value="heat_pump";update();};fuelKind.onchange=()=>{factor.value="";tariff.value="";update();};bill.onchange=()=>{factor.value="";tariff.value="";update();};tariff.oninput=update;factor.oninput=update;currency.oninput=update;update();
    const search=document.createElement("input");search.type="search";search.placeholder=this.uiText("Caută entități după nume sau ID");search.setAttribute("aria-label",this.uiText("Caută entități"));form.insertBefore(search,form.firstChild);
    const registryFilter=document.createElement("select");registryFilter.setAttribute("aria-label",this.uiText("Filtrează după dispozitiv HA"));registryFilter.add(new Option("Toate dispozitivele",""));
    for(const d of this.sourceInventory.registry_devices||[])registryFilter.add(new Option([d.name,d.manufacturer,d.model,...d.integrations].filter(Boolean).join(" · "),d.id));
    form.insertBefore(registryFilter,search.nextSibling);
    const searchableFields=[...form.querySelectorAll("select")].filter(s=>Array.from(s.options).some(o=>/^(sensor|binary_sensor|climate|number|switch|select)\./.test(o.value)));
    const allOptions=new Map(searchableFields.map(s=>[s,Array.from(s.options).map(o=>[o.value,o.textContent])]));
    search.oninput=()=>{const q=search.value.trim().toLowerCase(),device=(this.sourceInventory.registry_devices||[]).find(d=>d.id===registryFilter.value),ids=device?new Set(device.entities):null;for(const s of searchableFields){const current=s.value;s.replaceChildren();for(const [v,t] of allOptions.get(s))if(!v||v===current||(!ids||ids.has(v))&&(t.toLowerCase().includes(q)||v.toLowerCase().includes(q)))s.add(new Option(t,v));s.value=current;}};
    registryFilter.onchange=search.oninput;
    const showDevice=()=>{deviceAssociation.replaceChildren();if(deviceIdentity.parentElement.hidden)return;const d=(this.sourceInventory.registry_devices||[]).find(x=>x.id===deviceIdentity.value);if(!d)return;for(const m of d.existing_sources||[]){if(m.id===source?.id)continue;const b=document.createElement("button");b.type="button";b.textContent=this.uiText("Configurează dispozitivul deja asociat · ")+m.name;b.onclick=()=>{const s=this.sourceInventory.sources.find(x=>x.id===m.id);if(s&&window.confirm(this.uiText("Deschizi sursa existentă?")))this.editInventorySource(s);};deviceAssociation.append(b);}};
    deviceIdentity.onchange=()=>{const d=(this.sourceInventory.registry_devices||[]).find(x=>x.id===deviceIdentity.value);controlEnabled.checked=false;update();if(d){if(!fields.name.value)fields.name.value=d.name;if(!fields.manufacturer.value)fields.manufacturer.value=d.manufacturer||"";if(!fields.model.value)fields.model.value=d.model||"";}registryFilter.value=deviceIdentity.value;search.oninput();showDevice();};
    if(deviceIdentity.value){registryFilter.value=deviceIdentity.value;search.oninput();}showDevice();
    const save=document.createElement("button");save.type="submit";save.textContent=this.uiText("Salvează echipamentul");const localStatus=document.createElement("p");localStatus.className="equipment-editor-status";localStatus.setAttribute("role","status");form.append(localStatus);root.append(form);showAssociation();
    let lastProfile=profile.value;
    const profileChange=profile.onchange;profile.onchange=()=>{if(profile.value!==lastProfile)controlEnabled.checked=false;lastProfile=profile.value;profileChange();showAssociation();showDevice();};
    const kindChange=kind.onchange;kind.onchange=()=>{kindChange();if(profile.value!==lastProfile){controlEnabled.checked=false;lastProfile=profile.value;update();}showAssociation();showDevice();};
    const cancel=document.createElement("button");cancel.type="button";cancel.textContent=this.uiText("Anulează");cancel.onclick=()=>root.replaceChildren();const actions=document.createElement("div");actions.className="editor-actions";actions.append(save,cancel);form.append(actions);
    if(source){const advanced=document.createElement("button");advanced.type="button";advanced.textContent=this.uiText("Referințe și parametri avansați");advanced.onclick=()=>{if(window.confirm(this.uiText("Deschizi formularul avansat? Modificările nesalvate din formularul curent se pierd.")))this.openEquipmentDetails(source.id);};root.append(advanced);}
    const fold=(label,nodes,open=false)=>{const d=document.createElement("details"),h=document.createElement("summary"),body=document.createElement("div");d.className="editor-fold";d.open=open;h.textContent=this.uiText(label);d.append(h,body);form.insertBefore(d,localStatus);for(const n of nodes)if(n)body.append(n);return d;};
    const nodes=keys=>keys.map(k=>fields[k]?.parentElement);
    const sensors=fold("Senzori și mapări",[search,registryFilter,fields.activity_entity.parentElement,...Object.values(mapping).map(e=>e.parentElement)],false);
    const commands=fold("Comenzi și control · Expert",[controlLabel,...Object.values(commandFields).map(e=>e.parentElement),...nodes(["cascade_group","cascade_role","cascade_strategy","subtype","parent_id"]),masterFieldset],false);
    const costs=fold("Tarife și randament",[...nodes(["electric_tariff","tariff_mode","electric_currency","day_start","night_start","day_price","night_price","price_entity","scenario_cop","export_price","solar_watts","solar_reserve","solar_soc","fuel_kind","billing_unit","basis","tariff","currency","factor"]),solarNote,tariffNote,equivalent],section==="costs");
    fold("Măsurători și stări · Expert",[...Object.values(flags).map(e=>e.parentElement),reported.parentElement,...Object.values(actualModes).map(e=>e.parentElement)],false);
    form.addEventListener("invalid",e=>{const d=e.target.closest("details");if(d)d.open=true;localStatus.textContent=this.uiText("Verifică valoarea câmpului indicat.");},true);
    if(section==="costs")costs.scrollIntoView({block:"start"});else heading.scrollIntoView({block:"start"});
    form.onsubmit=async e=>{
      e.preventDefault();if(!form.reportValidity()||save.disabled)return;
      const payload={id:source?.id??null,name:fields.name.value,source_type:kind.value,profile:profile.value,prefix:prefix.value,manufacturer:fields.manufacturer.value,model:fields.model.value,capacity_kw:capacity.value===""?null:Number(capacity.value),activity_entity:fields.activity_entity.value||null,cascade_group:kind.value==="heat_pump"?fields.cascade_group.value:"",cascade_role:fields.cascade_role.value,cascade_strategy:fields.cascade_strategy.value,subtype:kind.value==="electric"?fields.subtype.value:"",parent_id:kind.value==="electric"?fields.parent_id.value||null:null,bindings:Object.fromEntries(Object.entries(mapping).map(([k,v])=>[k,v.value||null]))};
      payload.reported_mode={entity_id:reported.value||null,states:Object.fromEntries(Object.entries(actualModes).map(([k,v])=>[k,v.value||null]))};
      const masterMap=Object.fromEntries(Object.entries(masterBindings).filter(([r,e])=>e.value).map(([r,e])=>[r,e.value]));payload.cascade_controller=!masterFieldset.hidden&&Object.keys(masterMap).length?{reference:masterRef.value,enabled:masterEnabled.checked,bindings:masterMap,strategy_options:Object.fromEntries(Object.entries(strategyOptions).filter(([r,e])=>e.value).map(([r,e])=>[r,e.value]))}:null;
      payload.device_id=profile.value==="generic"&&kind.value!=="unintegrated"?deviceIdentity.value||null:null;
      payload.control_enabled=controlEnabled.checked;payload.controls=profile.value==="generic"&&kind.value!=="unintegrated"?Object.fromEntries(Object.entries(commandFields).map(([k,v])=>[k,v.value||null])):{};payload.zone_ids=source?.zone_ids||[];
      payload.measurement={tariff:tariffMode.value!=="fixed"||electricTariff.value===""?null:Number(electricTariff.value),currency:electricCurrency.value,power_boundary_confirmed:flags.power_boundary_confirmed.checked,energy_boundary_confirmed:flags.energy_boundary_confirmed.checked};
      payload.tariff_plan=tariffMode.value==="day_night"?{mode:"day_night",currency:electricCurrency.value,day_start:dayStart.value,night_start:nightStart.value,day_price:Number(dayPrice.value),night_price:Number(nightPrice.value)}:tariffMode.value==="dynamic"?{mode:"dynamic",currency:electricCurrency.value,entity_id:priceEntity.value}:{mode:"fixed"};
      if(["heat_pump","electric"].includes(kind.value)){payload.scenario_cop=scenarioCop.value===""?null:Number(scenarioCop.value);payload.export_price={price:exportPrice.value===""?null:Number(exportPrice.value),currency:electricCurrency.value};payload.solar_plan=solarWatts.value===""?null:{additional_w:Number(solarWatts.value),reserve_w:Number(solarReserve.value),min_soc:Number(solarSoc.value)};}
      if(kind.value==="gas"&&tariff.value!=="")payload.fuel={kind:fuelKind.value,basis:basis.value,billing_unit:bill.value,tariff:Number(tariff.value),currency:currency.value,billing_kwh_per_unit:fuelKind.value==="natural_gas"?1:factor.value===""?null:Number(factor.value)};
      save.disabled=true;localStatus.textContent=this.uiText("Se salvează…");const note=this.$("#source-catalog-note");
      try{this.sourceInventory=await this._hass.callWS({type:"hyundai_controller/source_save",entry_id:this._panel.config.entry_id,revision,payload});root.replaceChildren();this.renderInventoryList();this.renderInventoryCards();note.textContent=this.uiText("Echipament salvat în configurația comună.");}catch(err){this.showActionError(err,["Salvare echipament","Save equipment"]);localStatus.textContent=note.textContent=this.uiText("Configurația nu a fost salvată: ")+(err.message||"eroare");localStatus.scrollIntoView({block:"nearest"});}finally{save.disabled=false;}
    };
  }

  closeEquipmentDetails(force=false){
    const c=this.equipmentChild;if(!force&&c&&(c.setupBusy||!c.confirmDiscard()))return false;
    this.equipmentToken=(this.equipmentToken||0)+1;
    this.equipmentThemeCleanup?.();this.equipmentThemeCleanup=null;
    this.equipmentChild=null;this.equipmentProvider=null;
    c?.remove();return true;
  }
  async openEquipmentDetails(sourceId){
    if(!this.closeEquipmentDetails())return;
    const token=this.equipmentToken,root=this.$("#source-editor"),owner=this._panel.config.entry_id;
    root.replaceChildren();
    const back=document.createElement("button");back.type="button";back.textContent=this.uiText("Înapoi la configurator");back.onclick=async()=>{if(!this.closeEquipmentDetails())return;root.replaceChildren();await this.loadInventory(true);};root.append(back);
    const note=document.createElement("p");note.textContent=this.uiText("Se încarcă referințele echipamentului…");root.append(note);
    try{
      const info=await this._hass.callWS({type:"hyundai_controller/thermelyvo_status",entry_id:owner}),provider=thermelyvoProvider(info);
      if(!provider||provider.prefix!=="hyundai_controller_thermelyvo")throw Error(this.uiText("Motorul de analiză nu este disponibil pentru referințele avansate. Configurarea principală rămâne disponibilă."));
      await import(provider.asset);
      if(this.equipmentToken!==token||this.page!=="source-catalog"||!this.isConnected)return;
      const proxy=thermelyvoHass(this._hass,provider,this.uiLanguage,(error,action)=>this.showActionError(error,action)),entries=await proxy.callWS({type:provider.prefix+"/overview"});
      const entry=entries.find(e=>e.topology?.sources?.some(s=>s.id===sourceId));
      if(!entry)throw Error("Sursa nu mai există în catalog.");
      const cfg=await proxy.callWS({type:provider.prefix+"/configuration",entry_id:entry.entry_id});
      if(this.equipmentToken!==token||this.page!=="source-catalog"||!this.isConnected)return;
      const child=document.createElement(provider.tag);child.hubEquipmentSource=sourceId;child.panelLanguage=this.uiLanguage;child.entries=entries;child.loaded=true;child.setup=cfg;child.setupEntry=entry.entry_id;child.hass=proxy;
      this.equipmentChild=child;this.equipmentProvider=provider;note.remove();root.append(child);this.equipmentThemeCleanup=applyTermicHubTheme(child);
    }catch(e){if(this.equipmentToken===token)note.textContent=this.uiText("Referințe indisponibile: ")+(e.message||"");}
  }
  async loadThermalArchives(){
    const area=this.$("#thermal-archives"),note=this.$("#thermal-tools-note");
    area.replaceChildren();note.textContent="";
    const embedded=this.thermelyvoCurrent?.prefix==="hyundai_controller_thermelyvo";
    this.$("#thermal-reset-toggle").disabled=!embedded;
    if(!embedded){note.textContent="Pentru resetarea configurației, migrează mai întâi integrarea separată în Termic Hub.";return;}
    try{
      const data=await this._hass.callWS({type:"hyundai_controller/thermelyvo_archives",entry_id:this._panel.config.entry_id});
      if(!this.isConnected||this.page!=="thermelyvo")return;
      for(const item of data){
        const fold=document.createElement("details"),title=document.createElement("summary");
        title.textContent="Arhivă · "+new Date(item.created_at).toLocaleString("ro-RO");fold.append(title);
        for(const kind of ["configuration",...item.kinds]){
          const button=document.createElement("button");button.type="button";button.textContent="Exportă "+({configuration:"configurația",history:"istoricul",journal:"jurnalul",profiles:"profilurile",reports:"rapoartele",energy:"energia",defrost:"degivrările",fuel:"combustibilul",modes:"regimurile",intelligence:"învățarea",intelligence_pending:"observațiile în așteptare",configuration_draft:"schița"}[kind]||kind);
          button.onclick=async()=>{button.disabled=true;try{
            const payload=await this._hass.callWS({type:"hyundai_controller/thermelyvo_archive_export",entry_id:this._panel.config.entry_id,archive_id:item.id,kind});
            const url=URL.createObjectURL(new Blob([JSON.stringify(payload,null,2)],{type:"application/json"})),a=document.createElement("a");
            a.href=url;a.download="termoreglare-"+item.id+"-"+kind+".json";document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
          }catch(e){this.showActionError(e,["Export arhivă","Export archive"]);note.textContent="Export nereușit: "+(e.message||"eroare");}finally{button.disabled=false;}};fold.append(button);
        }area.append(fold);
      }
    }catch(e){note.textContent="Arhivele nu au putut fi citite: "+(e.message||"eroare");}
  }
  async resetThermal(mode){
    const child=this.thermelyvoChild,note=this.$("#thermal-tools-note");
    if(this.thermalResetBusy||this.thermelyvoCurrent?.prefix!=="hyundai_controller_thermelyvo"||!child||child.setupBusy||child.journalSaving||!child.confirmDiscard())return;
    if(!window.confirm(mode==="archive"?"Confirmi resetarea configurației și păstrarea istoricului anterior într-o arhivă exportabilă?":"Confirmi o configurație și învățare nouă? Datele vechi nu vor fi folosite; copia de recuperare rămâne pe disc."))return;
    this.thermalResetBusy=true;
    const buttons=[...this.shadowRoot.querySelectorAll("#thermal-tools button,#thermal-settings")];buttons.forEach(b=>b.disabled=true);
    note.textContent="Se salvează configurația anterioară și se repornește exclusiv motorul Termoreglare.";
    try{
      await this._hass.callWS({type:"hyundai_controller/thermelyvo_reset",entry_id:this._panel.config.entry_id,mode,confirmed:true});
      this.$("#thermal-reset-options").hidden=true;
      await this.openThermelyvo();
      this.$("#thermal-tools").hidden=false;
      await this.loadThermalArchives();
      this.$("#thermal-tools-note").textContent="Configurația a fost resetată. Configurează instalația din nou.";
    }catch(e){this.showActionError(e,["Resetare termoreglare","Thermal reset"]);note.textContent="Resetarea nu a fost confirmată: "+(e.message||"eroare")+". Datele anterioare nu sunt șterse.";}
    finally{this.thermalResetBusy=false;buttons.forEach(b=>b.disabled=false);}
  }
  async openThermelyvo(){
    const token=(this.thermelyvoToken||0)+1;this.thermelyvoToken=token;
    const mount=this.$("#thermelyvo-mount"),status=this.$("#thermelyvo-status");
    this.thermelyvoThemeCleanup?.();this.thermelyvoThemeCleanup=null;
    this.$("#thermal-settings").hidden=true;this.$("#thermal-tools").hidden=true;
    mount.replaceChildren();this.thermelyvoChild=null;this.thermelyvoCurrent=null;
    const show=(message,action,label)=>{
      status.replaceChildren();status.textContent=message;
      if(action){const button=document.createElement("button");button.type="button";button.textContent=label||"Încearcă din nou";button.onclick=action;status.append(button);}
    };
    if(!this._hass?.user?.is_admin){show("ThermelYVO necesită un cont administrator Home Assistant.");return;}
    const owner=this._panel?.config?.entry_id;
    if(!owner){show("Configurația Termic Hub nu este disponibilă.",()=>this.openThermelyvo());return;}
    show("Se conectează la motorul local ThermelYVO…");
    try{
      const info=await bounded(()=>this._hass.callWS({type:"hyundai_controller/thermelyvo_status",entry_id:owner}),10000,"Motorul nu răspunde.");
      if(this.thermelyvoToken!==token||this.page!=="thermelyvo"||!this.isConnected)return;
      const provider=thermelyvoProvider(info);
      if(!provider){
        const messages={retry_ready:"Configurația este copiată, dar motorul nu a pornit. Poți reîncerca pornirea fără recopiere.",migration_ready:"ThermelYVO separat este oprit. Poți copia configurația și istoricul în motorul Termic Hub după un backup HA.",fresh_ready:"Nu există o instalare ThermelYVO de migrat. Poți crea o configurație nouă.",conflict:"Există o migrare salvată, dar motorul separat nu este oprit sau motorul intern nu a pornit. Verifică starea înainte de continuare.",missing:"Motorul ThermelYVO nu este disponibil. Controlul surselor rămâne funcțional.",unsupported:"Versiunea ThermelYVO separată nu a fost validată pentru acest candidat."};
        show(messages[info?.mode]||"Motorul ThermelYVO nu este disponibil.",()=>this.openThermelyvo());
        if(["migration_ready","fresh_ready","retry_ready"].includes(info?.mode)){
          const button=document.createElement("button");button.type="button";button.textContent=info.mode==="migration_ready"?"Copiază configurația și istoricul":info.mode==="retry_ready"?"Repornește motorul intern":"Creează configurație ThermelYVO";
          button.onclick=async()=>{
            if(!window.confirm(info.mode==="retry_ready"?"Confirmi reîncercarea pornirii motorului intern?":info.mode==="migration_ready"?"Confirmi că ai făcut un backup HA complet, ai dezactivat integrarea ThermelYVO separată și dorești copierea datelor fără ștergerea originalelor?":"Confirmi crearea unei configurații noi, fără istoric?"))return;
            button.disabled=true;
            try{
              await this._hass.callWS({type:"hyundai_controller/thermelyvo_initialize",entry_id:owner,action:info.mode==="migration_ready"?"migrate":info.mode==="retry_ready"?"retry":"fresh",confirmed:true});
              if(this.page==="thermelyvo")await this.openThermelyvo();
            }catch(e){this.showActionError(e,["Inițializare termoreglare","Thermal initialization"]);if(this.page==="thermelyvo")show("Operația nu a fost confirmată: "+(e.message||"eroare")+". Datele originale nu sunt șterse.",()=>this.openThermelyvo());}
            finally{button.disabled=false;}
          };status.append(button);
        }
        return;
      }
      await bounded(()=>import(provider.asset),15000,"Interfața ThermelYVO nu a putut fi încărcată.");
      if(this.thermelyvoToken!==token||this.page!=="thermelyvo"||!this.isConnected)return;
      if(!customElements.get(provider.tag))throw Error("Componenta ThermelYVO nu este înregistrată.");
      const child=document.createElement(provider.tag);
      child.panelLanguage=this.uiLanguage;child.hass=thermelyvoHass(this._hass,provider,this.uiLanguage,(error,action)=>this.showActionError(error,action));
      this.thermelyvoCurrent=provider;this.thermelyvoChild=child;mount.append(child);
      this.thermelyvoThemeCleanup=applyTermicHubTheme(child);
      this.$("#thermal-settings").hidden=false;
      status.textContent="";
    }catch(e){
      if(this.thermelyvoToken===token&&this.page==="thermelyvo")show("ThermelYVO indisponibil: "+(e.message||"eroare")+". Sursele de căldură rămân accesibile.",()=>this.openThermelyvo());
    }
  }
  closeThermelyvo(force=false){
    const child=this.thermelyvoChild;
    if(!force&&(this.thermalResetBusy||(child&&(child.setupBusy||child.journalSaving))))return false;
    if(!force&&child?.confirmDiscard&&!child.confirmDiscard())return false;
    this.thermelyvoToken=(this.thermelyvoToken||0)+1;
    this.thermelyvoThemeCleanup?.();this.thermelyvoThemeCleanup=null;
    this.thermelyvoChild=null;this.thermelyvoCurrent=null;
    this.$("#thermelyvo-mount").replaceChildren();
    return true;
  }
  disconnectedCallback(){this.closeEquipmentDetails(true);this.closeThermelyvo(true);}
  navigate(page){
    if(this.page==="source-catalog"&&page!=="source-catalog"&&!this.closeEquipmentDetails())return;
    if(this.page==="thermelyvo"&&page!=="thermelyvo"&&!this.closeThermelyvo())return;
    if(this.page==="thermelyvo"&&page==="thermelyvo")return;
    this.page=page;
    this.$("#thermelyvo-page").hidden=page!=="thermelyvo";
    this.$("#equipment-menu").open=false;
    this.$("#equipment-menu").hidden=page!=="home";
    this.$("#refresh-equipment").hidden=page!=="home";
    this.$("#sub-back").hidden=["home","hub","thermelyvo"].includes(page);
    this.$("#extra-page").hidden=!["costs","meter","journal","advanced","about"].includes(page);
    this.$("#meter-controls").hidden=page!=="meter";
    if(!this.$("#extra-page").hidden)this.renderExtra();
    this.scrollTop=0;
    this.$("#home").hidden=page!=="home";
    this.$("#source-catalog").hidden=page!=="source-catalog";
    if(page==="source-catalog")this.loadInventory(true);
    this.$("#hub").hidden=page!=="hub";
    this.$("#boiler-settings").hidden=!["boiler-settings","boiler-diagnostics"].includes(page);
    if(page.startsWith("boiler-"))this.buildBoilerSettings();
    this.$("#house").hidden=true;
    this.$(".catalog").hidden=!["settings","diagnostics"].includes(page);
    this.$(".insights").hidden=page!=="learning";
    if(page==="learning"){this.renderLearning(true);this.refreshHomeHeat();}
    this.$(".filter").hidden=page!=="settings";
    for(const button of this.shadowRoot.querySelectorAll("nav button"))
      button.setAttribute("aria-pressed",String(button.dataset.page==="thermelyvo"?page==="thermelyvo":page!=="thermelyvo"));
    this.$("#search").value="";
    this.buildCatalog();
    if(page==="thermelyvo")this.openThermelyvo();
    if(page==="home"){this.inventoryCardsKey=null;this.loadInventory(false);}
  }
  moreInfo(entityId){
    if(this._hass?.states[entityId])
      this.dispatchEvent(new CustomEvent("hass-more-info",{detail:{entityId},bubbles:true,composed:true}));
  }
  catalogId(item){return item.domain+"."+this._panel.config.prefix+"_"+item.key;}
  catalogTitle(item){return this.uiLanguage==="en"?item.title_en||item.title:item.title;}
  catalogGroup(item){return this.uiLanguage==="en"?item.group_en||item.group:item.group;}
  buildCatalog(){
    const root=this.$("#groups");
    root.replaceChildren();
    this.values.clear();
    if(!["settings","diagnostics"].includes(this.page) || !this._panel?.config?.prefix || !this._hass)return;
    const search=normalize(this.$("#search").value.trim()), groups=new Map();
    for(const item of catalog){
      if(item.tab!==this.page || !this._hass.states[this.catalogId(item)])continue;
      if(item.tab==="settings" && this.$("#editable").checked && !item.range)continue;
      if(search && !normalize([item.title,item.title_en,item.key,item.menu,item.register,item.group,item.group_en].join(" ")).includes(search))continue;
      if(!groups.has(item.group)){
        const box=document.createElement("details");
        box.className="surface";box.open=!!search;
        const summary=document.createElement("summary");summary.textContent=this.catalogGroup(item);summary.className="category-summary";box.append(summary);root.append(box);
        if(item.group==="Curbă meteo · încălzire"){
          const line=document.createElement("p");line.className="curve-line";line.id="curve-points";
          box.append(line);
        }
        groups.set(item.group,box);
      }
      const box=groups.get(item.group),row=document.createElement("div");
      row.className="row";
      const text=document.createElement("span");text.className="item-text";text.textContent=this.catalogTitle(item);
      const info=document.createElement("small");
      info.textContent=[item.menu&&(this.uiLanguage==="en"?"Menu ":"Meniu ")+item.menu,item.register!=null&&"Reg. "+item.register].filter(Boolean).join(" · ");
      text.append(info);
      const interactive=item.range || this.page==="diagnostics";
      const value=document.createElement(interactive?"button":"span");value.className="reading";
      if(interactive)value.onclick=()=>item.range?this.edit(item.key):this.moreInfo(this.catalogId(item));
      row.append(text,value);box.append(row);this.values.set(item,value);
    }
    if(!groups.size)root.textContent=this.page==="settings" && this.$("#editable").checked?"Niciun parametru reglabil găsit. Debifează filtrul pentru a vedea și valorile de consultat.":"Nicio entitate găsită.";
    this.refreshCatalog();
  }
  refreshCatalog(){
    const points=this.$("#curve-points");
    if(points){
      const pair=(x,y)=>display(number(this.state(x)),"°C")+" afară → "+display(number(this.state(y)),"°C")+" pe tur";
      points.textContent=[pair("t4h1","t1seth1"),pair("t4h2","t1seth2")].join("  /  ");
    }
    for(const [item,node] of this.values){
      const state=this._hass.states[this.catalogId(item)];
      const raw=state?.state,unit=state?.attributes?.unit_of_measurement||"";
      const value=number(raw);
      const label=value!==null?display(value,unit).trim():!usable(raw)?"—":raw==="on"?"Activ":raw==="off"?"Oprit":raw;
      if(node.textContent!==label)node.textContent=label;
      if(item.range)node.disabled=!!this.busy||this.transitionBusy()||!this.allowed(item.key);
    }
  }
  bounds(key){
    const item=serviceSettings.get(key);
    if(!item){const [lo,hi]=this.limits();return [lo,hi,1,"°C"];}
    const [min,max,step,unit]=item.range;
    const attrs=this.entity(key)?.attributes||{};
    const lo=number(attrs.min),hi=number(attrs.max);
    if(attrs.unit_of_measurement!==unit)return [null,null,step,unit];
    return [lo===null?min:Math.max(lo,min),hi===null?max:Math.min(hi,max),step,unit];
  }
  validNumber(key,value){
    const v=number(value),[lo,hi,step]=this.bounds(key);
    if(v===null || lo===null || hi===null || v<lo || v>hi)return false;
    const definition=serviceSettings.get(key);
    if(!aligned(v,definition?.range[0]??lo,step))return false;
    const attrs=this.entity(key)?.attributes||{},entityStep=number(attrs.step);
    return !entityStep || aligned(v,number(attrs.min)??lo,entityStep);
  }
  set panel(value){const changed=this._panel?.config?.prefix!==value?.config?.prefix;this._panel=value;if(changed && this.page!=="home")this.buildCatalog();this.refresh();}
  set hass(value){const first=!this._hass;this._hass=value;if(this.equipmentChild&&this.equipmentProvider){if(value?.user?.is_admin)this.equipmentChild.hass=thermelyvoHass(value,this.equipmentProvider,this.uiLanguage,(error,action)=>this.showActionError(error,action));else this.closeEquipmentDetails(true);}if(this.thermelyvoChild&&this.thermelyvoCurrent){if(value?.user?.is_admin)this.thermelyvoChild.hass=thermelyvoHass(value,this.thermelyvoCurrent,this.uiLanguage,(error,action)=>this.showActionError(error,action));else{this.closeThermelyvo(true);this.openThermelyvo();}}if(first && this.page!=="home")this.buildCatalog();this.refresh();}
  id(key){const [domain,suffix]=fields[key];return domain+"."+this._panel.config.prefix+"_"+suffix;}
  entity(key){return this._hass.states[this.id(key)];}
  state(key){return this.entity(key)?.state;}
  limits(){return ["min","max"].map(key=>number(this.state(key)));}
  options(key){
    if(key==="weather")return ["on","off"];
    const inputOptions=this.entity(key)?.attributes.options;
    if(key==="mode")return (Array.isArray(inputOptions)?inputOptions:[]).filter(x=>Object.hasOwn(translate,x));
    if(key==="curve")return Array.from({length:9},(_,i)=>String(i+1));
    return [];
  }
  allowed(key){
    return !this.lockReason(key);
  }
  lockReason(key){
    if(!usable(this.state(key)))return "Entitatea nu raportează o valoare disponibilă.";
    if(serviceSettings.has(key)){
      const [lo,hi]=this.bounds(key);
      return number(this.state(key))!==null && lo!==null && hi!==null && lo<=hi ? "" : "Verifică unitatea și limitele raportate de modul.";
    }
    if(key==="mode")return this.options(key).length?"":"Modulul nu raportează modurile disponibile.";
    if(this.state("mode")!=="Heat")return "Disponibil în modul Încălzire.";
    const weather=this.state("weather");
    if(!["on","off"].includes(weather))return "Starea compensării meteo este indisponibilă.";
    if(key==="curve" && weather==="off")return "Activează compensarea meteo pentru a alege curba.";
    if(key==="manual"){
      if(weather==="on")return "Curba meteo stabilește turul. Oprește compensarea pentru a regla manual.";
      const [lo,hi]=this.limits();
      if(lo===null || hi===null || lo>hi)return "Modulul nu raportează limite valide pentru tur.";
    }
    return "";
  }
  renderLearning(force=false){
    const tr=value=>this.uiText(value);
    const id=this._panel?.config?.learning_entity;
    const entity=this._hass?.states?.[id];
    if(!force && this.learningState===entity)return;
    this.learningState=entity;
    this.renderObservations(entity);
    const data=entity?.attributes?.insights||{};
    this.$("#quality").textContent=this.legacyInsightText(data.quality) || (id?tr("Se așteaptă date locale."):tr("Învățarea este oprită sau senzorul este indisponibil."));
    if(entity?.attributes?.last_sample) this.$("#quality").textContent += " Ultima citire: "+new Date(entity.attributes.last_sample*1000).toLocaleTimeString("ro-RO")+".";
    this.$("#chart").hidden=!entity;
    const root=this.$("#findings");root.replaceChildren();
    for(const [key,title] of Object.entries({gap:tr("Cum urmărește pompa ținta?"),defrost:tr("Cât durează degivrarea?"),drop:tr("Cu cât scade turul?"),recovery:tr("Când revine turul?")})){
      if(!data[key])continue;
      const section=document.createElement("section");section.className="surface";
      const heading=document.createElement("h3");heading.textContent=title;
      const text=document.createElement("p");text.textContent=this.legacyInsightText(data[key]);
      section.append(heading,text);root.append(section);
    }
    for(const b of this.shadowRoot.querySelectorAll(".periods button"))b.setAttribute("aria-pressed",String(parseInt(b.textContent)===this.hours));
    if(entity&&this.learnMode==="expert")this.drawTrend(entity.attributes.trend||[]);
  }
  renderObservations(entity){
    const tr=value=>this.uiText(value);
    const user=this.$("#learn-user"),expert=this.$("#learn-expert"),metrics=this.$("#learn-metrics");
    user.hidden=this.learnMode==="expert";expert.hidden=this.learnMode!=="expert";
    for(const b of this.shadowRoot.querySelectorAll("[data-learn]"))b.setAttribute("aria-pressed",String(b.dataset.learn===this.learnMode));
    const opened=new Set(Array.from(metrics.querySelectorAll("details[open]")).map(x=>x.dataset.section));
    user.replaceChildren();metrics.replaceChildren();
    const data=entity?.attributes?.observations;
    const health=entity?.attributes||{};
    const card=(root,title,body)=>{
      const section=document.createElement("section");section.className="learn-card";
      const heading=document.createElement("h3");heading.textContent=title;section.append(heading);
      if(root===metrics){const fold=document.createElement("details");fold.className="expert-fold";fold.dataset.section=title;fold.open=opened.has(title);const summary=document.createElement("summary");summary.textContent=title;fold.append(summary,section);heading.hidden=true;root.append(fold);}else root.append(section);
      if(body){const p=document.createElement("p");p.textContent=body;section.append(p);}return section;
    };
    const grid=(section,items)=>{
      const area=document.createElement("div");area.className="learn-metrics-grid";section.append(area);
      for(const [label,value] of items){const tile=document.createElement("div"),name=document.createElement("small"),v=document.createElement("strong");name.textContent=label;v.textContent=value;tile.append(name,v);area.append(tile);}
    };
    const v=(value,unit="")=>Number.isFinite(value)?display(value,unit):tr("Date insuficiente");
    if(!entity||entity.state==="unavailable"||entity.state==="unknown"||health.learning_enabled===false||!data||data.version!==2){
      const reason=health.learning_enabled===false?tr("Învățarea este în pauză; istoricul este păstrat."):!entity||entity.state==="unavailable"?tr("Senzorul de învățare este indisponibil."):Object.values(health.learning_errors||{}).join(" · ")||tr("Așteptăm primele observații.");
      card(user,tr("Stare învățare"),reason);card(metrics,tr("Diagnostic motor"),reason);return;
    }
    if(Object.keys(health.learning_errors||{}).length){card(user,tr("Observare parțială"),tr("Unele analize nu sunt disponibile; verifică Expert."));card(metrics,tr("Erori motor"),Object.entries(health.learning_errors).map(([k,v])=>k+": "+v).join(" · "));}
    const current=data.current||{},u=data.user||{},p=data.pdc||{},a=data.ariston||{},d=data.defrost||{},ahs=data.ahs||{},minutes=data.minutes||{};
    const overview={title:tr("Analiza surselor de căldură"),reason:tr("Observații privind Hyundai, Ariston, degivrări și comutări."),next:tr("Pentru recomandări de reglaj, deschide tabul Termoreglare."),tone:"waiting"};
    const addText=(section,text,cls)=>{const el=document.createElement("p");if(cls)el.className=cls;el.textContent=text;section.append(el);return el;};
    const decision=card(user,overview.title);
    decision.classList.add("learn-decision");decision.dataset.tone=overview.tone;
    const kicker=document.createElement("small");kicker.className="decision-label";kicker.textContent=tr("OBSERVAȚII SURSE");decision.prepend(kicker);
    addText(decision,overview.reason);
    const next=addText(decision,"","next-step");const nextLabel=document.createElement("strong");nextLabel.textContent=tr("Ce ai de făcut: ");next.append(nextLabel,document.createTextNode(overview.next));
    addText(decision,tr("Integrarea doar recomandă. Nu schimbă singură reglajele."),"learn-subtle");
    const tc={phase:current.phase,outside:current.outside,flow:current.flow, target:current.target,back:current.back};
    const currentPhase={PDC:tr("Pompa de căldură încălzește"),AHS:tr("Centrala încălzește"),defrost:tr("Pompa se degivrează"),idle:tr("Sursele sunt în repaus"),transition:tr("Sistemul este în tranziție"),unknown:tr("Sursa nu poate fi confirmată"),other:tr("Sistemul nu este în încălzire")};
    const liveReport=Boolean(current.phase&&Number.isFinite(current.reported_at)&&Math.abs(Date.now()/1000-current.reported_at)<=360&&!health.learning_errors?.sample&&!health.learning_errors?.observations);
    const status=card(user,tr("Cum funcționează încălzirea"),liveReport?(currentPhase[tc.phase]||tr(u.status)):tr("Starea curentă se actualizează"));
    status.classList.add("status-card");
    const waterNow=liveReport&&Number.isFinite(tc.flow)&&Number.isFinite(tc.target);
    if(waterNow&&tc.phase==="PDC")addText(status,Math.abs(tc.target-tc.flow)<=1?tr("Apa trimisă spre instalație este aproape de temperatura cerută."):tc.target-tc.flow>2?tr("Temperatura apei este momentan sub cea cerută; o singură citire nu dovedește o limitare de putere."):tr("Există o abatere momentană față de ținta apei."));
    grid(status,[[tr("Afară"),v(liveReport?tc.outside:null,"°C")],[tr("Tur real"),v(liveReport?tc.flow:null,"°C")],[tr("Tur cerut"),v(liveReport?tc.target:null,"°C")],[tr("Retur"),v(liveReport?tc.back:null,"°C")]]);
    const sourceSummary=card(user,tr("Performanța surselor · 24 h"),tr("Date observate direct. Recomandările de echilibrare și tur se găsesc în Termoreglare."));
    grid(sourceSummary,[["COP Hyundai",v(p.cop)],[tr("Consum Hyundai"),v(p.electric,"kWh")],[tr("Gaz Ariston"),v(a.gas,"kWh")],[tr("Degivrări"),String(d.count??0)],[tr("Comutări AHS"),String(ahs.switches??0)]]);
    if(d.count>0)addText(sourceSummary,tr("Durată mediană degivrare: ")+v(d.duration,"min"));
    const more=document.createElement("button");more.type="button";more.className="learn-text-btn";more.textContent=tr("Vezi datele tehnice în Expert");more.addEventListener("click",()=>this.$('[data-learn="expert"]').click());sourceSummary.append(more);
    const quality=card(metrics,tr("Calitatea datelor · 24 h"),tr("Acoperirea reprezintă numărul minutelor cu citire, nu procentul de senzori corecți."));
    grid(quality,[[tr("Citiri"),String(data.samples)],[tr("Acoperire"),v(data.coverage,"%")],[tr("Sursă neconfirmată"),v(minutes.unknown||0,"min")],[tr("Tranziție"),v(minutes.transition||0,"min")]]);
    const signals=card(metrics,tr("Valabilitatea semnalelor"),tr("Vârsta ultimei raportări, nu vârsta valorii în sine."));
    grid(signals,Object.entries(health.signals||{}).map(([k,s])=>[k,(s.held?tr("Valoare păstrată · nu este o raportare nouă"):s.valid?tr("Valid"):tr("Lipsă / expirat"))+" · "+(Number.isFinite(s.age_seconds)?Math.round(s.age_seconds/60)+" min":"—")]));
    const ref=health.technical_reference;
    if(ref){
      const section=card(metrics,tr("Referințe tehnice Hyundai"),tr(ref.note));
      grid(section,[[tr("Model de referință"),tr(ref.profile)],[tr("ΔT orientativ"),v(ref.delta_reference,"°C")],[tr("Debit fluxostat orientativ"),ref.flow_reference.join("–")+" m³/h"],[tr("Înălțime pompă maximă"),v(ref.head_max_m,"mCA")],[tr("ΔT observat"),v(ref.delta,"°C")],[tr("Echivalent apă pură"),v(ref.water_equivalent_kw,"kW")]]);
      if(ref.flow_outside_reference){const note=document.createElement("p");note.textContent=tr("Debitul raportat este în afara intervalului orientativ. Nu înseamnă automat defect; verifică măsurarea și condițiile hidraulice.");section.append(note);}
      for(const row of ref.rated||[]){const line=document.createElement("p");line.textContent="A7/W"+row.flow+": "+v(row.heat,tr("kW termici"))+" · "+v(row.electric,tr("kW electrici"))+" · COP "+row.cop;section.append(line);}
      if(ref.water_equivalent_note){const note=document.createElement("p");note.textContent=tr(ref.water_equivalent_note);section.append(note);}
      for(const [label,url] of [[tr("Fișă tehnică publică"),ref.source],[tr("Referință hidraulică"),ref.hydraulics_source]])if(typeof url==="string"&&url.startsWith("https://www.sibotherm.com/")){const link=document.createElement("a");link.href=url;link.target="_blank";link.rel="noopener noreferrer";link.textContent=label;section.append(link,document.createElement("p"));}
    }
    const historicalAdvice=card(metrics,tr("Observații anterioare și context"),tr("Aceste observații nu autorizează modificarea turului. Recomandarea curentă este exclusiv în tabul Termoreglare."));
    addText(historicalAdvice,tr("Recomandările active sunt prezentate exclusiv în ThermelYVO."));
    const hp=card(metrics,tr("Hyundai · încălzire"),tr("Medii ale citirilor disponibile în regim activ; consumul măsurat este parțial dacă există lacune."));
    grid(hp,[[tr("Abatere tur"),v(p.gap,"°C")],["ΔT",v(p.delta,"°C")],[tr("Compresor"),v(p.hz,"Hz")],[tr("Debit"),v(p.flow,"m³/h")],[tr("Putere termică raportată"),v(p.thermal,"kW")],[tr("Energie electrică observată"),v(p.electric,"kWh")],[tr("Energie produsă observată"),v(p.produced,"kWh")],[tr("COP pe intervale pereche"),v(p.cop)]]); 
    const boiler=card(metrics,tr("Ariston · încălzire"),tr("Gazul și energia electrică provin din contoarele raportate; nu reprezintă căldura livrată."));
    grid(boiler,[[tr("Abatere tur"),v(a.gap,"°C")],["ΔT",v(a.delta,"°C")],[tr("Gaz observat"),v(a.gas,"kWh")],[tr("Electricitate observată"),v(a.electric,"kWh")]]);
    const def=card(metrics,tr("Degivrări · 24 h"));
    grid(def,[[tr("Cicluri noi"),String(d.count??0)],[tr("Durată mediană"),v(d.duration,"min")],[tr("Scădere tur"),v(d.drop,"°C")],[tr("Revenire"),v(d.recovery,"min")],[tr("Cicluri din modelul vechi"),String(d.legacy??0)]]);
    const ac=card(metrics,tr("AHS · comutări observate"),tr("Întârzierea se măsoară de la schimbarea cererii AHS până la confirmarea sursei, nu de la apăsarea butonului."));
    grid(ac,[[tr("Comutări urmărite"),String(ahs.switches??0)],[tr("Întârziere mediană"),v(ahs.delay,"min")]]);
    const reasons=card(metrics,tr("Date lipsă sau respinse per indicator"),tr("O citire poate avea mai multe câmpuri lipsă. Contoarele resetate nu sunt transformate în consum negativ."));
    const labels={outside:tr("Exterior"),room:tr("Interior"),flow:tr("Tur Hyundai"),back:tr("Retur Hyundai"),target:tr("Țintă Hyundai"),hz:tr("Frecvență"),water:tr("Debit"),thermal:tr("Putere termică"),boiler_flow:tr("Tur Ariston"),boiler_back:tr("Retur Ariston"),boiler_target:tr("Țintă Ariston"),source_unknown:tr("Sursă necunoscută"),source_transition:tr("Tranziție"),flame_unknown:tr("Flacără necunoscută")};
    for(const [key,count] of Object.entries(data.missing||{}).sort((a,b)=>b[1]-a[1])){const row=document.createElement("div");row.className="reason";const name=document.createElement("span"),value=document.createElement("strong");name.textContent=labels[key]||key;value.textContent=count;row.append(name,value);reasons.append(row);}
    const graph=card(metrics,tr("Evoluție termică · noul model"),tr("Medii pe 15 minute, fără a uni puncte lipsă."));
    const chart=document.createElement("canvas");chart.id="observations-chart";chart.className="graph";graph.append(chart);
    const fold=graph.parentElement;fold.addEventListener("toggle",()=>{if(fold.open)this.drawObservationTrend(chart,data.trend||[]);});if(fold.open)this.drawObservationTrend(chart,data.trend||[]);
  }
  drawObservationTrend(canvas,points){
    const tr=value=>this.uiText(value);
    if(this.learnMode!=="expert")return;
    const width=Math.max(240,canvas.clientWidth),height=145,dpr=window.devicePixelRatio||1;canvas.width=width*dpr;canvas.height=height*dpr;
    const c=canvas.getContext("2d");c.scale(dpr,dpr);const end=Date.now()/1000,start=end-48*3600;
    const rows=points.filter(r=>r[0]>=start&&r[0]<=end),values=rows.flatMap(r=>r.slice(1)).filter(Number.isFinite);
    if(!values.length){c.fillStyle="#c0cfd1";c.fillText(tr("Așteptăm date."),12,24);return;}
    const lo=Math.min(...values)-1,hi=Math.max(...values)+1,x=t=>8+(t-start)/(end-start)*(width-16),y=v=>8+(hi-v)/(hi-lo)*(height-24);
    for(const [col,color] of [[1,"#fac381"],[2,"#f3a979"],[3,"#90d3fa"]]){c.strokeStyle=color;c.fillStyle=color;c.lineWidth=2;let prev=null;for(const row of rows){if(!Number.isFinite(row[col])){prev=null;continue;}if(prev&&row[0]-prev[0]<=900){c.beginPath();c.moveTo(x(prev[0]),y(prev[col]));c.lineTo(x(row[0]),y(row[col]));c.stroke();}c.fillRect(x(row[0])-1,y(row[col])-1,3,3);prev=row;}}
    c.font="11px system-ui";c.fillStyle="#fac381";c.fillText(tr("Țintă"),8,height-2);c.fillStyle="#f3a979";c.fillText(tr("Tur"),72,height-2);c.fillStyle="#90d3fa";c.fillText(tr("Retur"),120,height-2);
  }
  drawTrend(points){
    const tr=value=>this.uiText(value);
    const canvas=this.$("#chart canvas"), width=Math.max(240,canvas.clientWidth), height=145;
    const ratio=window.devicePixelRatio||1;canvas.width=width*ratio;canvas.height=height*ratio;
    const ctx=canvas.getContext("2d");ctx.scale(ratio,ratio);
    const end=Date.now()/1000,start=end-this.hours*3600;
    const rows=points.filter(row=>row[0]>=start && row[0]<=end);
    const values=rows.flatMap(row=>row.slice(1)).filter(Number.isFinite);
    this.$("#chart-note").textContent=values.length?tr("Ultimele ")+this.hours+tr(" ore · punct la 15 minute · °C"):tr("Se așteaptă primele temperaturi valide.");
    if(!values.length)return;
    const lo=Math.floor(Math.min(...values))-1,hi=Math.ceil(Math.max(...values))+1;
    const x=t=>30+(t-start)/(end-start)*(width-37),y=v=>10+(hi-v)/(hi-lo)*(height-23);
    ctx.font="11px system-ui";ctx.fillStyle=getComputedStyle(this).color;
    for(const val of [hi,(hi+lo)/2,lo]){ctx.fillText(String(Math.round(val)),0,y(val)+4);ctx.strokeStyle="#80808055";ctx.beginPath();ctx.moveTo(28,y(val));ctx.lineTo(width,y(val));ctx.stroke();}
    for(const [col,color] of [[1,"#d28d22"],[2,"#da704b"],[3,"#3babb0"]]){
      ctx.strokeStyle=color;ctx.fillStyle=color;ctx.lineWidth=2;let prev=null;
      for(const row of rows){const val=row[col];if(!Number.isFinite(val)){prev=null;continue;}
        if(prev && row[0]-prev[0]<1200){ctx.beginPath();ctx.moveTo(x(prev[0]),y(prev[col]));ctx.lineTo(x(row[0]),y(val));ctx.stroke();}
        ctx.fillRect(x(row[0])-1,y(val)-1,2,2);prev=row;}
    }
  }
  refreshSources(){
    const config=this._panel.config,states=this._hass.states;
    const external=config.meter;
    const meterId=external || "sensor."+config.prefix+"_electricity_consumption";
    const meter=states[meterId],value=number(meter?.state);
    this.$("#meter-label").textContent=external?(meter?.attributes?.friendly_name || "Contor separat"):"3DS Modbus";
    const meterButton=this.$("#meter-value");
    meterButton.textContent=display(value,meter?.attributes?.unit_of_measurement || "");
    meterButton.disabled=!meter;
    meterButton.onclick=()=>this.moreInfo(meterId);
    const mean=states[config.mean];
    this.$("#indoor").textContent=mean?.attributes?.source==="Termoreglare"?display(number(mean.state),mean.attributes?.unit_of_measurement||"°C"):"—";
    this.$("#house-count").textContent=this.uiText("Senzorii interiori se configurează exclusiv în Termoreglare.");
    this.$("#house-list").replaceChildren();
  }
  renderExtra(){
    const tr=value=>this.uiText(value);
    const titles={costs:tr("Consum și costuri"),meter:tr("Contor electric"),journal:tr("Jurnal termic"),advanced:tr("Diagnostic avansat"),about:tr("Despre integrare")};
    const root=this.$("#extra-body"),page=this.page;
    this.$("#extra-title").textContent=titles[page]||"";
    const e=this._hass?.states?.[this._panel?.config?.learning_entity],d=e?.attributes?.observations||{},p=d.pdc||{},a=d.ariston||{};
    const val=(x,u)=>Number.isFinite(x)?display(x,u):"—";
    const key=JSON.stringify([page,d.samples,d.current,d.pdc,d.ariston,d.events,d.missing,this.state("freq"),this.state("freq_target"),this._hass?.states?.["sensor.homeheat_control_ahs_transition"]?.state]);
    if(this.extraKey===key)return;this.extraKey=key;root.replaceChildren();
    const line=(label,value)=>{const r=document.createElement("div");r.className="row";const l=document.createElement("span"),v=document.createElement("strong");l.textContent=tr(label);v.textContent=value;r.append(l,v);root.append(r);};
    const note=t=>{const p=document.createElement("p");p.className="muted";p.textContent=t;root.append(p);};
    const jump=(title,dest,expert=false)=>{const b=document.createElement("button");b.textContent=title;b.onclick=()=>{if(expert)this.learnMode="expert";this.navigate(dest);};root.append(b);};
    if(page==="costs"){
      note(tr("Consum observat în ultimele 24 h. Datele incomplete nu sunt totaluri zilnice."));
      line(tr("Hyundai · electricitate"),val(p.electric,"kWh"));line(tr("Ariston · gaz"),val(a.gas,"kWh"));line(tr("Ariston · electricitate"),val(a.electric,"kWh"));line(tr("Acoperire citiri"),val(d.coverage,"%"));
      note(tr("Costul estimat se calculează cu tariful introdus de tine. Nu schimbă setările echipamentelor."));
      const form=document.createElement("div");form.className="tariff-form";
      const fields=[["electric",tr("Electricitate (lei/kWh)")],["gas",tr("Gaz (lei/kWh)")],["factor",tr("Conversie GPL (kWh/litru)")]],inputs={};
      const rates=this.tariffs||{},kind=document.createElement("select"),fuelLabel=document.createElement("label");
      fuelLabel.textContent=tr("Combustibil");kind.add(new Option(tr("Gaz natural"),"natural_gas"));kind.add(new Option(tr("GPL"),"lpg"));kind.value=rates.kind||"natural_gas";fuelLabel.append(kind);form.append(fuelLabel);
      const labels={};
      const rootId=this.boilerId("ch_flow_temp"),inv=this.sourceInventory;
      const matching=(inv?.sources||[]).filter(s=>s.source_type==="gas"&&inv.bindings.some(b=>b.owner_id===s.id&&b.group==="sources"&&b.role==="supply_temperature"&&b.entity_id===rootId));
      const shared=matching.length===1?matching[0].fuel:null;
      if(shared){kind.value=shared.kind;rates.gas=String(shared.tariff);rates.factor=String(shared.billing_kwh_per_unit);kind.disabled=true;}
      for(const [k,l] of fields){const label=document.createElement("label"),input=document.createElement("input");label.textContent=l;labels[k]=label;input.type="number";input.min="0";input.step=".001";input.placeholder=tr("Tarif");input.value=rates[k]??"";input.oninput=()=>{this.tariffs??={};this.tariffs[k]=input.value;calculate();};label.append(input);form.append(label);inputs[k]=input;}
      const total=document.createElement("p");total.className="cost-total";
      const updateLabels=()=>{const lpg=kind.value==="lpg";labels.gas.firstChild.textContent=shared?tr("Tarif combustibil din catalog (")+shared.currency+"/"+shared.billing_unit+")":lpg?tr("GPL (lei/litru)"):tr("Gaz natural (lei/kWh)");labels.factor.hidden=!lpg;inputs.gas.disabled=!!shared;inputs.factor.disabled=!!shared;};
      kind.onchange=()=>{this.tariffs??={};this.tariffs.kind=kind.value;this.tariffs.gas="";this.tariffs.factor="";inputs.gas.value="";inputs.factor.value="";updateLabels();calculate();};
      function calculate(){const re=inputs.electric.value===""?NaN:Number(inputs.electric.value),rate=inputs.gas.value===""?NaN:Number(inputs.gas.value),factor=shared?shared.billing_kwh_per_unit:kind.value==="lpg"?(inputs.factor.value===""?NaN:Number(inputs.factor.value)):1,rg=Number.isFinite(factor)&&factor>0?rate/factor:NaN;const parts=[];if(kind.value==="lpg"&&Number.isFinite(rg))parts.push(tr("Echivalent GPL: ")+rg.toFixed(3)+" "+(shared?.currency||"lei")+"/kWh");if(Number.isFinite(re)&&re>=0&&Number.isFinite(p.electric))parts.push("Hyundai: "+val(p.electric*re,"lei"));if(Number.isFinite(rg)&&rg>=0&&Number.isFinite(a.gas))parts.push(tr("Combustibil Ariston: ")+val(a.gas*rg,shared?.currency||"lei"));if(Number.isFinite(re)&&re>=0&&Number.isFinite(a.electric))parts.push(tr("Electricitate Ariston: ")+val(a.electric*re,"lei"));total.textContent=parts.join(" · ")||tr("Introdu tarifele pentru estimare.");}
      form.append(total);root.append(form);updateLabels();calculate();
      if(shared)note(tr("Tariful combustibilului este preluat din catalogul comun; editează-l acolo."));else note(tr("Tariful din acest formular este o estimare temporară. Configurează centrala și combustibilul în catalogul comun pentru salvare."));
      jump(tr("Configurare echipamente și tarife"),"source-catalog");
    }else if(page==="meter"){note(tr("Selectează contorul care reprezintă energia consumată de pompa de căldură. Configurarea senzorilor interiori rămâne disponibilă în Parametri."));jump(tr("Senzori interiori"),"settings");}
    else if(page==="journal"){note(tr("Evenimente observate de algoritmul local. Nu reprezintă jurnalul complet Home Assistant."));const events=d.events||[];if(!events.length)note(tr("Niciun eveniment nou înregistrat."));for(const ev of events){const when=new Date(ev.t*1000).toLocaleString("ro-RO");line(when,ev.type==="defrost"?tr("Degivrare · ")+val(ev.duration,"min"):(tr("Comutare spre ")+(ev.to==="PDC"?"Hyundai":"Ariston")+" · "+val(ev.delay,"min")));}const transition=this._hass?.states?.["sensor.homeheat_control_ahs_transition"];if(transition)line(tr("Ultima comandă AHS"),transition.attributes?.message||transition.state);}
    else if(page==="advanced"){line(tr("Citiri în 24 h"),String(d.samples??"—"));line("Acoperire",val(d.coverage,"%"));line(tr("Ultima citire"),e?.attributes?.last_sample?new Date(e.attributes.last_sample*1000).toLocaleString("ro-RO"):"—");line(tr("Frecvență compresor"),display(number(this.state("freq")),"Hz")+" / "+display(number(this.state("freq_target")),"Hz"));jump(tr("Analiză Expert"),"learning",true);jump(tr("Diagnostic Hyundai"),"diagnostics");jump(tr("Diagnostic Ariston"),"boiler-diagnostics");}
    else if(page==="about"){line(tr("Interfață"),"v0.7.36");line(tr("Integrare"),"Termic Hub");note(tr("Control hibrid Hyundai și Ariston. ThermelYVO recomandă; numai comenzile explicite din Surse de căldură comandă echipamentele."));const link=document.createElement("a");link.href="https://github.com/mirel2505/hyundai-pdc-controller/releases";link.target="_blank";link.rel="noopener noreferrer";link.textContent=tr("Versiuni și modificări");root.append(link);}
  }
  refreshUpdate(){
    const states=Object.values(this._hass.states),names=["Termic Hub","AHS Control","HomeHeat Control"],matches=states.filter(x=>x.entity_id?.startsWith("update.")&&names.includes(x.attributes?.friendly_name));
    const known=this._hass.states["update.controller_pdc_hyundai"],candidate=matches.length===1?matches[0]:known&&names.includes(known.attributes?.friendly_name)?known:null;
    const attr=candidate?.attributes||{},installed=attr.installed_version||"v0.7.36",latest=attr.latest_version;
    this.$("#update-version").textContent=installed+(latest&&latest!==installed?" · Disponibil "+latest:"");
    this.$("#update-version").title="Interfață încărcată: v0.7.36";
  }
  refresh(){
    if(!this._hass || !this._panel?.config)return;
    this.$("#primary-legacy").hidden=!this._panel.config.prefix;
    this.$("#primary-legacy .console").hidden=!!(this.sourceInventory?.catalog_initialized&&!this.sourceInventory.sources.some(s=>s.hub_source?.prefix===this._panel.config.prefix));
    if(this._hass.user?.is_admin&&this._panel.config.entry_id&&!this.inventoryRequested)this.loadInventory(false);
    this.renderInventoryCards();
    if(this.page==="home"&&this.sourceInventory&&!this.sourceCommandBusy&&Date.now()-(this.inventoryLastRefresh||0)>30000){this.inventoryLastRefresh=Date.now();this.loadInventory(false);}
    this.refreshUpdate();
    if(!this._panel.config.prefix)return;
    this.refreshHomeHeat();
    this.refreshSources();
    this.refreshUpdate();
    if(["costs","meter","journal","advanced","about"].includes(this.page))this.renderExtra();
    if(this.page==="learning")this.renderLearning();
    if(this.page!=="home")this.refreshCatalog();
    const n=k=>number(this.state(k)), txt=(id,v)=>{this.$("#"+id).textContent=v;};
    const weather=this.state("weather"), [low,high]=this.limits();
    const target=validTarget(weather==="on"?n("calculated"):weather==="off"?n("manual"):null,low,high);
    const valid=this.state("mode")==="Heat" && target!==null;
    const phase=this.state("defrost")==="on"?"defrost":this.state("ahs")==="on"?"ahs":"normal";
    const consoleFace=this.$(".console");consoleFace.dataset.phase=phase;
    consoleFace.dataset.secondary=String(phase!=="normal");
    txt("dial-label",weather==="off"?"Țintă manuală":"Tur cerut");
    txt("dial-value",display(valid?target:null,"°C"));
    txt("dial-mode",this.state("mode")!=="Heat"?"Tur încălzire indisponibil":weather==="on"?"Compensare meteo":weather==="off"?"Reglare manuală":"Mod indisponibil");
    this.refreshDialPower();
    txt("goal",display(valid?target:null,"°C"));
    for(const key of ["flow","back","outside"]){
      const metric=this.reportedMetric(this.entity(key),"°C"),node=this.$("#"+key);
      node.textContent=metric.text;node.title=metric.title;node.dataset.reportStatus=metric.status;
    }
    const freq=this.reportedMetric(this.entity("freq"),"Hz"),freqTarget=this.reportedMetric(this.entity("freq_target"),"Hz");
    txt("freq",freq.text+" / "+freqTarget.text);this.$("#freq").title=freq.title+" / "+freqTarget.title;
    const delta=this.reportedTemperatureDelta(this.entity("flow"),this.entity("back"));
    txt("delta",display(delta,"°C"));this.$("#delta").title=delta===null?(this.uiLanguage==="en"?"Missing, old or unaligned HA temperatures":"Temperaturi HA lipsă, vechi sau nealiniate"):"";
    txt("source",this.pumpTitle());
    const activity=activityIcon(this.state("defrost"),this.state("compressor"),this.state("ahs"));
    for(const [name,id] of [["compressor","#compressor-icon"],["flame","#pdc-flame"],["defrost","#defrost-icon"],["unknown","#pdc-unknown"]])this.$(id).hidden=activity!==name;
    const indicator=this.$("#details");indicator.dataset.activity=activity;indicator.setAttribute("aria-label",({defrost:"Degivrare activă",compressor:"Compresor activ",flame:"Cerere AHS activă",unknown:"Stare indisponibilă",idle:"Repaus"})[activity]);indicator.title=indicator.getAttribute("aria-label");
    this.renderDial("pdc",valid?target:null);
    for(const key of Object.keys(labels)){
      const btn=this.$("#edit-"+key),s=this.state(key);
      const reason=this.lockReason(key);
      btn.disabled=!!this.busy||this.transitionBusy()||!!this.weatherPending?.pdc||!!this.dialPending?.pdc||!!reason;
      txt("help-"+key,reason || (key==="manual"?"Ținta apei în modul manual.":key==="weather"?guide.weather:""));
      btn.textContent=key==="manual"?display(n(key),"°C"):key==="curve"?(n(key)??"—"):(translate[s]??"—");
    }
  }
  edit(key){
    if(this.busy||this.transitionBusy()||this.weatherPending?.pdc||this.dialPending?.pdc||!this.allowed(key))return;
    this.key=key;this.original=this.state(key);
    const setting=serviceSettings.get(key);
    const numeric=key==="manual" || !!setting, el=document.createElement(numeric?"input":"select");
    this.$("#editor h2").textContent=setting?.title??labels[key];el.setAttribute("aria-label",setting?.title??labels[key]);
    if(numeric){
      const [min,max,step,unit]=this.bounds(key);el.type="number";el.min=min;el.max=max;el.step=step;el.required=true;el.value=Number(this.original);
      this.$("#hint").textContent="Valoare curentă: "+display(number(this.original),unit)+". "+(setting?"Meniu "+setting.menu+" · ":"")+"Interval "+min+"…"+max+" "+unit+" · pas "+step+".";
    }else{
      for(const value of this.options(key))el.add(new Option(translate[value]??value,value));
      el.value=key==="curve"?String(Number(this.original)):this.original;
      this.$("#hint").textContent="";
    }
    this.$("#explain").textContent=guide[key] || "";
    this.$("#curve9-config")?.remove();
    const format=value=>numeric?display(number(value),this.bounds(key)[3]):(translate[value]??value);
    const preview=()=>{
      const changed=numeric || key==="curve"?number(el.value)!==number(this.original):el.value!==this.original;
      const valid=numeric?this.validNumber(key,el.value):this.options(key).includes(el.value);
      this.$("#apply").disabled=!changed || !valid;
      this.$("#preview").textContent=!valid?"Alege o valoare din interval, respectând pasul permis.":changed?format(this.original)+" → "+format(el.value):"";
    };
    el.oninput=preview;el.onchange=preview;preview();
    this.$("#editor label").replaceChildren(el);
    if(key==="curve")this.renderCurve9Editor();
    this.$("#editor").showModal();
  }
  // A service-register write may turn zone 1 off on actual Midea firmware.
  // Never infer that an initially OFF zone should be started.
  async curveHeatingSnapshot(){
    const id="switch."+this._panel.config.prefix+"_water_flow_temperature_control_zone_1";
    const read=async id=>(await bounded(()=>this._hass.callApi("GET","states/"+id),10000,"Citire HA expirată.")).state;
    const state=await read(id);
    if(!["on","off"].includes(state))throw Error("Starea încălzirii zonei 1 este indisponibilă.");
    const keys=["mode","weather","defrost","t4hmin","ambient_temperature_trigger_for_ahs","t4hmax"];
    const settings=Object.fromEntries(await Promise.all(keys.map(async k=>[k,await read(this.id(k))])));
    if(settings.mode!=="Heat"||settings.weather!=="on"||settings.defrost!=="off"||this.transitionBusy())throw Error("Regimul de încălzire sau compensarea meteo nu permite modificarea curbei.");
    return {id,state,settings,read};
  }
  async restoreCurveHeating(before,expected){
    // Verify the exact requested curve/points before considering a restart.
    // Wait for delayed state reports, not merely the immediate service response.
    const verify=async()=>{
      for(const [k,val] of Object.entries(expected)){
        if(number(await before.read(this.id(k)))!==Number(val))throw Error("Parametru neconfirmat: "+k);
      }
      for(const [k,val] of Object.entries(before.settings)){
        if(await before.read(this.id(k))!==val)throw Error("Regim schimbat în timpul configurării: "+k);
      }
      if(this.transitionBusy())throw Error("Comutare AHS în curs.");
      const state=await before.read(before.id);
      if(!["on","off"].includes(state))throw Error("Starea încălzirii este indisponibilă.");
      return state;
    };
    await new Promise(resolve=>setTimeout(resolve,15000));
    let state=await verify();
    if(before.state==="off"){
      if(state!=="off")throw Error("Încălzirea a fost activată din exterior; verifică instalația.");
      return false;
    }
    if(state==="on")return false;
    const outside=number(await before.read(this.id("outside")));
    const ceiling=number(before.settings.t4hmax),min=number(before.settings.t4hmin),ahs=number(before.settings.ambient_temperature_trigger_for_ahs);
    const fault=await before.read("sensor."+this._panel.config.prefix+"_current_fault_error_code");
    if(outside===null||ceiling===null||min===null||ahs===null||min!==ahs||outside>=ceiling||fault!=="OK")
      throw Error("Reactivarea nu este sigură: verifică temperatura exterioară, pragurile AHS și codul de eroare. Încălzirea rămâne oprită.");
    // An external OFF and the firmware side effect cannot be distinguished
    // reliably from state history alone. Obtain explicit consent after OFF.
    if(!window.confirm(this.uiText("Încălzirea era pornită, dar s-a oprit în timpul modificării curbei. Reactivezi încălzirea zonei 1?")))
      throw Error("Curba a fost salvată. Încălzirea rămâne oprită la cererea utilizatorului.");
    state=await verify();
    if(state==="off"){
      const nowOutside=number(await before.read(this.id("outside")));
      const nowFault=await before.read("sensor."+this._panel.config.prefix+"_current_fault_error_code");
      if(nowOutside===null||nowOutside>=ceiling||nowFault!=="OK")throw Error("Condițiile de reactivare s-au schimbat.");
      await this.confirmedWrite(before.id,"on","off");
    }
    await new Promise(resolve=>setTimeout(resolve,10000));
    if(await verify()!=="on")throw Error("Reactivarea încălzirii nu a rămas confirmată.");
    return true;
  }
  renderCurve9Editor(){
    const keys=["t4h1","t1seth1","t4h2","t1seth2"],labels9=["Exterior rece (°C)","Tur la rece (°C)","Exterior cald (°C)","Tur la cald (°C)"];
    const box=document.createElement("details");box.id="curve9-config";box.className="surface";
    const title=document.createElement("summary");title.textContent=this.uiText("Configurează curba 9");box.append(title);
    const instruction=document.createElement("p");instruction.textContent=this.uiText("Curba personalizată folosește două puncte native. Salvează punctele cât timp curba 1–8 este activă, apoi selectează 9 separat.");box.append(instruction);
    const inputs={},originals={},chart=document.createElementNS("http://www.w3.org/2000/svg","svg");
    chart.setAttribute("viewBox","0 0 340 226");chart.setAttribute("width","100%");chart.setAttribute("role","img");chart.setAttribute("aria-label",this.uiText("Previzualizare curbă meteo"));chart.style.touchAction="none";chart.style.cursor="crosshair";chart.style.display="block";
    const readout=document.createElement("div");readout.id="curve9-readout";readout.setAttribute("aria-live","polite");readout.className="curve9-readout";
    const outdoor=document.createElement("input");outdoor.type="range";outdoor.min="-25";outdoor.max="35";outdoor.step="1";outdoor.id="curve9-outdoor";outdoor.setAttribute("aria-label",this.uiText("Temperatură exterioară de verificat"));
    const outside=number(this.state("outside"));outdoor.value=String(Number.isFinite(outside)?Math.max(-25,Math.min(35,Math.round(outside))):0);
    const refLabel=document.createElement("label"),reference=document.createElement("input");reference.type="checkbox";reference.checked=true;reference.id="curve9-reference";refLabel.className="curve9-reference";refLabel.append(reference,document.createTextNode(this.uiText("Compară cu curba 1 · încălzire joasă Hyundai R32")));
    const refNote=document.createElement("small");refNote.textContent=this.uiText("Referință: tabel Hyundai R32, temperatură joasă. Curba 9: interpolare calculată; rotunjirea controlerului nu este confirmată.");
    const note=document.createElement("p"),save=document.createElement("button");save.type="button";save.textContent=this.uiText("Salvează punctele curbei 9");
    for(let i=0;i<keys.length;i++){
      const k=keys[i],label=document.createElement("label"),input=document.createElement("input"),[lo,hi,step]=this.bounds(k);
      label.textContent=this.uiText(labels9[i]);input.type="number";input.required=false;input.min=lo??"";input.max=hi??"";input.step=step;originals[k]=this.state(k);input.value=number(originals[k])??"";input.disabled=lo===null||hi===null;input.oninput=()=>preview();inputs[k]=input;label.append(input);box.append(label);
    }
    const values=()=>Object.fromEntries(keys.map(k=>[k,number(inputs[k].value)]));
    const valid=v=>keys.every(k=>this.validNumber(k,inputs[k].value))&&v.t4h1<v.t4h2&&v.t1seth1>=v.t1seth2;
    const active=()=>Number(this.state("curve"))===9;
    // Hyundai R32 low-temperature factory curve 1: documented integer table,
    // manual wired controller Table 1, corroborated by Sibotherm (2026-03-24).
    // Only the four native curve-9 endpoints are written. No extra software control.
    const factory=t=>t<=-16?38:t<=-10?37:t<=-4?36:t<=2?35:t<=8?34:t<=14?33:32;
    const estimate=(v,t)=>v.t1seth1+(v.t1seth2-v.t1seth1)*Math.max(0,Math.min(1,(t-v.t4h1)/(v.t4h2-v.t4h1)));
    const fmt=n=>n.toLocaleString(this.uiLanguage==="en"?"en-US":"ro-RO",{maximumFractionDigits:1,minimumFractionDigits:0});
    const x=t=>38+(t+25)*288/60;
    const draw=v=>{
      chart.replaceChildren();const make=(tag,attrs,text)=>{const e=document.createElementNS(chart.namespaceURI,tag);for(const [k,val] of Object.entries(attrs))e.setAttribute(k,String(val));if(text)e.textContent=text;chart.append(e);return e;};
      const good=valid(v),t=Number(outdoor.value),calc=good?estimate(v,t):null,base=factory(t);
      const ys=good?[v.t1seth1,v.t1seth2]:[30,40];if(reference.checked)ys.push(32,38);
      const low=Math.floor(Math.min(...ys))-1,high=Math.ceil(Math.max(...ys))+1,step=high-low<=16?1:high-low<=30?2:5;
      const ymin=Math.floor(low/step)*step,ymax=Math.ceil(high/step)*step;
      const y=n=>194-(n-ymin)*164/(ymax-ymin);
      for(let n=ymin;n<=ymax;n+=step){make("line",{x1:38,x2:326,y1:y(n),y2:y(n),stroke:"#42636d","stroke-width":.6});make("text",{x:31,y:y(n)+3,fill:"currentColor","font-size":10,"text-anchor":"end"},String(n));}
      for(let n=-25;n<=35;n+=5){make("line",{x1:x(n),x2:x(n),y1:30,y2:194,stroke:n===0?"#859ba3":"#42636d","stroke-width":n===0?1.2:.5,"stroke-dasharray":n===0?"3 3":"none"});make("text",{x:x(n),y:209,fill:"currentColor","font-size":9,"text-anchor":"middle"},String(n));}
      make("text",{x:38,y:15,fill:"currentColor","font-size":11},this.uiText("Tur cerut °C"));
      make("text",{x:326,y:223,fill:"currentColor","font-size":10,"text-anchor":"end"},this.uiText("Exterior °C"));
      if(reference.checked){let d="M "+x(-25)+" "+y(factory(-25));for(let n=-24;n<=35;n++){if(factory(n)!==factory(n-1))d+=" H "+x(n)+" V "+y(factory(n));}d+=" H "+x(35);make("path",{d,fill:"none",stroke:"#85c9db","stroke-width":2,"stroke-dasharray":"5 3"});}
      if(good){make("polyline",{points:[[-25,v.t1seth1],[v.t4h1,v.t1seth1],[v.t4h2,v.t1seth2],[35,v.t1seth2]].map(([a,b])=>x(a)+","+y(b)).join(" "),fill:"none",stroke:"#fac381","stroke-width":3});for(const [a,b] of [[v.t4h1,v.t1seth1],[v.t4h2,v.t1seth2]])make("circle",{cx:x(a),cy:y(b),r:3.5,fill:"#fac381"});}
      make("line",{x1:x(t),x2:x(t),y1:30,y2:194,stroke:"#e9eef0","stroke-width":1,"stroke-dasharray":"3 3"});
      if(good){make("line",{x1:38,x2:x(t),y1:y(calc),y2:y(calc),stroke:"#fac381","stroke-width":.8,"stroke-dasharray":"3 3"});make("circle",{cx:x(t),cy:y(calc),r:5,fill:"#fac381",stroke:"#102f39","stroke-width":1.5});}
      if(reference.checked)make("circle",{cx:x(t),cy:y(base),r:3.8,fill:"#85c9db",stroke:"#102f39","stroke-width":1});
      readout.replaceChildren();
      const line=(label,value,color)=>{const row=document.createElement("div"),name=document.createElement("span"),strong=document.createElement("strong");name.textContent=this.uiText(label);strong.textContent=value;strong.style.color=color||"inherit";row.append(name,strong);readout.append(row);};
      line("Exterior",fmt(t)+" °C");line("Curba 9 · calculat",good?fmt(calc)+" °C":"—","#fac381");
      if(reference.checked){line("Curba 1 · tabel",fmt(base)+" °C","#85c9db");if(good)line("Diferență", (calc>base?"+":"")+fmt(calc-base)+" °C");}
      refNote.hidden=!reference.checked;
    };
    outdoor.oninput=()=>draw(values());reference.onchange=()=>draw(values());
    const selectAt=e=>{const r=chart.getBoundingClientRect();if(!r.width)return;const local=(e.clientX-r.left)*340/r.width;outdoor.value=String(Math.max(-25,Math.min(35,Math.round((local-38)*60/288-25))));draw(values());};
    chart.addEventListener("pointerdown",e=>{if(e.button!==0)return;e.preventDefault();chart.setPointerCapture?.(e.pointerId);selectAt(e);});
    chart.addEventListener("pointermove",e=>{if(chart.hasPointerCapture?.(e.pointerId))selectAt(e);});
    chart.addEventListener("pointerup",e=>{if(chart.hasPointerCapture?.(e.pointerId))chart.releasePointerCapture(e.pointerId);});
    const preview=()=>{const v=values();draw(v);save.disabled=this.busy||this.transitionBusy()||this.state("defrost")!=="off"||active()||!valid(v)||!keys.some(k=>Number(originals[k])!==v[k]);note.textContent=active()?this.uiText("Selectează întâi o curbă 1–8. Modificarea punctelor active nu este atomică."):valid(v)?this.uiText("Grafic orientativ între punctele configurate; turul real este calculat de pompă."):this.uiText("Verifică limitele și ordinea punctelor: exterior rece < exterior cald, tur rece ≥ tur cald.");};
    save.onclick=async()=>{
      const v=values();if(save.disabled||!valid(v)||active()||this.busy||this.transitionBusy()||this.state("defrost")!=="off")return;
      if(!window.confirm(this.uiText("Salvezi cele patru puncte ale curbei 9? Curba activă rămâne neschimbată.")))return;
      this.busy=true;save.disabled=true;const done=[];
      try{
        const before=await this.curveHeatingSnapshot();
        const initialCurve=number(await before.read(this.id("curve")));
        if(initialCurve===null||initialCurve===9)throw Error("Curba activă s-a schimbat.");
        // Preflight every register and active curve before the first write.
        for(const k of [...keys,"curve"]){const fresh=await this._hass.callApi("GET","states/"+this.id(k));if(!usable(fresh?.state)|| (k==="curve"?Number(fresh.state)===9:fresh.state!==originals[k]))throw Error("Stare schimbată: "+k);}
        // Maintain valid outdoor order when moving either endpoint.
        const order=v.t4h1>=Number(originals.t4h2)?["t4h2","t4h1"]:["t4h1","t4h2"];
        const supplyOrder=v.t1seth1<Number(originals.t1seth2)?["t1seth2","t1seth1"]:["t1seth1","t1seth2"];
        for(const k of [...order,...supplyOrder]){
          if(Number(originals[k])===v[k])continue;
          const curve=await this._hass.callApi("GET","states/"+this.id("curve"));
          if(!usable(curve?.state)||Number(curve.state)===9||this.state("defrost")!=="off"||this.transitionBusy())throw Error("Curba sau regimul pompei s-a schimbat.");
          await this.confirmedWrite(this.id(k),v[k],originals[k]);done.push(k);
        }
        note.textContent=this.uiText("Se verifică stabilizarea și starea încălzirii…");
        await this.restoreCurveHeating(before,{...v,curve:initialCurve});
        note.textContent=this.uiText("Punctele au fost confirmate. Poți selecta acum curba 9.");
        for(const k of keys)originals[k]=String(v[k]);
      }catch(e){this.showActionError(e,["Salvare curbă 9","Save curve 9"]);note.textContent=this.uiText("Salvare neconfirmată sau parțială. Redeschide configuratorul înainte de activare.")+" "+done.join(", ")+" · "+e.message;}
      finally{this.busy=false;save.disabled=true;this.refresh();}
    };
    box.append(refLabel,readout,chart,outdoor,refNote,note,save);this.$("#editor label").after(box);preview();
  }
  async apply(){
    const key=this.key,el=this.$("#editor label").firstChild,value=el.value;
    if(this.busy||this.transitionBusy()||this.weatherPending?.pdc||this.dialPending?.pdc||!el.reportValidity())return;
    this.$("#editor").close();const report=s=>this.$("#status").textContent=s;
    if(!this.allowed(key)||this.original!==this.state(key)){report("Starea pompei s-a schimbat. Redeschide comanda.");this.showActionError("configuration_changed",["Comandă Hyundai","Hyundai command"]);return;}
    if((key==="manual" || serviceSettings.has(key)) ? !this.validNumber(key,value) : !this.options(key).includes(value)){report("Valoare în afara opțiunilor disponibile.");this.showActionError("invalid_number",["Comandă Hyundai","Hyundai command"]);return;}
    const id=this.id(key);let domain=fields[key][0],action,data={entity_id:id};
    if(domain==="number"){action="set_value";data.value=Number(value);}
    if(domain==="select"){action="select_option";data.option=value;}
    if(domain==="switch")action=value==="on"?"turn_on":"turn_off";
    if(key==="weather")return this.writeWeather("pdc",id,value,this.original);
    this.busy=true;report("Se trimite comanda…");
    try{this.refresh();const before=key==="curve"?await this.curveHeatingSnapshot():null;await this.confirmedWrite(id,domain==="number"?Number(value):value,this.original);if(before){report(this.uiText("Se verifică stabilizarea și starea încălzirii…"));await this.restoreCurveHeating(before,{curve:Number(value)});}report("Comandă confirmată în Home Assistant.");}
    catch(error){this.showActionError(error,["Comandă Hyundai","Hyundai command"]);report("Comanda a eșuat. "+(error.message??String(error)));}
    finally{this.busy=false;this.refresh();}
  }
}
if(!customElements.get("hyundai-pdc-panel-v0601"))customElements.define("hyundai-pdc-panel-v0601",HyundaiPanel);
