"""Explicit Meteo Romania entity selection, via Home Assistant only.
Old Open-Meteo configurations are inactive until a new source is selected.
No direct external request or automatic locality selection.
"""
from copy import deepcopy
from math import isfinite, log
from hashlib import sha256
from json import dumps
import asyncio
PLATFORM="meteo_romania"
FIELDS={
    "temperature_2m":"°C","relative_humidity_2m":"%","dew_point_2m":"°C",
    "shortwave_radiation":"W/m²","wind_speed_10m":"m/s","wind_direction_10m":"°",
    "cloud_cover":"%","precipitation":"mm","soil_temperature_0cm":"°C",
    "soil_temperature_6cm":"°C","soil_temperature_18cm":"°C","soil_temperature_54cm":"°C",
    "soil_moisture_0_to_1cm":"m³/m³","soil_moisture_1_to_3cm":"m³/m³",
    "soil_moisture_3_to_9cm":"m³/m³","soil_moisture_9_to_27cm":"m³/m³",
    "soil_moisture_27_to_81cm":"m³/m³",
}
HOUR=3600


def finite(v):return type(v) in (int,float) and isfinite(v)



FIELDS.update({"soil_temperature":"°C","soil_moisture":"m³/m³"})

def registry_entry(hass,eid):
    from homeassistant.helpers import entity_registry as er
    entry=er.async_get(hass).async_get(eid)
    return entry if entry and entry.platform==PLATFORM and entry.domain=="weather" and not entry.disabled_by else None

def weather_options(hass):
    from homeassistant.helpers import entity_registry as er
    rows=[]
    for e in er.async_get(hass).entities.values():
        if e.platform!=PLATFORM or e.domain!="weather" or e.disabled_by:continue
        state=hass.states.get(e.entity_id)
        rows.append({"entity_id":e.entity_id,"name":str(state.name if state else e.name or e.original_name or e.entity_id),
                     "available":state is not None and state.state not in ("unknown","unavailable")})
    return sorted(rows,key=lambda x:(x["name"].casefold(),x["entity_id"]))

def configure(hass,topology,payload):
    if not isinstance(payload,dict) or not set(payload)<={"enabled","entity_id"} or type(payload.get("enabled")) is not bool:
        raise ValueError("invalid_climate_configuration")
    t=deepcopy(topology)
    if not payload["enabled"]:
        t.pop("hub_climate",None)
        return t
    eid=payload.get("entity_id")
    if not isinstance(eid,str) or not registry_entry(hass,eid):raise ValueError("invalid_meteo_romania_entity")
    t["hub_climate"]={"provider":PLATFORM,"entity_id":eid}
    return t

def modeled_identity(topology):
    cfg=topology.get("hub_climate")
    return PLATFORM+":"+sha256(dumps(cfg,sort_keys=True).encode()).hexdigest()[:16] if isinstance(cfg,dict) and cfg.get("provider")==PLATFORM and isinstance(cfg.get("entity_id"),str) else None

def forecast_identity(topology):
    return modeled_identity(topology) or topology.get("advanced_context",{}).get("forecast_entity")

def number(value):
    if isinstance(value,bool):return None
    try:value=float(value)
    except (ValueError,TypeError):return None
    return value if isfinite(value) else None

def temperature(value,unit):
    v=number(value)
    if v is None:return None
    if unit=="°F":v=(v-32)*5/9
    elif unit=="K":v-=273.15
    elif unit!="°C":return None
    return v if -100<=v<=100 else None

def reported_at(state):
    return (getattr(state,"last_reported",None) or state.last_updated).timestamp()

def parse_anm(attributes,extras):
    data={}
    def put(key,val,lo,hi):
        if val is not None and lo<=val<=hi:data[key]=val
    put("temperature_2m",temperature(attributes.get("temperature"),attributes.get("temperature_unit")),-100,100)
    put("relative_humidity_2m",number(attributes.get("humidity")),0,100)
    put("cloud_cover",number(attributes.get("cloud_cover")),0,100)
    put("wind_direction_10m",number(attributes.get("wind_bearing")),0,360)
    speed=number(attributes.get("wind_speed"))
    factor={"m/s":1,"km/h":1/3.6,"mph":0.44704,"kn":0.514444,"ft/s":0.3048}.get(attributes.get("wind_speed_unit"))
    if speed is not None and factor is not None:put("wind_speed_10m",speed*factor,0,200)
    rain=number(attributes.get("precipitation"));factor={"mm":1,"in":25.4}.get(attributes.get("precipitation_unit"))
    if rain is not None and factor is not None:put("precipitation",rain*factor,0,10000)
    t=data.get("temperature_2m");rh=data.get("relative_humidity_2m")
    if t is not None and rh is not None and rh>0:
        gamma=log(rh/100)+17.62*t/(243.12+t)
        if 17.62-gamma!=0:put("dew_point_2m",243.12*gamma/(17.62-gamma),-100,100)
    for key,(value,unit) in extras.items():
        if key=="soil_temperature":put(key,temperature(value,unit),-100,100)
        elif key=="soil_moisture" and unit=="m³/m³":put(key,number(value),0,1)
        elif key=="shortwave_radiation" and unit=="W/m²":put(key,number(value),0,2000)
    # Same-device sensors with explicit units take precedence; Meteo Romania's
    # native weather attributes are SI quantities, without declared soil depth.
    if "shortwave_radiation" not in data:put("shortwave_radiation",number(attributes.get("shortwave_radiation")),0,2000)
    if "soil_temperature" not in data:put("soil_temperature",number(attributes.get("soil_temperature")),-100,100)
    if "soil_moisture" not in data:put("soil_moisture",number(attributes.get("soil_moisture")),0,1)
    return data

def extra_readings(hass,entry,now):
    from homeassistant.helpers import entity_registry as er
    if not entry.device_id:return {}
    suffixes={"_temperatura_sol":"soil_temperature","_umiditate_sol":"soil_moisture","_radiatie_solara":"shortwave_radiation"}
    candidates={}
    for e in er.async_entries_for_device(er.async_get(hass),entry.device_id):
        if e.platform!=PLATFORM or e.domain!="sensor" or e.disabled_by:continue
        for suffix,key in suffixes.items():
            if not e.entity_id.endswith(suffix):continue
            state=hass.states.get(e.entity_id)
            if state is not None and 0<=now-reported_at(state)<=2*HOUR:
                candidates.setdefault(key,[]).append((state.state,state.attributes.get("unit_of_measurement")))
    return {key:values[0] for key,values in candidates.items() if len(values)==1}

def current(hass,topology,now):
    identity=modeled_identity(topology)
    if not identity:return None
    entity=topology["hub_climate"]["entity_id"]
    entry=registry_entry(hass,entity)
    state=hass.states.get(entity) if entry else None
    result={"provider":"Meteo România","identity":identity,"entity_id":entity,
            "received_at":now,"status":"unavailable","units":FIELDS,
            "forecast":{"entity_id":identity,"issued_at":now,"points":{}},"hourly_supported":False}
    if not state:return result
    result["location_name"]=state.name
    features=state.attributes.get("supported_features",0)
    result["hourly_supported"]=type(features) is int and bool(features&2)
    result["daily_supported"]=type(features) is int and bool(features&1)
    if state.state in ("unknown","unavailable"):return result
    stamp=reported_at(state)
    if not 0<=now-stamp<=2*HOUR:return result
    try:
        data=parse_anm(state.attributes,extra_readings(hass,entry,now))
    except (TypeError,ValueError,OverflowError):
        return result
    if data:result.update(status="modeled",valid_at=stamp,modeled=data,model_run_at=None)
    return result

async def fetch(hass,topology):
    from homeassistant.util import dt as dt_util
    result=current(hass,topology,dt_util.utcnow().timestamp())
    if not result or result["status"]!="modeled" or not result["hourly_supported"]:return result
    try:
        from .thermelyvo_engine.advanced_context import forecast_points
        entity=result["entity_id"]
        async with asyncio.timeout(12):
            payload=await hass.services.async_call("weather","get_forecasts",{"entity_id":entity,"type":"hourly"},blocking=True,return_response=True)
        issued=dt_util.utcnow().timestamp()
        state=hass.states.get(entity)
        if state and isinstance(payload,dict):
            points=forecast_points(payload.get(entity,{}).get("forecast"),state.attributes.get("temperature_unit"),issued)
            result["forecast"]={"entity_id":result["identity"],"issued_at":issued,"points":points}
    except Exception:
        # Weather failure must not stop thermal monitoring.
        pass
    return result

# Legacy historical format parser (no network access).
def parse(payload,received_at,identity):
    """Validate hourly shape/units; never treat modeled fields as local readings."""
    hourly=payload.get("hourly",{})
    units=payload.get("hourly_units",{})
    times=hourly.get("time")
    if not isinstance(times,list) or not 1<=len(times)<=120 or any(not finite(t) or t%HOUR for t in times) or len(set(times))!=len(times):
        raise ValueError("invalid_weather_times")
    rows={}
    for i,t in enumerate(times):
        if not received_at-2*HOUR<=t<=received_at+48*HOUR:continue
        row={}
        for name,expected in FIELDS.items():
            vals=hourly.get(name)
            unit=units.get(name)
            if not isinstance(vals,list) or len(vals)!=len(times) or unit!=expected:continue
            val=vals[i]
            if not finite(val):continue
            if (name in ("relative_humidity_2m","cloud_cover") and not 0<=val<=100
                or name=="wind_direction_10m" and not 0<=val<=360
                or name.startswith("soil_moisture") and not 0<=val<=1
                or name in ("shortwave_radiation","wind_speed_10m","precipitation") and val<0
                or "temperature" in name and not -100<=val<=100
                or name=="dew_point_2m" and not -100<=val<=100):continue
            row[name]=val
        if row:rows[str(int(t))]=row
    past=[int(t) for t in rows if int(t)<=received_at]
    latest=max(past) if past else None
    # Provider run/issue timestamp is not supplied by this endpoint. Archive
    # actual retrieval time as availability timestamp for leak-free training.
    points={t:r["temperature_2m"] for t,r in rows.items() if received_at<=int(t)<=received_at+26*HOUR and "temperature_2m" in r}
    return {"provider":"Open-Meteo","identity":identity,"received_at":received_at,
            "model_run_at":None,"valid_at":latest,"modeled":rows.get(str(latest),{}),
            "units":FIELDS,"forecast":{"entity_id":identity,"issued_at":received_at,"points":points},
            "status":"modeled" if latest is not None else "unavailable"}


def capture_hour(rows,start):
    """Only context received during the reported hour, distinguish model/time."""
    valid=[r["hub_climate"] for r in rows if isinstance(r.get("hub_climate"),dict) and r["hub_climate"].get("status")=="modeled" and finite(r["hub_climate"].get("received_at")) and start<=r["hub_climate"]["received_at"]<start+HOUR]
    if not valid:return None
    row=deepcopy(max(valid,key=lambda r:r["received_at"]))
    row.pop("forecast",None)
    return row
