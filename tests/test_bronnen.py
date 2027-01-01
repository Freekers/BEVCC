"""Bronnen: de Balans-API (drie vormen) en de onbalanspagina van Tenergy."""
from __future__ import annotations

import copy
from datetime import datetime, timedelta, timezone
import json

import pytest

from bronnen import (
    KWARTIER, NL, BalansKwartier, TenergyPrijzen, balans_kwartier, energycharts_prijzen, is_balans_antwoord,
    tenergy_prijzen,
)
from conftest import FIXTURES

OUD = json.loads((FIXTURES / "balans_current_prices.json").read_text(encoding="utf-8"))
SPAARZAAM = json.loads((FIXTURES / "balans_current_prices_sparse.json").read_text(encoding="utf-8"))
DEC = json.loads((FIXTURES / "balans_current_prices_dec.json").read_text(encoding="utf-8"))
GRAFIEK = (FIXTURES / "tenergy_onbalans_grafiek.html").read_text(encoding="utf-8")
TABEL = (FIXTURES / "tenergy_onbalans.html").read_text(encoding="utf-8")


def ms(hm: str, dag: int = 17) -> int:
    h, m = map(int, hm.split(":"))
    return int(datetime(2026, 10, dag, h, m, tzinfo=timezone.utc).timestamp() * 1000)


def bk(data, hm) -> BalansKwartier:
    return balans_kwartier(data, ms(hm))


# --- Balans-API ---------------------------------------------------------------

@pytest.mark.parametrize("data", [None, "<html>inloggen</html>", {"detail": "Niet ingelogd"}, {"prices": None}])
def test_geen_geldig_antwoord(data):
    assert not is_balans_antwoord(data)


@pytest.mark.parametrize("data", [OUD, SPAARZAAM, DEC])
def test_geldig_antwoord(data):
    assert is_balans_antwoord(data)


@pytest.mark.parametrize("data", [OUD, SPAARZAAM, DEC])
@pytest.mark.parametrize("hm, imp, exp", [
    ("10:05", False, False),   # geen sessie
    ("10:20", True, False),    # aFRR-importsessie
    ("10:33", True, False),    # overloop: eerste 5 min na een sessiekwartier
    ("10:36", False, False),   # overloop voorbij; alleen controlDirections telt niet
    ("10:50", False, True),    # aFRR-exportsessie
    ("11:02", False, True),    # overloop van de export
    ("11:06", False, False),
    ("11:20", True, False),    # dynamisch + aFRR-import
])
def test_sessies(data, hm, imp, exp):
    k = bk(data, hm)
    assert (k.afrr_importsessie, k.afrr_exportsessie) == (imp, exp)


def test_oude_api_prijzen():
    assert bk(OUD, "10:05").onbalans_import == 0.18
    assert bk(OUD, "10:20").afrr_importprijs == 0.0337
    assert bk(OUD, "10:50").afrr_exportprijs == 4.17       # exportsessie: aFRR-exportprijs
    assert bk(OUD, "10:05").afrr_exportprijs is None       # geen sessie: het bod telt niet
    k = bk(OUD, "11:20")
    assert (k.dynamische_import, k.dynamisch_prijs, k.dynamisch_afrr_prijs) == (True, 0.06, 0.04)


def test_spaarzame_api():
    k = bk(SPAARZAAM, "10:05")
    assert (k.onbalans_import, k.afrr_importprijs, k.dynamisch_prijs) == (None, None, None)
    assert bk(SPAARZAAM, "11:35").afrr_importprijs == -0.25   # negatieve prijs
    k = bk(SPAARZAAM, "11:05")
    assert (k.dynamische_import, k.dynamisch_prijs, k.dynamisch_vermogen) == (True, 0.05, 9800.0)


@pytest.mark.parametrize("hm, dyn, prijs", [
    ("10:50", False, None),
    ("11:05", True, None),     # ingepland, maar geen prijs meer van Balans
    ("11:20", True, None),
    ("11:36", False, None),    # 11:30 gemeld en niet dynamisch: geen overloop
])
def test_december_api_dynamisch_uit_plan(hm, dyn, prijs):
    k = bk(DEC, hm)
    assert (k.dynamische_import, k.dynamisch_prijs, k.dynamisch_afrr_prijs) == (dyn, prijs, None)


def test_december_api_dynamische_export():
    assert bk(DEC, "11:35").dynamische_export
    assert not bk(DEC, "11:20").dynamische_export


def test_overloop_alleen_zolang_kwartier_niet_gemeld():
    # 11:32 met Q6 (11:30) nog niet gemeld: het plan van Q5 (11:15) telt nog
    data = copy.deepcopy(DEC)
    data["prices"] = data["prices"][:6]
    k = bk(data, "11:32")
    assert k.dynamische_import and not k.gemeld
    assert not bk(data, "11:36").dynamische_import       # overloop voorbij
    assert not bk(DEC, "11:32").dynamische_import        # Q6 wel gemeld, geen importplan


def test_balans_kapotte_onderdelen():
    data = {"prices": [{"start": "x"}, None, {"start": ms("10:00"), "values": None}],
            "afrrDiscovery": [None, {"start": ms("10:00"), "directions": None}],
            "dayAheadPlans": [{"start": ms("10:00"), "direction": "zijwaarts"}]}
    assert bk(data, "10:05") == BalansKwartier(gemeld=True)


# --- Tenergy --------------------------------------------------------------------

def test_tenergy_grafiek():
    t = tenergy_prijzen(GRAFIEK, ms("12:18"))
    assert (t.afnemen, t.invoeden, t.tijdstip, t.bron, t.tijd) == (251.3, -45.5, ms("12:16"), "grafiek", "14:16")
    # EPEX per kwartier; punten die niet op een kwartier vallen tellen niet
    assert t.epex == {ms("12:00"): 95.0, ms("12:15"): -12.5}
    assert t.epex_op(ms("12:18")) == -12.5
    assert t.epex_op(ms("12:05")) == 95.0
    assert t.epex_op(ms("12:31")) is None


def middernacht(datum: str) -> int:
    """00:00 Nederlandse tijd, in ms."""
    return int(datetime.fromisoformat(f"{datum}T00:00").replace(tzinfo=NL).timestamp() * 1000)


@pytest.mark.parametrize("datum, kwartieren", [
    ("2026-10-17", 96),
    ("2026-10-25", 100),  # wintertijd: een dag van 25 uur
    ("2026-03-29", 92),   # zomertijd: een dag van 23 uur
])
def test_epex_dag_van_middernacht_tot_middernacht(datum, kwartieren):
    begin = middernacht(datum)
    epex = {begin + i * KWARTIER: float(i) for i in range(kwartieren)}
    # Kwartieren van de dag ervoor en de dag erna tellen niet mee
    epex[begin - KWARTIER] = -500.0
    epex[begin + kwartieren * KWARTIER] = 900.0
    t = TenergyPrijzen(epex=epex)
    assert t.epex_dag(begin + 13 * 3_600_000) == (0.0, kwartieren - 1.0)
    assert t.epex_dag(begin) == t.epex_dag(begin + kwartieren * KWARTIER - 1)


def test_epex_dag_onvolledig():
    begin = middernacht("2026-10-17")
    epex = {begin + i * KWARTIER: 1.0 for i in range(86)}  # minder dan 90 % van 96
    assert TenergyPrijzen(epex=epex).epex_dag(begin) is None
    epex[begin + 86 * KWARTIER] = 2.0  # 87 kwartieren: genoeg
    assert TenergyPrijzen(epex=epex).epex_dag(begin) == (1.0, 2.0)
    assert TenergyPrijzen().epex_dag(begin) is None


def test_energycharts_prijzen():
    # Zoals api.energy-charts.info/price antwoordt (synthetisch): seconden en EUR/MWh
    data = {"license_info": "CC BY 4.0", "unit": "EUR / MWh", "deprecated": False,
            "unix_seconds": [1_792_188_000, 1_792_188_900, 1_792_189_800, 1_792_190_100],
            "price": [95.5, None, -12, 80.0]}
    # Een ontbrekende prijs en een tijd die niet op een kwartier valt tellen niet
    assert energycharts_prijzen(data) == {1_792_188_000_000: 95.5, 1_792_189_800_000: -12.0}


@pytest.mark.parametrize("data", [
    None, [], {"unix_seconds": [1], "price": []}, {"unix_seconds": "x", "price": [1]},
    {"unit": "EUR / kWh", "unix_seconds": [1_792_188_000], "price": [0.1]},
])
def test_energycharts_prijzen_onbruikbaar(data):
    assert energycharts_prijzen(data) == {}


def test_tenergy_grafiek_slaat_onbruikbare_punten_over():
    # 12:16 zonder afnemen, 12:15 zonder invoeden, 12:15:30 geen hele minuut, 2099 in de toekomst
    html = GRAFIEK.replace('"/Date(1792239360000)/","Value":251.3', '"/Date(1792239360000)/","Value":null')
    t = tenergy_prijzen(html, ms("12:18"))
    assert (t.afnemen, t.invoeden, t.tijdstip) == (229.0, 229.0, ms("12:14"))


ONMOGELIJK = 79228162514264337593543950335  # .NET's Decimal.MaxValue, op 7 december 2026 bij Tenergy gezien


@pytest.mark.parametrize("waarde", [str(ONMOGELIJK), str(-ONMOGELIJK), "15000.01", "NaN", "Infinity"])
def test_tenergy_onmogelijke_prijs_telt_niet(waarde):
    # De laatste minuut (12:16) is onmogelijk: de minuut ervoor met twee gewone prijzen telt
    html = GRAFIEK.replace('"/Date(1792239360000)/","Value":251.3', f'"/Date(1792239360000)/","Value":{waarde}')
    assert html != GRAFIEK
    t = tenergy_prijzen(html, ms("12:18"))
    assert (t.afnemen, t.invoeden, t.tijdstip) == (229.0, 229.0, ms("12:14"))


def test_tenergy_prijs_op_de_grens_bestaat():
    html = GRAFIEK.replace('"/Date(1792239360000)/","Value":251.3', '"/Date(1792239360000)/","Value":15000')
    assert tenergy_prijzen(html, ms("12:18")).afnemen == 15000.0


def test_tenergy_onmogelijke_prijs_in_de_tabel():
    def tabel(*rijen):
        kop = "<tr>" + "<th>x</th>" * 7 + "<th>Invoeden</th><th>Afnemen</th></tr>"
        return "<table>" + kop + "".join(
            "<tr><td>1</td><td>1</td><td>" + tijd + "</td>" + "<td>0</td>" * 4 + f"<td>{inv}</td><td>{afn}</td></tr>"
            for tijd, inv, afn in rijen) + "</table>"

    fout = "79.228.162.514.264.337.593.543.950.335,00"
    t = tenergy_prijzen(tabel(("14:16", fout, fout), ("14:15", "33,70", "1.214,90")), ms("12:18"))
    assert (t.afnemen, t.invoeden, t.tijd) == (1214.9, 33.7, "14:15")
    assert tenergy_prijzen(tabel(("14:16", fout, fout)), ms("12:18")) is None


def test_tenergy_zonder_grafiek_de_tabel():
    html = GRAFIEK.replace("serialChart.updateChart(data", "serialChart.anders(data")
    t = tenergy_prijzen(html, ms("12:18"))
    assert (t.afnemen, t.invoeden, t.bron, t.tijd) == (214.9, 33.7, "tabel", "14:16")
    assert t.tijdstip == ms("12:16") and t.epex == {}


def test_tenergy_tabel_tijd_is_nederlandse_tijd():
    # 12:16 in de tabel = 10:16 UTC (zomertijd); om 10:18 UTC vandaag, om 09:00 UTC gisteren
    assert tenergy_prijzen(TABEL, ms("10:18")).tijdstip == ms("10:16")
    assert tenergy_prijzen(TABEL, ms("09:00")).tijdstip == ms("10:16", dag=16)
    winter = int(datetime(2026, 12, 5, 11, 20, tzinfo=timezone.utc).timestamp() * 1000)
    t = tenergy_prijzen(TABEL, winter)
    assert datetime.fromtimestamp(t.tijdstip / 1000, NL).strftime("%H:%M") == "12:16"
    assert datetime.fromtimestamp(t.tijdstip / 1000, timezone.utc).hour == 11


def test_tenergy_tabel_duizendtallen_negatief_en_minteken():
    html = TABEL.replace("<tr><td>1</td>", "<tr><td>x</td>", 1).replace(">12:16<", ">--<")
    t = tenergy_prijzen(html, ms("10:18"))
    assert (t.afnemen, t.invoeden) == (1234.56, -12.5)
    html = TABEL.replace(">214,90<", ">−412,30<", 1).replace(">33,70<", ">–1.234,50<", 1)
    t = tenergy_prijzen(html, ms("10:18"))
    assert (t.afnemen, t.invoeden) == (-412.3, -1234.5)


@pytest.mark.parametrize("html", ["", "<html>onderhoud</html>", "data = {kapot; serialChart.updateChart"])
def test_tenergy_leeg_bij_storing(html):
    assert tenergy_prijzen(html, ms("10:18")) is None


def test_tenergy_tabel_valt_terug_maar_houdt_epex():
    # Grafiek zonder minuutprijzen maar met EPEX: prijs uit de tabel, EPEX uit de grafiek
    html = GRAFIEK.replace('"Id":"PRICES_TAKE"', '"Id":"ANDERS"') .replace("<tr><td>1</td><td>583</td><td>14:16</td>",
                                                                         "<tr><td>1</td><td>583</td><td>12:16</td>")
    t = tenergy_prijzen(html, ms("10:18"))
    assert t.bron == "tabel" and t.epex[ms("12:00")] == 95.0


def test_tenergy_tijdstip_leeftijd():
    t = tenergy_prijzen(GRAFIEK, ms("12:18"))
    assert ms("12:18") - t.tijdstip == timedelta(minutes=2) / timedelta(milliseconds=1)
