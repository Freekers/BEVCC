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
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed, mock_restore_cache

from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import HomeAssistant, State, callback
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er

from custom_components.bevcc.const import BALANS_URL, DOMAIN, TENERGY_URL
from custom_components.bevcc.logica import STROOM_REGELEN, STROOM_VAST

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
DEC = json.loads((FIXTURES / "balans_current_prices_dec.json").read_text(encoding="utf-8"))
DATA = {"cookie": "sessionid=geheim", "evcc_prefix": "evcc", "evcc_laadpunt": "alfen"}
MODUS = "select.evcc_alfen_mode"
STROOM = "select.evcc_alfen_max_current"


def ms(moment: datetime) -> int:
    return int(moment.timestamp() * 1000)


def tenergy_pagina(tijdstip: datetime, afnemen: float, invoeden: float, epex: float | None = None) -> str:
    """Een Tenergy-pagina met één minuut aan prijzen (en eventueel EPEX voor dat kwartier)."""
    t = ms(tijdstip.replace(second=0, microsecond=0))
    q = t - t % 900_000
    reeksen = [{"Id": "PRICES_TAKE", "Data": [{"Key": f"/Date({t})/", "Value": afnemen}]},
               {"Id": "PRICES_FEED", "Data": [{"Key": f"/Date({t})/", "Value": invoeden}]}]
    if epex is not None:
        reeksen.append({"Id": "APX_PRICES", "Data": [{"Key": f"/Date({q})/", "Value": epex}]})
    return ("<html><script>data = " + json.dumps({"ChartSeries": reeksen})
            + "; serialChart.updateChart(data, 'x');</script></html>")


def evcc(hass: HomeAssistant, modus="smart", laadt="on", net=400, accu=0, auto_kw=0.0, soc=70, stroom="16"):
    s = hass.states.async_set
    s(MODUS, modus, {"options": ["off", "smart", "now"]})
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


async def opzetten(hass, aioclient_mock, pagina: str, balans=DEC) -> MockConfigEntry:
    aioclient_mock.get(BALANS_URL, json=balans)
    aioclient_mock.get(TENERGY_URL, text=pagina)
    entry = MockConfigEntry(domain=DOMAIN, data=DATA, unique_id=DOMAIN, title="BEVCC")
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

async def test_instellen(hass: HomeAssistant, aioclient_mock) -> None:
    evcc(hass)
    aioclient_mock.get(BALANS_URL, json=DEC)
    flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert flow["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"cookie": " sessionid=geheim ", "evcc_prefix": "evcc", "evcc_laadpunt": "alfen "})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == DATA
    assert aioclient_mock.mock_calls[0][3]["Cookie"] == "sessionid=geheim"


@pytest.mark.parametrize("antwoord, laadpunt, fout", [
    (dict(text="<html>Inloggen</html>"), "alfen", {"cookie": "cookie_ongeldig"}),
    (dict(json=DEC), "garage", {"evcc_laadpunt": "laadpunt_onbekend"}),
    (dict(exc=aiohttp.ClientError()), "alfen", {"base": "geen_verbinding"}),
])
async def test_instellen_fouten(hass: HomeAssistant, aioclient_mock, antwoord, laadpunt, fout) -> None:
    evcc(hass)
    aioclient_mock.get(BALANS_URL, **antwoord)
    flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {**DATA, "evcc_laadpunt": laadpunt})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == fout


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
    flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert flow["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], DATA)
    assert result["type"] is FlowResultType.CREATE_ENTRY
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


async def test_nieuwe_cookie(hass: HomeAssistant, aioclient_mock, freezer) -> None:
    freezer.move_to("2026-10-17 12:18:00+00:00")
    evcc(hass)
    entry = await opzetten(hass, aioclient_mock, tenergy_pagina(datetime(2026, 10, 17, 12, 16, tzinfo=timezone.utc), 100, 50))
    flow = await entry.start_reauth_flow(hass)
    assert flow["step_id"] == "reauth_confirm"
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], {"cookie": "sessionid=nieuw"})
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "reauth_successful"
    assert entry.data["cookie"] == "sessionid=nieuw"


# --- Entiteiten --------------------------------------------------------------------------

async def test_entiteiten_en_prijzen(hass: HomeAssistant, aioclient_mock, freezer) -> None:
    freezer.move_to("2026-10-17 12:18:00+00:00")
    evcc(hass, laadt="off")
    pagina = tenergy_pagina(datetime(2026, 10, 17, 12, 16, tzinfo=timezone.utc), 214.9, 33.7, epex=100.0)
    await opzetten(hass, aioclient_mock, pagina)
    assert hass.states.get("sensor.bevcc_afnameprijs").state == "0.39088"
    assert hass.states.get("sensor.bevcc_afnameprijs").attributes["kaal"] == 0.2149
    assert hass.states.get("sensor.bevcc_epex_prijs").state == "0.25185"
    assert hass.states.get("sensor.bevcc_tennet_onbalans").attributes["bron"] == "grafiek"
    assert hass.states.get("sensor.bevcc_pauzegrens").state == "0.35"
    assert hass.states.get("sensor.bevcc_status").state == "rust"
    assert hass.states.get("sensor.bevcc_doel").state == "geen"
    assert hass.states.get("binary_sensor.bevcc_prijspiek").state == "on"   # maar de auto laadt niet
    assert hass.states.get("binary_sensor.bevcc_afrr_importsessie").state == "off"
    assert hass.states.get("select.bevcc_evcc_modus").state == "smart"
    assert hass.states.get("switch.bevcc_actief").state == "on"
    assert hass.states.get("number.bevcc_pauze_boven").state == "0.35"
    # Prijsgrenzen t.o.v. EPEX: +20 % boven 0,25185
    await hass.services.async_call("select", "select_option", {"entity_id": "select.bevcc_prijsgrenzen",
                                                                "option": "t.o.v. EPEX"}, blocking=True)
    await tik(hass, freezer)
    assert hass.states.get("sensor.bevcc_pauzegrens").state == "0.30222"
    assert hass.states.get("sensor.bevcc_pauzegrens").attributes["bron"] == "EPEX"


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
    assert hass.states.get("number.bevcc_energiebelasting").state == "0.11085"   # niets bewaard: standaard


async def test_diagnose_zonder_cookie(hass: HomeAssistant, aioclient_mock, freezer) -> None:
    from custom_components.bevcc.diagnostics import async_get_config_entry_diagnostics

    freezer.move_to("2026-10-17 12:18:00+00:00")
    evcc(hass)
    entry = await opzetten(hass, aioclient_mock, tenergy_pagina(datetime(2026, 10, 17, 12, 16, tzinfo=timezone.utc), 100, 50))
    diagnose = await async_get_config_entry_diagnostics(hass, entry)
    assert "geheim" not in json.dumps(diagnose)
    assert diagnose["prijzen"]["afnameprijs"] == 0.25185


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
