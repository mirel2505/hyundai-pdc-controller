"""Explicitly dated manual building work, independent of hydraulic history."""
from math import isfinite
from uuid import uuid4

KINDS = ("wall", "roof", "floor", "windows", "airtightness", "heating", "other")

def make_intervention(fields, now):
    if not isinstance(fields,dict) or set(fields) != {"name","kind","start","end","note"}:
        raise ValueError("invalid_intervention")
    start,end=fields["start"],fields["end"]
    if (type(start) not in (int,float) or type(end) not in (int,float)
            or not isfinite(start) or not isfinite(end) or not 0 <= start <= end <= now):
        raise ValueError("invalid_intervention_date")
    name,note=fields["name"],fields["note"]
    if (not isinstance(name,str) or not 1 <= len(name.strip()) <= 120
            or not isinstance(note,str) or len(note) > 2000 or fields["kind"] not in KINDS):
        raise ValueError("invalid_intervention")
    return {"id":uuid4().hex,"name":name.strip(),"kind":fields["kind"],
            "start":start,"end":end,"note":note.strip()}

def linked_intervention(rows, identifier, before, after):
    row=next((r for r in rows if r["id"]==identifier),None)
    if row is None:
        raise ValueError("invalid_intervention")
    if not before["end"] <= row["start"] <= row["end"] <= after["start"]:
        raise ValueError("overlapping_intervention")
    if any(r["id"]!=identifier and r["start"] < after["end"] and r["end"] > before["start"]
           for r in rows):
        raise ValueError("other_intervention_in_comparison")
    return row
