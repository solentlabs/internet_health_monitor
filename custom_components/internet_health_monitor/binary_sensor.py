"""Binary sensor platform: Gateway reachable, Internet reachable, DNS resolving."""

from __future__ import annotations

from dataclasses import dataclass
from typing import override

from homeassistant.components.binary_sensor import (  # public in HA, not in its __all__
    BinarySensorDeviceClass,  # pyright: ignore[reportPrivateImportUsage]
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import (
    InternetHealthConfigEntry,
    InternetHealthCoordinator,
    ReachabilityTarget,
)
from .entity import InternetHealthEntity

# Entities only read coordinator data; no per-entity update calls.
PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class ReachabilityEntityDescription(BinarySensorEntityDescription):
    """A reachability state read from the poll result."""

    target: ReachabilityTarget


BINARY_SENSORS: tuple[ReachabilityEntityDescription, ...] = (
    ReachabilityEntityDescription(
        key="gateway_reachable",
        translation_key="gateway_reachable",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        target="gateway",
    ),
    ReachabilityEntityDescription(
        key="internet_reachable",
        translation_key="internet_reachable",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        target="internet",
    ),
    ReachabilityEntityDescription(
        key="dns_resolving",
        translation_key="dns_resolving",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        target="dns",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: InternetHealthConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Add a sensor per target the coordinator watches; no Internet reachable while the reference is Off."""
    coordinator = entry.runtime_data.coordinator
    async_add_entities(
        ReachabilitySensor(coordinator, d) for d in BINARY_SENSORS if d.target in coordinator.reachability
    )


class ReachabilitySensor(InternetHealthEntity[InternetHealthCoordinator], BinarySensorEntity):
    """On when the target answers; off only once quick checks confirm a failure (ADR-012)."""

    entity_description: ReachabilityEntityDescription

    def __init__(self, coordinator: InternetHealthCoordinator, description: ReachabilityEntityDescription) -> None:
        """Attach the description."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    @override
    def is_on(self) -> bool | None:
        """Whether the target answers, confirmed by quick checks before turning off (ADR-012)."""
        return self.coordinator.reachability[self.entity_description.target].reachable
