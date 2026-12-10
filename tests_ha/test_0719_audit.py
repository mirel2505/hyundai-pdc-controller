from copy import deepcopy
from unittest.mock import AsyncMock
from datetime import datetime, timezone
from types import SimpleNamespace
import pytest

from custom_components.hyundai_controller.thermelyvo_engine.epoch_audit import next_audit, public_summary
from custom_components.hyundai_controller.thermelyvo_engine.thermal_scope import fingerprint
from custom_components.hyundai_controller.thermelyvo_engine.history_persistence import save_sample
from custom_components.hyundai_controller.thermelyvo_engine.telemetry_reader import read_telemetry
from custom_components.hyundai_controller.thermelyvo_engine.live_diagnostics import hydraulic_alignment
from test_0712_audit import fixture


def test_audit_adopts_same_epoch_and_tracks_only_observed_changes():
    t, _, _, _ = fixture()
    old = fingerprint(t)
    baseline = next_audit({}, old, 300, t, 600)
    assert baseline["transitions"] == []
    cosmetic = deepcopy(t)
    cosmetic["rooms"][0]["name"] = "Renamed"
    cosmetic["sources"][0]["tariff"] = 2
    assert next_audit(baseline, old, 300, cosmetic, 900) == baseline
    changed = deepcopy(t)
    changed["rooms"][0]["heating_target_c"] = 21
    audit = next_audit(baseline, old, 300, changed, 900)
    event = public_summary(audit)["last_transition"]
    assert event["reason"] == "thermal_configuration_changed"
    assert event["changed_fields"] == ["rooms", "rooms.heating_target_c"]
    assert event["hydraulic_identity_changed"] is False
    assert event["observed_at"] == 900 and event["sample_revision"] == 1
    assert next_audit(audit, fingerprint(changed), 900, changed, 1200) == audit
    unknown = next_audit({}, old, 300, changed, 900)
    assert unknown["transitions"][-1]["reason"] == "previous_fields_unknown"
    assert unknown["transitions"][-1]["changed_fields"] == []
    assert unknown["transitions"][-1]["hydraulic_identity_changed"] is None


async def test_epoch_audit_and_history_saved_atomically_without_reset():
    t, _, _, _ = fixture()
    old = fingerprint(t)
    audit = next_audit({}, old, 300, t, 600)
    store = AsyncMock()
    result = await save_sample(store, {"a":{"300":21}}, old, 300, old, 600, {"a":22}, configuration_audit=audit)
    assert result["configuration_since"] == 300
    assert result["rooms"]["a"]["300"] == 21
    assert result["configuration_audit"] == audit
    store.async_save.assert_awaited_once_with(result)
    store.async_save.side_effect = OSError("test")
    before = deepcopy(result)
    with pytest.raises(OSError):
        await save_sample(store, result["rooms"], old, 300, old, 900, {"a":23}, configuration_audit=audit)
    assert result == before


def test_one_snapshot_per_entity_and_distinct_hydraulic_status():
    now = datetime.fromtimestamp(1000, timezone.utc)
    def state(value, unit, stamp):
        return SimpleNamespace(state=value, attributes={"unit_of_measurement":unit},
            last_reported=datetime.fromtimestamp(stamp,timezone.utc))
    states = {"sensor.supply":state("35","°C",990), "sensor.return":state("30","°C",99),
              "sensor.bad":state("no","m³/h",990)}
    calls = []
    def get(entity):
        calls.append(entity)
        return states.get(entity)
    topology = {"telemetry":[dict(group="sources",owner_id="p",role=role,entity_id=entity) for role,entity in (
        ("supply_temperature","sensor.supply"),("return_temperature","sensor.return"),
        ("flow","sensor.bad"),("target_supply_temperature","sensor.supply"),("pressure","sensor.absent"))]}
    rows = read_telemetry(SimpleNamespace(states=SimpleNamespace(get=get)),topology,now=now)
    assert calls.count("sensor.supply") == 1
    data = {r["role"]:r for r in rows}
    assert data["supply_temperature"]["age_seconds"] == 10
    assert data["supply_temperature"]["report_basis"] == "ha_last_reported"
    assert data["pressure"]["availability_reason"] == "missing"
    alignment = hydraulic_alignment(data,1000)
    assert alignment["role_status"] == {"supply_temperature":"reported","return_temperature":"stale","flow":"invalid"}
    assert alignment["heat_triplet"]["status"] == "missing_or_stale"
    assert hydraulic_alignment({},1000)["role_status"]["flow"] == "unmapped"


def test_age_restriction_matches_strict_read_without_second_read():
    from custom_components.hyundai_controller.thermelyvo_engine.telemetry_reader import restrict_age
    rows=[{"status":"reported","value":35,"age_seconds":901},
          {"status":"reported","value":0,"age_seconds":900},
          {"status":"invalid","value":None,"age_seconds":1000},
          {"status":"unavailable","value":None,"age_seconds":None}]
    old=deepcopy(rows)
    strict=restrict_age(rows)
    assert [r["status"] for r in strict]==["stale","reported","stale","unavailable"]
    assert [r["value"] for r in strict]==[None,0,None,None]
    assert rows==old


def test_paired_informational_power_never_combines_meter_identities():
    from custom_components.hyundai_controller.thermelyvo_engine.thermal_response import observed_hour
    t, _, p, _ = fixture()
    t["sources"][0]["power_boundary_confirmed"]=True
    t["sources"][0]["mode_binding"]={"entity_id":"sensor.mode","mapping":{"heat":"heating","defrost":"defrost"}}
    t["telemetry"]=[{"group":"sources","owner_id":p,"role":role,"entity_id":entity}
        for role,entity in (("thermal_power","sensor.heat"),("electrical_power","sensor.new"))]
    slots={}
    for stamp in range(0,3600,300):
        at=stamp+1
        slots[str(stamp)]={"captured_at":at,"rooms":{},"modes":{p:{"status":"reported","mode":"heating"}},
            "telemetry":{"sources:"+p+":"+role:{"status":"reported","value":value,"unit":"W","timestamp":at,"entity_id":entity}
              for role,value,entity in (("thermal_power",5000,"sensor.heat"),("electrical_power",1000,"sensor.new" if stamp else "sensor.old"))}}
    # Room-level output also consumes indoor/outdoor samples, supplied here only as missing.
    report=observed_hour(t,slots,0)
    assert "aligned_measured_heating" not in report["sources"][p]
    slots["0"]["telemetry"]["sources:"+p+":electrical_power"]["entity_id"]="sensor.new"
    report=observed_hour(t,slots,0)
    assert report["sources"][p]["aligned_measured_heating"]["electric_w"]==1000


def test_defrost_quality_distinguishes_held_state_from_physical_continuity():
    from custom_components.hyundai_controller.thermelyvo_engine.defrost import observed_binary
    from custom_components.hyundai_controller.thermelyvo_engine.observation_quality import binary_quality
    state=SimpleNamespace(last_reported=datetime.fromtimestamp(100,timezone.utc))
    first,_=observed_binary("on",100,500)
    q=binary_quality({},None,first,None,state,500,{"start":None})
    assert q["active"] is True and not q["cycle_start_observed"]
    assert q["report_age_seconds"]==400 and not q["physical_continuity_confirmed"]
    current,continuity=observed_binary("on",100,600,first)
    q=binary_quality(q,first,current,continuity,state,600,{"start":None})
    assert q["status"]=="interrupted" and q["interruptions_since_monitor_start"]==1
    assert not q["previous_sample_consistent"]


def test_mode_mapping_change_is_not_a_physical_transition():
    from custom_components.hyundai_controller.thermelyvo_engine.mode_history import observation,transition
    a=observation({"entity_id":"sensor.a","mapping":{"heat":"heating"}},"heat",100,101,110)
    b=observation({"entity_id":"sensor.b","mapping":{"heat":"heating"}},"heat",100,101,120)
    assert transition(a,b,120)["reason"]=="mapping_changed"
    assert transition(a,None,120)["reason"]=="evidence_lost"
    assert transition(None,b,120)["reason"]=="evidence_available"
    assert transition(a,b,120)["reported_only"] is True


def test_native_audit_counts_distinct_statuses_without_degrading_thermal_collection(hass):
    from unittest.mock import patch
    from homeassistant.util import dt as dt_util
    from custom_components.hyundai_controller.thermal_audit import audit_snapshot
    from custom_components.hyundai_controller.thermelyvo_bridge import OPTION
    from custom_components.hyundai_controller.thermelyvo_engine.const import DOMAIN
    from custom_components.hyundai_controller.thermelyvo_engine.topology import add_item,empty_topology
    t,p=add_item(empty_topology(),"sources","PDC",source_type="heat_pump")
    now=dt_util.utcnow().timestamp()
    h=SimpleNamespace(save_failed=False,configuration_hash=fingerprint(t),fingerprint=fingerprint,
        configuration_since=now-3600,data={},advice=lambda *a,**kw:{})
    hass.data[DOMAIN]={"histories":{"e":h},"journals":{"e":SimpleNamespace(entries=[],reviews=[])},
        "intelligence_monitors":{"e":SimpleNamespace(save_failed=False,reports=[],pending={})}}
    owner=SimpleNamespace(options={OPTION:{"source_entry_id":"e","options":{"topology":t}}})
    rows=[dict(group="sources",owner_id=p,name="Tur",role="supply_temperature",status="reported",value=35,
        unit="°C",timestamp=now-10,age_seconds=10,report_basis="ha_last_reported"),
        dict(group="sources",owner_id=p,name="Retur",role="return_temperature",status="stale",value=None,
        unit="°C",timestamp=now-1000,age_seconds=1000,report_basis="ha_last_reported")]
    with patch("custom_components.hyundai_controller.thermal_audit.read_telemetry",return_value=rows) as read:
        status,attrs=audit_snapshot(hass,owner)
    read.assert_called_once()
    assert status=="monitoring" and attrs["hydraulic_quality"]=="degraded"
    assert attrs["hydraulic_reported_count"]==1 and attrs["hydraulic_stale_count"]==1
    assert attrs["hydraulic_unavailable_count"]==0 and attrs["hydraulic_unmapped_source_roles"]==1
