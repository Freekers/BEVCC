"""Instellen via de gebruikersinterface: cookie van Balans en het EVCC-laadpunt."""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType
from homeassistant.helpers.update_coordinator import UpdateFailed

from .const import CONF_COOKIE, CONF_LAADPUNT, CONF_PREFIX, DOMAIN, NAAM
from .coordinator import haal_balans
from .migratie import oud_package_actief, ruim_oude_entiteiten_op

COOKIE = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))
SCHEMA = vol.Schema({
    vol.Required(CONF_COOKIE): COOKIE,
    vol.Required(CONF_PREFIX, default="evcc"): str,
    vol.Required(CONF_LAADPUNT): str,
})
REAUTH = vol.Schema({vol.Required(CONF_COOKIE): COOKIE})


class BevccConfigFlow(ConfigFlow, domain=DOMAIN):
    """Eén BEVCC per Home Assistant."""

    VERSION = 1

    async def _controleer(self, data: dict[str, Any], laadpunt: bool = True) -> dict[str, str]:
        fouten: dict[str, str] = {}
        if laadpunt:
            prefix, lp = data[CONF_PREFIX].strip(), data[CONF_LAADPUNT].strip()
            if self.hass.states.get(f"select.{prefix}_{lp}_mode") is None:
                fouten[CONF_LAADPUNT] = "laadpunt_onbekend"
        try:
            antwoord = await haal_balans(self.hass, data[CONF_COOKIE].strip())
        except UpdateFailed:
            fouten["base"] = "geen_verbinding"
        else:
            if antwoord is None:
                fouten[CONF_COOKIE] = "cookie_ongeldig"
        return fouten

    @staticmethod
    def _schoon(data: dict[str, Any]) -> dict[str, Any]:
        return {k: v.strip() if isinstance(v, str) else v for k, v in data.items()}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        if oud_package_actief(self.hass):
            # Het YAML-package (1.x) draait nog: eerst dat weg, anders sturen er twee
            return self.async_abort(reason="oud_package_actief")
        fouten: dict[str, str] = {}
        if user_input is not None:
            fouten = await self._controleer(user_input)
            if not fouten:
                ruim_oude_entiteiten_op(self.hass)
                return self.async_create_entry(title=NAAM, data=self._schoon(user_input))
        return self.async_show_form(step_id="user", errors=fouten,
                                    data_schema=self.add_suggested_values_to_schema(SCHEMA, user_input or {}))

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self._get_reconfigure_entry()
        fouten: dict[str, str] = {}
        if user_input is not None:
            fouten = await self._controleer(user_input)
            if not fouten:
                return self.async_update_reload_and_abort(entry, data_updates=self._schoon(user_input))
        return self.async_show_form(step_id="reconfigure", errors=fouten,
                                    data_schema=self.add_suggested_values_to_schema(SCHEMA, user_input or dict(entry.data)))

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        fouten: dict[str, str] = {}
        if user_input is not None:
            fouten = await self._controleer(user_input, laadpunt=False)
            if not fouten:
                return self.async_update_reload_and_abort(self._get_reauth_entry(),
                                                          data_updates=self._schoon(user_input))
        return self.async_show_form(step_id="reauth_confirm", data_schema=REAUTH, errors=fouten)
