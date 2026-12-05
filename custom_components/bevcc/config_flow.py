"""Instellen via de gebruikersinterface: inloggen bij Balans Energie en het EVCC-laadpunt.

Inloggen gaat met de gebruikersnaam en het wachtwoord van het Balans-dashboard (BEVCC
logt dan zelf opnieuw in als de sessie verloopt), of geavanceerd met een vaste
sessiecookie. Instellen, opnieuw configureren en opnieuw inloggen beginnen met die keuze;
opnieuw inloggen met een wachtwoord gaat direct naar het formulier.
"""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import SOURCE_REAUTH, SOURCE_USER, ConfigEntry, ConfigFlow, ConfigFlowResult
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType

from .balans import BalansFout, BalansInlogFout, BalansNietIngelogd
from .const import CONF_COOKIE, CONF_GEBRUIKER, CONF_LAADPUNT, CONF_PREFIX, CONF_WACHTWOORD, DOMAIN, NAAM
from .coordinator import balans_klant
from .migratie import oud_package_actief, ruim_oude_entiteiten_op

INLOGWIJZE = ["inloggen", "cookie"]  # menu: de stappen hieronder
INLOGGEN = {
    vol.Required(CONF_GEBRUIKER): TextSelector(TextSelectorConfig(type=TextSelectorType.TEXT, autocomplete="username")),
    vol.Required(CONF_WACHTWOORD): TextSelector(
        TextSelectorConfig(type=TextSelectorType.PASSWORD, autocomplete="current-password")),
}
KOEKJE = {vol.Required(CONF_COOKIE): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))}
EVCC = {vol.Required(CONF_PREFIX, default="evcc"): str, vol.Required(CONF_LAADPUNT): str}
INLOGGEGEVENS = (CONF_GEBRUIKER, CONF_WACHTWOORD, CONF_COOKIE)


class BevccConfigFlow(ConfigFlow, domain=DOMAIN):
    """Eén BEVCC per Home Assistant."""

    VERSION = 1

    # --- Begin: kies hoe BEVCC inlogt ---------------------------------------------

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        if oud_package_actief(self.hass):
            # Het YAML-package (1.x) draait nog: eerst dat weg, anders sturen er twee
            return self.async_abort(reason="oud_package_actief")
        return self.async_show_menu(step_id="user", menu_options=INLOGWIJZE)

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_show_menu(step_id="reconfigure", menu_options=INLOGWIJZE)

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> ConfigFlowResult:
        if entry_data.get(CONF_GEBRUIKER):
            return await self.async_step_inloggen()
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_show_menu(step_id="reauth_confirm", menu_options=INLOGWIJZE)

    # --- De twee manieren van inloggen ----------------------------------------------

    async def async_step_inloggen(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self._formulier("inloggen", INLOGGEN, user_input)

    async def async_step_cookie(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self._formulier("cookie", KOEKJE, user_input)

    # --- Gedeeld ---------------------------------------------------------------------

    def _entry(self) -> ConfigEntry | None:
        if self.source == SOURCE_USER:
            return None
        return self._get_reauth_entry() if self.source == SOURCE_REAUTH else self._get_reconfigure_entry()

    async def _formulier(self, stap: str, velden: dict, user_input: dict[str, Any] | None) -> ConfigFlowResult:
        evcc = self.source != SOURCE_REAUTH  # opnieuw inloggen vraagt alleen de inloggegevens
        schema = vol.Schema({**velden, **EVCC} if evcc else velden)
        entry = self._entry()
        fouten: dict[str, str] = {}
        if user_input is not None:
            data = {k: v.strip() if isinstance(v, str) and k != CONF_WACHTWOORD else v for k, v in user_input.items()}
            fouten = await self._controleer(data, laadpunt=evcc)
            if not fouten:
                if entry is None:
                    ruim_oude_entiteiten_op(self.hass)
                    return self.async_create_entry(title=NAAM, data=data)
                # Alleen de gekozen manier van inloggen blijft bewaard
                behouden = {k: v for k, v in entry.data.items() if k not in INLOGGEGEVENS}
                return self.async_update_reload_and_abort(entry, data={**behouden, **data})
        voorstel = dict(user_input or {})
        if user_input is None and entry is not None:
            voorstel = {k: v for k, v in entry.data.items() if k != CONF_WACHTWOORD or self.source != SOURCE_REAUTH}
        return self.async_show_form(step_id=stap, errors=fouten,
                                    data_schema=self.add_suggested_values_to_schema(schema, voorstel))

    async def _controleer(self, data: dict[str, Any], laadpunt: bool) -> dict[str, str]:
        fouten: dict[str, str] = {}
        if laadpunt and self.hass.states.get(f"select.{data[CONF_PREFIX]}_{data[CONF_LAADPUNT]}_mode") is None:
            fouten[CONF_LAADPUNT] = "laadpunt_onbekend"
        klant = balans_klant(self.hass, data)
        try:
            await klant.prijzen()
        except BalansInlogFout:
            fouten["base"] = "inlog_ongeldig"
        except BalansNietIngelogd:
            if klant.met_wachtwoord:
                fouten["base"] = "geen_gegevens"
            else:
                fouten[CONF_COOKIE] = "cookie_ongeldig"
        except BalansFout:
            fouten["base"] = "geen_verbinding"
        finally:
            klant.sluit()
        return fouten
