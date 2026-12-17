const {chromium}=require("playwright"),assert=require("node:assert/strict"),fs=require("node:fs"),path=require("node:path");
(async()=>{
 const browser=await chromium.launch({headless:true});
 try {
 const page=await browser.newPage({viewport:{width:393,height:852}}),errors=[];
 page.on("pageerror",e=>errors.push(String(e)));
 const dir=path.join(__dirname,"../custom_components/hyundai_controller");
 const version=JSON.parse(fs.readFileSync(path.join(dir,"manifest.json"),"utf8")).version;
 await page.route("http://universal.test/**",async route=>{
 const p=new URL(route.request().url()).pathname;
 if(p==="/")return route.fulfill({contentType:"text/html",body:"<html><body style='margin:0'></body></html>"});
 const file=p.endsWith("/panel-"+version+".js")?"panel.js":p.endsWith("/catalog-"+version+".js")?"catalog.js":null;
 return file?route.fulfill({contentType:"application/javascript",body:fs.readFileSync(path.join(dir,file),"utf8")}):route.fulfill({status:404});
 });
 await page.goto("http://universal.test/");
 await page.evaluate(async version=>{
 await import("/hyundai_controller/panel-"+version+".js");
 const el=document.createElement("hyundai-pdc-panel-v0601");
 window.commands=[];window.saved=[];window.cascadeCommands=[];window.restoreRequests=[];
 const states={"binary_sensor.burner":{entity_id:"binary_sensor.burner",state:"off",attributes:{friendly_name:"Arzător"}},
 "number.boiler_target":{entity_id:"number.boiler_target",state:"35",attributes:{min:25,max:60,step:1,unit_of_measurement:"°C"}},
 "sensor.pv":{entity_id:"sensor.pv",state:"1500",attributes:{unit_of_measurement:"W"}},
 "sensor.test_live_supply":{entity_id:"sensor.test_live_supply",state:"31",attributes:{unit_of_measurement:"°C"},last_reported:"2026-01-01T10:00:00Z"}};
 const source={id:"gas",name:"Centrală generică",source_type:"gas",hub_source:{profile:"generic",activity_entity:"binary_sensor.burner",control_enabled:true,controls:{target:"number.boiler_target"}},zone_ids:[]};
 const inv={revision:"one",sources:[source],zones:[],rooms:[],bindings:[{group:"sources",owner_id:"gas",role:"supply_temperature",entity_id:"sensor.test_live_supply"}],midea:[],devices:[],device_types:{pv:["power","energy"]},device_units:{power:["W","kW"],energy:["kWh"]},controls:{gas:{target:{entity_id:"number.boiler_target",kind:"number",value:35,minimum:25,maximum:60,step:1,reason:null}}}};
 window.inventory=inv;
 el.panel={config:{entry_id:"owner",prefix:"",source_mode:"universal"}};
 el.hass={user:{is_admin:true},states,callWS:async req=>{
 if(req.type.endsWith("/source_inventory"))return inv;
 if(req.type.endsWith("/source_command")){if(window.rejectCommand)throw Object.assign(Error("configuration_changed"),{code:"configuration_changed"});window.commands.push(req);states["number.boiler_target"].state=String(req.value);inv.controls.gas.target.value=req.value;return {confirmed:true,value:req.value};}
 if(req.type.endsWith("/cascade_command")){window.cascadeCommands.push(req);inv.cascade_controls[req.leader_id].capabilities[req.role].value=req.value;return {confirmed:true,value:req.value};}
 if(req.type.endsWith("/configuration_restore")){window.restoreRequests.push(req);if(req.confirmed)return {inventory:inv,archive_id:"synthetic"};return {counts:{sources:1},changes:[{field:"entities",before:"sensor.old",after:"sensor.new"}],token:"test-review"};}
 if(req.type.endsWith("/source_save")&&req.payload.detect==="ariston"){window.saved.push(req);const candidate=inv.legacy_boilers[0];inv.sources.push({id:"ariston",name:candidate.name,source_type:"gas",zone_ids:[],hub_source:{profile:"generic",activity_entity:candidate.bindings.burner}});candidate.existing_sources=[{id:"ariston",strong:true}];return inv;}
 if(req.type.endsWith("/source_save")&&req.payload.hydraulic_fluid){window.saved.push(req);for(const s of inv.sources)if(req.payload.hydraulic_fluid.source_ids.includes(s.id))s.fluid_type=req.payload.hydraulic_fluid.fluid_type;return inv;}
 if(req.type.endsWith("/device_save")){window.saved.push(req);inv.devices.push({...req.payload,id:"pv",readings:{power:{value:1500,unit:"W",entity_id:"sensor.pv"}}});return inv;}
 throw Error(req.type);
 },callService:async()=>{throw Error("Unexpected direct service call");}};
 document.body.append(el);
 },version);
 const root=page.locator("hyundai-pdc-panel-v0601");
 await root.getByRole("heading",{name:"Centrală generică"}).waitFor();
 assert.equal(await root.locator("#primary-legacy").isVisible(),false);
 assert.match(await root.locator("#source-cards").textContent(),/OFF/);
 // HA reports update the existing telemetry button, with no inventory reload.
 const telemetry=root.locator('[data-live-source-entity="sensor.test_live_supply"]');
 assert.equal(await telemetry.textContent(),"31 °C");
 await page.evaluate(()=>{
   const el=document.querySelector("hyundai-pdc-panel-v0601");
   window.liveSourceNode=el.$('[data-live-source-entity="sensor.test_live_supply"]');
   el.inventoryLastRefresh=Date.now();
   const old=el.hass||el._hass;
   old.states["sensor.test_live_supply"]={...old.states["sensor.test_live_supply"],state:"32",last_reported:"2026-01-01T10:00:10Z"};
   el.hass={...old};
 });
 assert.equal(await telemetry.textContent(),"32 °C");
 assert.equal(await page.evaluate(()=>window.liveSourceNode===document.querySelector("hyundai-pdc-panel-v0601").$('[data-live-source-entity="sensor.test_live_supply"]')),true);
 assert.match(await telemetry.getAttribute("title"),/Nu dovedește o citire Modbus nouă/);
 await page.evaluate(()=>{
   const el=document.querySelector("hyundai-pdc-panel-v0601"),old=el._hass;
   old.states["sensor.test_live_supply"]={...old.states["sensor.test_live_supply"],state:"unavailable"};
   el.hass={...old};
 });
 assert.equal(await telemetry.textContent(),"Necunoscut");
 await root.locator("#source-cards").getByText("Comenzi echipament",{exact:true}).click();
 await root.locator("#source-cards").getByRole("button",{name:"35",exact:true}).click();
 const dialog=root.locator("#source-command-dialog");await dialog.waitFor();
 await dialog.locator("input").fill("36");page.once("dialog",d=>d.dismiss());await dialog.getByRole("button",{name:"Confirmă comanda"}).click();
 assert.equal(await page.evaluate(()=>window.commands.length),0);
 page.once("dialog",d=>d.accept());await dialog.getByRole("button",{name:"Confirmă comanda"}).click();
 await page.waitForFunction(()=>window.commands.length===1);
 await dialog.waitFor({state:"hidden"});
 assert.equal(await page.evaluate(()=>window.commands[0].value),36);
 await page.evaluate(()=>window.rejectCommand=true);
 await root.locator("#source-cards").getByRole("button",{name:"36",exact:true}).click();
 await dialog.waitFor();
 await dialog.locator("input").fill("37");page.once("dialog",d=>d.accept());await dialog.getByRole("button",{name:"Confirmă comanda"}).click();
 const popup=root.locator("#action-error-popup");
 await popup.waitFor();assert.match(await popup.textContent(),/Configurația s-a schimbat/);
 assert.equal(await page.evaluate(()=>window.commands.length),1);
 await popup.getByRole("button",{name:"Am înțeles"}).click();await popup.waitFor({state:"hidden"});
 assert.equal(await dialog.isVisible(),true);await dialog.getByRole("button",{name:"Anulează"}).click();
 await page.evaluate(()=>window.rejectCommand=false);
 await root.locator("#equipment-menu summary").click();await root.locator("#source-settings").click();
 await root.locator("#installation-components").evaluate(el=>el.open=true);await root.locator("#device-add").click();
 const editor=root.locator("#source-editor");
 await editor.getByLabel("Denumire componentă").fill("PV test");
 await editor.getByLabel("Tip componentă").selectOption("pv");
 await editor.getByLabel("Putere",{exact:true}).selectOption("sensor.pv");
 await editor.getByRole("button",{name:"Salvează componenta"}).click();
 await root.locator("#device-list").getByText("PV test").waitFor();
 await root.locator("#source-catalog-back").click();
 await root.getByRole("heading",{name:"PV test"}).waitFor();
 await page.evaluate(()=>{window.inventory.device_types.dhw_tank=["temperature","priority_status"];window.inventory.device_units.temperature=["°C"];window.inventory.device_units.priority_status=[];window.inventory.auxiliary_control_roles={dhw_tank:{target:"number",priority:"select"}};});
 await root.locator("#equipment-menu summary").click();await root.locator("#source-settings").click();await root.locator("#installation-components").evaluate(el=>el.open=true);await root.locator("#device-add").click();await editor.getByLabel("Tip componentă").selectOption("dhw_tank");await editor.getByLabel("Țintă controler",{exact:true}).selectOption("number.boiler_target");assert.equal(await editor.getByLabel("Minim documentat · Țintă controler",{exact:true}).isVisible(),true);assert.equal(await editor.getByLabel("Autorizează comenzi explicite",{exact:true}).isChecked(),false);await editor.getByLabel("Minim documentat · Țintă controler",{exact:true}).fill("35");await editor.getByLabel("Maxim documentat · Țintă controler",{exact:true}).fill("50");await editor.getByLabel("Unitate · Țintă controler",{exact:true}).selectOption("°C");await editor.getByRole("button",{name:"Anulează"}).click();await root.locator("#source-catalog-back").click();
 await page.evaluate(()=>{for(let i=0;i<4;i++)window.inventory.sources.push({id:"p"+i,name:"PDC "+(i+1),source_type:"heat_pump",zone_ids:[],hub_source:{profile:"midea",prefix:"p"+i,cascade_group:"A"}});window.inventory.cascades={A:{members:["p0","p1","p2","p3"],active:2,unknown:1,electrical_w:2000,thermal_w:6000,instant_ratio:3}};const el=document.querySelector("hyundai-pdc-panel-v0601");el.inventoryCardsKey=null;el.renderInventoryCards();});
 await root.getByRole("heading",{name:"PDC 4",exact:true}).waitFor();
 await root.getByRole("heading",{name:"Cascadă · A"}).waitFor();
 assert.equal(await root.locator("#primary-legacy").isVisible(),false);
 assert.equal(await root.locator("#source-cards").evaluate(el=>el.scrollWidth<=el.clientWidth+1),true);
 await page.evaluate(()=>{window.inventory.cascades.A.leader_id="p0";window.inventory.cascade_controls={p0:{reference:"Synthetic master",capabilities:{strategy:{entity_id:"select.synthetic_master",kind:"select",value:"Manual",options:["Manual","Auto"],reason:null}}}};const el=document.querySelector("hyundai-pdc-panel-v0601");el.inventoryCardsKey=null;el.renderInventoryCards();});
 await root.getByRole("button",{name:"Strategie controler · Manual"}).click();await dialog.waitFor();await dialog.getByLabel("Valoare controler cascadă").selectOption("Auto");page.once("dialog",d=>d.dismiss());await dialog.getByRole("button",{name:"Confirmă comanda"}).click();assert.equal(await page.evaluate(()=>window.cascadeCommands.length),0);
 page.once("dialog",d=>d.accept());await dialog.getByRole("button",{name:"Confirmă comanda"}).click();await page.waitForFunction(()=>window.cascadeCommands.length===1);assert.equal(await page.evaluate(()=>window.cascadeCommands[0].expected),"Manual");await dialog.getByRole("button",{name:"Anulează"}).click();
 await page.screenshot({path:"termic-hub-universal.png",fullPage:true});
 // Existing source association must preserve its identity and require a new control opt-in.
 await page.evaluate(()=>{
   const el=document.querySelector("hyundai-pdc-panel-v0601");
   const prefix="test_existing",supply="sensor."+prefix+"_water_outlet_temperature";
   el._hass.states[supply]={entity_id:supply,state:"30",attributes:{unit_of_measurement:"°C"}};
   window.inventory.sources.push({id:"old",name:"PDC existentă",source_type:"heat_pump",zone_ids:[],hub_source:{profile:"generic",control_enabled:true}});
   window.inventory.bindings.push({group:"sources",owner_id:"old",role:"supply_temperature",entity_id:supply});
   window.inventory.midea.push({prefix,name:"Modul detectat",bindings:{supply_temperature:supply},existing_sources:[{id:"old",name:"PDC existentă",roles:["supply_temperature"],strong:false,linked:false}]});
   const ret="sensor.test_ariston_ch_return_temp",burner="binary_sensor.test_ariston_is_flame_on";
   el._hass.states[ret]={entity_id:ret,state:"30",attributes:{unit_of_measurement:"°C"}};
   el._hass.states[burner]={entity_id:burner,state:"off",attributes:{}};
   window.inventory.registry_devices=[{id:"device_ariston",name:"Ariston test",integrations:["ariston"],entities:[ret,burner]}];
   window.inventory.legacy_boilers=[{name:"Ariston test",root:"test_ariston",bindings:{return_temperature:ret,burner},existing_sources:[]}];
 });
 await root.locator("#equipment-menu summary").click();await root.locator("#source-settings").click();
 await root.locator("#source-add").click();
 await editor.getByLabel("Modul 3DStar").selectOption("test_existing");
 await editor.getByText("Posibilă asociere",{exact:false}).waitFor();
 page.once("dialog",d=>d.accept());
 await editor.getByRole("button",{name:"Configurează sursa existentă"}).click();
 assert.equal(await editor.getByLabel("Denumire",{exact:true}).inputValue(),"PDC existentă");
 assert.equal(await editor.getByLabel("Modul 3DStar").inputValue(),"test_existing");
 await editor.getByText("Senzori și mapări",{exact:true}).click();
 assert.equal(await editor.getByLabel("Tur",{exact:true}).inputValue(),"sensor.test_existing_water_outlet_temperature");
 await editor.getByText("Comenzi și control · Expert",{exact:true}).click();
 assert.equal(await editor.getByRole("checkbox",{name:"Autorizează comenzi explicite prin entitățile configurate"}).isChecked(),false);
 assert.equal(await page.evaluate(()=>window.commands.length),1);
 await editor.getByRole("button",{name:"Anulează"}).click();
 await root.getByRole("button",{name:"Configurează centrala detectată"}).click();
 assert.equal(await editor.getByLabel("Tip sursă").inputValue(),"gas");
 await editor.getByText("Senzori și mapări",{exact:true}).click();
 assert.equal(await editor.getByLabel("Retur",{exact:true}).inputValue(),"sensor.test_ariston_ch_return_temp");
 assert.equal(await editor.getByLabel("Arzător",{exact:true}).inputValue(),"binary_sensor.test_ariston_is_flame_on");
 assert.equal(await editor.getByLabel("Compresor",{exact:true}).isVisible(),false);
 assert.equal(await editor.getByLabel("Agent termic",{exact:true}).isVisible(),false);
 await editor.getByLabel("Filtrează după dispozitiv HA").selectOption("device_ariston");
 assert.equal(await editor.getByLabel("Tur",{exact:true}).locator("option").count(),2); // empty and Ariston return
 assert.equal(await editor.getByLabel("Retur",{exact:true}).inputValue(),"sensor.test_ariston_ch_return_temp");
 await editor.getByText("Comenzi și control · Expert",{exact:true}).click();
 assert.equal(await editor.getByRole("checkbox",{name:"Autorizează comenzi explicite prin entitățile configurate"}).isChecked(),false);
 await editor.getByLabel("Asociază un dispozitiv HA (opțional)").selectOption("device_ariston");
 assert.equal(await editor.getByLabel("Filtrează după dispozitiv HA").inputValue(),"device_ariston");
 await editor.getByText("Tarife și randament",{exact:true}).click();
 await editor.getByLabel("Tip tarif electric").selectOption("day_night");
 await editor.getByLabel("Început tarif zi").fill("07:00");
 await editor.getByLabel("Început tarif noapte").fill("23:00");
 await editor.getByLabel("Tarif zi / kWh").fill("1.2");
 await editor.getByLabel("Tarif noapte / kWh").fill("0.6");
 assert.equal(await editor.getByLabel("Tarif electric / kWh",{exact:true}).isVisible(),false);
 assert.equal(await editor.getByLabel("Senzor preț electric").isVisible(),false);
 await editor.getByLabel("Tip tarif electric").selectOption("dynamic");
 assert.equal(await editor.getByLabel("Senzor preț electric").isVisible(),true);
 assert.equal(await editor.getByLabel("Tarif zi / kWh").isVisible(),false);
 assert.equal(await page.evaluate(()=>window.commands.length),1);
 await editor.getByRole("button",{name:"Anulează"}).click();
 await root.locator("#legacy-catalog .equipment-row").filter({hasText:"Ariston test"}).getByRole("button",{name:"Adaugă",exact:true}).click();
 await root.locator("#source-catalog-list").getByText("Ariston test",{exact:false}).waitFor();
 assert.deepEqual(await page.evaluate(()=>window.saved.find(x=>x.payload.detect)?.payload),{detect:"ariston",identity:"test_ariston"});
 await root.locator("#hydraulic-fluid summary").click();
 const fluid=root.locator("#fluid-editor");await fluid.getByLabel("Ariston test",{exact:false}).check();
 await fluid.getByLabel("Agent termic",{exact:true}).selectOption("ethylene_glycol");
 await fluid.getByLabel("Concentrație declarată (%)").fill("30");
 await fluid.getByLabel("Densitate (kg/m³)").fill("1050");await fluid.getByLabel("Căldură specifică (J/kgK)").fill("3700");
 await fluid.getByRole("button",{name:"Salvează agentul termic"}).click();await page.waitForFunction(()=>window.saved.some(x=>x.payload.hydraulic_fluid));
 await root.getByText("Backup integral și restaurare portabilă",{exact:true}).click();
 await root.getByLabel("Fișier configurație integrală").setInputFiles({name:"backup.json",mimeType:"application/json",buffer:Buffer.from("{}")});
 await root.getByLabel("Remapare JSON").fill(JSON.stringify({entities:{"sensor.old":"sensor.new"}}));
 await root.getByRole("button",{name:"Verifică importul integral"}).click();await root.getByRole("button",{name:"Arhivează și restaurează"}).waitFor();
 assert.equal(await page.evaluate(()=>window.restoreRequests.length),1);page.once("dialog",d=>d.dismiss());await root.getByRole("button",{name:"Arhivează și restaurează"}).click();assert.equal(await page.evaluate(()=>window.restoreRequests.length),1);
 page.once("dialog",d=>d.accept());await root.getByRole("button",{name:"Arhivează și restaurează"}).click();await page.waitForFunction(()=>window.restoreRequests.length===2);assert.equal(await page.evaluate(()=>window.restoreRequests[1].token),"test-review");
 await root.locator("#hub-language").selectOption("en");
 await root.getByRole("button",{name:"Heating sources",exact:true}).waitFor();
 await root.locator("#source-catalog-back").click();
 await root.getByText("Equipment commands",{exact:true}).first().waitFor();
 await root.locator("#equipment-menu summary").click();await root.locator("#source-settings").click();await root.locator("#source-add").click();
 await editor.getByLabel("Source type").waitFor();
 assert.equal(await editor.getByLabel("Source type").locator("option[value=gas]").textContent(),"Gas boiler");
 await editor.getByLabel("Source type").selectOption("gas");
 await editor.getByLabel("Name",{exact:true}).fill("Tur");
 assert.equal(await editor.getByLabel("Name",{exact:true}).inputValue(),"Tur");
 await editor.getByRole("button",{name:"Cancel",exact:true}).click();await root.locator("#source-catalog-back").click();
 await page.setViewportSize({width:320,height:850});
 await root.locator("#equipment-menu summary").click();
 assert.equal(await root.locator("#equipment-menu-actions").evaluate(el=>{const r=el.getBoundingClientRect();return r.left>=0&&r.right<=window.innerWidth&&r.top>=0&&r.bottom<=window.innerHeight;}),true);
 await root.locator("h1").click();assert.equal(await root.locator("#equipment-menu-actions").isVisible(),false);
 assert.equal(await root.locator("#source-cards").evaluate(el=>el.scrollWidth<=el.clientWidth+1),true);
 await root.locator("#hub-language").selectOption("ro");
 await root.getByRole("button",{name:"Surse de căldură",exact:true}).waitFor();
 assert.deepEqual(errors,[]);
 console.log("Universal browser: gas-only, explicit command, PV and four pumps PASS");
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
