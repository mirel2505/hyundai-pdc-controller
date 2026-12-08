"""Reuse every production ThermelYVO native form under the existing HA entry.
The original methods use thermal_entry instead of config_entry; the real
Termic Hub config entry remains visible to HA's options manager.
"""
from .options_flow import IrpatOptionsFlow
from .embedded_entry import EntryView, resolve_entry
from .const import DOMAIN

PREFIX = "thermelyvo_native_"


def make_options(base):
    class UnifiedOptions(base, IrpatOptionsFlow):
        _thermal_mode = False

        @property
        def thermal_entry(self):
            return EntryView(self.hass, self.config_entry.entry_id)

        async def async_step_thermelyvo_native(self, user_input=None):
            info = self.config_entry.options.get("thermelyvo_embedded", {})
            if not resolve_entry(self.hass, info.get("source_entry_id")):
                return self.async_abort(reason="thermelyvo_unavailable")
            self._thermal_mode = True
            return await IrpatOptionsFlow.async_step_init(self, user_input)

        async def async_step_init(self, user_input=None):
            if self._thermal_mode:
                return await IrpatOptionsFlow.async_step_init(self, user_input)
            return await base.async_step_init(self, user_input)

        async def async_step_remove(self, user_input=None):
            if self._thermal_mode:
                return await IrpatOptionsFlow.async_step_remove(self, user_input)
            return await base.async_step_remove(self, user_input)

        def async_show_menu(self, *, step_id=None, menu_options=None, **kwargs):
            if self._thermal_mode:
                step_id = PREFIX + step_id
                # Beta reset deliberately excluded from production configuration.
                menu_options = [PREFIX + step for step in menu_options if step != "beta_reset"]
            return super().async_show_menu(step_id=step_id, menu_options=menu_options, **kwargs)

        def async_show_form(self, *, step_id=None, **kwargs):
            if self._thermal_mode:
                step_id = PREFIX + step_id
            return super().async_show_form(step_id=step_id, **kwargs)

        def async_create_entry(self, *, title, data, **kwargs):
            if self._thermal_mode:
                # The upstream checkpoint has already committed every step.
                # Ending the flow must not reload the heat-source controller.
                self._thermal_mode = False
                return self.async_abort(reason="thermelyvo_saved")
            return super().async_create_entry(title=title, data=data, **kwargs)

    def wrap(method):
        async def step(self, user_input=None):
            if not self._thermal_mode:
                return self.async_abort(reason="thermelyvo_unavailable")
            return await method(self, user_input)
        return step

    for name in dir(IrpatOptionsFlow):
        if name.startswith("async_step_") and name != "async_step_beta_reset":
            setattr(UnifiedOptions, "async_step_" + PREFIX + name.removeprefix("async_step_"),
                    wrap(getattr(IrpatOptionsFlow, name)))
    return UnifiedOptions
