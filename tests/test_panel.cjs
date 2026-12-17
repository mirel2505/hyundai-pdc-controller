const {test}=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
const dir=path.join(__dirname,"../custom_components/hyundai_controller");
const catalog=new Function(fs.readFileSync(path.join(dir,"catalog.js"),"utf8").replace("export const catalog","const catalog")+"\nreturn catalog;")();
const code=fs.readFileSync(path.join(dir,"panel.js"),"utf8").replace(/^import[^\n]*\n/,"");
const {planAhs,HyundaiPanel,snapDial,activityIcon,validTarget,learningOverview,actionErrorInfo,thermelyvoHass}=new Function("catalog","HTMLElement","customElements",code+"\nreturn {planAhs,HyundaiPanel,snapDial,activityIcon,validTarget,learningOverview,actionErrorInfo,thermelyvoHass};")(catalog,class {},{get:()=>true});
test("AHS uses tested thresholds and safe ordering",()=>{
  assert.deepEqual(planAhs("gas",4,-5,-5,-5),[{key:"ambient_temperature_trigger_for_ahs",value:10},{key:"t4hmin",value:10}]);
  assert.deepEqual(planAhs("weather",4,-5,10,10),[{key:"t4hmin",value:-5},{key:"ambient_temperature_trigger_for_ahs",value:-5}]);
  assert.deepEqual(planAhs("pdc",4,-5,10,10),[{key:"t4hmin",value:-15},{key:"ambient_temperature_trigger_for_ahs",value:-15}]);
  assert.deepEqual(planAhs("weather",4,-5,-5,-5),[]);
});
test("unavailable and unsupported conditions fail closed",()=>{
  for(const args of [["gas",10,-5,-5,-5],["pdc",-15,-5,-5,-5],["weather",null,-5,-5,-5],["weather",4,11,-5,-5],["other",4,-5,-5,-5]])assert.throws(()=>planAhs(...args));
});
test("boiler discovery distinguishes curve from offset and refuses ambiguous matches",()=>{
  const panel=Object.create(HyundaiPanel.prototype);
  panel._hass={states:{"sensor.synthetic_ariston_ch_flow_temp":{state:"41"},"number.synthetic_ariston_heating_flow_offset_1":{state:"0"},"binary_sensor.technical_synthetic_ariston_ch_heat_request_1":{state:"on"}}};
  assert.equal(panel.boilerRoot(),"synthetic_ariston");
  assert.equal(panel.boilerId("ch_heat_request_1","binary_sensor"),"binary_sensor.technical_synthetic_ariston_ch_heat_request_1");
  assert.equal(panel.boilerCurveId(),null);
  panel._hass.states["number.synthetic_ariston_heating_curve_1"]={state:"0.5"};
  assert.equal(panel.boilerCurveId(),"number.synthetic_ariston_heating_curve_1");
  panel._hass.states["sensor.other_ariston_ch_flow_temp"]={state:"35"};
  assert.equal(panel.boilerRoot(),null);
});
test("confirmedWrite requires valid limits and waits for state confirmation",async()=>{
  const panel=Object.create(HyundaiPanel.prototype);
  let state={state:"-5",attributes:{min:-15,max:10,step:1}}, calls=[];
  panel._hass={callApi:async()=>state,callService:async(d,a,data)=>{calls.push([d,a,data]);state={...state,state:String(data.value)};}};
  await assert.rejects(panel.confirmedWrite("number.synthetic_ahs",11));
  assert.equal(calls.length,0);
  await panel.confirmedWrite("number.synthetic_ahs",10);
  assert.equal(calls.length,1);
  await panel.confirmedWrite("number.synthetic_ahs",10);
  assert.equal(calls.length,1);
});

test("Ariston dial only edits manual target and curve is distinct from offset",()=>{
  const panel=Object.create(HyundaiPanel.prototype);
  const states={"sensor.synthetic_ariston_ch_flow_temp":{state:"41"},"switch.synthetic_ariston_automatic_thermoregulation":{state:"off",attributes:{}},"number.synthetic_ariston_heating_flow_temperature_1":{state:"45",attributes:{min:23,max:45,step:1}},"number.synthetic_ariston_heating_flow_offset_1":{state:"0",attributes:{min:-7,max:7,step:1}}};
  panel._hass={states};
  assert.ok(panel.boilerControl("target"));
  assert.equal(panel.boilerControl("offset"),null);
  assert.equal(panel.boilerValueAllowed(panel.boilerControl("target"),46),false);
  assert.equal(panel.boilerValueAllowed(panel.boilerControl("target"),39.5),false);
  assert.equal(panel.boilerValueAllowed(panel.boilerControl("target"),40),true);
  states["switch.synthetic_ariston_automatic_thermoregulation"].state="on";
  assert.equal(panel.boilerControl("target"),null);
  assert.ok(panel.boilerControl("offset"));
  assert.equal(panel.boilerControl("curve"),null);
});
test("AHS delegates one explicit request to HA backend",async()=>{
 const panel=Object.create(HyundaiPanel.prototype);
 const nodes={"#ahs-threshold":{value:"-5"},"#status":{}};
 const calls=[];panel.$=id=>nodes[id];panel.refresh=()=>{};panel.ahsReason=()=>"";panel.transitionBusy=()=>false;
 panel._hass={callService:async(...args)=>calls.push(args)};
 await panel.applyAhs("gas");assert.deepEqual(calls,[["hyundai_controller","select_heat_source",{mode:"gas",threshold:-5}]]);
});
test("dial clamps and aligns to actual device range",()=>{
 assert.equal(snapDial(90,25,55,1),55);assert.equal(snapDial(2,23,45,1),23);assert.equal(snapDial(34.6,25,55,1),35);assert.equal(snapDial(28.7,23,45,.5),28.5);
});
test("weather pending clears after errors without global UI lock",async()=>{
 const panel=Object.create(HyundaiPanel.prototype);panel.$=()=>({});panel.refresh=()=>{};panel.confirmedWrite=async()=>{assert.equal(panel.busy,undefined);throw Error("synthetic");};
 await panel.writeWeather("pdc","switch.synthetic_weather","on","off");assert.equal(panel.weatherPending.pdc,undefined);assert.equal(panel.busy,undefined);
});

test("dial sends exactly one write without dialog and clears pending",async()=>{
 const panel=Object.create(HyundaiPanel.prototype),calls=[],status={};
 panel.dialConfig=()=>({id:"number.synthetic_ariston_heating_flow_temperature_1",lo:23,hi:45,step:1,state:"40",editable:true});
 panel.transitionBusy=()=>false;panel.refresh=()=>{};panel.$=()=>status;
 panel.boilerId=()=>"switch.synthetic_ariston_automatic_thermoregulation";
 panel._hass={callApi:async()=>({state:"off"})};
 panel.confirmedWrite=async(...args)=>{calls.push(args);assert.equal(panel.dialPending.boiler.value,41);};
 await panel.commitDial("boiler",41,"40");
 assert.deepEqual(calls,[["number.synthetic_ariston_heating_flow_temperature_1",41,"40"]]);
 assert.equal(panel.dialPending.boiler,undefined);
 await panel.commitDial("boiler",46,"40");assert.equal(calls.length,1);
 panel._hass.callApi=async()=>({state:"on"});await panel.commitDial("boiler",41,"40");assert.equal(calls.length,1);
});

test("exclusive activity priority: defrost, compressor, AHS, idle, unknown",()=>{
 assert.equal(activityIcon("on","on","on"),"defrost");assert.equal(activityIcon("off","on","on"),"compressor");
 assert.equal(activityIcon("off","off","on"),"flame");assert.equal(activityIcon("off","off","off"),"idle");assert.equal(activityIcon("unavailable","on","off"),"unknown");
});
test("reject invalid and out of range temperatures",()=>{
 assert.equal(validTarget(255,25,55),null);assert.equal(validTarget(255),null);assert.equal(validTarget(56,25,55),null);assert.equal(validTarget(35,25,55),35);assert.equal(validTarget(null),null);
});
test("operation selection writes only native mode after explicit confirmation",async()=>{
 const panel=Object.create(HyundaiPanel.prototype),calls=[];
 panel.$=()=>({});panel.refresh=()=>{};panel.transitionBusy=()=>false;
 panel.state=k=>k==="mode"?"Heat":"off";panel.options=()=>["Heat","Cool","Auto"];panel.id=()=>"select.synthetic_operational_mode";
 panel.confirmedWrite=async(...args)=>calls.push(args);
 await panel.applyOperation("Cool","Heat");assert.deepEqual(calls,[["select.synthetic_operational_mode","Cool","Heat"]]);
 await panel.applyOperation("Auto","Cool");assert.equal(calls.length,1);
});

test("user thermal recommendation prioritizes evidence and refuses stale or incomplete results",()=>{
  const base={reported_at:1000,configured:2,valid:2,settings_ready:true,rooms:[{temp:21,target:22},{temp:21.1,target:22}],status:"raise_flow",checks:{coverage_24h:true,relative_balance_24h:true,distinct_reports:true,settled:true,pdc_comparable:true,target_following:true}};
  const run=(model,extra={},now=1001)=>learningOverview({thermal_model:model,...extra},now);
  assert.match(run(base).title,/1°C mai mare/);
  assert.doesNotMatch(run({...base,checks:{...base.checks,coverage_24h:false}}).title,/1°C/);
  assert.match(run(base,{},1400).title,/Raport/);
  assert.match(run(base,{learning_errors:{thermal:"failed"}}).title,/nu pot fi validate/);
  assert.match(run({...base,status:"balance"}).title,/echilibrarea/);
  assert.match(run({...base,rooms:[{temp:null,target:22},{temp:21,target:22}]}).title,/senzorii/);
  assert.match(run({...base,status:"settings_pending"}).title,/confirmă setările/);
  assert.match(run({...base,status:"collecting"}).title,/strângem date/);
  assert.equal(run({...base,status:"comfort",rooms:[{temp:22.3,target:22},{temp:21.7,target:22}]}).cold.length,0);
});


test("every Midea catalog item has an English title and group, without changing native identifiers",()=>{
  const panel=Object.create(HyundaiPanel.prototype);panel.uiLanguage="en";
  assert.equal(catalog.length,208);assert.equal(new Set(catalog.map(x=>x.domain+"."+x.key)).size,catalog.length);
  for(const item of catalog){assert.ok(item.title_en&&item.group_en);assert.equal(panel.catalogTitle(item),item.title_en);assert.equal(panel.catalogGroup(item),item.group_en);}
  assert.equal(panel.catalogTitle(catalog.find(x=>x.key==="water_outlet_temperature")),"Heat pump water outlet temperature (supply)");
  panel.uiLanguage="ro";assert.equal(panel.catalogTitle(catalog[0]),catalog[0].title);
});


test("legacy learning labels use selected language and leave unknown native text intact",()=>{
  const panel=Object.create(HyundaiPanel.prototype);
  panel.uiLanguage="en";
  for(const [ro,en] of [["Analiza surselor de căldură","Heating source analysis"],["Învățarea este în pauză; istoricul este păstrat.","Learning is paused; history is retained."],["Date lipsă sau respinse per indicator","Missing or rejected data by metric"],["Așteptăm date.","Waiting for data."]]){
    assert.equal(panel.uiText(ro),en);
    panel.uiLanguage="ro";assert.equal(panel.uiText(ro),ro);panel.uiLanguage="en";
  }
  assert.equal(panel.uiText("sensor.native_device"),"sensor.native_device");
});


test("inventory reload during an in-flight request is queued and returns the newest revision",async()=>{
  const panel=Object.create(HyundaiPanel.prototype),pending=[],notes={textContent:""};
  panel._panel={config:{entry_id:"synthetic-entry"}};
  panel._hass={user:{is_admin:true},callWS:request=>new Promise(resolve=>pending.push({request,resolve}))};
  panel.$=selector=>selector==="#dial-power"?null:notes;panel.page="source-catalog";
  const rendered=[];panel.renderInventoryCards=()=>rendered.push(panel.sourceInventory.revision);
  panel.renderInventoryList=()=>{};
  const initial=panel.loadInventory(false);
  await panel.loadInventory(true);
  assert.equal(pending.length,1);
  pending[0].resolve({revision:"old"});
  await Promise.resolve();
  assert.equal(pending.length,2);
  pending[1].resolve({revision:"new"});
  await initial;
  assert.deepEqual(rendered,["old","new"]);
  assert.equal(panel.sourceInventory.revision,"new");
  assert.equal(panel.inventoryLoading,false);
});


test("formatted legacy observations preserve numeric evidence in English and Romanian",()=>{
  const panel=Object.create(HyundaiPanel.prototype);panel.uiLanguage="en";
  assert.equal(panel.legacyInsightText("42 ore și 7 degivrări complete în istoricul local."),"42 hours and 7 completed defrost cycles in local history.");
  assert.equal(panel.legacyInsightText("Durată: Istoric insuficient (2/3)."),"Duration: Insufficient history (2/3).");
  assert.equal(panel.legacyInsightText("Scăderea turului: Mediană 4.1 °C · interval observat 2.0–6.0 °C · 5 cazuri."),"Supply temperature drop: Median 4.1 °C · observed range 2.0–6.0 °C · 5 cases.");
  panel.uiLanguage="ro";assert.equal(panel.legacyInsightText("Durată: Istoric insuficient (2/3)."),"Durată: Istoric insuficient (2/3).");
});
test("a device editor saves with its original revision, not the last fetched inventory",async()=>{
  const panel=Object.create(HyundaiPanel.prototype),requests=[];
  panel.sourceInventory={revision:"new"};panel._panel={config:{entry_id:"synthetic-entry"}};
  panel._hass={callWS:async request=>{requests.push(request);throw Error("configuration_changed");}};
  const note={textContent:""};panel.$=()=>note;panel.uiLanguage="en";
  await panel.saveInstallationDevice({name:"Test"},"old");
  assert.equal(requests[0].revision,"old");assert.equal(panel.sourceInventory.revision,"new");
  assert.match(note.textContent,/configuration_changed/);
});

test("primary dial reads only mapped fresh electrical input power, in W",()=>{
  const panel=Object.create(HyundaiPanel.prototype),now=Date.now();
  panel._panel={config:{prefix:"unit"}};
  panel.sourceInventory={sources:[{id:"p",hub_source:{prefix:"unit"}},{id:"other",hub_source:{prefix:"other"}}],bindings:[
    {group:"sources",owner_id:"p",role:"electrical_power",entity_id:"sensor.input"},
    {group:"sources",owner_id:"p",role:"thermal_power",entity_id:"sensor.output"},
    {group:"sources",owner_id:"other",role:"electrical_power",entity_id:"sensor.other"}]};
  const input={state:"1.234",attributes:{unit_of_measurement:"kW"},last_reported:new Date(now).toISOString()};
  panel._hass={states:{"sensor.input":input,"sensor.output":{state:"6000",attributes:{unit_of_measurement:"W"}}}};
  assert.equal(panel.primaryElectricalPower(now),1234);
  input.state="0";assert.equal(panel.primaryElectricalPower(now),0);
  input.state="unavailable";assert.equal(panel.primaryElectricalPower(now),null);
  input.state="1000";input.attributes.unit_of_measurement="kWh";assert.equal(panel.primaryElectricalPower(now),null);
  input.attributes.unit_of_measurement="W";assert.equal(panel.primaryElectricalPower(now+180001),null);
  assert.equal(panel.primaryElectricalPower(now),1000);
  panel.sourceInventory.bindings.shift();assert.equal(panel.primaryElectricalPower(now),null);
});

test("power dial explains missing, stale and invalid mappings",()=>{
  const panel=Object.create(HyundaiPanel.prototype),now=Date.now();
  panel._panel={config:{prefix:"unit"}};
  panel.sourceInventory={sources:[{id:"p",hub_source:{prefix:"unit"}}],bindings:[]};
  panel._hass={states:{}};
  assert.equal(panel.primaryPowerReading(now).status,"unmapped");
  panel.sourceInventory.bindings.push({group:"sources",owner_id:"p",role:"electrical_power",entity_id:"sensor.input"});
  assert.equal(panel.primaryPowerReading(now).status,"unavailable");
  panel._hass.states["sensor.input"]={state:"0",attributes:{unit_of_measurement:"kWh"},last_reported:new Date(now).toISOString()};
  assert.equal(panel.primaryPowerReading(now).status,"invalid_unit");
  panel._hass.states["sensor.input"].attributes.unit_of_measurement="W";
  assert.equal(panel.primaryPowerReading(now+180001).status,"stale");
  assert.equal(panel.primaryPowerReading(now).watts,0);
});

test("action errors are localized and do not display common credential patterns",()=>{
  assert.match(actionErrorInfo({code:"object_in_use",message:"object_in_use"},"ro").message,/asocieri active/);
  assert.match(actionErrorInfo({code:"room_has_circuits",message:"room_has_circuits"},"en").message,/physical loops/);
  const x=actionErrorInfo({message:"Invalid token=example-private password=example-private Bearer example-private"},"en");
  assert.doesNotMatch(x.message,/example-private/);
});
test("thermal action errors notify once, preserve rejection and ignore passive reads",async()=>{
  const failure=Object.assign(Error("object_in_use"),{code:"object_in_use"}),notices=[];
  const hass={user:{is_admin:true},callWS:async()=>{throw failure;}};
  const proxy=thermelyvoHass(hass,{prefix:"hyundai_controller_thermelyvo"},"ro",(e,a)=>notices.push([e,a]));
  await assert.rejects(proxy.callWS({type:"hyundai_controller_thermelyvo/overview"}),e=>e===failure);
  await assert.rejects(proxy.callWS({type:"hyundai_controller_thermelyvo/configuration_action",action:"remove"}),e=>e===failure);
  assert.deepEqual(notices,[[failure,"remove"]]);
});

test("legacy delta rejects old, future, unaligned and incompatible HA readings",()=>{
  const panel=Object.create(HyundaiPanel.prototype),now=Date.now();
  const temp=(value,age,unit="°C")=>({state:String(value),attributes:{unit_of_measurement:unit},last_reported:new Date(now-age*1000).toISOString()});
  assert.equal(panel.reportedTemperatureDelta(temp(35,10),temp(30,20),now),5);
  assert.equal(panel.reportedTemperatureDelta(temp(35,10),temp(30,311),now),null);
  assert.equal(panel.reportedTemperatureDelta(temp(35,901),temp(30,901),now),null);
  assert.equal(panel.reportedTemperatureDelta(temp(35,-1),temp(30,10),now),null);
  assert.equal(panel.reportedTemperatureDelta(temp(35,10,"°F"),temp(30,10),now),null);
  assert.equal(panel.reportedTemperatureDelta(undefined,temp(30,10),now),null);
});


test("power outage preserves last-known value but never reports it as live; recovery is automatic",()=>{
  const panel=Object.create(HyundaiPanel.prototype),now=Date.now();
  panel._panel={config:{entry_id:"owner",prefix:"unit"}};
  panel.sourceInventory={sources:[{id:"p",hub_source:{prefix:"unit"}}],bindings:[{group:"sources",owner_id:"p",role:"electrical_power",entity_id:"sensor.input"}]};
  const input={state:"1.2",attributes:{unit_of_measurement:"kW"},last_reported:new Date(now).toISOString()};
  panel._hass={states:{"sensor.input":input}};
  assert.equal(panel.primaryPowerReading(now).watts,1200);
  input.state="unavailable";let r=panel.primaryPowerReading(now+10000);
  assert.equal(r.watts,null);assert.equal(r.last_known_watts,1200);assert.equal(r.last_known_at,now);
  input.state="0";input.last_reported=new Date(now+15000).toISOString();
  assert.equal(panel.primaryPowerReading(now+15000).watts,0);
  r=panel.primaryPowerReading(now+195001);
  assert.equal(r.status,"stale");assert.equal(r.watts,null);assert.equal(r.last_known_watts,0);
  panel.sourceInventory.bindings[0].entity_id="sensor.other";
  assert.equal(panel.primaryPowerReading(now+195001).last_known_watts,undefined);
});

test("in-flight inventory read cannot overwrite mapping returned by a save",async()=>{
  const panel=Object.create(HyundaiPanel.prototype),pending=[],notes={textContent:""};
  panel._panel={config:{entry_id:"synthetic-entry"}};
  panel._hass={user:{is_admin:true},callWS:request=>new Promise(resolve=>pending.push({request,resolve}))};
  panel.$=selector=>selector==="#dial-power"?null:notes;panel.page="source-catalog";
  panel.renderInventoryCards=()=>{};panel.renderInventoryList=()=>{};
  panel.sourceInventory={revision:"initial"};
  const request=panel.loadInventory(false);
  panel.sourceInventory={revision:"saved"};
  pending[0].resolve({revision:"outdated"});await Promise.resolve();
  assert.equal(panel.sourceInventory.revision,"saved");assert.equal(pending.length,2);
  pending[1].resolve({revision:"fresh"});await request;
  assert.equal(panel.sourceInventory.revision,"fresh");
});

test("legacy live metrics mark old and unverified readings without replacing fresh values",()=>{
  const panel=Object.create(HyundaiPanel.prototype),now=Date.now();
  const state={state:"35",attributes:{unit_of_measurement:"°C"},last_reported:new Date(now-901000).toISOString()};
  assert.equal(panel.reportedMetric(state,"°C",now).status,"stale");
  assert.match(panel.reportedMetric(state,"°C",now).text,/\*$/);
  state.last_reported="";
  assert.equal(panel.reportedMetric(state,"°C",now).status,"unverified");
  state.last_reported=new Date(now).toISOString();
  assert.equal(panel.reportedMetric(state,"°C",now).status,"reported");
  assert.doesNotMatch(panel.reportedMetric(state,"°C",now).text,/\*$/);
  state.state="unavailable";
  assert.equal(panel.reportedMetric(state,"°C",now).status,"unavailable");
  state.state="35";
  assert.equal(panel.reportedMetric(state,"Hz",now).status,"unavailable");
});
