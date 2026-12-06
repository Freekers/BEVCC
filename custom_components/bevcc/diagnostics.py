"""Diagnose voor een probleemmelding (Apparaten en diensten -> BEVCC -> Diagnose downloaden).
Zonder gebruikersnaam, wachtwoord, cookie en ruwe Balans-gegevens."""
from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import CONF_COOKIE, CONF_GEBRUIKER, CONF_WACHTWOORD, VERSIE


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    b = entry.runtime_data
    beeld = b.beeld
    tenergy = beeld.tenergy
    return {
        "versie": VERSIE,
        "entry": async_redact_data(dict(entry.data), {CONF_COOKIE, CONF_GEBRUIKER, CONF_WACHTWOORD}),
        "inloggen": "gebruikersnaam en wachtwoord" if b.balans.klant.met_wachtwoord else "cookie",
        "instellingen": asdict(b.inst),
        "status": {"status": b.status, "status_sinds": b.status_sinds, "te_herstellen_modus": b.te_herstellen_modus,
                   "te_herstellen_stroom": b.te_herstellen_stroom, "ingestelde_stroom": b.ingestelde_stroom},
        "bronnen": {"balans_ok": b.balans.last_update_success, "tenergy_ok": b.tenergy.last_update_success,
                    "energy_charts": {"kwartieren": len(b.epex_dag.prijzen), "fout": b.epex_dag.fout}},
        "metingen": asdict(beeld.metingen),
        "balans": asdict(beeld.balans) if beeld.balans else None,
        "tenergy": {"afnemen": tenergy.afnemen, "invoeden": tenergy.invoeden, "tijdstip": tenergy.tijdstip,
                    "bron": tenergy.bron, "epex_kwartieren": len(tenergy.epex)} if tenergy else None,
        "prijzen": asdict(beeld.prijzen),
        "toestand": asdict(beeld.toestand),
        "voorwaarden_nu": beeld.ruw,
        "stroomdoel": asdict(beeld.stroomdoel),
    }
