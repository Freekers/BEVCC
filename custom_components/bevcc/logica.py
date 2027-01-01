"""Beslissingen van BEVCC: prijzen, grenzen, voorwaarden, doel en laadstroom.

Alleen standaard-Python, geen Home Assistant. Tijden in milliseconden sinds
1970, vermogens in watt (net + = afname, thuisaccu + = ontladen), prijzen in
EUR/kWh. All-in (afname) = kaal x 1,21 + leverkosten + energiebelasting. Een teruggeleverde
kWh levert sinds 2027 (einde van het salderen) kaal - leverkosten zonder btw op.

Pauze  (EVCC-modus Uit): all-in afnameprijs boven de pauzegrens, terwijl de
       auto laadt.
Boost  (EVCC-modus Snel): goedkope EMS-import (boostprijs onder de boostgrens)
       of goedkope teruglevering (exportprijs op of onder de exportgrens).
Smart heette in EVCC vóór 0.316 PV, en Min+PV was Smart met 'altijd laden'; BEVCC
behandelt die twee als Smart en zet na een pauze of boost de modus terug die er stond.
Grenzen zijn vaste prijzen, of een plek tussen de goedkoopste (0 %) en de duurste
(100 %) EPEX-kwartierprijs van vandaag ("EPEX-dag").
"""
from __future__ import annotations

from dataclasses import dataclass
import math

try:
    from .bronnen import KWARTIER, BalansKwartier, TenergyPrijzen
except ImportError:  # los geladen in de tests
    from bronnen import KWARTIER, BalansKwartier, TenergyPrijzen  # type: ignore[no-redef]

BTW = 1.21
SECONDE = 1000
MINUUT = 60 * SECONDE

# Keuzes (zoals ze in Home Assistant getoond worden)
ALLEEN_AFRR = "alleen aFRR"
AFRR_DYNAMISCH = "aFRR + dynamisch"
AFRR_ONBALANS = "aFRR + dynamisch + onbalans"  # alle EMS-import
BOOST_BIJ = [ALLEEN_AFRR, AFRR_DYNAMISCH, AFRR_ONBALANS]

GRENZEN_VAST = "vaste prijzen"
GRENZEN_EPEX = "t.o.v. EPEX-dag"
PRIJSGRENZEN = [GRENZEN_VAST, GRENZEN_EPEX]

# Keuzes die van naam veranderden: oude naam -> nieuwe keuze
OUDE_KEUZES = {
    "aFRR + onbalans": AFRR_ONBALANS,  # tot 2.1: zelfde gedrag, de naam liet dynamisch weg
    "t.o.v. EPEX": GRENZEN_EPEX,  # 2.0-2.1: t.o.v. het huidige kwartier; nu t.o.v. de dag
}

STROOM_VOL = "vol vermogen"
STROOM_REGELEN = "regelen op import/export"
STROOM_VAST = "vaste laadstroom"
LAADSTROOM = [STROOM_VOL, STROOM_REGELEN, STROOM_VAST]

RUST, PAUZE, BOOST, HANDMATIG = "rust", "pauze", "boost", "handmatig"
STATUSSEN = [RUST, PAUZE, BOOST, HANDMATIG]
GEEN = "geen"
DOELEN = [GEEN, PAUZE, BOOST]
VOLT = 230
MARGE = 300  # W


@dataclass
class Instellingen:
    """Alle instellingen; standaardwaarden zoals bij een nieuwe installatie."""

    actief: bool = True
    prijsgrenzen: str = GRENZEN_VAST
    pauze_boven: float = 0.35
    boost_onder: float = 0.20
    export_onder: float = 0.15
    # EPEX-dag: plek tussen de goedkoopste (0 %) en de duurste (100 %) kwartierprijs van vandaag
    pauze_dag: float = 80.0
    boost_dag: float = 10.0
    export_dag: float = 20.0
    boost_import: bool = True
    boost_export: bool = False
    boost_bij: str = ALLEEN_AFRR
    negeer_ondergrens: bool = False
    min_vermogen: float = 2.0  # kW
    accu_ondergrens: float = 50.0
    energiebelasting: float = 0.1065  # incl. btw, 2027, eerste schijf (0,08802 zonder btw)
    leverkosten: float = 0.02  # incl. btw
    laadstroom: str = STROOM_VOL
    vaste_stroom: float = 10.0  # A


SLIM = ("smart", "pv", "minpv")  # EVCC's Smart, en PV en Min+PV van EVCC vóór 0.316


def slimme_modus(opties: tuple[str, ...] | list[str]) -> str:
    """API-waarde van Smart: 'smart', of 'pv' bij EVCC vóór 0.316 (zonder 'smart')."""
    return "pv" if "pv" in opties and "smart" not in opties else "smart"


@dataclass(frozen=True)
class Metingen:
    """Wat EVCC meldt (None = onbekend)."""

    modus: str | None = None
    modus_opties: tuple[str, ...] = ()
    aangesloten: bool | None = None
    laadt: bool | None = None
    net: float | None = None
    accu: float | None = None
    auto: float | None = None
    soc: float | None = None
    max_stroom: float | None = None
    min_stroom: float | None = None
    fasen: int = 3

    @property
    def snel(self) -> str:
        """API-waarde van EVCC's modus Snel ('now'; alleen 'fast' als dat de optie is)."""
        return "fast" if "fast" in self.modus_opties and "now" not in self.modus_opties else "now"

    @property
    def slim(self) -> str:
        return slimme_modus(self.modus_opties)

    def herstelbaar(self, modus: str | None) -> bool:
        """Kan BEVCC na een pauze of boost naar deze modus terug (Smart of Snel)?"""
        return modus in (*SLIM, self.snel) and (not self.modus_opties or modus in self.modus_opties)


def allin(kaal: float, inst: Instellingen) -> float:
    """Wat een afgenomen kWh kost."""
    return round(kaal * BTW + inst.leverkosten + inst.energiebelasting, 5)


def allin_export(kaal: float, inst: Instellingen) -> float:
    """Wat een teruggeleverde kWh oplevert: sinds 2027 zonder energiebelasting en btw."""
    return round(kaal - inst.leverkosten / BTW, 5)


def tenergy_actueel(tenergy: TenergyPrijzen | None, nu: int) -> bool:
    """Live prijs bekend en niet verouderd (nieuwste minuut hooguit 10 min oud,
    tot 5 min 'in de toekomst' telt als klokverschil)."""
    if tenergy is None or tenergy.afnemen is None or tenergy.tijdstip is None:
        return False
    leeftijd = (nu - tenergy.tijdstip) / MINUUT
    return -5 <= leeftijd <= 10


# --- Prijzen --------------------------------------------------------------------


@dataclass(frozen=True)
class Prijzen:
    afnameprijs: float | None = None
    afname_kaal: float | None = None
    prijsbron: str = "onbekend"
    boostprijs: float | None = None
    boost_bron: str = "onbekend"
    exportprijs: float | None = None
    export_kaal: float | None = None
    export_bron: str = "onbekend"
    epex: float | None = None
    epex_kaal: float | None = None
    epex_laagste: float | None = None  # all-in, goedkoopste kwartier van vandaag
    epex_hoogste: float | None = None  # all-in, duurste kwartier van vandaag
    dynamisch_kaal: float | None = None
    dynamisch_bron: str = ""
    kwartierprijs: float | None = None
    pauzegrens: float | None = None
    boostgrens: float | None = None
    exportgrens: float | None = None
    grens_bron: str = ""
    tennet_actueel: bool = False


def _grens(laagste: float, hoogste: float, procent: float) -> float:
    # Plek tussen de goedkoopste (0 %) en de duurste (100 %) kwartierprijs van de dag
    return round(laagste + (hoogste - laagste) * procent / 100, 5)


def bereken_prijzen(balans: BalansKwartier | None, tenergy: TenergyPrijzen | None,
                    inst: Instellingen, nu: int) -> Prijzen:
    b = balans or BalansKwartier()
    live = tenergy_actueel(tenergy, nu)
    epex_mwh = tenergy.epex_op(nu) if tenergy is not None else None
    epex_kaal = epex_mwh / 1000 if epex_mwh is not None else None
    epex = allin(epex_kaal, inst) if epex_kaal is not None else None
    dag = tenergy.epex_dag(nu) if tenergy is not None else None
    laagste, hoogste = (allin(dag[0] / 1000, inst), allin(dag[1] / 1000, inst)) if dag else (None, None)

    # Dynamisch (day-ahead): de prijs van Balans, of anders de EPEX-prijs
    dynamisch_kaal, dynamisch_bron = None, ""
    if b.dynamische_import:
        if b.dynamisch_prijs is not None:
            dynamisch_kaal, dynamisch_bron = b.dynamisch_prijs, "Balans"
        elif epex_kaal is not None:
            dynamisch_kaal, dynamisch_bron = epex_kaal, "EPEX"

    # Kwartierprijs zoals het Balans-dashboard hem toont
    afrr = b.afrr_importprijs if b.kwartier_afrr_import else None
    if afrr is not None and dynamisch_kaal is not None:
        mix = b.dynamisch_afrr_prijs if b.dynamisch_afrr_prijs is not None else (afrr + dynamisch_kaal) / 2
        kwartier_kaal = mix
    elif afrr is not None:
        kwartier_kaal = afrr
    elif dynamisch_kaal is not None:
        kwartier_kaal = dynamisch_kaal
    else:
        kwartier_kaal = b.onbalans_import
    kwartierprijs = allin(kwartier_kaal, inst) if kwartier_kaal is not None else None

    # Afnameprijs (pauze, dashboard)
    sessie = b.afrr_importsessie
    if sessie and live:
        afname_kaal, bron = tenergy.invoeden / 1000, "aFRR-import (afregelprijs)"
    elif sessie and b.afrr_importprijs is not None:
        afname_kaal, bron = b.afrr_importprijs, "aFRR-import (Balans)"
    elif live:
        afname_kaal, bron = tenergy.afnemen / 1000, "onbalans (TenneT afnemen)"
    else:
        afname_kaal, bron = None, "Balans kwartierprijs" if kwartierprijs is not None else "onbekend"
    afnameprijs = allin(afname_kaal, inst) if afname_kaal is not None else kwartierprijs

    # Boostprijs: in een dynamisch kwartier zonder aFRR-sessie de dynamische prijs
    if dynamisch_kaal is not None and not sessie:
        boostprijs, boost_bron = allin(dynamisch_kaal, inst), f"dynamisch ({dynamisch_bron})"
    else:
        boostprijs, boost_bron = afnameprijs, bron

    # Exportprijs: aFRR-export = opregelen (Afnemen), anders Invoeden
    if b.dynamische_export:
        export_kaal, export_bron = None, "dynamische export (prijs onbekend)"
    elif b.afrr_exportsessie:
        if live:
            export_kaal, export_bron = tenergy.afnemen / 1000, "aFRR-export (TenneT afnemen)"
        else:
            export_kaal, export_bron = b.afrr_exportprijs, "aFRR-export (Balans)"
    elif live:
        export_kaal, export_bron = tenergy.invoeden / 1000, "onbalans (TenneT invoeden)"
    else:
        export_kaal, export_bron = b.onbalans_export, "Balans kwartierprijs export"
    if export_kaal is None and not b.dynamische_export:
        export_bron = "onbekend"
    exportprijs = allin_export(export_kaal, inst) if export_kaal is not None else None

    # Grenzen
    if inst.prijsgrenzen == GRENZEN_EPEX and laagste is not None and hoogste is not None:
        boostgrens = _grens(laagste, hoogste, inst.boost_dag)
        # De exportgrens met dezelfde formule als de exportprijs: zelfde plek in de dag
        exportgrens = _grens(allin_export(dag[0] / 1000, inst), allin_export(dag[1] / 1000, inst), inst.export_dag)
        # De pauzegrens nooit onder de boostgrens (anders willen pauze en boost bij dezelfde
        # prijs), en nooit pauzeren terwijl je betaald krijgt om af te nemen
        pauzegrens = max(_grens(laagste, hoogste, inst.pauze_dag), boostgrens, 0.0)
        grens_bron = "EPEX-dag"
    else:
        pauzegrens, boostgrens, exportgrens = inst.pauze_boven, inst.boost_onder, inst.export_onder
        grens_bron = "vast (EPEX onbekend)" if inst.prijsgrenzen == GRENZEN_EPEX else "vast"

    return Prijzen(afnameprijs, afname_kaal, bron, boostprijs, boost_bron, exportprijs, export_kaal,
                   export_bron, epex, epex_kaal, laagste, hoogste, dynamisch_kaal, dynamisch_bron, kwartierprijs,
                   pauzegrens, boostgrens, exportgrens, grens_bron, live)


# --- Voorwaarden met vertraging ---------------------------------------------------


class Vertraagd:
    """Aan/uit met vertraging, zoals een template-binary_sensor met delay_on/off.
    'sinds' is het moment van de laatste wisseling (last_changed)."""

    def __init__(self, nu: int, aan_na: int = 0, uit_na: int = 0) -> None:
        self.aan = False
        self.sinds = nu
        self.aan_na, self.uit_na = aan_na, uit_na
        self._kandidaat: bool | None = None
        self._kandidaat_sinds = nu

    def bijwerken(self, ruw: bool, nu: int) -> bool:
        if ruw == self.aan:
            self._kandidaat = None
            return self.aan
        if self._kandidaat != ruw:
            self._kandidaat, self._kandidaat_sinds = ruw, nu
        if nu - self._kandidaat_sinds >= (self.aan_na if ruw else self.uit_na):
            self.aan, self.sinds, self._kandidaat = ruw, nu, None
        return self.aan


@dataclass(frozen=True)
class Toestand:
    """Uitkomst van één beoordeling."""

    prijspiek: bool | None = None  # None = prijs onbekend
    ems_import: bool = False
    ems_export: bool = False
    goedkope_import: bool = False
    goedkope_export: bool = False
    doel: str = GEEN
    reden: str = ""


class Voorwaarden:
    """De voorwaarden voor pauze en boost, met hun vertragingen."""

    def __init__(self, nu: int) -> None:
        self.prijspiek = Vertraagd(nu, uit_na=2 * MINUUT)
        self.piek_onbekend_sinds: int | None = None
        self.ems_import = Vertraagd(nu, aan_na=90 * SECONDE)
        self.ems_export = Vertraagd(nu, aan_na=90 * SECONDE)
        self.goedkope_import = Vertraagd(nu, uit_na=2 * MINUUT)
        self.goedkope_export = Vertraagd(nu, uit_na=2 * MINUUT)
        self.ruw: dict[str, bool] = {}  # de voorwaarden zonder vertraging (diagnose, tests)

    def bijwerken(self, p: Prijzen, b: BalansKwartier | None, m: Metingen, inst: Instellingen,
                  status: str, regelen: bool, nu: int) -> Toestand:
        b = b or BalansKwartier()
        net, accu, auto = m.net or 0.0, m.accu or 0.0, m.auto or 0.0
        soc = m.soc if m.soc is not None else 0.0
        min_vermogen = inst.min_vermogen * 1000

        # Prijspiek: direct aan boven de pauzegrens, uit na 2 min onder grens - 0,02
        if p.afnameprijs is None or p.pauzegrens is None:
            if self.piek_onbekend_sinds is None:
                self.piek_onbekend_sinds = nu
            piek: bool | None = None
        else:
            self.piek_onbekend_sinds = None
            cap = p.pauzegrens
            self.ruw["prijspiek"] = p.afnameprijs > cap or (p.afnameprijs >= cap - 0.02 and self.prijspiek.aan)
            piek = self.prijspiek.bijwerken(self.ruw["prijspiek"], nu)

        self.ruw["ems_import"] = accu < -500 and net - auto > min_vermogen
        self.ruw["ems_export"] = accu > 500 and net < -min_vermogen
        ems_import = self.ems_import.bijwerken(self.ruw["ems_import"], nu)
        ems_export = self.ems_export.bijwerken(self.ruw["ems_export"], nu)

        # Boost bij goedkope import
        prijs = p.boostprijs if p.boostprijs is not None else 99.0
        grens = p.boostgrens
        sessie = b.afrr_importsessie
        ook_onbalans = inst.boost_bij == AFRR_ONBALANS
        ook_dynamisch = inst.boost_bij in (AFRR_DYNAMISCH, AFRR_ONBALANS)
        dynamisch = ook_dynamisch and p.dynamisch_kaal is not None
        min_laden = max(m.min_stroom if m.min_stroom is not None else 6, 1) * VOLT * m.fasen
        aan = inst.boost_import and grens is not None
        gi = self.goedkope_import
        if gi.aan:
            ruw = (aan and prijs < grens + 0.02 and net > max(min_vermogen - 1000, 0)
                   and soc >= inst.accu_ondergrens - 2 and (sessie or dynamisch or ook_onbalans)
                   and (not regelen or accu <= 1000))
        else:
            ruw = (aan and prijs < grens and soc >= inst.accu_ondergrens and accu < -500
                   and net - auto > min_vermogen
                   and (sessie or dynamisch or (ook_onbalans and ems_import))
                   and (not regelen or auto - accu - MARGE >= min_laden)
                   and nu - gi.sinds > 5 * MINUUT)
        self.ruw["goedkope_import"] = bool(ruw)
        goedkope_import = gi.bijwerken(bool(ruw), nu)

        # Boost bij goedkope export
        eprijs = p.exportprijs if p.exportprijs is not None else 99.0
        egrens = p.exportgrens
        negeer = inst.negeer_ondergrens
        aan = inst.boost_export and egrens is not None
        ge = self.goedkope_export
        if ge.aan:
            ruw = (aan and eprijs <= egrens + 0.02 and net < -200
                   and (negeer or soc >= inst.accu_ondergrens - 2))
        else:
            ruw = (aan and eprijs <= egrens and (negeer or soc >= inst.accu_ondergrens)
                   and accu > 500 and net < -min_vermogen
                   and (b.afrr_exportsessie or ems_export)
                   and nu - ge.sinds > 5 * MINUUT)
        self.ruw["goedkope_export"] = bool(ruw)
        goedkope_export = ge.bijwerken(bool(ruw), nu)

        # Doel. Prijs weggevallen: een lopende pauze blijft 15 min staan.
        houd_pauze = (piek is None and status == PAUZE and self.piek_onbekend_sinds is not None
                      and nu - self.piek_onbekend_sinds < 15 * MINUUT)
        if not inst.actief or not m.aangesloten:
            doel = GEEN
        elif (piek or houd_pauze) and (m.laadt or status == PAUZE):
            doel = PAUZE
        elif (goedkope_import or goedkope_export) and not (piek and status == RUST):
            # Niet starten tijdens een prijspiek: zodra de auto laadt, neemt de pauze het meteen over
            doel = BOOST
        else:
            doel = GEEN
        reden = "import" if goedkope_import else "export" if goedkope_export else ""
        return Toestand(piek, ems_import, ems_export, goedkope_import, goedkope_export, doel, reden)


# --- Laadstroom tijdens een boost --------------------------------------------------


@dataclass(frozen=True)
class Stroomdoel:
    doel: int | None
    reden: str
    fasen: int
    oorspronkelijk: int | None


def laadstroom_doel(inst: Instellingen, m: Metingen, status: str, t: Toestand,
                    bewaard: int | None) -> Stroomdoel:
    """De maximale laadstroom die de auto tijdens een boost mag hebben (A).

    vol vermogen      niets aanpassen.
    vaste laadstroom  de ingestelde stroom (tussen de minimale stroom van EVCC en
                      de maximale stroom van voor de boost).
    regelen           wat de auto nu laadt plus de ruimte: bij import wat er naar
                      de thuisaccu gaat, bij export wat er naar het net gaat, min
                      300 W marge; omlaag direct, omhoog pas bij 300 W extra ruimte.
    """
    export = t.goedkope_export and not t.goedkope_import
    reden = "export" if export else "import"
    max_a = bewaard if bewaard is not None else (int(m.max_stroom) if m.max_stroom is not None else None)
    if max_a is None or max_a < 1 or status != BOOST or inst.laadstroom == STROOM_VOL:
        return Stroomdoel(None, reden, m.fasen, max_a)
    min_a = math.ceil(max(m.min_stroom if m.min_stroom is not None else 6, 1))
    if inst.laadstroom == STROOM_VAST:
        doel = int(round(inst.vaste_stroom))
    else:
        meting = m.net if export else m.accu
        if meting is None:
            return Stroomdoel(None, reden, m.fasen, max_a)
        w = VOLT * m.fasen
        beschikbaar = (m.auto or 0.0) - meting - MARGE
        huidig = m.max_stroom or 0
        doel = math.floor(beschikbaar / w)
        if doel > huidig:
            doel = max(int(huidig), math.floor((beschikbaar - MARGE) / w))
    return Stroomdoel(int(max(min(doel, max_a), min_a)), reden, m.fasen, max_a)


# --- Sturing van de EVCC-modus ---------------------------------------------------


@dataclass(frozen=True)
class Context:
    """Alles wat de keuze voor een stap in de sturing nodig heeft."""

    doel: str
    status: str
    modus: str | None
    snel: str
    bewaard: str  # te herstellen modus: Smart (of PV, Min+PV) of snel
    modus_na_status: bool  # de modus veranderde na de laatste statuswissel
    gebeurtenis: str = "tik"  # tik | modus (30 s stabiel) | controle (1 min na pauze/boost)
    van_onbeschikbaar: bool = False  # modus kwam terug uit unavailable/unknown

    @property
    def verwacht(self) -> str:
        return {PAUZE: "off", BOOST: self.snel}.get(self.status, "")


def kies_sturing(c: Context) -> str | None:
    """Welke stap de sturing nu zet (eerste die past), of None.

    A  controle: onze modus is niet bij EVCC aangekomen -> rust + melding
    B1 modus kwam terug uit 'unavailable' anders dan de onze -> opnieuw zetten
    B2 iemand anders wijzigde de modus tijdens pauze/boost -> handmatig
    C  handmatig, situatie voorbij -> rust
    D  pauze (vanuit Smart, Snel of een lopende boost)
    E  boost (alleen vanuit Smart; PV en Min+PV tellen als Smart)
    F  vrijgeven: terug naar de bewaarde modus
    """
    actief = c.status in (PAUZE, BOOST)
    eigen = c.modus in ("off", *SLIM, c.snel) and c.modus != c.verwacht
    if c.gebeurtenis == "controle" and actief and c.modus != c.verwacht and not c.modus_na_status:
        return "A"
    if c.gebeurtenis == "modus" and actief and eigen and c.van_onbeschikbaar:
        return "B1"
    if c.gebeurtenis == "modus" and actief and eigen and c.modus_na_status:
        return "B2"
    if c.status == HANDMATIG and c.doel == GEEN:
        return "C"
    if c.doel == PAUZE and ((c.status == RUST and c.modus in (*SLIM, c.snel)) or c.status == BOOST):
        return "D"
    if c.doel == BOOST and ((c.status == RUST and c.modus in SLIM) or (c.status == PAUZE and c.bewaard in SLIM)):
        return "E"
    if actief and (c.doel == GEEN or (c.doel == BOOST and c.status == PAUZE)):
        return "F"
    return None


def kies_regeling(actief: bool, huidig: int | None, doel: int | None, bewaard: int | None,
                  ingesteld: int | str | None, ingesteld_oud: bool, doel_rijp: bool) -> str | None:
    """Welke stap de laadstroomregeling nu zet, of None.

    A  iemand anders wijzigde de maximale stroom (of EVCC nam hem niet over)
    B  regelen: de maximale stroom naar het doel
    C  boost voorbij of regeling uit: oorspronkelijke stroom terug
    D  opruimen na een handmatige wijziging
    """
    if actief and isinstance(ingesteld, int) and huidig is not None and huidig != ingesteld and ingesteld_oud:
        return "A"
    if actief and ingesteld != "handmatig" and doel is not None and huidig is not None and doel != huidig and doel_rijp:
        return "B"
    if not actief and bewaard is not None and huidig is not None:
        return "C"
    if not actief and ingesteld is not None and bewaard is None:
        return "D"
    return None


def kwartier_van(nu: int) -> int:
    return nu - nu % KWARTIER
