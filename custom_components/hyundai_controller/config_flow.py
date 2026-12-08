"""Choose the existing 3DS bridge by its device name."""
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr, entity_registry as er, selector

from . import DOMAIN
from .thermal_model import parse_circuits


def bridge_options(hass):
    entities = er.async_get(hass)
    devices = dr.async_get(hass)
    options = []
    suffix = "_water_outlet_temperature"
    for entity_id in sorted(hass.states.async_entity_ids("sensor")):
        if not entity_id.endswith(suffix):
            continue
        prefix = entity_id.split(".", 1)[1].removesuffix(suffix)
        if hass.states.get(f"select.{prefix}_operational_mode") is None:
            continue
        entity = entities.async_get(entity_id)
        device = devices.async_get(entity.device_id) if entity and entity.device_id else None
        name = (device.name_by_user or device.name) if device else None
        options.append({"value": prefix, "label": f"{name} · {prefix}" if name else prefix})
    return options


class HyundaiControllerFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        from .thermelyvo_bridge import available
        if available():
            from .thermelyvo_engine.unified_options import make_options
            return make_options(SourceOptions)()
        return SourceOptions()

    async def async_step_user(self, user_input=None):
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        if user_input is not None and "prefix" in user_input:
            return self._bridge_form("user", user_input)
        return self.async_show_menu(step_id="user", menu_options=["universal", "midea_legacy"])

    async def async_step_universal(self, user_input=None):
        """No heat-pump bridge required; configure equipment in the shared catalog."""
        return self.async_create_entry(title="Termic Hub", data={"prefix": "", "source_mode": "universal"})

    async def async_step_midea_legacy(self, user_input=None):
        return self._bridge_form("midea_legacy", user_input)

    async def async_step_reconfigure(self, user_input=None):
        if self._get_reconfigure_entry().data.get("source_mode") == "universal":
            return self.async_abort(reason="use_source_catalog")
        return self._bridge_form("reconfigure", user_input)

    def _bridge_form(self, step_id, user_input):
        entry = self._get_reconfigure_entry() if step_id == "reconfigure" else None
        options = bridge_options(self.hass)
        errors = {}
        if user_input is not None:
            prefix = user_input["prefix"].strip()
            if prefix and self.hass.states.get(f"sensor.{prefix}_water_outlet_temperature") is not None:
                if entry:
                    return self.async_update_reload_and_abort(entry, data_updates={"prefix": prefix})
                return self.async_create_entry(title="Termic Hub", data={"prefix": prefix})
            errors["prefix"] = "missing_bridge"
        default = entry.data["prefix"] if entry else None
        if not default and len(options) == 1:
            default = options[0]["value"]
        key = vol.Required("prefix", default=default) if default else vol.Required("prefix")
        control = selector.SelectSelector(selector.SelectSelectorConfig(
            options=options, mode=selector.SelectSelectorMode.DROPDOWN, custom_value=True
        )) if options else str
        return self.async_show_form(step_id=step_id, errors=errors, data_schema=vol.Schema({key: control}))


class SourceOptions(config_entries.OptionsFlowWithReload):
    """Edit one source per flow, preserving other options."""

    async def async_step_init(self, user_input=None):
        steps = ["pump", "meter", "temperature", "learning", "thermal_power"] if self.config_entry.data.get("prefix") else ["temperature"]
        if self.config_entry.options.get("temperatures"):
            steps.extend(["rename", "remove", "room_thermal", "thermal_revision"])
        if self.config_entry.options.get("thermelyvo_embedded") and hasattr(self, "async_step_thermelyvo_native"):
            steps.append("thermelyvo_native")
        return self.async_show_menu(step_id="init", menu_options=steps)

    async def async_step_pump(self, user_input=None):
        errors = {}
        if user_input is not None:
            name = user_input["pump_name"].strip()
            if name:
                return self.save(pump_name=name)
            errors["pump_name"] = "empty_name"
        schema = vol.Schema({vol.Required("pump_name", default=self.config_entry.options.get("pump_name", "Hyundai")): str})
        return self.async_show_form(step_id="pump", errors=errors, data_schema=schema)

    async def async_step_learning(self, user_input=None):
        if user_input is not None:
            return self.save(**user_input)
        schema = vol.Schema({
            vol.Required("learning",default=self.config_entry.options.get("learning",True)): bool,
            vol.Required("comfort",default=self.config_entry.options.get("comfort",22.0)):
                vol.All(vol.Coerce(float),vol.Range(min=10,max=30)),
        })
        return self.async_show_form(step_id="learning",data_schema=schema)

    async def async_step_thermal_power(self,user_input=None):
        errors={}
        if user_input is not None:
            eid=user_input.get("thermal_power_sensor","")
            state=self.hass.states.get(eid) if eid else None
            if not eid or (state and state.attributes.get("unit_of_measurement") in ("W","kW")):
                return self.save(thermal_power_sensor=eid)
            errors["thermal_power_sensor"]="power_unit"
        schema=vol.Schema({vol.Optional("thermal_power_sensor"):selector.EntitySelector(selector.EntitySelectorConfig(domain="sensor",device_class="power"))})
        return self.async_show_form(step_id="thermal_power",errors=errors,data_schema=self.add_suggested_values_to_schema(schema,self.config_entry.options))

    async def async_step_room_thermal(self,user_input=None):
        sources=self.config_entry.options.get("temperatures",{})
        if not sources:
            return self.async_abort(reason="no_sources")
        choices=[{"value":eid,"label":name} for eid,name in sources.items()]
        if user_input is None:
            return self.async_show_form(step_id="room_thermal",data_schema=vol.Schema({
                vol.Required("source"):selector.SelectSelector(selector.SelectSelectorConfig(options=choices))
            }))
        self.room_source=user_input["source"]
        return await self.async_step_room_values()

    async def async_step_room_values(self,user_input=None):
        config=dict(self.config_entry.options.get("room_config",{}))
        source=self.room_source
        old=config.get(source,{})
        errors={}
        if user_input is not None:
            try:
                circuits=parse_circuits(user_input.get("circuits",""))
                used={k for eid,cfg in config.items() if eid!=source and eid in self.config_entry.options.get("temperatures",{}) for k in cfg.get("circuits",{})}
                if used.intersection(circuits):
                    raise ValueError("duplicate")
                config[source]={"target":user_input["target"],"circuits":circuits}
                return self.save(room_config=config)
            except (TypeError,ValueError):
                errors["circuits"]="invalid_circuits"
        schema=vol.Schema({
            vol.Required("target",default=old.get("target",self.config_entry.options.get("comfort",22.0))):vol.All(vol.Coerce(float),vol.Range(min=10,max=30)),
            vol.Optional("circuits",default=",".join(f"{k}:{v}" for k,v in old.get("circuits",{}).items())):str,
        })
        return self.async_show_form(step_id="room_values",errors=errors,data_schema=schema)

    async def async_step_thermal_revision(self,user_input=None):
        if user_input is not None:
            from datetime import datetime, timezone
            return self.save(thermal_revision=datetime.now(timezone.utc).isoformat()+" | "+user_input["note"].strip())
        return self.async_show_form(step_id="thermal_revision",data_schema=vol.Schema({vol.Required("note"):vol.All(str,vol.Length(min=1,max=160))}))

    def save(self, **updates):
        return self.async_create_entry(data={**self.config_entry.options, **updates}, title="")

    async def async_step_meter(self, user_input=None):
        errors = {}
        if user_input is not None:
            meter = user_input.get("meter", "")
            state = self.hass.states.get(meter) if meter else None
            if not meter or (state and state.attributes.get("unit_of_measurement") in ("Wh", "kWh", "MWh")):
                return self.save(meter=meter)
            errors["meter"] = "energy_unit"
        schema = vol.Schema({vol.Optional("meter"): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="sensor",device_class="energy")
        )})
        return self.async_show_form(step_id="meter", errors=errors,
            data_schema=self.add_suggested_values_to_schema(schema, self.config_entry.options))

    async def async_step_temperature(self, user_input=None):
        sensors = dict(self.config_entry.options.get("temperatures", {}))
        errors = {}
        if user_input is not None:
            source, name = user_input["source"], user_input["name"].strip()
            mean_id = er.async_get(self.hass).async_get_entity_id(
                "sensor", DOMAIN, f"{self.config_entry.entry_id}_indoor_mean"
            )
            if source == mean_id:
                errors["source"] = "self_reference"
            elif source in sensors:
                errors["source"] = "duplicate"
            elif not name:
                errors["name"] = "empty_name"
            else:
                sensors[source] = name
                return self.save(temperatures=sensors)
        schema = vol.Schema({
            vol.Required("source"): selector.EntitySelector(selector.EntitySelectorConfig(
                filter=[{"domain":"sensor","device_class":"temperature"},{"domain":"climate"}]
            )),
            vol.Required("name"): str,
        })
        return self.async_show_form(step_id="temperature",errors=errors,
            data_schema=self.add_suggested_values_to_schema(schema,user_input or {}))

    async def async_step_rename(self, user_input=None):
        return self.modify_source("rename", user_input)

    async def async_step_remove(self, user_input=None):
        return self.modify_source("remove", user_input)

    def modify_source(self, step, user_input):
        sensors = dict(self.config_entry.options.get("temperatures", {}))
        errors = {}
        if not sensors:
            return self.async_abort(reason="no_sources")
        if user_input is not None:
            source = user_input["source"]
            if source not in sensors:
                errors["source"] = "missing_source"
            elif step == "rename" and not user_input["name"].strip():
                errors["name"] = "empty_name"
            else:
                if step == "rename":
                    sensors[source] = user_input["name"].strip()
                else:
                    del sensors[source]
                    cfg=dict(self.config_entry.options.get("room_config",{}));cfg.pop(source,None)
                    return self.save(temperatures=sensors,room_config=cfg)
                return self.save(temperatures=sensors)
        choices = [{"value": key, "label": f"{name} · {key}"} for key,name in sensors.items()]
        schema = {vol.Required("source"): selector.SelectSelector(selector.SelectSelectorConfig(
            options=choices,mode=selector.SelectSelectorMode.DROPDOWN))}
        if step == "rename":
            schema[vol.Required("name")] = str
        return self.async_show_form(step_id=step,errors=errors,data_schema=vol.Schema(schema))
