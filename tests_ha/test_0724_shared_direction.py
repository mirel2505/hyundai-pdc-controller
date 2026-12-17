"""Shared reference directions and additional, explicitly weaker candidates."""
from copy import deepcopy
from datetime import datetime,timezone
from test_079_shared_balance import fixture,series
from test_0723_review import setup
from custom_components.hyundai_controller.thermelyvo_engine.balance_advice import recommendations
from custom_components.hyundai_controller.thermelyvo_engine.directional_candidates import review_candidates
from custom_components.hyundai_controller.thermelyvo_engine.adjustment_effect import latest_effect
from custom_components.hyundai_controller.thermelyvo_engine.weather_history import DAY,SLOT


def test_all_physical_loops_have_directions_without_duplicate_reference():
    t,z,p,g,rooms,loops,now,j,s=setup()
    before=deepcopy(s)
    a=recommendations(t,s,now,j,now-6*DAY)[z]
    assert a["status"]=="review_conditions",a
    assert a["collection_progress"]["references"]==3
    assert a["rooms"][rooms[0]]["direction"]==a["rooms"][rooms[1]]["direction"]=="increase"
    assert a["rooms"][rooms[2]]["direction"]=="decrease"
    assert a["rooms"][rooms[3]]["direction"]=="increase"
    assert {c["id"] for r in a["rooms"].values() for c in r["circuits"]}==set(loops)
    assert not any(a["rooms"][i].get("learning") for i in rooms[:2])
    assert s==before


def test_weaker_candidates_are_distinct_and_no_strong_reversal():
    rooms=[{"id":"a","target_c":22},{"id":"b","target_c":22},{"id":"c","target_c":22}]
    rows=[{"index":i,"errors":{"a":-.5,"b":.8,"c":0},"residuals":{"a":.15,"b":.7 if i<4 else .4,"c":0}} for i in range(8)]
    q=review_candidates(rows,rooms,{"a","b","c"},matched=set(range(8)))
    assert "a" not in q  # common comfort shortfall does not justify opening a relatively warm loop
    assert q["b"]["direction"]=="decrease" and q["b"]["basis"]=="relative"
    assert "c" not in q
    rows[0]["errors"]["a"]=1.
    rows[0]["residuals"]["b"]=-1.
    rows[0]["errors"]["b"]=-1.
    assert review_candidates(rows,rooms,{"a","b","c"},matched=set(range(8)))=={}
    assert review_candidates(rows,rooms,{"a","b","c"},matched={0,4})=={}


def test_group_effect_is_observation_not_individual_calibration():
    t,z,rooms,loops,now,j=fixture()
    mid=j[0]["manifold_id"];rid=rooms[1];cid=loops[1]
    at=now-4*DAY
    stamp=lambda x:datetime.fromtimestamp(x,timezone.utc).isoformat()
    first={**j[0],"timestamp":stamp(now-6*DAY),"manifold_total_lmin":5.,"total_provenance":"sum"}
    before={**first,"id":"measure","phase":"observation","timestamp":stamp(at-60)}
    flows=dict(before["flows_lmin"]);flows[cid]=1.5
    after={**first,"id":"adj","phase":"adjustment","timestamp":stamp(at),"flows_lmin":flows,
           "manifold_total_lmin":5.5,"previous_id":"measure","adjusted_circuit_ids":[cid]}
    s={"__outdoor__":{}}
    for r in rooms:s[r]={}
    for k in range(now-6*DAY,now,SLOT):
        s["__outdoor__"][str(k)]=0.
        for i,r in enumerate(rooms):
            s[r][str(k)]=19. if i<2 and k<at else 20. if i<2 else 22.
    effect=latest_effect(t,s,now,[first,before,after],now-7*DAY,z,{r:{} for r in rooms})
    assert effect["status"]=="observed_effect",effect
    assert effect["evaluation_basis"]=="shared_reference_response",effect
    assert effect["room_id"]==rid and effect["measurement_room_id"]==min(rooms[:2])
    assert effect["outcome"]=="improved",effect
