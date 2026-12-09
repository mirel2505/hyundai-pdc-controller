  renderSourceSelection(section,t) {
    section.append(this.node("p",this.t("Alege echipamentele din catalogul Surse de căldură. Senzorii și parametrii se configurează o singură dată, în acel tab.","Choose equipment from the Heat sources catalog. Sensors and parameters are configured once in that tab.")));
    this.setupButton(section,this.t("Deschide configuratorul surselor","Open source catalog"),()=>this.dispatchEvent(new CustomEvent("termic-hub-open-source-catalog",{bubbles:true,composed:true})),true);
    if(!t.sources.length)section.append(this.node("p",this.t("Nu există surse în catalog. Adaugă mai întâi echipamentele.","No sources in the catalog. Add equipment first."),"muted"));
    if(!t.zones.length){const f=this.setupForm(section,this.t("Adaugă sistem de încălzire","Add heating system"),()=>this.setupAction("add_zone",{name:name.value}));const name=this.setupField(f.form,this.t("Nume sistem","System name"),"text",this.t("Sistem principal","Main system"));name.required=true;f.finish();}
    const opts=[["",this.t("Nicio sursă","No source")],...t.sources.map(s=>[s.id,s.name])];
    for(const z of t.zones){
      const row=this.node("div",undefined,"setup-item");row.append(this.node("h3",z.name));
      const assigned=t.sources.filter(s=>s.zone_ids?.includes(z.id));
      const existingPrimary=assigned.find(s=>s.id===z.hub_primary_source_id);
      const f=this.setupForm(row,this.t("Salvează asocierea surselor","Save source assignment"),()=>{
        const selected=primary.value||null;
        const aux=checks.filter(c=>c.checked&&c.value!==selected).map(c=>c.value);
        this.setupAction("hub_assignment",{id:z.id,strategy:strategy.value,primary:selected,auxiliaries:aux});
      });
      const strategy=this.setupField(f.form,this.t("Cum funcționează sistemul?","How does the system operate?"),"select",z.source_strategy||"unknown",[["unknown",this.t("Neconfigurat / fără surse","Unconfigured / no sources")],["single",this.t("Sursă unică","Single source")],["alternate",this.t("Alternativ (principală + auxiliară)","Alternate (primary + auxiliary)")],["cascade",this.t("Cascadă de pompe de căldură","Heat pump cascade")],["parallel",this.t("Surse simultane","Simultaneous sources")],["manual",this.t("Selecție manuală","Manual selection")]]);
      const primary=this.setupField(f.form,this.t("Sursă principală","Primary source"),"select",existingPrimary?.id||"",opts);
      const group=this.node("div",undefined,"setup-item");group.append(this.node("strong",this.t("Surse auxiliare / membri ai cascadei","Auxiliary sources / cascade members")));
      const checks=t.sources.map(s=>{const label=this.node("label",s.name),c=this.node("input");c.type="checkbox";c.value=s.id;c.checked=assigned.some(a=>a.id===s.id)&&s.id!==existingPrimary?.id;label.prepend(c);group.append(label);return c;});
      const sync=()=>{group.hidden=["unknown","single"].includes(strategy.value);primary.disabled=strategy.value==="unknown";if(primary.disabled)primary.value="";for(const c of checks){c.disabled=c.value===primary.value||group.hidden;if(c.disabled)c.checked=false;}};
      strategy.onchange=primary.onchange=sync;
      // Preserve current relationships while opening an unconfigured old zone.
      if(assigned.length&&strategy.value==="unknown"){strategy.value=assigned.length===1?"single":"manual";if(assigned.length===1)primary.value=assigned[0].id;}
      sync();f.form.append(group,this.node("small",this.t("Alegerea descrie instalația pentru analiză; nu trimite comenzi și nu schimbă controlerul cascadei.","This describes the installation for analysis; it sends no commands and does not change the cascade controller."),"muted"));f.finish();
      const zf=this.setupForm(row,this.t("Confirmă modul de lucru","Confirm operating setup"),()=>this.setupAction("zone_settings",{id:z.id,operating_mode:op.value,circuit_control:cc.value}));
      const op=this.setupField(zf.form,this.t("Cum este reglată temperatura apei?","How is water temperature controlled?"),"select",z.operating_mode,[["unknown",this.t("Nu știu","Not sure")],["weather",this.t("Automat după vreme","Weather compensation")],["fixed",this.t("Temperatură fixă","Fixed temperature")],["onoff",this.t("Pornit/oprit după termostat","Thermostat on/off")]]);
      const cc=this.setupField(zf.form,this.t("Cum sunt reglate circuitele?","How are the loops controlled?"),"select",z.circuit_control,[["unknown",this.t("Nu știu","Not sure")],["manual",this.t("Manual, de la debitmetre","Manual flow meters")],["open",this.t("Permanent deschise","Always open")],["automatic",this.t("Automat, cu actuatoare","Automatic actuators")]]);
      zf.finish();section.append(row);
    }
    for(const s of t.sources){
      if(!s.zone_ids?.length)continue;
      this.setupButton(section,this.t("Dezasociază din Termoreglare: ","Unlink from thermal regulation: ")+s.name,()=>{
        if(window.confirm(this.t("Elimini asocierea din analiză? Echipamentul și senzorii rămân în catalog.","Remove this analysis association? Equipment and sensors remain in the catalog.")))this.setupAction("hub_unlink_source",{id:s.id,confirmed:true});
      },true);
    }
  }
