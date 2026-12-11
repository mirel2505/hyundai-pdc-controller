from copy import deepcopy
from test_079_shared_balance import fixture,series
from custom_components.hyundai_controller.thermelyvo_engine.topology import add_item
from custom_components.hyundai_controller.thermelyvo_engine.balance_advice import recommendations
from custom_components.hyundai_controller.thermelyvo_engine.primary_relative_review import source_samples,MODE_PREFIX,FLOW_PREFIX
from custom_components.hyundai_controller.thermelyvo_engine.weather_history import DAY,SLOT
from custom_components.hyundai_controller.thermelyvo_engine.hybrid_evidence import mode_key


def setup():
    t,z,rooms,loops,now,journal=fixture()
    t,p=add_item(t,"sources","Primary",source_type="heat_pump",zone_ids=[z])
    t,g=add_item(t,"sources","Backup",source_type="gas",zone_ids=[z])
    t["zones"][0].update(source_strategy="alternate",hub_primary_source_id=p)
    s=series(rooms,now,[21.,21.,23.,20.])
    outdoor=[0,1,2,3,3,4,5,3]
    for k in range(now-2*DAY,now,SLOT):s["__outdoor__"][str(k)]=outdoor[(k-(now-2*DAY))//21600]
    return t,z,p,g,rooms,loops,now,journal,s


def test_primary_without_secondary_flow_and_existing_history():
    t,z,p,g,rooms,loops,now,j,s=setup()
    before=deepcopy(s)
    a=recommendations(t,s,now,j,now-6*DAY)[z]
    assert a["status"]=="review_conditions",a
    assert a["advice_basis"]=="adaptive_relative"
    q=a["primary_review"]
    assert q["primary_source_id"]==p and q["manual_source_confirmation"] is True
    assert q["primary_heating_observed_slots"]==0 and q["primary_heating_unconfirmed_slots"]==576
    assert a["rooms"][rooms[2]]["direction"]=="decrease"
    assert a["rooms"][rooms[3]]["direction"]=="increase"
    assert all(a["rooms"][i]["direction"]=="increase" for i in rooms[:2])
    assert not a.get("common_direction")
    assert s==before


def test_gap_not_zero_or_reset_and_long_recovery():
    t,z,p,g,rooms,loops,now,j,s=setup()
    for k in range(now-2*DAY+3600,now-2*DAY+5100,SLOT):
        for row in s.values():row.pop(str(k),None)
    a=recommendations(t,s,now,j,now-6*DAY)[z]
    assert a["status"]=="review_conditions",a
    q=a["primary_review"]
    assert q["missing_slots"]==5 and q["longest_gap_minutes"]==25
    assert q["recovery_excluded_slots"]==6 and q["used_blocks_per_day"]==[3,4]
    assert a["rooms"][rooms[2]]["direction"]=="decrease"
    assert not any(str(now-2*DAY+3600) in row for row in s.values())
    for k in range(now-3600,now,SLOT):
        for row in s.values():row.pop(str(k),None)
    a=recommendations(t,s,now,j,now-6*DAY)[z]
    assert a["status"]!="review_conditions",a
    assert a["primary_review"]["reason"] in ("awaiting_recovery","insufficient_comparable_blocks")


def test_known_backup_operation_is_excluded_and_no_guess():
    t,z,p,g,rooms,loops,now,j,s=setup()
    s[MODE_PREFIX+g]={str(k):1 for k in range(now-DAY,now,SLOT)}
    a=recommendations(t,s,now,j,now-6*DAY)[z]
    assert a["status"]=="weather_not_comparable"
    assert a["primary_review"]["used_blocks_per_day"]==[4,0]
    assert not a["rooms"]
    t["zones"][0].pop("hub_primary_source_id")
    a=recommendations(t,s,now,j,now-6*DAY)[z]
    assert a["status"]=="weather_not_comparable"


def test_reversal_blocks_direction_and_source_report_is_not_isolation():
    t,z,p,g,rooms,loops,now,j,s=setup()
    for k in range(now-DAY,now-DAY+21600,SLOT):s[rooms[2]][str(k)]=18.
    a=recommendations(t,s,now,j,now-6*DAY)[z]
    assert a["rooms"].get(rooms[2],{}).get("direction") not in ("increase","decrease")
    values=source_samples(t,{p:{"status":"reported","mode":"heating"},g:{"status":"reported","mode":"off"}},
        [{"group":"sources","owner_id":p,"role":"flow","status":"reported","unit":"m³/h","value":1.5,"timestamp":now-10}],now)
    assert values[MODE_PREFIX+p]==1 and values[FLOW_PREFIX+p]==1.5
    assert values[MODE_PREFIX+g]==0 and values[FLOW_PREFIX+g]==-1
    assert mode_key(p) not in values


def test_first_baseline_is_not_an_unfinished_adjustment():
    from custom_components.hyundai_controller.thermelyvo_engine.adjustment_effect import latest_effect
    from datetime import datetime,timezone
    t,z,p,g,rooms,loops,now,j,s=setup()
    effect=latest_effect(t,s,now,j,now-6*DAY,z,{r:{} for r in rooms})
    assert effect["status"]=="no_adjustment",effect
    second={**j[0],"id":"before-real-adjustment","timestamp":datetime.fromtimestamp(now-3*DAY,timezone.utc).isoformat()}
    effect=latest_effect(t,s,now,j+[second],now-6*DAY,z,{r:{} for r in rooms})
    assert effect["status"]=="unfinished_adjustment",effect
    a=recommendations(t,s,now,j+[second],now-6*DAY)[z]
    assert all(r["direction"]=="observe" for r in a["rooms"].values()),a


def test_large_gap_reports_missing_data_without_resetting_epoch():
    t,z,p,g,rooms,loops,now,j,s=setup()
    for k in range(now-4*3600,now,SLOT):
        for row in s.values():row.pop(str(k),None)
    a=recommendations(t,s,now,j,now-6*DAY)[z]
    assert a["status"]=="insufficient_data",a
    assert a["observation_gaps"]["missing_slots"]==48
    assert a["observation_gaps"]["longest_gap_minutes"]==240
