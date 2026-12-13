"""Shared source-level gate: balance first, then common temperature correction."""
from datetime import datetime
from .calculations import balancing_capability
from .temperature import comfort_bounds, error_within
from .topology import temperature_conflicts
from .shared_thermal_groups import project, reference_rooms, unresolved_conflicts
from .weather_history import daily_observations, valid, DAY, SLOT
from statistics import mean
from .flow_observations import intervention_events
from .hydraulic_workflow import missing_references
from .sensor_quality import quality_flags

TOLERANCE = 0.3
EPS = 1e-9
SETTLING = 2 * DAY


def coupled_zones(topology, zone_id):
    """Transitive source links; unknown source assignment is conservatively shared."""
    all_zones = {z["id"] for z in topology["zones"]}
    links = [set(s.get("zone_ids", [])) & all_zones for s in topology.get("sources", [])]
    assigned = set().union(*links) if links else set()
    if assigned != all_zones:
        return all_zones
    group = {zone_id}
    while True:
        expanded = group.union(*(link for link in links if link & group))
        if expanded == group:
            return group
        group = expanded


def floor_compatible(topology, zone_id):
    """Only legacy/declared hydronic floor circuits can use the existing floor algorithm."""
    zones=coupled_zones(topology,zone_id)
    mids={m["id"]:m["zone_id"] for m in topology["manifolds"]}
    room_ids={c.get("room_id") for c in topology["circuits"] if mids.get(c["manifold_id"]) in zones}
    return all(not r.get("hub_emitters") or set(r["hub_emitters"])=={"floor_water"}
               for r in topology["rooms"] if r["id"] in room_ids or (valid(r.get("heating_target_c")) and not any(c.get("room_id")==r["id"] for c in topology["circuits"])))


def group_inputs(topology, zone_id, journal, *, issues=None):
    """Return complete room membership and latest intervention for a source group."""
    _,_,groups=project(topology)
    zones = coupled_zones(topology, zone_id)
    def fail(reason,room_ids=(),circuit_ids=()):
        if issues is not None:
            issues.append({"reason":reason,"room_ids":sorted(room_ids),"circuit_ids":sorted(circuit_ids)})
        return None,None
    if not floor_compatible(topology,zone_id):
        return fail("unsupported_emitters")
    if not zones or any(balancing_capability(z["operating_mode"], z["circuit_control"]) == "monitor_only"
                        for z in topology["zones"] if z["id"] in zones):
        return fail("operation_not_eligible")
    mids = {m["id"]: m["zone_id"] for m in topology["manifolds"]}
    membership = {}
    unassigned=[c["id"] for c in topology["circuits"] if mids.get(c["manifold_id"]) in zones and not c.get("room_id")]
    if unassigned:return fail("unassigned_circuits",circuit_ids=unassigned)
    for c in topology["circuits"]:
        zid = mids.get(c["manifold_id"])
        rid = c.get("room_id")
        if rid and zid:
            membership.setdefault(rid, set()).add(zid)
    # A room with a configured heating target but no circuit cannot establish
    # complete balance. Do not silently exclude it from source recommendations.
    no_circuits=[r["id"] for r in topology["rooms"] if valid(r.get("heating_target_c")) and not membership.get(r["id"])]
    if no_circuits:return fail("targeted_rooms_without_circuits",no_circuits)
    rooms = [dict(id=r["id"], area_m2=r.get("area_m2"), target_c=r.get("heating_target_c"), comfort_lower_c=comfort_bounds(r)[0], comfort_upper_c=comfort_bounds(r)[1])
             for r in topology["rooms"] if membership.get(r["id"], set()) & zones]
    ids = {r["id"] for r in rooms}
    bound = {b["room_id"] for b in topology["bindings"]}
    if len(rooms)<2:return fail("too_few_rooms",ids)
    if ids-bound:return fail("rooms_without_sensor",ids-bound)
    conflicts=ids & unresolved_conflicts(topology,groups)
    if conflicts:return fail("incompatible_shared_sensor",conflicts)
    multiple={i for i in ids if len(membership[i])!=1}
    if multiple:return fail("rooms_in_multiple_zones",multiple)
    targets={r["id"] for r in rooms if not valid(r["target_c"])}
    if targets:return fail("rooms_without_target",targets)
    if set().union(*(membership[i] for i in ids))!=zones:return fail("zone_without_rooms")
    if not topology.get("outdoor_entity_id"):return fail("outdoor_reference_missing")
    relevant = [j for j in journal if mids.get(j["manifold_id"]) in zones]
    stamps = [datetime.fromisoformat(j["timestamp"]).timestamp() for j in intervention_events(relevant)]
    for mid in {j["manifold_id"] for j in relevant}:
        stamps.append(min(datetime.fromisoformat(j["timestamp"]).timestamp()
                          for j in relevant if j["manifold_id"] == mid))
    references=reference_rooms(rooms,groups)
    if len(references)<2:return fail("too_few_independent_references",ids)
    return references, max(stamps, default=None)


def balanced_day(row):
    return (row.get("coverage", 0) >= .9
            and valid(row.get("max_residual_c"))
            and row["max_residual_c"] <= TOLERANCE + EPS
            and row.get("relative_balance_fraction", 0) >= .95)


def common_sign(row):
    """Every room must be too warm or too cold relative to its own target."""
    errors = list(row.get("room_errors_c", {}).values())
    if errors and all(e > TOLERANCE + EPS for e in errors):
        return 1
    if errors and all(e < -TOLERANCE - EPS for e in errors):
        return -1
    return 0


def balanced_hours(rooms, series, start, end):
    """24 complete hourly bins; >=11/12 aligned slots each, no observed imbalance."""
    ids = [r["id"] for r in rooms]
    if quality_flags(series, ids, start, end):
        return "balance_data_required", []
    areas = [r.get("area_m2") for r in rooms]
    weights = areas if all(valid(a) and a > 0 for a in areas) else [1]*len(ids)
    common_target=len({r["target_c"] for r in rooms})==1
    outdoor = series.get("__outdoor__", {})
    hours = []
    for begin in range(start, end, 3600):
        keys = [str(s) for s in range(begin, begin+3600, SLOT)
                if valid(outdoor.get(str(s))) and all(valid(series.get(i, {}).get(str(s))) for i in ids)]
        if len(keys) < 11:
            return "balance_data_required", []
        errors = []
        for k in keys:
            e = [series[i][k]-r["target_c"] for i,r in zip(ids,rooms)]
            common = sum(v*w for v,w in zip(e,weights))/sum(weights)
            # For one common comfort target, balance means all rooms lie within
            # +/- 0.5 C of the moving observed common temperature. Preserve the
            # existing stricter offset gate for deliberately different targets.
            if (any(abs(v-common)>.5+EPS for v in e) if common_target else
                    (max(e)-min(e)>.5+EPS or any(abs(v-common)>TOLERANCE+EPS for v in e))):
                return "balance_required", []
            errors.append(e)
        means=[mean(e[i] for e in errors) for i in range(len(ids))]
        hours.append({"coverage":len(keys)/12,"errors":means,
                      "common":sum(v*w for v,w in zip(means,weights))/sum(weights),
                      "outdoor":mean(outdoor[k] for k in keys)})
    return "observed", hours


def gate(topology, series, journal, zone_id, now, since):
    topology,series,_=project(topology,series)
    if missing_references(topology,coupled_zones(topology,zone_id),journal):
        return "initial_flow_reference_required", None, None, None
    rooms, last = group_inputs(topology, zone_id, journal)
    if rooms is None or not valid(since):
        return "balance_data_required", None, rooms, last
    end = int(now) // SLOT * SLOT
    start = end - DAY
    if last is not None and last > start:
        return "settling", None, rooms, last
    if since > start:
        return "balance_data_required", None, rooms, last
    status, hours = balanced_hours(rooms, series, start, end)
    if status != "observed":
        return status, None, rooms, last
    if max(h["outdoor"] for h in hours) >= min(r["target_c"] for r in rooms)-3:
        return "weather_not_comparable", None, rooms, last
    if all(h["common"]>TOLERANCE+EPS for h in hours):
        return "eligible", 1, rooms, last
    if all(h["common"]<-TOLERANCE-EPS for h in hours):
        return "eligible", -1, rooms, last
    if all(all(error_within(e,comfort_bounds(r)) for e,r in zip(h["errors"],rooms)) for h in hours):
        return "near_targets", None, rooms, last
    return "common_not_persistent", None, rooms, last
