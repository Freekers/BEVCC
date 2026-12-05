"""Constanten van BEVCC."""
from __future__ import annotations

from datetime import timedelta
import logging

DOMAIN = "bevcc"
NAAM = "BEVCC"
VERSIE = "2.0.0"
LOGGER = logging.getLogger(__package__)

CONF_COOKIE = "cookie"
CONF_PREFIX = "evcc_prefix"
CONF_LAADPUNT = "evcc_laadpunt"

BALANS_URL = "https://dashboard.balansenergie.nl/customer/current-prices/api/"
TENERGY_URL = "https://services.tenergy.nl/public.aspx/actualimbalanceprices"

BRON_INTERVAL = timedelta(seconds=60)  # Balans weigert vaker (HTTP 429)
TIK = timedelta(seconds=10)  # zo vaak beoordeelt BEVCC de situatie
UITGELOGD_NA = 600  # s zonder JSON van Balans voordat BEVCC om een nieuwe cookie vraagt
