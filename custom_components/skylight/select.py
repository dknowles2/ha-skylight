"""Select platform for the Skylight integration."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from pyskylight.models import Device, NightlightColor

from .const import DOMAIN
from .coordinator import SkylightConfigEntry, SkylightDataUpdateCoordinator
from .entity import SkylightDeviceEntity, is_buddy

ALL_PHOTOS_OPTION = "All photos"


@dataclass(frozen=True, kw_only=True)
class SkylightSelectEntityDescription(SelectEntityDescription):
    """Describes a fixed-choice setting on a physical display."""

    value_fn: Callable[[Device], str | None]
    #: Only built for a Skylight Buddy; see `is_buddy`.
    buddy_only: bool = False


SELECT_TYPES: tuple[SkylightSelectEntityDescription, ...] = (
    SkylightSelectEntityDescription(
        key="nightlight_color",
        translation_key="nightlight_color",
        # The API rejects anything outside this set, including white and purple.
        options=list(NightlightColor.ALL),
        entity_category=EntityCategory.CONFIG,
        # Buddy-only, and the strongest case of it: Skylight's own app never
        # reads or writes this field on any device. The server still stores it.
        buddy_only=True,
        value_fn=lambda device: device.nightlight_color,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SkylightConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Skylight selects from a config entry."""
    coordinator = entry.runtime_data
    async_add_entities(
        [
            *(
                SkylightDeviceSelect(coordinator, frame_id, device.id, description)
                for frame_id, frame_data in coordinator.data.items()
                for device in frame_data.devices
                for description in SELECT_TYPES
                if is_buddy(device) or not description.buddy_only
            ),
            *(
                SkylightAlbumSelect(coordinator, frame_id, device.id)
                for frame_id, frame_data in coordinator.data.items()
                for device in frame_data.devices
            ),
        ]
    )


class SkylightDeviceSelect(SkylightDeviceEntity, SelectEntity):
    """A fixed-choice setting on a physical display."""

    entity_description: SkylightSelectEntityDescription

    def __init__(
        self,
        coordinator: SkylightDataUpdateCoordinator,
        frame_id: str,
        device_id: str,
        description: SkylightSelectEntityDescription,
    ) -> None:
        """Initialize the select."""
        super().__init__(coordinator, frame_id, device_id)
        self.entity_description = description
        self._attr_unique_id = f"device_{device_id}_{description.key}"

    @property
    def current_option(self) -> str | None:
        """Return the current choice, or None if it is one we do not know."""
        value = self.entity_description.value_fn(self.device)
        return value if value in self.options else None

    async def async_select_option(self, option: str) -> None:
        """Choose an option."""
        await self.async_set_device(**{self.entity_description.key: option})


class SkylightAlbumSelect(SkylightDeviceEntity, SelectEntity):
    """Selects which photo album a physical Skylight display shows."""

    _attr_translation_key = "current_album"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(
        self,
        coordinator: SkylightDataUpdateCoordinator,
        frame_id: str,
        device_id: str,
    ) -> None:
        """Initialize the album selector."""
        super().__init__(coordinator, frame_id, device_id)
        self._attr_unique_id = f"device_{device_id}_current_album"

    def _album_map(self) -> dict[str, int]:
        """Map display option label -> numeric album id (-1 for All photos)."""
        frame_data = self.frame_data_or_none
        if frame_data is None:
            return {ALL_PHOTOS_OPTION: -1}
        valid: list[tuple[int, str, str]] = []
        for album in frame_data.albums:
            try:
                album_int = int(album["id"])
            except ValueError:
                continue
            valid.append((album_int, album["id"], album["title"]))

        title_counts = Counter(title for _, _, title in valid)
        mapping: dict[str, int] = {ALL_PHOTOS_OPTION: -1}
        for album_int, album_id, title in valid:
            label = (
                f"{title} ({album_id})"
                if title == ALL_PHOTOS_OPTION or title_counts[title] > 1
                else title
            )
            while label in mapping:
                label = f"{label} ({album_id})"
            mapping[label] = album_int
        return mapping

    @property
    def options(self) -> list[str]:
        """Return available album choices."""
        return list(self._album_map())

    @property
    def current_option(self) -> str | None:
        """Return the currently selected album, or None if unknown."""
        current_id = self.device.current_album_id
        if current_id is None or current_id == -1:
            return ALL_PHOTOS_OPTION
        for label, album_id in self._album_map().items():
            if album_id == current_id:
                return label
        return None

    async def async_select_option(self, option: str) -> None:
        """Select an album on this display."""
        mapping = self._album_map()
        if option not in mapping:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="unknown_album",
                translation_placeholders={"album": option},
            )
        await self.async_set_device(current_album_id=mapping[option])
