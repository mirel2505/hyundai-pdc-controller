"""Local observations of heating and complete defrost cycles (all times UTC seconds)."""
from statistics import median

HOUR = 3600
RETENTION = 30 * 24 * HOUR


def typical(values, unit):
    values = sorted(values)
    count = len(values)
    if count < 3:
        return f"Istoric insuficient ({count}/3)."
    return f"Mediană {median(values):.1f} {unit} · interval observat {values[0]:.1f}–{values[-1]:.1f} {unit} · {count} cazuri."


class LocalModel:
    def __init__(self, history):
        self.trend = history.get("trend", [])
        self.hours = history.get("hours", [])
        self.cycles = history.get("cycles", [])
        self.window = []
        self.comfort_runs = history.get("comfort_runs", [])
        self.room_run = None
        self.pending = None
        self.last = None
        self.forecast = None

    def snapshot(self):
        return {"hours": self.hours, "cycles": self.cycles, "trend": self.trend, "comfort_runs": self.comfort_runs}

    def comparable(self, row, sample, same_curve=True):
        return (
            row["key"] == sample["key"]
            and abs(row["outside"] - sample["outside"]) <= 2
            and (not same_curve or row["curve"] == sample["curve"])
        )

    def estimate_rate(self, sample):
        if sample["room"] is None:
            return None, []
        rows = [r for r in self.hours if self.comparable(r, sample)
                and r["rate"] is not None and abs(r["start_room"] - sample["room"]) <= 0.6
                and abs(r["target"] - sample["target"]) <= 2]
        return (median(r["rate"] for r in rows) if len(rows) >= 3 else None), rows

    def observe(self, sample, minute=True, comfort=22.0):
        now = sample["t"]
        self.hours = [r for r in self.hours if r["t"] >= now - RETENTION]
        self.cycles = [r for r in self.cycles if r["t"] >= now - RETENTION]
        self.trend = [p for p in self.trend if p[0] >= now-48*HOUR]
        if minute and (not self.trend or int(now//900)>int(self.trend[-1][0]//900)):
            valid = sample["valid"]
            self.trend.append([int(now), sample["target"] if valid else None,
                               sample["flow"] if valid else None, sample.get("back") if valid else None])
        self.comfort_runs = [r for r in self.comfort_runs if r["t"] >= now - RETENTION]
        previous = self.last
        if not sample["valid"] or (previous and (
                now - previous["t"] > 150 or previous["key"] != sample["key"])):
            self.pending = None
            self.window = []
            self.forecast = None
            previous = None
            self.room_run = None
        self.last = sample if sample["valid"] else None
        if self.last:
            self.track_comfort(sample, comfort)
        if not self.last:
            return
        if previous and not previous["defrost"] and sample["defrost"]:
            self.pending = {"start": now, "ref": previous["flow"], "min": sample["flow"],
                            "outside": sample["outside"], "key": sample["key"], "end": None}
        cycle = self.pending
        if cycle:
            cycle["min"] = min(cycle["min"], sample["flow"])
            if now - cycle["start"] > 2 * HOUR or sample["ahs"]:
                self.pending = None
            elif not sample["defrost"]:
                if cycle["end"] is None:
                    cycle["end"] = now
                if sample["flow"] >= cycle["ref"] - 1:
                    self.cycles.append({"t": now, "key": cycle["key"], "outside": cycle["outside"],
                        "duration": (cycle["end"]-cycle["start"])/60,
                        "drop": max(0, cycle["ref"]-cycle["min"]),
                        "recover": (now-cycle["end"])/60})
                    self.pending = None
        # A change in the operating regime invalidates the current comparison hour.
        if sample["ahs"] or sample["mode"] != "Heat" or sample["target"] is None:
            self.window = []
            self.forecast = None
            return
        if self.window and (self.window[0]["curve"] != sample["curve"] or
                            self.window[0]["key"] != sample["key"] or
                            abs(self.window[0]["target"] - sample["target"]) > 2):
            self.window = []
            self.forecast = None
        if not minute:
            return
        if not self.window:
            rate, _ = self.estimate_rate(sample)
            self.forecast = None if rate is None else sample["room"] + rate
        self.window.append(sample)
        first = self.window[0]
        if now - first["t"] < HOUR:
            return
        duration = (now-first["t"])/HOUR
        heating = [s for s in self.window if s["compressor"] and not s["defrost"]]
        if heating and len(self.window) >= 55:
            rate = None if any(s["room"] is None for s in self.window) else (sample["room"]-first["room"])/duration
            energies = [s["energy"] for s in self.window]
            power = None
            if all(e is not None for e in energies) and all(b>=a for a,b in zip(energies,energies[1:])):
                power = (energies[-1]-energies[0])/duration
            self.hours.append({"t":now,"key":first["key"],"curve":first["curve"],
                "outside":median(s["outside"] for s in self.window),
                "target":median(s["target"] for s in heating),"gap":median(s["target"]-s["flow"] for s in heating),
                "hz":median(s["hz"] for s in heating),"water":median(s["water"] for s in heating),
                "start_room":first["room"],"rate":rate,"power":power,
                "error":abs(self.forecast-sample["room"]) if self.forecast is not None and rate is not None else None})
        self.window = []
        self.forecast = None

    def track_comfort(self, s, comfort):
        if s["room"] is None or s["mode"] != "Heat" or s["target"] is None or s["ahs"]:
            self.room_run = None
            return
        run = self.room_run
        if run and (run["curve"] != s["curve"] or abs(run["target"]-s["target"])>2
                    or run["comfort"]!=comfort or s["t"]-run["start"]>12*HOUR):
            self.room_run = None
            run = None
        if run is None:
            if s["room"] <= comfort-0.2:
                self.room_run = {k:s[k] for k in ("key","outside","curve","target","room")}
                self.room_run.update(start=s["t"], comfort=comfort)
        elif s["room"]>=comfort:
            run.update(t=s["t"], minutes=(s["t"]-run["start"])/60)
            self.comfort_runs.append(run)
            self.room_run=None

    def insights(self, s, comfort):
        if not s["valid"]:
            return {"quality":"Citiri Modbus incomplete sau prea vechi. Aștept raportări noi."}
        cycles = [r for r in self.cycles if r["key"]==s["key"] and abs(r["outside"]-s["outside"])<=2]
        result = {"quality":f"{len(self.hours)} ore și {len(self.cycles)} degivrări complete în istoricul local.",
                  "defrost":"Durată: "+typical([r["duration"] for r in cycles],"min"),
                  "recovery":"Revenire la cel mult 1 °C sub turul anterior: "+typical([r["recover"] for r in cycles],"min"),
                  "drop":"Scăderea turului: "+typical([r["drop"] for r in cycles],"°C")}
        if s["target"] is None or s["mode"]!="Heat" or s["ahs"] or s["defrost"]:
            return result
        rows=[r for r in self.hours if self.comparable(r,s) and abs(r["target"]-s["target"])<=2
              and abs(r["hz"]-s["hz"])<=10 and abs(r["water"]-s["water"])<=0.2]
        if s["compressor"]:
            result["gap"]=f"Țintă minus tur: {s['target']-s['flow']:.1f} °C acum. Istoric: "+typical([r["gap"] for r in rows],"°C")
        rate, near=self.estimate_rate(s)
        if s["room"] is None:
            result["room"]="Adaugă temperaturi interioare valide pentru estimarea confortului."
        elif s["room"]>=comfort:
            result["room"]=f"Ținta interioară de {comfort:g} °C este atinsă."
        elif rate is None or rate<0.03:
            result["room"]=f"Fără estimare de recuperare: {len(near)} ore comparabile sau încălzire prea lentă."
        else:
            eta=(comfort-s["room"])/rate
            result["room"]=(f"Spre {comfort:g} °C: aproximativ {eta:.1f} h dacă se mențin condițiile. "
                            f"Ritm median {rate:.2f} °C/h din {len(near)} ore.") if eta<=12 else "Recuperarea depășește orizontul de estimare de 12 h."
        runs=[r for r in self.comfort_runs if self.comparable(r,s) and r["comfort"]==comfort
              and s["room"] is not None and abs(r["room"]-s["room"])<=0.3 and abs(r["target"]-s["target"])<=2]
        result["measured"]="Timp efectiv până la țintă în episoade finalizate, pornite la o temperatură interioară apropiată: "+typical([r["minutes"] for r in runs],"min")
        result["error"]="Eroare absolută a predicției interioare la o oră: "+typical([r["error"] for r in near if r["error"] is not None],"°C")
        curves={}
        for r in self.hours:
            if self.comparable(r,s,False) and r["power"] is not None and r["rate"] is not None and s["room"] is not None and abs(r["start_room"]-s["room"])<=0.6:
                curves.setdefault(r["curve"],[]).append(r)
        result["curves"]=" · ".join(f"{key}: {median(r['power'] for r in rows):.2f} kWh/h, interior {median(r['rate'] for r in rows):+.2f} °C/h ({len(rows)} ore)"
                                  for key,rows in sorted(curves.items()) if len(rows)>=3) or "Aștept cel puțin trei ore comparabile pe reglaj."
        return result
