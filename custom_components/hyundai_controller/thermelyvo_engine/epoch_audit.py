"""Local evidence of sampled configuration transitions, without raw configuration values."""
from copy import deepcopy
from math import isfinite
from .thermal_scope import (thermal_configuration, fingerprint, hydraulic_fingerprint,
                            legacy_fingerprint, binding_map,
                            fingerprint_without_sensor_identity)

GROUPS = {"floors", "zones", "rooms", "manifolds", "circuits", "sources", "bindings", "telemetry", "hub_devices"}
MAX_TRANSITIONS = 32
# Fields whose change alone means "a temperature sensor was swapped":
# the measuring instrument changed, not the house or the hydraulics.
SENSOR_ONLY_FIELDS = {"bindings", "bindings.entity_id", "bindings.attribute",
                      "bindings.offset_c", "outdoor_entity_id"}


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


def _sensor_changes(prior_bindings, topology, stamp):
    """Rooms whose temperature-sensor identity changed, old -> new."""
    current = binding_map(topology)
    changes = []
    for rid in sorted(set(prior_bindings) | set(current)):
        old, new = prior_bindings.get(rid), current.get(rid)
        if old != new:
            changes.append({"room_id": rid, "observed_at": stamp,
                            "old_sensors": deepcopy(old), "new_sensors": deepcopy(new)})
    return changes


def next_audit(previous, saved_hash, since, topology, stamp):
    """Only diagnose transitions between previously and currently persisted samples.

    A legacy store has no previous field evidence; adopting its identical current
    fingerprint seeds the baseline, without resetting or retroactively certifying it.

    A sensor-only change (same thermal identity once sensor identity is
    ignored) preserves the evidence epoch: the balancing cycle, its history
    and its validated nights survive a sensor swap. The swap is recorded
    transparently in ``sensor_changes`` so the panel can mark it and only
    the affected room's confidence is reduced.
    """
    prior = previous if isinstance(previous, dict) else {}
    current = fingerprint(topology)
    hydraulic = hydraulic_fingerprint(topology)
    without_sensors = fingerprint_without_sensor_identity(topology)
    prior_fields = prior.get("fields")
    comparable = saved_hash is not None and prior.get("thermal_hash") == saved_hash and isinstance(prior_fields, dict)
    valid_since = type(since) in (int, float) and isfinite(since)
    if comparable and saved_hash == current and valid_since:
        seeded = deepcopy(prior)
        # Seed sensor bookkeeping on stores created before it existed,
        # without resetting the epoch or inventing a change.
        seeded.setdefault("bindings", binding_map(topology))
        seeded.setdefault("without_sensors_hash", without_sensors)
        seeded.setdefault("sensor_changes", [])
        seeded["preserve_epoch"] = False
        return seeded
    fields = field_digests(topology)
    rows = prior.get("transitions", [])
    rows = deepcopy(rows[-MAX_TRANSITIONS:]) if isinstance(rows, list) else []
    sensor_changes = prior.get("sensor_changes", [])
    sensor_changes = deepcopy(sensor_changes[-MAX_TRANSITIONS:]) if isinstance(sensor_changes, list) else []
    revision = prior.get("sample_revision", 0)
    revision = revision if type(revision) is int and revision >= 0 else 0
    preserve_epoch = False
    if saved_hash != current or not valid_since:
        revision += 1
        changed = sorted(k for k in set(prior_fields) | set(fields) if prior_fields.get(k) != fields.get(k)) if comparable else []
        sensor_only = bool(
            comparable and valid_since and changed
            and set(changed) <= SENSOR_ONLY_FIELDS
            and prior.get("without_sensors_hash") == without_sensors
            and isinstance(prior.get("bindings"), dict))
        if saved_hash is None:
            reason = "initial_or_untracked_configuration"
        elif saved_hash == current:
            reason = "epoch_timestamp_missing"
        elif sensor_only:
            reason = "sensor_changed"
            preserve_epoch = True
            sensor_changes.extend(_sensor_changes(prior["bindings"], topology, stamp))
        else:
            reason = "thermal_configuration_changed" if comparable else "previous_fields_unknown"
        old_hydraulic = prior.get("hydraulic_hash") if comparable else None
        rows.append({"sample_revision": revision, "observed_at": stamp, "reason": reason,
                     "changed_fields": changed,
                     "hydraulic_identity_changed": old_hydraulic != hydraulic if isinstance(old_hydraulic, str) else None})
    return {"thermal_hash": current, "hydraulic_hash": hydraulic, "fields": fields,
            "bindings": binding_map(topology),
            "without_sensors_hash": without_sensors,
            "sensor_changes": sensor_changes[-MAX_TRANSITIONS:],
            "preserve_epoch": preserve_epoch,
            "sample_revision": revision, "transitions": rows[-MAX_TRANSITIONS:]}


def recovered_epoch(audit, since, data):
    """Restore an epoch that an older version reset on a sensor swap.

    Before sensor swaps preserved the epoch, changing a room sensor reset
    ``configuration_since`` to the swap moment and the validated nights
    vanished from the panel although the history was still stored. When the
    last recorded transition changed only sensor fields and the stored
    epoch start is that transition moment, the usable evidence start is
    the earliest stored sample instead; the cycle anchor still limits the
    review window, so nothing older than the anchor is used.
    Returns the recovered epoch start, or None when not applicable.
    """
    if not isinstance(audit, dict) or type(since) not in (int, float) or not isfinite(since):
        return None
    rows = audit.get("transitions", [])
    if not isinstance(rows, list) or not rows:
        return None
    last = rows[-1]
    if not isinstance(last, dict):
        return None
    changed = last.get("changed_fields") or []
    sensor_only = bool(changed) and set(changed) <= SENSOR_ONLY_FIELDS
    if last.get("reason") not in ("thermal_configuration_changed", "sensor_changed") or not sensor_only:
        return None
    observed = last.get("observed_at")
    if type(observed) not in (int, float) or not isfinite(observed):
        return None
    # The reset epoch start is the first sample after the swap.
    if not (0 <= since - observed <= 3600):
        return None
    earliest = None
    for series in (data or {}).values():
        if not isinstance(series, dict):
            continue
        for key in series:
            try:
                stamp = int(key)
            except (TypeError, ValueError):
                continue
            if earliest is None or stamp < earliest:
                earliest = stamp
    if earliest is None or earliest >= since:
        return None
    return float(earliest)


def public_summary(audit):
    """No digests, entity identifiers, raw config values or historical guesses."""
    if not isinstance(audit, dict) or not audit.get("thermal_hash"):
        return {"status": "untracked"}
    rows = audit.get("transitions", [])
    last = rows[-1] if isinstance(rows, list) and rows else None
    return {"status": "tracked", "sample_revision": audit.get("sample_revision", 0),
            "last_transition": deepcopy(last), "retained_transitions": len(rows) if isinstance(rows, list) else 0}
