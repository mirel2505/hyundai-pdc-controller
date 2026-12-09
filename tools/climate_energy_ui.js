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
    box.append(this.node("p",cfg?(data?.status==="modeled"?this.t("Date meteorologice modelate disponibile.","Modeled weather available."):this.t("Preluarea automată este configurată. Așteptăm date valide.","Automatic collection is configured. Waiting for valid data.")):this.t("Activează preluarea automată folosind locația Home Assistant.","Enable automatic collection using the Home Assistant location.")));
    const fields=[["temperature_2m","Temperatură exterioară","Outdoor temperature"],["relative_humidity_2m","Umiditate exterioară","Outdoor humidity"],["dew_point_2m","Punct de rouă exterior","Outdoor dew point"],["shortwave_radiation","Radiație solară","Solar radiation"],["wind_speed_10m","Vânt","Wind"],["wind_direction_10m","Direcție vânt","Wind direction"],["cloud_cover","Nebulozitate","Cloud cover"],["precipitation","Precipitații","Precipitation"],["soil_temperature_0cm","Sol 0 cm","Soil 0 cm"],["soil_temperature_6cm","Sol 6 cm","Soil 6 cm"],["soil_temperature_18cm","Sol 18 cm","Soil 18 cm"],["soil_temperature_54cm","Sol 54 cm","Soil 54 cm"],["soil_moisture_0_to_1cm","Umiditate sol 0–1 cm","Soil moisture 0–1 cm"],["soil_moisture_1_to_3cm","Umiditate sol 1–3 cm","Soil moisture 1–3 cm"],["soil_moisture_3_to_9cm","Umiditate sol 3–9 cm","Soil moisture 3–9 cm"],["soil_moisture_9_to_27cm","Umiditate sol 9–27 cm","Soil moisture 9–27 cm"],["soil_moisture_27_to_81cm","Umiditate sol 27–81 cm","Soil moisture 27–81 cm"]];
    if(data?.status==="modeled"){
      const grid=this.node("div",undefined,"grid");
      for(const [id,ro,en] of fields.slice(0,this.viewMode==="expert"?fields.length:5))grid.append(this.card(this.t(ro,en),Number.isFinite(data.modeled[id])?data.modeled[id].toFixed(1)+" "+data.units[id]:"—"));
      box.append(grid,this.node("small",this.t("Model meteo, nu senzori locali. Valabil la: ","Weather model, not local sensors. Valid at: ")+new Date(data.valid_at*1000).toLocaleString(),"muted"));
    }
    const link=this.node("a","Open-Meteo · CC BY 4.0");link.href="https://open-meteo.com/";link.target="_blank";link.rel="noopener noreferrer";box.append(link);
    const settings=this.node("details");settings.append(this.node("summary",this.t("Locație și preluare automată","Location and automatic collection")));
    const form=this.node("form",undefined,"setup-form"),mode=this.node("select");mode.setAttribute("aria-label",this.t("Locație climatică","Climate location"));
    mode.append(new Option(this.t("Locația Home Assistant","Home Assistant location"),"home"),new Option(this.t("Alte coordonate","Other coordinates"),"custom"),new Option(this.t("Dezactivat","Disabled"),"off"));mode.value=cfg?"home":"home";
    const lat=this.setupField(form,this.t("Latitudine","Latitude"),"number",cfg?.latitude??"");lat.min=-90;lat.max=90;lat.step="any";
    const lon=this.setupField(form,this.t("Longitudine","Longitude"),"number",cfg?.longitude??"");lon.min=-180;lon.max=180;lon.step="any";
    if(cfg&&Number.isFinite(cfg.latitude)&&Number.isFinite(cfg.longitude))mode.value="custom";
    form.prepend(mode);
    const update=()=>{lat.parentElement.hidden=lon.parentElement.hidden=mode.value!=="custom";lat.required=lon.required=mode.value==="custom";};mode.onchange=update;update();
    const consent=this.node("input");consent.type="checkbox";const cl=this.node("label",this.t("Accept transmiterea coordonatelor aproximative către Open-Meteo pentru date meteo (utilizare necomercială).","I consent to sharing approximate coordinates with Open-Meteo for weather data (non-commercial use)."));cl.prepend(consent);form.append(cl);
    const save=this.node("button",this.t("Salvează locația","Save location"));save.type="submit";const status=this.node("p","","muted");form.append(save,status);
    form.onsubmit=async e=>{e.preventDefault();if(mode.value!=="off"&&!consent.checked){status.textContent=this.t("Confirmă acordul pentru serviciul meteo.","Confirm consent to the weather service.");return;}save.disabled=true;try{const payload={enabled:mode.value!=="off",use_home:mode.value==="home"};if(mode.value==="custom"){payload.latitude=Number(lat.value);payload.longitude=Number(lon.value);}await this._hass.callWS({type:"hyundai_controller_thermelyvo/configuration_action",entry_id:entry.entry_id,revision:entry.revision,action:"hub_climate",payload});await this.refresh();}catch(e){status.textContent=e.message||"—";}finally{save.disabled=false;}};
    settings.append(form);box.append(settings,this.node("small",this.t("Senzorii locali rămân referința măsurată. Umiditatea exterioară nu înlocuiește senzorii interiori pentru condens. Temperatura solului modelată nu este cea de sub fundație.","Local sensors remain the measured reference. Outdoor humidity cannot replace indoor condensation sensors. Modeled soil temperature is not the temperature beneath the foundation."),"muted"));
    return box;
  }
