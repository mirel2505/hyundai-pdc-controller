"""Validated user-provided capacity grid, EN14511 or other declared conditions.

Numbers are reference points, never controller limits. Preserve missing cells.
No extrapolation; interpolation is optional and clearly identified.
"""
import json
from copy import deepcopy
from math import isfinite
from bisect import bisect_left

MAX_BYTES=100000
MODES=("minimum","normal","maximum")
MODEL="HYHC-V6W/D2N8-B"

def finite(v):
    return type(v) in (int,float) and isfinite(v)

def _unique_pairs(pairs):
    out={}
    for k,v in pairs:
        if k in out:
            raise ValueError("duplicate_capacity_key")
        out[k]=v
    return out

def validate(data):
    if not isinstance(data,dict) or set(data)!={"schema","model","source","outdoor_c","supply_c","modes"} or type(data["schema"]) is not int or data["schema"]!=1:
        raise ValueError("invalid_capacity_reference")
    if data["model"]!=MODEL or not isinstance(data["source"],str) or not 1<=len(data["source"])<=300:
        raise ValueError("invalid_capacity_reference")
    for key,lo,hi in (("outdoor_c",-60,60),("supply_c",0,100)):
        axis=data[key]
        if not isinstance(axis,list) or not 2<=len(axis)<=30 or not all(finite(v) and lo<=v<=hi for v in axis) or any(b<=a for a,b in zip(axis,axis[1:])):
            raise ValueError("invalid_capacity_axis")
    modes=data["modes"]
    if not isinstance(modes,dict) or set(modes)!=set(MODES):
        raise ValueError("invalid_capacity_modes")
    for mode in MODES:
        grid=modes[mode]
        if not isinstance(grid,list) or len(grid)!=len(data["outdoor_c"]):
            raise ValueError("invalid_capacity_grid")
        for row in grid:
            if not isinstance(row,list) or len(row)!=len(data["supply_c"]):
                raise ValueError("invalid_capacity_grid")
            for v in row:
                if v is not None and (not isinstance(v,list) or len(v)!=3 or not all(finite(x) and 0<x<=100 for x in v)):
                    raise ValueError("invalid_capacity_point")
        if not any(v is not None for row in grid for v in row):
            raise ValueError("invalid_capacity_grid")
    return deepcopy(data)

def configure_capacity(topology,source_id,content):
    data=deepcopy(topology)
    source=next((s for s in data.get("sources",[]) if s["id"]==source_id),None)
    if source is None or source.get("equipment_profile")!="hyundai_r32_mono_6_be30":
        raise ValueError("invalid_reference")
    if content is None:
        source.pop("capacity_reference",None)
        return data
    if not isinstance(content,str) or len(content.encode("utf-8"))>MAX_BYTES:
        raise ValueError("invalid_capacity_reference")
    try:
        table=validate(json.loads(content,object_pairs_hook=_unique_pairs))
    except (ValueError,TypeError,RecursionError) as exc:
        raise ValueError("invalid_capacity_reference") from exc
    # Match the documented family to the confirmed BE30 profile and nominal anchors.
    try:
        i=table["outdoor_c"].index(7)
        for w,expected in ((35,[6.35,1.28,4.95]),(45,[6.30,1.70,3.70]),(55,[6,2.03,2.95])):
            j=table["supply_c"].index(w)
            if table["modes"]["normal"][i][j]!=expected:
                raise ValueError("capacity_model_anchor_mismatch")
    except (ValueError,IndexError) as exc:
        raise ValueError("capacity_model_anchor_mismatch") from exc
    source["capacity_reference"]=table
    return data

def _bounds(axis,x):
    if not finite(x) or x<axis[0] or x>axis[-1]:
        return None
    j=bisect_left(axis,x)
    if axis[j]==x:
        return [(j,1.)]
    f=(x-axis[j-1])/(axis[j]-axis[j-1])
    return [(j-1,1-f),(j,f)]

def capacity_at(source,outdoor_c,supply_c):
    if source.get("equipment_profile")!="hyundai_r32_mono_6_be30":
        return None
    table=source.get("capacity_reference")
    if not table:
        return None
    # Configuration is validated on import; decline malformed legacy data too.
    try:
        a,b=_bounds(table["outdoor_c"],outdoor_c),_bounds(table["supply_c"],supply_c)
        if not a or not b:
            return None
        result={}
        for mode in MODES:
            cells=[(table["modes"][mode][i][j],u*v) for i,u in a for j,v in b]
            if any(cell is None for cell,_ in cells):
                continue
            heat=sum(cell[0]*w for cell,w in cells)
            power=sum(cell[1]*w for cell,w in cells)
            result[mode]={"thermal_kw":heat,"electric_kw":power,
                "cop":cells[0][0][2] if len(cells)==1 else heat/power}
        if not result:
            return None
        return {"model":table["model"],"source":table["source"],"outdoor_c":outdoor_c,
                "supply_c":supply_c,"basis":"table_point" if len(a)==len(b)==1 else "interpolated_reference",
                "modes":result,"advisory_only":True}
    except (KeyError,TypeError,IndexError,ZeroDivisionError,ValueError):
        return None
