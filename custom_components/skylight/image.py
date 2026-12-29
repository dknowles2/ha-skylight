"""Image platform for the Skylight integration.

Exposes the newest photo on each Skylight frame as an image entity. Signed
CloudFront URLs expire, so the entity reads the fresh URL from the coordinator's
latest poll and clears its image cache whenever the latest photo changes.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

from homeassistant.components.image import DEFAULT_CONTENT_TYPE, ImageEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from pyskylight.models import Message

from .coordinator import SkylightConfigEntry, SkylightDataUpdateCoordinator
from .entity import SkylightEntity


def _photo_url(message: Message | None) -> str | None:
    """Return an image-safe URL for a message.

    Non-photo assets (such as videos) cannot be served directly by ImageEntity
    from `asset_url`, so prefer `thumbnail_url` for them.
    """
    if message is None:
        return None
    if message.asset_type is not None and message.asset_type != "photo":
        return message.thumbnail_url
    return message.asset_url or message.thumbnail_url


def _photo_key(message: Message | None) -> tuple[str | None, str | None]:
    """Return a cache key stable across CloudFront URL re-signing.

    Skylight generates a new signed query string on every `GET /messages` poll,
    so query parameters and fragments are stripped before comparing.
    """
    if message is None:
        return (None, None)
    url = _photo_url(message)
    stable_url = urlsplit(url)._replace(query="", fragment="").geturl() if url else None
    return (message.id, stable_url)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SkylightConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Skylight image entities from a config entry."""
    coordinator = entry.runtime_data
    async_add_entities(
        SkylightLatestPhotoImage(coordinator, frame_id) for frame_id in coordinator.data
    )


class SkylightLatestPhotoImage(SkylightEntity, ImageEntity):
    """The most recent photo sent to a Skylight frame."""

    _attr_translation_key = "latest_photo"

    def __init__(self, coordinator: SkylightDataUpdateCoordinator, frame_id: str) -> None:
        """Initialize the image entity."""
        SkylightEntity.__init__(self, coordinator, frame_id)
        ImageEntity.__init__(self, coordinator.hass, verify_ssl=True)
        self._attr_unique_id = f"{frame_id}_latest_photo"
        self._last_key = _photo_key(self._latest)

    @property
    def _latest(self) -> Message | None:
        """Return the latest photo on the frame, if available."""
        frame_data = self.frame_data_or_none
        return frame_data.latest_message if frame_data is not None else None

    @callback
    def _handle_coordinator_update(self) -> None:
        """Clear cached bytes and rotate access token when the latest photo changes."""
        latest = self._latest
        key = _photo_key(latest)
        if key != self._last_key:
            self._last_key = key
            self._cached_image = None
            self.async_update_token()
            if latest is None:
                self._attr_content_type = DEFAULT_CONTENT_TYPE
        super()._handle_coordinator_update()

    @property
    def image_url(self) -> str | None:
        """Return the signed URL for the latest photo."""
        return _photo_url(self._latest)

    @property
    def image_last_updated(self) -> datetime | None:
        """Return when the latest photo was created."""
        message = self._latest
        return message.created_at if message is not None else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return metadata about the latest photo (excluding sender/URL fields)."""
        message = self._latest
        if message is None:
            return {
                "message_id": None,
                "caption": None,
                "asset_type": None,
                "created_at": None,
            }
        return {
            "message_id": message.id,
            "caption": message.caption,
            "asset_type": message.asset_type,
            "created_at": message.created_at.isoformat() if message.created_at else None,
        }
