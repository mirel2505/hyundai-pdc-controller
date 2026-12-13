"""Remove unreferenced configuration objects without touching historical stores."""
from copy import deepcopy

from .topology import COLLECTIONS, SCHEMA_VERSION, TopologyError


def remove_item(topology, collection, identifier, *, confirmed=False):
    """No cascading deletion, device commands, or reuse of retired IDs."""
    if topology.get('schema_version') != SCHEMA_VERSION or collection not in COLLECTIONS:
        raise TopologyError('invalid_schema')
    if not any(item['id'] == identifier for item in topology[collection]):
        raise TopologyError('invalid_reference')
    if confirmed is not True:
        raise TopologyError('remove_confirmation_required')
    dependencies = {
        'floors': (('rooms', 'floor_id'), ('manifolds', 'floor_id')),
        'zones': (('manifolds', 'zone_id'),),
        'rooms': (('circuits', 'room_id'), ('bindings', 'room_id')),
        'manifolds': (('circuits', 'manifold_id'),),
    }
    if any(item.get(field) == identifier
           for group, field in dependencies.get(collection, ())
           for item in topology[group]):
        raise TopologyError('object_in_use')
    linked={'sources':'source_id','zones':'zone_id','rooms':'room_id'}.get(collection)
    if linked and any(d.get(linked)==identifier for d in topology.get('hub_devices',[])):
        raise TopologyError('object_in_use')
    if collection=='sources' and any(s.get('hub_source',{}).get('parent_id')==identifier for s in topology['sources']):
        raise TopologyError('object_in_use')
    if collection == 'zones' and any(r.get('hub_terminal', {}).get('zone_id') == identifier for r in topology['rooms']):
        raise TopologyError('object_in_use')
    if collection == 'zones' and any(identifier in s.get('zone_ids', []) for s in topology['sources']):
        raise TopologyError('object_in_use')
    if collection == 'rooms' and any(identifier in r.get('advanced_context',{}).get('neighbors',{}) for r in topology['rooms'] if r['id']!=identifier):
        raise TopologyError('object_in_use')
    # Telemetry belongs to the removed object only; remove its associations,
    # not the HA entities or archived observations. No other object is removed.
    data = deepcopy(topology)
    data[collection] = [item for item in data[collection] if item['id'] != identifier]
    if 'telemetry' in data:
        data['telemetry'] = [b for b in data['telemetry']
                             if (b['group'], b['owner_id']) != (collection, identifier)]
    return data


def remove_room_configuration(topology, identifier, *, confirmed=False, sensor_target=None, binding_id=None):
    """Retire a room without physical loops, optionally transferring one sensor.

    All validation precedes the single topology update. HA entities and
    historical stores are untouched; sensor identity/calibration is retained
    when transferred. Existing physical rooms, loops and IDs are not merged.
    """
    if confirmed is not True:
        raise TopologyError("remove_confirmation_required")
    room=next((r for r in topology["rooms"] if r["id"]==identifier),None)
    if room is None:
        raise TopologyError("invalid_reference")
    if any(c.get("room_id")==identifier for c in topology["circuits"]):
        raise TopologyError("room_has_circuits")
    data=deepcopy(topology)
    bindings=[b for b in data["bindings"] if b["room_id"]==identifier]
    if sensor_target is not None or binding_id is not None:
        target=next((r for r in data["rooms"] if r["id"]==sensor_target and r["id"]!=identifier),None)
        chosen=next((b for b in bindings if b["id"]==binding_id),None)
        if target is None or chosen is None:
            raise TopologyError("invalid_reference")
        if chosen["entity_id"]==data.get("outdoor_entity_id"):
            raise TopologyError("duplicate_entity")
        # Transfer is an explicit replacement of the target temperature
        # sensor set. Never average an old, unintended sensor with the new one.
        data["bindings"]=[b for b in data["bindings"] if b["room_id"] not in (identifier,sensor_target)]
        chosen["room_id"]=sensor_target
        data["bindings"].append(chosen)
    else:
        data["bindings"]=[b for b in data["bindings"] if b["room_id"]!=identifier]
    # Other references (devices and physical neighbor models) still need
    # explicit resolution. Removing only sensor/telemetry associations is safe.
    return remove_selection(data,"rooms",[identifier],confirmed=True)


def removal_preview(topology, collection, identifiers):
    """Show the exact selected objects and any blocking references."""
    if collection not in COLLECTIONS or not isinstance(identifiers, list) or not identifiers:
        raise TopologyError('invalid_reference')
    chosen = set(identifiers)
    if len(chosen) != len(identifiers) or not chosen <= {x['id'] for x in topology[collection]}:
        raise TopologyError('invalid_reference')
    dependencies = {
        'floors': (('rooms', 'floor_id'), ('manifolds', 'floor_id')),
        'zones': (('manifolds', 'zone_id'),),
        'rooms': (('circuits', 'room_id'), ('bindings', 'room_id')),
        'manifolds': (('circuits', 'manifold_id'),),
    }
    blockers = [item['name'] for group, field in dependencies.get(collection, ())
                for item in topology[group] if item.get(field) in chosen]
    linked={'sources':'source_id','zones':'zone_id','rooms':'room_id'}.get(collection)
    if linked: blockers.extend(d['name'] for d in topology.get('hub_devices',[]) if d.get(linked) in chosen)
    if collection=='sources': blockers.extend(s['name'] for s in topology['sources'] if s.get('hub_source',{}).get('parent_id') in chosen)
    if collection == 'rooms':
        blockers.extend(r['name'] for r in topology['rooms'] if chosen.intersection(r.get('advanced_context',{}).get('neighbors',{})))
    if collection == 'zones':
        blockers.extend(r['name'] for r in topology['rooms'] if r.get('hub_terminal', {}).get('zone_id') in chosen)
    sources = [s['name'] for s in topology['sources']
               if collection == 'zones' and chosen.intersection(s.get('zone_ids', []))]
    return {'selected': [x['name'] for x in topology[collection] if x['id'] in chosen],
            'blockers': blockers, 'sources': sources}


def remove_selection(topology, collection, identifiers, *, confirmed=False, detach_zone_sources=False):
    """Atomic batch removal. Explicitly detach unused zones from retained sources."""
    preview = removal_preview(topology, collection, identifiers)
    if confirmed is not True:
        raise TopologyError('remove_confirmation_required')
    if preview['blockers'] or (preview['sources'] and detach_zone_sources is not True):
        raise TopologyError('object_in_use')
    data = deepcopy(topology)
    if collection == 'zones':
        for source in data['sources']:
            source['zone_ids'] = [z for z in source['zone_ids'] if z not in identifiers]
    for identifier in identifiers:
        data = remove_item(data, collection, identifier, confirmed=True)
    return data
