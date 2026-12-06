"""Constanten van BEVCC."""
from __future__ import annotations

from datetime import timedelta
import logging

DOMAIN = "bevcc"
NAAM = "BEVCC"
VERSIE = "2.2.1"
LOGGER = logging.getLogger(__package__)

# Inloggen bij Balans: gebruikersnaam en wachtwoord (zelfde sleutels als Home Assistant),
# of een vaste sessiecookie (geavanceerd, en de manier van versie 2.0)
CONF_GEBRUIKER = "username"
CONF_WACHTWOORD = "password"
CONF_COOKIE = "cookie"
CONF_PREFIX = "evcc_prefix"
CONF_LAADPUNT = "evcc_laadpunt"

BALANS_BASIS = "https://dashboard.balansenergie.nl"
BALANS_URL = f"{BALANS_BASIS}/customer/current-prices/api/"
INLOG_URL = f"{BALANS_BASIS}/accounts/login/"
TENERGY_URL = "https://services.tenergy.nl/public.aspx/actualimbalanceprices"
# EPEX-prijzen van de hele dag, als Tenergy die nog niet heeft (prijsgrenzen t.o.v. de EPEX-dag)
ENERGYCHARTS_URL = "https://api.energy-charts.info/price"

BRON_INTERVAL = timedelta(seconds=60)  # Balans weigert vaker (HTTP 429)
TIK = timedelta(seconds=10)  # zo vaak beoordeelt BEVCC de situatie
UITGELOGD_NA = 600  # s zonder JSON van Balans voordat BEVCC om een nieuwe cookie vraagt (cookie)
INLOG_PAUZE = 300  # s na een mislukte inlogpoging voordat BEVCC opnieuw inlogt
EPEX_DAG_PAUZE = timedelta(minutes=15)  # tussen twee keer ophalen bij energy-charts
