"""Ophalen van de Balans-API en de onbalanspagina van Tenergy (elke minuut)."""
from __future__ import annotations

import asyncio
import json
import time

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .bronnen import TenergyPrijzen, is_balans_antwoord, nu_ms, tenergy_prijzen
from .const import BALANS_URL, BRON_INTERVAL, CONF_COOKIE, LOGGER, TENERGY_URL, UITGELOGD_NA


async def haal_balans(hass: HomeAssistant, cookie: str) -> dict | None:
    """Eén verzoek aan de Balans-API. None = geen JSON (inlogpagina: cookie werkt niet).
    Geeft UpdateFailed bij een netwerkfout of HTTP-fout."""
    sessie = async_get_clientsession(hass)
    try:
        async with asyncio.timeout(20):
            antwoord = await sessie.get(BALANS_URL, headers={"Cookie": cookie, "Accept": "application/json"})
            tekst = await antwoord.text()
    except (aiohttp.ClientError, TimeoutError) as err:
        raise UpdateFailed(f"Balans-API niet bereikbaar: {err}") from err
    if antwoord.status == 429:
        raise UpdateFailed("Balans-API vraagt om te wachten (HTTP 429)")
    if antwoord.status >= 500:
        raise UpdateFailed(f"Balans-API gaf HTTP {antwoord.status}")
    try:
        data = json.loads(tekst)
    except ValueError:
        return None
    return data if is_balans_antwoord(data) else None


class BalansCoordinator(DataUpdateCoordinator[dict]):
    """Balans-API. Een antwoord dat geen JSON is, is meestal de inlogpagina: de
    cookie is verlopen. Na 10 minuten vraagt Home Assistant om een nieuwe."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(hass, LOGGER, name="BEVCC Balans-API", update_interval=BRON_INTERVAL,
                         config_entry=entry)
        self._zonder_json_sinds: float | None = None

    async def _async_update_data(self) -> dict:
        data = await haal_balans(self.hass, self.config_entry.data[CONF_COOKIE])
        if data is None:
            nu = time.monotonic()
            self._zonder_json_sinds = self._zonder_json_sinds or nu
            if nu - self._zonder_json_sinds >= UITGELOGD_NA:
                raise ConfigEntryAuthFailed("De Balans-cookie werkt niet meer: log opnieuw in en vul hem opnieuw in")
            raise UpdateFailed("Geen JSON van de Balans-API (verlopen cookie?)")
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
