"""Explicit optional context, no guessed equipment or room sensor association."""
from copy import deepcopy
from math import isfinite
from statistics import mean
from datetime import datetime
import re
from .temperature import temperature_c

ROOM_ROLES={"slab_temperature","wall_temperature","window_open","internal_gain","solar_gain","humidity"}
FLAGS={"use_adaptive_distribution","zero_gain_scenario"}
SITE_ROLES={"wind_speed","outdoor_humidity","ground_temperature","solar_irradiance"}
PARAMS={"slab_air_h_w_k":(.1,100000),"wall_air_h_w_k":(.1,100000),"slab_capacity_fraction":(.01,1),"wall_capacity_fraction":(.01,1),"solar_to_slab_fraction":(0,1)}
HOUR=3600
SLOT=300

def finite(v):
    return type(v) in (int,float) and isfinite(v)

def entity(v,domain):
    return isinstance(v,str) and re.fullmatch(domain+r"\.[a-z0-9_]+",v) is not None

def configure(topology,scope,fields,rid=None):
    if not isinstance(fields,dict):
        raise ValueError("invalid_context")
    data=deepcopy(topology)
    if scope=="site":
        if not set(fields)<=SITE_ROLES|{"forecast_entity"}:
            raise ValueError("invalid_context")
        target=data
        roles=SITE_ROLES
    elif scope=="room":
        if not set(fields)<=ROOM_ROLES|set(PARAMS)|FLAGS|{"neighbors"}:
            raise ValueError("invalid_context")
        target=next((r for r in data.get("rooms",[]) if r["id"]==rid),None)
        if target is None:
            raise ValueError("invalid_reference")
        roles=ROOM_ROLES
    else:
        raise ValueError("invalid_context")
    out={}
    for k,v in fields.items():
        if v is None or v=="":
            continue
        if k in roles:
            if not entity(v,"binary_sensor" if k=="window_open" else "sensor"):
                raise ValueError("invalid_context_entity")
        elif k=="forecast_entity":
            if not entity(v,"weather"):
                raise ValueError("invalid_context_entity")
        elif k in FLAGS:
            if type(v) is not bool: raise ValueError("invalid_context")
        elif k=="neighbors":
            if not isinstance(v,dict) or not set(v)<={r["id"] for r in data["rooms"] if r["id"]!=rid} or any(not finite(h) or not 0<h<=100000 for h in v.values()):
                raise ValueError("invalid_neighbor_conductance")
            # A link must agree if configured from both ends.
            for other in data["rooms"]:
                reverse=other.get("advanced_context",{}).get("neighbors",{}).get(rid)
                if other["id"] in v and reverse is not None and abs(reverse-v[other["id"]])>1e-9:
                    raise ValueError("conflicting_neighbor_conductance")
        elif not finite(v) or not PARAMS[k][0]<=v<=PARAMS[k][1]:
            raise ValueError("invalid_context_number")
        out[k]=v
    ids=[v for k,v in out.items() if k in roles]
    if len(set(ids))!=len(ids):
        raise ValueError("duplicate_context_entity")
    if out:
        target["advanced_context"]=out
    else:
        target.pop("advanced_context",None)
    return data

def convert(role,raw,unit):
    if role=="window_open":
        return {"on":True,"off":False}.get(raw) if isinstance(raw,str) else None
    if role in ("slab_temperature","wall_temperature","ground_temperature"):
        return temperature_c(raw,unit)
    if type(raw) is bool:
        return None
    try: v=float(raw)
    except (ValueError,TypeError,OverflowError): return None
    if not finite(v) or v<0:
        return None
    if role in ("humidity","outdoor_humidity"):
        return v if unit=="%" and v<=100 else None
    if role in ("solar_gain","internal_gain"):
        w=v*(1000 if unit=="kW" else 1)
        return w if unit in ("W","kW") and w<=100000 else None
    if role=="solar_irradiance":
        return v if unit in ("W/m²","W/m2") and v<=2500 else None
    if role=="wind_speed":
        f={"m/s":1,"km/h":1/3.6,"mph":.44704,"kn":.514444}.get(unit)
        return v*f if f is not None and v*f<=100 else None
    return None

def read_context(hass,topology,now):
    result={}
    owners=[("site",topology,SITE_ROLES)]+[(r["id"],r,ROOM_ROLES) for r in topology.get("rooms",[])]
    for key,owner,roles in owners:
        values={}
        for role in roles:
            eid=owner.get("advanced_context",{}).get(role)
            if not eid: continue
            state=hass.states.get(eid)
            if state is None or state.state in ("unknown","unavailable"): continue
            ts=(getattr(state,"last_reported",None) or state.last_updated).timestamp()
            if not 0<=now-ts<=7200: continue
            v=convert(role,state.state,state.attributes.get("unit_of_measurement"))
            if v is not None:
                values[role]={"value":v,"timestamp":ts,"entity_id":eid}
        if values: result[key]=values
    return result

def hourly_context(samples,start):
    """Report only fresh values; event sensors use snapshots, never duration claims."""
    records={}
    for stamp in range(start,start+HOUR,SLOT):
        row=samples.get(str(stamp),{})
        at=row.get("captured_at")
        if not finite(at) or not stamp<=at<stamp+SLOT: continue
        for owner,roles in row.get("advanced_context",{}).items():
            for role,v in roles.items():
                ts=v.get("timestamp")
                x=v.get("value")
                if not finite(ts) or not 0<=at-ts<=900 or not (finite(x) or type(x) is bool):
                    continue
                q=records.setdefault(owner,{}).setdefault(role,{"points":{},"slots":0})
                q["points"][str(ts)]=x
                q["slots"]+=1
    out={}
    for owner,roles in records.items():
        out[owner]={}
        for role,v in roles.items():
            xs=list(v["points"].values())
            item={"distinct_reports":len(xs),"slots":v["slots"],"latest":v["points"][max(v["points"],key=float)]}
            if role=="window_open":
                item["open_observed"]=any(x is True for x in xs)
            elif all(finite(x) for x in xs):
                item.update(mean=mean(xs),min=min(xs),max=max(xs))
            out[owner][role]=item
    return out

def forecast_points(payload,unit,issue):
    """Only explicit hourly points known at issue time; no gap filling."""
    if not isinstance(payload,list) or not finite(issue):
        return {}
    result={}
    for r in payload[:100]:
        if not isinstance(r,dict): continue
        try:
            d=datetime.fromisoformat(r["datetime"])
            t=d.timestamp() if d.utcoffset() is not None else None
        except (ValueError,TypeError,KeyError,OverflowError): continue
        x=temperature_c(r.get("temperature"),unit)
        if finite(t) and t%HOUR==0 and issue<=t<=issue+26*HOUR and x is not None:
            result[str(int(t))]=x
    return result

def summarize(reports):
    out={}
    for r in sorted(reports,key=lambda r:r["start"]):
        if r.get("configuration_changed"): continue
        for owner,roles in r.get("advanced_context",{}).items():
            for role,v in roles.items():
                key=(r.get("epoch"),owner,role)
                a=out.setdefault(key,{"owner":owner,"role":role,"epoch":r.get("epoch"),"hours":0,"open_observed_hours":0,"last":None})
                a["hours"]+=1
                a["open_observed_hours"]+=int(v.get("open_observed") is True)
                a["last"]={**v,"hour":r["start"]}
    return list(out.values())
