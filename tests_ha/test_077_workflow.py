"""Regression coverage for new hydraulic, climate and calendar-meter workflows."""
from datetime import datetime
from zoneinfo import ZoneInfo
from copy import deepcopy
import pytest

from custom_components.hyundai_controller import climate_context, external_meter
from custom_components.hyundai_controller.thermelyvo_engine.hydraulic_workflow import (
    current_reference, window_quality, calibrated_estimates, missing_references,
)
from custom_components.hyundai_controller.thermelyvo_engine.flow_observations import intervention_events
from custom_components.hyundai_controller.thermelyvo_engine.topology import add_item, empty_topology
from custom_components.hyundai_controller import thermelyvo_bridge as bridge
from homeassistant.setup import async_setup_component
from pytest_homeassistant.common import MockConfigEntry


def topology():
    return {"circuits":[{"id":"a","manifold_id":"m"},{"id":"b","manifold_id":"m"}],
            "manifolds":[{"id":"m","zone_id":"z"}],
            "zones":[{"id":"z","circuit_control":"manual"}],
            "sources":[{"id":"p","zone_ids":["z"]}],
            "telemetry":[{"group":"sources","owner_id":"p","role":"flow","entity_id":"sensor.pump_flow"}]}


def reading(i, flow, a, b, phase="observation", **kwargs):
    return {"id":str(i),"timestamp":f"2026-02-{10+i:02d}T12:00:00+02:00","manifold_id":"m","phase":phase,
            "flows_lmin":{"a":a,"b":b},"source_total_m3h":flow,
            "context":{"source_flow":{"entity_id":"sensor.pump_flow","topology_signature":"same",
                       "window":{"status":"stable"},"unchanged_valves":phase=="observation"}},**kwargs}


def test_hydraulic_windows():
    assert window_quality([(0,1.5),(10,1.49),(20,1.51)],0,20)["status"]=="stable"
    assert window_quality([(0,1.5),(10,.9),(20,1.5)],0,20)["status"]=="unstable"
    assert window_quality([(0,1.5),(10,None),(20,1.5)],0,20)["status"]=="missing_flow"
    assert window_quality([(0,1.5),(10,1.5),(30,1.5)],0,30)["status"]=="missing_samples"
    assert window_quality([(0,1.5),(5,1.5),(10,1.5)],0,10)["status"]=="insufficient_window"


def test_hydraulic_calibration_reference_and_no_extrapolation():
    t=topology()
    rows=[reading(1,1.0,.6,.7,"before"),reading(2,1.5,1,1.1),reading(3,2,1.2,1.4)]
    assert missing_references(t,{"z"},[])==["m"]
    assert missing_references(t,{"z"},rows)==[]
    assert current_reference(t,"m",rows)["id"]=="3"
    assert [r["phase"] for r in intervention_events(rows)]==["before"]
    assert calibrated_estimates(t,"m",rows[:1],1.2)["status"]=="calibration_required"
    model=calibrated_estimates(t,"m",rows,1.25)
    assert model["status"]=="observational_interpolation"
    assert model["estimated_lmin"]==pytest.approx({"a":.8,"b":.9})
    assert calibrated_estimates(t,"m",rows,2.1)["status"]=="outside_observed_domain"
    t["sources"].append({"id":"boiler","zone_ids":["z"]})
    assert calibrated_estimates(t,"m",rows,1.25)["status"]=="hydraulic_boundary_unknown"
    t["sources"].pop()
    t["zones"][0]["circuit_control"]="automatic"
    assert calibrated_estimates(t,"m",rows,1.25)["status"]=="variable_distribution"
    t["zones"][0]["circuit_control"]="manual"
    changed=reading(4,1.5,.9,1.2,"adjustment")
    assert calibrated_estimates(t,"m",rows+[changed],1.25)["status"]=="calibration_required"
    changed["flows_lmin"].pop("b")
    assert current_reference(t,"m",rows+[changed]) is None


def stamp(s):
    return datetime.fromisoformat(s).timestamp()


def test_meter_partial_calendar_periods_reset_and_boundaries():
    tz=ZoneInfo("Europe/Bucharest")
    row={}
    rate={"price":1.2,"currency":"RON"}
    def observe(when,index,unit="kWh"):
        t=stamp(when)
        external_meter.advance(row,{"entity_id":"sensor.meter","stamp":t,"value":index,"unit":unit},t,tz,rate)
    observe("2026-02-12T12:00:00+02:00",100)
    assert row["days"]=={} and row["initial_index_kwh"]==100
    observe("2026-02-12T12:00:30+02:00",100.1)
    assert row["days"]["2026-02-12"]["kwh"]==pytest.approx(.1)
    observe("2026-02-12T23:59:50+02:00",111)
    observe("2026-02-13T00:00:20+02:00",111.2)
    assert row["discontinuities"]==1
    assert row["boundary_intervals"]["2026-02-12|2026-02-13"]["kwh"]==pytest.approx(.2)
    observe("2026-02-13T00:00:50+02:00",111.3)
    observe("2026-02-13T00:01:20+02:00",0)
    observe("2026-02-13T00:01:50+02:00",.1)
    assert row["discontinuities"]==2
    days=external_meter.group_days(row["days"],"daily",row["boundary_intervals"])
    assert days[0]["kwh"]==pytest.approx(.1)
    assert days[0]["unallocated_boundary_kwh"]==pytest.approx(.2)
    assert days[1]["kwh"]==pytest.approx(.2)
    month=external_meter.group_days(row["days"],"monthly",row["boundary_intervals"])[0]
    assert month["period"]=="2026-02-01"
    assert month["kwh"]==pytest.approx(.5)
    assert month["costs"]["RON"]==pytest.approx(.6)
    assert month["unallocated_boundary_kwh"]==0
    # Replaying the same HA report must not count twice.
    before=deepcopy(row)
    observe("2026-02-13T00:01:50+02:00",.1)
    assert row==before


def test_meter_month_boundary_does_not_invent_split():
    tz=ZoneInfo("Europe/Bucharest")
    row={}
    for s,k in [("2026-02-28T23:59:45+02:00",500),("2026-03-01T00:00:15+02:00",500.3)]:
        t=stamp(s)
        external_meter.advance(row,{"entity_id":"sensor.meter","stamp":t,"value":k,"unit":"kWh"},t,tz,None)
    month=external_meter.group_days(row["days"],"monthly",row["boundary_intervals"])
    assert [r["period"] for r in month]==["2026-02-01","2026-03-01"]
    assert all(r["kwh"]==0 and r["unallocated_boundary_kwh"]==pytest.approx(.3) for r in month)
    assert external_meter.group_days(row["days"],"annual",row["boundary_intervals"])[0]["kwh"]==pytest.approx(.3)


def test_climate_parsing_and_no_future_leakage():
    now=stamp("2026-02-12T12:30:00+00:00")
    hour=int(now)//3600*3600
    payload={"hourly":{"time":[hour,hour+3600],"temperature_2m":[2,4],"relative_humidity_2m":[85,101],"soil_temperature_6cm":[5,6],"wind_speed_10m":[7,8]},
             "hourly_units":{"temperature_2m":"°C","relative_humidity_2m":"%","soil_temperature_6cm":"°C","wind_speed_10m":"km/h"}}
    r=climate_context.parse(payload,now,"weather")
    assert r["modeled"]=={"temperature_2m":2,"relative_humidity_2m":85,"soil_temperature_6cm":5}
    assert r["forecast"]["points"]=={str(hour+3600):4}
    assert r["valid_at"]==hour and r["received_at"]==now
    assert r["model_run_at"] is None
    assert climate_context.capture_hour([{"hub_climate":r}],hour)["modeled"]==r["modeled"]
    assert climate_context.capture_hour([{"hub_climate":r}],hour-3600) is None


async def test_real_embedded_journal_reference_and_calibration(hass,hass_ws_client,enable_custom_integrations):
    from custom_components.hyundai_controller.thermelyvo_engine.embedded_entry import EntryView, update_options
    t,floor=add_item(empty_topology(),"floors","Floor")
    t,zone=add_item(t,"zones","Zone")
    t,room=add_item(t,"rooms","Room",floor_id=floor,heating_target_c=22)
    t,mid=add_item(t,"manifolds","Manifold",floor_id=floor,zone_id=zone)
    t,a=add_item(t,"circuits","Loop 1",manifold_id=mid,room_id=room,position=1)
    t,b=add_item(t,"circuits","Loop 2",manifold_id=mid,room_id=room,position=2)
    owner=MockConfigEntry(domain="hyundai_controller",title="Termic Hub",data={"prefix":"test"},options={"learning":False})
    owner.add_to_hass(hass)
    assert await async_setup_component(hass,"hyundai_controller",{})
    await hass.async_block_till_done()
    view=EntryView(hass,owner.entry_id)
    update_options(hass,view,options={**view.options,"topology":t})
    client=await hass_ws_client(hass)
    seq=0
    async def call(typ,success=True,**kw):
        nonlocal seq
        seq+=1
        await client.send_json({"id":seq,"type":"hyundai_controller_thermelyvo/"+typ,**kw})
        out=await client.receive_json()
        assert out["success"] is success,out
        return out.get("result")
    async def save(phase,readings,success=True,**kw):
        return await call("journal_append",success,entry_id=view.entry_id,manifold_id=mid,phase=phase,readings=readings,hub_workflow=True,**kw)
    await save("observation",{a:1,b:1},False,unchanged_valves=True)
    await save("before",{a:1},False)
    first=await save("before",{a:1,b:1},source_total_m3h=1.5)
    await save("before",{a:1,b:1},False)
    await save("observation",{a:.8,b:.9},False)
    obs=await save("observation",{a:.8,b:.9},source_total_m3h=1.2,unchanged_valves=True)
    await save("adjustment",{a:.9,b:.8},False,previous_id=first["id"],adjusted_circuit_ids=[a])
    new=await save("adjustment",{a:.9,b:.8},previous_id=obs["id"],adjusted_circuit_ids=[a],source_total_m3h=1.2)
    overview=(await call("overview"))[0]
    assert overview["hub_hydraulic"][mid]["reference"]["id"]==new["id"]
    assert overview["hub_hydraulic"][mid]["model"]["status"]=="calibration_required"
    async def session(action,success=True,**kw):
        return await call("adjustment_session",success,entry_id=view.entry_id,manifold_id=mid,action=action,**kw)
    n=len(overview["journal"])
    await session("continue",False)
    ack=await session("continue",confirmed=True)
    assert ack["session"] is None and mid in ack["unchanged_at"]
    started=(await session("start"))["session"]
    token=started["token"]
    assert started["stage"]=="adjusting" and started["reference_id"]==new["id"]
    assert len((await call("overview"))[0]["journal"])==n
    await save("adjustment",{a:1.1,b:.7},False,previous_id=new["id"],adjusted_circuit_ids=[a],session_token=token,source_total_m3h=1.5)
    await session("cancel",False,token=token)
    await session("cancel",token=token,confirmed=True)
    assert len((await call("overview"))[0]["journal"])==n
    started=(await session("start"))["session"]
    token=started["token"]
    assert await hass.config_entries.async_reload(owner.entry_id)
    await hass.async_block_till_done()
    overview=(await call("overview"))[0]
    assert overview["adjustment_session"]["token"]==token
    assert len(overview["journal"])==n
    await session("ready",token=token,confirmed=True)
    await save("adjustment",{a:1.1},False,previous_id=new["id"],adjusted_circuit_ids=[a],session_token=token,source_total_m3h=1.5)
    await save("adjustment",{a:1.1,b:.7},False,previous_id=new["id"],adjusted_circuit_ids=[a],session_token=token)
    new=await save("adjustment",{a:1.1,b:.7},previous_id=new["id"],adjusted_circuit_ids=[a],session_token=token,source_total_m3h=1.5)
    assert new["context"]["adjustment_session"]["token"]==token
    assert new["adjusted_circuit_ids"]==[a] and new["flows_lmin"]=={a:1.1,b:.7}
    await save("adjustment",{a:1.1,b:.7},False,previous_id=new["id"],adjusted_circuit_ids=[a],session_token=token,source_total_m3h=1.5)
    overview=(await call("overview"))[0]
    assert overview["adjustment_session"] is None and len(overview["journal"])==n+1
    assert await hass.config_entries.async_reload(owner.entry_id)
    await hass.async_block_till_done()
    overview=(await call("overview"))[0]
    assert overview["hub_hydraulic"][mid]["reference"]["id"]==new["id"]
    await hass.config_entries.async_unload(owner.entry_id)
    await hass.async_block_till_done()


def test_climate_features_selected_on_validation_not_test():
    from custom_components.hyundai_controller.thermelyvo_engine.climate_features import context, select
    from custom_components.hyundai_controller.thermelyvo_engine.forecast_model import _fit, predict
    rows=[]; reports={}
    for i in range(181):
        t=i*3600
        radiation=100+(i%10)*80
        y=(radiation-460)/800
        x=[0.,0.,0.]
        rows.append((t,x,y,0.))
        reports[t]={"start":t,"hub_climate":{"status":"modeled","identity":"weather-a",
            "received_at":t+300,"valid_at":t,"modeled":{"shortwave_radiation":radiation,"cloud_cover":50}}}
    train,validation,test=rows[:100],rows[100:140],rows[140:180]
    base=_fit(train)
    chosen=select(reports,train,validation,test,rows[-1][0],rows[-1][1],base,_fit,predict)
    assert chosen and chosen["group"]=="solar_cloud"
    assert chosen["test"]["mae_c"]<chosen["test"]["baseline_mae_c"]*.95
    # Holdout shift must reject the selected model, not search for another one.
    opposite=[(t,x,-y,trend) for t,x,y,trend in test]
    assert select(reports,train,validation,opposite,rows[-1][0],rows[-1][1],base,_fit,predict) is None
    latest=reports[rows[-1][0]]
    latest["hub_climate"]["received_at"]=latest["start"]+3601
    assert context(latest,"solar_cloud") is None
    assert select(reports,train,validation,test,rows[-1][0],rows[-1][1],base,_fit,predict) is None


async def test_external_meter_mapping_replacement_and_persistence(hass,hass_ws_client,enable_custom_integrations):
    owner=MockConfigEntry(domain="hyundai_controller",title="Termic Hub",data={"prefix":"test"},options={"learning":False})
    owner.add_to_hass(hass)
    hass.states.async_set("sensor.external_one","500",{"unit_of_measurement":"kWh","state_class":"total_increasing"})
    hass.states.async_set("sensor.external_two","16000",{"unit_of_measurement":"Wh","state_class":"total_increasing"})
    hass.states.async_set("sensor.instant_power","1000",{"unit_of_measurement":"W","state_class":"measurement"})
    assert await async_setup_component(hass,"hyundai_controller",{})
    await hass.async_block_till_done()
    client=await hass_ws_client(hass)
    seq=0
    async def call(typ,success=True,**kw):
        nonlocal seq
        seq+=1
        await client.send_json({"id":seq,"type":"hyundai_controller/"+typ,"entry_id":owner.entry_id,**kw})
        out=await client.receive_json()
        assert out["success"] is success,out
        return out.get("result")
    inv=await call("source_inventory")
    inv=await call("source_save",revision=inv["revision"],payload={"name":"Test source","source_type":"heat_pump","profile":"generic"})
    sid=next(s["id"] for s in inv["sources"] if s["name"]=="Test source")
    inv=await call("source_save",revision=inv["revision"],payload={"name":"Second source","source_type":"electric","profile":"generic"})
    other=next(s["id"] for s in inv["sources"] if s["name"]=="Second source")
    async def mapping(source_id,entity,success=True):
        return await call("source_save",success,revision=inv["revision"],payload={"external_meter":{"source_id":source_id,"entity_id":entity}})
    await mapping(sid,"sensor.instant_power",False)
    inv=await mapping(sid,"sensor.external_one")
    assert inv["external_meters"][sid]["initial_index_kwh"]==500
    assert inv["external_meters"][sid]["history"]["daily"]==[]
    await mapping(other,"sensor.external_one",False)
    old=next(s["hub_external_meter"]["activation"] for s in inv["sources"] if s["id"]==sid)
    inv=await mapping(sid,"sensor.external_two")
    assert inv["external_meters"][sid]["initial_index_kwh"]==16
    assert inv["external_meters"]["archive:"+old]["archived"]
    assert inv["external_meters"]["archive:"+old]["entity_id"]=="sensor.external_one"
    assert await hass.config_entries.async_reload(owner.entry_id)
    await hass.async_block_till_done()
    inv=await call("source_inventory")
    assert inv["external_meters"][sid]["initial_index_kwh"]==16
    assert inv["external_meters"]["archive:"+old]["initial_index_kwh"]==500
    await hass.config_entries.async_unload(owner.entry_id)
    await hass.async_block_till_done()


async def test_meteo_romania_requires_explicit_entity(hass):
    from homeassistant.helpers import entity_registry as er
    registry=er.async_get(hass)
    a=registry.async_get_or_create("weather","meteo_romania","city-a",suggested_object_id="city_a")
    b=registry.async_get_or_create("weather","meteo_romania","city-b",suggested_object_id="city_b")
    other=registry.async_get_or_create("weather","other_provider","city-c",suggested_object_id="city_c")
    t={"rooms":[]}
    cfg=climate_context.configure(hass,t,{"enabled":True,"entity_id":b.entity_id})
    assert t=={"rooms":[]}
    assert cfg["hub_climate"]=={"provider":"meteo_romania","entity_id":b.entity_id}
    assert climate_context.forecast_identity(cfg).startswith("meteo_romania:")
    assert {r["entity_id"] for r in climate_context.weather_options(hass)}=={a.entity_id,b.entity_id}
    assert climate_context.configure(hass,cfg,{"enabled":False})==t
    with pytest.raises(ValueError):
        climate_context.configure(hass,t,{"enabled":True,"entity_id":other.entity_id})
    with pytest.raises(ValueError):
        climate_context.configure(hass,t,{"enabled":True})
    legacy={"hub_climate":{"provider":"open_meteo","latitude":45,"longitude":26}}
    assert await climate_context.fetch(hass,legacy) is None
    hass.states.async_set(b.entity_id,"sunny",{"temperature":0.8,"temperature_unit":"°C","humidity":45,
        "wind_speed":21.9,"wind_speed_unit":"km/h","wind_bearing":311,"supported_features":1,
        "friendly_name":"Meteo România - City B"})
    from homeassistant.util import dt as dt_util
    now=dt_util.utcnow().timestamp()
    row=climate_context.current(hass,cfg,now)
    assert row["location_name"]=="Meteo România - City B"
    assert row["entity_id"]==b.entity_id and row["status"]=="modeled"
    assert row["modeled"]["wind_speed_10m"]==pytest.approx(21.9/3.6)
    assert row["modeled"]["dew_point_2m"]<0
    assert row["hourly_supported"] is False
    assert (await climate_context.fetch(hass,cfg))["forecast"]["points"]=={}
    assert climate_context.current(hass,cfg,now+7201)["status"]=="unavailable"

def test_anm_optional_fields_do_not_invent_depth_or_units():
    row=climate_context.parse_anm({"temperature":32,"temperature_unit":"°F","humidity":100,
        "wind_speed":2,"wind_speed_unit":"unknown"},
        {"soil_temperature":("5","°C"),"soil_moisture":("0.472","m³/m³"),"shortwave_radiation":("0","W/m²")})
    assert row["temperature_2m"]==pytest.approx(0)
    assert row["dew_point_2m"]==pytest.approx(0)
    assert row["soil_temperature"]==5 and row["soil_moisture"]==pytest.approx(.472)
    assert row["shortwave_radiation"]==0 and "soil_temperature_6cm" not in row and "wind_speed_10m" not in row
