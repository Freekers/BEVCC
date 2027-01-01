"""Beslissingen: prijzen, grenzen, voorwaarden, doel, laadstroom en sturing.

De scenario's en getallen komen grotendeels uit de tests van de YAML-versie
(1.x), zodat het gedrag gelijk blijft.
"""
from __future__ import annotations

import pytest

from bronnen import BalansKwartier, TenergyPrijzen
from logica import (
    AFRR_DYNAMISCH, AFRR_ONBALANS, ALLEEN_AFRR, BOOST, GEEN, GRENZEN_EPEX, HANDMATIG, MINUUT, PAUZE, RUST,
    STROOM_REGELEN, STROOM_VAST, STROOM_VOL, Context, Instellingen, Metingen, Prijzen, Toestand, Vertraagd,
    Voorwaarden, allin, allin_export, bereken_prijzen, kies_regeling, kies_sturing, laadstroom_doel, tenergy_actueel,
)

VAST = 0.02 + 0.1065
NU = 1_792_239_360_000  # 2026-10-17 12:16 UTC


def a(kaal_mwh: float) -> float:
    return round(kaal_mwh / 1000 * 1.21 + VAST, 5)


DAG = 1_792_188_000_000  # 2026-10-17 00:00 Nederlandse tijd (22:00 UTC de dag ervoor)


def tenergy(afnemen=214.9, invoeden=33.7, leeftijd_min=2, epex=None, dag=None):
    """dag = (laagste, hoogste): alle 96 EPEX-kwartieren van vandaag, ertussenin het gemiddelde."""
    kwartieren: dict[int, float] = {}
    if dag is not None:
        laag, hoog = dag
        kwartieren = {DAG + i * 900_000: (laag + hoog) / 2 for i in range(96)}
        kwartieren[DAG], kwartieren[DAG + 95 * 900_000] = laag, hoog
    if epex is not None:
        kwartieren[NU - NU % 900_000] = epex
    return TenergyPrijzen(afnemen, invoeden, NU - leeftijd_min * MINUUT, "grafiek", kwartieren)


# --- Prijzen --------------------------------------------------------------------

def test_allin():
    assert allin(0.2149, Instellingen()) == 0.38653
    assert allin(-0.1, Instellingen(energiebelasting=0.12, leverkosten=0.03)) == pytest.approx(0.029)


def test_allin_export_zonder_btw_en_energiebelasting():
    # Sinds 2027 (geen saldering meer): kaal min de leverkosten zonder btw (0,02 / 1,21)
    assert allin_export(0.2149, Instellingen()) == 0.19837
    assert allin_export(-0.1, Instellingen(energiebelasting=0.5, leverkosten=0.0242)) == pytest.approx(-0.12)


@pytest.mark.parametrize("leeftijd, actueel", [(2, True), (10, True), (11, False), (-5, True), (-6, False)])
def test_tenergy_actueel(leeftijd, actueel):
    assert tenergy_actueel(tenergy(leeftijd_min=leeftijd), NU) is actueel


def test_tenergy_actueel_onbekend():
    assert not tenergy_actueel(None, NU)
    assert not tenergy_actueel(TenergyPrijzen(epex={1: 2.0}), NU)


def prijzen(balans=None, t="standaard", **inst):
    return bereken_prijzen(balans, tenergy() if t == "standaard" else t, Instellingen(**inst), NU)


def test_afnameprijs_zonder_sessie_afnemen():
    p = prijzen()
    assert (p.afnameprijs, p.afname_kaal, p.prijsbron) == (0.38653, 0.2149, "onbalans (TenneT afnemen)")


def test_afnameprijs_sessie_invoeden():
    p = prijzen(BalansKwartier(afrr_importsessie=True, afrr_importprijs=0.0337))
    assert (p.afnameprijs, p.prijsbron) == (0.16728, "aFRR-import (afregelprijs)")


def test_afnameprijs_sessie_zonder_tennet_balans():
    p = prijzen(BalansKwartier(afrr_importsessie=True, afrr_importprijs=0.0337), t=None)
    assert (p.afnameprijs, p.prijsbron) == (0.16728, "aFRR-import (Balans)")


def test_afnameprijs_verouderd_tennet_telt_niet():
    p = prijzen(t=tenergy(leeftijd_min=15))
    assert (p.afnameprijs, p.prijsbron, p.tennet_actueel) == (None, "onbekend", False)


def test_afnameprijs_kwartierprijs_als_terugval():
    p = prijzen(BalansKwartier(onbalans_import=0.3), t=None)         # oude API
    assert (p.afnameprijs, p.prijsbron) == (a(300), "Balans kwartierprijs")


def test_afnameprijs_negeert_dynamisch():
    # 5 nov: dynamisch 0,202, aFRR-sessie: de afnameprijs blijft de aFRR-prijs
    p = prijzen(BalansKwartier(afrr_importsessie=True, dynamische_import=True, dynamisch_prijs=0.20239),
                t=tenergy(invoeden=145.0))
    assert (p.afnameprijs, p.prijsbron) == (a(145), "aFRR-import (afregelprijs)")


def test_boostprijs_dynamisch_van_balans():
    p = prijzen(BalansKwartier(dynamische_import=True, dynamisch_prijs=0.05))
    assert (p.boostprijs, p.boost_bron, p.dynamisch_kaal) == (a(50), "dynamisch (Balans)", 0.05)


def test_boostprijs_dynamisch_uit_epex_sinds_december():
    # Balans geeft day_ahead_import: null; de EPEX-prijs vult aan
    p = prijzen(BalansKwartier(dynamische_import=True), t=tenergy(epex=42.0))
    assert (p.boostprijs, p.boost_bron, p.dynamisch_kaal, p.dynamisch_bron) == (a(42), "dynamisch (EPEX)", 0.042, "EPEX")


def test_boostprijs_dynamisch_zonder_prijs():
    p = prijzen(BalansKwartier(dynamische_import=True))
    assert p.dynamisch_kaal is None and p.boost_bron == "onbalans (TenneT afnemen)"


def test_boostprijs_dynamisch_plus_afrr_is_afrr():
    p = prijzen(BalansKwartier(afrr_importsessie=True, dynamische_import=True, dynamisch_prijs=0.22437),
                t=tenergy(invoeden=168.88))
    assert (p.boostprijs, p.boost_bron) == (a(168.88), "aFRR-import (afregelprijs)")


def test_kwartierprijs_zoals_balans():
    sessie = dict(afrr_importsessie=True, kwartier_afrr_import=True, afrr_importprijs=0.02)
    assert prijzen(BalansKwartier(**sessie)).kwartierprijs == a(20)
    assert prijzen(BalansKwartier(dynamische_import=True, dynamisch_prijs=0.05)).kwartierprijs == a(50)
    p = prijzen(BalansKwartier(dynamische_import=True, dynamisch_prijs=0.06, dynamisch_afrr_prijs=0.04, **sessie))
    assert p.kwartierprijs == a(40)
    # december: geen gemengde prijs meer -> gewoon gemiddelde, zoals Balans het toonde
    p = prijzen(BalansKwartier(dynamische_import=True, **sessie), t=tenergy(epex=60.0))
    assert p.kwartierprijs == a(40)
    assert prijzen(BalansKwartier()).kwartierprijs is None


def test_exportprijs():
    assert prijzen(BalansKwartier(afrr_exportsessie=True)).export_kaal == 0.2149          # Afnemen
    p = prijzen()
    assert (p.exportprijs, p.export_kaal, p.export_bron) == (0.01717, 0.0337, "onbalans (TenneT invoeden)")
    p = prijzen(BalansKwartier(afrr_exportsessie=True, afrr_exportprijs=0.27), t=None)
    assert (p.export_kaal, p.export_bron) == (0.27, "aFRR-export (Balans)")
    p = prijzen(BalansKwartier(dynamische_export=True))
    assert (p.exportprijs, p.export_bron) == (None, "dynamische export (prijs onbekend)")
    assert prijzen(t=None).export_bron == "onbekend"


def test_grenzen_vast():
    p = prijzen(pauze_boven=0.4, boost_onder=-0.05, export_onder=0.3)
    assert (p.pauzegrens, p.boostgrens, p.exportgrens, p.grens_bron) == (0.4, -0.05, 0.3, "vast")


def test_grenzen_epex_dag():
    # Goedkoopste kwartier 100 EUR/MWh = 0,2475 all-in, duurste 500 = 0,7315: verschil 0,484.
    # Boost onder 10 %, pauze boven 80 % van dat verschil. Export onder 20 % met de formule van
    # de exportprijs: van 0,08347 tot 0,48347.
    p = prijzen(t=tenergy(epex=300.0, dag=(100.0, 500.0)), prijsgrenzen=GRENZEN_EPEX)
    assert (p.epex_laagste, p.epex_hoogste) == (0.2475, 0.7315)
    assert (p.boostgrens, p.exportgrens, p.pauzegrens, p.grens_bron) == (0.2959, 0.16347, 0.6347, "EPEX-dag")


def test_exportgrens_epex_dag_is_een_plek_in_de_dag():
    # Een kale exportprijs op 20 % van de dag (180 EUR/MWh) ligt op de grens, erboven niet meer
    for invoeden, goedkoop in ((179.0, True), (180.0, True), (181.0, False)):
        p = prijzen(t=tenergy(invoeden=invoeden, dag=(100.0, 500.0)), prijsgrenzen=GRENZEN_EPEX)
        assert (p.exportprijs <= p.exportgrens) is goedkoop


def test_grenzen_epex_dag_hangen_niet_af_van_het_kwartier():
    # 3 december 2026: EPEX 205,6-929,6 EUR/MWh. Om 18:00 (929,6) mocht een boost t.o.v. het
    # huidige kwartier (-20 %) nog tot ongeveer 1,00 EUR/kWh; t.o.v. de dag blijft hij bij
    # de goedkoopste kwartieren, en de pauze bij de duurste.
    for nu_prijs in (205.6, 500.0, 929.6):
        p = prijzen(t=tenergy(epex=nu_prijs, dag=(205.6, 929.6)), prijsgrenzen=GRENZEN_EPEX)
        assert p.boostgrens == pytest.approx(0.46288, abs=1e-5)
        assert p.pauzegrens == pytest.approx(1.07611, abs=1e-5)


def test_grenzen_epex_dag_negatief():
    # Goedkoopste kwartier -300 EUR/MWh = -0,2365 all-in, duurste 100 = 0,2475
    p = prijzen(t=tenergy(dag=(-300.0, 100.0)), prijsgrenzen=GRENZEN_EPEX)
    assert (p.boostgrens, p.exportgrens, p.pauzegrens) == (-0.1881, -0.23653, 0.1507)
    # Een hele dag onder nul all-in: nooit pauzeren terwijl je betaald krijgt om af te nemen
    p = prijzen(t=tenergy(dag=(-500.0, -200.0)), prijsgrenzen=GRENZEN_EPEX)
    assert p.pauzegrens == 0.0 and p.boostgrens < 0


def test_grenzen_epex_dag_pauze_nooit_onder_boost():
    p = prijzen(t=tenergy(dag=(100.0, 500.0)), prijsgrenzen=GRENZEN_EPEX, pauze_dag=5.0, boost_dag=30.0)
    assert p.pauzegrens == p.boostgrens == 0.3927


def test_grenzen_epex_onbekend_valt_terug_op_vast():
    p = prijzen(prijsgrenzen=GRENZEN_EPEX, pauze_boven=0.4)
    assert (p.pauzegrens, p.grens_bron) == (0.4, "vast (EPEX onbekend)")
    # Alleen het huidige kwartier is niet genoeg: de hele dag is nodig
    p = prijzen(t=tenergy(epex=100.0), prijsgrenzen=GRENZEN_EPEX, pauze_boven=0.4)
    assert (p.pauzegrens, p.grens_bron, p.epex) == (0.4, "vast (EPEX onbekend)", 0.2475)


# --- Voorwaarden -------------------------------------------------------------------

def meting(**kw) -> Metingen:
    return Metingen(
        modus=kw.get("modus", "smart"), modus_opties=tuple(kw.get("opties", ("off", "smart", "now"))),
        aangesloten=kw.get("aangesloten", True), laadt=kw.get("laadt", False),
        net=kw.get("net", 400), accu=kw.get("accu", 0), auto=kw.get("auto_kw", 0.0) * 1000,
        soc=kw.get("soc", 70), max_stroom=kw.get("max_stroom", 16), min_stroom=kw.get("min_stroom", 6),
        fasen=kw.get("fasen", 3))


def beoordeel(this="off", leeftijd=60, status=RUST, **kw):
    """Beoordeel zoals het template met 'this' (de huidige toestand en sinds wanneer)."""
    inst = Instellingen(boost_bij=kw.get("boost_bij", AFRR_ONBALANS), boost_onder=kw.get("grens", 0.20),
                        min_vermogen=kw.get("min_import", 2), boost_import=kw.get("boost_import", True),
                        boost_export=kw.get("boost_export", True), export_onder=kw.get("export_grens", 0.40),
                        negeer_ondergrens=kw.get("negeer", False), laadstroom=kw.get("laadstroom", STROOM_VOL))
    sessie = kw.get("sessie", False)
    afname = a(kw.get("kaal", 80))
    dyn = kw.get("dyn")
    boost = allin(dyn, inst) if dyn is not None and not sessie else afname
    p = Prijzen(afnameprijs=afname, boostprijs=boost, dynamisch_kaal=dyn, exportprijs=kw.get("exportprijs"),
                pauzegrens=inst.pauze_boven, boostgrens=inst.boost_onder, exportgrens=inst.export_onder)
    b = BalansKwartier(afrr_importsessie=sessie, afrr_exportsessie=kw.get("exportsessie", False))
    v = Voorwaarden(NU - 120 * MINUUT)
    for naam in ("goedkope_import", "goedkope_export"):
        getattr(v, naam).aan = this == "on"
        getattr(v, naam).sinds = NU - leeftijd * MINUUT
    for naam in ("ems_import", "ems_export"):
        getattr(v, naam).aan = kw.get(naam, False)
    t = v.bijwerken(p, b, meting(**kw), inst, status, kw.get("regelen", False), NU)
    return v, t


GI = "goedkope_import"
IMPORT = dict(net=12500, accu=-11300, kaal=52.8)  # aFRR-import van 12 kW


@pytest.mark.parametrize("kw, this, leeftijd, verwacht", [
    (dict(IMPORT, sessie=True), "off", 60, True),                    # sessie: direct
    (dict(IMPORT), "off", 60, False),                                # geen sessie, import < 90 s
    (dict(IMPORT, ems_import=True), "off", 60, True),                # geen sessie, import >= 90 s
    (dict(net=400, accu=300, kaal=52.8, sessie=True), "off", 60, False),  # sessie, maar geen import
    (dict(net=12500, accu=-11300, kaal=65, sessie=True), "off", 60, False),  # prijs 0,21
    (dict(IMPORT, sessie=True), "off", 4, False),                    # 5 min rust na een boost
    (dict(IMPORT, sessie=True), "off", 6, True),
    (dict(IMPORT, sessie=True, boost_import=False), "off", 60, False),  # boost uit
    (dict(IMPORT, sessie=True, boost_import=False), "on", 60, False),   # uitgezet: stoppen
    (dict(net=12500, accu=-11300, kaal=-1000, sessie=True), "off", 60, True),  # negatieve prijs
    (dict(IMPORT, sessie=True, soc=36), "off", 60, False),           # onder de ondergrens
    (dict(IMPORT, sessie=True, soc=50), "off", 60, True),
    (dict(IMPORT, soc=48.5), "on", 60, True),                        # doorgaan: >= ondergrens - 2
    (dict(IMPORT, soc=47), "on", 60, False),
    (dict(net=30, accu=10500, auto_kw=10, kaal=52.8), "on", 60, False),  # accu voedt de auto
    (dict(net=1500, accu=8000, auto_kw=10, kaal=52.8), "on", 60, True),  # min 2 -> grens 1 kW
    (dict(net=900, accu=9000, auto_kw=10, kaal=52.8), "on", 60, False),
    (dict(net=7500, accu=2000, auto_kw=10, kaal=52.8, min_import=8), "on", 60, True),
    (dict(net=6500, accu=3000, auto_kw=10, kaal=52.8, min_import=8), "on", 60, False),
    (dict(net=200, accu=9500, auto_kw=10, kaal=52.8, min_import=0.5), "on", 60, True),
    (dict(net=-100, accu=9800, auto_kw=10, kaal=52.8, min_import=0.5), "on", 60, False),
    (dict(net=5000, accu=5500, auto_kw=10, kaal=52.8, sessie=True, boost_bij=ALLEEN_AFRR), "on", 60, True),
    # negatieve grens: alleen boosten als je betaald krijgt om af te nemen
    (dict(net=12500, accu=-11300, kaal=-150, sessie=True, grens=-0.05), "off", 60, True),
    (dict(net=12500, accu=-11300, kaal=-140, sessie=True, grens=-0.05), "off", 60, False),
])
def test_goedkope_import(kw, this, leeftijd, verwacht):
    assert beoordeel(this, leeftijd, **kw)[0].ruw[GI] is verwacht


@pytest.mark.parametrize("kw, this, verwacht", [
    (dict(IMPORT, sessie=True, boost_bij=ALLEEN_AFRR), "off", True),
    (dict(IMPORT, ems_import=True, boost_bij=ALLEEN_AFRR), "off", False),  # onbalans telt niet
    (dict(IMPORT, boost_bij=ALLEEN_AFRR), "on", False),                     # sessie voorbij
    (dict(IMPORT), "on", True),                                             # aFRR + onbalans
    # dynamisch: prijs 0,04 kaal, Afnemen 0,12
    (dict(net=10200, accu=-9100, kaal=120, dyn=0.04, boost_bij=AFRR_DYNAMISCH), "off", True),
    (dict(net=10200, accu=-9100, kaal=120, dyn=0.04, boost_bij=ALLEEN_AFRR), "off", False),
    (dict(net=10200, accu=-9100, kaal=120, dyn=0.04), "off", True),         # aFRR + onbalans: direct
    (dict(net=10200, accu=-9100, kaal=120, boost_bij=AFRR_DYNAMISCH, ems_import=True), "off", False),
    (dict(net=10200, accu=-9100, kaal=120, dyn=0.20, boost_bij=AFRR_DYNAMISCH), "off", False),  # te duur
    (dict(net=10200, accu=-9100, kaal=30, dyn=0.20, sessie=True, boost_bij=AFRR_DYNAMISCH), "off", True),
])
def test_boost_bij(kw, this, verwacht):
    assert beoordeel(this, **kw)[0].ruw[GI] is verwacht


@pytest.mark.parametrize("kw, this, verwacht", [
    (dict(IMPORT, sessie=True, regelen=True), "off", True),
    (dict(net=5000, accu=-3500, kaal=52.8, sessie=True), "off", True),
    (dict(net=5000, accu=-3500, kaal=52.8, sessie=True, regelen=True), "off", False),  # 3,2 kW < 4,14 kW
    (dict(net=5000, accu=-3500, kaal=52.8, sessie=True, regelen=True, fasen=1), "off", True),
    (dict(net=5000, accu=-4500, kaal=52.8, sessie=True, regelen=True), "off", True),
    (dict(net=5000, accu=1500, auto_kw=6.5, kaal=52.8, sessie=True, regelen=True), "on", False),
    (dict(net=5000, accu=800, auto_kw=5.8, kaal=52.8, sessie=True, regelen=True), "on", True),
])
def test_goedkope_import_met_regeling(kw, this, verwacht):
    assert beoordeel(this, **kw)[0].ruw[GI] is verwacht


GE = "goedkope_export"
EXPORT = dict(net=-8000, accu=8400, exportprijs=0.36, export_grens=0.40)


@pytest.mark.parametrize("kw, this, leeftijd, verwacht", [
    (dict(EXPORT, exportsessie=True), "off", 60, True),
    (dict(EXPORT), "off", 60, False),                          # geen sessie, < 90 s
    (dict(EXPORT, ems_export=True), "off", 60, True),
    (dict(EXPORT, exportsessie=True, boost_export=False), "off", 60, False),
    (dict(EXPORT, exportsessie=True, exportprijs=0.41), "off", 60, False),
    (dict(EXPORT, exportsessie=True, exportprijs=0.40), "off", 60, True),     # op de grens
    (dict(EXPORT, exportsessie=True, exportprijs=None), "off", 60, False),
    (dict(EXPORT, exportsessie=True, soc=40), "off", 60, False),
    (dict(EXPORT, exportsessie=True, soc=40, negeer=True), "off", 60, True),
    (dict(EXPORT, exportsessie=True, accu=300), "off", 60, False),           # niet uit de thuisaccu
    (dict(EXPORT, exportsessie=True, net=-1500, accu=1900), "off", 60, False),
    (dict(EXPORT, exportsessie=True), "off", 4, False),
    (dict(EXPORT, exportsessie=True, exportprijs=-0.10, export_grens=-0.05), "off", 60, True),
    # buiten de handel dekt het EMS de auto uit de thuisaccu: geen teruglevering
    (dict(net=50, accu=4700, auto_kw=4.14, exportprijs=0.36, export_grens=0.40, exportsessie=True), "off", 60, False),
    # doorgaan
    (dict(net=-8000, accu=18400, auto_kw=10, exportprijs=0.41, export_grens=0.40), "on", 60, True),
    (dict(net=-8000, accu=18400, auto_kw=10, exportprijs=0.43, export_grens=0.40), "on", 60, False),
    (dict(net=-300, accu=12000, auto_kw=11.2, exportprijs=0.36, export_grens=0.40), "on", 60, True),
    (dict(net=500, accu=12000, auto_kw=11.5, exportprijs=0.36, export_grens=0.40), "on", 60, False),
    (dict(EXPORT, soc=47), "on", 60, False),
    (dict(EXPORT, soc=10, negeer=True), "on", 60, True),
    (dict(EXPORT, boost_export=False), "on", 60, False),
])
def test_goedkope_export(kw, this, leeftijd, verwacht):
    assert beoordeel(this, leeftijd, **kw)[0].ruw[GE] is verwacht


def test_ems_import_en_export_na_90_s():
    v = Voorwaarden(NU)
    p = Prijzen(afnameprijs=0.3, pauzegrens=0.35)
    m = meting(net=12500, accu=-11300)
    assert not v.bijwerken(p, None, m, Instellingen(), RUST, False, NU).ems_import
    assert not v.bijwerken(p, None, m, Instellingen(), RUST, False, NU + 89_000).ems_import
    assert v.bijwerken(p, None, m, Instellingen(), RUST, False, NU + 90_000).ems_import
    v = Voorwaarden(NU)
    m = meting(net=-8000, accu=8400)
    assert not v.bijwerken(p, None, m, Instellingen(), RUST, False, NU).ems_export
    assert v.bijwerken(p, None, m, Instellingen(), RUST, False, NU + 90_000).ems_export
    # buiten de handel dekt het EMS de auto: geen export
    assert not Voorwaarden(NU).bijwerken(p, None, meting(net=30, accu=10500, auto_kw=10), Instellingen(),
                                         RUST, False, NU).ems_export


def test_prijspiek_hysterese_en_vertraging():
    v = Voorwaarden(NU)
    m = meting(laadt=True)

    def piek(prijs, t):
        return v.bijwerken(Prijzen(afnameprijs=prijs, pauzegrens=0.35), None, m, Instellingen(), RUST, False, t).prijspiek

    assert piek(0.391, NU)                     # direct aan
    assert piek(0.336, NU + MINUUT)            # >= 0,33: blijft aan
    assert piek(0.312, NU + 2 * MINUUT)        # < 0,33: nog 2 min aan
    assert piek(0.312, NU + 3 * MINUUT)
    assert not piek(0.312, NU + 4 * MINUUT)
    assert not piek(0.336, NU + 5 * MINUUT)    # 0,336 < 0,35: niet opnieuw aan


def doel(status=RUST, piek=False, gi=False, ge=False, prijs_onbekend_min=None, **kw):
    v = Voorwaarden(NU - 120 * MINUUT)
    v.prijspiek.aan = piek
    v.goedkope_import.aan, v.goedkope_export.aan = gi, ge
    inst = Instellingen(actief=kw.pop("actief", True), boost_import=gi, boost_export=ge)
    p = Prijzen(afnameprijs=0.5 if piek else 0.3, pauzegrens=0.35)
    if prijs_onbekend_min is not None:
        v.piek_onbekend_sinds = NU - prijs_onbekend_min * MINUUT
        p = Prijzen()
    # 'gi/ge' blijven aan dankzij de 2 min uitstel, ook al zijn de voorwaarden nu niet vervuld
    return v.bijwerken(p, None, meting(**kw), inst, status, False, NU)


@pytest.mark.parametrize("args, verwacht", [
    (dict(laadt=True, piek=True), PAUZE),
    (dict(piek=True), GEEN),                                   # aangesloten maar laadt niet
    (dict(status=PAUZE, piek=True), PAUZE),
    (dict(status=PAUZE, prijs_onbekend_min=5), PAUZE),         # prijs weg: pauze blijft 15 min
    (dict(status=PAUZE, prijs_onbekend_min=20), GEEN),
    (dict(gi=True), BOOST),
    (dict(ge=True), BOOST),
    (dict(laadt=True, piek=True, gi=True), PAUZE),             # piek gaat voor
    (dict(piek=True, ge=True), GEEN),                          # geen boost starten tijdens een piek
    (dict(piek=True, gi=True), GEEN),
    (dict(status=BOOST, piek=True, ge=True), BOOST),           # loopt al, auto laadt niet
    (dict(status=HANDMATIG, piek=True, ge=True), BOOST),       # handmatig tot de boost voorbij is
    (dict(aangesloten=False, laadt=True, piek=True), GEEN),
    (dict(actief=False, laadt=True, piek=True), GEEN),         # BEVCC uit
])
def test_doel(args, verwacht):
    assert doel(**args).doel == verwacht


def test_reden():
    assert doel(gi=True).reden == "import"
    assert doel(ge=True).reden == "export"
    assert doel(gi=True, ge=True).reden == "import"
    assert doel().reden == ""


def test_vertraagd():
    v = Vertraagd(0, aan_na=10, uit_na=20)
    assert not v.bijwerken(True, 5) and v.bijwerken(True, 15) and v.sinds == 15
    assert v.bijwerken(False, 16) and v.bijwerken(True, 30) and v.bijwerken(False, 31)
    assert not v.bijwerken(False, 51) and v.sinds == 51


# --- Laadstroom ------------------------------------------------------------------------

def stroom(status=BOOST, gi=True, ge=False, bewaard=None, modus=STROOM_REGELEN, vaste=10, **kw):
    t = Toestand(goedkope_import=gi, goedkope_export=ge)
    return laadstroom_doel(Instellingen(laadstroom=modus, vaste_stroom=vaste), meting(**kw), status, t, bewaard)


@pytest.mark.parametrize("kw, verwacht", [
    (dict(net=5000, accu=-4500), 6),                         # 4,2 kW / 690 W per A
    (dict(net=5000, accu=-360, auto_kw=4.14, max_stroom=6, bewaard=16), 6),
    (dict(net=5000, accu=-2000, auto_kw=4.14), 8),
    (dict(net=12500, accu=-11300), 15),
    (dict(net=20000, accu=-19000), 16),                      # niet boven de oorspronkelijke stroom
    (dict(net=5000, accu=3000, auto_kw=4.14), 6),            # niet onder de minimale stroom
    (dict(net=5000, accu=-2000, fasen=1), 7),
    (dict(net=20000, accu=-19000, max_stroom=9, bewaard=32), 26),   # omhoog: 300 W extra marge
    (dict(net=9000, accu=-890, auto_kw=7.59, max_stroom=11, bewaard=16), 11),   # hysterese
    (dict(net=9000, accu=-1300, auto_kw=7.59, max_stroom=11, bewaard=16), 12),
    (dict(net=9000, accu=-250, auto_kw=7.59, max_stroom=11, bewaard=16), 10),
    (dict(net=5000, accu=-4500, min_stroom=8), 8),
])
def test_laadstroom_regelen_import(kw, verwacht):
    assert stroom(**kw).doel == verwacht


@pytest.mark.parametrize("kw, verwacht", [
    (dict(net=-8000, accu=8400), 11),                         # 7,7 kW
    (dict(net=-8000, accu=18400, auto_kw=10), 16),            # omvormer niet vol: alles
    (dict(net=-460, accu=12000, auto_kw=11.04), 16),          # omvormer vol, 0,46 kW over
    (dict(net=40, accu=12000, auto_kw=11.04), 15),            # anders van het net
])
def test_laadstroom_regelen_export(kw, verwacht):
    assert stroom(gi=False, ge=True, **kw).doel == verwacht


@pytest.mark.parametrize("vaste, kw, verwacht", [
    (10, {}, 10),
    (25, {}, 16),                       # niet boven de oorspronkelijke stroom
    (4, {}, 6),                         # niet onder de minimale stroom
    (25, dict(max_stroom=10, bewaard=32), 25),
])
def test_laadstroom_vast(vaste, kw, verwacht):
    assert stroom(modus=STROOM_VAST, vaste=vaste, **kw).doel == verwacht


@pytest.mark.parametrize("kw", [dict(status=RUST), dict(modus=STROOM_VOL), dict(accu=None), dict(max_stroom=None)])
def test_laadstroom_geen_doel(kw):
    assert stroom(**kw).doel is None


def test_laadstroom_info():
    s = stroom(gi=False, ge=True, fasen=1, max_stroom=9, bewaard=16)
    assert (s.reden, s.fasen, s.oorspronkelijk) == ("export", 1, 16)


# --- Sturing ---------------------------------------------------------------------------

def tak(doel, status=RUST, modus="smart", bewaard="smart", gebeurtenis="tik", modus_na_status=False,
        van_onbeschikbaar=False, snel="now"):
    return kies_sturing(Context(doel, status, modus, snel, bewaard, modus_na_status, gebeurtenis, van_onbeschikbaar))


@pytest.mark.parametrize("args, verwacht", [
    (dict(doel=PAUZE), "D"),
    (dict(doel=PAUZE, modus="now"), "D"),
    (dict(doel=PAUZE, modus="off"), None),
    (dict(doel=BOOST), "E"),
    (dict(doel=BOOST, modus="now"), None),                                    # alleen vanuit Smart
    (dict(doel=BOOST, status=PAUZE, modus="off"), "E"),
    (dict(doel=BOOST, status=PAUZE, modus="off", bewaard="now"), "F"),
    (dict(doel=GEEN, status=PAUZE, modus="off"), "F"),
    (dict(doel=GEEN, status=BOOST, modus="now"), "F"),
    (dict(doel=PAUZE, status=BOOST, modus="now"), "D"),
    (dict(doel=PAUZE, status=PAUZE, modus="smart", gebeurtenis="modus", modus_na_status=True), "B2"),
    (dict(doel=PAUZE, status=PAUZE, modus="smart", gebeurtenis="modus", van_onbeschikbaar=True), "B1"),
    (dict(doel=PAUZE, status=PAUZE, modus="smart", gebeurtenis="controle"), "A"),
    (dict(doel=PAUZE, status=PAUZE, modus="off", gebeurtenis="controle"), None),
    (dict(doel=PAUZE, status=PAUZE, modus="smart", gebeurtenis="controle", modus_na_status=True), None),
    (dict(doel=GEEN, status=HANDMATIG), "C"),
    (dict(doel=PAUZE, status=HANDMATIG), None),
    (dict(doel=GEEN), None),
    (dict(doel=BOOST, modus="fast", snel="fast", status=BOOST), None),       # boost loopt al
    # EVCC vóór 0.316: PV en Min+PV tellen als Smart
    (dict(doel=PAUZE, modus="pv"), "D"),
    (dict(doel=PAUZE, modus="minpv"), "D"),
    (dict(doel=BOOST, modus="pv"), "E"),
    (dict(doel=BOOST, modus="minpv"), "E"),
    (dict(doel=BOOST, status=PAUZE, modus="off", bewaard="minpv"), "E"),
    (dict(doel=GEEN, status=BOOST, modus="now", bewaard="pv"), "F"),
    (dict(doel=PAUZE, status=PAUZE, modus="minpv", gebeurtenis="modus", modus_na_status=True), "B2"),
])
def test_sturing(args, verwacht):
    assert tak(**args) == verwacht


@pytest.mark.parametrize("opties, slim, herstelbaar, niet", [
    (("off", "smart", "now"), "smart", ("smart", "now"), ("pv", "minpv", "off")),
    (("off", "pv", "minpv", "now"), "pv", ("pv", "minpv", "now"), ("smart", "off")),  # EVCC vóór 0.316
    ((), "smart", ("smart", "pv", "minpv", "now"), ("off", None)),                     # opties onbekend
])
def test_slimme_modus(opties, slim, herstelbaar, niet):
    m = Metingen(modus_opties=opties)
    assert m.slim == slim
    assert all(m.herstelbaar(x) for x in herstelbaar)
    assert not any(m.herstelbaar(x) for x in niet)


def test_verwacht():
    assert Context(GEEN, BOOST, "now", "now", "smart", False).verwacht == "now"
    assert Context(GEEN, PAUZE, "off", "now", "smart", False).verwacht == "off"
    assert Context(GEEN, RUST, "off", "now", "smart", False).verwacht == ""


@pytest.mark.parametrize("opties, snel", [
    (("off", "smart", "now"), "now"), (("off", "pv", "minpv", "now"), "now"), (("off", "smart", "fast"), "fast"), ((), "now"),
])
def test_snel(opties, snel):
    assert Metingen(modus_opties=opties).snel == snel


@pytest.mark.parametrize("args, verwacht", [
    (dict(actief=True, huidig=16, doel=6), "B"),
    (dict(actief=True, huidig=16, doel=16), None),
    (dict(actief=True, huidig=16, doel=6, doel_rijp=False), None),
    (dict(actief=True, huidig=6, doel=8, bewaard=16, ingesteld=6), "B"),
    (dict(actief=True, huidig=12, doel=6, bewaard=16, ingesteld=6), "A"),          # iemand anders
    (dict(actief=True, huidig=16, doel=6, bewaard=16, ingesteld=6, ingesteld_oud=False), "B"),
    (dict(actief=True, huidig=16, doel=6, ingesteld="handmatig"), None),
    (dict(actief=True, huidig=None, doel=6), None),
    (dict(actief=False, huidig=6, bewaard=16, ingesteld=6), "C"),
    (dict(actief=False, huidig=None, bewaard=16, ingesteld=6), None),
    (dict(actief=False, huidig=16, ingesteld="handmatig"), "D"),
    (dict(actief=False, huidig=16), None),
])
def test_regeling(args, verwacht):
    standaard = dict(huidig=None, doel=None, bewaard=None, ingesteld=None, ingesteld_oud=True, doel_rijp=True)
    assert kies_regeling(**{**standaard, **args}) == verwacht
