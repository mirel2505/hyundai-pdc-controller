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
        # User decision per room: "confirmed_ok" | "excluded" (A8). The
        # panel still has to expose the buttons; the data path is ready.
        self.room_quality_overrides = {}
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
            overrides = data.get("room_quality_overrides", {})
            if not isinstance(overrides, dict) or any(
                    v not in ("confirmed_ok", "excluded") for v in overrides.values()):
                raise ValueError("invalid_room_quality_overrides")
            self.room_quality_overrides = overrides
            if self.adjustment_session is not None and not isinstance(self.adjustment_session, dict):
                raise ValueError("invalid_adjustment_session")
            if not isinstance(self.unchanged_at, dict):
                raise ValueError("invalid_unchanged_confirmation")

    async def _save_state(self, entries, reviews, session, unchanged, positions=None,
                          overrides=None):
        await self.store.async_save({"entries": entries, "reviews": reviews,
            "adjustment_session": session, "unchanged_at": unchanged,
            "room_quality_overrides": self.room_quality_overrides
                if overrides is None else overrides,
            "valve_positions":self.valve_positions if positions is None else positions})

    async def async_set_room_quality_override(self, room_id, decision, *, confirmed=False):
        """Persist the user's call on a suspect sensor: trust it or exclude
        the room. ``decision=None`` clears a previous override."""
        async with self.lock:
            if self.closed or confirmed is not True or not isinstance(room_id, str) or not room_id:
                raise ValueError("room_quality_confirmation_required")
            if decision not in ("confirmed_ok", "excluded", None):
                raise ValueError("invalid_room_quality_override")
            updated = dict(self.room_quality_overrides)
            if decision is None:
                updated.pop(room_id, None)
            else:
                updated[room_id] = decision
            await self._save_state(self.entries, self.reviews,
                                   self.adjustment_session, self.unchanged_at,
                                   overrides=updated)
            self.room_quality_overrides = updated
            return deepcopy(updated)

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
            from .adjustment_session import session_status
            expired = bool(current) and session_status(
                current, now.timestamp())["expired"]
            if action=="continue":
                if (current is not None and not expired) or confirmed is not True:
                    raise ValueError("active_session_or_confirmation_required")
                unchanged[manifold_id]=now.isoformat()
                updated=None
            elif action=="start":
                if current is not None and not expired:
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
                if expired:
                    # Forgotten session abandoned visibly, not silently.
                    updated["abandoned_expired_session"]={
                        "manifold_id":current.get("manifold_id"),
                        "started_at":current.get("started_at")}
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
            if session is not None and session_token is None:
                # An expired, forgotten session must not block recording
                # flows forever; it is abandoned (and cleared on save).
                from .adjustment_session import session_status
                if session_status(session)["expired"]:
                    session=None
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
                # Freeze what the algorithm recommended when the session
                # opened, per circuit, next to what was physically done
                # (adjusted_circuit_ids / flow_changes). The journal then
                # shows recommendation vs action without relying on the
                # user's memory or notes.
                recommended={}
                for room_id,row in (session.get("advice") or {}).get("rooms",{}).items():
                    if not isinstance(row,dict):
                        continue
                    candidate=(row.get("review_candidate") or {}).get("direction")
                    for circuit in row.get("circuits") or []:
                        if circuit.get("manifold_id") not in (None,manifold_id):
                            continue
                        recommended[circuit["id"]]={
                            "room_id":room_id,
                            "direction":row.get("direction"),
                            "candidate_direction":candidate,
                            "confidence":row.get("confidence"),
                            "direction_limit":circuit.get("direction_limit")}
                if recommended:
                    snapshot["recommended_directions"]=recommended
                if sum(snapshot["flows_lmin"].values())<=0:
                    raise ValueError("positive_manifold_total_required")
            from .valve_limits import update_positions, full_ids
            positions=deepcopy(self.valve_positions)
            old=full_ids(topology,manifold_id,positions)
            if fully_open_ids is not None:
                if not hub_workflow or snapshot["phase"] not in ("before","adjustment","after"):
                    raise ValueError("valve_position_requires_adjustment")
                positions=update_positions(topology,manifold_id,positions,fully_open_ids)
                unmarked=(old ^ set(fully_open_ids)) - set(snapshot["adjusted_circuit_ids"])
                if snapshot["phase"]!="before" and unmarked:
                    # Name the exact circuits: a generic validation error
                    # leaves the user guessing which tick is missing
                    # while the entered readings wait unsaved.
                    rooms={r["id"]:r.get("name") for r in topology.get("rooms",[])}
                    labels=[]
                    for circuit in topology.get("circuits",[]):
                        if circuit["id"] in unmarked:
                            room=rooms.get(circuit.get("room_id"))
                            labels.append("#"+str(circuit.get("position"))
                                          +(" "+room if room else ""))
                    raise ValueError("mark_directly_adjusted_valves:"
                                     +", ".join(sorted(labels)))
            elif snapshot["phase"] in ("adjustment","after"):
                # Legacy clients cannot establish the new end stop of a moved valve.
                moved=set(snapshot["adjusted_circuit_ids"]) or circuit_ids(topology,manifold_id)
                for cid in moved:positions.pop(cid,None)
            snapshot["fully_open_circuit_ids"]=sorted(full_ids(topology,manifold_id,positions))
            warnings=[]
            if snapshot["phase"] in ("adjustment","after"):
                warning=self._single_change_warning(manifold_id,snapshot)
                if warning:
                    warnings.append(warning)
            if session:
                from .adjustment_session import session_status
                stamp=datetime.fromisoformat(snapshot["timestamp"]).timestamp()
                if session_status(session,stamp)["expired"]:
                    warnings.append({"type":"adjustment_session_expired",
                                     "started_at":session.get("started_at")})
            if warnings:
                # Warning only, never a hard block (one change at a time).
                snapshot["warnings"]=warnings
                snapshot["context"]["warnings"]=deepcopy(warnings)
            updated = [*self.entries, snapshot]
            abandoned = session is None and self.adjustment_session is not None
            await self._save_state(updated,self.reviews,None if session or abandoned else self.adjustment_session,self.unchanged_at,positions)
            self.entries = updated
            self.valve_positions=positions
            if session or abandoned:
                self.adjustment_session=None
            return deepcopy(snapshot)

    def _single_change_warning(self, manifold_id, snapshot):
        """Warn when a new adjustment is recorded <48 h after the previous
        cycle anchor (initial reference or last confirmed adjustment)."""
        try:
            stamp=datetime.fromisoformat(snapshot["timestamp"]).timestamp()
        except (ValueError,TypeError,KeyError):
            return None
        anchors=[]
        for row in self.entries:
            if row.get("manifold_id")!=manifold_id:
                continue
            if row.get("phase") in ("adjustment","after"):
                anchors.append(row)
            elif row.get("phase")=="before" and not anchors:
                anchors.append(row)
        if not anchors:
            return None
        previous=anchors[-1]
        try:
            previous_at=datetime.fromisoformat(previous["timestamp"]).timestamp()
        except (ValueError,TypeError,KeyError):
            return None
        gap_hours=(stamp-previous_at)/3600
        if gap_hours>=48:
            return None
        return {"type":"single_change_too_soon",
                "hours_since_previous_adjustment":gap_hours,
                "previous_adjustment_at":previous_at,
                "recommended_wait_hours":48,
                "earliest_recommended_at":previous_at+48*3600}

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
