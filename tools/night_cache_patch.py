"""Install the cache helper and snapshot lifecycle hooks."""
import json
from pathlib import Path
from shutil import copy2
from night_review_patch import edit


def apply(target):
    copy2(Path(__file__).with_name("night_cache.py"), target / "night_cache.py")
    changes = json.loads("{\"history_store.py\":[[\"        self.data = {}\\n\",\"        self.data = {}\\n        self._night_cache = {}\\n\"],[\"        legacy = recommendations(topology, self.data, stamp, journal, since, reviews, valve_positions=valve_positions)\\n        try:\",\"        legacy = {z[\\\"id\\\"]: {\\\"name\\\": z[\\\"name\\\"], \\\"status\\\": \\\"insufficient_data\\\", \\\"rooms\\\": {}} for z in topology[\\\"zones\\\"]}\\n        try:\\n            legacy = recommendations(topology, self.data, stamp, journal, since, reviews, valve_positions=valve_positions)\"],[\"start_hour=hours[\\\"start\\\"], end_hour=hours[\\\"end\\\"], current_missing=missing)\",\"start_hour=hours[\\\"start\\\"], end_hour=hours[\\\"end\\\"], current_missing=missing, cache=self._night_cache)\"],[\"                self.data = saved[\\\"rooms\\\"]\",\"                self.data = saved[\\\"rooms\\\"]\\n                self._night_cache.clear()\"]]}")
    for filename, replacements in changes.items():
        edit(target, filename, replacements)
