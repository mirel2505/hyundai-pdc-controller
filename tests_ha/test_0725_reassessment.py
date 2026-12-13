"""Manual directional reassessment must not depend on isolated 72 h learning."""
from copy import deepcopy
from datetime import datetime,timezone
import pytest
from test_0723_review import setup
from test_079_shared_balance import series
from custom_components.hyundai_controller.thermelyvo_engine.balance_advice import recommendations
from custom_components.hyundai_controller.thermelyvo_engine.adjustment_effect import latest_effect
from custom_components.hyundai_controller.thermelyvo_engine.directional_reassessment import completed_reassessment
from custom_components.hyundai_controller.thermelyvo_engine.weather_history import DAY,SLOT


def adjusted_fixture(hours=48, phase="adjustment", selected=2, weather=True):
    t,z,p,g,rooms,loops,now,j,s=setup()
    at=now-hours*3600
    flows=dict(j[0]["flows_lmin"])
    for cid in loops[:selected]:flows[cid]=1.5
    after={**j[0],"id":"new-adjustment","phase":phase,
           "timestamp":datetime.fromtimestamp(at,timezone.utc).isoformat(),
           "previous_id":"base","flows_lmin":flows,
           "adjusted_circuit_ids":loops[:selected],
           "manifold_total_lmin":sum(flows.values()),"total_provenance":"sum_all_circuits"}
    if not weather:s=series(rooms,now,[21.,21.,23.,20.])
    return t,z,p,g,rooms,loops,now,j+[after],s


@pytest.mark.parametrize("hours",[48,80])
@pytest.mark.parametrize("weather",[True,False])
def test_completed_multiple_adjustments_can_be_reviewed(hours,weather):
    t,z,p,g,rooms,loops,now,j,s=adjusted_fixture(hours=hours,weather=weather)
    before=deepcopy((t,j,s))
    a=recommendations(t,s,now,j,now-6*DAY)[z]
    assert a["status"]=="review_conditions",a
    assert a["adjustment_effect"]["status"]=="multiple_or_unknown_circuits",a
    assert a["directional_reassessment"]["status"]=="manual_review",a
    assert a["adjustment_effect"]["group_pending"] is (hours==48)
    assert a["curve_gate"]=="adjustment_review_required"
    assert not a.get("common_direction")
    expected=["increase","increase","decrease","increase"]
    for rid,direction in zip(rooms,expected):
        r=a["rooms"][rid]
        assert r["direction"]=="observe",r
        assert r["review_candidate"]["direction"]==direction,r
        assert r["review_candidate"]["prior_effect_unresolved"] is True
        assert not r.get("effect_guard")
    assert {c["id"] for r in a["rooms"].values() for c in r["circuits"]}==set(loops)
    assert (t,j,s)==before


def test_before_48_hours_and_missing_data_remain_blocked():
    t,z,p,g,rooms,loops,now,j,s=adjusted_fixture(hours=47)
    a=recommendations(t,s,now,j,now-6*DAY)[z]
    assert a["status"]=="settling",a
    assert not a.get("directional_reassessment")
    t,z,p,g,rooms,loops,now,j,s=adjusted_fixture()
    for k in range(now-4*3600,now,SLOT):
        for row in s.values():row.pop(str(k),None)
    a=recommendations(t,s,now,j,now-6*DAY)[z]
    assert a["status"]=="insufficient_data",a
    assert not a.get("directional_reassessment")


def test_unfinished_unconfirmed_and_incomplete_changes_are_not_eligible():
    t,z,p,g,rooms,loops,now,j,s=adjusted_fixture()
    start=now-2*DAY
    assert completed_reassessment(t,{z},j,now-6*DAY,start,now)
    for phase in ("before","observation"):
        rows=deepcopy(j)
        rows[-1]["phase"]=phase
        assert not completed_reassessment(t,{z},rows,now-6*DAY,start,now)
        a=recommendations(t,s,now,rows,now-6*DAY)[z]
        assert not a.get("directional_reassessment")
    rows=deepcopy(j);rows[-1]["flows_lmin"].pop(loops[-1])
    assert not completed_reassessment(t,{z},rows,now-6*DAY,start,now)
    assert not completed_reassessment(t,{z},j,start+SLOT,start,now)
    assert not completed_reassessment(t,{z},j,now-6*DAY,start-SLOT,now-SLOT)


def test_single_adjustment_with_old_baseline_can_still_be_reassessed():
    t,z,p,g,rooms,loops,now,j,s=adjusted_fixture(selected=1)
    a=recommendations(t,s,now,j,now-6*DAY)[z]
    assert a["adjustment_effect"]["status"]=="invalid_reference",a
    assert a["directional_reassessment"]["status"]=="manual_review"
    assert a["rooms"][rooms[2]]["review_candidate"]["direction"]=="decrease"
