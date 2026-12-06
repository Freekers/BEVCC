"""De sturing: leest EVCC en de bronnen, beslist, en zet de EVCC-modus en de
maximale laadstroom. Vervangt de automatiseringen van de YAML-versie.

EVCC blijft de baas. BEVCC zet alleen de modus (Uit bij een prijspiek, Snel bij
een boost) en, als dat gekozen is, de maximale laadstroom tijdens een boost, en
zet daarna terug wat er stond. Wijzigt iemand anders de modus of de stroom
tijdens een pauze of boost, dan stapt BEVCC opzij tot die voorbij is.
"""
from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import CALLBACK_TYPE, Event, EventStateChangedData, HomeAssistant, State, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_call_later, async_track_state_change_event, async_track_time_interval
from homeassistant.helpers.storage import Store

from .bronnen import BalansKwartier, TenergyPrijzen, balans_kwartier, nu_ms
from .const import CONF_LAADPUNT, CONF_PREFIX, DOMAIN, LOGGER, NAAM, TIK
from .coordinator import BalansCoordinator, EpexDag, TenergyCoordinator
from .logica import (
    BOOST, GRENZEN_EPEX, HANDMATIG, MINUUT, PAUZE, RUST, SECONDE, STROOM_REGELEN, STROOM_VOL, Context, Instellingen,
    Metingen, Prijzen, Stroomdoel, Toestand, Voorwaarden, bereken_prijzen, kies_regeling, kies_sturing,
    laadstroom_doel,
)

ONBESCHIKBAAR = (STATE_UNAVAILABLE, STATE_UNKNOWN)
MELDING_MODUS = "bevcc_modus_mislukt"
MELDING_HERSTEL = "bevcc_herstel_mislukt"
MELDING_STROOM = "bevcc_laadstroom_herstel"


@dataclass
class Beeld:
    """Wat BEVCC nu ziet en wil; de entiteiten tonen dit."""

    metingen: Metingen = field(default_factory=Metingen)
    balans: BalansKwartier | None = None
    tenergy: TenergyPrijzen | None = None
    prijzen: Prijzen = field(default_factory=Prijzen)
    toestand: Toestand = field(default_factory=Toestand)
    stroomdoel: Stroomdoel = field(default_factory=lambda: Stroomdoel(None, "import", 3, None))
    ruw: dict[str, bool] = field(default_factory=dict)


def _getal(state: State | None, kw_naar_w: bool = False) -> float | None:
    if state is None or state.state in ONBESCHIKBAAR:
        return None
    try:
        waarde = float(state.state)
    except ValueError:
        return None
    if kw_naar_w and state.attributes.get("unit_of_measurement") == "kW":
        waarde *= 1000
    return waarde


def _aan(state: State | None) -> bool | None:
    if state is None or state.state not in ("on", "off"):
        return None
    return state.state == "on"


def _ms(moment: datetime) -> int:
    return int(moment.timestamp() * 1000)


class Bevcc:
    """Eén BEVCC-installatie (config entry)."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, balans: BalansCoordinator,
                 tenergy: TenergyCoordinator) -> None:
        self.hass, self.entry = hass, entry
        self.balans, self.tenergy = balans, tenergy
        self.epex_dag = EpexDag(hass, entry, self.plan_tik)
        self.prefix: str = entry.data[CONF_PREFIX]
        self.laadpunt: str = entry.data[CONF_LAADPUNT]
        self.inst = Instellingen()
        nu = nu_ms()
        self.voorwaarden = Voorwaarden(nu)
        self.beeld = Beeld()
        # Bewaarde toestand (overleeft een herstart)
        self.status = RUST
        self.status_sinds = nu
        self.te_herstellen_modus = "smart"
        self.te_herstellen_stroom: int | None = None
        self.ingestelde_stroom: int | str | None = None
        self.ingesteld_sinds = 0
        self._store: Store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")
        # Gebeurtenissen
        self._controle_gedaan = True
        self._modus_wissel: int | None = None
        self._modus_van: str | None = None
        self._doel_stroom: int | None = None
        self._doel_stroom_sinds = 0
        self._doel_stroom_direct = False
        self._stroom_herstel_na = 0
        self._luisteraars: list[Callable[[], None]] = []
        self._opruimen: list[CALLBACK_TYPE] = []
        self._bezig = asyncio.Lock()
        self._gepland: CALLBACK_TYPE | None = None
        self.logboek_entiteit: str | None = None  # select.bevcc_evcc_modus, gezet door die entiteit

    # --- EVCC-entiteiten -----------------------------------------------------------

    def evcc(self, domein: str, naam: str, laadpunt: bool = True) -> str:
        if laadpunt:
            return f"{domein}.{self.prefix}_{self.laadpunt}_{naam}"
        return f"{domein}.{self.prefix}_{naam}"

    @property
    def modus_entiteit(self) -> str:
        return self.evcc("select", "mode")

    @property
    def stroom_entiteit(self) -> str:
        return self.evcc("select", "max_current")

    def _evcc_entiteiten(self) -> list[str]:
        return [self.modus_entiteit, self.stroom_entiteit, self.evcc("select", "min_current"),
                self.evcc("binary_sensor", "connected"), self.evcc("binary_sensor", "charging"),
                self.evcc("sensor", "charge_power"), self.evcc("sensor", "phases_active"),
                self.evcc("select", "phases"), self.evcc("sensor", "grid_power", False),
                self.evcc("sensor", "battery_power", False), self.evcc("sensor", "battery_soc", False)]

    def metingen(self) -> Metingen:
        st = self.hass.states.get
        modus = st(self.modus_entiteit)
        actief = _getal(st(self.evcc("sensor", "phases_active")))
        ingesteld = _getal(st(self.evcc("select", "phases")))
        if actief in (1, 2, 3):
            fasen = int(actief)
        elif ingesteld in (1, 3):
            fasen = int(ingesteld)
        else:
            fasen = 3
        return Metingen(
            modus=modus.state if modus is not None else None,
            modus_opties=tuple(modus.attributes.get("options") or ()) if modus is not None else (),
            aangesloten=_aan(st(self.evcc("binary_sensor", "connected"))),
            laadt=_aan(st(self.evcc("binary_sensor", "charging"))),
            net=_getal(st(self.evcc("sensor", "grid_power", False)), True),
            accu=_getal(st(self.evcc("sensor", "battery_power", False)), True),
            auto=_getal(st(self.evcc("sensor", "charge_power")), True),
            soc=_getal(st(self.evcc("sensor", "battery_soc", False))),
            max_stroom=_getal(st(self.stroom_entiteit)),
            min_stroom=_getal(st(self.evcc("select", "min_current"))),
            fasen=fasen,
        )

    # --- Levensloop -------------------------------------------------------------------

    async def async_laad(self) -> None:
        data = await self._store.async_load() or {}
        self.status = data.get("status", RUST)
        self.status_sinds = data.get("status_sinds", self.status_sinds)
        self.te_herstellen_modus = data.get("te_herstellen_modus", "smart")
        self.te_herstellen_stroom = data.get("te_herstellen_stroom")
        self.ingestelde_stroom = data.get("ingestelde_stroom")
        self.ingesteld_sinds = data.get("ingesteld_sinds", 0)

    def _bewaar(self) -> None:
        self._store.async_delay_save(lambda: {
            "status": self.status, "status_sinds": self.status_sinds,
            "te_herstellen_modus": self.te_herstellen_modus, "te_herstellen_stroom": self.te_herstellen_stroom,
            "ingestelde_stroom": self.ingestelde_stroom, "ingesteld_sinds": self.ingesteld_sinds}, 1)

    async def async_start(self) -> None:
        self._opruimen.append(self.balans.async_add_listener(self.plan_tik))
        self._opruimen.append(self.tenergy.async_add_listener(self.plan_tik))
        self._opruimen.append(async_track_time_interval(self.hass, self._async_tik_interval, TIK))
        self._opruimen.append(async_track_state_change_event(self.hass, self._evcc_entiteiten(), self._evcc_gewijzigd))
        modus = self.hass.states.get(self.modus_entiteit)
        if modus is not None:
            self._modus_van = modus.state
        for coordinator in (self.balans, self.tenergy):
            self.entry.async_create_background_task(self.hass, coordinator.async_refresh(),
                                                    f"{DOMAIN} eerste ophalen {coordinator.name}")
        self.plan_tik()

    async def async_stop(self) -> None:
        for opruimen in self._opruimen:
            opruimen()
        self._opruimen.clear()
        if self._gepland:
            self._gepland()
            self._gepland = None
        await self._store.async_save({
            "status": self.status, "status_sinds": self.status_sinds,
            "te_herstellen_modus": self.te_herstellen_modus, "te_herstellen_stroom": self.te_herstellen_stroom,
            "ingestelde_stroom": self.ingestelde_stroom, "ingesteld_sinds": self.ingesteld_sinds})

    @callback
    def luister(self, terugroep: Callable[[], None]) -> CALLBACK_TYPE:
        self._luisteraars.append(terugroep)
        return lambda: self._luisteraars.remove(terugroep)

    @callback
    def instelling(self, sleutel: str, waarde) -> None:
        """Een instelling veranderde (number/select/switch)."""
        setattr(self.inst, sleutel, waarde)
        self.plan_tik()

    @callback
    def plan_tik(self) -> None:
        """Binnenkort opnieuw beoordelen (samengevoegd: hooguit één keer per seconde)."""
        if self._gepland is None:
            self._gepland = async_call_later(self.hass, 1, self._async_tik_gepland)

    async def _async_tik_gepland(self, _now: datetime) -> None:
        self._gepland = None
        await self.async_tik()

    async def _async_tik_interval(self, _now: datetime) -> None:
        await self.async_tik()

    @callback
    def _evcc_gewijzigd(self, event: Event[EventStateChangedData]) -> None:
        if event.data["entity_id"] == self.modus_entiteit:
            oud, nieuw = event.data["old_state"], event.data["new_state"]
            if (oud.state if oud else None) != (nieuw.state if nieuw else None):
                self._modus_wissel = nu_ms()
                self._modus_van = oud.state if oud else None
        self.plan_tik()

    # --- Beoordelen ----------------------------------------------------------------------

    def _regelen(self, m: Metingen) -> bool:
        return (self.inst.laadstroom == STROOM_REGELEN and m.max_stroom is not None
                and self.ingestelde_stroom != "handmatig")

    def beoordeel(self, nu: int) -> Beeld:
        m = self.metingen()
        balans = None
        if self.balans.last_update_success and self.balans.data is not None:
            balans = balans_kwartier(self.balans.data, nu)
        tenergy = self.tenergy.data
        if self.inst.prijsgrenzen == GRENZEN_EPEX:
            tenergy = self.epex_dag.aanvullen(tenergy, nu)
        prijzen = bereken_prijzen(balans, tenergy, self.inst, nu)
        toestand = self.voorwaarden.bijwerken(prijzen, balans, m, self.inst, self.status, self._regelen(m), nu)
        stroomdoel = laadstroom_doel(self.inst, m, self.status, toestand, self.te_herstellen_stroom)
        self.beeld = Beeld(m, balans, tenergy, prijzen, toestand, stroomdoel, dict(self.voorwaarden.ruw))
        return self.beeld

    def _meld_luisteraars(self) -> None:
        for terugroep in list(self._luisteraars):
            terugroep()

    async def async_tik(self) -> None:
        if self._bezig.locked():
            return  # een vorige ronde wacht nog op EVCC; de volgende tik beoordeelt opnieuw
        async with self._bezig:
            nu = nu_ms()
            beeld = self.beoordeel(nu)
            self._meld_luisteraars()
            try:
                await self._async_sturing(beeld, nu)
                await self._async_regeling(nu)
            except Exception:  # noqa: BLE001 - de sturing mag nooit stoppen
                LOGGER.exception("Fout in de sturing van BEVCC")
            self._meld_luisteraars()

    # --- Sturing van de EVCC-modus ------------------------------------------------------------

    def _gebeurtenis(self, nu: int) -> tuple[str, bool]:
        """'controle' 1 min na pauze/boost, 'modus' als de modus 30 s stabiel is na een wissel."""
        if self.status in (PAUZE, BOOST) and not self._controle_gedaan and nu - self.status_sinds >= MINUUT:
            self._controle_gedaan = True
            return "controle", False
        if self._modus_wissel is not None and nu - self._modus_wissel >= 30 * SECONDE:
            self._modus_wissel = None
            return "modus", self._modus_van in ONBESCHIKBAAR or self._modus_van is None
        return "tik", False

    async def _async_sturing(self, beeld: Beeld, nu: int) -> None:
        m, doel = beeld.metingen, beeld.toestand.doel
        modus_state = self.hass.states.get(self.modus_entiteit)
        gebeurtenis, van_onbeschikbaar = self._gebeurtenis(nu)
        snel = m.snel
        bewaard = self.te_herstellen_modus if m.herstelbaar(self.te_herstellen_modus) else m.slim
        modus_na_status = modus_state is not None and _ms(modus_state.last_changed) > self.status_sinds
        c = Context(doel, self.status, m.modus, snel, bewaard, modus_na_status, gebeurtenis, van_onbeschikbaar)
        stap = kies_sturing(c)
        if stap is None:
            return
        info = self._info(beeld)
        if stap == "A":
            self._zet_status(RUST, nu)
            await self._logboek(f"Modus '{c.verwacht}' is NIET overgenomen, staat nog op '{m.modus}'. "
                                "Nieuwe poging bij de volgende beoordeling.")
            persistent_notification.async_create(
                self.hass, f"De EVCC-modus staat na 1 minuut nog op '{m.modus}' in plaats van '{c.verwacht}'. "
                "Controleer de EVCC-integratie.", title=NAAM, notification_id=MELDING_MODUS)
        elif stap == "B1":
            await self._zet_modus(c.verwacht)
            await self._logboek(f"EVCC kwam terug op '{m.modus}' tijdens {self.status}; opnieuw '{c.verwacht}' ingesteld")
        elif stap == "B2":
            oud = self.status
            self._zet_status(HANDMATIG, nu)
            await self._logboek(f"Modus handmatig op '{m.modus}' gezet tijdens {oud}; BEVCC wacht tot {doel} voorbij is")
        elif stap == "C":
            self._zet_status(RUST, nu)
        elif stap == "D":
            terug = m.modus if self.status == RUST else bewaard
            if self.status == RUST:
                self.te_herstellen_modus = m.modus or m.slim
            self._zet_status(PAUZE, nu)
            await self._zet_modus("off")
            await self._logboek(f"Gepauzeerd (prijspiek): {info}; daarna terug naar '{terug}'")
        elif stap == "E":
            # Vanuit Smart (of PV, Min+PV), of na een pauze: daarna terug naar die modus
            self.te_herstellen_modus = m.modus if self.status == RUST and m.modus else bewaard
            self._zet_status(BOOST, nu)
            await self._zet_modus(snel)
            p = beeld.prijzen
            if beeld.toestand.reden == "export":
                waarom = f"goedkope teruglevering, exportprijs € {p.exportprijs}/kWh, {p.export_bron}"
            else:
                waarom = f"goedkope EMS-import, boostprijs € {p.boostprijs}/kWh, {p.boost_bron}"
            await self._logboek(f"Boost ({waarom}): {info}; daarna terug naar '{self.te_herstellen_modus}'")
        elif stap == "F":
            oud, verwacht = self.status, c.verwacht
            self._zet_status(RUST, nu)
            if m.modus in (verwacht, None) or m.modus in ONBESCHIKBAAR:
                gelukt = False
                for _poging in range(3):
                    await self._zet_modus(bewaard)
                    if await self._wacht(lambda: self._modus() not in (verwacht, None, *ONBESCHIKBAAR), 60):
                        gelukt = True
                        break
                if not gelukt:
                    persistent_notification.async_create(
                        self.hass, f"3 keer geprobeerd de EVCC-modus terug te zetten naar '{bewaard}', maar hij staat "
                        f"nog op '{self._modus()}'. Zet de modus zelf in EVCC en controleer de EVCC-integratie.",
                        title=NAAM, notification_id=MELDING_HERSTEL)
            await self._logboek(f"Vrijgegeven ({oud} -> {doel}): {info}; modus nu '{self._modus()}' (doel '{bewaard}')")

    def _info(self, beeld: Beeld) -> str:
        m, p = beeld.metingen, beeld.prijzen
        return (f"prijs € {p.afnameprijs}/kWh ({p.prijsbron}), net {m.net} W, thuisaccu {m.accu} W / {m.soc} %, "
                f"auto {m.auto} W")

    def _modus(self) -> str | None:
        state = self.hass.states.get(self.modus_entiteit)
        return state.state if state is not None else None

    def _zet_status(self, status: str, nu: int) -> None:
        self.status, self.status_sinds = status, nu
        self._controle_gedaan = status not in (PAUZE, BOOST)
        self._bewaar()

    async def _zet_modus(self, optie: str) -> None:
        await self._kies(self.modus_entiteit, optie)

    async def _kies(self, entiteit: str, optie: str) -> None:
        try:
            await self.hass.services.async_call("select", "select_option",
                                                {"entity_id": entiteit, "option": optie}, blocking=True)
        except (HomeAssistantError, ValueError) as err:
            LOGGER.warning("BEVCC kon %s niet op '%s' zetten: %s", entiteit, optie, err)

    async def _wacht(self, voorwaarde: Callable[[], bool], seconden: int) -> bool:
        for _ in range(seconden):
            if voorwaarde():
                return True
            await asyncio.sleep(1)
        return voorwaarde()

    async def _logboek(self, bericht: str) -> None:
        data = {"name": NAAM, "message": bericht}
        if self.logboek_entiteit:
            data["entity_id"] = self.logboek_entiteit
        LOGGER.info(bericht)
        if self.hass.services.has_service("logbook", "log"):
            try:
                await self.hass.services.async_call("logbook", "log", data, blocking=True)
            except HomeAssistantError as err:
                LOGGER.debug("Logboek niet beschikbaar: %s", err)

    # --- Laadstroom ---------------------------------------------------------------------------

    async def _async_regeling(self, nu: int) -> None:
        beeld = self.beeld
        actief = self.status == BOOST and self.inst.laadstroom != STROOM_VOL
        huidig_f = _getal(self.hass.states.get(self.stroom_entiteit))
        huidig = int(round(huidig_f)) if huidig_f is not None else None
        doel = beeld.stroomdoel.doel if actief else None
        if doel != self._doel_stroom:
            self._doel_stroom_direct = self._doel_stroom is None
            self._doel_stroom, self._doel_stroom_sinds = doel, nu
        doel_rijp = self._doel_stroom_direct or nu - self._doel_stroom_sinds >= 20 * SECONDE
        stap = kies_regeling(actief, huidig, doel, self.te_herstellen_stroom, self.ingestelde_stroom,
                             nu - self.ingesteld_sinds >= MINUUT, doel_rijp)
        if stap == "A":
            oud = self.ingestelde_stroom
            self.ingestelde_stroom, self.te_herstellen_stroom = "handmatig", None
            self._bewaar()
            await self._logboek(f"Maximale laadstroom staat op {huidig} A in plaats van {oud} A (handmatig gewijzigd "
                                "of niet overgenomen door EVCC); BEVCC regelt de laadstroom niet meer tot de boost voorbij is")
        elif stap == "B":
            if self.te_herstellen_stroom is None:
                self.te_herstellen_stroom = huidig
                m = beeld.metingen
                await self._logboek(
                    f"Laadstroom {'vast' if self.inst.laadstroom != STROOM_REGELEN else 'geregeld'} "
                    f"({beeld.stroomdoel.reden}): maximaal {huidig} A -> {doel} A bij {beeld.stroomdoel.fasen} fase(n); "
                    f"net {m.net} W, thuisaccu {m.accu} W, auto {m.auto} W")
            self.ingestelde_stroom, self.ingesteld_sinds = doel, nu
            self._doel_stroom_direct = False
            self._bewaar()
            await self._kies(self.stroom_entiteit, str(doel))
        elif stap == "C" and nu >= self._stroom_herstel_na:
            bewaard = self.te_herstellen_stroom
            van_bevcc = huidig == self.ingestelde_stroom
            if van_bevcc and huidig != bewaard:
                await self._kies(self.stroom_entiteit, str(bewaard))
                await self._wacht(lambda: _getal(self.hass.states.get(self.stroom_entiteit)) == bewaard, 60)
            nu_stroom = _getal(self.hass.states.get(self.stroom_entiteit))
            if not van_bevcc or nu_stroom == bewaard:
                self.te_herstellen_stroom = self.ingestelde_stroom = None
                self._bewaar()
                persistent_notification.async_dismiss(self.hass, MELDING_STROOM)
                await self._logboek(f"Maximale laadstroom terug naar {bewaard} A" if van_bevcc else
                                    f"Maximale laadstroom niet teruggezet: staat op {huidig} A (handmatig gewijzigd)")
            else:
                self._stroom_herstel_na = nu + 5 * MINUUT
                persistent_notification.async_create(
                    self.hass, f"De maximale laadstroom van EVCC staat na de boost nog op {nu_stroom} A in plaats van "
                    f"{bewaard} A. BEVCC probeert het elke 5 minuten opnieuw. Controleer de EVCC-integratie, of zet de "
                    "maximale laadstroom zelf terug.", title=NAAM, notification_id=MELDING_STROOM)
        elif stap == "D":
            self.ingestelde_stroom = None
            self._bewaar()
