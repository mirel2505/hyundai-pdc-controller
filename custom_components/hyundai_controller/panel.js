const fields = {
  mode: ["select", "operational_mode"], weather: ["switch", "weather_compensation_zone_1"],
  manual: ["number", "set_water_temperature_t1s_zone_1"], curve: ["number", "weather_compensation_curve_zone_1"],
  calculated: ["sensor", "climate_curve_t1s_calculated_value_1"], flow: ["sensor", "water_outlet_temperature"],
  back: ["sensor", "water_inlet_temperature"], outside: ["sensor", "outdoor_ambient_temperature"],
  freq: ["sensor", "compressor_operating_frequency"], compressor: ["binary_sensor", "compressor_running"],
  defrost: ["binary_sensor", "status_bit_1_defrosting"], ahs: ["binary_sensor", "load_output_auxiliary_heat_source"],
  min: ["sensor", "temperature_lower_limit_of_t1s_heating_zone_1"], max: ["sensor", "temperature_upper_limit_of_t1s_heating_zone_1"]
};
const labels = {mode:"Mod de funcționare", manual:"Temperatură de tur", weather:"Compensare meteo", curve:"Curba meteo"};
const translate = {Heat:"Încălzire", Cool:"Răcire", Auto:"Automat", on:"Activată", off:"Oprită"};
const usable = state => state != null && !["","unknown","unavailable"].includes(state);
const number = state => usable(state) && Number.isFinite(Number(state)) ? Number(state) : null;
const display = (value, unit) => value === null ? "—" : value.toLocaleString("ro-RO",{maximumFractionDigits:1})+" "+unit;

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
    dialog{color:inherit;max-width:min(360px,85vw);width:100%;padding:20px}dialog h2{margin-top:0}dialog::backdrop{background:#0007}input,select{box-sizing:border-box;width:100%;padding:10px;background:var(--card-background-color,white);border:1px solid var(--divider-color,#888);border-radius:7px}.foot{justify-content:flex-end;margin-top:16px}#status{min-height:1.4em} @media(max-width:500px){.grid{grid-template-columns:repeat(2,1fr)}}
    </style><main><header><button id="menu" aria-label="Meniu Home Assistant">☰</button><h1>Controller PDC</h1></header>
    <h2>Instalație</h2><section class="surface"><div class="source" id="source"></div><small id="details"></small></section>
    <div class="grid"></div><h2>Comenzi · zona 1</h2><section class="surface controls"></section><p id="status" role="status"></p></main>
    <dialog><h2></h2><label></label><p class="muted" id="hint"></p><div class="foot"><button id="cancel">Renunță</button><button id="apply">Aplică</button></div></dialog>`;
    this.$ = selector => this.shadowRoot.querySelector(selector);
    for(const [key,title] of Object.entries({goal:"Tur cerut",flow:"Tur măsurat",back:"Retur",delta:"Diferență tur–retur",outside:"Exterior",freq:"Compresor"})){
      const tile=document.createElement("section");tile.className="surface tile";
      tile.innerHTML='<small></small><strong></strong>';tile.firstChild.textContent=title;tile.lastChild.id=key;this.$(".grid").append(tile);
    }
    for(const key of Object.keys(labels)){
      const row=document.createElement("div");row.className="row";row.innerHTML="<span></span><button></button>";
      row.firstChild.textContent=labels[key];row.lastChild.id="edit-"+key;row.lastChild.onclick=()=>this.edit(key);this.$(".controls").append(row);
    }
    this.$("#menu").onclick=()=>this.dispatchEvent(new CustomEvent("hass-toggle-menu",{bubbles:true,composed:true}));
    this.$("#cancel").onclick=()=>this.$("dialog").close();
    this.$("#apply").onclick=()=>this.apply();
  }
  set panel(value){this._panel=value;this.refresh();}
  set hass(value){this._hass=value;this.refresh();}
  id(key){const [domain,suffix]=fields[key];return domain+"."+this._panel.config.prefix+"_"+suffix;}
  entity(key){return this._hass.states[this.id(key)];}
  state(key){return this.entity(key)?.state;}
  limits(){return ["min","max"].map(key=>number(this.state(key)));}
  options(key){
    if(key==="weather")return ["on","off"];
    if(key==="mode")return (this.entity(key)?.attributes.options || []).filter(x=>Object.hasOwn(translate,x));
    if(key==="curve")return Array.from({length:9},(_,i)=>String(i+1));
    return [];
  }
  allowed(key){
    if(!usable(this.state(key)))return false;
    const [low,high]=this.limits();
    if(key==="manual")return this.state("mode")==="Heat" && this.state("weather")==="off" && low!==null && high!==null && low<=high;
    if(key==="curve")return this.state("mode")==="Heat" && this.state("weather")==="on";
    if(key==="weather")return this.state("mode")==="Heat" && ["on","off"].includes(this.state(key));
    return this.options(key).length>0;
  }
  refresh(){
    if(!this._hass || !this._panel?.config?.prefix)return;
    const n=k=>number(this.state(k)), txt=(id,v)=>{this.$("#"+id).textContent=v;};
    const weather=this.state("weather"), [low,high]=this.limits();
    const target=weather==="on"?n("calculated"):weather==="off"?n("manual"):null;
    const valid=this.state("mode")==="Heat" && low!==null && high!==null && target!==null && target>=low && target<=high;
    txt("goal",display(valid?target:null,"°C"));
    for(const key of ["flow","back","outside","freq"])txt(key,display(n(key),key==="freq"?"Hz":"°C"));
    txt("delta",display(n("flow")===null||n("back")===null?null:n("flow")-n("back"),"°C"));
    const signals=[["compressor","Compresor PDC"],["ahs","Cerere sursă auxiliară"],["defrost","Degivrare"]];
    const active=signals.filter(([k])=>this.state(k)==="on").map(([,s])=>s);
    const missing=signals.filter(([k])=>!["on","off"].includes(this.state(k))).map(([,s])=>s);
    txt("source",active.join(" · ") || (missing.length?"Stare incompletă":"Compresor oprit · fără cerere auxiliară"));
    txt("details",missing.length?"Semnal indisponibil: "+missing.join(", "):"Semnale raportate de controllerul Hyundai");
    for(const key of Object.keys(labels)){
      const btn=this.$("#edit-"+key),s=this.state(key);
      btn.disabled=!!this.busy||!this.allowed(key);
      btn.textContent=key==="manual"?display(n(key),"°C"):key==="curve"?(n(key)??"—"):(translate[s]??"—");
    }
  }
  edit(key){
    if(this.busy||!this.allowed(key))return;
    this.key=key;this.original=this.state(key);
    const numeric=key==="manual", el=document.createElement(numeric?"input":"select");
    this.$("dialog h2").textContent=labels[key];el.setAttribute("aria-label",labels[key]);
    if(numeric){
      const [min,max]=this.limits();el.type="number";el.min=min;el.max=max;el.step=1;el.required=true;el.value=Number(this.original);
      this.$("#hint").textContent="Interval raportat de pompă: "+min+"–"+max+" °C.";
    }else{
      for(const value of this.options(key))el.add(new Option(translate[value]??value,value));
      el.value=key==="curve"?String(Number(this.original)):this.original;
      this.$("#hint").textContent=key==="curve"?"Curba de încălzire pentru zona 1.":"";
    }
    this.$("dialog label").replaceChildren(el);this.$("dialog").showModal();
  }
  async apply(){
    const key=this.key,el=this.$("dialog label").firstChild,value=el.value;
    if(this.busy||!el.reportValidity())return;
    this.$("dialog").close();const report=s=>this.$("#status").textContent=s;
    if(!this.allowed(key)||this.original!==this.state(key)){report("Starea pompei s-a schimbat. Redeschide comanda.");return;}
    const [low,high]=this.limits();
    if(key==="manual" ? (!Number.isInteger(number(value))||Number(value)<low||Number(value)>high) : !this.options(key).includes(value)){report("Valoare în afara opțiunilor disponibile.");return;}
    const id=this.id(key);let domain=fields[key][0],action,data={entity_id:id};
    if(domain==="number"){action="set_value";data.value=Number(value);}
    if(domain==="select"){action="select_option";data.option=value;}
    if(domain==="switch")action=value==="on"?"turn_on":"turn_off";
    this.busy=true;this.refresh();report("Se trimite comanda…");
    try{await this._hass.callService(domain,action,data);report("Comandă trimisă. Valorile afișate provin din Home Assistant.");}
    catch(error){report("Comanda a eșuat. "+(error.message??String(error)));}
    finally{this.busy=false;this.refresh();}
  }
}
if(!customElements.get("hyundai-pdc-panel"))customElements.define("hyundai-pdc-panel",HyundaiPanel);
