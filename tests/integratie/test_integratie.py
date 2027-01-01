"""De integratie in Home Assistant: instellen, entiteiten, sturing en overstap.

EVCC is nagebootst met gewone toestanden; een 'select.select_option' van BEVCC op
een EVCC-entiteit wordt meteen overgenomen, zoals EVCC dat doet. De Balans-API en
Tenergy komen uit testdata (aioclient_mock).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

import aiohttp
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry, async_fire_time_changed, mock_restore_cache, mock_restore_cache_with_extra_data,
)
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMockResponse

from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import HomeAssistant, State, callback
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er

from custom_components.bevcc.bronnen import NL
from custom_components.bevcc.config_flow import evcc_laadpunten
from custom_components.bevcc.const import BALANS_URL, DOMAIN, ENERGYCHARTS_URL, INLOG_URL, TENERGY_URL
from custom_components.bevcc.logica import STROOM_REGELEN, STROOM_VAST

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
DEC = json.loads((FIXTURES / "balans_current_prices_dec.json").read_text(encoding="utf-8"))
DATA = {"cookie": "sessionid=geheim", "evcc_prefix": "evcc", "evcc_laadpunt": "alfen"}
INLOG = {"username": "klant@example.org", "password": "w8 woord"}
DATA_INLOG = {**INLOG, "evcc_prefix": "evcc", "evcc_laadpunt": "alfen"}
INLOGPAGINA = ('<form method="post"><input type="hidden" name="csrfmiddlewaretoken" value="formtoken">'
               '<input type="text" name="username"><input type="password" name="password"></form>')
MODUS = "select.evcc_alfen_mode"
STROOM = "select.evcc_alfen_max_current"
KEUZE = {"evcc_modus": MODUS}  # het gevonden laadpunt in het formulier
OUDE_MODI = ("off", "pv", "minpv", "now")  # EVCC vóór 0.316: PV en Min+PV in plaats van Smart


def ms(moment: datetime) -> int:
    return int(moment.timestamp() * 1000)


def tenergy_pagina(tijdstip: datetime, afnemen: float, invoeden: float, epex: float | None = None,
                   dag: tuple[float, float] | None = None) -> str:
    """Een Tenergy-pagina met één minuut aan prijzen, eventueel EPEX voor dat kwartier, en
    eventueel alle EPEX-kwartieren van die dag (dag = goedkoopste, duurste)."""
    t = ms(tijdstip.replace(second=0, microsecond=0))
    q = t - t % 900_000
    reeksen = [{"Id": "PRICES_TAKE", "Data": [{"Key": f"/Date({t})/", "Value": afnemen}]},
               {"Id": "PRICES_FEED", "Data": [{"Key": f"/Date({t})/", "Value": invoeden}]}]
    kwartieren: dict[int, float] = {}
    if dag is not None:
        begin = ms(tijdstip.astimezone(NL).replace(hour=0, minute=0, second=0, microsecond=0))
        kwartieren = {begin + i * 900_000: (dag[0] + dag[1]) / 2 for i in range(96)}
        kwartieren[begin], kwartieren[begin + 95 * 900_000] = dag
    if epex is not None:
        kwartieren[q] = epex
    if kwartieren:
        reeksen.append({"Id": "APX_PRICES",
                        "Data": [{"Key": f"/Date({k})/", "Value": w} for k, w in sorted(kwartieren.items())]})
    return ("<html><script>data = " + json.dumps({"ChartSeries": reeksen})
            + "; serialChart.updateChart(data, 'x');</script></html>")


def balans_inlog(aioclient_mock, goed: bool = True) -> None:
    """Het inlogformulier van Balans (Django): goed = doorverwijzing met sessiecookie,
    anders komt het formulier terug (fout wachtwoord)."""
    aioclient_mock.get(INLOG_URL, text=INLOGPAGINA, cookies={"csrftoken": "pot"})
    if goed:
        aioclient_mock.post(INLOG_URL, status=302, headers={"Location": "/customer/"},
                            cookies={"sessionid": "sessie", "csrftoken": "pot2"})
    else:
        aioclient_mock.post(INLOG_URL, text=INLOGPAGINA)


class Reeks:
    """Antwoorden op volgorde; het laatste blijft daarna gelden."""

    def __init__(self, *antwoorden: dict) -> None:
        self.antwoorden = list(antwoorden)

    async def __call__(self, method, url, data):
        kwargs = self.antwoorden.pop(0) if len(self.antwoorden) > 1 else self.antwoorden[0]
        return AiohttpClientMockResponse(method=method, url=url, **kwargs)


def aanroepen_naar(aioclient_mock, methode: str, url: str) -> list:
    return [c for c in aioclient_mock.mock_calls if c[0].lower() == methode and str(c[1]) == url]


def evcc(hass: HomeAssistant, modus="smart", laadt="on", net=400, accu=0, auto_kw=0.0, soc=70, stroom="16",
         modi=("off", "smart", "now")):
    s = hass.states.async_set
    s(MODUS, modus, {"options": list(modi)})
    s(STROOM, stroom, {"options": [str(i) for i in range(6, 33)]})
    s("select.evcc_alfen_min_current", "6", {"options": ["6"]})
    s("binary_sensor.evcc_alfen_connected", "on")
    s("binary_sensor.evcc_alfen_charging", laadt)
    s("sensor.evcc_alfen_charge_power", str(auto_kw), {"unit_of_measurement": "kW"})
    s("sensor.evcc_alfen_phases_active", "3")
    s("sensor.evcc_grid_power", str(net), {"unit_of_measurement": "W"})
    s("sensor.evcc_battery_power", str(accu), {"unit_of_measurement": "W"})
    s("sensor.evcc_battery_soc", str(soc), {"unit_of_measurement": "%"})


@pytest.fixture
def aanroepen(hass: HomeAssistant) -> list[tuple[str, str]]:
    """Alle select.select_option van BEVCC op EVCC; EVCC neemt ze direct over."""
    lijst: list[tuple[str, str]] = []

    @callback
    def gezien(event):
        d = event.data
        if d["domain"] == "select" and d["service"] == "select_option":
            entiteit = d["service_data"]["entity_id"]
            entiteit = entiteit[0] if isinstance(entiteit, list) else entiteit
            if entiteit in (MODUS, STROOM):
                optie = str(d["service_data"]["option"])
                lijst.append((entiteit, optie))
                oud = hass.states.get(entiteit)
                hass.states.async_set(entiteit, optie, oud.attributes if oud else None)

    hass.bus.async_listen(EVENT_CALL_SERVICE, gezien)
    return lijst


async def tik(hass: HomeAssistant, freezer, seconden: int = 11, keer: int = 1) -> None:
    for _ in range(keer):
        freezer.tick(timedelta(seconds=seconden))
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)


async def opzetten(hass, aioclient_mock, pagina: str, balans=DEC, data=DATA,
                   entry: MockConfigEntry | None = None) -> MockConfigEntry:
    aioclient_mock.get(BALANS_URL, json=balans)
    aioclient_mock.get(TENERGY_URL, text=pagina)
    aioclient_mock.get(ENERGYCHARTS_URL, status=503)  # tenzij de test zelf eerder een antwoord gaf
    if entry is None:
        entry = MockConfigEntry(domain=DOMAIN, data=data, unique_id=DOMAIN, title="BEVCC")
        entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    # De eerste beoordeling volgt een seconde na het opstarten
    async_fire_time_changed(hass, datetime.now(timezone.utc) + timedelta(seconds=2))
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry


async def nieuwe_prijs(hass, aioclient_mock, entry, pagina: str) -> None:
    aioclient_mock.clear_requests()
    aioclient_mock.get(BALANS_URL, json=DEC)
    aioclient_mock.get(TENERGY_URL, text=pagina)
    await entry.runtime_data.tenergy.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)


# --- Instellen -----------------------------------------------------------------------

async def kies(hass: HomeAssistant, keuze: str, bron: str = SOURCE_USER, flow: dict | None = None) -> dict:
    """Open het menu (of gebruik het gegeven menu) en kies hoe BEVCC inlogt."""
    flow = flow or await hass.config_entries.flow.async_init(DOMAIN, context={"source": bron})
    assert flow["type"] is FlowResultType.MENU
    assert flow["menu_options"] == ["inloggen", "cookie"]
    formulier = await hass.config_entries.flow.async_configure(flow["flow_id"], {"next_step_id": keuze})
    assert formulier["type"] is FlowResultType.FORM and formulier["step_id"] == keuze
    return formulier


def voorstel(formulier: dict) -> dict:
    return {str(k): (k.description or {}).get("suggested_value") for k in formulier["data_schema"].schema}


def keuzes(formulier: dict) -> dict[str, str]:
    """De laadpunten in de keuzelijst van het formulier: entiteit -> label."""
    for sleutel, selector in formulier["data_schema"].schema.items():
        if str(sleutel) == "evcc_modus":
            return {o["value"]: o["label"] for o in selector.config["options"]}
    return {}


def handmatig(hass: HomeAssistant) -> None:
    """Een EVCC-modus zonder opties: BEVCC herkent het laadpunt niet, je vult het zelf in."""
    hass.states.async_set(MODUS, "smart")


async def test_instellen_met_wachtwoord(hass: HomeAssistant, aioclient_mock) -> None:
    evcc(hass)
    balans_inlog(aioclient_mock)
    aioclient_mock.get(BALANS_URL, json=DEC)
    aioclient_mock.get(TENERGY_URL, text=tenergy_pagina(datetime.now(timezone.utc), 100.0, 90.0))
    formulier = await kies(hass, "inloggen")
    # Het enige laadpunt staat al gekozen; prefix en laadpunt hoef je niet in te vullen
    assert voorstel(formulier) == {"username": None, "password": None, "evcc_modus": MODUS}
    assert keuzes(formulier) == {MODUS: f"evcc alfen mode ({MODUS})"}
    result = await hass.config_entries.flow.async_configure(
        formulier["flow_id"], {**INLOG, "username": " klant@example.org ", **KEUZE})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == DATA_INLOG  # het wachtwoord blijft zoals het is, ook met spaties
    # Inloggen zoals een browser: CSRF-token uit het formulier en de cookie, met Referer en Origin.
    # (Daarna start BEVCC en logt het met een eigen sessie nog een keer in.)
    _, _, formulierdata, koppen = aanroepen_naar(aioclient_mock, "post", INLOG_URL)[0]
    assert formulierdata == {"csrfmiddlewaretoken": "formtoken", "username": "klant@example.org", "password": "w8 woord"}
    assert koppen["Cookie"] == "csrftoken=pot"
    assert koppen["Referer"] == INLOG_URL and koppen["Origin"] == "https://dashboard.balansenergie.nl"
    _, _, _, koppen = aanroepen_naar(aioclient_mock, "get", BALANS_URL)[0]
    assert koppen["Cookie"] == "csrftoken=pot2; sessionid=sessie"


async def test_instellen_met_cookie(hass: HomeAssistant, aioclient_mock) -> None:
    evcc(hass)
    handmatig(hass)
    aioclient_mock.get(BALANS_URL, json=DEC)
    formulier = await kies(hass, "cookie")
    assert voorstel(formulier) == {"cookie": None, "evcc_prefix": None, "evcc_laadpunt": None}
    result = await hass.config_entries.flow.async_configure(
        formulier["flow_id"], {"cookie": " sessionid=geheim ", "evcc_prefix": "evcc", "evcc_laadpunt": "alfen "})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == DATA
    assert aioclient_mock.mock_calls[0][3]["Cookie"] == "sessionid=geheim"
    assert not aanroepen_naar(aioclient_mock, "post", INLOG_URL)  # met een cookie logt BEVCC nooit in


@pytest.mark.parametrize("keuze, invoer, inloggen, antwoord, fout", [
    ("cookie", DATA, None, dict(text="<html>Inloggen</html>"), {"cookie": "cookie_ongeldig"}),
    ("cookie", {**DATA, "evcc_laadpunt": "garage"}, None, dict(json=DEC), {"evcc_laadpunt": "laadpunt_onbekend"}),
    ("cookie", DATA, None, dict(exc=aiohttp.ClientError()), {"base": "geen_verbinding"}),
    ("inloggen", DATA_INLOG, False, dict(json=DEC), {"base": "inlog_ongeldig"}),
    ("inloggen", DATA_INLOG, True, dict(text="<html>Inloggen</html>"), {"base": "geen_gegevens"}),
])
async def test_instellen_fouten(hass: HomeAssistant, aioclient_mock, keuze, invoer, inloggen, antwoord, fout) -> None:
    evcc(hass)
    handmatig(hass)
    if inloggen is not None:
        balans_inlog(aioclient_mock, goed=inloggen)
    aioclient_mock.get(BALANS_URL, **antwoord)
    formulier = await kies(hass, keuze)
    result = await hass.config_entries.flow.async_configure(formulier["flow_id"], invoer)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == fout


async def test_evcc_laadpunten_vinden(hass: HomeAssistant, aioclient_mock) -> None:
    """BEVCC zoekt de EVCC-laadpunten zelf: selects op _mode met de EVCC-modi, met een
    site-entiteit van hetzelfde prefix. Prefix en laadpunt mogen liggende streepjes hebben."""
    evcc(hass)
    s = hass.states.async_set
    s("select.evcc_mijn_wallbox_mode", "pv", {"options": ["off", "pv", "minpv", "now"], "friendly_name": "Wallbox"})
    s("select.evcc_battery_mode", "normal", {"options": ["normal", "holdcharge"]})  # site, geen laadpunt
    s("select.thuis_evcc_garage_mode", "off", {"options": ["off", "smart", "now"]})
    s("sensor.thuis_evcc_pv_power", "0")
    s("select.woonkamer_tv_mode", "off", {"options": ["off", "now"]})  # geen EVCC-site erbij
    register = er.async_get(hass)
    # Niet (meer) geladen, wel in het register; een uitgeschakelde telt niet mee
    register.async_get_or_create("select", "evcc_intg", "carport", suggested_object_id="evcc_carport_mode",
                                 capabilities={"options": ["off", "smart", "now"]})
    register.async_get_or_create("select", "evcc_intg", "schuur", suggested_object_id="evcc_schuur_mode",
                                 capabilities={"options": ["off", "smart", "now"]},
                                 disabled_by=er.RegistryEntryDisabler.USER)
    assert evcc_laadpunten(hass) == {
        "select.evcc_alfen_mode": ("evcc", "alfen"),
        "select.evcc_carport_mode": ("evcc", "carport"),
        "select.evcc_mijn_wallbox_mode": ("evcc", "mijn_wallbox"),
        "select.thuis_evcc_garage_mode": ("thuis_evcc", "garage"),
    }

    aioclient_mock.get(BALANS_URL, json=DEC)
    formulier = await kies(hass, "cookie")
    assert voorstel(formulier)["evcc_modus"] is None  # meer laadpunten: zelf kiezen
    assert keuzes(formulier)["select.evcc_mijn_wallbox_mode"] == "Wallbox (select.evcc_mijn_wallbox_mode)"
    assert keuzes(formulier)["select.evcc_carport_mode"] == "carport (select.evcc_carport_mode)"
    result = await hass.config_entries.flow.async_configure(
        formulier["flow_id"], {"cookie": "sessionid=geheim", "evcc_modus": "select.evcc_carport_mode"})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"evcc_modus": "modus_onbereikbaar"}
    result = await hass.config_entries.flow.async_configure(
        formulier["flow_id"], {"cookie": "sessionid=geheim", "evcc_modus": "select.thuis_evcc_garage_mode"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {"cookie": "sessionid=geheim", "evcc_prefix": "thuis_evcc", "evcc_laadpunt": "garage"}


async def test_opnieuw_configureren_houdt_eigen_laadpunt(hass: HomeAssistant) -> None:
    # Ook een laadpunt dat BEVCC zelf niet vindt, blijft te kiezen en staat voorgesteld
    evcc(hass)
    entry = MockConfigEntry(domain=DOMAIN, data={**DATA, "evcc_laadpunt": "oud"}, unique_id=DOMAIN, title="BEVCC")
    entry.add_to_hass(hass)
    formulier = await kies(hass, "cookie", flow=await entry.start_reconfigure_flow(hass))
    assert set(keuzes(formulier)) == {MODUS, "select.evcc_oud_mode"}
    assert voorstel(formulier)["evcc_modus"] == "select.evcc_oud_mode"


async def test_oud_package_draait_nog(hass: HomeAssistant) -> None:
    # Twee keer BEVCC zou om hetzelfde laadpunt vechten
    evcc(hass)
    hass.states.async_set("automation.bevcc_prijssturing", "on")
    flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert flow["type"] is FlowResultType.ABORT
    assert flow["reason"] == "oud_package_actief"


async def test_overstap_houdt_entiteit_ids(hass: HomeAssistant, aioclient_mock, freezer) -> None:
    # Het verwijderde package liet entiteiten met een unique_id achter in het register
    register = er.async_get(hass)
    oud = {
        "sensor.bevcc_afnameprijs": register.async_get_or_create(
            "sensor", "template", "bevcc_afnameprijs", suggested_object_id="bevcc_afnameprijs").entity_id,
        "select.bevcc_evcc_modus": register.async_get_or_create(
            "select", "template", "bevcc_evcc_modus", suggested_object_id="bevcc_evcc_modus").entity_id,
        "automation.bevcc_prijssturing": register.async_get_or_create(
            "automation", "automation", "bevcc_prijssturing", suggested_object_id="bevcc_prijssturing").entity_id,
    }
    assert list(oud) == list(oud.values())
    # Na een herstart staan ze als 'hersteld' (niet geleverd) in de toestanden
    hass.states.async_set("automation.bevcc_prijssturing", "unavailable", {"restored": True})
    # Een eigen, werkende entiteit met dezelfde voorvoegsel blijft staan
    eigen = register.async_get_or_create("sensor", "template", "mijn_bevcc", suggested_object_id="bevcc_eigen")
    hass.states.async_set(eigen.entity_id, "1")

    evcc(hass)
    aioclient_mock.get(BALANS_URL, json=DEC)
    aioclient_mock.get(TENERGY_URL, text=tenergy_pagina(datetime.now(timezone.utc), 100.0, 90.0))
    formulier = await kies(hass, "cookie")
    result = await hass.config_entries.flow.async_configure(formulier["flow_id"], {"cookie": DATA["cookie"], **KEUZE})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == DATA
    await hass.async_block_till_done(wait_background_tasks=True)

    for entity_id in ("sensor.bevcc_afnameprijs", "select.bevcc_evcc_modus"):
        assert register.async_get(entity_id).platform == DOMAIN
        assert register.async_get(f"{entity_id}_2") is None
    assert register.async_get("automation.bevcc_prijssturing") is None
    assert register.async_get(eigen.entity_id) is not None


async def test_maar_een_keer(hass: HomeAssistant) -> None:
    MockConfigEntry(domain=DOMAIN, data=DATA, unique_id=DOMAIN).add_to_hass(hass)
    flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert flow["type"] is FlowResultType.ABORT and flow["reason"] == "already_configured"


async def test_verlopen_cookie_wordt_inloggen(hass: HomeAssistant, aioclient_mock, freezer) -> None:
    # Een cookie uit 2.0 verloopt: opnieuw inloggen kan meteen met gebruikersnaam en wachtwoord
    freezer.move_to("2026-10-17 12:18:00+00:00")
    evcc(hass)
    entry = await opzetten(hass, aioclient_mock, tenergy_pagina(datetime(2026, 10, 17, 12, 16, tzinfo=timezone.utc), 100, 50))
    balans_inlog(aioclient_mock)
    flow = await entry.start_reauth_flow(hass)
    assert flow["step_id"] == "reauth_confirm"
    formulier = await kies(hass, "inloggen", flow=flow)
    assert set(formulier["data_schema"].schema) == {"username", "password"}  # alleen de inloggegevens
    result = await hass.config_entries.flow.async_configure(formulier["flow_id"], INLOG)
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "reauth_successful"
    assert entry.data == DATA_INLOG  # de cookie is weg, het laadpunt blijft


async def test_opnieuw_inloggen_met_wachtwoord(hass: HomeAssistant, aioclient_mock, freezer) -> None:
    freezer.move_to("2026-10-17 12:18:00+00:00")
    evcc(hass)
    balans_inlog(aioclient_mock)
    entry = await opzetten(hass, aioclient_mock, tenergy_pagina(datetime(2026, 10, 17, 12, 16, tzinfo=timezone.utc), 100, 50),
                           data=DATA_INLOG)
    flow = await entry.start_reauth_flow(hass)
    # Met een wachtwoord direct naar het formulier, met de gebruikersnaam al ingevuld
    assert flow["type"] is FlowResultType.FORM and flow["step_id"] == "inloggen"
    assert voorstel(flow) == {"username": "klant@example.org", "password": None}
    aioclient_mock.clear_requests()
    balans_inlog(aioclient_mock)
    aioclient_mock.get(BALANS_URL, json=DEC)
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], {**INLOG, "password": "nieuw"})
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "reauth_successful"
    assert entry.data == {**DATA_INLOG, "password": "nieuw"}


async def test_opnieuw_configureren_naar_wachtwoord(hass: HomeAssistant, aioclient_mock, freezer) -> None:
    freezer.move_to("2026-10-17 12:18:00+00:00")
    evcc(hass)
    entry = await opzetten(hass, aioclient_mock, tenergy_pagina(datetime(2026, 10, 17, 12, 16, tzinfo=timezone.utc), 100, 50))
    balans_inlog(aioclient_mock)
    flow = await entry.start_reconfigure_flow(hass)
    formulier = await kies(hass, "inloggen", flow=flow)
    assert voorstel(formulier)["evcc_modus"] == MODUS
    result = await hass.config_entries.flow.async_configure(formulier["flow_id"], {**INLOG, **KEUZE})
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "reconfigure_successful"
    assert entry.data == DATA_INLOG


async def test_verlopen_sessie_logt_zelf_opnieuw_in(hass: HomeAssistant, aioclient_mock, freezer) -> None:
    freezer.move_to("2026-10-17 12:18:00+00:00")
    evcc(hass)
    balans_inlog(aioclient_mock)
    aioclient_mock.get(BALANS_URL, side_effect=Reeks(dict(json=DEC), dict(text="<html>Inloggen</html>"), dict(json=DEC)))
    await opzetten(hass, aioclient_mock, tenergy_pagina(datetime(2026, 10, 17, 12, 16, tzinfo=timezone.utc), 100, 50),
                   data=DATA_INLOG)
    assert len(aanroepen_naar(aioclient_mock, "post", INLOG_URL)) == 1
    assert hass.states.get("binary_sensor.bevcc_afrr_importsessie").state != "unavailable"
    # Een minuut later is de sessie verlopen: BEVCC logt één keer opnieuw in en heeft weer gegevens
    await tik(hass, freezer, 61)
    assert len(aanroepen_naar(aioclient_mock, "post", INLOG_URL)) == 2
    assert len(aanroepen_naar(aioclient_mock, "get", BALANS_URL)) == 3
    assert hass.states.get("binary_sensor.bevcc_afrr_importsessie").state != "unavailable"
    assert not hass.config_entries.flow.async_progress()


async def test_fout_wachtwoord_vraagt_opnieuw_inloggen(hass: HomeAssistant, aioclient_mock, freezer) -> None:
    freezer.move_to("2026-10-17 12:18:00+00:00")
    evcc(hass)
    balans_inlog(aioclient_mock, goed=False)
    await opzetten(hass, aioclient_mock, tenergy_pagina(datetime(2026, 10, 17, 12, 16, tzinfo=timezone.utc), 100, 50),
                   data=DATA_INLOG)
    flows = hass.config_entries.flow.async_progress()
    assert [f["context"]["source"] for f in flows] == ["reauth"]
    # Geen nieuwe inlogpogingen met het foute wachtwoord
    await tik(hass, freezer, 61, keer=3)
    assert len(aanroepen_naar(aioclient_mock, "post", INLOG_URL)) == 1


# --- Entiteiten --------------------------------------------------------------------------

async def test_entiteiten_en_prijzen(hass: HomeAssistant, aioclient_mock, freezer) -> None:
    freezer.move_to("2026-10-17 12:18:00+00:00")
    evcc(hass, laadt="off")
    pagina = tenergy_pagina(datetime(2026, 10, 17, 12, 16, tzinfo=timezone.utc), 214.9, 33.7, epex=100.0,
                            dag=(100.0, 500.0))
    await opzetten(hass, aioclient_mock, pagina)
    assert hass.states.get("sensor.bevcc_afnameprijs").state == "0.38653"
    assert hass.states.get("sensor.bevcc_afnameprijs").attributes["kaal"] == 0.2149
    assert hass.states.get("sensor.bevcc_exportprijs").state == "0.01717"
    assert hass.states.get("sensor.bevcc_epex_prijs").state == "0.2475"
    epex = hass.states.get("sensor.bevcc_epex_prijs").attributes
    assert (epex["laagste_vandaag"], epex["hoogste_vandaag"]) == (0.2475, 0.7315)
    assert hass.states.get("sensor.bevcc_tennet_onbalans").attributes["bron"] == "grafiek"
    assert hass.states.get("sensor.bevcc_pauzegrens").state == "0.35"
    assert hass.states.get("sensor.bevcc_status").state == "rust"
    assert hass.states.get("sensor.bevcc_doel").state == "geen"
    assert hass.states.get("binary_sensor.bevcc_prijspiek").state == "on"   # maar de auto laadt niet
    assert hass.states.get("binary_sensor.bevcc_afrr_importsessie").state == "off"
    assert hass.states.get("select.bevcc_evcc_modus").state == "smart"
    assert hass.states.get("switch.bevcc_actief").state == "on"
    assert hass.states.get("number.bevcc_pauze_boven").state == "0.35"
    # Prijsgrenzen t.o.v. de EPEX-dag: pauze boven 80 % van 0,2475 (goedkoopste) tot 0,7315 (duurste)
    await hass.services.async_call("select", "select_option", {"entity_id": "select.bevcc_prijsgrenzen",
                                                                "option": "t.o.v. EPEX-dag"}, blocking=True)
    await tik(hass, freezer)
    assert hass.states.get("sensor.bevcc_pauzegrens").state == "0.6347"
    assert hass.states.get("sensor.bevcc_boostgrens").state == "0.2959"
    assert hass.states.get("sensor.bevcc_pauzegrens").attributes["bron"] == "EPEX-dag"
    await hass.services.async_call("number", "set_value", {"entity_id": "number.bevcc_pauze_boven_epex_dag",
                                                            "value": 50}, blocking=True)
    await tik(hass, freezer)
    assert hass.states.get("sensor.bevcc_pauzegrens").state == "0.4895"


def energycharts_dag(datum: datetime, laagste: float, hoogste: float) -> dict:
    """Een synthetisch antwoord van energy-charts: alle kwartieren van de dag (Nederlandse tijd)."""
    begin = int(datum.astimezone(NL).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    prijzen = [(laagste + hoogste) / 2] * 96
    prijzen[0], prijzen[-1] = laagste, hoogste
    return {"unit": "EUR / MWh", "unix_seconds": [begin + i * 900 for i in range(96)], "price": prijzen}


def energycharts_aanroepen(aioclient_mock) -> list:
    return [c for c in aioclient_mock.mock_calls if str(c[1]).startswith(ENERGYCHARTS_URL)]


async def test_epex_dag_van_energy_charts(hass: HomeAssistant, aioclient_mock, freezer) -> None:
    """'s Ochtends heeft Tenergy de dag nog niet compleet: BEVCC haalt hem één keer op."""
    nu = datetime(2026, 10, 17, 6, 18, tzinfo=timezone.utc)  # 08:18 Nederlandse tijd
    freezer.move_to(nu)
    evcc(hass, laadt="off")
    aioclient_mock.get(ENERGYCHARTS_URL, json=energycharts_dag(nu, 100.0, 500.0))
    # Tenergy: alleen het lopende kwartier
    entry = await opzetten(hass, aioclient_mock, tenergy_pagina(nu - timedelta(minutes=2), 214.9, 33.7, epex=300.0))
    await tik(hass, freezer, keer=3)
    assert energycharts_aanroepen(aioclient_mock) == []  # vaste prijzen: niet nodig
    await hass.services.async_call("select", "select_option", {"entity_id": "select.bevcc_prijsgrenzen",
                                                                "option": "t.o.v. EPEX-dag"}, blocking=True)
    await tik(hass, freezer, keer=3)
    (aanroep,) = energycharts_aanroepen(aioclient_mock)
    assert dict(aanroep[1].query) == {"bzn": "NL", "start": "2026-10-17", "end": "2026-10-17"}
    assert hass.states.get("sensor.bevcc_pauzegrens").state == "0.6347"
    assert hass.states.get("sensor.bevcc_pauzegrens").attributes["bron"] == "EPEX-dag"
    assert hass.states.get("sensor.bevcc_epex_prijs").state == "0.4895"  # het lopende kwartier blijft van Tenergy
    # De dag is compleet: niet nog eens
    await tik(hass, freezer, 60, keer=20)
    assert len(energycharts_aanroepen(aioclient_mock)) == 1
    assert entry.runtime_data.epex_dag.fout is None


async def test_epex_dag_energy_charts_onbereikbaar(hass: HomeAssistant, aioclient_mock, freezer) -> None:
    nu = datetime(2026, 10, 17, 6, 18, tzinfo=timezone.utc)
    freezer.move_to(nu)
    evcc(hass, laadt="off")
    entry = await opzetten(hass, aioclient_mock, tenergy_pagina(nu - timedelta(minutes=2), 214.9, 33.7, epex=300.0))
    await hass.services.async_call("select", "select_option", {"entity_id": "select.bevcc_prijsgrenzen",
                                                                "option": "t.o.v. EPEX-dag"}, blocking=True)
    await tik(hass, freezer, keer=3)
    assert hass.states.get("sensor.bevcc_pauzegrens").attributes["bron"] == "vast (EPEX onbekend)"
    assert "503" in entry.runtime_data.epex_dag.fout
    assert len(energycharts_aanroepen(aioclient_mock)) == 1
    # Na een kwartier opnieuw, niet eerder
    await tik(hass, freezer, 60, keer=13)
    assert len(energycharts_aanroepen(aioclient_mock)) == 1
    await tik(hass, freezer, 60, keer=3)
    assert len(energycharts_aanroepen(aioclient_mock)) == 2


async def test_overstap_van_2_1(hass: HomeAssistant, aioclient_mock, freezer) -> None:
    """Keuzes met een oude naam blijven gekozen; de percentages t.o.v. het huidige
    EPEX-kwartier (2.0-2.1) verdwijnen uit het register."""
    freezer.move_to("2026-10-17 12:18:00+00:00")
    mock_restore_cache(hass, [State("select.bevcc_boost_bij", "aFRR + onbalans"),
                              State("select.bevcc_prijsgrenzen", "t.o.v. EPEX")])
    entry = MockConfigEntry(domain=DOMAIN, data=DATA, unique_id=DOMAIN, title="BEVCC")
    entry.add_to_hass(hass)
    register = er.async_get(hass)
    oud = [register.async_get_or_create("number", DOMAIN, f"{entry.entry_id}_{sleutel}", config_entry=entry,
                                        suggested_object_id=f"bevcc_{naam}").entity_id
           for sleutel, naam in (("pauze_procent", "pauze_boven_t_o_v_epex"),
                                 ("boost_procent", "boost_onder_t_o_v_epex"),
                                 ("export_procent", "boost_bij_export_onder_t_o_v_epex"))]
    evcc(hass, laadt="off")
    pagina = tenergy_pagina(datetime(2026, 10, 17, 12, 16, tzinfo=timezone.utc), 214.9, 33.7, dag=(100.0, 500.0))
    await opzetten(hass, aioclient_mock, pagina, entry=entry)
    assert hass.states.get("select.bevcc_boost_bij").state == "aFRR + dynamisch + onbalans"
    assert hass.states.get("select.bevcc_prijsgrenzen").state == "t.o.v. EPEX-dag"
    assert all(register.async_get(e) is None and hass.states.get(e) is None for e in oud)
    assert hass.states.get("number.bevcc_pauze_boven_epex_dag").state == "80.0"
    assert hass.states.get("number.bevcc_boost_onder_epex_dag").state == "10.0"
    assert hass.states.get("number.bevcc_boost_bij_export_onder_epex_dag").state == "20.0"
    assert hass.states.get("sensor.bevcc_pauzegrens").state == "0.6347"


# --- Sturing -------------------------------------------------------------------------------

async def test_pauze_en_terug(hass: HomeAssistant, aioclient_mock, freezer, aanroepen) -> None:
    nu = datetime(2026, 10, 17, 12, 18, tzinfo=timezone.utc)
    freezer.move_to(nu)
    evcc(hass, modus="now", auto_kw=10)
    entry = await opzetten(hass, aioclient_mock, tenergy_pagina(nu - timedelta(minutes=2), 300.0, 300.0))
    await tik(hass, freezer)
    assert aanroepen == [(MODUS, "off")]
    assert hass.states.get("sensor.bevcc_status").state == "pauze"
    assert hass.states.get("sensor.bevcc_status").attributes["te_herstellen_modus"] == "now"
    # Prijs zakt onder 0,33: na 2 minuten terug naar Snel
    await nieuwe_prijs(hass, aioclient_mock, entry, tenergy_pagina(nu, 100.0, 100.0))
    await tik(hass, freezer, keer=6)
    assert hass.states.get(MODUS).state == "off"
    await tik(hass, freezer, seconden=30, keer=4)
    assert aanroepen[-1] == (MODUS, "now")
    assert hass.states.get("sensor.bevcc_status").state == "rust"


async def test_handmatig_gaat_voor(hass: HomeAssistant, aioclient_mock, freezer, aanroepen) -> None:
    nu = datetime(2026, 10, 17, 12, 18, tzinfo=timezone.utc)
    freezer.move_to(nu)
    evcc(hass, auto_kw=10)
    await opzetten(hass, aioclient_mock, tenergy_pagina(nu - timedelta(minutes=2), 300.0, 300.0))
    await tik(hass, freezer)
    assert hass.states.get("sensor.bevcc_status").state == "pauze"
    hass.states.async_set(MODUS, "smart", {"options": ["off", "smart", "now"]})   # iemand zet Smart
    await tik(hass, freezer, seconden=11, keer=4)
    assert hass.states.get("sensor.bevcc_status").state == "handmatig"
    assert aanroepen == [(MODUS, "off")]   # BEVCC zet niets terug


async def test_uitzetten_geeft_vrij(hass: HomeAssistant, aioclient_mock, freezer, aanroepen) -> None:
    nu = datetime(2026, 10, 17, 12, 18, tzinfo=timezone.utc)
    freezer.move_to(nu)
    evcc(hass, auto_kw=10)
    await opzetten(hass, aioclient_mock, tenergy_pagina(nu - timedelta(minutes=2), 300.0, 300.0))
    await tik(hass, freezer)
    await hass.services.async_call("switch", "turn_off", {"entity_id": "switch.bevcc_actief"}, blocking=True)
    await tik(hass, freezer)
    assert aanroepen == [(MODUS, "off"), (MODUS, "smart")]
    assert hass.states.get("sensor.bevcc_status").state == "rust"


@pytest.mark.parametrize("modus, verwacht", [(STROOM_VAST, "10"), (STROOM_REGELEN, "15")])
async def test_boost_met_laadstroom(hass: HomeAssistant, aioclient_mock, freezer, aanroepen, modus, verwacht) -> None:
    # 10:20 UTC: aFRR-importsessie in de testdata (0,0337 kaal); het EMS importeert 12,5 kW
    nu = datetime(2026, 10, 17, 10, 20, tzinfo=timezone.utc)
    freezer.move_to(nu)
    evcc(hass, laadt="off", net=12500, accu=-11300)
    await opzetten(hass, aioclient_mock, tenergy_pagina(nu - timedelta(minutes=2), 214.9, 33.7))
    await hass.services.async_call("select", "select_option", {"entity_id": "select.bevcc_laadstroom_bij_boost",
                                                                "option": modus}, blocking=True)
    await tik(hass, freezer, seconden=60, keer=6)   # 5 min rust na het opstarten
    assert (MODUS, "now") in aanroepen
    assert (STROOM, verwacht) in aanroepen
    assert hass.states.get("sensor.bevcc_status").state == "boost"
    assert hass.states.get("sensor.bevcc_status").attributes["te_herstellen_stroom"] == 16
    # Sessie voorbij (na 10:35) en de thuisaccu laadt niet meer: terug naar Smart en 16 A
    evcc(hass, modus="now", laadt="on", net=400, accu=0, auto_kw=6.9, stroom=verwacht)
    await tik(hass, freezer, seconden=60, keer=16)
    assert aanroepen[-2:] in ([(MODUS, "smart"), (STROOM, "16")], [(STROOM, "16"), (MODUS, "smart")])
    assert hass.states.get("sensor.bevcc_status").state == "rust"
    assert hass.states.get("sensor.bevcc_status").attributes["te_herstellen_stroom"] is None


@pytest.mark.parametrize("modus", ["pv", "minpv"])
async def test_pauze_bij_evcc_voor_0_316(hass: HomeAssistant, aioclient_mock, freezer, aanroepen, modus) -> None:
    # Oudere EVCC heeft PV en Min+PV in plaats van Smart: pauzeren en daarna dezelfde modus terug
    nu = datetime(2026, 10, 17, 12, 18, tzinfo=timezone.utc)
    freezer.move_to(nu)
    evcc(hass, modus=modus, auto_kw=10, modi=OUDE_MODI)
    entry = await opzetten(hass, aioclient_mock, tenergy_pagina(nu - timedelta(minutes=2), 300.0, 300.0))
    await tik(hass, freezer)
    assert aanroepen == [(MODUS, "off")]
    assert hass.states.get("sensor.bevcc_status").attributes["te_herstellen_modus"] == modus
    await nieuwe_prijs(hass, aioclient_mock, entry, tenergy_pagina(nu, 100.0, 100.0))
    await tik(hass, freezer, keer=6)
    await tik(hass, freezer, seconden=30, keer=4)
    assert aanroepen[-1] == (MODUS, modus)
    assert hass.states.get("sensor.bevcc_status").state == "rust"


@pytest.mark.parametrize("modus", ["pv", "minpv"])
async def test_boost_bij_evcc_voor_0_316(hass: HomeAssistant, aioclient_mock, freezer, aanroepen, modus) -> None:
    # Boost vanuit PV of Min+PV, en daarna terug naar die modus (niet naar 'smart', dat kent EVCC niet)
    nu = datetime(2026, 10, 17, 10, 20, tzinfo=timezone.utc)
    freezer.move_to(nu)
    evcc(hass, modus=modus, laadt="off", net=12500, accu=-11300, modi=OUDE_MODI)
    await opzetten(hass, aioclient_mock, tenergy_pagina(nu - timedelta(minutes=2), 214.9, 33.7))
    await tik(hass, freezer, seconden=60, keer=6)   # 5 min rust na het opstarten
    assert aanroepen == [(MODUS, "now")]
    assert hass.states.get("sensor.bevcc_status").attributes["te_herstellen_modus"] == modus
    evcc(hass, modus="now", laadt="on", net=400, accu=0, auto_kw=6.9, modi=OUDE_MODI)
    await tik(hass, freezer, seconden=60, keer=16)
    assert aanroepen[-1] == (MODUS, modus)
    assert hass.states.get("sensor.bevcc_status").state == "rust"


# --- Overstap van de YAML-versie -------------------------------------------------------------

async def test_instellingen_overnemen_uit_yaml(hass: HomeAssistant, aioclient_mock, freezer) -> None:
    freezer.move_to("2026-10-17 12:18:00+00:00")
    mock_restore_cache(hass, [
        State("input_number.bevcc_pauze_boven", "0.42"),
        State("input_number.bevcc_boost_onder", "-0.5"),          # 1.3: boost uit
        State("input_number.bevcc_accu_ondergrens", "35.0"),
        State("input_select.bevcc_boost_bij", "aFRR + dynamisch"),
        State("input_boolean.bevcc_laadstroom_regelen", "on"),
        State("input_boolean.bevcc_boost_export", "on"),
    ])
    evcc(hass, laadt="off")
    await opzetten(hass, aioclient_mock, tenergy_pagina(datetime(2026, 10, 17, 12, 16, tzinfo=timezone.utc), 100, 50))
    assert hass.states.get("number.bevcc_pauze_boven").state == "0.42"
    assert hass.states.get("number.bevcc_boost_onder").state == "0.2"           # standaard
    assert hass.states.get("switch.bevcc_boost_bij_goedkope_import").state == "off"
    assert hass.states.get("number.bevcc_accu_ondergrens").state == "35.0"
    assert hass.states.get("select.bevcc_boost_bij").state == "aFRR + dynamisch"
    assert hass.states.get("select.bevcc_laadstroom_bij_boost").state == STROOM_REGELEN
    assert hass.states.get("switch.bevcc_boost_bij_goedkope_export").state == "on"
    assert hass.states.get("number.bevcc_energiebelasting").state == "0.1065"   # niets bewaard: standaard


@pytest.mark.parametrize("bewaard, verwacht", [
    (0.11085, "0.1065"),   # de standaard van 2026: wordt die van 2027
    (0.1065, "0.1065"),
    (0.08206, "0.08206"),  # een eigen bedrag blijft staan (tweede schijf)
    (0.0, "0.0"),
])
async def test_energiebelasting_van_2026_wordt_2027(hass: HomeAssistant, aioclient_mock, freezer, bewaard, verwacht) -> None:
    freezer.move_to("2027-01-01 12:18:00+00:00")
    eigen = {"native_max_value": 0.5, "native_min_value": 0, "native_step": 0.00001,
             "native_unit_of_measurement": "EUR/kWh", "native_value": bewaard}
    mock_restore_cache_with_extra_data(hass, [
        (State("number.bevcc_energiebelasting", str(bewaard)), eigen),
        (State("number.bevcc_leverkosten", "0.025"), {**eigen, "native_value": 0.025}),
    ])
    evcc(hass, laadt="off")
    await opzetten(hass, aioclient_mock, tenergy_pagina(datetime(2027, 1, 1, 12, 16, tzinfo=timezone.utc), 100, 50))
    assert hass.states.get("number.bevcc_energiebelasting").state == verwacht
    assert hass.states.get("number.bevcc_leverkosten").state == "0.025"
    assert float(hass.states.get("sensor.bevcc_afnameprijs").state) == pytest.approx(0.121 + 0.025 + float(verwacht))


async def test_energiebelasting_van_2026_uit_yaml(hass: HomeAssistant, aioclient_mock, freezer) -> None:
    freezer.move_to("2027-01-01 12:18:00+00:00")
    mock_restore_cache(hass, [State("input_number.bevcc_energiebelasting", "0.11085")])
    evcc(hass, laadt="off")
    await opzetten(hass, aioclient_mock, tenergy_pagina(datetime(2027, 1, 1, 12, 16, tzinfo=timezone.utc), 100, 50))
    assert hass.states.get("number.bevcc_energiebelasting").state == "0.1065"


async def test_diagnose_zonder_cookie(hass: HomeAssistant, aioclient_mock, freezer) -> None:
    from custom_components.bevcc.diagnostics import async_get_config_entry_diagnostics

    freezer.move_to("2026-10-17 12:18:00+00:00")
    evcc(hass)
    entry = await opzetten(hass, aioclient_mock, tenergy_pagina(datetime(2026, 10, 17, 12, 16, tzinfo=timezone.utc), 100, 50))
    diagnose = await async_get_config_entry_diagnostics(hass, entry)
    assert "geheim" not in json.dumps(diagnose)
    assert diagnose["prijzen"]["afnameprijs"] == 0.2475
    assert diagnose["inloggen"] == "cookie"


async def test_diagnose_zonder_wachtwoord(hass: HomeAssistant, aioclient_mock, freezer) -> None:
    from custom_components.bevcc.diagnostics import async_get_config_entry_diagnostics

    freezer.move_to("2026-10-17 12:18:00+00:00")
    evcc(hass)
    balans_inlog(aioclient_mock)
    entry = await opzetten(hass, aioclient_mock, tenergy_pagina(datetime(2026, 10, 17, 12, 16, tzinfo=timezone.utc), 100, 50),
                           data=DATA_INLOG)
    tekst = json.dumps(await async_get_config_entry_diagnostics(hass, entry))
    assert "w8 woord" not in tekst and "klant@example.org" not in tekst and "pot2" not in tekst


async def test_verwijderen_zet_evcc_terug(hass: HomeAssistant, aioclient_mock, freezer, aanroepen) -> None:
    nu = datetime(2026, 10, 17, 12, 18, tzinfo=timezone.utc)
    freezer.move_to(nu)
    evcc(hass, auto_kw=10)
    entry = await opzetten(hass, aioclient_mock, tenergy_pagina(nu - timedelta(minutes=2), 300.0, 300.0))
    await tik(hass, freezer)
    assert hass.states.get(MODUS).state == "off"
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert aanroepen[-1] == (MODUS, "smart")


async def test_dashboard_gebruikt_bestaande_entiteiten(hass: HomeAssistant, aioclient_mock, freezer) -> None:
    """Elke BEVCC-entiteit op de dashboardkaart bestaat ook echt."""
    import re

    freezer.move_to("2026-10-17 12:18:00+00:00")
    evcc(hass)
    await opzetten(hass, aioclient_mock, tenergy_pagina(datetime(2026, 10, 17, 12, 16, tzinfo=timezone.utc), 100, 50))
    kaart = (Path(__file__).resolve().parents[2] / "dashboard" / "bevcc_dashboard.yaml").read_text(encoding="utf-8")
    verwezen = set(re.findall(r"\b(?:sensor|binary_sensor|select|number|switch)\.bevcc_[a-z0-9_]+", kaart))
    assert verwezen
    ontbreekt = {e for e in verwezen if hass.states.get(e) is None}
    assert not ontbreekt, ontbreekt


async def test_ruimte_verandert_entiteit_ids_niet(hass: HomeAssistant, aioclient_mock, freezer) -> None:
    """Ook met het apparaat in een ruimte blijven de ID's bevcc_..., anders vindt het
    dashboard ze niet: bij nieuwe entiteiten, bij bestaande (van 2.1) en na 'entiteit-ID's
    opnieuw genereren' in Home Assistant."""
    from homeassistant.helpers import area_registry as ar, device_registry as dr

    freezer.move_to("2026-10-17 12:18:00+00:00")
    evcc(hass)
    entry = MockConfigEntry(domain=DOMAIN, data=DATA, unique_id=DOMAIN, title="BEVCC")
    entry.add_to_hass(hass)
    apparaten, register = dr.async_get(hass), er.async_get(hass)
    apparaat = apparaten.async_get_or_create(config_entry_id=entry.entry_id, identifiers={(DOMAIN, entry.entry_id)},
                                             name="BEVCC")
    # Zoals 2.1 hem aanmaakte: zonder voorgestelde ID
    oud = register.async_get_or_create("sensor", DOMAIN, f"{entry.entry_id}_status", config_entry=entry,
                                       device_id=apparaat.id, has_entity_name=True, object_id_base="Status")
    assert oud.entity_id == "sensor.bevcc_status"
    garage = ar.async_get(hass).async_create("Garage")
    apparaten.async_update_device(apparaat.id, area_id=garage.id)
    assert register.async_regenerate_entity_id(oud) == "sensor.garage_bevcc_status"  # zo ging het mis

    await opzetten(hass, aioclient_mock, tenergy_pagina(datetime(2026, 10, 17, 12, 16, tzinfo=timezone.utc), 100, 50),
                   entry=entry)
    entiteiten = er.async_entries_for_config_entry(register, entry.entry_id)
    assert len(entiteiten) > 30
    for e in entiteiten:
        assert e.entity_id.split(".")[1].startswith("bevcc_"), e.entity_id
        assert register.async_regenerate_entity_id(e) == e.entity_id
    assert hass.states.get("sensor.bevcc_status") is not None
    assert hass.states.get("number.bevcc_pauze_boven_epex_dag") is not None


@pytest.mark.parametrize("dag, verwacht, niet", [
    ((100.0, 500.0), "Grenzen: **EPEX-dag** (EPEX vandaag € 0,25 tot € 0,73 all-in)", "ha-alert"),
    (None, "Niet alle EPEX-prijzen van vandaag zijn bekend", "EPEX vandaag"),
])
async def test_dashboard_kop_met_epex_dag(hass: HomeAssistant, aioclient_mock, freezer, dag, verwacht, niet) -> None:
    """De kop van de dashboardkaart (een template) rendert in Home Assistant."""
    import yaml

    from homeassistant.helpers.template import Template

    freezer.move_to("2026-10-17 12:18:00+00:00")
    evcc(hass)
    await opzetten(hass, aioclient_mock,
                   tenergy_pagina(datetime(2026, 10, 17, 12, 16, tzinfo=timezone.utc), 214.9, 33.7, dag=dag))
    await hass.services.async_call("select", "select_option", {"entity_id": "select.bevcc_prijsgrenzen",
                                                                "option": "t.o.v. EPEX-dag"}, blocking=True)
    await tik(hass, freezer)
    kaart = yaml.safe_load((Path(__file__).resolve().parents[2] / "dashboard" / "bevcc_dashboard.yaml")
                           .read_text(encoding="utf-8"))
    kop = Template(kaart["cards"][0]["content"], hass).async_render(parse_result=False)
    assert verwacht in kop
    assert niet not in kop


@pytest.mark.parametrize("grens, kaal, waarschuwing", [
    (0.15, "(≈ 167 €/MWh kaal)", False),  # dezelfde kale prijs is 0,328 all-in bij afname: onder de pauzegrens
    (0.20, "(≈ 217 €/MWh kaal)", True),   # 0,389 all-in: boven de pauzegrens van 0,35
])
async def test_dashboard_kop_met_export(hass: HomeAssistant, aioclient_mock, freezer, grens, kaal, waarschuwing) -> None:
    import yaml

    from homeassistant.helpers.template import Template

    freezer.move_to("2027-01-01 12:18:00+00:00")
    evcc(hass)
    await opzetten(hass, aioclient_mock, tenergy_pagina(datetime(2027, 1, 1, 12, 16, tzinfo=timezone.utc), 100, 50))
    await hass.services.async_call("switch", "turn_on", {"entity_id": "switch.bevcc_boost_bij_goedkope_export"}, blocking=True)
    await hass.services.async_call("number", "set_value", {"entity_id": "number.bevcc_boost_bij_export_onder",
                                                            "value": grens}, blocking=True)
    await tik(hass, freezer)
    kaart = yaml.safe_load((Path(__file__).resolve().parents[2] / "dashboard" / "bevcc_dashboard.yaml")
                           .read_text(encoding="utf-8"))
    kop = Template(kaart["cards"][0]["content"], hass).async_render(parse_result=False)
    assert kaal in kop
    assert ("boven een exportprijs van ongeveer € 0,17" in kop) is waarschuwing


async def test_icoon_via_brands(hass: HomeAssistant, hass_client) -> None:
    """Home Assistant (2026.3+) toont het eigen icoon uit custom_components/bevcc/brand/."""
    from homeassistant.setup import async_setup_component

    assert await async_setup_component(hass, "brands", {})
    client = await hass_client()
    brand = Path(__file__).resolve().parents[2] / "custom_components" / DOMAIN / "brand"
    for naam in ("icon.png", "icon@2x.png"):
        antwoord = await client.get(f"/api/brands/integration/{DOMAIN}/{naam}?placeholder=no")
        assert antwoord.status == 200, naam
        assert await antwoord.read() == (brand / naam).read_bytes()
