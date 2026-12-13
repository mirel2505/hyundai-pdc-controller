"""Regression: flat reference does not block the rest of the manifold."""
from copy import deepcopy
from test_079_shared_balance import fixture,series
from custom_components.hyundai_controller.thermelyvo_engine.balance_advice import recommendations
from custom_components.hyundai_controller.thermelyvo_engine.curve_gate import gate
from custom_components.hyundai_controller.thermelyvo_engine.weather_history import DAY,SLOT


def case():
    t,z,rooms,loops,now,j=fixture()
    s=series(rooms,now,[19.,19.,23.,24.])
    # Identical weather across the two days, variable within each day.
    # Living is flat, the other independent references vary by >1 C.
    for k in range(now-2*DAY,now,SLOT):
        b=((k-(now-2*DAY))%DAY)//21600
        s["__outdoor__"][str(k)]=float(b)*1.1
        for r in [rooms[0],rooms[1],rooms[3]]:
            s[r][str(k)]+=float(b)*.4
    return t,z,rooms,loops,now,j,s


def test_flat_reference_warns_but_all_directions_continue():
    t,z,rooms,loops,now,j,s=case()
    original=deepcopy(s)
    a=recommendations(t,s,now,j,now-6*DAY)[z]
    assert a["status"]=="review_conditions",a
    assert a["sensor_quality"][rooms[2]]["directional_status"]=="warning"
    assert a["rooms"][rooms[0]]["direction"]=="increase"
    assert a["rooms"][rooms[1]]["direction"]=="increase"
    assert a["rooms"][rooms[3]]["direction"]=="decrease"
    assert a["rooms"][rooms[2]]["review_candidate"]["direction"]=="decrease"
    assert a["rooms"][rooms[2]]["review_candidate"]["sensor_confirmation_recommended"]
    assert a["curve_gate"]=="balance_data_required"
    assert not a.get("common_direction")
    assert a["quality_limited"] and s==original


def test_isolated_spike_excludes_only_affected_reference():
    t,z,rooms,loops,now,j,s=case()
    s[rooms[2]][str(now-DAY+SLOT*10)]=31.
    a=recommendations(t,s,now,j,now-6*DAY)[z]
    assert a["status"]=="review_conditions",a
    assert a["sensor_quality"][rooms[2]]["directional_status"]=="excluded"
    assert a["rooms"][rooms[2]]["direction"]=="observe"
    assert a["rooms"][rooms[2]]["sensor_quality_status"]=="excluded"
    assert a["rooms"][rooms[0]]["direction"]=="increase"
    assert a["rooms"][rooms[3]]["direction"]=="decrease"
    assert a["curve_gate"]=="balance_data_required"
    assert not a.get("common_direction")


def test_room_missing_data_does_not_invalidate_other_references():
    t,z,rooms,loops,now,j,s=case()
    for k in range(now-2*DAY,now-2*DAY+5*3600,SLOT):s[rooms[2]].pop(str(k))
    a=recommendations(t,s,now,j,now-6*DAY)[z]
    assert a["status"]=="review_conditions",a
    assert "insufficient_room_coverage" in a["sensor_quality"][rooms[2]]["flags"]
    assert a["rooms"][rooms[2]]["direction"]=="observe"
    assert a["rooms"][rooms[0]]["direction"]=="increase"
    assert a["rooms"][rooms[3]]["direction"]=="decrease"


def test_whole_house_gap_remains_blocked():
    t,z,rooms,loops,now,j,s=case()
    for k in range(now-4*3600,now,SLOT):
        for v in s.values():v.pop(str(k),None)
    a=recommendations(t,s,now,j,now-6*DAY)[z]
    assert a["status"]=="insufficient_data",a


def test_before_minimum_window_not_unlocked():
    t,z,rooms,loops,now,j,s=case()
    a=recommendations(t,s,now,j,now-47*3600)[z]
    assert a["status"]!="review_conditions",a
