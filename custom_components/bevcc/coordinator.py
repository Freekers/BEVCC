"""Ophalen van de Balans-API en de onbalanspagina van Tenergy (elke minuut), en zo nodig de
EPEX-prijzen van vandaag bij energy-charts."""
from __future__ import annotations

import asyncio
from collections.abc import Mapping
from datetime import datetime
import time
from typing import Any

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_create_clientsession, async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .balans import BalansFout, BalansInlogFout, BalansKlant, BalansNietIngelogd
from .bronnen import NL, TenergyPrijzen, energycharts_prijzen, nu_ms, tenergy_prijzen
from .const import (
    BRON_INTERVAL, CONF_COOKIE, CONF_GEBRUIKER, CONF_WACHTWOORD, ENERGYCHARTS_URL, EPEX_DAG_PAUZE, LOGGER,
    TENERGY_URL, UITGELOGD_NA,
)


def balans_klant(hass: HomeAssistant, data: Mapping[str, Any]) -> BalansKlant:
    """Een Balans-klant met een eigen sessie zonder cookiepot: de Balans-cookies blijven bij
    BEVCC en komen niet in de gedeelde sessie van Home Assistant. Na gebruik: sluit()."""
    sessie = async_create_clientsession(hass, auto_cleanup=False, cookie_jar=aiohttp.DummyCookieJar())
    if data.get(CONF_GEBRUIKER) and data.get(CONF_WACHTWOORD):
        return BalansKlant(sessie, gebruiker=data[CONF_GEBRUIKER], wachtwoord=data[CONF_WACHTWOORD])
    return BalansKlant(sessie, cookie=data.get(CONF_COOKIE, ""))


class BalansCoordinator(DataUpdateCoordinator[dict]):
    """Balans-API. Met gebruikersnaam en wachtwoord logt BEVCC zelf opnieuw in als de sessie
    verloopt; weigert Balans het wachtwoord, dan vraagt Home Assistant om een nieuw. Met een
    vaste cookie vraagt Home Assistant na 10 minuten zonder gegevens om opnieuw in te loggen."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(hass, LOGGER, name="BEVCC Balans-API", update_interval=BRON_INTERVAL,
                         config_entry=entry)
        self.klant = balans_klant(hass, entry.data)
        self._zonder_json_sinds: float | None = None

    async def _async_update_data(self) -> dict:
        try:
            data = await self.klant.prijzen()
        except BalansInlogFout as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except BalansNietIngelogd as err:
            if self.klant.met_wachtwoord:
                # Net ingelogd en toch geen gegevens: geen wachtwoordprobleem
                raise UpdateFailed("Ingelogd bij Balans, maar de API gaf geen gegevens") from err
            nu = time.monotonic()
            self._zonder_json_sinds = self._zonder_json_sinds or nu
            if nu - self._zonder_json_sinds >= UITGELOGD_NA:
                raise ConfigEntryAuthFailed("De Balans-cookie werkt niet meer: log opnieuw in") from err
            raise UpdateFailed("Geen gegevens van de Balans-API (verlopen cookie?)") from err
        except BalansFout as err:
            raise UpdateFailed(str(err)) from err
        self._zonder_json_sinds = None
        return data


class TenergyCoordinator(DataUpdateCoordinator[TenergyPrijzen]):
    """De onbalanspagina van Tenergy: live onbalansprijzen en EPEX per kwartier."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(hass, LOGGER, name="BEVCC Tenergy", update_interval=BRON_INTERVAL,
                         config_entry=entry)

    async def _async_update_data(self) -> TenergyPrijzen:
        sessie = async_get_clientsession(self.hass)
        try:
            async with asyncio.timeout(20):
                antwoord = await sessie.get(TENERGY_URL)
                antwoord.raise_for_status()
                pagina = await antwoord.text(errors="replace")
        except (aiohttp.ClientError, TimeoutError) as err:
            raise UpdateFailed(f"Tenergy niet bereikbaar: {err}") from err
        prijzen = await self.hass.async_add_executor_job(tenergy_prijzen, pagina, nu_ms())
        if prijzen is None:
            raise UpdateFailed("Geen onbalansprijzen gevonden op de Tenergy-pagina (andere opmaak?)")
        return prijzen


class EpexDag:
    """De EPEX-prijzen per kwartier van vandaag, van energy-charts. Alleen nodig voor de
    prijsgrenzen t.o.v. de EPEX-dag, en alleen zolang Tenergy de dag nog niet compleet heeft
    (Tenergy toont tot ongeveer 11 uur vooruit). In de praktijk één keer per dag, kort na
    middernacht; mislukt het, dan na een kwartier opnieuw."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, klaar: CALLBACK_TYPE) -> None:
        self.hass, self.entry, self._klaar = hass, entry, klaar
        self.prijzen: dict[int, float] = {}
        self.fout: str | None = None
        self._volgende_poging = 0
        self._bezig = False

    def aanvullen(self, tenergy: TenergyPrijzen | None, nu: int) -> TenergyPrijzen | None:
        """De Tenergy-prijzen, aangevuld met de EPEX-prijzen van energy-charts. Haalt die
        (op de achtergrond) op als de dag van nu nog niet compleet is."""
        bekend = {**self.prijzen, **(tenergy.epex if tenergy is not None else {})}
        if TenergyPrijzen(epex=bekend).epex_dag(nu) is None:
            self._haal_later(nu)
        if not self.prijzen:
            return tenergy
        if tenergy is None:
            return TenergyPrijzen(epex=bekend)
        return TenergyPrijzen(tenergy.afnemen, tenergy.invoeden, tenergy.tijdstip, tenergy.bron, bekend)

    @callback
    def _haal_later(self, nu: int) -> None:
        if self._bezig or nu < self._volgende_poging:
            return
        self._bezig = True
        self._volgende_poging = nu + int(EPEX_DAG_PAUZE.total_seconds() * 1000)
        self.entry.async_create_background_task(self.hass, self._async_haal(nu), "BEVCC EPEX van vandaag")

    async def _async_haal(self, nu: int) -> None:
        dag = datetime.fromtimestamp(nu / 1000, NL).date().isoformat()
        try:
            async with asyncio.timeout(20):
                antwoord = await async_get_clientsession(self.hass).get(
                    ENERGYCHARTS_URL, params={"bzn": "NL", "start": dag, "end": dag})
                antwoord.raise_for_status()
                prijzen = energycharts_prijzen(await antwoord.json(content_type=None))
            if not prijzen:
                raise ValueError("geen prijzen in het antwoord")
            self.prijzen, self.fout = prijzen, None
            self._klaar()
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            self.fout = f"{type(err).__name__}: {err}"
            LOGGER.debug("EPEX-prijzen van %s niet opgehaald bij energy-charts: %s", dag, err)
        finally:
            self._bezig = False

