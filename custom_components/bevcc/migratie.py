"""Overstappen van het YAML-package (versie 1.x).

Het package maakte veel entiteiten met een unique_id. Die blijven na het verwijderen van
het package in het entiteitenregister staan ("wordt niet meer geleverd") en houden hun
entiteit-ID bezet: de integratie zou dan bijvoorbeeld sensor.bevcc_afnameprijs_2 krijgen,
en het dashboard en je eigen automatiseringen vinden hun entiteiten niet meer. Daarom
ruimt het instellen die achtergebleven entiteiten op, zodat de integratie dezelfde
entiteit-ID's krijgt. Draait het package nog, dan weigert het instellen: twee keer BEVCC
zou om hetzelfde laadpunt vechten.
"""
from __future__ import annotations

from homeassistant.const import ATTR_RESTORED
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er

from .const import LOGGER

# Platforms waarmee het package entiteiten met een unique_id maakte
OUDE_PLATFORMS = frozenset({"template", "rest", "command_line", "automation", "input_number", "input_boolean",
                            "input_select", "input_text"})
# Entiteiten die alleen het package had
KENMERKEN = ("automation.bevcc_prijssturing", "input_select.bevcc_status")


def _geleverd(state: State | None) -> bool:
    """Bestaat de entiteit echt (en is het niet alleen een herinnering uit het register)?"""
    return state is not None and not state.attributes.get(ATTR_RESTORED, False)


def oud_package_actief(hass: HomeAssistant) -> bool:
    return any(_geleverd(hass.states.get(e)) for e in KENMERKEN)


def ruim_oude_entiteiten_op(hass: HomeAssistant) -> list[str]:
    """Verwijder de achtergebleven entiteiten van het package uit het register."""
    register = er.async_get(hass)
    weg: list[str] = []
    for item in list(register.entities.values()):
        if (item.platform in OUDE_PLATFORMS and item.config_entry_id is None
                and item.entity_id.split(".", 1)[1].startswith("bevcc_")
                and not _geleverd(hass.states.get(item.entity_id))):
            register.async_remove(item.entity_id)
            weg.append(item.entity_id)
    if weg:
        LOGGER.info("BEVCC: %d achtergebleven entiteiten van het YAML-package opgeruimd: %s",
                    len(weg), ", ".join(sorted(weg)))
    return weg
