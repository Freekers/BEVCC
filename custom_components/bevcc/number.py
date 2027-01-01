"""Instellingen met een getal: prijsgrenzen (vast of t.o.v. de EPEX-dag), vermogen, accu, tarieven."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.number import NumberMode, RestoreNumber
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfElectricCurrent, UnitOfPower
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, LOGGER
from .controller import Bevcc
from .entity import BevccEntiteit, oude_waarde
from .logica import Instellingen

EUR_KWH = "EUR/kWh"
STANDAARD = Instellingen()


def _boost_onder_uit_1_3(oud: float) -> float | None:
    # In 1.3 betekende -0,50 (het minimum) 'boost uit'; dat is nu een schakelaar
    return None if oud <= -0.5 else oud


@dataclass(frozen=True)
class Getal:
    sleutel: str
    naam: str
    minimum: float
    maximum: float
    stap: float
    eenheid: str | None
    icoon: str
    oud: str | None = None  # helper uit de YAML-versie
    omzetten: Callable[[float], float | None] | None = None
    verlopen: tuple[float, ...] = ()  # standaardwaarden van eerdere jaren: worden de huidige


GETALLEN: list[Getal] = [
    Getal("pauze_boven", "Pauze boven", 0.10, 1.50, 0.01, EUR_KWH, "mdi:cash-lock", "input_number.bevcc_pauze_boven"),
    Getal("boost_onder", "Boost onder", -2.00, 0.50, 0.01, EUR_KWH, "mdi:cash-fast", "input_number.bevcc_boost_onder",
          _boost_onder_uit_1_3),
    Getal("export_onder", "Boost bij export onder", -2.00, 1.50, 0.01, EUR_KWH, "mdi:cash-refund",
          "input_number.bevcc_boost_export_onder"),
    # EPEX-dag: 0 % = het goedkoopste kwartier van vandaag, 100 % = het duurste
    Getal("pauze_dag", "Pauze boven (EPEX-dag)", -50, 150, 1, PERCENTAGE, "mdi:chart-bell-curve"),
    Getal("boost_dag", "Boost onder (EPEX-dag)", -50, 150, 1, PERCENTAGE, "mdi:chart-bell-curve"),
    Getal("export_dag", "Boost bij export onder (EPEX-dag)", -50, 150, 1, PERCENTAGE, "mdi:chart-bell-curve"),
    Getal("min_vermogen", "Boost min. EMS-vermogen", 0.5, 16, 0.5, UnitOfPower.KILO_WATT, "mdi:transmission-tower-import",
          "input_number.bevcc_boost_min_import"),
    Getal("accu_ondergrens", "Accu-ondergrens", 0, 100, 1, PERCENTAGE, "mdi:home-battery-outline",
          "input_number.bevcc_accu_ondergrens"),
    Getal("energiebelasting", "Energiebelasting", 0, 0.5, 0.00001, EUR_KWH, "mdi:bank",
          "input_number.bevcc_energiebelasting", verlopen=(0.11085,)),  # 2026
    Getal("leverkosten", "Leverkosten", 0, 0.1, 0.001, EUR_KWH, "mdi:cash-plus", "input_number.bevcc_leverkosten"),
    Getal("vaste_stroom", "Vaste laadstroom", 1, 64, 1, UnitOfElectricCurrent.AMPERE, "mdi:current-ac"),
]


# Percentages t.o.v. het huidige EPEX-kwartier (2.0-2.1), vervangen door de EPEX-dag
VERVALLEN = ("pauze_procent", "boost_procent", "export_procent")


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, voeg_toe: AddEntitiesCallback) -> None:
    bevcc: Bevcc = entry.runtime_data
    register = er.async_get(hass)
    for sleutel in VERVALLEN:
        if entity_id := register.async_get_entity_id("number", DOMAIN, f"{entry.entry_id}_{sleutel}"):
            register.async_remove(entity_id)
    voeg_toe(BevccGetal(bevcc, g) for g in GETALLEN)


class BevccGetal(BevccEntiteit, RestoreNumber):
    _attr_mode = NumberMode.BOX
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, bevcc: Bevcc, g: Getal) -> None:
        super().__init__(bevcc, g.sleutel, g.naam, g.icoon)
        self.g = g
        self._attr_native_min_value = g.minimum
        self._attr_native_max_value = g.maximum
        self._attr_native_step = g.stap
        self._attr_native_unit_of_measurement = g.eenheid
        self._attr_native_value = getattr(STANDAARD, g.sleutel)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        waarde = None
        if (laatste := await self.async_get_last_number_data()) is not None:
            waarde = laatste.native_value
        if waarde is None and (oud := oude_waarde(self.hass, self.g.oud)) is not None:
            try:
                waarde = float(oud)
                if self.g.omzetten:
                    waarde = self.g.omzetten(waarde)
            except ValueError:
                waarde = None
            if waarde is not None and not self.g.minimum <= waarde <= self.g.maximum:
                waarde = None
        if waarde is not None and any(abs(waarde - v) < 0.000005 for v in self.g.verlopen):
            LOGGER.info("%s bijgewerkt van %s naar %s", self.g.naam, waarde, self._attr_native_value)
            waarde = None
        if waarde is not None:
            self._attr_native_value = waarde
        self.bevcc.instelling(self.g.sleutel, self._attr_native_value)

    async def async_set_native_value(self, value: float) -> None:
        self._attr_native_value = value
        self.bevcc.instelling(self.g.sleutel, value)
        self.async_write_ha_state()
