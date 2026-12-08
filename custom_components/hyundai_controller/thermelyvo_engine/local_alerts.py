"""Opt-in local informational alerts; no equipment actions."""
from dataclasses import dataclass, field

@dataclass
class AlertState:
    bad_previous: set = field(default_factory=set)
    notified_bad: set = field(default_factory=set)
    previous_advice: dict = field(default_factory=dict)

    def advance(self, rooms, advice):
        # Only configured sensors; require two consecutive sampled failures.
        bad = {rid for rid, r in rooms.items() if r.get("readings") and
               any(s.get("status") != "reported" or s.get("temperature_c") is None for s in r["readings"])}
        confirmed = bad & self.bad_previous
        new_bad = confirmed - self.notified_bad
        self.notified_bad = (self.notified_bad & bad) | confirmed
        self.bad_previous = bad
        ready = {zid for zid, row in advice.items() if row.get("status") == "review_conditions"
                 and self.previous_advice.get(zid) in ("collecting","settling","insufficient_data","insufficient_block_data","weather_not_comparable")}
        self.previous_advice = {zid: row.get("status") for zid,row in advice.items()}
        return {"sensor_issue_count":len(new_bad),"review_ready_count":len(ready)}

def message(count, kind, romanian):
    if kind == "sensor_issue_count":
        return (f"{count} camere au senzori de temperatură indisponibili sau expirați la două observații consecutive. Verifică panoul THERMELYVO."
                if romanian else f"{count} rooms have unavailable or stale temperature sensors in two consecutive observations. Check THERMELYVO.")
    return (f"{count} zone au date eligibile pentru revizuirea recomandărilor. Confirmă condițiile înainte de reglaje fizice."
            if romanian else f"{count} zones have eligible data for advice review. Confirm conditions before physical adjustments.")
