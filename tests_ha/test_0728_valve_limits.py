"""Mechanical end stops are not flow measurements or thermal interventions."""
from copy import deepcopy
import pytest
from test_079_shared_balance import fixture,series
from custom_components.hyundai_controller.thermelyvo_engine.balance_advice import recommendations
from custom_components.hyundai_controller.thermelyvo_engine.valve_limits import update_positions,full_ids
from custom_components.hyundai_controller.thermelyvo_engine.journal_store import HydraulicJournal

class Store:
    def __init__(self,data):self.data=deepcopy(data)
    async def async_load(self):return deepcopy(self.data)
    async def async_save(self,data):self.data=deepcopy(data)

def test_open_loop_retains_heat_need_but_cannot_open_more():
    t,z,rooms,loops,now,j=fixture()
    mid=j[0]["manifold_id"]
    s=series(rooms,now,[19.,19.,23.,24.])
    before=recommendations(t,s,now,j,now-6*86400)[z]
    positions=update_positions(t,mid,{},[loops[0],loops[2]])
    a=recommendations(t,s,now,j,now-6*86400,valve_positions=positions)[z]
    assert a["status"]==before["status"]=="review_conditions"
    assert a["collection_progress"]==before["collection_progress"]
    assert a["rooms"][rooms[0]]["direction"]=="increase"
    first={c["id"]:c for c in a["rooms"][rooms[0]]["circuits"]}
    assert first[loops[0]]["feasible_direction"]=="observe"
    assert not first[loops[4]].get("direction_limit")
    assert not a["rooms"][rooms[0]].get("hydraulic_limit")
    saturated=update_positions(t,mid,positions,[loops[0],loops[4],loops[2]])
    all_open=recommendations(t,s,now,j,now-6*86400,valve_positions=saturated)[z]
    assert all_open["rooms"][rooms[0]]["hydraulic_limit"]=="fully_open"
    assert a["rooms"][rooms[1]]["direction"]=="increase"
    assert not a["rooms"][rooms[1]]["circuits"][0].get("direction_limit")
    assert a["rooms"][rooms[2]]["direction"]=="decrease"
    assert a["rooms"][rooms[2]]["circuits"][0]["fully_open"]
    assert not a["rooms"][rooms[2]]["circuits"][0].get("direction_limit")

async def test_position_declaration_is_persistent_and_not_intervention():
    t,z,rooms,loops,now,j=fixture()
    mid=j[0]["manifold_id"]
    store=Store({"entries":j,"reviews":[]})
    journal=HydraulicJournal(store);await journal.async_load()
    before=deepcopy(journal.entries)
    await journal.async_set_valve_positions(t,mid,[loops[0],loops[2]],[],confirmed=True)
    assert journal.entries==before
    with pytest.raises(ValueError):
        await journal.async_set_valve_positions(t,mid,[],[],confirmed=True)
    with pytest.raises(ValueError):
        await journal.async_set_valve_positions(t,mid,["unknown"],[loops[0],loops[2]],confirmed=True)
    loaded=HydraulicJournal(store);await loaded.async_load()
    assert full_ids(t,mid,loaded.valve_positions)=={loops[0],loops[2]}
    assert loaded.entries==before
    session=await loaded.async_session_action(t,mid,"start")
    with pytest.raises(ValueError):
        await loaded.async_set_valve_positions(t,mid,[],[loops[0],loops[2]],confirmed=True)
    await loaded.async_session_action(t,mid,"ready",token=session["token"],confirmed=True)
    flows=dict(j[0]["flows_lmin"]);flows[loops[0]]=1.2;flows[loops[1]]=1.4
    with pytest.raises(ValueError,match="mark_directly_adjusted_valves"):
        await loaded.async_append(t,mid,flows,phase="adjustment",previous_id=j[0]["id"],hub_workflow=True,session_token=session["token"],source_total_m3h=1.5,adjusted_circuit_ids=[loops[1]],fully_open_ids=[loops[2]])
    new=await loaded.async_append(t,mid,flows,phase="adjustment",previous_id=j[0]["id"],hub_workflow=True,session_token=session["token"],source_total_m3h=1.5,adjusted_circuit_ids=[loops[1]],fully_open_ids=[loops[0],loops[2]])
    assert new["fully_open_circuit_ids"]==sorted([loops[0],loops[2]])
    assert new["flow_changes"][loops[0]]["direct_adjustment"] is False
    assert loaded.adjustment_session is None
    assert len(loaded.entries)==len(before)+1
