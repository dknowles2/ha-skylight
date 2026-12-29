"""Domain-level actions for the Skylight integration."""

from __future__ import annotations

from collections.abc import Coroutine
from dataclasses import replace
from typing import Any

import probatio
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.util.json import JsonValueType

from .const import (
    ATTR_DEVICE_ID,
    ATTR_NAME,
    DOMAIN,
    SERVICE_DELETE_DEVICE,
    SERVICE_GET_COUNTDOWNS,
    SERVICE_RENAME_DEVICE,
)
from .coordinator import SkylightConfigEntry, SkylightDataUpdateCoordinator
from .errors import SKYLIGHT_CONNECTION_ERRORS, describe
from .sensor import countdown_rows

_RENAME_DEVICE_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_DEVICE_ID): cv.string,
        probatio.Required(ATTR_NAME): probatio.All(cv.string, probatio.Length(min=1)),
    }
)

_DELETE_DEVICE_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_DEVICE_ID): cv.string,
    }
)

_FRAME_DEVICE_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_DEVICE_ID): cv.string,
    }
)


def _resolve_frame(
    hass: HomeAssistant, device_id: str
) -> tuple[SkylightDataUpdateCoordinator, str]:
    """Resolve a Skylight frame or physical display device id to `(coordinator, frame_id)`."""
    device_registry = dr.async_get(hass)
    device_entry = device_registry.async_get(device_id)
    if device_entry is None:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="not_a_skylight_frame",
            translation_placeholders={"device_id": device_id},
        )

    entry: SkylightConfigEntry | None = hass.config_entries.async_get_entry(
        device_entry.config_entry_id
    )
    if entry is None or entry.domain != DOMAIN:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="not_a_skylight_frame",
            translation_placeholders={"device_id": device_id},
        )

    frame_id: str | None = None
    skylight_device_id: str | None = None
    for domain, identifier in device_entry.identifiers:
        if domain != DOMAIN or not identifier:
            continue
        if identifier.startswith("device_"):
            skylight_device_id = identifier.removeprefix("device_")
        else:
            frame_id = identifier

    if not frame_id and not skylight_device_id:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="not_a_skylight_frame",
            translation_placeholders={"device_id": device_id},
        )

    if entry.state is not ConfigEntryState.LOADED:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="frame_not_loaded",
            translation_placeholders={"device_id": device_id},
        )

    coordinator = entry.runtime_data
    if frame_id and frame_id in coordinator.data:
        return coordinator, frame_id
    if skylight_device_id:
        for candidate_frame_id, frame_data in coordinator.data.items():
            if skylight_device_id in frame_data.devices_by_id:
                return coordinator, candidate_frame_id

    raise HomeAssistantError(
        translation_domain=DOMAIN,
        translation_key="frame_not_loaded",
        translation_placeholders={"device_id": device_id},
    )


def _resolve_device(
    hass: HomeAssistant, device_id: str
) -> tuple[SkylightDataUpdateCoordinator, str, str]:
    """Resolve a Home Assistant device id to a loaded Skylight physical device."""
    device_registry = dr.async_get(hass)
    device_entry = device_registry.async_get(device_id)
    if device_entry is None:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="not_a_skylight_device",
            translation_placeholders={"device_id": device_id},
        )

    skylight_device_id = next(
        (
            identifier.removeprefix("device_")
            for domain, identifier in device_entry.identifiers
            if domain == DOMAIN and identifier.startswith("device_")
        ),
        None,
    )
    if not skylight_device_id:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="not_a_skylight_device",
            translation_placeholders={"device_id": device_id},
        )

    entry: SkylightConfigEntry | None = hass.config_entries.async_get_entry(
        device_entry.config_entry_id
    )
    if entry is None or entry.domain != DOMAIN:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="not_a_skylight_device",
            translation_placeholders={"device_id": device_id},
        )
    if entry.state is not ConfigEntryState.LOADED:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="device_not_loaded",
            translation_placeholders={"device_id": device_id},
        )

    coordinator = entry.runtime_data
    for frame_id, frame_data in coordinator.data.items():
        if skylight_device_id in frame_data.devices_by_id:
            return coordinator, frame_id, skylight_device_id

    raise HomeAssistantError(
        translation_domain=DOMAIN,
        translation_key="device_not_loaded",
        translation_placeholders={"device_id": device_id},
    )


async def _async_call[T](
    translation_key: str,
    coro: Coroutine[Any, Any, T],
) -> T:
    """Run a Skylight API call, translating connection and API errors."""
    try:
        return await coro
    except SKYLIGHT_CONNECTION_ERRORS as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key=translation_key,
            translation_placeholders={"error": describe(err)},
        ) from err


async def _async_handle_rename_device(hass: HomeAssistant, call: ServiceCall) -> None:
    """Rename a physical Skylight display."""
    device_id: str = call.data[ATTR_DEVICE_ID]
    name: str = call.data[ATTR_NAME].strip()
    if not name:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="empty_device_name",
        )
    coordinator, frame_id, skylight_device_id = _resolve_device(hass, device_id)
    updated = await _async_call(
        "rename_device_failed",
        coordinator.client.rename_device(frame_id, skylight_device_id, name),
    )
    # Apply immediately before requesting a refresh, so the registry and state
    # update without waiting on a poll and a subsequent refresh cannot be
    # clobbered or have a failure masked by async_set_updated_data().
    frame_data = coordinator.data.get(frame_id)
    if frame_data is not None:
        data = dict(coordinator.data)
        data[frame_id] = replace(
            frame_data,
            devices=[
                updated if device.id == updated.id else device for device in frame_data.devices
            ],
        )
        coordinator.async_set_updated_data(data)
    device_registry = dr.async_get(hass)
    if device_registry.async_get(device_id) is not None:
        device_registry.async_update_device(device_id, name=updated.name or name)
    await coordinator.async_request_refresh()


async def _async_handle_delete_device(hass: HomeAssistant, call: ServiceCall) -> None:
    """Remove a physical Skylight display from its frame."""
    device_id: str = call.data[ATTR_DEVICE_ID]
    coordinator, frame_id, skylight_device_id = _resolve_device(hass, device_id)
    await _async_call(
        "delete_device_failed",
        coordinator.client.delete_device(frame_id, skylight_device_id),
    )
    frame_data = coordinator.data.get(frame_id)
    if frame_data is not None:
        data = dict(coordinator.data)
        data[frame_id] = replace(
            frame_data,
            devices=[device for device in frame_data.devices if device.id != skylight_device_id],
        )
        coordinator.async_set_updated_data(data)
    device_registry = dr.async_get(hass)
    if device_registry.async_get(device_id) is not None:
        device_registry.async_remove_device(device_id)
    await coordinator.async_request_refresh()


async def _async_handle_get_countdowns(hass: HomeAssistant, call: ServiceCall) -> ServiceResponse:
    """Return all countdown events on a Skylight frame."""
    device_id: str = call.data[ATTR_DEVICE_ID]
    coordinator, frame_id = _resolve_frame(hass, device_id)
    countdowns: list[JsonValueType] = list(
        countdown_rows(coordinator.data[frame_id], include_past=True, include_details=True)
    )
    return {"countdowns": countdowns}


def async_register_services(hass: HomeAssistant) -> None:
    """Register domain-level Skylight actions once."""
    if not hass.services.has_service(DOMAIN, SERVICE_RENAME_DEVICE):

        async def _rename_device(call: ServiceCall) -> None:
            await _async_handle_rename_device(hass, call)

        hass.services.async_register(
            DOMAIN,
            SERVICE_RENAME_DEVICE,
            _rename_device,
            schema=_RENAME_DEVICE_SCHEMA,
        )

    if not hass.services.has_service(DOMAIN, SERVICE_DELETE_DEVICE):

        async def _delete_device(call: ServiceCall) -> None:
            await _async_handle_delete_device(hass, call)

        hass.services.async_register(
            DOMAIN,
            SERVICE_DELETE_DEVICE,
            _delete_device,
            schema=_DELETE_DEVICE_SCHEMA,
        )

    if not hass.services.has_service(DOMAIN, SERVICE_GET_COUNTDOWNS):

        async def _get_countdowns(call: ServiceCall) -> ServiceResponse:
            return await _async_handle_get_countdowns(hass, call)

        hass.services.async_register(
            DOMAIN,
            SERVICE_GET_COUNTDOWNS,
            _get_countdowns,
            schema=_FRAME_DEVICE_SCHEMA,
            supports_response=SupportsResponse.ONLY,
        )
