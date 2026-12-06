"""Sensoren: prijzen, grenzen, bronnen, doel, status, laadstroom en EVCC-waarden."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, UnitOfElectricCurrent, UnitOfPower
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .controller import Bevcc
from .entity import BeeldEntiteit
from .logica import DOELEN, STATUSSEN

EUR_KWH = "EUR/kWh"
EUR_MWH = "EUR/MWh"


@dataclass(frozen=True)
class Sensor:
    sleutel: str
    naam: str
    waarde: Callable[[Bevcc], Any]
    eenheid: str | None = None
    klasse: SensorDeviceClass | None = None
    meting: bool = False
    icoon: str | None = None
    attributen: Callable[[Bevcc], dict] | None = None
    altijd: bool = False  # ook beschikbaar zonder waarde
    opties: list[str] | None = None


def _p(b: Bevcc):
    return b.beeld.prijzen


def _t(b: Bevcc):
    return b.beeld.tenergy


SENSOREN: list[Sensor] = [
    # Prijzen (all-in, EUR/kWh) en hun bron
    Sensor("afnameprijs", "Afnameprijs", lambda b: _p(b).afnameprijs, EUR_KWH, meting=True, icoon="mdi:cash-clock",
           attributen=lambda b: {"kaal": _p(b).afname_kaal, "bron": _p(b).prijsbron}),
    Sensor("prijsbron", "Prijsbron", lambda b: _p(b).prijsbron, icoon="mdi:source-branch", altijd=True),
    Sensor("boostprijs", "Boostprijs", lambda b: _p(b).boostprijs, EUR_KWH, meting=True, icoon="mdi:cash-fast",
           attributen=lambda b: {"bron": _p(b).boost_bron}),
    Sensor("exportprijs", "Exportprijs", lambda b: _p(b).exportprijs, EUR_KWH, meting=True, icoon="mdi:cash-refund",
           attributen=lambda b: {"kaal": _p(b).export_kaal, "bron": _p(b).export_bron}),
    Sensor("epex_prijs", "EPEX-prijs", lambda b: _p(b).epex, EUR_KWH, meting=True, icoon="mdi:chart-bell-curve",
           attributen=lambda b: {"kaal": _p(b).epex_kaal, "laagste_vandaag": _p(b).epex_laagste,
                                 "hoogste_vandaag": _p(b).epex_hoogste}),
    Sensor("pauzegrens", "Pauzegrens", lambda b: _p(b).pauzegrens, EUR_KWH, meting=True, icoon="mdi:cash-lock",
           attributen=lambda b: {"bron": _p(b).grens_bron}),
    Sensor("boostgrens", "Boostgrens", lambda b: _p(b).boostgrens, EUR_KWH, meting=True, icoon="mdi:cash-fast",
           attributen=lambda b: {"bron": _p(b).grens_bron}),
    Sensor("exportgrens", "Exportgrens", lambda b: _p(b).exportgrens, EUR_KWH, meting=True, icoon="mdi:cash-refund",
           attributen=lambda b: {"bron": _p(b).grens_bron}),
    Sensor("balans_kwartierprijs", "Balans kwartierprijs", lambda b: _p(b).kwartierprijs, EUR_KWH, meting=True,
           icoon="mdi:currency-eur"),
    Sensor("balans_afrr_importprijs", "Balans aFRR-importprijs",
           lambda b: b.beeld.balans.afrr_importprijs if b.beeld.balans else None, EUR_KWH, meting=True,
           icoon="mdi:currency-eur"),
    Sensor("dynamische_prijs", "Dynamische prijs", lambda b: _p(b).dynamisch_kaal, EUR_KWH, meting=True,
           icoon="mdi:calendar-clock",
           attributen=lambda b: {"bron": _p(b).dynamisch_bron,
                                 "vermogen": b.beeld.balans.dynamisch_vermogen if b.beeld.balans else None}),
    Sensor("balans_exportprijs", "Balans exportprijs",
           lambda b: (b.beeld.balans.afrr_exportprijs if b.beeld.balans.afrr_exportprijs is not None
                      else b.beeld.balans.onbalans_export) if b.beeld.balans else None,
           EUR_KWH, meting=True, icoon="mdi:cash-refund"),
    Sensor("tennet_onbalans", "TenneT onbalans", lambda b: _t(b).afnemen if _p(b).tennet_actueel else None, EUR_MWH,
           meting=True, icoon="mdi:transmission-tower",
           attributen=lambda b: {"afnemen": _t(b).afnemen, "invoeden": _t(b).invoeden, "tijdstip": _t(b).tijdstip,
                                 "tijd": _t(b).tijd, "bron": _t(b).bron} if _t(b) else {}),
    # Besluit en toestand
    Sensor("doel", "Doel", lambda b: b.beeld.toestand.doel, klasse=SensorDeviceClass.ENUM, opties=DOELEN,
           icoon="mdi:target", altijd=True, attributen=lambda b: {"reden": b.beeld.toestand.reden}),
    Sensor("status", "Status", lambda b: b.status, klasse=SensorDeviceClass.ENUM, opties=STATUSSEN,
           icoon="mdi:state-machine", altijd=True,
           attributen=lambda b: {"te_herstellen_modus": b.te_herstellen_modus,
                                 "te_herstellen_stroom": b.te_herstellen_stroom,
                                 "ingestelde_stroom": b.ingestelde_stroom}),
    Sensor("laadstroom_doel", "Laadstroom doel", lambda b: b.beeld.stroomdoel.doel, UnitOfElectricCurrent.AMPERE,
           SensorDeviceClass.CURRENT, icoon="mdi:current-ac",
           attributen=lambda b: {"reden": b.beeld.stroomdoel.reden, "fasen": b.beeld.stroomdoel.fasen,
                                 "oorspronkelijk": b.beeld.stroomdoel.oorspronkelijk}),
    # EVCC in vaste eenheden en tekens (net + = afname, thuisaccu + = ontladen)
    Sensor("net_vermogen", "Net vermogen", lambda b: b.beeld.metingen.net, UnitOfPower.WATT, SensorDeviceClass.POWER, True),
    Sensor("thuisaccu_vermogen", "Thuisaccu vermogen", lambda b: b.beeld.metingen.accu, UnitOfPower.WATT,
           SensorDeviceClass.POWER, True),
    Sensor("laadvermogen", "Laadvermogen", lambda b: b.beeld.metingen.auto, UnitOfPower.WATT, SensorDeviceClass.POWER, True),
    Sensor("thuisaccu_soc", "Thuisaccu SoC", lambda b: b.beeld.metingen.soc, PERCENTAGE, SensorDeviceClass.BATTERY, True),
    Sensor("min_laadstroom", "Min. laadstroom", lambda b: b.beeld.metingen.min_stroom, UnitOfElectricCurrent.AMPERE,
           SensorDeviceClass.CURRENT, icoon="mdi:current-ac"),
    Sensor("laadfasen", "Laadfasen", lambda b: b.beeld.metingen.fasen, icoon="mdi:sine-wave", altijd=True),
]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, voeg_toe: AddEntitiesCallback) -> None:
    bevcc: Bevcc = entry.runtime_data
    voeg_toe(BevccSensor(bevcc, s) for s in SENSOREN)


class BevccSensor(BeeldEntiteit, SensorEntity):
    def __init__(self, bevcc: Bevcc, s: Sensor) -> None:
        super().__init__(bevcc, s.sleutel, s.naam, s.icoon)
        self.s = s
        self._attr_native_unit_of_measurement = s.eenheid
        self._attr_device_class = s.klasse
        self._attr_state_class = SensorStateClass.MEASUREMENT if s.meting else None
        self._attr_options = s.opties

    @property
    def available(self) -> bool:
        return self.s.altijd or self.s.waarde(self.bevcc) is not None

    @property
    def native_value(self) -> Any:
        return self.s.waarde(self.bevcc)

    @property
    def extra_state_attributes(self) -> dict | None:
        return self.s.attributen(self.bevcc) if self.s.attributen else None
