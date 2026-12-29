"""Binary sensor platform for the Skylight integration.

Read-only boolean state reported by each physical display.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.binary_sensor import (
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from pyskylight.models import Device

from .coordinator import SkylightConfigEntry, SkylightDataUpdateCoordinator
from .entity import SkylightDeviceEntity


@dataclass(frozen=True, kw_only=True)
class SkylightDeviceBinarySensorEntityDescription(BinarySensorEntityDescription):
    """Describes a boolean state read from a physical display."""

    value_fn: Callable[[Device], bool | None]


BINARY_SENSOR_TYPES: tuple[SkylightDeviceBinarySensorEntityDescription, ...] = (
    SkylightDeviceBinarySensorEntityDescription(
        key="currently_sleeping",
        translation_key="currently_sleeping",
        value_fn=lambda device: device.currently_sleeping,
    ),
    SkylightDeviceBinarySensorEntityDescription(
        key="sleep_mode_on",
        translation_key="sleep_mode_on",
        value_fn=lambda device: device.sleep_mode_on,
    ),
    SkylightDeviceBinarySensorEntityDescription(
        key="activated",
        translation_key="activated",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda device: device.activated,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SkylightConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Skylight binary sensors from a config entry."""
    coordinator = entry.runtime_data
    async_add_entities(
        SkylightDeviceBinarySensor(coordinator, frame_id, device.id, description)
        for frame_id, frame_data in coordinator.data.items()
        for device in frame_data.devices
        for description in BINARY_SENSOR_TYPES
    )


class SkylightDeviceBinarySensor(SkylightDeviceEntity, BinarySensorEntity):
    """A read-only boolean state on a physical display."""

    entity_description: SkylightDeviceBinarySensorEntityDescription

    def __init__(
        self,
        coordinator: SkylightDataUpdateCoordinator,
        frame_id: str,
        device_id: str,
        description: SkylightDeviceBinarySensorEntityDescription,
    ) -> None:
        """Initialize the binary sensor."""
        super().__init__(coordinator, frame_id, device_id)
        self.entity_description = description
        self._attr_unique_id = f"device_{device_id}_{description.key}"

    @property
    def is_on(self) -> bool | None:
        """Return whether the condition is active."""
        return self.entity_description.value_fn(self.device)
