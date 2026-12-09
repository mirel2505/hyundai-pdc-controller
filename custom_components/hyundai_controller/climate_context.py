"""Opt-in modeled weather context for local, advisory-only learning.

Open-Meteo free API is for non-commercial use; CC BY 4.0 data attribution.
Coordinates rounded to 0.01 degrees before external requests. No HA entity
identities, room readings or credentials are sent. No automatic hardware writes.
"""
from copy import deepcopy
from math import isfinite
from hashlib import sha256
from json import dumps
import asyncio

ENDPOINT="https://api.open-meteo.com/v1/forecast"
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


def configure(hass,topology,payload):
    """Explicit consent; HA location default or user-entered coordinates."""
    if not isinstance(payload,dict) or not set(payload)<={"enabled","use_home","latitude","longitude"} or type(payload.get("enabled")) is not bool:
        raise ValueError("invalid_climate_configuration")
    t=deepcopy(topology)
    if not payload["enabled"]:
        t.pop("hub_climate",None)
        return t
    if type(payload.get("use_home")) is not bool:raise ValueError("invalid_location")
    lat=hass.config.latitude if payload["use_home"] else payload.get("latitude")
    lon=hass.config.longitude if payload["use_home"] else payload.get("longitude")
    if not finite(lat) or not finite(lon) or not -90<=lat<=90 or not -180<=lon<=180:
        raise ValueError("invalid_location")
    t["hub_climate"]={"provider":"open_meteo","latitude":round(lat,2),"longitude":round(lon,2)}
    return t


def modeled_identity(topology):
    cfg=topology.get("hub_climate")
    return "open_meteo:"+sha256(dumps(cfg,sort_keys=True).encode()).hexdigest()[:16] if isinstance(cfg,dict) and cfg.get("provider")=="open_meteo" else None


def forecast_identity(topology):
    return topology.get("advanced_context",{}).get("forecast_entity") or modeled_identity(topology)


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


async def fetch(hass,topology):
    from homeassistant.helpers.aiohttp_client import async_get_clientsession
    from homeassistant.util import dt as dt_util
    cfg=topology.get("hub_climate");identity=modeled_identity(topology)
    if not identity:return None
    params={"latitude":cfg["latitude"],"longitude":cfg["longitude"],
            "hourly":",".join(FIELDS),"timezone":"GMT","timeformat":"unixtime",
            "wind_speed_unit":"ms","temperature_unit":"celsius","precipitation_unit":"mm",
            "past_hours":2,"forecast_hours":48}
    try:
        session=async_get_clientsession(hass)
        async with asyncio.timeout(12):
            async with session.get(ENDPOINT,params=params,allow_redirects=False) as response:
                response.raise_for_status()
                payload=await response.json()
        return parse(payload,dt_util.utcnow().timestamp(),identity)
    except Exception:
        return {"provider":"Open-Meteo","identity":identity,"status":"unavailable","received_at":dt_util.utcnow().timestamp()}


def capture_hour(rows,start):
    """Only context received during the reported hour, distinguish model/time."""
    valid=[r["hub_climate"] for r in rows if isinstance(r.get("hub_climate"),dict) and r["hub_climate"].get("status")=="modeled" and finite(r["hub_climate"].get("received_at")) and start<=r["hub_climate"]["received_at"]<start+HOUR]
    if not valid:return None
    row=deepcopy(max(valid,key=lambda r:r["received_at"]))
    row.pop("forecast",None)
    return row
