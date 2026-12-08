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
    const states={collecting:["Colectare / model nevalidat","Collecting / model not validated"],room_data_missing:["Date cameră insuficiente","Room data missing"],configure_forecast:["Configurează prognoza meteo","Configure weather forecast"],screened:["Prognoză analizată","Forecast screened"],cold_risk:["Risc de temperatură scăzută","Low temperature risk"],warm_risk:["Risc de temperatură ridicată","High temperature risk"],both_risks:["Abatere posibilă în ambele direcții","Possible deviation in both directions"],within_screen:["În limitele analizei","Within screening limits"]};
    for(const r of Object.values(data.rooms||{})){box.append(this.node("p",r.room+" · "+this.t(...(states[r.status]||[r.status,r.status]))));for(const h of r.horizons||[])box.append(this.node("small",new Date(h.at*1000).toLocaleString()+" · "+h.temperature_c.toFixed(2)+" °C · MAE "+h.test_mae_c.toFixed(2)+" °C · "+this.t(...states[h.status])));}
    box.append(this.node("p",this.t("Prognoza se analizează la finalul fiecărei ore sau la actualizarea Jurnalului inteligent. MAE este eroarea medie a testului, nu un interval de încredere. Prognoza presupune regim neschimbat; nu autorizează oprirea, preîncălzirea sau modificarea turului.","Forecast is analyzed at each completed hour or on journal refresh. MAE is mean test error, not a confidence interval. Forecast assumes unchanged behavior; it does not authorize stopping, preheating or changing supply temperature."),"muted"));parent.append(box);
  }
