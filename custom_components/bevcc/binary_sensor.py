"""Binaire sensoren: sessies en plannen van Balans, voorwaarden, auto."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .controller import Bevcc
from .entity import BeeldEntiteit


@dataclass(frozen=True)
class Binair:
    sleutel: str
    naam: str
    waarde: Callable[[Bevcc], bool | None]
    icoon: str | None = None
    klasse: BinarySensorDeviceClass | None = None
    attributen: Callable[[Bevcc], dict] | None = None


def _balans(veld: str) -> Callable[[Bevcc], bool | None]:
    return lambda b: getattr(b.beeld.balans, veld) if b.beeld.balans else None


BINAIR: list[Binair] = [
    Binair("afrr_importsessie", "aFRR-importsessie", _balans("afrr_importsessie"), "mdi:transmission-tower-import"),
    Binair("afrr_exportsessie", "aFRR-exportsessie", _balans("afrr_exportsessie"), "mdi:transmission-tower-export"),
    Binair("dynamische_import", "Dynamische import", _balans("dynamische_import"), "mdi:calendar-import"),
    Binair("dynamische_export", "Dynamische export", _balans("dynamische_export"), "mdi:calendar-export"),
    Binair("prijspiek", "Prijspiek", lambda b: b.beeld.toestand.prijspiek, "mdi:flash-alert"),
    Binair("ems_import", "EMS-import", lambda b: b.beeld.toestand.ems_import, "mdi:home-import-outline"),
    Binair("ems_export", "EMS-export", lambda b: b.beeld.toestand.ems_export, "mdi:home-export-outline"),
    Binair("goedkope_import", "Goedkope import", lambda b: b.beeld.toestand.goedkope_import,
           "mdi:transmission-tower-import", attributen=lambda b: {"voorwaarden_nu": b.beeld.ruw.get("goedkope_import")}),
    Binair("goedkope_export", "Goedkope export", lambda b: b.beeld.toestand.goedkope_export,
           "mdi:transmission-tower-export", attributen=lambda b: {"voorwaarden_nu": b.beeld.ruw.get("goedkope_export")}),
    Binair("auto_aangesloten", "Auto aangesloten", lambda b: b.beeld.metingen.aangesloten, klasse=BinarySensorDeviceClass.PLUG),
    Binair("auto_laadt", "Auto laadt", lambda b: b.beeld.metingen.laadt, klasse=BinarySensorDeviceClass.BATTERY_CHARGING),
]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, voeg_toe: AddEntitiesCallback) -> None:
    bevcc: Bevcc = entry.runtime_data
    voeg_toe(BevccBinair(bevcc, s) for s in BINAIR)


class BevccBinair(BeeldEntiteit, BinarySensorEntity):
    def __init__(self, bevcc: Bevcc, s: Binair) -> None:
        super().__init__(bevcc, s.sleutel, s.naam, s.icoon)
        self.s = s
        self._attr_device_class = s.klasse

    @property
    def available(self) -> bool:
        return self.s.waarde(self.bevcc) is not None

    @property
    def is_on(self) -> bool | None:
        return self.s.waarde(self.bevcc)

    @property
    def extra_state_attributes(self) -> dict | None:
        return self.s.attributen(self.bevcc) if self.s.attributen else None
