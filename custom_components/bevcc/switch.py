"""Schakelaars: BEVCC aan/uit, boost bij import/export, accu-ondergrens bij export."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .controller import Bevcc
from .entity import BevccEntiteit, oude_waarde
from .logica import Instellingen

STANDAARD = Instellingen()


def _boost_import_uit_1_x(hass) -> bool | None:
    # 1.4: eigen schakelaar; 1.3: aan zolang 'Boost onder' niet op -0,50 stond
    if (oud := oude_waarde(hass, "input_boolean.bevcc_boost_import")) is not None:
        return oud == "on"
    if (oud := oude_waarde(hass, "input_number.bevcc_boost_onder")) is not None:
        try:
            return float(oud) > -0.5
        except ValueError:
            return None
    return None


def _boolean(entity_id: str) -> Callable:
    def lees(hass) -> bool | None:
        oud = oude_waarde(hass, entity_id)
        return None if oud is None else oud == "on"
    return lees


@dataclass(frozen=True)
class Schakelaar:
    sleutel: str
    naam: str
    icoon: str
    oud: Callable | None = None
    instelling: bool = True  # False: hoofdschakelaar, niet onder 'configuratie'


SCHAKELAARS: list[Schakelaar] = [
    Schakelaar("actief", "Actief", "mdi:power", instelling=False),
    Schakelaar("boost_import", "Boost bij goedkope import", "mdi:transmission-tower-import", _boost_import_uit_1_x),
    Schakelaar("boost_export", "Boost bij goedkope export", "mdi:transmission-tower-export",
               _boolean("input_boolean.bevcc_boost_export")),
    Schakelaar("negeer_ondergrens", "Export negeert accu-ondergrens", "mdi:battery-alert-variant-outline",
               _boolean("input_boolean.bevcc_boost_export_negeer_ondergrens")),
]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, voeg_toe: AddEntitiesCallback) -> None:
    bevcc: Bevcc = entry.runtime_data
    voeg_toe(BevccSchakelaar(bevcc, s) for s in SCHAKELAARS)


class BevccSchakelaar(BevccEntiteit, SwitchEntity, RestoreEntity):
    def __init__(self, bevcc: Bevcc, s: Schakelaar) -> None:
        super().__init__(bevcc, s.sleutel, s.naam, s.icoon)
        self.s = s
        self._attr_is_on = getattr(STANDAARD, s.sleutel)
        if s.instelling:
            self._attr_entity_category = EntityCategory.CONFIG

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        waarde = None
        if (laatste := await self.async_get_last_state()) is not None and laatste.state in ("on", "off"):
            waarde = laatste.state == "on"
        elif self.s.oud is not None:
            waarde = self.s.oud(self.hass)
        if waarde is not None:
            self._attr_is_on = waarde
        self.bevcc.instelling(self.s.sleutel, self._attr_is_on)

    async def _zet(self, aan: bool) -> None:
        self._attr_is_on = aan
        self.bevcc.instelling(self.s.sleutel, aan)
        self.async_write_ha_state()

    async def async_turn_on(self, **kwargs) -> None:
        await self._zet(True)

    async def async_turn_off(self, **kwargs) -> None:
        await self._zet(False)
