"""Same-installation, identity-preserving configuration snapshots and review."""
import hashlib
import json
from copy import deepcopy
from math import isfinite

from .building_details import configure_building
from .room_physics import configure_room
from .topology import COLLECTIONS
from .topology_edit import edit_item

FORMAT = "thermelyvo.configuration"
MAX_BYTES = 256 * 1024
FIELDS = {k: {"name"} for k in COLLECTIONS}
FIELDS["rooms"].update(("area_m2", "heating_target_c", "cooling_target_c",
                        "comfort_tolerance_c", "comfort_lower_c", "comfort_upper_c", "condensation_margin_c", "room_physics"))
FIELDS["bindings"].add("offset_c")
FIELDS["circuits"].add("length_m")
FIELDS["sources"].update(("tariff", "currency"))

def canonical(data):
    return json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",",":"))

def same(a,b):
    return canonical(a)==canonical(b)

def export(topology, entry_id, generation):
    document = {"format": FORMAT, "version": 1, "entry_id": entry_id,
                "generation": generation, "topology": deepcopy(topology)}
    content = canonical(document)
    if len(content.encode("utf-8")) > MAX_BYTES:
        raise ValueError("configuration_too_large")
    return content

def _pairs(pairs):
    result = {}
    for key,value in pairs:
        if key in result:
            raise ValueError("duplicate_json_key")
        result[key]=value
    return result

def _numeric(value, lo, hi):
    return type(value) in (float,int) and isfinite(value) and lo <= value <= hi

def prepare(current, content, entry_id, generation, revision):
    if not isinstance(content,str) or len(content.encode("utf-8"))>MAX_BYTES:
        raise ValueError("configuration_too_large")
    try:
        doc=json.loads(content, object_pairs_hook=_pairs)
    except (ValueError, RecursionError) as exc:
        raise ValueError("invalid_backup") from exc
    if (not isinstance(doc,dict) or set(doc)!={"format","version","entry_id","generation","topology"}
            or doc["format"]!=FORMAT or type(doc["version"]) is not int or doc["version"]!=1
            or doc["entry_id"]!=entry_id or doc["generation"]!=generation):
        raise ValueError("different_installation_or_format")
    desired=doc["topology"]
    if not isinstance(desired,dict):
        raise ValueError("invalid_backup")
    excluded=set(COLLECTIONS)|{"building_details"}
    if not same({k:v for k,v in current.items() if k not in excluded},
                {k:v for k,v in desired.items() if k not in excluded}):
        raise ValueError("unsupported_topology_change")
    result=deepcopy(current)
    changes=[]
    def record(group,identifier,key,old,new):
        if not same(old,new):
            changes.append({"collection":group,"id":identifier,"field":key,"before":old,"after":new})
    for group in COLLECTIONS:
        oldrows=current[group]
        newrows=desired.get(group)
        if not isinstance(newrows,list) or any(not isinstance(r,dict) for r in newrows):
            raise ValueError("invalid_backup")
        if [r.get("id") for r in newrows]!=[r["id"] for r in oldrows]:
            raise ValueError("unsupported_topology_change")
        for old,new in zip(oldrows,newrows):
            allowed=FIELDS[group]
            if not same({k:v for k,v in old.items() if k not in allowed},
                        {k:v for k,v in new.items() if k not in allowed}):
                raise ValueError("unsupported_identity_or_binding_change")
            edit={k:new.get(k) for k in ("area_m2","heating_target_c","cooling_target_c","length_m")
                  if k in allowed}
            result=edit_item(result,group,old["id"],new["name"],**edit)
            item=next(r for r in result[group] if r["id"]==old["id"])
            for key,lo,hi in (("comfort_tolerance_c",.1,2),("condensation_margin_c",2,5),("offset_c",-5,5)):
                if key not in allowed:
                    continue
                if key not in new:
                    item.pop(key,None)
                elif _numeric(new[key],lo,hi):
                    item[key]=new[key]
                else:
                    raise ValueError("invalid_backup_number")
            if group=="rooms":
                from .temperature import valid_bounds
                if "comfort_lower_c" in new or "comfort_upper_c" in new:
                    lo,hi=new.get("comfort_lower_c"),new.get("comfort_upper_c")
                    if not valid_bounds(lo,hi):
                        raise ValueError("invalid_backup_number")
                    item.update(comfort_lower_c=lo,comfort_upper_c=hi)
                else:
                    item.pop("comfort_lower_c",None)
                    item.pop("comfort_upper_c",None)
                result=configure_room(result,old["id"],new.get("room_physics",{}))
                item=next(r for r in result[group] if r["id"]==old["id"])
            if group=="sources":
                tariff,currency=new.get("tariff"),new.get("currency")
                if tariff is not None and (not _numeric(tariff,0,100000) or
                        not isinstance(currency,str) or len(currency)!=3 or not currency.isascii()
                        or not currency.isalpha() or currency!=currency.upper()):
                    raise ValueError("invalid_tariff")
                if tariff is None and currency is not None:
                    raise ValueError("invalid_tariff")
                for key in ("tariff","currency"):
                    if key in new:
                        item[key]=new[key]
                    else:
                        item.pop(key,None)
            for key in sorted(allowed):
                record(group,old["id"],key,old.get(key),item.get(key))
    building=desired.get("building_details",{})
    if not isinstance(building,dict):
        raise ValueError("invalid_building")
    oldbuilding=current.get("building_details",{})
    result.pop("building_details",None)
    result=configure_building(result,building)
    for key in sorted(set(oldbuilding)|set(building)):
        record("building",None,key,oldbuilding.get(key),result.get("building_details",{}).get(key))
    # Every accepted change must be reconstructed by existing validators.
    # Reject unexpected normalization or fields, except int/float representation.
    if result!=desired:
        raise ValueError("unsupported_configuration_change")
    token=hashlib.sha256(canonical([revision,doc]).encode("utf-8")).hexdigest()
    return result, {"token":token,"changes":changes,"count":len(changes)}
