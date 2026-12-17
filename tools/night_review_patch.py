"""Reproducible bounded history and hourly shadow-review patch."""
from pathlib import Path
from shutil import copy2


def edit(target, filename, replacements):
    path = target / filename
    text = path.read_text()
    for before, after in replacements:
        if text.count(before) != 1:
            raise ValueError(f"night review patch anchor mismatch: {filename}: {before[:80]}")
        text = text.replace(before, after, 1)
    path.write_text(text)


def apply(target):
    source = Path(__file__).parent
    for name in ("night_cycle.py", "night_balance.py", "night_review_runtime.py"):
        copy2(source / name, target / name)
    edit(target, "history.py", [
        ("RETENTION_DAYS = 8", "from .night_cycle import MAX_SECONDS, RETENTION_GRACE_SECONDS\n\nRETENTION_DAYS = MAX_SECONDS // 86400"),
        ("cutoff = slot - RETENTION_DAYS * 86400", "cutoff = slot - RETENTION_DAYS * 86400 - RETENTION_GRACE_SECONDS"),
    ])
    edit(target, "intelligence_monitor.py", [
        ("            report=make_report(self.topology,self.epoch,self.start,self.pending,journal.entries,advice,",
         "            if advice:\n"
         "                try:\n"
         "                    from .night_review_runtime import attach_night_review\n"
         "                    since=history.configuration_since if history.configuration_hash == history.fingerprint(self.topology) else None\n"
         "                    attach_night_review(self.topology,history.data,end,entries,since,advice,\n"
         "                                        tz=dt_util.get_time_zone(self.hass.config.time_zone))\n"
         "                except Exception:\n"
         "                    import logging\n"
         "                    logging.getLogger(__name__).exception(\"Night review failed; preserving hourly report\")\n"
         "                    for row in advice.values():\n"
         "                        row[\"night_review\"]={\"status\":\"analysis_error\",\"shadow\":True}\n"
         "            report=make_report(self.topology,self.epoch,self.start,self.pending,journal.entries,advice,"),
    ])
    edit(target, "intelligence.py", [
        ('"primary_review","observation_gaps") if k in a}',
         '"primary_review","observation_gaps","night_cycle","night_review") if k in a}'),
    ])
