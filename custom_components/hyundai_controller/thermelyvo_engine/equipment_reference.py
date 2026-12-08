"""Opt-in model-specific documented references. No device writes or safety limits."""
from copy import deepcopy
from math import isfinite
from .weather_reference import factory_curve

PROFILE_ID="hyundai_r32_mono_6_be30"
BOILER_PROFILE_ID="ariston_genus_one_plus_wifi_24"
BOILER_REFERENCE={
    "model":"Ariston GENUS ONE+ WI-FI 24",
    "product_code":"3301018",
    "fuel_reference":"G20",
    "input_pci_kw":[2.5,22.0],
    "output_80_60_kw":[2.3,21.5],
    "output_50_30_kw":[2.6,23.6],
    "low_temperature_range_c":[20,45],
    "high_temperature_range_c":[35,82],
    "maximum_heating_pressure_bar":3,
    "sources":[{"title":"Ariston Romania – GENUS ONE+ WI-FI 24 technical data",
        "url":"https://www.ariston.com/ro-ro/produse/centrale-termice/condensare/genus-one-wi-fi"}],
    "advisory_only":True
}
CATALOG={
    PROFILE_ID:{
        "model":"HYHC-V6W/D2N8-BE30",
        "name":"Hyundai R32 monobloc 6 kW",
        "nominal_heating":[
            {"outdoor_c":7,"supply_c":35,"return_c":30,"relative_humidity_pct":85,"thermal_kw":6.35,"electric_kw":1.28,"cop":4.95},
            {"outdoor_c":7,"supply_c":45,"return_c":40,"relative_humidity_pct":85,"thermal_kw":6.30,"electric_kw":1.70,"cop":3.70},
            {"outdoor_c":7,"supply_c":55,"return_c":47,"relative_humidity_pct":85,"thermal_kw":6.00,"electric_kw":2.03,"cop":2.95}],
        "published_flow_range_m3h":[.40,1.25],
        "pump_max_head_m":9,
        "catalog_heating_outdoor_range_c":[-25,35],
        "catalog_heating_supply_range_c":[25,65],
        "sources":[
            {"title":"Hyundai M-Thermal Mono/Split R32 technical sheet, page 5","url":"https://www.sibotherm.com/wp-content/uploads/Fisa-tehnica-pompa-de-caldura-R32-monobloc-Hyundai.pdf"},
            {"title":"Hyundai R32 installation manual, printed page 05 (6 kW water flow)","url":"https://www.arenainstalatiilor.ro/fisiere/19162_p_14673_manual_pompa_de_caldura_r32_monobloc_hyundai.pdf"},
            {"title":"Intermetal Hyundai model table, page 2, 08.08.2022","url":"https://cms.intermetal.bg/storage/uploads/2022/08/08/62f0b008401a4hyundai-08-08-2022.pdf"},
            {"title":"Sibotherm Hyundai R32 controller parameter explanations","url":"https://www.sibotherm.com/setari-explicate-optimizari-hyundai-r32-r290/"}],
        "advisory_only":True,
    }
}
# Plausibility validation for manual declarations, not controller parameter ranges.
FIELDS={
    "T4HMIN":(-60,45),"T4_AHS_ON":(-60,45),
    "T1SETH1":(5,90),"T1SETH2":(5,90),"T4H1":(-60,45),"T4H2":(-60,45),
    "dT1SH":(0,30),"t_INTERVAL_H":(0,1440),"t_DELAY_PUMP":(0,1440),
    "dT1_AHS_ON":(0,30),"t_AHS_DELAY":(0,1440),
    "T4HMAX":(-60,45),"t_T4_FRESH_H":(0,24),"dTSH":(0,30),
    "emitter_type":(0,2),"water_control":(0,1),"room_control":(0,1),
    "external_thermostat":(0,3),"declared_curve":(1,9),"curve_regime":(0,1),
    "circulator_pwm1_verified":(0,1),
}

def finite(v):
    return type(v) in (int,float) and isfinite(v)

def configure_equipment(topology,source_id,profile,settings=None):
    data=deepcopy(topology)
    source=next((s for s in data.get("sources",[]) if s["id"]==source_id),None)
    if source is None or source.get("source_type") not in ("heat_pump","gas"):
        raise ValueError("invalid_reference")
    if profile is None:
        source.pop("equipment_profile",None)
        source.pop("controller_reference",None)
        source.pop("capacity_reference",None)
        return data
    if profile==BOILER_PROFILE_ID:
        if source.get("source_type")!="gas" or settings not in ({},None):
            raise ValueError("invalid_equipment_profile")
        source["equipment_profile"]=profile
        source.pop("controller_reference",None)
        source.pop("capacity_reference",None)
        return data
    if source.get("source_type")!="heat_pump" or profile not in CATALOG or not isinstance(settings,dict) or not set(settings)<=set(FIELDS):
        raise ValueError("invalid_equipment_profile")
    if any(not finite(v) or not FIELDS[k][0]<=v<=FIELDS[k][1] for k,v in settings.items()):
        raise ValueError("invalid_equipment_profile")
    if any(k in settings and type(settings[k]) is not int for k in ("emitter_type","water_control","room_control","external_thermostat","declared_curve","curve_regime","circulator_pwm1_verified")):
        raise ValueError("invalid_equipment_profile")
    if all(k in settings for k in ("T4H1","T4H2")) and settings["T4H1"]>=settings["T4H2"]:
        raise ValueError("invalid_curve_reference")
    if all(k in settings for k in ("T1SETH1","T1SETH2")) and settings["T1SETH1"]<settings["T1SETH2"]:
        raise ValueError("invalid_curve_reference")
    source["equipment_profile"]=profile
    source["controller_reference"]=dict(settings)
    return data

def reference(source):
    if source.get("source_type")=="gas" and source.get("equipment_profile")==BOILER_PROFILE_ID:
        return deepcopy(BOILER_REFERENCE)
    if source.get("source_type")!="heat_pump" or source.get("equipment_profile") not in CATALOG:
        return None
    data=deepcopy(CATALOG[source["equipment_profile"]])
    settings=source.get("controller_reference",{})
    data["controller_reference"]={k:v for k,v in settings.items() if k in FIELDS and finite(v)}
    a,b=(data["controller_reference"].get(k) for k in ("T4HMIN","T4_AHS_ON"))
    data["ahs_thresholds_differ"]=finite(a) and finite(b) and abs(a-b)>1e-9
    data["curve_table_source"]="https://www.sibotherm.com/curbe-adaptare-meteo-incalzire-pompa-de-caldura-hyundai-r32/"
    data["curve_table_range_c"]=[-20,20]
    if settings.get("circulator_pwm1_verified")==1:
        data["circulator_reference"]={"model":"SHIMGE APM25-9-130 PWM1","head_max_m":9,
            "documented_pwm_points_pct":[5,13,18,24,30,37,45,54,67],
            "polarity":"lower_duty_higher_curve",
            "source":"https://kaisai.com/files/page_files/492/instrukcja-instalacyjno-serwisowa-khy-290-ehv6.pdf#page=24",
            "advisory_only":True}
    table=source.get("capacity_reference")
    if table:
        data["capacity_reference_info"]={"model":table["model"],"source":table["source"],
            "outdoor_c":table["outdoor_c"],"supply_c":table["supply_c"],
            "points":sum(v is not None for grid in table["modes"].values() for row in grid for v in row)}
    return data

def heating_flow_review(source,flows):
    """Only passed, aligned heating snapshots; published interval is a reference,
    not a diagnosis of flow switch, absolute hardware limit or adjustment target."""
    ref=reference(source)
    if ref is None or "published_flow_range_m3h" not in ref:
        return None
    lo,hi=ref["published_flow_range_m3h"]
    numbers=[v for v in flows if finite(v) and v>0]
    return {"model":ref["model"],"range_m3h":[lo,hi],"matched_slots":len(numbers),
            "below":sum(v<lo for v in numbers),"above":sum(v>hi for v in numbers),
            "within":sum(lo<=v<=hi for v in numbers),"advisory_only":True}

def declared_curve_reference(source,outdoor_c):
    """Linear clamped illustration of manually entered curve 9 points;
    not the controller output, active curve, or verified controller algorithm."""
    ref=reference(source)
    if not ref or "controller_reference" not in ref or not finite(outdoor_c):
        return None
    s=ref["controller_reference"]
    if not all(k in s for k in ("T4H1","T4H2","T1SETH1","T1SETH2")) or s["T4H1"]>=s["T4H2"] or s["T1SETH1"]<s["T1SETH2"]:
        return None
    fraction=max(0,min(1,(outdoor_c-s["T4H1"])/(s["T4H2"]-s["T4H1"])))
    return s["T1SETH1"]+fraction*(s["T1SETH2"]-s["T1SETH1"])


def selected_curve_reference(source,outdoor_c):
    ref=reference(source)
    if not ref or "controller_reference" not in ref:
        return None
    s=ref["controller_reference"]
    n=s.get("declared_curve")
    if n==9:
        return declared_curve_reference(source,outdoor_c)
    regime={0:"low",1:"high"}.get(s.get("curve_regime"))
    return factory_curve(regime,n,outdoor_c)

def controller_context(source,outdoor_c):
    """Documented configuration checks, not a reconstruction of live firmware."""
    ref=reference(source)
    if not ref or "controller_reference" not in ref:
        return None
    s=ref["controller_reference"]
    findings=[]
    if s.get("emitter_type")==2 and s.get("curve_regime")==1:
        findings.append("floor_heating_high_curve_declared")
    if s.get("water_control")==0 or s.get("room_control")==1 or s.get("external_thermostat",0)>0:
        findings.append("review_temperature_control_mode")
    if finite(outdoor_c):
        if finite(s.get("T4HMIN")) and outdoor_c<s["T4HMIN"]:
            findings.append("below_declared_heating_threshold")
        if finite(s.get("T4HMAX")) and outdoor_c>s["T4HMAX"]:
            findings.append("above_declared_heating_threshold")
        if finite(s.get("T4_AHS_ON")) and outdoor_c<=s["T4_AHS_ON"]:
            findings.append("within_declared_ahs_outdoor_condition")
    return {"findings":findings,"illustrative_curve_c":selected_curve_reference(source,outdoor_c),
            "declared_curve":s.get("declared_curve"),"advisory_only":True}
