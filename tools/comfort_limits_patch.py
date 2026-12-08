"""Version-pinned embedded comfort bounds. Preserve old scalar configurations."""
from pathlib import Path


def apply(root):
    root = Path(root)
    def patch(name, old, new, count=1):
        path = root / name
        text = path.read_text()
        if text.count(old) != count:
            raise RuntimeError(f"Unexpected comfort patch anchor {name}: {old[:120]}")
        path.write_text(text.replace(old, new))

    path = root / "temperature.py"
    path.write_text(path.read_text() + '''

def valid_bounds(lower, upper):
    return (type(lower) in (int, float) and type(upper) in (int, float)
            and math.isfinite(lower) and math.isfinite(upper)
            and -3 <= lower <= 0 <= upper <= 3
            and abs(lower*10-round(lower*10)) < 1e-8
            and abs(upper*10-round(upper*10)) < 1e-8)


def comfort_bounds(room):
    lower, upper = room.get("comfort_lower_c"), room.get("comfort_upper_c")
    if valid_bounds(lower, upper):
        return float(lower), float(upper)
    value = comfort_tolerance(room)
    return -value, value


def error_within(error, tolerance, margin=0):
    """Bounds constrain comfort, never change the target or safety margins."""
    lo, hi = tolerance if isinstance(tolerance, (tuple, list)) else (-tolerance, tolerance)
    return lo - 1e-9 <= error-margin and error+margin <= hi + 1e-9
''')
    patch("temperature.py", "if abs(deviation) <= tolerance_c + 1e-9:", "if error_within(deviation, tolerance_c):")
    patch("temperature_reader.py", "calibrated_temperature, comfort_tolerance", "calibrated_temperature, comfort_bounds")
    patch("temperature_reader.py", "comfort_tolerance(room)", "comfort_bounds(room)", 2)
    patch("dashboard_config.py", '    if action == "condensation_margin":', '''    if action == "comfort_bounds":
        from .temperature import valid_bounds
        ids = p.get("room_ids")
        lo, hi = p.get("lower_c"), p.get("upper_c")
        if not isinstance(ids, list) or not ids or not all(isinstance(i,str) for i in ids) or len(set(ids)) != len(ids) or not set(ids) <= {r["id"] for r in data["rooms"]}:
            raise TopologyError("invalid_reference")
        if not valid_bounds(lo, hi):
            raise TopologyError("invalid_number")
        for room in data["rooms"]:
            if room["id"] in ids:
                room["comfort_lower_c"], room["comfort_upper_c"] = round(lo, 1), round(hi, 1)
        return data
    if action == "condensation_margin":''')
    patch("dashboard_config.py", '        default = .3 if action == "comfort_tolerance" else 0', '''        if action == "comfort_tolerance":
            item.pop("comfort_lower_c", None)
            item.pop("comfort_upper_c", None)
        default = .3 if action == "comfort_tolerance" else 0''')
    patch("intelligence.py", "from .temperature import comfort_tolerance", "from .temperature import comfort_bounds, error_within")
    patch("intelligence.py", 'if finite(target) and finite(tolerance):\n        result.update(target_c=target,tolerance_c=tolerance,\n            within=sum(abs(v-target)<=tolerance+1e-9 for v in numbers))', '''if finite(target) and (finite(tolerance) or isinstance(tolerance, (tuple,list))):
        lo,hi = tolerance if isinstance(tolerance,(tuple,list)) else (-tolerance,tolerance)
        result.update(target_c=target,tolerance_c=hi if lo==-hi else None,
            comfort_lower_c=lo,comfort_upper_c=hi,
            within=sum(error_within(v-target,tolerance) for v in numbers))''')
    patch("intelligence.py", "comfort_tolerance(r)", "comfort_bounds(r)", 2)
    patch("intelligence.py", '"target_c":m.get("target_c"),"tolerance_c":m.get("tolerance_c"),', '"target_c":m.get("target_c"),"tolerance_c":m.get("tolerance_c"),"comfort_lower_c":m.get("comfort_lower_c"),"comfort_upper_c":m.get("comfort_upper_c"),')
    patch("weekly_report.py", "from .temperature import comfort_tolerance", "from .temperature import comfort_bounds, error_within")
    patch("weekly_report.py", '    if values and finite(target) and finite(tolerance):\n        result["within_observed"]=sum(abs(v-target)<=tolerance+1e-9 for v in values)/len(values)', '''    if values and finite(target) and (finite(tolerance) or isinstance(tolerance,(tuple,list))):
        lo,hi = tolerance if isinstance(tolerance,(tuple,list)) else (-tolerance,tolerance)
        result.update(tolerance_c=hi if lo==-hi else None,comfort_lower_c=lo,comfort_upper_c=hi)
        result["within_observed"]=sum(error_within(v-target,tolerance) for v in values)/len(values)''')
    patch("weekly_report.py", "comfort_tolerance(r)", "comfort_bounds(r)")
    patch("configuration_backup.py", '"comfort_tolerance_c", "condensation_margin_c", "room_physics"', '"comfort_tolerance_c", "comfort_lower_c", "comfort_upper_c", "condensation_margin_c", "room_physics"')
    patch("configuration_backup.py", '            if group=="rooms":\n                result=configure_room', '''            if group=="rooms":
                from .temperature import valid_bounds
                if "comfort_lower_c" in new or "comfort_upper_c" in new:
                    lo,hi=new.get("comfort_lower_c"),new.get("comfort_upper_c")
                    if not valid_bounds(lo,hi):
                        raise ValueError("invalid_backup_number")
                    item.update(comfort_lower_c=lo,comfort_upper_c=hi)
                else:
                    item.pop("comfort_lower_c",None)
                    item.pop("comfort_upper_c",None)
                result=configure_room''')
    # Hydraulic relative-balance thresholds are deliberately independent of the
    # absolute acceptable band. Targets remain the primary error reference.
    # Absolute hold observations use the configured asymmetric bounds.
    patch("curve_gate.py", "from .calculations import balancing_capability", "from .calculations import balancing_capability\nfrom .temperature import comfort_bounds, error_within")
    patch("curve_gate.py", 'target_c=r.get("heating_target_c"))', 'target_c=r.get("heating_target_c"), comfort_lower_c=comfort_bounds(r)[0], comfort_upper_c=comfort_bounds(r)[1])')
    patch("curve_gate.py", 'if all(all(abs(e)<=TOLERANCE+EPS for e in h["errors"]) for h in hours):', 'if all(all(error_within(e,comfort_bounds(r)) for e,r in zip(h["errors"],rooms)) for h in hours):')
    patch("balance_advice.py", 'from .curve_gate import gate, coupled_zones, floor_compatible', 'from .curve_gate import gate, coupled_zones, floor_compatible\nfrom .temperature import comfort_bounds, error_within')
    patch("balance_advice.py", 'elif all(abs(e) <= TOLERANCE + 1e-9 for e in errors):', 'elif all(error_within(e,comfort_bounds(next(r for r in rooms if r["id"]==rid))) for e in errors):')
    patch("balance_advice.py", 'abs(b["errors"][rid]) > TOLERANCE + 1e-9', 'not error_within(b["errors"][rid],comfort_bounds(next(r for r in rooms if r["id"]==rid)))')
    # Graphical input accepts both decimal separator conventions explicitly.
    patch("frontend/panel.js", "  balanceHeader(entry) {", '''  roomComfortBounds(room) {
    const lo=room.comfort_lower_c,hi=room.comfort_upper_c;
    if(Number.isFinite(lo)&&Number.isFinite(hi)&&lo>=-3&&lo<=0&&hi>=0&&hi<=3)return [lo,hi];
    const old=room.comfort_tolerance_c??.3;return [-old,old];
  }
  comfortNumber(value,min,max) {
    const raw=String(value).trim().replace(",",".");
    if(!/^[+-]?(?:\\\\d+(?:\\\\.\\\\d)?|\\\\.\\\\d)$/.test(raw))throw Error(this.t("Introdu o valoare cu maximum o zecimală.","Enter a value with at most one decimal."));
    const n=Number(raw);
    if(!Number.isFinite(n)||n<min||n>max)throw Error(this.t("Valoare în afara limitelor.","Value outside limits."));
    return n;
  }
  comfortFields(form,lo,hi) {
    const lower=this.setupField(form,this.t("Abatere inferioară (−3…0 °C)","Lower deviation (−3…0 °C)"),"text",lo);
    const upper=this.setupField(form,this.t("Abatere superioară (0…+3 °C)","Upper deviation (0…+3 °C)"),"text",hi);
    for(const input of [lower,upper]){input.inputMode="decimal";input.required=true;}
    return [lower,upper];
  }
  async quickComfort(entry,ids,lower,upper) {
    if(this.busy||this.setupBusy||this.journalSaving)return;
    this.setupBusy=true;this.balanceMessage="";
    try {
      const lo=this.comfortNumber(lower,-3,0),hi=this.comfortNumber(upper,0,3);
      const current=entry.revision||(await this._hass.callWS({type:"hyundai_controller_thermelyvo/configuration",entry_id:entry.entry_id})).revision;
      await this._hass.callWS({type:"hyundai_controller_thermelyvo/configuration_action",entry_id:entry.entry_id,revision:current,action:"comfort_bounds",payload:{room_ids:ids,lower_c:lo,upper_c:hi}});
      this.balanceMessage=this.t("Limite salvate. Țintele rămân neschimbate.","Limits saved. Targets are unchanged.");
    } catch(e){this.balanceMessage=this.t("Nu s-a salvat: ","Not saved: ")+String(e?.message||"");}
    finally{this.setupBusy=false;await this.refresh();}
  }

  balanceHeader(entry) {''')
    patch("frontend/panel.js", '    box.append(control);if(this.balanceMessage)', '''    box.append(control);
    const limits=this.node("details",undefined,"room-detail");
    limits.append(this.node("summary",this.t("Setează toleranța pentru toate camerele","Set comfort limits for all rooms")));
    if(t.rooms.length){
      const pairs=t.rooms.map(r=>this.roomComfortBounds(r)),same=pairs.every(p=>p[0]===pairs[0][0]&&p[1]===pairs[0][1]);
      const f=this.setupForm(limits,this.t("Aplică limitele tuturor camerelor","Apply limits to all rooms"),()=>this.quickComfort(entry,t.rooms.map(r=>r.id),lo.value,hi.value));
      const [lo,hi]=this.comfortFields(f.form,same?pairs[0][0]:"",same?pairs[0][1]:"");
      f.form.append(this.node("small",this.t("Ținta fiecărei camere rămâne obiectivul. Limitele sunt abateri acceptabile față de țintă (încălzire și răcire).","Each room target remains the objective. Limits are acceptable deviations from target (heating and cooling).")));
      f.finish();
    }else limits.append(this.node("p",this.t("Importă mai întâi camerele.","Import rooms first.")));
    box.append(limits);if(this.balanceMessage)''')
    patch("frontend/panel.js", '''        const cf=this.setupForm(row,this.t("Salvează toleranța","Save tolerance"),()=>this.setupAction("comfort_tolerance",{id:room.id,value:Number(tol.value)}));
        const tol=this.setupField(cf.form,this.t("Toleranță confort ± °C","Comfort tolerance ± °C"),"number",room.comfort_tolerance_c??.3);tol.min=.1;tol.max=2;tol.step=.1;tol.required=true;cf.form.append(this.node("small",this.t("Pentru afișarea confortului; pragurile algoritmului hidraulic rămân neschimbate.","For comfort display; hydraulic algorithm thresholds remain unchanged."),"muted"));cf.finish();''', '''        const cf=this.setupForm(row,this.t("Salvează toleranța","Save tolerance"),()=>{
          try{this.setupAction("comfort_bounds",{room_ids:[room.id],lower_c:this.comfortNumber(lo.value,-3,0),upper_c:this.comfortNumber(hi.value,0,3)});}
          catch(e){this.setupError=String(e.message);this.render();}
        });
        const [low,high]=this.roomComfortBounds(room),[lo,hi]=this.comfortFields(cf.form,low,high);
        cf.form.append(this.node("small",this.t("Limite de confort, nu ținte noi. Echilibrarea hidraulică și protecția la condens rămân independente.","Comfort limits, not new targets. Hydraulic balancing and condensation protection remain independent."),"muted"));cf.finish();''')
    patch("frontend/panel.js", "Toleranța individuală schimbă indicatorul de confort, nu pragurile de reglaj.", "Limitele individuale sunt abateri acceptabile în analiza confortului; ținta rămâne obiectivul.")
    patch("frontend/panel.js", "Individual tolerance changes comfort display, not adjustment thresholds.", "Individual limits are acceptable deviations in comfort analysis; the target remains the objective.")
    patch("frontend/panel.js", "toleranță de confort individuală (implicit ±0,3°C)", "limite individuale de confort (implicit −0,3/+0,3°C)")
    patch("frontend/panel.js", "individual comfort tolerance (default ±0.3°C)", "individual comfort limits (default −0.3/+0.3°C)")
