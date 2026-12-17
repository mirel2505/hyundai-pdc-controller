"""Shared sensors must not stop balancing other rooms or double-count evidence."""
from copy import deepcopy
from datetime import datetime,timezone
from custom_components.hyundai_controller.thermelyvo_engine.topology import add_item,empty_topology
from custom_components.hyundai_controller.thermelyvo_engine.shared_thermal_groups import project
from custom_components.hyundai_controller.thermelyvo_engine.balance_advice import recommendations
from custom_components.hyundai_controller.thermelyvo_engine.curve_gate import gate
from custom_components.hyundai_controller.thermelyvo_engine.thermal_review import zone_weather
from custom_components.hyundai_controller.thermelyvo_engine.weather_history import DAY,SLOT


def fixture():
    t,f=add_item(empty_topology(),"floors","Floor")
    t,z=add_item(t,"zones","Heating",operating_mode="weather",circuit_control="manual")
    t,m=add_item(t,"manifolds","Manifold",floor_id=f,zone_id=z)
    rooms=[];loops=[]
    for i,name in enumerate(("Vestibul","Dressing","Living","Bedroom")):
        t,r=add_item(t,"rooms",name,floor_id=f,heating_target_c=22)
        rooms.append(r)
        t,c=add_item(t,"circuits",name,manifold_id=m,room_id=r,position=i+1)
        loops.append(c)
        t,_=add_item(t,"bindings",name,room_id=r,entity_id="sensor.shared" if i<2 else "sensor.room"+str(i))
    # Vestibul has two independent loops; Dressing has one.
    t,extra=add_item(t,"circuits","Vestibul 2",manifold_id=m,room_id=rooms[0],position=5)
    loops.append(extra)
    t["outdoor_entity_id"]="sensor.outdoor"
    now=20*DAY
    journal=[{"id":"base","manifold_id":m,"phase":"before","timestamp":datetime.fromtimestamp(now-5*DAY,timezone.utc).isoformat(),"flows_lmin":{c:1.0 for c in loops}}]
    return t,z,rooms,loops,now,journal


def series(rooms,now,temps):
    slots=range(now-2*DAY,now,SLOT)
    return {"__outdoor__":{str(k):0.0 for k in slots},
            **{r:{str(k):v for k in slots} for r,v in zip(rooms,temps)}}


def test_group_projection_and_direction():
    t,z,rooms,loops,now,journal=fixture()
    old=deepcopy(t)
    s=series(rooms,now,[19.,19.,23.,22.])
    projected,observations,groups=project(t,s)
    rep=min(rooms[:2])
    assert groups=={rep:sorted(rooms[:2])}
    assert projected is t and projected==old
    assert len(projected["rooms"])==4 and len(projected["circuits"])==5
    assert t==old and len(s)==5
    assert len(observations)==5
    advice=recommendations(t,s,now,journal,now-6*DAY)[z]
    assert advice["status"]=="review_conditions",advice
    for rid,expected in [(rooms[0],{loops[0],loops[4]}),(rooms[1],{loops[1]})]:
        assert advice["rooms"][rid]["direction"]=="increase",advice
        assert advice["rooms"][rid]["hydraulic_status"]=="shared_reference_direction"
        assert set(c["id"] for c in advice["rooms"][rid]["circuits"])==expected
        assert not advice["rooms"][rid].get("learning")
    assert advice["rooms"][rooms[2]]["direction"]=="decrease"
    assert len(advice["rooms"])==4
    assert advice["rooms"][rep]["shared_room_ids"]==sorted(rooms[:2])
    assert advice.get("common_direction") is None


def test_balanced_references_allow_supply_advice_and_weather():
    t,z,rooms,loops,now,journal=fixture()
    s=series(rooms,now,[21.,21.,21.,21.])
    assert gate(t,s,journal,z,now,now-6*DAY)[0:2]==("eligible",-1)
    advice=recommendations(t,s,now,journal,now-6*DAY)[z]
    assert advice["common_supply_direction"]=="raise"
    assert advice["balance_hours"]==24
    assert zone_weather(t,s,now,now-6*DAY)[z]
    # Contradictory old samples must not masquerade as a shared measurement.
    s[rooms[1]]={k:19.0 for k in s[rooms[1]]}
    assert gate(t,s,journal,z,now,now-6*DAY)[0]=="balance_data_required"


def test_different_targets_and_partial_sensor_overlap_are_not_equivalent():
    t,z,rooms,loops,now,journal=fixture()
    s=series(rooms,now,[21.,21.,21.,21.])
    t["rooms"][1]["heating_target_c"]=23
    assert project(t,s)[2]=={}
    assert recommendations(t,s,now,journal,now-6*DAY)[z]["status"]=="shared_reference_incompatible"
    t["rooms"][1]["heating_target_c"]=22
    t,_=add_item(t,"bindings","Additional",room_id=rooms[1],entity_id="sensor.other")
    assert project(t,s)[2]=={}


def test_shared_sensor_does_not_change_physical_membership_or_effect_attribution():
    from custom_components.hyundai_controller.thermelyvo_engine.adjustment_effect import latest_effect
    from custom_components.hyundai_controller.thermelyvo_engine.curve_gate import group_inputs
    t,z,rooms,loops,now,journal=fixture()
    old=deepcopy(t)
    s=series(rooms,now,[19.,19.,23.,22.])
    refs,_=group_inputs(t,z,journal)
    assert len(refs)==3
    assert t==old
    for rid,cid in [(rooms[0],loops[4]),(rooms[1],loops[1])]:
        after={"id":"adj","manifold_id":journal[0]["manifold_id"],"phase":"adjustment",
               "timestamp":datetime.fromtimestamp(now-4*DAY,timezone.utc).isoformat(),
               "adjusted_circuit_ids":[cid],"previous_id":"base",
               "flows_lmin":{c:1.0 for c in loops}}
        effect=latest_effect(t,s,now,journal+[after],now-6*DAY,z,{r:{} for r in rooms})
        assert effect["status"]=="invalid_reference",effect
        assert effect["room_id"]==rid and effect["circuit_id"]==cid
        assert effect["measurement_room_id"]==min(rooms[:2])
        assert effect["shared_room_ids"]==sorted(rooms[:2])
    assert t==old
