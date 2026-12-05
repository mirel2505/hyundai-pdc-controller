"""Read-only, source-separated observations for hybrid heating."""
from statistics import median

HOUR = 3600
RETENTION = 30 * 24 * HOUR


class HybridModel:
    def __init__(self, history=None):
        self.hours = (history or {}).get("hours", [])
        self.window = []
        self.last = None

    def snapshot(self):
        return {"hours": self.hours}

    def observe(self, sample, minute=True):
        now = sample["t"]
        self.hours = [r for r in self.hours if r["t"] >= now - RETENTION]
        source = sample.get("source")
        valid = source in ("PDC", "AHS") and all(
            sample.get(k) is not None for k in ("flow", "back", "target", "outside", "key", "regime", "active")
        )
        signature = tuple(sample.get(k) for k in ("source", "key", "regime"))
        if not valid or (self.last and (
            now - self.last["t"] > 150 or signature != self.last["signature"]
            or abs(sample["target"] - self.last["target"]) > 2
        )):
            self.window = []
        self.last = {"t": now, "signature": signature, "target": sample.get("target")} if valid else None
        if not valid or not minute:
            return
        if self.window and now - self.window[-1]["t"] < 45:
            return
        if self.window and abs(sample["target"] - self.window[0]["target"]) > 2:
            self.window = []
        self.window.append(dict(sample))
        first = self.window[0]
        if now - first["t"] < HOUR:
            return
        rows = self.window
        self.window = []
        if len(rows) < 55:
            return
        active = [r for r in rows if r["active"]]
        if not active:
            return
        room_rate = None
        if all(r.get("room") is not None for r in rows):
            room_rate = (sample["room"] - first["room"]) / ((now - first["t"]) / HOUR)
        self.hours.append({
            "t": now, "key": sample["key"], "source": source, "regime": sample["regime"],
            "outside": median(r["outside"] for r in rows),
            "delta": median(r["flow"] - r["back"] for r in active),
            "gap": median(r["target"] - r["flow"] for r in active),
            "room_rate": room_rate,
            "observed_active_fraction": len(active) / len(rows),
        })

    def insights(self, sample):
        result = {}
        for source in ("PDC", "AHS"):
            rows = [r for r in self.hours if r["source"] == source and r["key"] == sample.get("key")
                    and sample.get("outside") is not None and abs(r["outside"] - sample["outside"]) <= 2]
            groups = {}
            for row in rows:
                groups.setdefault(row["regime"], []).append(row)
            result[source] = []
            for regime, group in sorted(groups.items()):
                rates = [r["room_rate"] for r in group if r["room_rate"] is not None]
                result[source].append({
                    "regime": regime, "hours": len(group),
                    "delta": round(median(r["delta"] for r in group), 1),
                    "gap": round(median(r["gap"] for r in group), 1),
                    "room_rate": round(median(rates), 2) if len(rates) >= 3 else None,
                    "observed_active_percent": round(100 * median(r["observed_active_fraction"] for r in group)),
                })
        return result
