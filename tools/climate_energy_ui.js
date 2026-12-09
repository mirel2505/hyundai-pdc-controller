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
