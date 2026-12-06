"""Keuzes (boost bij, prijsgrenzen, laadstroom) en doorgeefluiken naar EVCC."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .controller import ONBESCHIKBAAR, Bevcc
from .entity import BeeldEntiteit, BevccEntiteit, oude_waarde
from .logica import BOOST_BIJ, LAADSTROOM, OUDE_KEUZES, PRIJSGRENZEN, STROOM_REGELEN, STROOM_VOL, Instellingen

STANDAARD = Instellingen()


@dataclass(frozen=True)
class Keuze:
    sleutel: str
    naam: str
    opties: list[str]
    icoon: str
    oud: str | None = None
    omzetten: Callable[[str], str | None] | None = None


KEUZES: list[Keuze] = [
    Keuze("boost_bij", "Boost bij", BOOST_BIJ, "mdi:source-branch-check", "input_select.bevcc_boost_bij"),
    Keuze("prijsgrenzen", "Prijsgrenzen", PRIJSGRENZEN, "mdi:chart-bell-curve"),
    Keuze("laadstroom", "Laadstroom bij boost", LAADSTROOM, "mdi:current-ac", "input_boolean.bevcc_laadstroom_regelen",
          lambda oud: STROOM_REGELEN if oud == "on" else STROOM_VOL),
]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, voeg_toe: AddEntitiesCallback) -> None:
    bevcc: Bevcc = entry.runtime_data
    voeg_toe([*(BevccKeuze(bevcc, k) for k in KEUZES), EvccModus(bevcc), EvccMaxStroom(bevcc)])


class BevccKeuze(BevccEntiteit, SelectEntity, RestoreEntity):
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, bevcc: Bevcc, k: Keuze) -> None:
        super().__init__(bevcc, k.sleutel, k.naam, k.icoon)
        self.k = k
        self._attr_options = k.opties
        self._attr_current_option = getattr(STANDAARD, k.sleutel)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        waarde = None
        if (laatste := await self.async_get_last_state()) is not None:
            waarde = laatste.state
        elif (oud := oude_waarde(self.hass, self.k.oud)) is not None:
            waarde = self.k.omzetten(oud) if self.k.omzetten else oud
        waarde = OUDE_KEUZES.get(waarde, waarde)  # keuze met een oude naam
        if waarde in self.k.opties:
            self._attr_current_option = waarde
        self.bevcc.instelling(self.k.sleutel, self._attr_current_option)

    async def async_select_option(self, option: str) -> None:
        self._attr_current_option = option
        self.bevcc.instelling(self.k.sleutel, option)
        self.async_write_ha_state()


class EvccDoorgeefluik(BeeldEntiteit, SelectEntity):
    """Toont een select van EVCC en geeft een keuze door."""

    def _bron(self) -> str:
        raise NotImplementedError

    def _state(self):
        return self.hass.states.get(self._bron())

    @property
    def available(self) -> bool:
        state = self._state()
        return state is not None and state.state not in ONBESCHIKBAAR

    @property
    def options(self) -> list[str]:
        state = self._state()
        return list(state.attributes.get("options") or []) if state is not None else []

    @property
    def current_option(self) -> str | None:
        state = self._state()
        return state.state if state is not None and state.state in self.options else None

    async def async_select_option(self, option: str) -> None:
        await self.hass.services.async_call("select", "select_option",
                                            {"entity_id": self._bron(), "option": option}, blocking=True)


class EvccModus(EvccDoorgeefluik):
    def __init__(self, bevcc: Bevcc) -> None:
        super().__init__(bevcc, "evcc_modus", "EVCC-modus", "mdi:state-machine")

    def _bron(self) -> str:
        return self.bevcc.modus_entiteit

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.bevcc.logboek_entiteit = self.entity_id  # het logboek van BEVCC staat bij deze entiteit


class EvccMaxStroom(EvccDoorgeefluik):
    def __init__(self, bevcc: Bevcc) -> None:
        super().__init__(bevcc, "evcc_max_laadstroom", "EVCC max. laadstroom", "mdi:current-ac")

    def _bron(self) -> str:
        return self.bevcc.stroom_entiteit
