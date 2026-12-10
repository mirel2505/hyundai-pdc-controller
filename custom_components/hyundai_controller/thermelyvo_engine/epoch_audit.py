"""Local evidence of sampled configuration transitions, without raw configuration values."""
from copy import deepcopy
from math import isfinite
from .thermal_scope import thermal_configuration, fingerprint, hydraulic_fingerprint, legacy_fingerprint

GROUPS = {"floors", "zones", "rooms", "manifolds", "circuits", "sources", "bindings", "telemetry", "hub_devices"}
MAX_TRANSITIONS = 32


def field_digests(topology):
    """Describe the exact existing normalized fingerprint, not a new identity."""
    normalized = thermal_configuration(topology)
    fields = {}
    for group, value in normalized.items():
        fields[group] = legacy_fingerprint(value)
        if group not in GROUPS or not isinstance(value, list):
            continue
        def identity(row):
            return row.get("id") or [row.get(k) for k in ("group", "owner_id", "role")]
        for field in sorted({k for row in value for k in row if k != "id"}):
            projection = [[identity(row), row[field]] for row in value if field in row]
            fields[group + "." + field] = legacy_fingerprint(sorted(projection, key=legacy_fingerprint))
    return fields


def next_audit(previous, saved_hash, since, topology, stamp):
    """Only diagnose transitions between previously and currently persisted samples.

    A legacy store has no previous field evidence; adopting its identical current
    fingerprint seeds the baseline, without resetting or retroactively certifying it.
    """
    prior = previous if isinstance(previous, dict) else {}
    current = fingerprint(topology)
    hydraulic = hydraulic_fingerprint(topology)
    prior_fields = prior.get("fields")
    comparable = saved_hash is not None and prior.get("thermal_hash") == saved_hash and isinstance(prior_fields, dict)
    if comparable and saved_hash == current and type(since) in (int, float) and isfinite(since):
        return deepcopy(prior)
    fields = field_digests(topology)
    rows = prior.get("transitions", [])
    rows = deepcopy(rows[-MAX_TRANSITIONS:]) if isinstance(rows, list) else []
    revision = prior.get("sample_revision", 0)
    revision = revision if type(revision) is int and revision >= 0 else 0
    valid_since = type(since) in (int, float) and isfinite(since)
    if saved_hash != current or not valid_since:
        revision += 1
        changed = sorted(k for k in set(prior_fields) | set(fields) if prior_fields.get(k) != fields.get(k)) if comparable else []
        if saved_hash is None:
            reason = "initial_or_untracked_configuration"
        elif saved_hash == current:
            reason = "epoch_timestamp_missing"
        else:
            reason = "thermal_configuration_changed" if comparable else "previous_fields_unknown"
        old_hydraulic = prior.get("hydraulic_hash") if comparable else None
        rows.append({"sample_revision": revision, "observed_at": stamp, "reason": reason,
                     "changed_fields": changed,
                     "hydraulic_identity_changed": old_hydraulic != hydraulic if isinstance(old_hydraulic, str) else None})
    return {"thermal_hash": current, "hydraulic_hash": hydraulic, "fields": fields,
            "sample_revision": revision, "transitions": rows[-MAX_TRANSITIONS:]}


def public_summary(audit):
    """No digests, entity identifiers, raw config values or historical guesses."""
    if not isinstance(audit, dict) or not audit.get("thermal_hash"):
        return {"status": "untracked"}
    rows = audit.get("transitions", [])
    last = rows[-1] if isinstance(rows, list) and rows else None
    return {"status": "tracked", "sample_revision": audit.get("sample_revision", 0),
            "last_transition": deepcopy(last), "retained_transitions": len(rows) if isinstance(rows, list) else 0}
