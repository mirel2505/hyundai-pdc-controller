"""Resolve the existing bridge without writing to it."""
import voluptuous as vol
from homeassistant import config_entries
from . import DOMAIN


class HyundaiControllerFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        errors = {}
        if user_input is not None:
            prefix = user_input["prefix"].strip()
            if self.hass.states.get(f"sensor.{prefix}_water_outlet_temperature"):
                return self.async_create_entry(title="Controller PDC Hyundai", data={"prefix": prefix})
            errors["prefix"] = "missing_bridge"
        suffix = "_water_outlet_temperature"
        prefixes = sorted(
            entity_id.split(".", 1)[1].removesuffix(suffix)
            for entity_id in self.hass.states.async_entity_ids("sensor")
            if entity_id.endswith(suffix)
            and self.hass.states.get("select." + entity_id.split(".", 1)[1].removesuffix(suffix) + "_operational_mode")
        )
        default = (user_input or {}).get("prefix", prefixes[0] if len(prefixes) == 1 else "")
        return self.async_show_form(
            step_id="user", errors=errors,
            data_schema=vol.Schema({vol.Required("prefix", default=default): str}),
        )
