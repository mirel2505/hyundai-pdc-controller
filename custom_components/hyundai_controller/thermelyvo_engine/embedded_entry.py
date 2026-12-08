"""Embedded entry facade. Preserve legacy room/store identity without registering
a second HA integration or replacing any existing ConfigEntry.
"""
from copy import deepcopy
from .const import DOMAIN

OPTION = "thermelyvo_embedded"


class EntryView:
    domain = DOMAIN

    def __init__(self, hass, owner_id):
        self.hass = hass
        self.owner_id = owner_id

    @property
    def owner(self):
        return self.hass.config_entries.async_get_entry(self.owner_id)

    @property
    def imported(self):
        return self.owner.options[OPTION]

    @property
    def entry_id(self):
        return self.imported["source_entry_id"]

    @property
    def title(self):
        return self.imported["title"]

    @property
    def data(self):
        return self.imported["data"]

    @property
    def options(self):
        return self.imported["options"]


def resolve_entry(hass, entry_id):
    runtime = hass.data.get(DOMAIN, {})
    if entry_id not in runtime.get("active_entries", set()):
        return None
    return runtime.get("entry_views", {}).get(entry_id)


def runtime_entries(hass):
    runtime = hass.data.get(DOMAIN, {})
    return [entry for key, entry in runtime.get("entry_views", {}).items()
            if key in runtime.get("active_entries", set())]


def update_options(hass, entry, *, options):
    owner = entry.owner
    imported = {**entry.imported, "options": deepcopy(options)}
    hass.config_entries.async_update_entry(owner, options={**owner.options, OPTION: imported})
