"""Append-only journal with durable, serialized writes via an injected store."""
from copy import deepcopy
import asyncio
from datetime import datetime, timezone
from uuid import uuid4
from .thermal_scope import hydraulic_fingerprint

from .journal import make_snapshot
from .hydraulic_workflow import current_reference, complete, circuit_ids
from .hydraulic_runtime import close_windows
from .adjustment_memory import make_review


class HydraulicJournal:
    def __init__(self, store):
        self.store = store
        self.entries = []
        self.reviews = []
        self.adjustment_session = None
        self.unchanged_at = {}
        self.valve_positions = {}
        self.lock = asyncio.Lock()
        self.closed = False

    async def async_load(self):
        data = await self.store.async_load()
        if data is not None:
            if not isinstance(data, dict) or not isinstance(data.get("entries"), list):
                raise ValueError("invalid_journal")
            reviews = data.get("reviews", [])
            if not isinstance(reviews, list) or any(not isinstance(r, dict) or not isinstance(r.get("effect"), dict) for r in reviews):
                raise ValueError("invalid_adjustment_reviews")
            self.entries = data["entries"]
            self.reviews = reviews
            self.adjustment_session = data.get("adjustment_session")
            self.unchanged_at = data.get("unchanged_at", {})
            self.valve_positions = data.get("valve_positions", {})
            if not isinstance(self.valve_positions,dict):raise ValueError("invalid_valve_positions")
            if self.adjustment_session is not None and not isinstance(self.adjustment_session, dict):
                raise ValueError("invalid_adjustment_session")
            if not isinstance(self.unchanged_at, dict):
                raise ValueError("invalid_unchanged_confirmation")

    async def _save_state(self, entries, reviews, session, unchanged, positions=None):
        await self.store.async_save({"entries": entries, "reviews": reviews,
            "adjustment_session": session, "unchanged_at": unchanged,
            "valve_positions":self.valve_positions if positions is None else positions})

    async def async_set_valve_positions(self, topology, manifold_id, fully_open_ids, expected_ids, *, confirmed=False):
        """Declare existing valve positions without declaring a physical intervention."""
        from .valve_limits import update_positions, full_ids
        async with self.lock:
            if self.closed or self.adjustment_session is not None or confirmed is not True:
                raise ValueError("position_confirmation_required")
            if set(expected_ids)!=full_ids(topology,manifold_id,self.valve_positions):
                raise ValueError("valve_positions_changed")
            updated=update_positions(topology,manifold_id,self.valve_positions,fully_open_ids)
            await self._save_state(self.entries,self.reviews,self.adjustment_session,self.unchanged_at,updated)
            self.valve_positions=updated
            return deepcopy(updated)

    async def async_session_action(self, topology, manifold_id, action, *, token=None,
                                   confirmed=False, advice=None, now=None):
        """One persistent session per entry. No intervention until final append."""
        async with self.lock:
            if self.closed:
                raise ValueError("journal_closed")
            now=now or datetime.now(timezone.utc)
            if not any(m["id"]==manifold_id for m in topology["manifolds"]):
                raise ValueError("invalid_manifold")
            current=self.adjustment_session
            unchanged=dict(self.unchanged_at)
            if action=="continue":
                if current is not None or confirmed is not True:
                    raise ValueError("active_session_or_confirmation_required")
                unchanged[manifold_id]=now.isoformat()
                updated=None
            elif action=="start":
                if current is not None:
                    if current["manifold_id"]==manifold_id:
                        return deepcopy(current)
                    raise ValueError("adjustment_session_active")
                ref=current_reference(topology,manifold_id,self.entries)
                if ref is None:
                    raise ValueError("initial_reference_required")
                updated={"token":uuid4().hex,"manifold_id":manifold_id,
                    "reference_id":ref["id"],"reference_flows_lmin":deepcopy(ref["flows_lmin"]),
                    "topology_signature":hydraulic_fingerprint(topology),
                    "started_at":now.isoformat(),"stage":"adjusting",
                    "advice":deepcopy(advice or {})}
            elif action in ("ready","cancel"):
                if not current or current["token"]!=token or current["manifold_id"]!=manifold_id:
                    raise ValueError("adjustment_session_changed")
                if confirmed is not True:
                    raise ValueError("confirmation_required")
                if action=="cancel":
                    updated=None
                else:
                    if current["topology_signature"]!=hydraulic_fingerprint(topology):
                        raise ValueError("configuration_changed")
                    if current["stage"]=="reading":
                        return deepcopy(current)
                    updated={**current,"stage":"reading","reading_started_at":now.isoformat()}
            else:
                raise ValueError("invalid_session_action")
            await self._save_state(self.entries,self.reviews,updated,unchanged)
            self.adjustment_session=updated
            self.unchanged_at=unchanged
            return deepcopy(updated)

    async def async_migrate_hydraulic_identity(self, topology):
        """Persist only provably compatible legacy rows; never guess topology."""
        from .thermal_scope import legacy_fingerprint, hydraulic_fingerprint
        async with self.lock:
            old=legacy_fingerprint(topology)
            new=hydraulic_fingerprint(topology)
            rows=deepcopy(self.entries)
            count=0
            for row in rows:
                info=row.get("context",{}).get("source_flow",{})
                if info.get("topology_signature")==old:
                    info["legacy_topology_signature"]=old
                    info["topology_signature"]=new
                    count+=1
            if count:
                await self._save_state(rows,self.reviews,self.adjustment_session,self.unchanged_at)
                self.entries=rows
            return count

    def recent(self, limit=100):
        return deepcopy(self.entries[-limit:])

    async def async_append(self, topology, manifold_id, readings, *, previous_id=None,
                           context=None, hub_workflow=False, session_token=None, fully_open_ids=None, **kwargs):
        async with self.lock:
            if self.closed:
                raise ValueError("journal_closed")
            session=self.adjustment_session
            if session is not None or session_token is not None:
                if (not session or session_token!=session["token"] or session["manifold_id"]!=manifold_id
                        or session["stage"]!="reading" or not hub_workflow or kwargs.get("phase")!="adjustment"
                        or previous_id!=session["reference_id"] or session["topology_signature"]!=hydraulic_fingerprint(topology)):
                    raise ValueError("adjustment_session_changed")
                from .hydraulic_workflow import valid
                if not valid(kwargs.get("source_total_m3h")) or kwargs["source_total_m3h"]<=0:
                    raise ValueError("source_flow_required")
            previous = next((s for s in self.entries if s["id"] == previous_id), None)
            if previous_id is not None and previous is None:
                raise ValueError("missing_before")
            snapshot = make_snapshot(topology, manifold_id, readings, previous=previous, **kwargs)
            if hub_workflow:
                ids=circuit_ids(topology,manifold_id)
                ref=current_reference(topology,manifold_id,self.entries)
                if not complete(snapshot,ids):
                    raise ValueError("all_circuit_readings_required")
                if ref is None and snapshot["phase"]!="before":
                    raise ValueError("initial_reference_required")
                if ref is not None and snapshot["phase"]=="before":
                    raise ValueError("reference_exists")
                if snapshot["phase"]=="observation" and not (context or {}).get("source_flow",{}).get("unchanged_valves"):
                    raise ValueError("unchanged_valves_confirmation_required")
                if snapshot["phase"]=="adjustment" and previous_id!=(ref or {}).get("id"):
                    raise ValueError("reference_changed")
            snapshot["context"] = deepcopy(context or {})
            if session:
                snapshot["context"]["adjustment_session"]=deepcopy(session)
                if sum(snapshot["flows_lmin"].values())<=0:
                    raise ValueError("positive_manifold_total_required")
            from .valve_limits import update_positions, full_ids
            positions=deepcopy(self.valve_positions)
            old=full_ids(topology,manifold_id,positions)
            if fully_open_ids is not None:
                if not hub_workflow or snapshot["phase"] not in ("before","adjustment","after"):
                    raise ValueError("valve_position_requires_adjustment")
                positions=update_positions(topology,manifold_id,positions,fully_open_ids)
                if snapshot["phase"]!="before" and not (old ^ set(fully_open_ids)) <= set(snapshot["adjusted_circuit_ids"]):
                    raise ValueError("mark_directly_adjusted_valves")
            elif snapshot["phase"] in ("adjustment","after"):
                # Legacy clients cannot establish the new end stop of a moved valve.
                moved=set(snapshot["adjusted_circuit_ids"]) or circuit_ids(topology,manifold_id)
                for cid in moved:positions.pop(cid,None)
            snapshot["fully_open_circuit_ids"]=sorted(full_ids(topology,manifold_id,positions))
            updated = [*self.entries, snapshot]
            await self._save_state(updated,self.reviews,None if session else self.adjustment_session,self.unchanged_at,positions)
            self.entries = updated
            self.valve_positions=positions
            if session:
                self.adjustment_session=None
            return deepcopy(snapshot)

    async def async_review(self, evaluate, *, snapshot_id, token, decision, confirmed, epoch, now):
        """Recompute under the journal lock, persist before publishing."""
        async with self.lock:
            if self.closed:
                raise ValueError("journal_closed")
            effect = evaluate(self.entries)
            if any(r["snapshot_id"] == snapshot_id and r["effect"].get("evaluation_basis")==effect.get("evaluation_basis") for r in self.reviews):
                raise ValueError("adjustment_already_reviewed")
            if effect.get("snapshot_id") != snapshot_id:
                raise ValueError("adjustment_changed")
            record = make_review(effect, token=token, decision=decision,
                                 confirmed=confirmed, epoch=epoch, now=now)
            updated = [*self.reviews, record]
            await self._save_state(self.entries,updated,self.adjustment_session,self.unchanged_at)
            self.reviews = updated
            return deepcopy(record)

    async def async_close(self):
        async with self.lock:
            self.closed = True
            close_windows(self)
