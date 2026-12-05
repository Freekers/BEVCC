"""Testopzet.

- bronnen.py en logica.py zijn gewoon Python: die tests draaien overal.
- tests/integratie/ test de integratie in Home Assistant zelf, met
  pytest-homeassistant-custom-component. Zonder Home Assistant worden die
  overgeslagen.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAKKET = ROOT / "custom_components" / "bevcc"
FIXTURES = Path(__file__).resolve().parent / "fixtures"

# Losse modules zonder het Home Assistant-pakket eromheen
sys.path.insert(0, str(PAKKET))
sys.path.insert(0, str(ROOT))

collect_ignore = []
if importlib.util.find_spec("pytest_homeassistant_custom_component") is None:
    collect_ignore.append("integratie")
