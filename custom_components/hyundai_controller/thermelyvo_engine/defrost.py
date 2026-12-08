"""Optional per-source defrost observations; no inference from missing states."""
from math import isfinite
from .defrost_analysis import negative_heat_kwh


def enabled_sources(topology):
    """Only heat pumps (including explicitly configured hybrid sources) with a binding."""
    bound = {b['owner_id'] for b in topology.get('telemetry', [])
             if b['group'] == 'sources' and b['role'] == 'defrost'}
    return {s['id'] for s in topology.get('sources', [])
            if s['id'] in bound and s.get('source_type') in ('heat_pump', 'hybrid')}


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value)


def _delta(first, last):
    return last - first if _number(first) and _number(last) and 0 <= first <= last else None


def observed_binary(state, changed_at, now, previous=None, *, max_gap=90):
    """Sample held HA binary state; reset at gaps and unseen transitions."""
    if state not in ("on","off") or not _number(changed_at) or not _number(now) or changed_at>now:
        return None,None
    active=state=="on"
    if previous:
        elapsed=now-previous["timestamp"]
        old=previous.get("changed_at")
        if not 0<elapsed<=max_gap or not _number(old):
            previous=None
        elif previous["active"]==active:
            if old!=changed_at:
                previous=None
        elif not previous["timestamp"]<=changed_at<=now:
            previous=None
    return {"timestamp":now,"changed_at":changed_at,"active":active},previous


def observe(previous, sample, *, max_gap=90, boundary_confirmed=False, thermal_confirmed=False):
    """Pure transition tracker for regularly sampled binary state.

    A cycle must have an observed off->on->off sequence with no invalid
    readings or excessive sampling gaps. Counter differences are optional
    and require monotonic readings throughout, with a confirmed boundary.
    Durations and energy are sampled estimates, not exact event timestamps.
    Returns (new_state, completed_event_or_none), without mutating inputs.
    """
    stamp, active = sample.get('timestamp'), sample.get('active')
    if not _number(stamp) or type(active) is not bool:
        return None, None
    old = previous or {}
    if previous and not 0 < stamp - old['timestamp'] <= max_gap:
        old = {}
    energy = sample.get('electric_kwh')
    energy = energy if _number(energy) and energy >= 0 else None
    supply = sample.get('supply_c')
    supply = supply if _number(supply) else None
    thermal = sample.get('thermal_w')
    thermal = thermal if _number(thermal) and thermal_confirmed is True else None
    state = {'timestamp': stamp, 'active': active, 'electric_kwh': energy,
             'supply_c': supply, 'thermal_w': thermal, 'start': None}
    if active and old.get('active') is False:
        state['start'] = {'timestamp': stamp, 'electric_kwh': energy,
                          'energy_valid': boundary_confirmed is True and energy is not None,
                          'supply_start_c': supply, 'supply_min_c': supply,
                          'pre_defrost_supply_c': old.get('supply_c'),
                          'thermal_valid': thermal is not None, 'thermal_extracted_kwh': 0.0}
    elif old.get('active') is True and old.get('start') is not None:
        start = dict(old['start'])
        start['energy_valid'] = (start['energy_valid'] and boundary_confirmed is True
                                 and _delta(old.get('electric_kwh'), energy) is not None)
        loss = negative_heat_kwh(old.get('thermal_w'), thermal, stamp-old['timestamp'])
        start['thermal_valid'] = start['thermal_valid'] and loss is not None
        if start['thermal_valid']:
            start['thermal_extracted_kwh'] += loss
        if active:
            if supply is not None:
                prior = start['supply_min_c']
                start['supply_min_c'] = supply if prior is None else min(prior, supply)
            state['start'] = start
        else:
            initial, minimum = start['supply_start_c'], start['supply_min_c']
            event = {'start': start['timestamp'], 'end': stamp, 'duration_s': stamp-start['timestamp'],
                     'electric_kwh': _delta(start['electric_kwh'], energy) if start['energy_valid'] else None,
                     'observed_supply_drop_c': initial-minimum if initial is not None and minimum is not None else None,
                     'pre_defrost_supply_c': start['pre_defrost_supply_c'],
                     'supply_end_c': supply,
                     'thermal_extracted_kwh': start['thermal_extracted_kwh'] if start['thermal_valid'] else None,
                     'sampled_estimate': True}
            return state, event
    return state, None
