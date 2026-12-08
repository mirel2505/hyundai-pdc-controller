"""Public technical reference, not a control law or a guaranteed operating limit."""
from math import isfinite

SOURCE="https://www.sibotherm.com/wp-content/uploads/Fisa-tehnica-pompa-de-caldura-R32-monobloc-Hyundai.pdf"
HYDRAULICS="https://www.sibotherm.com/pompa-de-circulatie-si-debite-minime-fluxostat-pompa-de-caldura/"
# Public Hyundai monobloc product sheet, page 5; A7/W35, W45, W55.
# Do not treat rated EN points as maximum capacity, or apply to other models.
RATED={35:(6.35,1.28,4.95),45:(6.30,1.70,3.70),55:(6.00,2.03,2.95)}

def finite(v):
    return isinstance(v,(int,float)) and not isinstance(v,bool) and isfinite(v)

def interpolate(points,outside,flow):
    """Bilinear interpolation only within complete rectangles. No extrapolation."""
    if not finite(outside) or not finite(flow):
        return None
    xs=sorted({x for x,y in points})
    ys=sorted({y for x,y in points})
    def bounds(values,v):
        low=[x for x in values if x<=v]
        high=[x for x in values if x>=v]
        return (max(low),min(high)) if low and high else None
    xb,yb=bounds(xs,outside),bounds(ys,flow)
    if not xb or not yb: return None
    x0,x1=xb;y0,y1=yb
    tx=(outside-x0)/(x1-x0) if x1!=x0 else 0
    ty=(flow-y0)/(y1-y0) if y1!=y0 else 0
    corners=[points.get((x,y)) for x,y in ((x0,y0),(x1,y0),(x0,y1),(x1,y1))]
    if any(v is None or not all(finite(z) for z in v) for v in corners): return None
    if len({len(v) for v in corners})!=1: return None
    a,b,c,d=corners
    return tuple(round((1-ty)*((1-tx)*u+tx*v)+ty*((1-tx)*w+tx*z),3) for u,v,w,z in zip(a,b,c,d))

def diagnostic(s,capacity,refrigerant,appliance):
    if capacity!=6 or refrigerant!="R32" or appliance!="Air to water heat pump":
        return None
    # The bridge does not distinguish monobloc and split. Reference is conditional.
    result={"profile":"Hyundai R32 monobloc 6 kW (referință condiționată de model)",
            "model_confirmed":False,"source":SOURCE,"hydraulics_source":HYDRAULICS,
            "rated":[{"outside":7,"flow":w,"heat":q,"electric":p,"cop":cop} for w,(q,p,cop) in RATED.items()],
            "delta_reference":5,"flow_reference":[.40,1.25],"head_max_m":9,
            "heating_outdoor_range":[-25,35],"heating_water_range":[25,65],
            "note":"Repere nominale și interval orientativ de fluxostat, nu limite de capacitate instantanee. Confirmă modelul fizic; nu se comandă circulatorul."}
    if s.get("mode")!="Heat" or s.get("compressor") is not True or s.get("defrost") is not False or s.get("ahs") is not False:
        return result
    flow,back,water=s.get("flow"),s.get("back"),s.get("water")
    if all(finite(x) for x in (flow,back,water)) and water>=0:
        result["delta"]=round(flow-back,2)
        result["water_equivalent_kw"]=round(1.163*water*(flow-back),2)
        result["water_equivalent_note"]="Echivalent apă pură, nu putere termică validată pentru amestec cu antigel."
    if finite(water):
        result["flow_observed"]=round(water,3)
        result["flow_outside_reference"]=not .4<=water<=1.25
    out=s.get("outside")
    if finite(out) and finite(flow):
        result["outside"]=out
        result["flow_temp"]=flow
        values=interpolate({(7,w):v[:2] for w,v in RATED.items()},out,flow)
        if values:
            result["rated_heat_kw"],result["rated_input_kw"]=values
            result["rated_cop"]=round(values[0]/values[1],2) if values[1]>0 else None
    return result
