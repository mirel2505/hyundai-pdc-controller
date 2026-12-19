const {chromium}=require("playwright"),assert=require("node:assert/strict"),fs=require("node:fs"),path=require("node:path");
const dir=path.join(__dirname,"../custom_components/hyundai_controller");
 const version=JSON.parse(fs.readFileSync(path.join(dir,"manifest.json"),"utf8")).version;
(async()=>{
  const browser=await chromium.launch({headless:true});
  try{
    const page=await browser.newPage({viewport:{width:393,height:852}});
    const errors=[];page.on("pageerror",e=>errors.push(String(e)));
    const legacy="/irpat_efficiency_assets/1111111111111111/panel.js",embedded="/hyundai_controller/thermelyvo/2222222222222222/panel.js";
    await page.route("http://termic.test/**",async route=>{
      const url=new URL(route.request().url()),p=url.pathname;
      if(p==="/")return route.fulfill({contentType:"text/html",body:"<html><body style='margin:0'></body></html>"});
      const files={["/hyundai_controller/panel-"+version+".js"]:path.join(dir,"panel.js"),["/hyundai_controller/catalog-"+version+".js"]:path.join(dir,"catalog.js"),[legacy]:path.join(__dirname,"../.upstream-thermelyvo/custom_components/irpat_efficiency/frontend/panel.js"),[embedded]:path.join(dir,"thermelyvo_engine/frontend/panel.js")};
      if(files[p])return route.fulfill({contentType:"application/javascript",body:fs.readFileSync(files[p],"utf8")});
      return route.fulfill({status:404,body:"not found"});
    });
    await page.goto("http://termic.test/");
    await page.evaluate(async({legacy,embedded,version})=>{
      await import("/hyundai_controller/panel-"+version+".js");
      const el=document.createElement("hyundai-pdc-panel-v0601");
      window.calls=[];window.provider="legacy";window.writes=0;
      const topology={schema_version:1,floors:[{id:"f",name:"Parter"}],zones:[{id:"z",name:"Main heating",operating_mode:"weather",circuit_control:"manual"}],sources:[{id:"p",name:"Hyundai",source_type:"heat_pump",zone_ids:[]},{id:"b",name:"Ariston",source_type:"gas",zone_ids:[]}],rooms:[{id:"r",floor_id:"f",name:"Living",heating_target_c:22}],manifolds:[],circuits:[],bindings:[]};
      const entry={entry_id:"legacy-id",name:"Casa test",integration_version:"0.1.0-rc.5",topology,revision:"one",room_temperatures:{r:{heating:{temperature_c:21.5,valid_count:1,configured_count:1,status:"cold",deviation_c:-.5},readings:[]}},journal:[],history:{},profiles:[],balance_advice:{}};
      window.entry=entry;
      el.panel={config:{entry_id:"owner",prefix:"test",temperatures:{}}};
      el.hass={user:{is_admin:true},states:{},callWS:async req=>{
        window.calls.push(req.type);
        if(req.type==="hyundai_controller/thermelyvo_status"){
          if(window.provider==="legacy")return {mode:"legacy",asset:legacy,tag:"irpat-efficiency-panel"};
          if(window.provider==="embedded")return {mode:"embedded",asset:embedded,tag:"termic-hub-thermelyvo-panel"};
          return {mode:"missing"};
        }
        if(req.type.endsWith("/thermelyvo_archives"))return [];
        if(req.type.endsWith("/overview"))return [entry];
        if(req.type.endsWith("/configuration"))return {revision:"one",topology,native_floors:{},native_areas:{},entities:[],room_temperatures:entry.room_temperatures};
        if(req.type.endsWith("/measurement_start")){
          window.measurementRequest=req;
          return {token:"test-window",started_at:1,value_m3h:1.5};
        }
        if(req.type.endsWith("/valve_positions")){
          window.positionRequest=req;
          entry.valve_positions=Object.fromEntries(req.fully_open_ids.map(id=>[id,{fully_open:true,manifold_id:req.manifold_id}]));
          return entry.valve_positions;
        }
        if(req.type.endsWith("/adjustment_session")){
          window.sessionRequest=req;
          if(req.action==="start"){const ref=entry.hub_hydraulic[req.manifold_id].reference;entry.adjustment_session={token:"session-test",manifold_id:req.manifold_id,reference_id:ref.id,stage:"adjusting",advice:{rooms:{}}};}
          if(req.action==="ready")entry.adjustment_session={...entry.adjustment_session,stage:"reading"};
          if(req.action==="cancel")entry.adjustment_session=null;
          if(req.action==="continue")entry.unchanged_at={[req.manifold_id]:new Date().toISOString()};
          return {session:entry.adjustment_session||null,unchanged_at:entry.unchanged_at||{}};
        }
        if(req.type.endsWith("/journal_append")){
          window.journalRequest=req;
          const row={id:"reading-"+(entry.journal.length+1),timestamp:new Date().toISOString(),manifold_id:req.manifold_id,
            flows_lmin:req.readings,phase:req.phase,manifold_total_lmin:Object.values(req.readings).reduce((a,b)=>a+b,0),
            source_total_m3h:1.5,context:{source_flow:{entity_id:req.source_flow_entity_id,method:"sensor"}}};
          entry.journal.push(row);if(req.session_token)entry.adjustment_session=null;entry.hub_hydraulic[req.manifold_id]={reference:row,source_live_m3h:1.5,model:{status:"calibration_required",estimated_lmin:{}}};
          return row;
        }
        if(req.type.endsWith("/room_quality_override")){
          window.qualityRequest=req;
          entry.room_quality_overrides={...(entry.room_quality_overrides||{}),[req.room_id]:req.decision};
          return entry.room_quality_overrides;
        }
        if(req.type.endsWith("/configuration_action")&&window.rejectThermal)throw Object.assign(Error("object_in_use"),{code:"object_in_use"});
        if(req.type.endsWith("/configuration_action")&&req.action==="night_review_hours"){
          window.nightSettings=req.payload;
          return {revision:"night-settings",topology,native_floors:{},native_areas:{},entities:[],room_temperatures:entry.room_temperatures,night_review_hours:req.payload};
        }
        if(req.type.endsWith("/configuration_action")&&req.action==="hub_climate"){
          window.climateSelection=req.payload;
          topology.hub_climate={provider:"meteo_romania",entity_id:req.payload.entity_id};
          entry.hub_climate={status:"modeled",location_name:"Meteo România - City B",valid_at:Date.now()/1000,modeled:{temperature_2m:2},units:{temperature_2m:"°C"},hourly_supported:false};
          return {revision:"two",topology};
        }
        if(req.type.endsWith("/configuration_action")&&req.action==="comfort_bounds"){
          window.savedBounds=req.payload;
          for(const r of topology.rooms)if(req.payload.room_ids.includes(r.id)){r.comfort_lower_c=req.payload.lower_c;r.comfort_upper_c=req.payload.upper_c;}
          return {revision:"two",topology};
        }
        if(req.type.endsWith("/configuration_action")&&req.action==="hub_assignment"){
          window.assignment=req.payload;
          topology.zones[0].source_strategy=req.payload.strategy;topology.zones[0].hub_primary_source_id=req.payload.primary;
          for(const s of topology.sources)s.zone_ids=[req.payload.primary,...req.payload.auxiliaries].includes(s.id)?[req.payload.id]:[];
          return {revision:"three",topology,native_floors:{},native_areas:{},entities:[],room_temperatures:entry.room_temperatures};
        }
        throw Error("Unexpected "+req.type);
      },callService:async()=>{window.writes++;throw Error("Equipment write not allowed");}};
      document.body.append(el);
    },{legacy,embedded,version});
    const root=page.locator("hyundai-pdc-panel-v0601");
    assert.deepEqual(await root.locator("nav button").allTextContents(),["Surse de căldură","Termoreglare"]);
    await root.locator('nav[aria-label="Secțiuni"] [data-page="thermelyvo"]').click();
    await root.locator("irpat-efficiency-panel").getByRole("heading",{name:"Casa test",exact:true}).waitFor();
    assert.equal(await root.locator("iframe").count(),0);
    assert.equal(await root.locator("#home").isVisible(),false);
    assert.equal(await root.locator("irpat-efficiency-panel").getByText("21.5 °C",{exact:true}).isVisible(),true);
    const themed=async tag=>root.locator(tag).evaluate(el=>{
      const css=getComputedStyle(el),card=el.shadowRoot.querySelector(".card"),nav=el.shadowRoot.querySelector(".dashboard-nav");
      return {accent:css.getPropertyValue("--ir-accent").trim(),surface:css.getPropertyValue("--card-background-color").trim(),cardRadius:card?getComputedStyle(card).borderRadius:null,nav:nav?getComputedStyle(nav).borderBottomColor:null,overflow:el.scrollWidth>el.clientWidth+1};
    });
    const checkTheme=async tag=>{
      const s=await themed(tag);
      assert.equal(s.accent,"#fac381");assert.equal(s.surface,"#15333d");
      assert.equal(s.cardRadius,"16px");assert.equal(s.overflow,false);
    };
    await checkTheme("irpat-efficiency-panel");
    await page.screenshot({path:"termic-hub-legacy.png",fullPage:true});
    const guard=await page.evaluate(async()=>{
      const child=document.querySelector("hyundai-pdc-panel-v0601").thermelyvoChild;
      try{await child._hass.callWS({type:"call_service",domain:"switch",service:"turn_on"});return false;}catch(e){return child._hass.callService===undefined;}
    });assert.equal(guard,true);
    await root.locator('nav[aria-label="Secțiuni"] [data-page="home"]').click();
    assert.equal(await root.locator("irpat-efficiency-panel").count(),0);
    await page.evaluate(()=>window.provider="embedded");
    await root.locator('nav[aria-label="Secțiuni"] [data-page="thermelyvo"]').click();
    await root.locator("termic-hub-thermelyvo-panel").getByRole("heading",{name:"Casa test",exact:true}).waitFor();
    await checkTheme("termic-hub-thermelyvo-panel");
    await page.screenshot({path:"termic-hub-embedded.png",fullPage:true});
    const child=root.locator("termic-hub-thermelyvo-panel");
    const limitsSummary=child.locator("summary").filter({hasText:"Setează toleranța pentru toate camerele"});
    await limitsSummary.click();
    const globalLimits=limitsSummary.locator("..");
    await globalLimits.getByLabel("Abatere inferioară (−3…0 °C)").fill("-1,2");
    await globalLimits.getByLabel("Abatere superioară (0…+3 °C)").fill("0,5");
    await globalLimits.getByRole("button",{name:"Aplică limitele tuturor camerelor"}).click();
    await page.waitForFunction(()=>!!window.savedBounds);
    assert.deepEqual(await page.evaluate(()=>window.savedBounds),{room_ids:["r"],lower_c:-1.2,upper_c:.5});
    await child.getByText("Limite salvate. Țintele rămân neschimbate.",{exact:true}).waitFor();
    await page.evaluate(()=>{
      const e=window.entry;
      e.topology.manifolds=[{id:"m",name:"Distribuitor test",floor_id:"f",zone_id:"z"}];
      e.topology.circuits=[{id:"a",name:"Bucla A",position:1,manifold_id:"m",room_id:"r"},{id:"b1",name:"Bucla B",position:2,manifold_id:"m",room_id:"r"}];
      e.hub_hydraulic={m:{reference:null,model:{status:"calibration_required",estimated_lmin:{}}}};
      e.hub_weather_options=[{entity_id:"weather.city_a",name:"Meteo România - City A",available:true},{entity_id:"weather.city_b",name:"Meteo România - City B",available:true}];
      e.balance_advice={z:{name:"Main heating",status:"initial_flow_reference_required",missing_manifolds:["m"],rooms:{}}};
      e.live_diagnostics_at=Date.UTC(2026,0,1)/1000;
      e.configuration_audit={status:"tracked",last_transition:{reason:"thermal_configuration_changed",observed_at:e.live_diagnostics_at,changed_fields:["rooms.heating_target_c"]}};
      e.live_diagnostics={sources:{p:{cop_status:"insufficient_data",hydraulic_alignment:{
        maximum_age_seconds:900,maximum_skew_seconds:300,report_ages_seconds:{supply_temperature:10,return_temperature:1000,flow:null},
        role_status:{supply_temperature:"reported",return_temperature:"stale",flow:"unmapped"},
        report_basis:{supply_temperature:"ha_last_reported",return_temperature:"ha_last_updated",flow:null},
        temperature_pair:{status:"missing_or_stale",skew_seconds:null},heat_triplet:{status:"missing_or_stale",skew_seconds:null}}}}};
      e.reported_modes={p:{mode:null,status:"stale",report_age_seconds:900}};
      e.defrost={p:{recent:[],observation_quality:{status:"interrupted",active:true,cycle_start_observed:false,report_age_seconds:1000,interruptions_since_monitor_start:1}}};
      e.mode_history={p:{recent:[{observed_at:e.live_diagnostics_at,previous_mode:"heating",mode:"heating",reason:"mapping_changed"}]}};
      e.hub_energy={external_meters:{p:{entity_id:"sensor.external",source_name:"Hyundai",started_at:Date.UTC(2026,1,12)/1000,discontinuities:0,current:{daily:{kwh:2},monthly:{kwh:12}},history:{daily:[{period:"2026-02-12",kwh:2,costs:{RON:2.4}}],monthly:[{period:"2026-02-01",kwh:12,costs:{RON:14.4}}]}}}};
      const parent=document.querySelector("hyundai-pdc-panel-v0601");
      parent._hass.states["sensor.test_flow"]={state:"1.5",attributes:{unit_of_measurement:"m³/h",friendly_name:"Test flow"}};
      parent.thermelyvoChild.render();
    });
    const analysis=child.locator('button[data-page="analysis"]');
    await analysis.click();
    await child.getByText("Etapa 1 · Configurează debitele inițiale ale tuturor distribuitoarelor înainte de echilibrare.",{exact:true}).waitFor();
    await child.getByText("Tur: raportat · 10 s · Retur: expirat · 1000 s · Debit: neasociat",{exact:true}).waitFor();
    await child.getByText("Vechimea raportului HA nu confirmă o citire fizică Modbus nouă.",{exact:true}).waitFor();
    await child.getByText("Ciclu fără început observat",{exact:false}).waitFor();
    await child.getByText("Mapare schimbată",{exact:false}).waitFor();
    await child.getByRole("button",{name:"Expert",exact:true}).click();
    await child.getByText("Etapa 1 · Configurează debitele inițiale ale tuturor distribuitoarelor înainte de echilibrare.",{exact:true}).waitFor();
    await child.getByText("Câmpuri normalizate modificate: rooms.heating_target_c",{exact:true}).waitFor();
    await child.getByText("Tur: last_reported · Retur: last_updated · Debit: —",{exact:true}).waitFor();
    await child.getByRole("button",{name:"Utilizator",exact:true}).click();
    await child.getByRole("button",{name:"Configurează: Distribuitor test",exact:true}).click();
    const flow=child.locator('[data-hub-manifold="m"]');
    await flow.getByText("Configurează debitele inițiale",{exact:true}).waitFor();
    await flow.getByLabel("Entitate debit sursă").selectOption("sensor.test_flow");
    const readings=flow.locator(".flow-fields input[inputmode=decimal]");
    assert.equal(await readings.nth(0).isDisabled(),true);
    assert.equal(await flow.getByText("Reglat fizic",{exact:true}).count(),0);
    assert.equal(await flow.getByRole("button",{name:"Salvează referința inițială"}).isDisabled(),true);
    await page.clock.install();
    await flow.getByRole("button",{name:"Începe măsurarea debitmetrelor"}).click();
    await page.waitForFunction(()=>!!window.measurementRequest);
    await readings.nth(0).fill("1");await readings.nth(1).fill("0.9");
    assert.equal(await flow.getByRole("button",{name:"Salvează referința inițială"}).isDisabled(),true);
    await page.clock.fastForward(21000);
    await flow.getByRole("button",{name:"Salvează referința inițială"}).click();
    await page.waitForFunction(()=>window.journalRequest?.phase==="before");
    assert.deepEqual(await page.evaluate(()=>window.journalRequest.readings),{a:1,b1:.9});
    assert.equal(await page.evaluate(()=>window.journalRequest.measurement_token),"test-window");
    await flow.locator("summary").filter({hasText:"Debite și intervenții"}).waitFor();
    await flow.locator("summary").filter({hasText:"Debite și intervenții"}).click();
    assert.equal(await flow.getByRole("button",{name:"Salvează referința inițială"}).count(),0);
    await flow.getByText("Poziții debitmetre · deschis complet",{exact:true}).click();
    await flow.getByText("#1 · "+await page.evaluate(()=>window.entry.topology.circuits[0].name)+" · Deschis complet",{exact:true}).locator("input").check();
    await flow.getByRole("button",{name:"Salvează pozițiile",exact:true}).click();
    await page.waitForFunction(()=>window.positionRequest?.fully_open_ids?.length===1);
    assert.equal(await page.evaluate(()=>window.entry.journal.length),1);
    if(!(await flow.evaluate(el=>el.open)))await flow.locator("summary").first().click();
    page.once("dialog",d=>d.accept());
    await flow.getByRole("button",{name:"Continuă monitorizarea",exact:true}).click();
    await page.waitForFunction(()=>window.sessionRequest?.action==="continue");
    assert.equal(await page.evaluate(()=>window.entry.journal.length),1);
    const openJournal=async()=>{if(!(await flow.evaluate(el=>el.open)))await flow.locator("summary").first().click();};
    await openJournal();
    await flow.getByRole("button",{name:"Începe reglajele",exact:true}).click();
    await flow.getByText("Reglaje fizice în desfășurare",{exact:true}).waitFor();
    assert.equal(await readings.count(),0);
    assert.equal(await page.evaluate(()=>window.entry.journal.length),1);
    page.once("dialog",d=>d.accept());
    await flow.getByRole("button",{name:"Anulează — nu am modificat nimic"}).click();
    await page.waitForFunction(()=>window.sessionRequest?.action==="cancel");
    assert.equal(await page.evaluate(()=>window.entry.journal.length),1);
    await openJournal();
    await flow.getByRole("button",{name:"Începe reglajele",exact:true}).click();
    await flow.getByRole("button",{name:"Am terminat reglajele fizice"}).click();
    await flow.getByText("Citiri finale · toate circuitele",{exact:true}).waitFor();
    assert.equal(await flow.getByText("Reglat fizic",{exact:true}).count(),2);
    await flow.getByLabel("Debit sursă termică — metodă").selectOption("manual");
    await flow.getByLabel("Debit sursă termică (m³/h)").fill("1.5");
    await readings.nth(0).fill("1.1");
    await flow.getByText("Reglat fizic",{exact:true}).nth(0).locator("input").check();
    assert.equal(await flow.getByRole("button",{name:"Finalizează reglajele"}).isDisabled(),true);
    await readings.nth(1).fill("0.8");
    await flow.getByRole("button",{name:"Finalizează reglajele"}).click();
    await page.waitForFunction(()=>window.journalRequest?.session_token==="session-test");
    assert.deepEqual(await page.evaluate(()=>window.journalRequest.readings),{a:1.1,b1:.8});
    assert.deepEqual(await page.evaluate(()=>window.journalRequest.adjusted_circuit_ids),["a"]);
    assert.equal(await page.evaluate(()=>window.entry.journal.length),2);
    
// Same reviewed advice on Circuits, Home and Analysis; show room/group direction
    // on every physical loop without implying an independent numerical adjustment.
    await page.evaluate(()=>{
      const e=window.entry;
      e.topology.rooms.push({id:"r2",floor_id:"f",name:"Dormitor",heating_target_c:22},{id:"r3",floor_id:"f",name:"Hol",heating_target_c:22},{id:"r4",floor_id:"f",name:"Dressing",heating_target_c:22});
      e.topology.circuits.push({id:"c",name:"Bucla C",position:3,manifold_id:"m",room_id:"r2"},{id:"d",name:"Bucla D",position:4,manifold_id:"m",room_id:"r3"},{id:"e",name:"Bucla E",position:5,manifold_id:"m",room_id:"r4"});
      const cs=e.topology.circuits;
      e.balance_advice={z:{name:"Main heating",status:"review_conditions",window_end:1000,coverage:1,outdoor_means_c:[1,1],balance_reference:{mode:"common_temperature",reference_c:21.5,lower_c:21,upper_c:22,comfort_target_c:22,hours:48,references:4,within_count:2,status:"balancing"},rooms:{
        r:{direction:"decrease",mean_error_c:1,relative_error_c:.8,circuits:cs.slice(0,2)},
        r2:{direction:"increase",mean_error_c:-1,relative_error_c:-.8,circuits:[cs[2]]},
        r3:{direction:"increase",mean_error_c:-1,relative_error_c:-.8,circuits:[cs[3]],shared_room_ids:["r3","r4"]},
        r4:{direction:"increase",mean_error_c:-1,relative_error_c:-.8,circuits:[cs[4]],shared_room_ids:["r3","r4"]}
      }}};
      document.querySelector("hyundai-pdc-panel-v0601").thermelyvoChild.render();
    });
    const advice=child.locator(".loop-advice");
    assert.equal(await advice.count(),5);
    assert.equal(await advice.filter({hasText:"Confirmă analiza"}).count(),5);
    assert.equal(await child.getByText("Crește debitul",{exact:true}).count(),0);
    const gate=child.locator(".flow-advice-gate");
    const openGateDetails=async()=>{const d=gate.locator("details.analysis-details");if(await d.count()&&!(await d.evaluate(el=>el.open)))await gate.locator("summary").filter({hasText:"Detalii analiză"}).click();};
    await openGateDetails();
    await gate.getByText("Temperatură de echilibrare calculată: 21.50°C",{exact:true}).waitFor();
    await gate.locator("input[type=checkbox]").check();
    await gate.getByRole("button",{name:"Verifică recomandările"}).click();
    assert.equal(await advice.filter({hasText:"Redu debitul"}).count(),2);
    assert.equal(await advice.filter({hasText:"o buclă pe rând"}).count(),2);
    assert.equal(await advice.locator("details[open]").count(),0);
    assert.equal(await advice.filter({hasText:"Crește debitul"}).count(),3);
    assert.equal(await advice.filter({hasText:"Senzor comun"}).count(),2);
    assert.equal(await advice.filter({hasText:"Redu debitul"}).count(),2);
    assert.equal(await child.getByText("Calculează un reglaj de probă",{exact:false}).count(),0);
    await child.locator('button[data-page="home"]').click();
    const increaseAdvice=child.getByText(/Verifică o mică creștere a debitului/);
    assert.equal(await increaseAdvice.count(),3);
    for(let i=0;i<3;i++)await increaseAdvice.nth(i).waitFor();
    await child.locator('button[data-page="flows"]').click();
    assert.equal(await advice.filter({hasText:"Crește debitul"}).count(),3);
    // Primary-source review requires a separate explicit confirmation; previous
    // standard advice confirmation must not authorize this changed evidence.
    await page.evaluate(()=>{
      const a=window.entry.balance_advice.z;
      a.advice_basis="adaptive_relative";
      a.primary_review={status:"eligible",primary_source_name:"Hyundai",used_blocks_per_day:[3,4],recovery_excluded_slots:6};
      a.observation_gaps={missing_slots:5,longest_gap_minutes:25};
      a.directional_reassessment={status:"manual_review",effect_status:"multiple_or_unknown_circuits",window_hours:48};
      a.rooms.r.direction="observe";a.rooms.r.review_candidate={direction:"decrease",basis:"relative",prior_effect_unresolved:true};
      document.querySelector("hyundai-pdc-panel-v0601").thermelyvoChild.render();
    });
    assert.equal(await advice.filter({hasText:"Confirmă analiza"}).count(),5);
    await gate.locator("input[type=checkbox]").nth(0).check();
    assert.equal(await gate.getByRole("button",{name:"Verifică recomandările"}).isDisabled(),true);
    await gate.locator("input[type=checkbox]").nth(1).check();
    await gate.getByRole("button",{name:"Verifică recomandările"}).click();
    assert.equal(await advice.filter({hasText:"Crește debitul"}).count(),3);
    await openGateDetails();
    await gate.getByText(/gol maxim: 25 min/).waitFor();
    assert.equal(await advice.filter({hasText:"Redu debitul"}).count(),2);
    assert.equal(await advice.filter({hasText:"Reevaluare cumulativă · efect anterior neizolat"}).count(),2);
    assert.equal(await child.getByText("Calculează un reglaj de probă",{exact:false}).count(),0);
    await child.getByRole("button",{name:"Expert",exact:true}).click();
    assert.equal(await advice.filter({hasText:"Crește debitul"}).count(),3);
    await child.getByRole("button",{name:"Utilizator",exact:true}).click();
    // Restore the original single horizontal manifold row even when advice is shown.
    for(const width of [320,393,1024]){
      await page.setViewportSize({width,height:850});
      assert.equal((await themed("termic-hub-thermelyvo-panel")).overflow,false);
      const layout=await child.locator(".loops").evaluate(el=>{
        const boxes=[...el.querySelectorAll(".loop")].map(x=>x.getBoundingClientRect());
        const css=getComputedStyle(el);
        return {display:css.display,overflow:css.overflowX,sameRow:boxes.every(x=>Math.abs(x.top-boxes[0].top)<1),
          widths:boxes.map(x=>Math.round(x.width)),scrolls:el.scrollWidth>el.clientWidth};
      });
      assert.equal(layout.display,"flex");assert.equal(layout.overflow,"auto");assert.equal(layout.sameRow,true);
      assert.ok(layout.widths.every(w=>w===76),JSON.stringify(layout));
      if(width===320)assert.equal(layout.scrolls,true);
    }
    await page.setViewportSize({width:393,height:852});
    await page.evaluate(()=>{
      const e=window.entry;
      e.balance_advice.z.window_end=1300;
      document.querySelector("hyundai-pdc-panel-v0601").thermelyvoChild.render();
    });
    assert.equal(await advice.filter({hasText:"Confirmă analiza"}).count(),5);
    // Flat temperature is a warning, not a zone-wide recommendation blocker.
    await page.evaluate(()=>{
      const a=window.entry.balance_advice.z;
      a.quality_limited=true;
      a.sensor_quality={r2:{flags:["flat_with_changing_peers"],directional_status:"warning"},r3:{flags:["isolated_spike"],directional_status:"excluded"}};
      a.rooms.r2.sensor_quality_status="warning";
      a.rooms.r2.direction="observe";
      a.rooms.r2.review_candidate={direction:"increase",basis:"relative",sensor_confirmation_recommended:true};
      a.rooms.r3.direction="observe";a.rooms.r3.mean_error_c=null;a.rooms.r3.relative_error_c=null;a.rooms.r3.sensor_quality_status="excluded";
      document.querySelector("hyundai-pdc-panel-v0601").thermelyvoChild.render();
    });
    await openGateDetails();
    await gate.getByText(/nu blochează recomandările/).waitFor();
    await gate.locator("input[type=checkbox]").nth(0).check();
    await gate.locator("input[type=checkbox]").nth(1).check();
    await gate.getByRole("button",{name:"Verifică recomandările"}).click();
    assert.equal(await advice.filter({hasText:"Crește debitul"}).count(),2);
    await gate.getByRole("button",{name:"Senzorul e bun, asta e temperatura: Dormitor",exact:true}).click();
    await gate.getByText("Citire confirmată pentru această analiză: Dormitor",{exact:true}).waitFor();
    assert.equal(await advice.filter({hasText:"Citire confirmată de tine"}).count(),1);
    assert.equal(await advice.filter({hasText:"Verifică senzorul acestei camere"}).count(),1);
    assert.equal(await advice.filter({hasText:"Redu debitul"}).count(),2);
    assert.equal(await advice.filter({hasText:"Crește debitul"}).count(),2);
    await page.evaluate(()=>{
      const e=window.entry;e.valve_positions={c:{fully_open:true,manifold_id:"m"},a:{fully_open:true,manifold_id:"m"}};
      e.balance_advice.z.rooms.r2.circuits[0].direction_limit="fully_open";
      document.querySelector("hyundai-pdc-panel-v0601").thermelyvoChild.render();
    });
    await gate.locator("input[type=checkbox]").nth(0).check();
    await gate.locator("input[type=checkbox]").nth(1).check();
    await gate.getByRole("button",{name:"Verifică recomandările"}).click();
    assert.equal(await advice.filter({hasText:"Nu mai deschide"}).count(),1);
    assert.equal(await advice.filter({hasText:"Redu debitul"}).count(),2);
    await child.locator('button[data-page="home"]').click();
    await child.getByText("Date excluse numai pentru această cameră; restul casei continuă.",{exact:true}).waitFor();
    await child.locator('button[data-page="flows"]').click();
    await page.evaluate(()=>{
      const e=window.entry;
      e.balance_advice.z.status="collecting";
      document.querySelector("hyundai-pdc-panel-v0601").thermelyvoChild.render();
    });
    assert.equal(await advice.count(),5);
    assert.equal(await advice.filter({hasText:"În analiză"}).count(),5);
    await page.evaluate(()=>{
      const e=window.entry;
      e.topology.rooms=e.topology.rooms.slice(0,1);
      e.topology.circuits=e.topology.circuits.slice(0,2);
      e.balance_advice={};
      document.querySelector("hyundai-pdc-panel-v0601").thermelyvoChild.render();
    });
    await child.locator('button[data-page="energy"]').click();
    const meter=child.locator("summary").filter({hasText:/^Hyundai$/}).first().locator("..");
    await meter.locator("summary").click();
    await meter.getByLabel("Perioadă consum").selectOption("monthly");
    await meter.getByText("2026-02-01 · 12.00 kWh",{exact:true}).waitFor();
    await analysis.click();
    await child.getByRole("heading",{name:"Climă și prognoză",exact:true}).waitFor();
    assert.equal(await child.getByLabel("Entitate Meteo România").inputValue(),"");
    await child.getByLabel("Entitate Meteo România").selectOption("weather.city_b");
    await child.getByRole("button",{name:"Salvează sursa meteo"}).click();
    await page.waitForFunction(()=>window.climateSelection?.entity_id==="weather.city_b");
    await child.getByRole("heading",{name:"City B",exact:true}).waitFor();
    const nav=child.locator(".dashboard-nav button");
    for(let i=0;i<await nav.count();i++){
      await nav.nth(i).click();
      const colors=await themed("termic-hub-thermelyvo-panel");
      assert.equal(colors.accent,"#fac381");
      assert.equal(colors.overflow,false);
    }
    await nav.first().click();
    await root.locator("#thermal-settings").click();
    await root.locator("#thermal-reset-toggle").click();
    assert.equal(await root.locator("[data-thermal-reset=archive]").isVisible(),true);
    assert.equal(await root.locator("[data-thermal-reset=fresh]").isVisible(),true);
    await root.locator("#thermal-reset-cancel").click();
    assert.equal(await root.locator("#thermal-reset-options").isVisible(),false);
    assert.equal((await page.evaluate(()=>window.calls)).includes("hyundai_controller/thermelyvo_reset"),false);
    await root.locator("#thermal-configure").click();
    await child.locator(".setup-nav").waitFor();
    assert.equal(await child.locator(".setup-nav button").first().evaluate(el=>getComputedStyle(el).borderRadius),"14px");
    const nightEditor=child.locator("details.setup-item").filter({hasText:"Interval nocturn de echilibrare"});
    await nightEditor.locator("summary").click();
    assert.equal(await nightEditor.getByLabel("Început (ora locală HA)").inputValue(),"18");
    assert.equal(await nightEditor.getByLabel("Sfârșit (ora locală HA)").inputValue(),"8");
    await nightEditor.getByLabel("Început (ora locală HA)").selectOption("21");
    await nightEditor.getByLabel("Sfârșit (ora locală HA)").selectOption("7");
    await nightEditor.getByRole("button",{name:"Salvează intervalul nocturn"}).click();
    await page.waitForFunction(()=>!!window.nightSettings);
    assert.deepEqual(await page.evaluate(()=>window.nightSettings),{start:21,end:7});
    await child.getByText("✓ Modificare salvată",{exact:true}).waitFor();
    await child.locator(".setup-nav button").nth(4).click();
    assert.equal(await child.getByRole("button",{name:"Adaugă sursă",exact:true}).count(),0);
    await child.getByLabel("Cum funcționează sistemul?").selectOption("alternate");
    await child.getByLabel("Sursă principală").selectOption("p");
    await child.getByLabel("Ariston",{exact:true}).check();
    await child.getByRole("button",{name:"Salvează asocierea surselor"}).click();
    await page.waitForFunction(()=>!!window.assignment);
    assert.deepEqual(await page.evaluate(()=>window.assignment),{id:"z",strategy:"alternate",primary:"p",auxiliaries:["b"]});
    await child.getByText("✓ Modificare salvată",{exact:true}).waitFor();
    await page.evaluate(()=>window.rejectThermal=true);
    await child.getByRole("button",{name:"Salvează asocierea surselor"}).click();
    const popup=root.locator("#action-error-popup");await popup.waitFor();
    assert.match(await popup.textContent(),/asocieri active/);
    assert.match(await popup.textContent(),/object_in_use/);
    await popup.getByRole("button",{name:"Am înțeles"}).click();await popup.waitFor({state:"hidden"});
    assert.equal(await child.locator(".setup-nav").isVisible(),true);
    await page.evaluate(()=>window.rejectThermal=false);
    await page.screenshot({path:"termic-hub-configuration.png",fullPage:true});
    // Test smaller Android viewport and desktop, including repeated renders.
    for(const width of [320,1024]){
      await page.setViewportSize({width,height:850});
      assert.equal((await themed("termic-hub-thermelyvo-panel")).overflow,false);
    }
    await page.setViewportSize({width:393,height:852});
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
