"""Append-only journal with durable, serialized writes via an injected store."""
from copy import deepcopy
import asyncio

from .journal import make_snapshot
from .adjustment_memory import make_review


class HydraulicJournal:
    def __init__(self, store):
        self.store = store
        self.entries = []
        self.reviews = []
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

    def recent(self, limit=100):
        return deepcopy(self.entries[-limit:])

    async def async_append(self, topology, manifold_id, readings, *, previous_id=None,
                           context=None, **kwargs):
        async with self.lock:
            if self.closed:
                raise ValueError("journal_closed")
            previous = next((s for s in self.entries if s["id"] == previous_id), None)
            if previous_id is not None and previous is None:
                raise ValueError("missing_before")
            snapshot = make_snapshot(topology, manifold_id, readings, previous=previous, **kwargs)
            snapshot["context"] = deepcopy(context or {})
            updated = [*self.entries, snapshot]
            await self.store.async_save({"entries": updated, "reviews": self.reviews})
            self.entries = updated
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
            await self.store.async_save({"entries": self.entries, "reviews": updated})
            self.reviews = updated
            return deepcopy(record)

    async def async_close(self):
        async with self.lock:
            self.closed = True
