"""Samenhang van de repository: versies, manifest, HACS, vertalingen."""
from __future__ import annotations

import ast
import json
import re

import pytest

from conftest import PAKKET, ROOT

MANIFEST = json.loads((PAKKET / "manifest.json").read_text(encoding="utf-8"))
CHANGELOG = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")


def _const(naam: str) -> str:
    boom = ast.parse((PAKKET / "const.py").read_text(encoding="utf-8"))
    for knoop in boom.body:
        if isinstance(knoop, ast.Assign) and getattr(knoop.targets[0], "id", None) == naam:
            return ast.literal_eval(knoop.value)
    raise KeyError(naam)


def test_versie_overal_gelijk():
    # De release-tag (vX.Y.Z), manifest.json, const.VERSIE en de CHANGELOG moeten gelijk zijn:
    # HACS vergelijkt de tag met de geïnstalleerde versie.
    eerste = re.search(r"^## \[?v?(\d+\.\d+\.\d+)", CHANGELOG, re.M).group(1)
    assert MANIFEST["version"] == _const("VERSIE") == eerste


def test_manifest_compleet():
    for sleutel in ("domain", "name", "codeowners", "config_flow", "documentation", "iot_class",
                    "issue_tracker", "requirements", "version", "integration_type"):
        assert sleutel in MANIFEST, sleutel
    assert MANIFEST["domain"] == _const("DOMAIN") == "bevcc"
    assert MANIFEST["config_flow"] is True
    # hassfest: domain en name eerst, de rest alfabetisch
    sleutels = list(MANIFEST)
    assert sleutels[:2] == ["domain", "name"] and sleutels[2:] == sorted(sleutels[2:])


def test_hacs():
    hacs = json.loads((ROOT / "hacs.json").read_text(encoding="utf-8"))
    assert hacs["name"] and re.fullmatch(r"\d{4}\.\d+\.\d+", hacs["homeassistant"])


def _sleutels(d: dict, pad: str = "") -> set[str]:
    uit = set()
    for k, v in d.items():
        uit |= _sleutels(v, f"{pad}{k}.") if isinstance(v, dict) else {f"{pad}{k}"}
    return uit


def test_vertalingen_compleet():
    nl = json.loads((PAKKET / "translations" / "nl.json").read_text(encoding="utf-8"))
    en = json.loads((PAKKET / "translations" / "en.json").read_text(encoding="utf-8"))
    assert _sleutels(nl) == _sleutels(en)
    flow = (PAKKET / "config_flow.py").read_text(encoding="utf-8")
    fouten = set(re.findall(r'fouten\[[^\]]+\] = "(\w+)"', flow))
    assert fouten == set(nl["config"]["error"])
    keuzes = re.findall(r'"(\w+)"', re.search(r"INLOGWIJZE = \[(.*?)\]", flow).group(1))
    assert keuzes == ["inloggen", "cookie"]
    for stap, inhoud in nl["config"]["step"].items():
        if "menu_options" in inhoud:
            assert list(inhoud["menu_options"]) == keuzes, stap
    for keuze in keuzes:
        assert keuze in nl["config"]["step"] and f"async def async_step_{keuze}(" in flow
    for stap in re.findall(r'step_id="(\w+)"', flow):
        assert stap in nl["config"]["step"]
    for reden in re.findall(r'reason="(\w+)"', flow):
        assert reden in nl["config"]["abort"]


def test_geen_vaste_evcc_entiteiten():
    # Alles loopt via de ingestelde prefix en het laadpunt
    for bestand in PAKKET.glob("*.py"):
        tekst = bestand.read_text(encoding="utf-8")
        assert not re.search(r"\b(sensor|binary_sensor|select)\.evcc_", tekst), bestand.name
        assert "alfen" not in tekst, bestand.name


def test_dashboardkaart_werkt_als_kaart_en_als_sectie():
    # Een sectie kent alleen type 'grid' ('vertical-stack' geeft daar "Unknown type encountered").
    # Als kaart is een raster met één kolom hetzelfde als een verticale stapel.
    yaml = pytest.importorskip("yaml")
    kaart = yaml.safe_load((ROOT / "dashboard" / "bevcc_dashboard.yaml").read_text(encoding="utf-8"))
    assert (kaart["type"], kaart["columns"], kaart["square"]) == ("grid", 1, False)
    # In een sectie is een tegel standaard half zo breed; direct in de kaart horen ze op volle breedte
    tegels = [k for k in kaart["cards"] if k["type"] == "tile"]
    assert tegels and all(k["grid_options"]["columns"] == "full" for k in tegels)


def test_geen_yaml_package_meer():
    assert not (ROOT / "packages").exists() or not any((ROOT / "packages").iterdir())
    assert not (ROOT / "secrets.example.yaml").exists()


def test_github_repo_overal_gelijk():
    teksten = [(ROOT / "README.md").read_text(encoding="utf-8"), json.dumps(MANIFEST),
               (PAKKET / "entity.py").read_text(encoding="utf-8")]
    repos = {r for t in teksten for r in re.findall(r"github\.com/([A-Za-z0-9_.-]+/BEVCC)", t)}
    assert repos == {"Freekers/BEVCC"}


def _teksten(d: dict, pad: str = ""):
    for k, v in d.items():
        if isinstance(v, dict):
            yield from _teksten(v, f"{pad}{k}.")
        else:
            yield f"{pad}{k}", v


def test_vertalingen_volgens_hassfest():
    # Dezelfde regels als hassfest: geen HTML (ook geen <prefix>), geen spaties aan begin
    # of eind, geen placeholders tussen enkele aanhalingstekens, geen samengestelde verwijzingen
    for taal in ("nl", "en"):
        vertaling = json.loads((PAKKET / "translations" / f"{taal}.json").read_text(encoding="utf-8"))
        for sleutel, tekst in _teksten(vertaling):
            plek = f"{taal}.json: {sleutel}"
            assert isinstance(tekst, str), plek
            assert not re.search(r"<[a-z].*?>", tekst, re.IGNORECASE), plek
            assert tekst == tekst.strip(), plek
            assert not re.search(r"'\{\w+\}'", tekst), plek
            assert not re.search(r"\[%key:[^%]+%\].*\[%key:[^%]+%\]", tekst), plek


def _png(pad) -> tuple[int, int, int]:
    """Breedte, hoogte en kleurtype uit de kop van een PNG (zonder Pillow)."""
    kop = pad.read_bytes()[:26]
    assert kop[:8] == b"\x89PNG\r\n\x1a\n" and kop[12:16] == b"IHDR", pad
    return int.from_bytes(kop[16:20], "big"), int.from_bytes(kop[20:24], "big"), kop[25]


def test_icoon_volgens_brands():
    # Home Assistant (2026.3+) en HACS lezen het icoon uit brand/: vierkant, 256 en 512 pixels,
    # PNG met transparantie (kleurtype 6 = RGBA)
    for naam, maat in (("icon.png", 256), ("icon@2x.png", 512)):
        assert _png(PAKKET / "brand" / naam) == (maat, maat, 6), naam
