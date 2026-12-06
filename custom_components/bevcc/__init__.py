"""BEVCC - Balans Energie EVCC Companion.

Fanproject: niet officieel en niet gelieerd aan Balans Energie. "Balans Energie" is
een handelsmerk van Balans Energie. Gebruik op eigen risico.

EVCC blijft de baas over je laadpunt. BEVCC zet alleen de EVCC-modus om
prijsredenen (Uit bij een prijspiek, Snel bij goedkope EMS-import of
-teruglevering), eventueel de maximale laadstroom tijdens een boost, en zet daarna
terug wat er stond.
"""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import CONF_LAADPUNT, CONF_PREFIX, DOMAIN, LOGGER
from .controller import Bevcc
from .coordinator import BalansCoordinator, TenergyCoordinator
from .logica import slimme_modus

PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR, Platform.NUMBER, Platform.SELECT, Platform.SWITCH]

type BevccConfigEntry = ConfigEntry[Bevcc]


async def async_setup_entry(hass: HomeAssistant, entry: BevccConfigEntry) -> bool:
    balans = BalansCoordinator(hass, entry)
    tenergy = TenergyCoordinator(hass, entry)
    bevcc = Bevcc(hass, entry, balans, tenergy)
    await bevcc.async_laad()
    entry.runtime_data = bevcc
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await bevcc.async_start()
    return True


async def async_unload_entry(hass: HomeAssistant, entry: BevccConfigEntry) -> bool:
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if ok:
        await entry.runtime_data.async_stop()
        entry.runtime_data.balans.klant.sluit()
    return ok


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """BEVCC verwijderd: zet een gepauzeerd of geboost laadpunt terug, en ruim op."""
    store: Store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")
    data = await store.async_load() or {}
    modus = f"select.{entry.data[CONF_PREFIX]}_{entry.data[CONF_LAADPUNT]}_mode"
    stroom = f"select.{entry.data[CONF_PREFIX]}_{entry.data[CONF_LAADPUNT]}_max_current"
    try:
        if data.get("status") in ("pauze", "boost") and (state := hass.states.get(modus)) is not None:
            opties = state.attributes.get("options") or []
            terug = data.get("te_herstellen_modus")
            if not terug or (opties and terug not in opties):
                terug = slimme_modus(opties)
            await hass.services.async_call("select", "select_option", {"entity_id": modus, "option": terug},
                                           blocking=True)
        if data.get("te_herstellen_stroom") is not None and hass.states.get(stroom) is not None:
            await hass.services.async_call("select", "select_option",
                                           {"entity_id": stroom, "option": str(data["te_herstellen_stroom"])},
                                           blocking=True)
    except Exception as err:  # noqa: BLE001 - verwijderen moet altijd lukken
        LOGGER.warning("BEVCC kon EVCC bij het verwijderen niet terugzetten: %s", err)
    await store.async_remove()
