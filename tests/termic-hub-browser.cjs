const {chromium}=require("playwright"),assert=require("node:assert/strict"),fs=require("node:fs"),path=require("node:path");
const dir=path.join(__dirname,"../custom_components/hyundai_controller");
(async()=>{
  const browser=await chromium.launch({headless:true});
  try{
    const page=await browser.newPage({viewport:{width:393,height:852}});
    const errors=[];page.on("pageerror",e=>errors.push(String(e)));
    const legacy="/irpat_efficiency_assets/1111111111111111/panel.js",embedded="/hyundai_controller/thermelyvo/2222222222222222/panel.js";
    await page.route("http://termic.test/**",async route=>{
      const url=new URL(route.request().url()),p=url.pathname;
      if(p==="/")return route.fulfill({contentType:"text/html",body:"<html><body style='margin:0'></body></html>"});
      const files={"/hyundai_controller/panel-0.6.0.js":path.join(dir,"panel.js"),"/hyundai_controller/catalog-0.6.0.js":path.join(dir,"catalog.js"),[legacy]:path.join(__dirname,"../.upstream-thermelyvo/custom_components/irpat_efficiency/frontend/panel.js"),[embedded]:path.join(dir,"thermelyvo_engine/frontend/panel.js")};
      if(files[p])return route.fulfill({contentType:"application/javascript",body:fs.readFileSync(files[p],"utf8")});
      return route.fulfill({status:404,body:"not found"});
    });
    await page.goto("http://termic.test/");
    await page.evaluate(async({legacy,embedded})=>{
      await import("/hyundai_controller/panel-0.6.0.js");
      const el=document.createElement("hyundai-pdc-panel-v0600");
      window.calls=[];window.provider="legacy";window.writes=0;
      const topology={schema_version:1,floors:[{id:"f",name:"Parter"}],zones:[],sources:[],rooms:[{id:"r",floor_id:"f",name:"Living",heating_target_c:22}],manifolds:[],circuits:[],bindings:[]};
      const entry={entry_id:"legacy-id",name:"Casa test",integration_version:"0.1.0-rc.5",topology,revision:"one",room_temperatures:{r:{heating:{temperature_c:21.5,valid_count:1,configured_count:1,status:"cold",deviation_c:-.5},readings:[]}},journal:[],history:{},profiles:[],balance_advice:{}};
      el.panel={config:{entry_id:"owner",prefix:"test",temperatures:{}}};
      el.hass={user:{is_admin:true},states:{},callWS:async req=>{
        window.calls.push(req.type);
        if(req.type==="hyundai_controller/thermelyvo_status"){
          if(window.provider==="legacy")return {mode:"legacy",asset:legacy,tag:"irpat-efficiency-panel"};
          if(window.provider==="embedded")return {mode:"embedded",asset:embedded,tag:"termic-hub-thermelyvo-panel"};
          return {mode:"missing"};
        }
        if(req.type.endsWith("/overview"))return [entry];
        if(req.type.endsWith("/configuration"))return {revision:"one",topology,native_floors:{},native_areas:{},entities:[],room_temperatures:entry.room_temperatures};
        throw Error("Unexpected "+req.type);
      },callService:async()=>{window.writes++;throw Error("Equipment write not allowed");}};
      document.body.append(el);
    },{legacy,embedded});
    const root=page.locator("hyundai-pdc-panel-v0600");
    assert.deepEqual(await root.locator("nav button").allTextContents(),["Surse de căldură","ThermelYVO"]);
    await root.locator('nav[aria-label="Secțiuni"] [data-page="thermelyvo"]').click();
    await root.locator("irpat-efficiency-panel").getByRole("heading",{name:"Casa test",exact:true}).waitFor();
    assert.equal(await root.locator("iframe").count(),0);
    assert.equal(await root.locator("#home").isVisible(),false);
    assert.equal(await root.locator("irpat-efficiency-panel").getByText("21.5 °C",{exact:true}).isVisible(),true);
    await page.screenshot({path:"termic-hub-legacy.png",fullPage:true});
    const guard=await page.evaluate(async()=>{
      const child=document.querySelector("hyundai-pdc-panel-v0600").thermelyvoChild;
      try{await child._hass.callWS({type:"call_service",domain:"switch",service:"turn_on"});return false;}catch(e){return child._hass.callService===undefined;}
    });assert.equal(guard,true);
    await root.locator('nav[aria-label="Secțiuni"] [data-page="home"]').click();
    assert.equal(await root.locator("irpat-efficiency-panel").count(),0);
    await page.evaluate(()=>window.provider="embedded");
    await root.locator('nav[aria-label="Secțiuni"] [data-page="thermelyvo"]').click();
    await root.locator("termic-hub-thermelyvo-panel").getByRole("heading",{name:"Casa test",exact:true}).waitFor();
    await page.screenshot({path:"termic-hub-embedded.png",fullPage:true});
    assert.ok((await page.evaluate(()=>window.calls)).includes("hyundai_controller_thermelyvo/overview"));
    await root.locator('nav[aria-label="Secțiuni"] [data-page="home"]').click();
    await page.evaluate(()=>window.provider="missing");
    await root.locator('nav[aria-label="Secțiuni"] [data-page="thermelyvo"]').click();
    await root.locator("#thermelyvo-status").getByText(/nu este disponibil/).waitFor();
    await root.locator('nav[aria-label="Secțiuni"] [data-page="home"]').click();
    assert.equal(await root.locator("#home").isVisible(),true);
    assert.equal(await page.evaluate(()=>window.writes),0);
    assert.deepEqual(errors,[]);
    console.log("Native legacy and embedded ThermelYVO mounting: PASS");
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
