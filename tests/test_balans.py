"""Inloggen bij het Balans-dashboard (Django) en de prijzen ophalen, met een nagebootste sessie."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

aiohttp = pytest.importorskip("aiohttp")

import balans  # noqa: E402
from balans import BalansFout, BalansInlogFout, BalansKlant, BalansNietIngelogd, csrf_uit_formulier  # noqa: E402
from const import BALANS_URL, INLOG_PAUZE, INLOG_URL  # noqa: E402

DEC = json.loads((Path(__file__).parent / "fixtures" / "balans_current_prices_dec.json").read_text(encoding="utf-8"))
FORMULIER = ('<form method="post"><input type="hidden" name="csrfmiddlewaretoken" value="formtoken">'
             '<input type="text" name="username"><input type="password" name="password"></form>')
INLOGPAGINA = "<html><body>Inloggen</body></html>"


class Antwoord:
    def __init__(self, status: int = 200, tekst: str = "", koppen: dict | None = None,
                 koekjes: dict | None = None, fout: Exception | None = None) -> None:
        self.status, self._tekst, self.headers, self.fout = status, tekst, koppen or {}, fout
        self.cookies = {naam: SimpleNamespace(value=waarde) for naam, waarde in (koekjes or {}).items()}

    async def text(self) -> str:
        return self._tekst

    async def read(self) -> bytes:
        return self._tekst.encode()


class Sessie:
    """Antwoorden per (methode, url) op volgorde; het laatste blijft gelden."""

    def __init__(self, routes: dict[tuple[str, str], list[Antwoord]]) -> None:
        self.routes = routes
        self.aanroepen: list[tuple[str, str, dict]] = []
        self.losgemaakt = False

    async def _verzoek(self, methode: str, url: str, kw: dict) -> Antwoord:
        self.aanroepen.append((methode, url, kw))
        lijst = self.routes[(methode, url)]
        antwoord = lijst.pop(0) if len(lijst) > 1 else lijst[0]
        if antwoord.fout:
            raise antwoord.fout
        return antwoord

    async def get(self, url: str, **kw) -> Antwoord:
        return await self._verzoek("get", url, kw)

    async def post(self, url: str, **kw) -> Antwoord:
        return await self._verzoek("post", url, kw)

    def detach(self) -> None:
        self.losgemaakt = True

    def tel(self, methode: str, url: str) -> int:
        return sum(1 for m, u, _ in self.aanroepen if (m, u) == (methode, url))


def pagina() -> Antwoord:
    return Antwoord(tekst=FORMULIER, koekjes={"csrftoken": "pot"})


def gelukt() -> Antwoord:
    return Antwoord(302, koppen={"Location": "/customer/"}, koekjes={"sessionid": "sessie", "csrftoken": "pot2"})


def klant(api: list[Antwoord], post: list[Antwoord] | None = None, get_inlog: list[Antwoord] | None = None) -> tuple:
    sessie = Sessie({("get", INLOG_URL): get_inlog or [pagina()], ("post", INLOG_URL): post or [gelukt()],
                     ("get", BALANS_URL): api})
    return BalansKlant(sessie, gebruiker="klant@example.org", wachtwoord="w8 woord"), sessie


@pytest.mark.parametrize("html, token", [
    (FORMULIER, "formtoken"),
    ("<input value='abc' type='hidden' name='csrfmiddlewaretoken'>", "abc"),
    ('<INPUT NAME="csrfmiddlewaretoken" VALUE="XyZ">', "XyZ"),
    ('<input type="hidden" name="next" value="/customer/">', None),
    ("", None),
])
def test_csrf_uit_formulier(html, token):
    assert csrf_uit_formulier(html) == token


async def test_inloggen_en_prijzen():
    k, sessie = klant([Antwoord(tekst=json.dumps(DEC))])
    assert await k.prijzen() == DEC
    (_, _, post), = [a for a in sessie.aanroepen if a[0] == "post"]
    assert post["data"] == {"csrfmiddlewaretoken": "formtoken", "username": "klant@example.org", "password": "w8 woord"}
    assert post["headers"]["Cookie"] == "csrftoken=pot"
    assert post["headers"]["Referer"] == INLOG_URL
    assert post["headers"]["Origin"] == "https://dashboard.balansenergie.nl"
    assert post["allow_redirects"] is False
    (_, _, api), = [a for a in sessie.aanroepen if a[1] == BALANS_URL]
    assert api["headers"]["Cookie"] == "csrftoken=pot2; sessionid=sessie"
    # Nog ingelogd: geen nieuwe inlogpoging
    await k.prijzen()
    assert sessie.tel("post", INLOG_URL) == 1


async def test_token_uit_cookie_als_het_formulier_veranderde():
    # Django accepteert ook de waarde van de csrftoken-cookie als formuliertoken
    k, sessie = klant([Antwoord(tekst=json.dumps(DEC))],
                      get_inlog=[Antwoord(tekst="<form></form>", koekjes={"csrftoken": "pot"})])
    await k.prijzen()
    assert sessie.aanroepen[1][2]["data"]["csrfmiddlewaretoken"] == "pot"


@pytest.mark.parametrize("post", [
    Antwoord(200, tekst=FORMULIER),  # het formulier komt terug met een foutmelding
    Antwoord(302, koppen={"Location": "/accounts/login/?next=/customer/"}),
])
async def test_fout_wachtwoord(post):
    k, sessie = klant([Antwoord(tekst=json.dumps(DEC))], post=[post])
    with pytest.raises(BalansInlogFout):
        await k.prijzen()
    # Meteen nog eens: BEVCC wacht eerst, zodat Balans het account niet blokkeert
    with pytest.raises(BalansFout):
        await k.prijzen()
    assert sessie.tel("post", INLOG_URL) == 1
    assert sessie.tel("get", BALANS_URL) == 0


async def test_verlopen_sessie_een_keer_opnieuw_inloggen():
    k, sessie = klant([Antwoord(tekst=json.dumps(DEC)), Antwoord(tekst=INLOGPAGINA), Antwoord(tekst=json.dumps(DEC))])
    await k.prijzen()
    assert await k.prijzen() == DEC
    assert sessie.tel("post", INLOG_URL) == 2
    assert sessie.tel("get", BALANS_URL) == 3


async def test_ingelogd_maar_geen_gegevens():
    k, sessie = klant([Antwoord(tekst=INLOGPAGINA)])
    with pytest.raises(BalansNietIngelogd):
        await k.prijzen()
    assert sessie.tel("post", INLOG_URL) == 2  # één keer opnieuw, niet vaker


async def test_vaste_cookie_logt_nooit_in():
    sessie = Sessie({("get", BALANS_URL): [Antwoord(tekst=INLOGPAGINA)]})
    k = BalansKlant(sessie, cookie="sessionid=geheim")
    assert not k.met_wachtwoord
    with pytest.raises(BalansNietIngelogd):
        await k.prijzen()
    assert sessie.aanroepen[0][2]["headers"]["Cookie"] == "sessionid=geheim"
    assert len(sessie.aanroepen) == 1


async def test_geen_csrf_token():
    k, _ = klant([Antwoord(tekst=json.dumps(DEC))], get_inlog=[Antwoord(tekst="<html>Onderhoud</html>")])
    with pytest.raises(BalansFout, match="CSRF"):
        await k.prijzen()


async def test_geweigerd_wacht_vijf_minuten(monkeypatch):
    k, sessie = klant([Antwoord(tekst=json.dumps(DEC))], post=[Antwoord(403, tekst="Forbidden"), gelukt()])
    with pytest.raises(BalansFout, match="403"):
        await k.prijzen()
    with pytest.raises(BalansFout, match="paar minuten"):
        await k.prijzen()
    assert sessie.tel("post", INLOG_URL) == 1
    # Na de pauze probeert BEVCC het opnieuw
    nu = balans.time.monotonic()
    monkeypatch.setattr(balans.time, "monotonic", lambda: nu + INLOG_PAUZE + 1)
    assert await k.prijzen() == DEC
    assert sessie.tel("post", INLOG_URL) == 2


async def test_netwerkfout_zonder_pauze():
    k, sessie = klant([Antwoord(tekst=json.dumps(DEC))],
                      get_inlog=[Antwoord(fout=aiohttp.ClientError("weg")), pagina()])
    with pytest.raises(BalansFout, match="niet bereikbaar"):
        await k.prijzen()
    assert await k.prijzen() == DEC  # de inlogpagina was alleen even weg: meteen opnieuw


@pytest.mark.parametrize("status", [429, 502])
async def test_api_fouten(status):
    k, _ = klant([Antwoord(status, tekst="")])
    with pytest.raises(BalansFout, match=str(status)):
        await k.prijzen()


async def test_verwijderd_koekje():
    k, _ = klant([Antwoord(tekst=json.dumps(DEC), koekjes={"messages": ""})],
                 post=[Antwoord(302, koppen={"Location": "/customer/"},
                                koekjes={"sessionid": "sessie", "csrftoken": "pot2", "messages": "x"})])
    await k.prijzen()
    assert "messages" not in k._cookiekop()


def test_sluit_maakt_sessie_los():
    sessie = Sessie({})
    BalansKlant(sessie, cookie="x").sluit()
    assert sessie.losgemaakt
