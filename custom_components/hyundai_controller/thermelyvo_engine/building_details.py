"""Optional descriptive building metadata, not a heat-loss calculator."""
from copy import deepcopy
from math import isfinite

NUMERIC = {"heated_area_m2": (1, 100000), "ceiling_height_m": (1, 20),
           "wall_insulation_cm": (0, 100), "roof_insulation_cm": (0, 100),
           "floor_insulation_cm": (0, 100)}
TEXT = ("wall_material", "wall_insulation_material", "roof_insulation_material",
        "floor_insulation_material", "windows", "floor_finish", "notes")

def configure_building(topology, fields):
    if not isinstance(fields,dict) or not set(fields) <= set(NUMERIC) | set(TEXT):
        raise ValueError("invalid_building")
    data = deepcopy(topology)
    building = dict(data.get("building_details", {}))
    for key,value in fields.items():
        if value is None or value == "":
            building.pop(key,None)
        elif key in NUMERIC:
            lo,hi = NUMERIC[key]
            if type(value) not in (int,float) or not isfinite(value) or not lo <= value <= hi:
                raise ValueError("invalid_number")
            building[key] = value
        elif not isinstance(value,str) or len(value.strip()) > (1000 if key=="notes" else 120):
            raise ValueError("invalid_building")
        elif value.strip():
            building[key] = value.strip()
        else:
            building.pop(key,None)
    if building:
        data["building_details"] = building
    else:
        data.pop("building_details",None)
    return data
