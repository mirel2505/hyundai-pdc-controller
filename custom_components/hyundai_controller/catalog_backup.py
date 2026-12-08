"""Bounded same-installation equipment catalog backups, never commands or history."""
from copy import deepcopy
import hashlib
import json
from math import isfinite
from .thermelyvo_engine.configuration_backup import canonical, _pairs

MAX_BYTES=256*1024
FORMAT="termic_hub.catalog"
META_FIELDS={"manufacturer","model","capacity_kw"}
TARIFF_FIELDS={"tariff","currency"}

def valid_currency(value):
    return isinstance(value,str) and len(value)==3 and value.isascii() and value.isalpha() and value==value.upper()

def validate_tariff(value,currency,maximum):
    if value is None and currency is None:return
    if type(value) not in (int,float) or not isfinite(value) or not 0<=value<=maximum or not valid_currency(currency):raise ValueError("invalid_tariff")

def catalog(topology):
    return {"sources":deepcopy(topology.get("sources",[])),
            "telemetry":deepcopy([b for b in topology.get("telemetry",[]) if b.get("group")=="sources"]),
            "devices":deepcopy(topology.get("hub_devices",[]))}

def export(topology,entry_id,generation):
    data=canonical({"format":FORMAT,"version":1,"entry_id":entry_id,"generation":generation,"catalog":catalog(topology)})
    if len(data.encode("utf-8"))>MAX_BYTES:raise ValueError("configuration_too_large")
    return data

def prepare(topology,content,entry_id,generation,revision):
    if not isinstance(content,str) or len(content.encode("utf-8"))>MAX_BYTES:raise ValueError("configuration_too_large")
    doc=json.loads(content,object_pairs_hook=_pairs)
    if not isinstance(doc,dict) or set(doc)!={"format","version","entry_id","generation","catalog"} or doc["format"]!=FORMAT or type(doc["version"]) is not int or doc["version"]!=1 or doc["entry_id"]!=entry_id or doc["generation"]!=generation:
        raise ValueError("different_installation_or_format")
    old=catalog(topology);new=doc["catalog"]
    if not isinstance(new,dict) or set(new)!=set(old) or new["telemetry"]!=old["telemetry"]:raise ValueError("unsupported_binding_change")
    result=deepcopy(topology);changes=[]
    def record(group,identifier,field,before,after):
        if before!=after:changes.append({"collection":group,"id":identifier,"field":field,"before":before,"after":after})
    for group,key in (("sources","sources"),("devices","hub_devices")):
        rows=new[group]
        if not isinstance(rows,list) or any(not isinstance(row,dict) for row in rows) or [row.get("id") for row in rows]!=[row["id"] for row in old[group]]:
            raise ValueError("unsupported_identity_change")
        for a,b,target in zip(old[group],rows,result.get(key,[])):
            if not isinstance(b.get("name"),str) or not b["name"].strip() or b["name"]!=b["name"].strip() or len(b["name"])>120:raise ValueError("invalid_name")
            excluded={"name","hub_source","fuel"}|TARIFF_FIELDS if group=="sources" else {"name"}
            if {k:v for k,v in a.items() if k not in excluded}!={k:v for k,v in b.items() if k not in excluded}:
                raise ValueError("unsupported_configuration_change")
            record(group,a["id"],"name",a["name"],b["name"]);target["name"]=b["name"]
            if group=="sources":
                if TARIFF_FIELDS & set(a)!=TARIFF_FIELDS & set(b):raise ValueError("unsupported_tariff_structure")
                validate_tariff(b.get("tariff"),b.get("currency"),100000)
                for field in sorted(TARIFF_FIELDS & set(a)):
                    record(group,a["id"],field,a[field],b[field]);target[field]=b[field]
                af=a.get("fuel");bf=b.get("fuel")
                if ("fuel" in a)!=("fuel" in b):raise ValueError("unsupported_fuel_change")
                if af is not None or bf is not None:
                    if not isinstance(af,dict) or not isinstance(bf,dict) or set(af)!=set(bf) or {k:v for k,v in af.items() if k not in TARIFF_FIELDS}!={k:v for k,v in bf.items() if k not in TARIFF_FIELDS}:
                        raise ValueError("unsupported_fuel_change")
                    if bf.get("tariff") is None:raise ValueError("invalid_tariff")
                    validate_tariff(bf.get("tariff"),bf.get("currency"),1000000)
                    for field in sorted(TARIFF_FIELDS & set(af)):
                        record(group,a["id"],"fuel."+field,af[field],bf[field]);target["fuel"][field]=bf[field]
                am=a.get("hub_source");bm=b.get("hub_source")
                if am is None and bm is None:continue
                if not isinstance(am,dict) or not isinstance(bm,dict) or set(am)!=set(bm) or {k:v for k,v in am.items() if k not in META_FIELDS}!={k:v for k,v in bm.items() if k not in META_FIELDS}:
                    raise ValueError("unsupported_control_or_identity_change")
                for field in sorted(META_FIELDS & set(am)):
                    value=bm[field]
                    if field=="capacity_kw":
                        if value is not None and (type(value) not in (int,float) or not isfinite(value) or not 0<value<=10000):raise ValueError("invalid_capacity")
                    elif not isinstance(value,str) or value!=value.strip() or len(value)>120:raise ValueError("invalid_text")
                    record(group,a["id"],field,am[field],value);target["hub_source"][field]=value
    token=hashlib.sha256(canonical([revision,doc]).encode("utf-8")).hexdigest()
    return result,{"token":token,"changes":changes,"count":len(changes)}
