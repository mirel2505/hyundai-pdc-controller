const {test}=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
const dir=path.join(__dirname,"../custom_components/hyundai_controller");
const catalog=new Function(fs.readFileSync(path.join(dir,"catalog.js"),"utf8").replace("export const catalog","const catalog")+"\nreturn catalog;")();
const code=fs.readFileSync(path.join(dir,"panel.js"),"utf8").replace(/^import[^\n]*\n/,"");
const {planAhs,HyundaiPanel}=new Function("catalog","HTMLElement","customElements",code+"\nreturn {planAhs,HyundaiPanel};")(catalog,class {},{get:()=>true});
test("AHS uses tested thresholds and safe ordering",()=>{
  assert.deepEqual(planAhs("gas",4,-5,-5,-5),[{key:"t4hmin",value:10},{key:"ambient_temperature_trigger_for_ahs",value:10}]);
  assert.deepEqual(planAhs("weather",4,-5,10,10),[{key:"ambient_temperature_trigger_for_ahs",value:-5},{key:"t4hmin",value:-5}]);
  assert.deepEqual(planAhs("pdc",4,-5,10,10),[{key:"ambient_temperature_trigger_for_ahs",value:-15},{key:"t4hmin",value:-15}]);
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
