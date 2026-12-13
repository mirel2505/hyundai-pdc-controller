from test_079_shared_balance import fixture,series
from custom_components.hyundai_controller.thermelyvo_engine.balance_advice import recommendations
from custom_components.hyundai_controller.thermelyvo_engine.curve_gate import gate
from custom_components.hyundai_controller.thermelyvo_engine.weather_history import DAY,SLOT
import pytest

def test_common_temperature_is_measured_not_comfort_target():
    t,z,rooms,loops,now,j=fixture()
    s=series(rooms,now,[20.,20.,20.8,20.4])
    a=recommendations(t,s,now,j,now-6*DAY)[z]
    q=a["balance_reference"]
    assert q["reference_c"]==pytest.approx(20.4)
    assert q["comfort_target_c"]==22
    assert q["references"]==3 and q["within_count"]==3
    assert q["lower_c"]==pytest.approx(19.9) and q["upper_c"]==pytest.approx(20.9)
    assert q["status"]=="balanced" and a["common_supply_direction"]=="raise"
    assert not any(r["direction"] in ("increase","decrease") for r in a["rooms"].values())

def test_uneven_house_does_not_change_supply_and_reference_moves():
    t,z,rooms,loops,now,j=fixture()
    s=series(rooms,now,[19.,19.,23.,22.])
    a=recommendations(t,s,now,j,now-6*DAY)[z]
    q=a["balance_reference"]
    assert q["reference_c"]==pytest.approx(64/3)
    assert q["status"]=="balancing" and not a.get("common_supply_direction")
    assert a["rooms"][rooms[0]]["balance_reference_delta_c"]==pytest.approx(19-64/3)
    assert a["rooms"][rooms[1]]["balance_reference_delta_c"]==pytest.approx(19-64/3)

def test_mean_inside_band_is_not_proof_of_persistent_balance():
    t,z,rooms,loops,now,j=fixture()
    s=series(rooms,now,[20.,20.,20.,20.])
    for k in range(now-3600,now,SLOT):s[rooms[2]][str(k)]=21.5
    a=recommendations(t,s,now,j,now-6*DAY)[z]
    assert a["balance_reference"]["status"]=="within_band"
    assert not a.get("common_supply_direction")

def test_persistent_equilibrium_with_mean_near_target_does_not_adjust_valves():
    t,z,rooms,loops,now,j=fixture()
    s=series(rooms,now,[21.6,21.6,22.4,22.0])
    a=recommendations(t,s,now,j,now-6*DAY)[z]
    assert a["balance_reference"]["status"]=="balanced",a
    assert a["curve_gate"]=="common_not_persistent"
    assert not a.get("common_supply_direction")
    assert not any(r["direction"] in ("increase","decrease") for r in a["rooms"].values())
    assert not any(r.get("review_candidate") for r in a["rooms"].values())
