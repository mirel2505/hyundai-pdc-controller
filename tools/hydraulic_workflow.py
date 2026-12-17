"""Hydraulic observations, stable measurement windows and calibrated estimates.

All estimates are observational; this module never issues equipment commands.
"""
from datetime import datetime
from math import isfinite
from statistics import median


def valid(v):
    return type(v) in (int,float) and isfinite(v)


def circuit_ids(topology, mid):
    return {c["id"] for c in topology["circuits"] if c["manifold_id"] == mid}


def complete(row, ids):
    flows = row.get("flows_lmin", {})
    return bool(ids) and set(flows) == ids and all(valid(v) and v >= 0 for v in flows.values())


def current_reference(topology, mid, journal):
    """Use complete readings only, never silently merge partial observations."""
    ids = circuit_ids(topology, mid)
    rows = [r for r in journal if r.get("manifold_id") == mid]
    # An incomplete intervention invalidates the previous hydraulic reference.
    for row in reversed(rows):
        if complete(row, ids):
            return row
        if row.get("phase") in ("after", "adjustment"):
            return None
    return None


def missing_references(topology, zone_ids, journal):
    """Every populated manifold served by the coupled source needs a full baseline."""
    return [m["id"] for m in topology["manifolds"]
            if m["zone_id"] in zone_ids and circuit_ids(topology,m["id"])
            and current_reference(topology,m["id"],journal) is None]


def window_quality(samples, start, end):
    """Require a stable, continuously sampled positive flow over the reading window."""
    if not valid(start) or not valid(end) or not 20 <= end-start <= 1200 or len(samples) < 3:
        return {"status":"insufficient_window"}
    if any(not valid(t) or not valid(v) or v <= 0 for t,v in samples):
        return {"status":"missing_flow"}
    stamps=[t for t,_ in samples]
    if stamps[0]-start > 2 or end-stamps[-1] > 15 or any(not 0<=b-a<=15 for a,b in zip(stamps,stamps[1:])):
        return {"status":"missing_samples"}
    values=[v for _,v in samples]
    center=median(values)
    spread=(max(values)-min(values))/center
    return {"status":"stable" if spread <= .10 else "unstable",
            "duration_s":end-start,"samples":len(values),"min_m3h":min(values),
            "max_m3h":max(values),"median_m3h":center,"relative_range":spread}


def total_live_flow(topology, mid, reader):
    """Live total flow into a manifold, cumulative across heat sources.

    In AHS the heat-pump circulation pump keeps running while the gas boiler
    adds its own flow, so the manifold total is the sum of every source
    serving the zone (about 2.5 m3/h at Mirel), not a single source meter.
    A direct manifold meter, when declared, is the total itself. Missing
    source readings yield None plus the missing entities: never invent a
    partial total.
    """
    manifold=next((m for m in topology.get("manifolds",[]) if m.get("id")==mid),None)
    if manifold is None:
        return {"total_live_m3h":None,"components":{},"missing":[],"basis":"unknown_manifold"}
    telemetry=topology.get("telemetry",[])
    direct=[b.get("entity_id") for b in telemetry
            if b.get("group")=="manifolds" and b.get("owner_id")==mid and b.get("role")=="flow" and b.get("entity_id")]
    if direct:
        value=reader(direct[0])
        ok=valid(value) and value>=0
        return {"total_live_m3h":value if ok else None,
                "components":{direct[0]:value if ok else None},
                "missing":[] if ok else [direct[0]],"basis":"manifold_meter"}
    zone=manifold.get("zone_id")
    source_ids={s["id"] for s in topology.get("sources",[]) if zone in s.get("zone_ids",[])}
    entities=[]
    for b in telemetry:
        if b.get("group")=="sources" and b.get("owner_id") in source_ids and b.get("role")=="flow" and b.get("entity_id") and b["entity_id"] not in entities:
            entities.append(b["entity_id"])
    if not entities:
        return {"total_live_m3h":None,"components":{},"missing":[],"basis":"no_source_flow_binding"}
    components={}; missing=[]
    for eid in entities:
        value=reader(eid)
        if valid(value) and value>=0:
            components[eid]=value
        else:
            components[eid]=None; missing.append(eid)
    total=None if missing else sum(components.values())
    return {"total_live_m3h":total,"components":components,"missing":missing,
            "basis":"cumulative_sources" if len(entities)>1 else "single_source"}

def calibrated_estimates(topology, mid, journal, live):
    """Interpolate only independently repeated stable readings in same valve epoch.

    A source meter is not a manifold meter. Even with one source and manifold,
    a bypass may exist. Learn the mapping only from observed pairs, not from
    an assumed mass balance. Never extrapolate or infer circuit movement.
    """
    ids=circuit_ids(topology,mid)
    relevant=[r for r in journal if r.get("manifold_id")==mid]
    # Any explicitly declared physical adjustment changes the calibration.
    last=max((i for i,r in enumerate(relevant) if r.get("phase") in ("before","after","adjustment")),default=0)
    epoch=relevant[last:]
    ref=current_reference(topology,mid,journal)
    result={"status":"calibration_required","estimated_lmin":{}}
    if not ref:return result
    refinfo=ref.get("context",{}).get("source_flow",{})
    entity=refinfo.get("entity_id")
    manifold=next((m for m in topology["manifolds"] if m["id"]==mid),None)
    if not entity or manifold is None:return result
    sources=[s for s in topology["sources"] if manifold["zone_id"] in s.get("zone_ids",[])]
    direct=any(b.get("group")=="manifolds" and b.get("owner_id")==mid and b.get("role")=="flow" and b.get("entity_id")==entity for b in topology.get("telemetry",[]))
    if not direct and (len(sources)!=1 or len([m for m in topology["manifolds"] if m["zone_id"] in sources[0].get("zone_ids",[])])!=1 or not any(b.get("group")=="sources" and b.get("owner_id")==sources[0]["id"] and b.get("role")=="flow" and b.get("entity_id")==entity for b in topology.get("telemetry",[]))):
        return {"status":"hydraulic_boundary_unknown","estimated_lmin":{}}
    # Automatic actuators may change distribution independently of hand valves.
    zone=next((z for z in topology["zones"] if z["id"]==manifold["zone_id"]),{})
    if zone.get("circuit_control") not in ("manual","open"):
        return {"status":"variable_distribution","estimated_lmin":{}}
    # Require explicit no-adjustment readings after baseline, identical topology
    # fingerprint and independently stable window. Legacy observations alone
    # are not sufficient for a calibrated model.
    signature=refinfo.get("topology_signature")
    rows=[]
    for r in epoch:
        info=r.get("context",{}).get("source_flow",{})
        if (complete(r,ids) and signature and info.get("topology_signature")==signature
            and info.get("entity_id")==entity and info.get("window",{}).get("status")=="stable"
            and valid(r.get("source_total_m3h")) and r["source_total_m3h"]>0
            and (r.get("phase") in ("before","after","adjustment") or info.get("unchanged_valves") is True)):
            rows.append(r)
    if len(rows)<3 or len({r.get("id") for r in rows})<3:return result
    rows.sort(key=lambda r:r["source_total_m3h"])
    # At least three distinct operating points; reject obvious inconsistent
    # monotonic response, rather than deriving valve adjustments from it.
    xs=[r["source_total_m3h"] for r in rows]
    if any(b-a<.05 for a,b in zip(xs,xs[1:])):return result
    if any(any(b["flows_lmin"][i]+.05<a["flows_lmin"][i] for i in ids) for a,b in zip(rows,rows[1:])):
        return {"status":"non_comparable","estimated_lmin":{}}
    if not valid(live) or not xs[0]<=live<=xs[-1]:
        return {"status":"outside_observed_domain","estimated_lmin":{}}
    for a,b in zip(rows,rows[1:]):
        x0,x1=a["source_total_m3h"],b["source_total_m3h"]
        if x0<=live<=x1:
            w=(live-x0)/(x1-x0)
            return {"status":"observational_interpolation","estimated_lmin":{i:a["flows_lmin"][i]+w*(b["flows_lmin"][i]-a["flows_lmin"][i]) for i in ids},
                    "domain_m3h":[xs[0],xs[-1]],"samples":len(rows),"entity_id":entity}
    return result
