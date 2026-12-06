"""Instellen via de gebruikersinterface: inloggen bij Balans Energie en het EVCC-laadpunt.

Inloggen gaat met de gebruikersnaam en het wachtwoord van het Balans-dashboard (BEVCC
logt dan zelf opnieuw in als de sessie verloopt), of geavanceerd met een vaste
sessiecookie. Instellen, opnieuw configureren en opnieuw inloggen beginnen met die keuze;
opnieuw inloggen met een wachtwoord gaat direct naar het formulier.

Het EVCC-laadpunt kies je uit de laadpunten die BEVCC in Home Assistant vindt; vindt het
er geen, dan vul je prefix en laadpunt zelf in.
"""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import SOURCE_REAUTH, SOURCE_USER, ConfigEntry, ConfigFlow, ConfigFlowResult
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.selector import (
    SelectOptionDict, SelectSelector, SelectSelectorConfig, SelectSelectorMode, TextSelector, TextSelectorConfig,
    TextSelectorType)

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
CONF_MODUS = "evcc_modus"  # alleen in het formulier: het gekozen laadpunt, als entiteit van de modus
INLOGGEGEVENS = (CONF_GEBRUIKER, CONF_WACHTWOORD, CONF_COOKIE)
EVCC_SITE = ("grid_power", "pv_power", "home_power")  # bestaat er één, dan is het prefix goed


def evcc_laadpunten(hass: HomeAssistant) -> dict[str, tuple[str, str]]:
    """De EVCC-laadpunten in Home Assistant: entiteit van de modus -> (prefix, laadpunt).

    ha-evcc noemt de modus van een laadpunt select.<prefix>_<laadpunt>_mode, met de
    EVCC-modi als opties (off, smart of pv/minpv, now). Prefix en laadpunt kunnen zelf
    liggende streepjes hebben: het prefix is het eerste deel waarvoor ook een entiteit van
    de EVCC-site bestaat, zoals sensor.<prefix>_grid_power. Uitgeschakelde of (nog) niet
    geladen entiteiten tellen mee via het entiteitenregister.
    """
    register = er.async_get(hass)
    opties: dict[str, list] = {e.entity_id: (e.capabilities or {}).get("options") or []
                               for e in register.entities.values() if e.domain == "select" and not e.disabled_by}
    for state in hass.states.async_all("select"):
        opties[state.entity_id] = state.attributes.get("options") or opties.get(state.entity_id) or []

    def bestaat(entity_id: str) -> bool:
        return hass.states.get(entity_id) is not None or register.async_get(entity_id) is not None

    gevonden: dict[str, tuple[str, str]] = {}
    for entity_id in sorted(opties):
        kern = entity_id.split(".", 1)[1]
        modi = opties[entity_id]
        if not kern.endswith("_mode") or "off" not in modi or not ("now" in modi or "fast" in modi):
            continue
        delen = kern.removesuffix("_mode").split("_")
        for i in range(1, len(delen)):
            prefix = "_".join(delen[:i])
            if any(bestaat(f"sensor.{prefix}_{site}") for site in EVCC_SITE):
                gevonden[entity_id] = (prefix, "_".join(delen[i:]))
                break
    return gevonden


class BevccConfigFlow(ConfigFlow, domain=DOMAIN):
    """Eén BEVCC per Home Assistant."""

    VERSION = 1
    _laadpunten: dict[str, tuple[str, str]] | None = None  # zoals in het getoonde formulier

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
        entry = self._entry()
        laadpunten = self._evcc_keuzes(entry, user_input) if evcc else {}
        if not evcc:
            schema = vol.Schema(velden)
        elif laadpunten:
            keuzes = [SelectOptionDict(value=e, label=self._label(e, lp)) for e, (_, lp) in laadpunten.items()]
            schema = vol.Schema({**velden, vol.Required(CONF_MODUS): SelectSelector(
                SelectSelectorConfig(options=keuzes, mode=SelectSelectorMode.DROPDOWN))})
        else:
            schema = vol.Schema({**velden, **EVCC})
        fouten: dict[str, str] = {}
        if user_input is not None:
            data = {k: v.strip() if isinstance(v, str) and k != CONF_WACHTWOORD else v for k, v in user_input.items()}
            if CONF_MODUS in data:
                data[CONF_PREFIX], data[CONF_LAADPUNT] = laadpunten[data.pop(CONF_MODUS)]
            fouten = await self._controleer(data, laadpunt=evcc, uit_lijst=bool(laadpunten))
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
            if evcc and CONF_PREFIX in entry.data:
                voorstel[CONF_MODUS] = _modus(entry.data[CONF_PREFIX], entry.data[CONF_LAADPUNT])
        elif user_input is None and len(laadpunten) == 1:
            voorstel[CONF_MODUS] = next(iter(laadpunten))  # één laadpunt: al gekozen
        return self.async_show_form(step_id=stap, errors=fouten,
                                    data_schema=self.add_suggested_values_to_schema(schema, voorstel))

    def _evcc_keuzes(self, entry: ConfigEntry | None, user_input: dict[str, Any] | None) -> dict[str, tuple[str, str]]:
        """De laadpunten om uit te kiezen. Bij het opslaan dezelfde als in het getoonde
        formulier; bij opnieuw configureren staat het huidige laadpunt er altijd bij."""
        if user_input is not None and self._laadpunten is not None:
            return self._laadpunten
        laadpunten = evcc_laadpunten(self.hass)
        if laadpunten and entry is not None and CONF_PREFIX in entry.data:
            prefix, laadpunt = entry.data[CONF_PREFIX], entry.data[CONF_LAADPUNT]
            laadpunten.setdefault(_modus(prefix, laadpunt), (prefix, laadpunt))
        self._laadpunten = laadpunten
        return laadpunten

    def _label(self, entity_id: str, laadpunt: str) -> str:
        state = self.hass.states.get(entity_id)
        return f"{state.name if state else laadpunt} ({entity_id})"

    async def _controleer(self, data: dict[str, Any], laadpunt: bool, uit_lijst: bool) -> dict[str, str]:
        fouten: dict[str, str] = {}
        if laadpunt and self.hass.states.get(_modus(data[CONF_PREFIX], data[CONF_LAADPUNT])) is None:
            if uit_lijst:  # gevonden, maar zonder toestand: uitgeschakeld of de integratie draait niet
                fouten[CONF_MODUS] = "modus_onbereikbaar"
            else:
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


def _modus(prefix: str, laadpunt: str) -> str:
    return f"select.{prefix}_{laadpunt}_mode"
