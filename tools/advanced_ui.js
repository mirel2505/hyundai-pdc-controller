  emitterConfiguration(room) {
    const box=this.node("details",undefined,"remove-confirm");box.append(this.node("summary",this.t("Terminale termice","Heat emitters")));
    const checks={};const f=this.setupForm(box,this.t("Salvează terminalele","Save emitters"),()=>this.setupAction("advanced_emitters",{id:room.id,emitters:Object.keys(checks).filter(k=>checks[k].checked)}));
    for(const [k,ro,en] of [["floor_water","Pardoseală cu apă","Hydronic floor"],["radiator","Calorifere","Radiators"],["fan_coil","Ventiloconvectoare","Fan coils"],["wall_radiant","Pereți radianți","Radiant walls"],["ceiling_radiant","Tavan radiant","Radiant ceiling"],["floor_electric","Pardoseală electrică","Electric floor"],["other","Alt tip","Other"]]){
      const label=this.node("label",this.t(ro,en));const check=this.node("input");check.type="checkbox";check.checked=(room.hub_emitters||[]).includes(k);label.append(check);f.form.append(label);checks[k]=check;
    }
    f.form.append(this.node("small",this.t("Pentru terminalele diferite de IPAT, recomandările specifice pardoselii rămân dezactivate; monitorizarea continuă.","For non-floor emitters, floor-specific recommendations are disabled; monitoring continues."),"muted"));
    f.finish();return box;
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
