"""Bronnen van BEVCC: de Balans-API, de onbalanspagina van Tenergy en energy-charts.

Alleen standaard-Python, geen Home Assistant: de functies hier lezen een
antwoord en geven terug wat BEVCC nodig heeft. Tijden zijn milliseconden sinds
1970 (UTC), zoals in de Balans-API; prijzen zijn kaal.

Balans-API (onofficieel): /customer/current-prices/api/
- prices[]: per kwartier start/end en 'values'. Sinds 18 november 2026 alleen
  nog de prijzen die voor jouw EMS gelden (afrr_import tijdens een
  aFRR-importsessie, day_ahead_import / day_ahead_afrr_import bij dynamische
  import), geen onbalansprijzen meer. Sinds 20 november 2026 is
  day_ahead_import vaak null: de dynamische prijs vult BEVCC dan aan met de
  EPEX-prijs. Oude velden (onbalans_import enz.) tellen nog als ze er zijn.
- afrrDiscovery[]: per kwartier 'directions' (import/export) van een
  aFRR-sessie.
- dayAheadPlans[]: geplande dynamische import of export per kwartier
  (direction, quantityW). Dat plan, niet de aanwezigheid van een prijs, zegt
  of een kwartier dynamisch is.
Balans meldt een nieuw kwartier pas een paar minuten na de start. In de eerste
5 minuten telt daarom het vorige kwartier, zolang het nieuwe nog niet gemeld is.

Tenergy (services.tenergy.nl/public.aspx/actualimbalanceprices): TenneT-gegevens
per minuut. De pagina bevat grafiekdata met tijdstempels: PRICES_TAKE
('Afnemen'), PRICES_FEED ('Invoeden') en APX_PRICES (de EPEX day-ahead-prijs
voor Nederland, per kwartier). Lukt dat niet, dan de tabel (tijd HH:MM). De
grafiek loopt van ongeveer een dag terug tot zo'n 11 uur vooruit: de EPEX-prijzen
van de hele dag van vandaag staan er pas vanaf het begin van de middag in. Een
onmogelijke prijs (zoals op 7 december 2026 even doorkwam) telt niet.

energy-charts (api.energy-charts.info/price, Fraunhofer ISE; gegevens
Bundesnetzagentur | SMARD.de, CC BY 4.0): de EPEX day-ahead-prijzen per kwartier
van een hele dag. Alleen voor de prijsgrenzen t.o.v. de EPEX-dag, als Tenergy de
dag nog niet compleet heeft.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, time, timedelta, timezone
import html as _html
import json
import re
from typing import Any
from zoneinfo import ZoneInfo

KWARTIER = 900_000
MINUUT = 60_000
OVERLOOP = 300_000
NL = ZoneInfo("Europe/Amsterdam")
# Europese technische prijsgrens voor balanceringsenergie (EUR/MWh); daarboven bestaat geen prijs
PRIJS_GRENS = 15_000


def _getal(waarde: Any) -> float | None:
    if isinstance(waarde, bool) or not isinstance(waarde, (int, float)):
        return None
    return float(waarde)


# --- Balans-API ---------------------------------------------------------------


@dataclass(frozen=True)
class BalansKwartier:
    """Wat de Balans-API zegt over het lopende kwartier (kaal, EUR/kWh)."""

    afrr_importsessie: bool = False
    afrr_exportsessie: bool = False
    dynamische_import: bool = False
    dynamische_export: bool = False
    dynamisch_vermogen: float | None = None  # W, uit het plan
    afrr_importprijs: float | None = None
    dynamisch_prijs: float | None = None  # van Balans; sinds 20-11-2026 vaak leeg
    dynamisch_afrr_prijs: float | None = None  # 'Dynamisch + aFRR'
    afrr_exportprijs: float | None = None
    onbalans_import: float | None = None  # oude API (tot 18-11-2026)
    onbalans_export: float | None = None  # oude API
    gemeld: bool = False  # het lopende kwartier staat al in prices[]
    kwartier_afrr_import: bool = False  # sessie in dit kwartier zelf (zonder overloop)


def is_balans_antwoord(data: Any) -> bool:
    """Een geldig antwoord: JSON met prices[] (anders: inlogpagina of storing)."""
    return isinstance(data, dict) and isinstance(data.get("prices"), list)


def balans_kwartier(data: dict, nu: int) -> BalansKwartier:
    """Het lopende kwartier volgens de Balans-API, op tijdstip nu (ms)."""
    q = nu - nu % KWARTIER
    overloop = nu - q < OVERLOOP

    richtingen: dict[int, list] = {}
    for item in data.get("afrrDiscovery") or []:
        if isinstance(item, dict) and isinstance(item.get("start"), int):
            richtingen[item["start"]] = item.get("directions") or []

    rijen: dict[int, dict] = {}
    for p in data.get("prices") or []:
        if isinstance(p, dict) and isinstance(p.get("start"), int):
            rijen[p["start"]] = p.get("values") or {}

    plannen: dict[tuple[int, str], dict] = {}
    for p in data.get("dayAheadPlans") or []:
        if isinstance(p, dict) and isinstance(p.get("start"), int) and p.get("direction") in ("import", "export"):
            plannen[(p["start"], p["direction"])] = p

    gemeld = q in rijen
    # Overloop: het vorige kwartier telt in de eerste 5 min, zolang Balans het
    # lopende nog niet meldt.
    vorige = q - KWARTIER if overloop and not gemeld else None

    def sessie(richting: str) -> bool:
        if richting in richtingen.get(q, []):
            return True
        return overloop and richting in richtingen.get(q - KWARTIER, [])

    def plan(richting: str) -> dict | None:
        if (q, richting) in plannen:
            return plannen[(q, richting)]
        if vorige is not None:
            return plannen.get((vorige, richting))
        return None

    rij = rijen.get(q)
    dyn_rij = rij if rij is not None else (rijen.get(vorige) if vorige is not None else None)
    import_plan = plan("import")
    export_in_kwartier = "export" in richtingen.get(q, [])

    return BalansKwartier(
        afrr_importsessie=sessie("import"),
        afrr_exportsessie=sessie("export"),
        dynamische_import=import_plan is not None,
        dynamische_export=plan("export") is not None,
        dynamisch_vermogen=_getal(import_plan.get("quantityW")) if import_plan else None,
        afrr_importprijs=_getal((rij or {}).get("afrr_import")),
        dynamisch_prijs=_getal((dyn_rij or {}).get("day_ahead_import")),
        dynamisch_afrr_prijs=_getal((dyn_rij or {}).get("day_ahead_afrr_import")),
        afrr_exportprijs=_getal((rij or {}).get("afrr_export")) if export_in_kwartier else None,
        onbalans_import=_getal((rij or {}).get("onbalans_import")),
        onbalans_export=_getal((rij or {}).get("onbalans_export")),
        gemeld=gemeld,
        kwartier_afrr_import="import" in richtingen.get(q, []),
    )


# --- Tenergy --------------------------------------------------------------------


@dataclass(frozen=True)
class TenergyPrijzen:
    """Live onbalansprijzen (EUR/MWh) en EPEX-prijzen per kwartier (EUR/MWh)."""

    afnemen: float | None = None
    invoeden: float | None = None
    tijdstip: int | None = None  # ms, de minuut waar afnemen/invoeden bij horen
    bron: str = ""  # 'grafiek' of 'tabel'
    epex: dict[int, float] = field(default_factory=dict)  # kwartierstart -> EUR/MWh

    @property
    def tijd(self) -> str | None:
        """Tijd van de prijs, HH:MM in Nederlandse tijd."""
        if self.tijdstip is None:
            return None
        return datetime.fromtimestamp(self.tijdstip / 1000, NL).strftime("%H:%M")

    def epex_op(self, nu: int) -> float | None:
        """De EPEX-prijs van het kwartier waarin nu valt."""
        return self.epex.get(nu - nu % KWARTIER)

    def epex_dag(self, nu: int) -> tuple[float, float] | None:
        """Laagste en hoogste EPEX-prijs van de dag (00:00-24:00 Nederlandse tijd) waarin nu
        valt. None als minder dan 90 % van de kwartieren van die dag bekend is."""
        dag = datetime.fromtimestamp(nu / 1000, NL).date()
        begin = int(datetime.combine(dag, time(), NL).timestamp() * 1000)
        eind = int(datetime.combine(dag + timedelta(days=1), time(), NL).timestamp() * 1000)
        prijzen = [w for t, w in self.epex.items() if begin <= t < eind]
        if not prijzen or len(prijzen) < 0.9 * (eind - begin) / KWARTIER:
            return None
        return min(prijzen), max(prijzen)


def _bestaat(prijs: float) -> bool:
    """Kan deze prijs (EUR/MWh) bestaan? Anders is het een storing bij Tenergy (ook NaN)."""
    return abs(prijs) <= PRIJS_GRENS


_GRAFIEK = re.compile(r"data\s*=\s*(\{[\s\S]*?\})\s*;\s*serialChart\.updateChart")


def _reeks(grafiek: dict, naam: str) -> dict[int, float]:
    for serie in grafiek.get("ChartSeries") or []:
        if isinstance(serie, dict) and serie.get("Id") == naam:
            uit: dict[int, float] = {}
            for punt in serie.get("Data") or []:
                waarde = _getal(punt.get("Value")) if isinstance(punt, dict) else None
                tijd = re.search(r"-?\d+", str(punt.get("Key"))) if isinstance(punt, dict) else None
                if waarde is not None and _bestaat(waarde) and tijd is not None:
                    uit[int(tijd.group())] = waarde
            return uit
    return {}


def _uit_grafiek(pagina: str, nu: int) -> TenergyPrijzen | None:
    m = _GRAFIEK.search(pagina)
    if not m:
        return None
    try:
        grafiek = json.loads(m.group(1))
    except ValueError:
        return None
    afnemen, invoeden = _reeks(grafiek, "PRICES_TAKE"), _reeks(grafiek, "PRICES_FEED")
    # Alleen hele minuten met beide prijzen; Tenergy zet een vooruitgeschoven
    # laatste punt neer, dus niets meer dan 1 minuut in de toekomst.
    minuten = [t for t in afnemen if t in invoeden and t % MINUUT == 0 and t <= nu + MINUUT]
    epex = {t: w for t, w in _reeks(grafiek, "APX_PRICES").items() if t % KWARTIER == 0}
    if not minuten:
        return TenergyPrijzen(epex=epex) if epex else None
    t = max(minuten)
    return TenergyPrijzen(afnemen[t], invoeden[t], t, "grafiek", epex)


_TABEL = re.compile(r"(<table[^>]*>.*?Invoeden.*?Afnemen.*?</table>)", re.S | re.I)
_GETAL = re.compile(r"-?\d[\d,.]*")


def _schoon(cel: str) -> str:
    tekst = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", _html.unescape(cel))).strip()
    return tekst.replace("−", "-").replace("–", "-")


def _uit_tabel(pagina: str, nu: int) -> TenergyPrijzen | None:
    m = _TABEL.search(pagina)
    tabel = m.group(1) if m else pagina
    rijen = re.findall(r"<tr[^>]*>.*?</tr>", tabel, re.S | re.I)
    for rij in rijen:
        cellen = [_schoon(c) for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", rij, re.S | re.I)]
        if (len(cellen) >= 9 and _GETAL.fullmatch(cellen[-1]) and _GETAL.fullmatch(cellen[-2])
                and re.fullmatch(r"\d{1,2}:\d{2}", cellen[2])):
            uur, minuut = map(int, cellen[2].split(":"))
            nu_nl = datetime.fromtimestamp(nu / 1000, NL)
            moment = nu_nl.replace(hour=uur, minute=minuut, second=0, microsecond=0)
            if moment > nu_nl + timedelta(minutes=5):
                moment -= timedelta(days=1)
            # 1.234,56 -> 1234.56
            afnemen, invoeden = (float(c.replace(".", "").replace(",", ".")) for c in (cellen[-1], cellen[-2]))
            if _bestaat(afnemen) and _bestaat(invoeden):
                return TenergyPrijzen(afnemen, invoeden, int(moment.timestamp() * 1000), "tabel")
    return None


def tenergy_prijzen(pagina: str, nu: int) -> TenergyPrijzen | None:
    """Lees de pagina: eerst de grafiekdata, anders de tabel."""
    grafiek = _uit_grafiek(pagina, nu)
    if grafiek is not None and grafiek.tijdstip is not None:
        return grafiek
    tabel = _uit_tabel(pagina, nu)
    if tabel is not None:
        return TenergyPrijzen(tabel.afnemen, tabel.invoeden, tabel.tijdstip, tabel.bron,
                              grafiek.epex if grafiek else {})
    return grafiek


def energycharts_prijzen(data: Any) -> dict[int, float]:
    """EPEX-prijzen per kwartier (kwartierstart in ms -> EUR/MWh) uit een antwoord van
    energy-charts (/price). Leeg als het antwoord er anders uitziet."""
    if not isinstance(data, dict):
        return {}
    tijden, prijzen = data.get("unix_seconds"), data.get("price")
    if not isinstance(tijden, list) or not isinstance(prijzen, list) or len(tijden) != len(prijzen):
        return {}
    if "MWh" not in str(data.get("unit") or "EUR / MWh"):
        return {}
    uit: dict[int, float] = {}
    for seconden, prijs in zip(tijden, prijzen):
        seconden, prijs = _getal(seconden), _getal(prijs)
        if seconden is not None and prijs is not None and int(seconden * 1000) % KWARTIER == 0:
            uit[int(seconden * 1000)] = prijs
    return uit


def nu_ms(moment: datetime | None = None) -> int:
    """Tijdstip in milliseconden sinds 1970."""
    return int((moment or datetime.now(timezone.utc)).timestamp() * 1000)
