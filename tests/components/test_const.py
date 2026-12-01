"""Tests that constants agree with the manifest."""

from __future__ import annotations

import json
from pathlib import Path

from custom_components.internet_health_monitor.const import DOMAIN, VERSION

MANIFEST = Path(__file__).resolve().parents[2] / "custom_components" / DOMAIN / "manifest.json"


def test_version_matches_manifest() -> None:
    """The version shown on the device equals the manifest version (single source drift check)."""
    assert json.loads(MANIFEST.read_text(encoding="utf-8"))["version"] == VERSION


ROOT = MANIFEST.parents[2]


def test_minimum_ha_agrees() -> None:
    """hacs.json, requirements-dev.txt and ha-minimum.txt state the same HA floor (ADR-008)."""
    import re

    hacs = json.loads((ROOT / "hacs.json").read_text(encoding="utf-8"))["homeassistant"]
    floors = {
        name: re.search(r"^homeassistant>=([\d.]+)", (ROOT / name).read_text(encoding="utf-8"), re.M)
        for name in ("requirements-dev.txt", "ha-minimum.txt")
    }
    assert {name: m.group(1) if m else None for name, m in floors.items()} == {
        "requirements-dev.txt": hacs,
        "ha-minimum.txt": hacs,
    }


def test_every_sensor_has_an_icon() -> None:
    """Each sensor in strings.json has an icon in icons.json, so none falls back to a default."""
    strings = json.loads((MANIFEST.parent / "strings.json").read_text(encoding="utf-8"))
    icons = json.loads((MANIFEST.parent / "icons.json").read_text(encoding="utf-8"))
    assert sorted(set(strings["entity"]["sensor"]) - set(icons["entity"]["sensor"])) == []
