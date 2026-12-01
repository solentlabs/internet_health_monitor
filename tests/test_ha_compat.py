"""Core's runtime dependencies install under Home Assistant's package constraints.

HA installs Core from the manifest's pin, inside its own environment, where
homeassistant/package_constraints.txt pins shared packages. A Core floor
above HA's pin installs fine on its own and fails inside HA, as two floors
did in Cable Modem Monitor. CI runs this on the oldest and newest HA
(ADR-008), so a floor must hold for both.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import homeassistant
import pytest
from packaging.requirements import Requirement
from packaging.version import Version

CORE = Path(__file__).resolve().parents[1] / "packages" / "internet_health_monitor_core" / "pyproject.toml"
HA_CONSTRAINTS = Path(homeassistant.__file__).parent / "package_constraints.txt"

# HA's exact pins, Core's dependencies, and the conflicts reported.
# fmt: off
PIN = {"aiohttp": "3.13.2"}
CONFLICT_CASES = [
    pytest.param(PIN, ["aiohttp>=3.9"],       [],                                     id="floor-below"),
    pytest.param(PIN, ["aiohttp>=3.14"],      ["aiohttp>=3.14: HA pins 3.13.2"],      id="floor-above"),
    pytest.param(PIN, ["aiohttp>=3.9,<3.13"], ["aiohttp<3.13,>=3.9: HA pins 3.13.2"], id="cap-below"),
    pytest.param({},  ["rich>=13"],           [],                                     id="not-pinned"),
]
# fmt: on


def _ha_pins(text: str) -> dict[str, str]:
    """Package name to version for each exact pin in package_constraints.txt."""
    pins = {}
    for line in text.splitlines():
        match = re.match(r"^([A-Za-z0-9_.-]+)==([^\s;]+)", line.strip())
        if match:
            pins[re.sub(r"[-_.]+", "-", match.group(1)).lower()] = match.group(2)
    return pins


def _conflicts(pins: dict[str, str], dependencies: list[str]) -> list[str]:
    """Each dependency whose specifier HA's pin does not satisfy."""
    found = []
    for text in dependencies:
        requirement = Requirement(text)
        pinned = pins.get(re.sub(r"[-_.]+", "-", requirement.name).lower())
        if pinned and Version(pinned) not in requirement.specifier:
            found.append(f"{requirement.name}{requirement.specifier}: HA pins {pinned}")
    return found


def test_core_dependencies_satisfy_ha_pins() -> None:
    """Every Core runtime dependency HA pins admits HA's version."""
    dependencies = tomllib.loads(CORE.read_text(encoding="utf-8"))["project"]["dependencies"]
    assert _conflicts(_ha_pins(HA_CONSTRAINTS.read_text(encoding="utf-8")), dependencies) == []


def test_ha_pins_core_dependencies() -> None:
    """HA pins aiohttp, so the check above compares something: a moved constraints file fails here."""
    assert "aiohttp" in _ha_pins(HA_CONSTRAINTS.read_text(encoding="utf-8"))


@pytest.mark.parametrize(("pins", "dependencies", "expected"), CONFLICT_CASES)
def test_conflicts_are_reported(pins: dict[str, str], dependencies: list[str], expected: list[str]) -> None:
    """A floor or cap that excludes HA's pin is reported; one that admits it, or a package HA leaves free, is not."""
    assert _conflicts(pins, dependencies) == expected
