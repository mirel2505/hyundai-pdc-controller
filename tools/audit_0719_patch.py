"""Reproduce the 0.7.19 history audit and telemetry snapshot improvements."""
from pathlib import Path
from shutil import copy2


def apply(target):
    copy2(Path(__file__).with_name("epoch_audit.py"), target / "epoch_audit.py")
    edits = {
        "history_store.py": [
            ("from .thermal_scope import fingerprint as thermal_fingerprint, legacy_fingerprint",
             "from .thermal_scope import fingerprint as thermal_fingerprint, legacy_fingerprint\nfrom .epoch_audit import next_audit"),
            ("        self.configuration_since = None", "        self.configuration_since = None\n        self.configuration_audit = {}"),
            ('            self.configuration_since = stored.get("configuration_since")',
             '            self.configuration_since = stored.get("configuration_since")\n            self.configuration_audit = stored.get("configuration_audit", {})'),
            ("                saved = await save_sample(self.store, self.data, self.configuration_hash,",
             "                audit = next_audit(self.configuration_audit, self.configuration_hash, self.configuration_since, topology, stamp)\n                saved = await save_sample(self.store, self.data, self.configuration_hash,"),
            ("                                          stamp, values, archive=self.daily_archive)",
             "                                          stamp, values, archive=self.daily_archive, configuration_audit=audit)"),
            ('                self.configuration_since = saved["configuration_since"]',
             '                self.configuration_since = saved["configuration_since"]\n                self.configuration_audit = saved["configuration_audit"]'),
        ],
        "history_persistence.py": [
            ("*, archive=None):", "*, archive=None, configuration_audit=None):"),
            ("    await store.async_save(deepcopy(result))",
             "    if configuration_audit is not None:\n        result['configuration_audit'] = deepcopy(configuration_audit)\n    await store.async_save(deepcopy(result))"),
        ],
        "telemetry_reader.py": [
            ("def read_telemetry(hass, topology, max_age=900):", "def read_telemetry(hass, topology, max_age=900, *, now=None):"),
            ("    now = dt_util.utcnow()\n    result = []", "    now = dt_util.utcnow() if now is None else now\n    result = []\n    states = {}"),
            ('        state = hass.states.get(binding["entity_id"])',
             '        entity_id = binding["entity_id"]\n        if entity_id not in states:\n            states[entity_id] = hass.states.get(entity_id)\n        state = states[entity_id]\n        sample["report_basis"] = None\n        sample["availability_reason"] = "missing" if state is None else "unavailable"'),
            ('            reported = getattr(state, "last_reported", None) or state.last_updated',
             '            last_reported = getattr(state, "last_reported", None)\n            reported = last_reported or state.last_updated\n            sample["report_basis"] = "ha_last_reported" if last_reported else "ha_last_updated"'),
            ('            if not 0 <= age <= max_age:', '            sample["availability_reason"] = None\n            if not 0 <= age <= max_age:'),
        ],
        "live_diagnostics.py": [
            ('    return {"report_ages_seconds":ages,"maximum_age_seconds":900,"maximum_skew_seconds":300,',
             '    def status(row):\n        if row is None:return "unmapped"\n        if row.get("availability_reason")=="missing":return "missing"\n        if _valid(row,now):return "reported"\n        return row.get("status") if row.get("status") in ("unavailable","stale","invalid") else "stale"\n    return {"report_ages_seconds":ages,"role_status":{k:status(r) for k,r in rows.items()},\n            "report_basis":{k:r.get("report_basis") if r else None for k,r in rows.items()},\n            "maximum_age_seconds":900,"maximum_skew_seconds":300,'),
        ],
    }
    for filename, replacements in edits.items():
        path = target / filename
        text = path.read_text()
        for before, after in replacements:
            if text.count(before) != 1:
                raise RuntimeError(f"0.7.19 anchor mismatch: {filename}: {before[:80]}")
            text = text.replace(before, after, 1)
        path.write_text(text)
