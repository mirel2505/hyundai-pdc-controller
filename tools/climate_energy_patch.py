"""Materialize climate collection and calendar-meter UI in the pinned engine."""
from pathlib import Path


def apply(target):
    def edit(path, replacements):
        p=target/path
        s=p.read_text()
        for old,new in replacements:
            if s.count(old)!=1:
                raise RuntimeError("Unexpected climate/energy patch anchor: "+path+" "+old[:100])
            s=s.replace(old,new)
        p.write_text(s)

    from shutil import copy2
    copy2(Path(__file__).parent/"climate_features.py",target/"climate_features.py")
    edit("forecast_model.py",[
        ('from statistics import mean','from statistics import mean\nfrom .climate_features import select as select_climate'),
        ('        vs,ts=_score(model,valid),_score(model,test)',
         '''        vs,ts=_score(model,valid),_score(model,test)
        selected=select_climate(by_time,train,valid,test,t,x,model,_fit,predict)
        if selected:
            model,x=selected["model"],selected["x"]
            vs,ts=selected["validation"],selected["test"]
            item["climate_features"]={"group":selected["group"],"fields":selected["features"],
                                      "validation":vs,"test":ts}
        else:
            item["climate_features"]={"status":"not_validated_or_unavailable"}''')
    ])
    edit("intelligence_monitor.py",[
        ('from .advanced_context import read_context, forecast_points','from .advanced_context import read_context, forecast_points\nfrom .. import climate_context'),
        ('        self.forecast_cache=None\n\n    async def async_load', '        self.forecast_cache=None\n        self.hub_climate_cache=None\n\n    async def async_load'),
        ('            self.forecast_cache=None\n            if eid and', '''            self.forecast_cache=None
            self.hub_climate_cache=await climate_context.fetch(self.hass,topology)
            if self.hub_climate_cache and self.hub_climate_cache.get("status")=="modeled":
                forecast=self.hub_climate_cache["forecast"]
                if forecast["issued_at"]<hour+HOUR and forecast["points"]:
                    self.forecast_cache=forecast
            if eid and not climate_context.modeled_identity(topology) and'''),
        ('        if self.forecast_cache is not None:\n            self.pending[str(int(stamp)//SLOT*SLOT)]["weather_forecast"]=self.forecast_cache',
         '''        if self.hub_climate_cache is not None:
            self.pending[str(int(stamp)//SLOT*SLOT)]["hub_climate"]=self.hub_climate_cache
        if self.forecast_cache is not None:
            self.pending[str(int(stamp)//SLOT*SLOT)]["weather_forecast"]=self.forecast_cache''')
    ])
    edit("intelligence.py",[
        ('    context=context_hour(samples,start) if not configuration_changed else {}',
         '    context=context_hour(samples,start) if not configuration_changed else {}\n    from ..climate_context import capture_hour\n    climate=capture_hour(rows,start) if not configuration_changed else None'),
        ('"expected":12,"hub_extended":extended,','"expected":12,"hub_extended":extended,"hub_climate":climate,')
    ])
    edit("panel.py",[
        ('        reports = hass.data[DOMAIN]["report_stores"].get(entry.entry_id)\n        rooms = read_rooms', '        reports = hass.data[DOMAIN]["report_stores"].get(entry.entry_id)\n        intelligence=hass.data[DOMAIN].get("intelligence_monitors",{}).get(entry.entry_id)\n        from ..climate_context import current, weather_options\n        from homeassistant.util import dt as climate_dt\n        climate=current(hass,topology,climate_dt.utcnow().timestamp())\n        rooms = read_rooms'),
        ('"hub_energy": shared_energy_snapshot(hass, entry, topology),','"hub_energy": shared_energy_snapshot(hass, entry, topology),\n                         "hub_climate": climate,\n                         "hub_weather_options": weather_options(hass),')
    ])
    p=target/"frontend/panel.js"
    s=p.read_text()
    anchor="  renderSetup(main) {"
    assert s.count(anchor)==1
    s=s.replace(anchor,(Path(__file__).parent/"climate_energy_ui.js").read_text()+"\n"+anchor)
    p.write_text(s)
    edit("frontend/panel.js",[
        ('        main.append(this.sharedEnergyPanel(entry),this.weeklyReport(entry),','        main.append(this.externalMeterPanel(entry),this.sharedEnergyPanel(entry),this.weeklyReport(entry),'),
        ('        main.append(this.balanceHeader(entry),this.balancePanel(entry));','        main.append(this.balanceHeader(entry),this.balancePanel(entry),this.climatePanel(entry));'),
        ('      for(const r of data.reports){\n        const d=this.node("details",undefined,"journal-record");','      for(const r of data.reports){\n        const d=this.node("details",undefined,"journal-record");\n        if(this.viewMode==="expert"&&r.hub_climate)d.append(this.node("small",this.t("Context climatic · ","Climate context · ")+Object.entries(r.hub_climate.modeled||{}).map(([k,v])=>k+": "+v+" "+(r.hub_climate.units[k]||"")).join(" · "),"muted"));')
    ])
