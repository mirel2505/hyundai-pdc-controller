"""Read-only, bounded runtime diagnostics. No services or device writes."""
from math import isfinite
from homeassistant.util import dt as dt_util
from .thermelyvo_bridge import OPTION
from .thermelyvo_engine.const import DOMAIN
from .thermelyvo_engine.topology import empty_topology
from .thermelyvo_engine.hydraulic_workflow import current_reference,circuit_ids
from .thermelyvo_engine.hydraulic_runtime import overview
from .thermelyvo_engine.telemetry_reader import read_telemetry
from .thermelyvo_engine.history import window_stats
from .thermelyvo_engine.live_diagnostics import hydraulic_alignment
from .thermelyvo_engine.epoch_audit import public_summary
from .climate_context import current as climate_current

def audit_snapshot(hass,owner):
    info=owner.options.get(OPTION,{})
    topology=info.get("options",{}).get("topology",empty_topology())
    eid=info.get("source_entry_id")
    runtime=hass.data.get(DOMAIN,{})
    history=runtime.get("histories",{}).get(eid)
    journal=runtime.get("journals",{}).get(eid)
    monitor=runtime.get("intelligence_monitors",{}).get(eid)
    now=dt_util.utcnow().timestamp()
    attrs={"advisory_only":True,"sampled_at":int(now),"rooms":len(topology["rooms"]),
           "circuits":len(topology["circuits"]),"manifolds":len(topology["manifolds"]),
           "history_available":history is not None,"journal_available":journal is not None,
           "intelligence_available":monitor is not None}
    if not all(x is not None for x in (history,journal,monitor)):
        return "runtime_unavailable",attrs
    attrs["history_save_failed"]=history.save_failed
    attrs["intelligence_save_failed"]=monitor.save_failed
    same=history.configuration_hash==history.fingerprint(topology) and not history.save_failed
    since=history.configuration_since if same else None
    attrs["configuration_since"]=since
    attrs["configuration_audit"]=public_summary(getattr(history,"configuration_audit",None))
    attrs["configuration_current"]=same
    attrs["elapsed_configuration_hours"]=round(max(0,now-since)/3600,2) if isinstance(since,(int,float)) and isfinite(since) else None
    attrs["journal_entries"]=len(journal.entries)
    attrs["journal_reviews"]=len(journal.reviews)
    attrs["hourly_reports"]=len(monitor.reports)
    attrs["last_report_end"]=monitor.reports[-1].get("end") if monitor.reports else None
    attrs["pending_samples"]=len(monitor.pending)
    diagnostics=overview(hass,topology,journal)
    attrs["hydraulic_references"]=[]
    for m in topology["manifolds"][:24]:
        row=diagnostics.get(m["id"],{})
        ref=row.get("reference")
        ids=circuit_ids(topology,m["id"])
        flows=ref.get("flows_lmin",{}) if ref else {}
        attrs["hydraulic_references"].append({"name":m["name"],"circuits":len(ids),"recorded_circuits":len(flows),
            "saved":bool(ref),"reference_timestamp":ref.get("timestamp") if ref else None,
            "total_lmin":round(sum(flows.values()),3) if ref else None,
            "calibration_status":row.get("model",{}).get("status")})
    attrs["saved_references"]=sum(r["saved"] for r in attrs["hydraulic_references"])
    attrs["references_required"]=sum(bool(r["circuits"]) for r in attrs["hydraulic_references"])
    from .thermelyvo_engine.adjustment_session import session_advice
    session=getattr(journal,"adjustment_session",None)
    advice=session_advice(history.advice(topology,journal.entries,journal.reviews,now=now,valve_positions=getattr(journal,"valve_positions",{})),session)
    attrs["adjustment_session_status"]=session.get("stage") if session else "inactive"
    attrs["zone_progress"]=[{k:v.get(k) for k in ("name","status","curve_gate","coverage","hours","remaining_hours","earliest_review_at","balance_hours","collection_progress","collection_blockers","primary_review","observation_gaps","adaptive_review","weather_diagnostics","advice_basis","directional_reassessment","sensor_quality","quality_limited","balance_reference","night_cycle","night_settings")}
        for v in list(advice.values())[:24]]
    names={r["id"]:r["name"] for r in topology["rooms"]}
    circuits={c["id"]:c.get("name",str(c.get("position",""))) for c in topology["circuits"]}
    for zone in attrs["zone_progress"]:
        for issue in zone.get("collection_blockers") or []:
            issue["room_names"]=[names.get(i,i) for i in issue["room_ids"]]
            issue["circuit_names"]=[circuits.get(i,i) for i in issue["circuit_ids"]]
    attrs["room_history"]=[{"name":r["name"],"samples_48h":window_stats(history.data.get(r["id"],{}),max(now-172800,since or now),now)["count"]}
        for r in topology["rooms"][:40]]
    # Report actual configured room/loop membership, not registry areas.
    for room,summary in zip(topology["rooms"][:40],attrs["room_history"]):
        loops=[c for c in topology["circuits"] if c.get("room_id")==room["id"]]
        summary["configured_circuit_count"]=len(loops)
        summary["circuit_positions"]=[c["position"] for c in loops]
        summary["fully_open_circuit_positions"]=[c["position"] for c in loops if getattr(journal,"valve_positions",{}).get(c["id"],{}).get("fully_open") is True and journal.valve_positions[c["id"]].get("manifold_id")==c["manifold_id"]]
        summary["target_c"]=room.get("heating_target_c")
        summary["mean_48h_c"]=window_stats(history.data.get(room["id"],{}),max(now-172800,since or now),now)["mean_c"]
        summaries=[(a,v) for a in advice.values() for rid,v in a.get("rooms",{}).items() if rid==room["id"]]
        summary["recommendations"]=[]
        for a,v in summaries:
            summary["recommendations"].append({"zone":a["name"],"status":a["status"],
                "direction":v["direction"],"mean_error_c":v.get("mean_error_c"),
                "night_evidence":v.get("night_evidence"),"relative_error_c":v.get("relative_error_c"),"balance_reference_delta_c":v.get("balance_reference_delta_c"),"supporting_blocks_per_day":v.get("supporting_blocks_per_day"),
                "sensor_quality_status":v.get("sensor_quality_status"),"review_candidate":v.get("review_candidate"),"shared_reference":bool(v.get("shared_room_ids")),
                "effect_guard":bool(v.get("effect_guard")),"persistence_guard":bool(v.get("persistence_guard")),
                "circuit_positions":[c["position"] for c in v.get("circuits",[])],"hydraulic_limit":v.get("hydraulic_limit"),"limited_circuit_positions":[c["position"] for c in v.get("circuits",[]) if c.get("direction_limit")=="fully_open"]})
    attrs["minimum_room_samples_48h"]=min((r["samples_48h"] for r in attrs["room_history"]),default=None)
    # Read each entity once and evaluate all report ages against one instant.
    snapshot_at=dt_util.utcnow()
    telemetry=read_telemetry(hass,topology,now=snapshot_at)
    telemetry_now=snapshot_at.timestamp()
    attrs["hydraulic_snapshot_at"]=telemetry_now
    hydraulic_rows=[v for v in telemetry if v["role"] in ("supply_temperature","return_temperature","flow")]
    attrs["hydraulic_telemetry"]=[{**{k:v.get(k) for k in ("name","role","value","unit","age_seconds","report_basis")},
        "status":"missing" if v.get("availability_reason")=="missing" else v["status"]} for v in hydraulic_rows[:48]]
    attrs["hydraulic_alignment"]=[{"source":s["name"],**hydraulic_alignment({v["role"]:v for v in telemetry if v["group"]=="sources" and v["owner_id"]==s["id"]},telemetry_now)} for s in topology["sources"][:24]]
    statuses=[("missing" if v.get("availability_reason")=="missing" else v["status"]) for v in hydraulic_rows]
    for status in ("reported","stale","unavailable","invalid","missing"):
        attrs["hydraulic_"+status+"_count"]=statuses.count(status)
    # A missing optional mapping is not a device failure. Keep the thermal
    # collection status independent from measured source quality.
    mapped_statuses=[v for source in attrs["hydraulic_alignment"] for v in source["role_status"].values()]
    attrs["hydraulic_unmapped_source_roles"]=mapped_statuses.count("unmapped")
    attrs["hydraulic_quality"]="degraded" if any(s!="reported" for s in statuses) or any(
        p["status"]=="not_synchronized" for source in attrs["hydraulic_alignment"]
        for p in (source["temperature_pair"],source["heat_triplet"])) else "reported" if statuses else "unconfigured"
    climate=climate_current(hass,topology,now)
    attrs["weather_status"]=climate.get("status") if climate else "unconfigured"
    attrs["hourly_forecast_supported"]=climate.get("hourly_supported") if climate else None
    if history.save_failed or monitor.save_failed:return "storage_error",attrs
    if not same:return "collecting",attrs
    if any(not r["saved"] and r["circuits"] for r in attrs["hydraulic_references"]):return "reference_required",attrs
    return "monitoring",attrs
