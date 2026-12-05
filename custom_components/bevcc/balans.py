"""Inloggen bij het Balans-dashboard en de prijzen ophalen.

Het dashboard is een Django-site. Inloggen gaat zoals in een browser:

1. GET van de inlogpagina: een cookie ``csrftoken`` en een verborgen formulierveld
   ``csrfmiddlewaretoken``;
2. POST van het formulier met ``username``, ``password`` en dat token (met Referer en
   Origin, want Django controleert die bij https);
3. gelukt: een doorverwijzing (302) met de cookie ``sessionid``. Een fout wachtwoord geeft
   de inlogpagina opnieuw (200).

BEVCC houdt de cookies zelf bij, in een eigen sessie zonder cookiepot: ze komen niet in de
gedeelde sessie van Home Assistant. Verloopt de sessie (de API geeft de inlogpagina in plaats
van JSON), dan logt BEVCC één keer opnieuw in. Na een mislukte inlogpoging wacht BEVCC
een paar minuten, zodat een fout wachtwoord of een storing het account niet laat blokkeren.

Wie liever geen wachtwoord in Home Assistant zet, kan een vaste sessiecookie gebruiken
(zoals in versie 2.0); dan logt BEVCC nooit zelf in.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any

import aiohttp

try:
    from .bronnen import is_balans_antwoord
    from .const import BALANS_BASIS, BALANS_URL, INLOG_PAUZE, INLOG_URL
except ImportError:  # tests zonder pakket
    from bronnen import is_balans_antwoord  # type: ignore[no-redef]
    from const import BALANS_BASIS, BALANS_URL, INLOG_PAUZE, INLOG_URL  # type: ignore[no-redef]

TIJDSLIMIET = 20  # s per verzoek
_INVOERVELD = re.compile(r"<input\b[^>]*>", re.IGNORECASE)
_CSRF_NAAM = re.compile(r"""\bname\s*=\s*["']csrfmiddlewaretoken["']""", re.IGNORECASE)
_WAARDE = re.compile(r"""\bvalue\s*=\s*["']([^"']+)["']""", re.IGNORECASE)


class BalansFout(Exception):
    """Balans is niet bereikbaar of gaf een onverwacht antwoord: later opnieuw proberen."""


class BalansInlogFout(Exception):
    """Balans weigert de gebruikersnaam en het wachtwoord."""


class BalansNietIngelogd(Exception):
    """De API gaf geen gegevens maar (waarschijnlijk) de inlogpagina."""


def csrf_uit_formulier(html: str) -> str | None:
    """Het verborgen CSRF-veld van het inlogformulier, in welke volgorde de attributen ook staan."""
    for veld in _INVOERVELD.findall(html):
        if _CSRF_NAAM.search(veld) and (waarde := _WAARDE.search(veld)):
            return waarde.group(1)
    return None


class BalansKlant:
    """De Balans-API, ingelogd met gebruikersnaam en wachtwoord of met een vaste cookie."""

    def __init__(self, sessie: aiohttp.ClientSession, *, gebruiker: str | None = None,
                 wachtwoord: str | None = None, cookie: str | None = None) -> None:
        self._sessie = sessie
        self._gebruiker = gebruiker
        self._wachtwoord = wachtwoord
        self._cookie = cookie
        self._koekjes: dict[str, str] = {}
        self._slot = asyncio.Lock()
        self._niet_voor = 0.0  # monotone tijd: eerder niet opnieuw inloggen

    @property
    def met_wachtwoord(self) -> bool:
        return bool(self._gebruiker and self._wachtwoord)

    @property
    def ingelogd(self) -> bool:
        return "sessionid" in self._koekjes

    def _cookiekop(self) -> str:
        if not self.met_wachtwoord:
            return self._cookie or ""
        return "; ".join(f"{naam}={waarde}" for naam, waarde in self._koekjes.items())

    def _bewaar(self, antwoord: Any) -> None:
        """Neem de Set-Cookie-regels van een antwoord over (een lege waarde = verwijderd)."""
        for naam, koekje in antwoord.cookies.items():
            if koekje.value:
                self._koekjes[naam] = koekje.value
            else:
                self._koekjes.pop(naam, None)

    def _mislukt(self, fout: Exception) -> Exception:
        self._koekjes.clear()
        self._niet_voor = time.monotonic() + INLOG_PAUZE
        return fout

    async def inloggen(self) -> None:
        """Log in. BalansInlogFout bij een fout wachtwoord, BalansFout bij al het andere."""
        if not self.met_wachtwoord:
            raise BalansInlogFout("Geen gebruikersnaam en wachtwoord")
        if time.monotonic() < self._niet_voor:
            raise BalansFout("Inloggen bij Balans mislukte zojuist; BEVCC probeert het over een paar minuten opnieuw")
        self._koekjes.clear()
        try:
            async with asyncio.timeout(TIJDSLIMIET):
                pagina = await self._sessie.get(INLOG_URL, headers={"Accept": "text/html"})
                html = await pagina.text()
        except (aiohttp.ClientError, TimeoutError) as err:
            raise BalansFout(f"Inlogpagina van Balans niet bereikbaar: {err}") from err
        if pagina.status != 200:
            raise BalansFout(f"Inlogpagina van Balans gaf HTTP {pagina.status}")
        self._bewaar(pagina)
        token = csrf_uit_formulier(html) or self._koekjes.get("csrftoken")
        if not token or "csrftoken" not in self._koekjes:
            raise self._mislukt(BalansFout("Geen CSRF-token op de inlogpagina: heeft Balans het inloggen veranderd?"))

        formulier = {"csrfmiddlewaretoken": token, "username": self._gebruiker, "password": self._wachtwoord}
        koppen = {"Cookie": self._cookiekop(), "Referer": INLOG_URL, "Origin": BALANS_BASIS, "Accept": "text/html"}
        try:
            async with asyncio.timeout(TIJDSLIMIET):
                antwoord = await self._sessie.post(INLOG_URL, data=formulier, headers=koppen, allow_redirects=False)
                await antwoord.read()
        except (aiohttp.ClientError, TimeoutError) as err:
            raise self._mislukt(BalansFout(f"Inloggen bij Balans mislukt: {err}")) from err

        doel = antwoord.headers.get("Location") or ""
        if antwoord.status in (301, 302, 303) and "/accounts/login" not in doel:
            self._bewaar(antwoord)
            if not self.ingelogd:
                raise self._mislukt(BalansFout("Balans liet inloggen toe, maar gaf geen sessiecookie"))
            return
        if antwoord.status in (200, 301, 302, 303):
            # Het formulier kwam terug: gebruikersnaam of wachtwoord onjuist
            raise self._mislukt(BalansInlogFout("Balans weigert de gebruikersnaam of het wachtwoord"))
        if antwoord.status == 429:
            raise self._mislukt(BalansFout("Balans vraagt om te wachten met inloggen (HTTP 429)"))
        raise self._mislukt(BalansFout(f"Inloggen bij Balans gaf HTTP {antwoord.status}"))

    async def _haal(self) -> dict | None:
        """De prijzen. None = geen JSON (de inlogpagina)."""
        try:
            async with asyncio.timeout(TIJDSLIMIET):
                antwoord = await self._sessie.get(
                    BALANS_URL, headers={"Cookie": self._cookiekop(), "Accept": "application/json"})
                tekst = await antwoord.text()
        except (aiohttp.ClientError, TimeoutError) as err:
            raise BalansFout(f"Balans-API niet bereikbaar: {err}") from err
        if antwoord.status == 429:
            raise BalansFout("Balans-API vraagt om te wachten (HTTP 429)")
        if antwoord.status >= 500:
            raise BalansFout(f"Balans-API gaf HTTP {antwoord.status}")
        if self.met_wachtwoord:
            self._bewaar(antwoord)
        try:
            data = json.loads(tekst)
        except ValueError:
            return None
        return data if is_balans_antwoord(data) else None

    async def prijzen(self) -> dict:
        """De huidige prijzen en sessies. Logt zo nodig (opnieuw) in."""
        async with self._slot:
            if self.met_wachtwoord and not self.ingelogd:
                await self.inloggen()
            data = await self._haal()
            if data is None and self.met_wachtwoord:
                # Sessie verlopen: één keer opnieuw inloggen
                await self.inloggen()
                data = await self._haal()
            if data is None:
                raise BalansNietIngelogd("Geen gegevens van de Balans-API (inlogpagina)")
            return data

    def sluit(self) -> None:
        """Maak de eigen sessie los (de verbindingen zijn van Home Assistant)."""
        if hasattr(self._sessie, "detach"):
            self._sessie.detach()
