"""Basis voor de entiteiten van BEVCC."""
from __future__ import annotations

from typing import Any

from homeassistant.core import callback
from homeassistant.helpers import restore_state
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.util import slugify

from .const import DOMAIN, LOGGER, NAAM, VERSIE
from .controller import Bevcc


class BevccEntiteit(Entity):
    """Een entiteit van het BEVCC-apparaat."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, bevcc: Bevcc, sleutel: str, naam: str, icoon: str | None = None) -> None:
        self.bevcc = bevcc
        self.sleutel = sleutel
        self._attr_unique_id = f"{bevcc.entry.entry_id}_{sleutel}"
        self._attr_name = naam
        self._attr_icon = icoon
        # Een vaste entiteit-ID (domein.bevcc_<naam>), ook als het apparaat in een ruimte
        # staat. Zonder eigen voorstel zet Home Assistant de naam van de ruimte ervoor, bij
        # het aanmaken en bij 'entiteit-ID's opnieuw genereren', en dan vindt het dashboard
        # de entiteiten niet. Het domein is de module van het platform (sensor, select, ...).
        domein = type(self).__module__.rsplit(".", 1)[-1]
        self.entity_id = f"{domein}.{slugify(f'{NAAM} {naam}')}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, bevcc.entry.entry_id)}, name=NAAM, manufacturer="BEVCC (fanproject)",
            model="Balans Energie EVCC Companion", sw_version=VERSIE, entry_type=DeviceEntryType.SERVICE,
            configuration_url="https://github.com/Freekers/BEVCC")


class BeeldEntiteit(BevccEntiteit):
    """Toont iets uit wat BEVCC nu ziet; bijgewerkt na elke beoordeling."""

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self.bevcc.luister(self._bijgewerkt))

    @callback
    def _bijgewerkt(self) -> None:
        self.async_write_ha_state()


def oude_waarde(hass, entity_id: str | None) -> str | None:
    """Laatste waarde van een helper uit de YAML-versie (1.x), als Home Assistant die
    nog bewaart (tot 7 dagen nadat de helper verdween). Voor het overnemen van de
    instellingen bij de overstap; None als er niets is."""
    if not entity_id:
        return None
    try:
        data = restore_state.async_get(hass)
        if hasattr(data, "async_get_stored_state"):
            opgeslagen = data.async_get_stored_state(entity_id)
        else:  # oudere Home Assistant
            opgeslagen = getattr(data, "last_states", {}).get(entity_id)
        if opgeslagen is None:
            return None
        waarde: Any = opgeslagen.state.state
    except Exception as err:  # noqa: BLE001 - overnemen is een gemak, geen vereiste
        LOGGER.debug("Oude waarde van %s niet te lezen: %s", entity_id, err)
        return None
    return None if waarde in ("unknown", "unavailable", None, "") else str(waarde)
