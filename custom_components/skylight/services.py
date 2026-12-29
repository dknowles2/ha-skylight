"""Domain-level actions for the Skylight integration."""

from __future__ import annotations

from collections.abc import Coroutine
from dataclasses import replace
from datetime import date, datetime
from typing import Any

import probatio
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.util.json import JsonValueType

from .const import (
    ATTR_ALBUM_ID,
    ATTR_CAPTION,
    ATTR_DATE_MAX,
    ATTR_DATE_MIN,
    ATTR_DESCRIPTION,
    ATTR_DEVICE_ID,
    ATTR_DRAFT,
    ATTR_MEAL_CATEGORY,
    ATTR_MESSAGE_ID,
    ATTR_NAME,
    ATTR_PAGE,
    ATTR_SUMMARY,
    ATTR_TITLE,
    DOMAIN,
    SERVICE_CREATE_ALBUM,
    SERVICE_CREATE_RECIPE,
    SERVICE_DELETE_ALBUM,
    SERVICE_DELETE_DEVICE,
    SERVICE_DELETE_MESSAGE,
    SERVICE_GET_ALBUMS,
    SERVICE_GET_COUNTDOWNS,
    SERVICE_GET_MEAL_CATEGORIES,
    SERVICE_GET_MEAL_SITTINGS,
    SERVICE_GET_MESSAGES,
    SERVICE_RENAME_DEVICE,
    SERVICE_UPDATE_MESSAGE_CAPTION,
)
from .coordinator import (
    SkylightConfigEntry,
    SkylightDataUpdateCoordinator,
    parse_album,
    parse_albums,
)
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

_GET_MEAL_SITTINGS_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_DEVICE_ID): cv.string,
        probatio.Required(ATTR_DATE_MIN): cv.date,
        probatio.Required(ATTR_DATE_MAX): cv.date,
    }
)

_CREATE_RECIPE_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_DEVICE_ID): cv.string,
        probatio.Required(ATTR_SUMMARY): probatio.All(cv.string, probatio.Length(min=1)),
        probatio.Required(ATTR_MEAL_CATEGORY): probatio.All(cv.string, probatio.Length(min=1)),
        probatio.Optional(ATTR_DESCRIPTION): cv.string,
        probatio.Optional(ATTR_DRAFT): cv.boolean,
    }
)

_GET_MESSAGES_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_DEVICE_ID): cv.string,
        probatio.Optional(ATTR_PAGE, default=1): probatio.All(
            cv.positive_int, probatio.Range(min=1)
        ),
    }
)

_UPDATE_MESSAGE_CAPTION_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_DEVICE_ID): cv.string,
        probatio.Required(ATTR_MESSAGE_ID): probatio.All(cv.string, probatio.Length(min=1)),
        probatio.Optional(ATTR_CAPTION, default=""): cv.string,
    }
)

_DELETE_MESSAGE_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_DEVICE_ID): cv.string,
        probatio.Required(ATTR_MESSAGE_ID): probatio.All(cv.string, probatio.Length(min=1)),
    }
)

_CREATE_ALBUM_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_DEVICE_ID): cv.string,
        probatio.Required(ATTR_TITLE): probatio.All(cv.string, probatio.Length(min=1)),
    }
)

_DELETE_ALBUM_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_DEVICE_ID): cv.string,
        probatio.Required(ATTR_ALBUM_ID): probatio.All(cv.string, probatio.Length(min=1)),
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


async def _async_handle_get_meal_categories(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Return the meal planner categories configured on a Skylight frame."""
    device_id: str = call.data[ATTR_DEVICE_ID]
    coordinator, frame_id = _resolve_frame(hass, device_id)
    categories = sorted(
        coordinator.data[frame_id].meal_categories,
        key=lambda cat: (cat.position is None, cat.position or 0, (cat.label or "").casefold()),
    )
    rows: list[JsonValueType] = [
        {
            "id": cat.id,
            "label": cat.label or "",
            "color": cat.color,
            "enabled": cat.enabled,
            "position": cat.position,
        }
        for cat in categories
    ]
    return {"meal_categories": rows}


async def _async_handle_get_meal_sittings(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Return planned meals in a date range for a Skylight frame."""
    device_id: str = call.data[ATTR_DEVICE_ID]
    raw_min: date = call.data[ATTR_DATE_MIN]
    raw_max: date = call.data[ATTR_DATE_MAX]
    # `cv.date` accepts `datetime` subclasses unchanged; normalize to plain `date`.
    date_min = raw_min.date() if isinstance(raw_min, datetime) else raw_min
    date_max = raw_max.date() if isinstance(raw_max, datetime) else raw_max
    if date_min > date_max:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="invalid_date_range",
            translation_placeholders={
                "date_min": date_min.isoformat(),
                "date_max": date_max.isoformat(),
            },
        )
    coordinator, frame_id = _resolve_frame(hass, device_id)
    sittings: JsonValueType = await _async_call(
        "get_meal_sittings_failed",
        coordinator.client.get_meal_sittings(frame_id, date_min, date_max),
    )
    return {"sittings": {} if sittings is None else sittings}


async def _async_handle_create_recipe(hass: HomeAssistant, call: ServiceCall) -> ServiceResponse:
    """Create a recipe on a Skylight frame's meal planner."""
    device_id: str = call.data[ATTR_DEVICE_ID]
    summary: str = call.data[ATTR_SUMMARY].strip()
    if not summary:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="empty_recipe_name",
        )
    meal_category_input: str = call.data[ATTR_MEAL_CATEGORY].strip()
    coordinator, frame_id = _resolve_frame(hass, device_id)
    category = coordinator.data[frame_id].meal_category_named(meal_category_input)
    if category is None:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="unknown_meal_category",
            translation_placeholders={"meal_category": meal_category_input},
        )

    fields: dict[str, Any] = {}
    if ATTR_DESCRIPTION in call.data:
        fields["description"] = call.data[ATTR_DESCRIPTION]
    if ATTR_DRAFT in call.data:
        fields["draft"] = call.data[ATTR_DRAFT]

    created = await _async_call(
        "create_recipe_failed",
        coordinator.client.create_meal_recipe(frame_id, summary, category.id, **fields),
    )
    frame_data = coordinator.data.get(frame_id)
    if frame_data is not None:
        data = dict(coordinator.data)
        deduped = [r for r in frame_data.recipes if r.id != created.id]
        data[frame_id] = replace(frame_data, recipes=[*deduped, created])
        coordinator.async_set_updated_data(data)
    await coordinator.async_request_refresh()

    if not call.return_response:
        return None
    return {
        "recipe": {
            "id": created.id,
            "name": created.summary or "",
            "description": created.description or "",
            "draft": bool(created.draft),
            "meal_category_id": created.meal_category_id or category.id,
        }
    }


async def _async_handle_get_messages(hass: HomeAssistant, call: ServiceCall) -> ServiceResponse:
    """Return one page of photos (messages) on a Skylight frame."""
    device_id: str = call.data[ATTR_DEVICE_ID]
    page: int = call.data[ATTR_PAGE]
    coordinator, frame_id = _resolve_frame(hass, device_id)
    messages = await _async_call(
        "get_messages_failed",
        coordinator.client.get_messages(frame_id, page=page),
    )
    rows: list[JsonValueType] = [
        {
            "id": message.id,
            "caption": message.caption,
            "asset_type": message.asset_type,
            "asset_url": message.asset_url,
            "thumbnail_url": message.thumbnail_url,
            "created_at": message.created_at.isoformat() if message.created_at else None,
            "comments_count": message.comments_count,
        }
        for message in messages
        if message.destroyed_at is None
    ]
    return {"messages": rows}


async def _async_handle_update_message_caption(hass: HomeAssistant, call: ServiceCall) -> None:
    """Update the caption of a photo on a Skylight frame."""
    device_id: str = call.data[ATTR_DEVICE_ID]
    message_id: str = call.data[ATTR_MESSAGE_ID].strip()
    if not message_id:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="empty_message_id",
        )
    caption: str = call.data[ATTR_CAPTION]
    coordinator, frame_id = _resolve_frame(hass, device_id)
    await _async_call(
        "update_message_caption_failed",
        coordinator.client.update_message_caption(frame_id, message_id, caption),
    )
    frame_data = coordinator.data.get(frame_id)
    if (
        frame_data is not None
        and frame_data.latest_message is not None
        and frame_data.latest_message.id == message_id
    ):
        data = dict(coordinator.data)
        data[frame_id] = replace(
            frame_data,
            latest_message=replace(frame_data.latest_message, caption=caption),
        )
        coordinator.async_set_updated_data(data)
    await coordinator.async_request_refresh()


async def _async_handle_delete_message(hass: HomeAssistant, call: ServiceCall) -> None:
    """Delete a photo from a Skylight frame."""
    device_id: str = call.data[ATTR_DEVICE_ID]
    message_id: str = call.data[ATTR_MESSAGE_ID].strip()
    if not message_id:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="empty_message_id",
        )
    coordinator, frame_id = _resolve_frame(hass, device_id)
    await _async_call(
        "delete_message_failed",
        coordinator.client.delete_message(frame_id, message_id),
    )
    frame_data = coordinator.data.get(frame_id)
    if (
        frame_data is not None
        and frame_data.latest_message is not None
        and frame_data.latest_message.id == message_id
    ):
        data = dict(coordinator.data)
        data[frame_id] = replace(frame_data, latest_message=None)
        coordinator.async_set_updated_data(data)
    await coordinator.async_request_refresh()


async def _async_handle_get_albums(hass: HomeAssistant, call: ServiceCall) -> ServiceResponse:
    """Return photo albums configured on a Skylight frame."""
    device_id: str = call.data[ATTR_DEVICE_ID]
    coordinator, frame_id = _resolve_frame(hass, device_id)
    payload = await _async_call(
        "get_albums_failed",
        coordinator.client.get_albums(frame_id),
    )
    albums: list[JsonValueType] = [
        {"id": album["id"], "title": album["title"]} for album in parse_albums(payload)
    ]
    return {"albums": albums}


async def _async_handle_create_album(hass: HomeAssistant, call: ServiceCall) -> ServiceResponse:
    """Create a photo album on a Skylight frame."""
    device_id: str = call.data[ATTR_DEVICE_ID]
    title: str = call.data[ATTR_TITLE].strip()
    if not title:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="empty_album_title",
        )
    coordinator, frame_id = _resolve_frame(hass, device_id)
    created_payload = await _async_call(
        "create_album_failed",
        coordinator.client.create_album(frame_id, title),
    )
    album = parse_album(created_payload, fallback_title=title)
    frame_data = coordinator.data.get(frame_id)
    if frame_data is not None and album:
        data = dict(coordinator.data)
        deduped = [existing for existing in frame_data.albums if existing["id"] != album["id"]]
        data[frame_id] = replace(frame_data, albums=[*deduped, album])
        coordinator.async_set_updated_data(data)
    await coordinator.async_request_refresh()
    if not call.return_response:
        return None
    normalized: dict[str, JsonValueType] = dict(album)
    return {"album": normalized}


async def _async_handle_delete_album(hass: HomeAssistant, call: ServiceCall) -> None:
    """Delete a photo album from a Skylight frame."""
    device_id: str = call.data[ATTR_DEVICE_ID]
    album_id: str = call.data[ATTR_ALBUM_ID].strip()
    if not album_id:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="empty_album_id",
        )
    coordinator, frame_id = _resolve_frame(hass, device_id)
    await _async_call(
        "delete_album_failed",
        coordinator.client.delete_album(frame_id, album_id),
    )
    frame_data = coordinator.data.get(frame_id)
    if frame_data is not None:
        data = dict(coordinator.data)
        data[frame_id] = replace(
            frame_data,
            albums=[existing for existing in frame_data.albums if existing["id"] != album_id],
        )
        coordinator.async_set_updated_data(data)
    await coordinator.async_request_refresh()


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

    if not hass.services.has_service(DOMAIN, SERVICE_GET_MEAL_CATEGORIES):

        async def _get_meal_categories(call: ServiceCall) -> ServiceResponse:
            return await _async_handle_get_meal_categories(hass, call)

        hass.services.async_register(
            DOMAIN,
            SERVICE_GET_MEAL_CATEGORIES,
            _get_meal_categories,
            schema=_FRAME_DEVICE_SCHEMA,
            supports_response=SupportsResponse.ONLY,
        )

    if not hass.services.has_service(DOMAIN, SERVICE_GET_MEAL_SITTINGS):

        async def _get_meal_sittings(call: ServiceCall) -> ServiceResponse:
            return await _async_handle_get_meal_sittings(hass, call)

        hass.services.async_register(
            DOMAIN,
            SERVICE_GET_MEAL_SITTINGS,
            _get_meal_sittings,
            schema=_GET_MEAL_SITTINGS_SCHEMA,
            supports_response=SupportsResponse.ONLY,
        )

    if not hass.services.has_service(DOMAIN, SERVICE_CREATE_RECIPE):

        async def _create_recipe(call: ServiceCall) -> ServiceResponse:
            return await _async_handle_create_recipe(hass, call)

        hass.services.async_register(
            DOMAIN,
            SERVICE_CREATE_RECIPE,
            _create_recipe,
            schema=_CREATE_RECIPE_SCHEMA,
            supports_response=SupportsResponse.OPTIONAL,
        )

    if not hass.services.has_service(DOMAIN, SERVICE_GET_MESSAGES):

        async def _get_messages(call: ServiceCall) -> ServiceResponse:
            return await _async_handle_get_messages(hass, call)

        hass.services.async_register(
            DOMAIN,
            SERVICE_GET_MESSAGES,
            _get_messages,
            schema=_GET_MESSAGES_SCHEMA,
            supports_response=SupportsResponse.ONLY,
        )

    if not hass.services.has_service(DOMAIN, SERVICE_UPDATE_MESSAGE_CAPTION):

        async def _update_message_caption(call: ServiceCall) -> None:
            await _async_handle_update_message_caption(hass, call)

        hass.services.async_register(
            DOMAIN,
            SERVICE_UPDATE_MESSAGE_CAPTION,
            _update_message_caption,
            schema=_UPDATE_MESSAGE_CAPTION_SCHEMA,
        )

    if not hass.services.has_service(DOMAIN, SERVICE_DELETE_MESSAGE):

        async def _delete_message(call: ServiceCall) -> None:
            await _async_handle_delete_message(hass, call)

        hass.services.async_register(
            DOMAIN,
            SERVICE_DELETE_MESSAGE,
            _delete_message,
            schema=_DELETE_MESSAGE_SCHEMA,
        )

    if not hass.services.has_service(DOMAIN, SERVICE_GET_ALBUMS):

        async def _get_albums(call: ServiceCall) -> ServiceResponse:
            return await _async_handle_get_albums(hass, call)

        hass.services.async_register(
            DOMAIN,
            SERVICE_GET_ALBUMS,
            _get_albums,
            schema=_FRAME_DEVICE_SCHEMA,
            supports_response=SupportsResponse.ONLY,
        )

    if not hass.services.has_service(DOMAIN, SERVICE_CREATE_ALBUM):

        async def _create_album(call: ServiceCall) -> ServiceResponse:
            return await _async_handle_create_album(hass, call)

        hass.services.async_register(
            DOMAIN,
            SERVICE_CREATE_ALBUM,
            _create_album,
            schema=_CREATE_ALBUM_SCHEMA,
            supports_response=SupportsResponse.OPTIONAL,
        )

    if not hass.services.has_service(DOMAIN, SERVICE_DELETE_ALBUM):

        async def _delete_album(call: ServiceCall) -> None:
            await _async_handle_delete_album(hass, call)

        hass.services.async_register(
            DOMAIN,
            SERVICE_DELETE_ALBUM,
            _delete_album,
            schema=_DELETE_ALBUM_SCHEMA,
        )
