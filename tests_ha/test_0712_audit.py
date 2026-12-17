"""Regression tests for the live-installation audit."""
from copy import deepcopy
import pytest
from custom_components.hyundai_controller.thermelyvo_engine.topology import add_item,empty_topology
from custom_components.hyundai_controller.thermelyvo_engine.thermal_scope import fingerprint,hydraulic_fingerprint,room_reference_summary
from custom_components.hyundai_controller.thermelyvo_engine.telemetry import set_binding
from custom_components.hyundai_controller.climate_context import parse_anm
from custom_components.hyundai_controller.source_inventory import configure_informational_power
from custom_components.hyundai_controller import joint_optimizer

def fixture():
    t,f=add_item(empty_topology(),"floors","Floor")
    t,z=add_item(t,"zones","Heating",operating_mode="weather",circuit_control="manual")
    t,m=add_item(t,"manifolds","Manifold",floor_id=f,zone_id=z)
    rooms=[]
    for i,area in enumerate((5,10,15)):
        t,r=add_item(t,"rooms",f"Room {i}",floor_id=f,area_m2=area,heating_target_c=22)
        rooms.append(r)
        t,_=add_item(t,"circuits",f"Loop {i}",manifold_id=m,room_id=r,position=i+1)
        t,_=add_item(t,"bindings","Temperature",room_id=r,entity_id="sensor.shared" if i<2 else "sensor.independent")
    t,p=add_item(t,"sources","Heat pump",source_type="heat_pump",zone_ids=[z])
    t["outdoor_entity_id"]="sensor.outdoor"
    return t,rooms,p,z

def test_independent_reference_and_physical_area():
    t,rooms,_,_=fixture()
    old=deepcopy(t)
    values={r:{"heating":{"temperature_c":20 if i<2 else 22,"valid_count":1,"configured_count":1,"status":"cold" if i<2 else "within"}} for i,r in enumerate(rooms)}
    result=room_reference_summary(t,values)
    assert result["valid_sources"]==2 and result["configured_rooms"]==3
    assert result["within_count"]==1 and result["target_count"]==2
    assert result["temperature_c"]==pytest.approx(21)
    assert result["basis"]=="area_weighted"
    assert t==old
    for r in t["rooms"]:r["area_m2"]=None
    assert room_reference_summary(t,values)["temperature_c"]==pytest.approx(21)
    t["bindings"][1]["offset_c"]=.5
    result=room_reference_summary(t,values)
    assert result["temperature_c"]==22 and set(result["conflicting_room_ids"])==set(rooms[:2])
    assert len(t["circuits"])==3

def test_nonthermal_changes_do_not_reset_thermal_or_hydraulic_epoch():
    t,rooms,p,_=fixture()
    old=fingerprint(t);hyd=hydraulic_fingerprint(t)
    changed=set_binding(t,"sources",p,"electrical_power","sensor.watts")
    changed=set_binding(changed,"sources",p,"electrical_energy","sensor.kwh")
    changed["sources"][0]["hub_external_meter"]={"entity_id":"sensor.kwh","activation":"new"}
    changed["sources"][0]["tariff"]=1.2
    changed["hub_climate"]={"provider":"meteo_romania","entity_id":"weather.example"}
    changed["advanced_context"]={"forecast_entity":"weather.other"}
    changed["rooms"][0]["name"]="Renamed"
    assert fingerprint(changed)==old and hydraulic_fingerprint(changed)==hyd
    changed["rooms"][0]["heating_target_c"]=21
    assert fingerprint(changed)!=old and hydraulic_fingerprint(changed)==hyd
    changed=set_binding(changed,"sources",p,"flow","sensor.new_flow")
    assert hydraulic_fingerprint(changed)!=hyd
    assert fingerprint(t)==old

def test_anm_attribute_fallback_is_not_false_zero_or_depth():
    raw={"temperature":2,"temperature_unit":"°C","humidity":40,"shortwave_radiation":0,"soil_temperature":.8,"soil_moisture":.472}
    r=parse_anm(raw,{})
    assert r["shortwave_radiation"]==0 and r["soil_temperature"]==.8 and r["soil_moisture"]==.472
    assert "soil_temperature_6cm" not in r
    r=parse_anm(raw,{"soil_temperature":("1.2","°C")})
    assert r["soil_temperature"]==1.2
    assert "soil_moisture" not in parse_anm({"soil_moisture":42},{})

async def test_manual_power_mapping_changes_no_thermal_epoch(hass):
    t,_,p,_=fixture()
    hass.states.async_set("sensor.watts","1.2",{"unit_of_measurement":"kW"})
    hass.states.async_set("sensor.heat","5000",{"unit_of_measurement":"W"})
    hass.states.async_set("sensor.energy","100",{"unit_of_measurement":"kWh"})
    t=set_binding(t,"sources",p,"thermal_power","sensor.heat")
    before=fingerprint(t);hyd=hydraulic_fingerprint(t)
    changed=configure_informational_power(hass,t,p,"sensor.watts")
    assert fingerprint(changed)==before and hydraulic_fingerprint(changed)==hyd
    assert any(b["entity_id"]=="sensor.watts" and b["role"]=="electrical_power" for b in changed["telemetry"])
    assert not any(b["entity_id"]=="sensor.watts" for b in t["telemetry"])
    with pytest.raises(ValueError):configure_informational_power(hass,t,p,"sensor.heat")
    with pytest.raises(ValueError):configure_informational_power(hass,t,p,"sensor.energy")
    assert fingerprint(configure_informational_power(hass,changed,p,None))==before

def test_joint_thermal_mode_never_uses_direct_electric_meter():
    t,_,p,z=fixture()
    t,e=add_item(t,"sources","Resistance",source_type="electric",zone_ids=[z])
    t=set_binding(t,"sources",e,"electrical_power","sensor.resistance")
    for ss,rs,zones in joint_optimizer.groups(t):
        assert not joint_optimizer.check(t,ss,rs,zones,thermal_only=True)
    assert joint_optimizer.hour(t,{},0,thermal_only=True)=={}
