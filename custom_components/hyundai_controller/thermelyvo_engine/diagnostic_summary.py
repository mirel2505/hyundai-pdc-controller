"""Privacy-minimal support report. Allowlist only; never export raw topology."""
from .topology import COLLECTIONS

STATUSES = ("reported", "unavailable", "stale", "future", "invalid")
RESOURCES = ("report_stores", "journals", "profiles", "histories",
             "defrost_monitors", "energy_monitors", "mode_monitors", "intelligence_monitors")

def counts(readings):
    result = dict.fromkeys((*STATUSES, "other"), 0)
    for reading in readings:
        status = reading.get("status")
        result[status if status in STATUSES else "other"] += 1
    return result

def summarize(topology, rooms, telemetry, runtime, entry_id):
    """Fixed keys, counts and booleans only; no free-form user data."""
    history = runtime.get("histories", {}).get(entry_id)
    energy = runtime.get("energy_monitors", {}).get(entry_id)
    defrost = runtime.get("defrost_monitors", {}).get(entry_id)
    modes = runtime.get("mode_monitors", {}).get(entry_id)
    journal = runtime.get("journals", {}).get(entry_id)
    reports = runtime.get("report_stores", {}).get(entry_id)
    profiles = runtime.get("profiles", {}).get(entry_id)
    intelligence = runtime.get("intelligence_monitors", {}).get(entry_id)
    def flag(obj, name):
        return bool(getattr(obj, name, False)) if obj is not None else None
    def size(obj, name):
        return len(getattr(obj, name, [])) if obj is not None else None
    room_readings = [s for row in rooms.values() for s in row.get("readings", [])]
    return {
        "diagnostics_schema": 1,
        "active": entry_id in runtime.get("active_entries", set()),
        "components_loaded": {k: entry_id in runtime.get(k, {}) for k in RESOURCES},
        "configuration_counts": {k: len(topology.get(k, [])) for k in COLLECTIONS},
        "outdoor_configured": bool(topology.get("outdoor_entity_id")),
        "unassigned_circuits": sum(not c.get("room_id") for c in topology.get("circuits", [])),
        "room_sensor_status": counts(room_readings),
        "telemetry_status": counts(telemetry),
        "history": {
            "raw_samples": sum(len(s) for s in history.data.values()) if history else None,
            "daily_summaries": sum(len(s) for s in history.daily_archive.values()) if history else None,
            "save_failed": flag(history, "save_failed"),
            "current_configuration": history.configuration_hash == history.fingerprint(topology) if history else None,
        },
        "storage": {
            "hourly_reports": size(intelligence,"reports"),
            "hourly_save_failed": flag(intelligence,"save_failed"),
            "electricity_save_failed": flag(energy, "save_failed"),
            "fuel_save_failed": flag(energy, "fuel_save_failed"),
            "defrost_save_failed": flag(getattr(defrost, "journal", None), "save_failed"),
            "mode_save_failed": flag(getattr(modes, "journal", None), "save_failed"),
            "flow_observations": size(journal, "entries"),
            "adjustment_reviews": size(journal, "reviews"),
            "profiles": size(profiles, "profiles"),
            "building_observations": len(reports.data.get("observations", [])) if reports else None,
            "building_comparisons": len(reports.data.get("reports", [])) if reports else None,
            "interventions": len(reports.data.get("interventions", [])) if reports else None,
            "manual_energy_records": len(reports.data.get("manual_energy", [])) if reports else None,
        },
    }
