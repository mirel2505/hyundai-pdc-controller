import pytest
from custom_components.hyundai_controller.thermelyvo_engine.balance_advice import collection_progress
from custom_components.hyundai_controller.thermelyvo_engine.live_diagnostics import hydraulic_alignment,source_metrics

def test_clock_later_configuration_and_real_aligned_slots():
    rooms=[{"id":"a"},{"id":"b"}]
    series={"a":{"900":22,"1200":21,"1500":22},"b":{"900":21,"1500":22},"__outdoor__":{"900":0,"1200":0,"1500":0}}
    p=collection_progress(series,rooms,1800,601.2,0)
    assert p["start"]==900 and p["earliest_review_at"]==900+172800
    assert p["observed_slots"]==2 and p["elapsed_slots"]==3
    assert p["required_slots"]==576 and p["missing_elapsed_slots"]==1
    assert p["fraction"]==pytest.approx(2/576)
    assert p["elapsed_coverage"]==pytest.approx(2/3)
    assert collection_progress(series,rooms,1800,None,0) is None

def test_window_uses_latest_intervention_and_rolls():
    p=collection_progress({},[{"id":"a"}],1800,0,900.1)
    assert p["start"]==1200 and p["earliest_review_at"]==174000
    assert p["observed_slots"]==0 and p["elapsed_slots"]==2
    p=collection_progress({},[{"id":"a"}],200000,0,0)
    assert p["elapsed_slots"]==576 and p["missing_elapsed_slots"]==576

def test_hydraulic_age_and_skew_not_relaxed():
    def row(value,stamp):return {"status":"reported","value":value,"timestamp":stamp}
    samples={"supply_temperature":row(35,999),"return_temperature":row(30,400),"flow":row(1.5,995)}
    p=hydraulic_alignment(samples,1000)
    assert p["temperature_pair"]["status"]=="not_synchronized"
    assert p["heat_triplet"]["skew_seconds"]==599
    assert source_metrics({},samples,1000)["delta_t_c"] is None
    samples["return_temperature"]=row(30,700)
    assert hydraulic_alignment(samples,1000)["heat_triplet"]["status"]=="aligned"
    samples["flow"]=row(1.5,99)
    p=hydraulic_alignment(samples,1000)
    assert p["temperature_pair"]["status"]=="aligned"
    assert p["heat_triplet"]["status"]=="missing_or_stale"
    assert p["heat_triplet"]["unusable_roles"]==["flow"]
