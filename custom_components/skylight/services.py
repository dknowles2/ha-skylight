"""Domain-level actions for the Skylight integration."""

from __future__ import annotations

from collections.abc import Callable, Coroutine
from dataclasses import replace
from datetime import date, datetime, time
from typing import Any
from urllib.parse import urlsplit

import probatio
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.util import dt as dt_util
from homeassistant.util.json import JsonValueType
from pyskylight.models import (
    CalendarEvent,
    Category,
    Chore,
    Frame,
    ListKind,
    Reward,
    SkylightList,
    SourceCalendar,
)

from .const import (
    ATTR_ALBUM_ID,
    ATTR_CALENDAR_ID,
    ATTR_CAPTION,
    ATTR_CATEGORY_ID,
    ATTR_COLOR,
    ATTR_CONFIG_ENTRY_ID,
    ATTR_DATE_MAX,
    ATTR_DATE_MIN,
    ATTR_DEFAULT_GROCERY_LIST,
    ATTR_DESCRIPTION,
    ATTR_DEVICE_ID,
    ATTR_DRAFT,
    ATTR_EMOJI_ICON,
    ATTR_ENABLED,
    ATTR_FIELDS,
    ATTR_HIDE_ON_DEVICE,
    ATTR_ITEM_IDS,
    ATTR_KIND,
    ATTR_LABEL,
    ATTR_LIST_ID,
    ATTR_MEAL_CATEGORY,
    ATTR_MESSAGE_ID,
    ATTR_NAME,
    ATTR_PAGE,
    ATTR_POINT_VALUE,
    ATTR_PROFILES,
    ATTR_QUERY,
    ATTR_RECURRENCE_SET,
    ATTR_RECURRING,
    ATTR_RESPAWN_ON_REDEMPTION,
    ATTR_REWARD_ID,
    ATTR_REWARD_POINTS,
    ATTR_ROUTINE,
    ATTR_SECTION,
    ATTR_SETTINGS,
    ATTR_START,
    ATTR_START_TIME,
    ATTR_SUMMARY,
    ATTR_TITLE,
    ATTR_URL,
    DOMAIN,
    SERVICE_ADD_WEBCAL,
    SERVICE_CREATE_ALBUM,
    SERVICE_CREATE_CATEGORY,
    SERVICE_CREATE_CHORES,
    SERVICE_CREATE_LIST,
    SERVICE_CREATE_RECIPE,
    SERVICE_CREATE_REWARDS,
    SERVICE_DELETE_ALBUM,
    SERVICE_DELETE_CATEGORY,
    SERVICE_DELETE_DEVICE,
    SERVICE_DELETE_LIST,
    SERVICE_DELETE_MESSAGE,
    SERVICE_DELETE_REWARD,
    SERVICE_DELETE_SOURCE_CALENDAR,
    SERVICE_GET_ACTIVITIES,
    SERVICE_GET_ALBUMS,
    SERVICE_GET_AVATARS,
    SERVICE_GET_CALENDAR_ACCOUNTS,
    SERVICE_GET_CALENDAR_FRAMES,
    SERVICE_GET_COLORS,
    SERVICE_GET_COUNTDOWNS,
    SERVICE_GET_EVENT_NOTIFICATION_SETTINGS,
    SERVICE_GET_FRAME_USERS,
    SERVICE_GET_HOUSEHOLD_CONFIG,
    SERVICE_GET_MEAL_CATEGORIES,
    SERVICE_GET_MEAL_SITTINGS,
    SERVICE_GET_MESSAGES,
    SERVICE_GET_PHOTO_FRAMES,
    SERVICE_GET_PLUS_ACCESS,
    SERVICE_GET_REMINDER_PROFILE,
    SERVICE_GET_SOURCE_CALENDARS,
    SERVICE_GET_TASK_NOTIFICATION_SETTINGS,
    SERVICE_MOVE_LIST_ITEMS_TO_SECTION,
    SERVICE_RENAME_DEVICE,
    SERVICE_RENAME_FRAME,
    SERVICE_SEARCH_CALENDAR_EVENTS,
    SERVICE_SEARCH_CHORES,
    SERVICE_SET_MARKETING_EMAILS,
    SERVICE_SET_PUSH_NOTIFICATIONS,
    SERVICE_UNREDEEM_REWARD,
    SERVICE_UPDATE_CATEGORY,
    SERVICE_UPDATE_EVENT_NOTIFICATION_SETTINGS,
    SERVICE_UPDATE_HOUSEHOLD_CONFIG,
    SERVICE_UPDATE_LIST,
    SERVICE_UPDATE_MESSAGE_CAPTION,
    SERVICE_UPDATE_REMINDER_PROFILE,
    SERVICE_UPDATE_SOURCE_CALENDAR,
    SERVICE_UPDATE_TASK_NOTIFICATION_SETTINGS,
    SERVICE_UPDATE_USER,
    SERVICE_UPDATE_USER_PROFILE,
)
from .coordinator import (
    SkylightConfigEntry,
    SkylightDataUpdateCoordinator,
    parse_album,
    parse_albums,
    profile_picture_url,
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

_CREATE_LIST_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_DEVICE_ID): cv.string,
        probatio.Required(ATTR_LABEL): probatio.All(cv.string, probatio.Length(min=1)),
        probatio.Required(ATTR_KIND): probatio.In([ListKind.SHOPPING, ListKind.TODO]),
        probatio.Required(ATTR_COLOR): probatio.All(cv.string, probatio.Length(min=1)),
        probatio.Optional(ATTR_DEFAULT_GROCERY_LIST): cv.boolean,
        probatio.Optional(ATTR_HIDE_ON_DEVICE): cv.boolean,
    }
)

_UPDATE_LIST_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_DEVICE_ID): cv.string,
        probatio.Required(ATTR_LIST_ID): probatio.All(cv.string, probatio.Length(min=1)),
        probatio.Optional(ATTR_LABEL): cv.string,
        probatio.Optional(ATTR_COLOR): cv.string,
        probatio.Optional(ATTR_DEFAULT_GROCERY_LIST): cv.boolean,
        probatio.Optional(ATTR_HIDE_ON_DEVICE): cv.boolean,
    }
)

_DELETE_LIST_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_DEVICE_ID): cv.string,
        probatio.Required(ATTR_LIST_ID): probatio.All(cv.string, probatio.Length(min=1)),
    }
)

_MOVE_LIST_ITEMS_TO_SECTION_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_DEVICE_ID): cv.string,
        probatio.Required(ATTR_LIST_ID): probatio.All(cv.string, probatio.Length(min=1)),
        probatio.Required(ATTR_ITEM_IDS): probatio.All(
            cv.ensure_list, [cv.string], probatio.Length(min=1)
        ),
        probatio.Optional(ATTR_SECTION, default=""): cv.string,
    }
)

_CREATE_CHORES_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_DEVICE_ID): cv.string,
        probatio.Required(ATTR_SUMMARY): probatio.All(cv.string, probatio.Length(min=1)),
        probatio.Required(ATTR_PROFILES): probatio.All(
            cv.ensure_list, [cv.string], probatio.Length(min=1)
        ),
        probatio.Optional(ATTR_START): cv.date,
        probatio.Optional(ATTR_START_TIME): cv.time,
        probatio.Optional(ATTR_RECURRING): cv.boolean,
        probatio.Optional(ATTR_RECURRENCE_SET): probatio.All(cv.ensure_list, [cv.string]),
        probatio.Optional(ATTR_REWARD_POINTS): cv.positive_int,
        probatio.Optional(ATTR_EMOJI_ICON): cv.string,
        probatio.Optional(ATTR_ROUTINE): cv.boolean,
    }
)

_SEARCH_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_DEVICE_ID): cv.string,
        probatio.Required(ATTR_QUERY): probatio.All(cv.string, probatio.Length(min=1)),
    }
)

_UPDATE_SETTINGS_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_DEVICE_ID): cv.string,
        probatio.Required(ATTR_SETTINGS): dict,
    }
)

_CREATE_REWARDS_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_DEVICE_ID): cv.string,
        probatio.Required(ATTR_NAME): probatio.All(cv.string, probatio.Length(min=1)),
        probatio.Required(ATTR_POINT_VALUE): cv.positive_int,
        probatio.Required(ATTR_PROFILES): probatio.All(
            cv.ensure_list, [cv.string], probatio.Length(min=1)
        ),
        probatio.Optional(ATTR_DESCRIPTION): cv.string,
        probatio.Optional(ATTR_EMOJI_ICON): cv.string,
        probatio.Optional(ATTR_RESPAWN_ON_REDEMPTION): cv.boolean,
    }
)

_REWARD_ID_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_DEVICE_ID): cv.string,
        probatio.Required(ATTR_REWARD_ID): probatio.All(cv.string, probatio.Length(min=1)),
    }
)

_UPDATE_SOURCE_CALENDAR_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_DEVICE_ID): cv.string,
        probatio.Required(ATTR_CALENDAR_ID): probatio.All(cv.string, probatio.Length(min=1)),
        probatio.Required(ATTR_FIELDS): dict,
    }
)

_DELETE_SOURCE_CALENDAR_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_DEVICE_ID): cv.string,
        probatio.Required(ATTR_CALENDAR_ID): probatio.All(cv.string, probatio.Length(min=1)),
    }
)

_ADD_WEBCAL_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_DEVICE_ID): cv.string,
        probatio.Required(ATTR_URL): probatio.All(cv.string, probatio.Length(min=1)),
        probatio.Optional(ATTR_FIELDS): dict,
    }
)

_CREATE_CATEGORY_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_DEVICE_ID): cv.string,
        probatio.Required(ATTR_LABEL): probatio.All(cv.string, probatio.Length(min=1)),
        probatio.Required(ATTR_COLOR): probatio.All(cv.string, probatio.Length(min=1)),
        probatio.Optional(ATTR_FIELDS): dict,
    }
)

_UPDATE_CATEGORY_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_DEVICE_ID): cv.string,
        probatio.Required(ATTR_CATEGORY_ID): probatio.All(cv.string, probatio.Length(min=1)),
        probatio.Required(ATTR_FIELDS): dict,
    }
)

_DELETE_CATEGORY_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_DEVICE_ID): cv.string,
        probatio.Required(ATTR_CATEGORY_ID): probatio.All(cv.string, probatio.Length(min=1)),
    }
)

_FRAME_FIELDS_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_DEVICE_ID): cv.string,
        probatio.Required(ATTR_FIELDS): dict,
    }
)

_RENAME_FRAME_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_DEVICE_ID): cv.string,
        probatio.Required(ATTR_NAME): probatio.All(cv.string, probatio.Length(min=1)),
    }
)

_ACCOUNT_SCHEMA = probatio.Schema(
    {
        probatio.Optional(ATTR_CONFIG_ENTRY_ID): cv.string,
    }
)

_ACCOUNT_FIELDS_SCHEMA = probatio.Schema(
    {
        probatio.Optional(ATTR_CONFIG_ENTRY_ID): cv.string,
        probatio.Required(ATTR_FIELDS): dict,
    }
)

_ACCOUNT_TOGGLE_SCHEMA = probatio.Schema(
    {
        probatio.Optional(ATTR_CONFIG_ENTRY_ID): cv.string,
        probatio.Required(ATTR_ENABLED): cv.boolean,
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


def _serialize_list(skylight_list: SkylightList) -> dict[str, JsonValueType]:
    """Serialize a SkylightList for an action response."""
    return {
        "id": skylight_list.id,
        "label": skylight_list.label or "",
        "kind": skylight_list.kind,
        "color": skylight_list.color,
        "default_grocery_list": skylight_list.default_grocery_list,
        "hide_on_device": skylight_list.hide_on_device,
    }


async def _async_handle_create_list(hass: HomeAssistant, call: ServiceCall) -> ServiceResponse:
    """Create a grocery or to-do list on a Skylight frame."""
    device_id: str = call.data[ATTR_DEVICE_ID]
    label: str = call.data[ATTR_LABEL].strip()
    if not label:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="empty_list_label",
        )
    color: str = call.data[ATTR_COLOR].strip()
    if not color:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="empty_list_color",
        )
    kind: str = call.data[ATTR_KIND]
    attrs: dict[str, Any] = {}
    if ATTR_DEFAULT_GROCERY_LIST in call.data:
        attrs["default_grocery_list"] = call.data[ATTR_DEFAULT_GROCERY_LIST]
    if ATTR_HIDE_ON_DEVICE in call.data:
        attrs["hide_on_device"] = call.data[ATTR_HIDE_ON_DEVICE]

    coordinator, frame_id = _resolve_frame(hass, device_id)
    created = await _async_call(
        "create_list_failed",
        coordinator.client.create_list(frame_id, label, kind, color, **attrs),
    )
    frame_data = coordinator.data.get(frame_id)
    if frame_data is not None:
        data = dict(coordinator.data)
        deduped = [
            replace(existing, default_grocery_list=False)
            if created.default_grocery_list
            else existing
            for existing in frame_data.lists
            if existing.id != created.id
        ]
        data[frame_id] = replace(frame_data, lists=[*deduped, created])
        coordinator.async_set_updated_data(data)
    await coordinator.async_request_refresh()
    if not call.return_response:
        return None
    return {"list": _serialize_list(created)}


async def _async_handle_update_list(hass: HomeAssistant, call: ServiceCall) -> ServiceResponse:
    """Update properties of an existing Skylight list."""
    device_id: str = call.data[ATTR_DEVICE_ID]
    list_id: str = call.data[ATTR_LIST_ID].strip()
    if not list_id:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="empty_list_id",
        )
    attrs: dict[str, Any] = {}
    if ATTR_LABEL in call.data:
        label = call.data[ATTR_LABEL].strip()
        if not label:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="empty_list_label",
            )
        attrs["label"] = label
    if ATTR_COLOR in call.data:
        color = call.data[ATTR_COLOR].strip()
        if not color:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="empty_list_color",
            )
        attrs["color"] = color
    if ATTR_DEFAULT_GROCERY_LIST in call.data:
        attrs["default_grocery_list"] = call.data[ATTR_DEFAULT_GROCERY_LIST]
    if ATTR_HIDE_ON_DEVICE in call.data:
        attrs["hide_on_device"] = call.data[ATTR_HIDE_ON_DEVICE]
    if not attrs:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="no_fields_to_update",
        )

    coordinator, frame_id = _resolve_frame(hass, device_id)
    updated = await _async_call(
        "update_list_failed",
        coordinator.client.update_list(frame_id, list_id, **attrs),
    )
    frame_data = coordinator.data.get(frame_id)
    if frame_data is not None:
        data = dict(coordinator.data)
        data[frame_id] = replace(
            frame_data,
            lists=[
                replace(updated, items=existing.items, sections=existing.sections)
                if existing.id == updated.id
                else (
                    replace(existing, default_grocery_list=False)
                    if updated.default_grocery_list
                    else existing
                )
                for existing in frame_data.lists
            ],
        )
        coordinator.async_set_updated_data(data)
    await coordinator.async_request_refresh()
    if not call.return_response:
        return None
    return {"list": _serialize_list(updated)}


async def _async_handle_delete_list(hass: HomeAssistant, call: ServiceCall) -> None:
    """Delete a list from a Skylight frame."""
    device_id: str = call.data[ATTR_DEVICE_ID]
    list_id: str = call.data[ATTR_LIST_ID].strip()
    if not list_id:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="empty_list_id",
        )
    coordinator, frame_id = _resolve_frame(hass, device_id)
    await _async_call(
        "delete_list_failed",
        coordinator.client.delete_list(frame_id, list_id),
    )
    frame_data = coordinator.data.get(frame_id)
    if frame_data is not None:
        data = dict(coordinator.data)
        data[frame_id] = replace(
            frame_data,
            lists=[existing for existing in frame_data.lists if existing.id != list_id],
        )
        coordinator.async_set_updated_data(data)
    await coordinator.async_request_refresh()


async def _async_handle_move_list_items_to_section(hass: HomeAssistant, call: ServiceCall) -> None:
    """Move one or more items on a Skylight list into a section."""
    device_id: str = call.data[ATTR_DEVICE_ID]
    list_id: str = call.data[ATTR_LIST_ID].strip()
    if not list_id:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="empty_list_id",
        )
    raw_item_ids: list[str] = call.data[ATTR_ITEM_IDS]
    item_ids: list[str] = []
    seen_ids: set[str] = set()
    for raw_id in raw_item_ids:
        stripped = raw_id.strip()
        if not stripped:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="empty_item_ids",
            )
        if stripped not in seen_ids:
            seen_ids.add(stripped)
            item_ids.append(stripped)
    section: str = call.data[ATTR_SECTION].strip()
    coordinator, frame_id = _resolve_frame(hass, device_id)
    await _async_call(
        "move_list_items_to_section_failed",
        coordinator.client.move_list_items_to_section(frame_id, list_id, item_ids, section),
    )
    frame_data = coordinator.data.get(frame_id)
    if frame_data is not None:
        moved = set(item_ids)
        data = dict(coordinator.data)
        data[frame_id] = replace(
            frame_data,
            lists=[
                replace(
                    existing,
                    items=[
                        replace(item, section=section or None) if item.id in moved else item
                        for item in existing.items
                    ],
                )
                if existing.id == list_id
                else existing
                for existing in frame_data.lists
            ],
        )
        coordinator.async_set_updated_data(data)
    await coordinator.async_request_refresh()


def _validate_kwargs_dict(
    raw: dict[Any, Any],
    *,
    reserved: frozenset[str] = frozenset({"self", "frame_id"}),
) -> dict[str, Any]:
    """Validate a caller-supplied mapping before unpacking it as `**kwargs`."""
    if not raw:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="no_fields_to_update",
        )
    cleaned: dict[str, Any] = {}
    for key, value in raw.items():
        if not isinstance(key, str) or not key.strip() or key.strip() in reserved:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="invalid_settings_key",
                translation_placeholders={"key": str(key)},
            )
        cleaned[key.strip()] = value
    return cleaned


def _serialize_chore(chore: Chore) -> dict[str, JsonValueType]:
    """Serialize a Chore for an action response."""
    return {
        "id": chore.id,
        "chore_id": chore.chore_id,
        "summary": chore.summary or "",
        "description": chore.description,
        "status": chore.status,
        "completed": chore.completed,
        "start": chore.start.isoformat() if chore.start else None,
        "start_time": chore.start_time,
        "recurring": chore.recurring,
        "recurrence_set": list(chore.recurrence_set),
        "reward_points": chore.reward_points,
        "emoji_icon": chore.emoji_icon,
        "routine": chore.routine,
        "category_id": chore.category_id,
        "up_for_grabs": chore.up_for_grabs,
    }


def _resolve_profile_ids(
    coordinator: SkylightDataUpdateCoordinator,
    frame_id: str,
    raw_profiles: list[str],
) -> list[str]:
    """Resolve and deduplicate profile names/ids to Skylight category ids."""
    frame_data = coordinator.data[frame_id]
    category_ids: list[str] = []
    seen: set[str] = set()
    for raw in raw_profiles:
        profile = frame_data.profile_named(raw)
        if profile is None:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="unknown_profile",
                translation_placeholders={"profile": raw.strip()},
            )
        if profile.id not in seen:
            seen.add(profile.id)
            category_ids.append(profile.id)
    return category_ids


async def _async_handle_create_chores(hass: HomeAssistant, call: ServiceCall) -> ServiceResponse:
    """Create the same chore for one or more family profiles at once."""
    device_id: str = call.data[ATTR_DEVICE_ID]
    summary: str = call.data[ATTR_SUMMARY].strip()
    if not summary:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="empty_chore_summary",
        )
    coordinator, frame_id = _resolve_frame(hass, device_id)
    category_ids = _resolve_profile_ids(coordinator, frame_id, call.data[ATTR_PROFILES])

    start_val: date | None = call.data.get(ATTR_START)
    if isinstance(start_val, datetime):
        start_val = dt_util.as_local(start_val).date()
    start_time_val: time | None = call.data.get(ATTR_START_TIME)
    start_time = start_time_val.strftime("%H:%M") if start_time_val is not None else None

    recurrence_set: list[str] | None = None
    if ATTR_RECURRENCE_SET in call.data:
        raw_rules: list[str] = call.data[ATTR_RECURRENCE_SET]
        if not raw_rules:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="invalid_recurrence_rule",
            )
        recurrence_set = []
        for rule in raw_rules:
            stripped_rule = rule.strip()
            if not stripped_rule:
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="invalid_recurrence_rule",
                )
            recurrence_set.append(stripped_rule)

    attrs: dict[str, Any] = {}
    for key in (ATTR_REWARD_POINTS, ATTR_EMOJI_ICON, ATTR_ROUTINE):
        if key in call.data:
            attrs[key] = call.data[key]

    created = await _async_call(
        "create_chore_failed",
        coordinator.client.create_chores(
            frame_id,
            summary,
            category_ids,
            start=start_val,
            start_time=start_time,
            recurring=call.data.get(ATTR_RECURRING),
            recurrence_set=recurrence_set,
            **attrs,
        ),
    )
    # Rely on refresh rather than splicing unconditionally so future-dated
    # chores do not violate FrameData.chores's current-window invariant.
    await coordinator.async_request_refresh()
    if not call.return_response:
        return None
    chores_out: list[JsonValueType] = [_serialize_chore(chore) for chore in created]
    return {"chores": chores_out}


async def _async_handle_search_chores(hass: HomeAssistant, call: ServiceCall) -> ServiceResponse:
    """Search chores on a Skylight frame by text."""
    device_id: str = call.data[ATTR_DEVICE_ID]
    query: str = call.data[ATTR_QUERY].strip()
    if not query:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="empty_search_query",
        )
    coordinator, frame_id = _resolve_frame(hass, device_id)
    matches = await _async_call(
        "search_chores_failed",
        coordinator.client.search_chores(frame_id, query),
    )
    chores_out: list[JsonValueType] = [_serialize_chore(chore) for chore in matches]
    return {"chores": chores_out}


async def _async_handle_get_task_notification_settings(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Return task notification settings for a Skylight frame."""
    device_id: str = call.data[ATTR_DEVICE_ID]
    coordinator, frame_id = _resolve_frame(hass, device_id)
    settings: JsonValueType = await _async_call(
        "get_task_notification_settings_failed",
        coordinator.client.get_task_notification_settings(frame_id),
    )
    return {"settings": {} if settings is None else settings}


async def _async_handle_update_task_notification_settings(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Update task notification settings for a Skylight frame."""
    device_id: str = call.data[ATTR_DEVICE_ID]
    settings_in = _validate_kwargs_dict(call.data[ATTR_SETTINGS])
    coordinator, frame_id = _resolve_frame(hass, device_id)
    updated: JsonValueType = await _async_call(
        "update_task_notification_settings_failed",
        coordinator.client.update_task_notification_settings(frame_id, **settings_in),
    )
    if not call.return_response:
        return None
    return {"settings": {} if updated is None else updated}


def _serialize_reward(reward: Reward) -> dict[str, JsonValueType]:
    """Serialize a Reward for an action response."""
    return {
        "id": reward.id,
        "name": reward.name or "",
        "description": reward.description,
        "emoji_icon": reward.emoji_icon,
        "point_value": reward.point_value,
        "redeemed_at": reward.redeemed_at.isoformat() if reward.redeemed_at else None,
        "respawn_on_redemption": reward.respawn_on_redemption,
        "category_id": reward.category_id,
    }


async def _async_handle_create_rewards(hass: HomeAssistant, call: ServiceCall) -> ServiceResponse:
    """Create a reward for one or more family profiles."""
    device_id: str = call.data[ATTR_DEVICE_ID]
    name: str = call.data[ATTR_NAME].strip()
    if not name:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="empty_reward_name",
        )
    point_value: int = call.data[ATTR_POINT_VALUE]
    coordinator, frame_id = _resolve_frame(hass, device_id)
    category_ids = _resolve_profile_ids(coordinator, frame_id, call.data[ATTR_PROFILES])

    attrs: dict[str, Any] = {}
    for key in (ATTR_DESCRIPTION, ATTR_EMOJI_ICON, ATTR_RESPAWN_ON_REDEMPTION):
        if key in call.data:
            attrs[key] = call.data[key]

    created = await _async_call(
        "create_rewards_failed",
        coordinator.client.create_rewards(frame_id, name, point_value, category_ids, **attrs),
    )
    frame_data = coordinator.data.get(frame_id)
    if frame_data is not None and created:
        created_ids = {reward.id for reward in created}
        deduped = [existing for existing in frame_data.rewards if existing.id not in created_ids]
        data = dict(coordinator.data)
        data[frame_id] = replace(frame_data, rewards=[*deduped, *created])
        coordinator.async_set_updated_data(data)
    await coordinator.async_request_refresh()
    if not call.return_response:
        return None
    rewards_out: list[JsonValueType] = [_serialize_reward(reward) for reward in created]
    return {"rewards": rewards_out}


async def _async_handle_delete_reward(hass: HomeAssistant, call: ServiceCall) -> None:
    """Delete a reward from a Skylight frame."""
    device_id: str = call.data[ATTR_DEVICE_ID]
    reward_id: str = call.data[ATTR_REWARD_ID].strip()
    if not reward_id:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="empty_reward_id",
        )
    coordinator, frame_id = _resolve_frame(hass, device_id)
    await _async_call(
        "delete_reward_failed",
        coordinator.client.delete_reward(frame_id, reward_id),
    )
    frame_data = coordinator.data.get(frame_id)
    if frame_data is not None:
        remaining = [existing for existing in frame_data.rewards if existing.id != reward_id]
        if len(remaining) != len(frame_data.rewards):
            data = dict(coordinator.data)
            data[frame_id] = replace(frame_data, rewards=remaining)
            coordinator.async_set_updated_data(data)
    await coordinator.async_request_refresh()


async def _async_handle_unredeem_reward(hass: HomeAssistant, call: ServiceCall) -> None:
    """Undo a reward redemption on a Skylight frame."""
    device_id: str = call.data[ATTR_DEVICE_ID]
    reward_id: str = call.data[ATTR_REWARD_ID].strip()
    if not reward_id:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="empty_reward_id",
        )
    coordinator, frame_id = _resolve_frame(hass, device_id)
    await _async_call(
        "unredeem_reward_failed",
        coordinator.client.unredeem_reward(frame_id, reward_id),
    )
    await coordinator.async_request_refresh()


def _serialize_calendar_event(event: CalendarEvent) -> dict[str, JsonValueType]:
    """Serialize a CalendarEvent for an action response."""
    return {
        "id": event.id,
        "summary": event.summary or "",
        "description": event.description,
        "starts_at": event.starts_at.isoformat() if event.starts_at else None,
        "ends_at": event.ends_at.isoformat() if event.ends_at else None,
        "all_day": event.all_day,
        "timezone": event.timezone,
        "location": event.location,
        "kind": event.kind,
        "status": event.status,
        "calendar_id": event.calendar_id,
        "master_event_id": event.master_event_id,
        "recurring": event.recurring,
        "rrule": list(event.rrule),
        "countdown_enabled": event.countdown_enabled,
        "editable": event.editable,
        "category_id": event.category_id,
        "category_ids": list(event.category_ids),
        "calendar_account_id": event.calendar_account_id,
    }


def _serialize_source_calendar(calendar: SourceCalendar) -> dict[str, JsonValueType]:
    """Serialize a SourceCalendar for an action response."""
    return {
        "id": calendar.id,
        "label": calendar.label or "",
        "kind": calendar.kind,
        "role": calendar.role,
        "source_id": calendar.source_id,
        "editable": calendar.editable,
        "default_for_new_events": calendar.default_for_new_events,
        "calendar_account_id": calendar.calendar_account_id,
    }


async def _async_handle_search_calendar_events(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Search calendar events on a Skylight frame by text."""
    device_id: str = call.data[ATTR_DEVICE_ID]
    query: str = call.data[ATTR_QUERY].strip()
    if not query:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="empty_search_query",
        )
    coordinator, frame_id = _resolve_frame(hass, device_id)
    events = await _async_call(
        "search_calendar_events_failed",
        coordinator.client.search_calendar_events(frame_id, query),
    )
    events_out: list[JsonValueType] = [_serialize_calendar_event(event) for event in events]
    return {"events": events_out}


async def _async_handle_get_source_calendars(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """List external calendars synced to a Skylight frame."""
    device_id: str = call.data[ATTR_DEVICE_ID]
    coordinator, frame_id = _resolve_frame(hass, device_id)
    calendars = await _async_call(
        "get_source_calendars_failed",
        coordinator.client.get_source_calendars(frame_id),
    )
    rows: list[JsonValueType] = [_serialize_source_calendar(cal) for cal in calendars]
    return {"source_calendars": rows}


async def _async_handle_update_source_calendar(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Update settings on a synced source calendar."""
    device_id: str = call.data[ATTR_DEVICE_ID]
    calendar_id: str = call.data[ATTR_CALENDAR_ID].strip()
    if not calendar_id:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="empty_calendar_id",
        )
    fields = _validate_kwargs_dict(
        call.data[ATTR_FIELDS],
        reserved=frozenset({"self", "frame_id", "calendar_id"}),
    )
    coordinator, frame_id = _resolve_frame(hass, device_id)
    updated = await _async_call(
        "update_source_calendar_failed",
        coordinator.client.update_source_calendar(frame_id, calendar_id, **fields),
    )
    await coordinator.async_request_refresh()
    if not call.return_response:
        return None
    return {"source_calendar": _serialize_source_calendar(updated)}


async def _async_handle_delete_source_calendar(hass: HomeAssistant, call: ServiceCall) -> None:
    """Remove a synced source calendar from a Skylight frame."""
    device_id: str = call.data[ATTR_DEVICE_ID]
    calendar_id: str = call.data[ATTR_CALENDAR_ID].strip()
    if not calendar_id:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="empty_calendar_id",
        )
    coordinator, frame_id = _resolve_frame(hass, device_id)
    await _async_call(
        "delete_source_calendar_failed",
        coordinator.client.delete_source_calendar(frame_id, calendar_id),
    )
    await coordinator.async_request_refresh()


async def _async_handle_get_calendar_accounts(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """List connected calendar accounts (Google, Apple, WebCal) on a frame."""
    device_id: str = call.data[ATTR_DEVICE_ID]
    coordinator, frame_id = _resolve_frame(hass, device_id)
    accounts: JsonValueType = await _async_call(
        "get_calendar_accounts_failed",
        coordinator.client.get_calendar_accounts(frame_id),
    )
    return {"calendar_accounts": {} if accounts is None else accounts}


_ALLOWED_WEBCAL_SCHEMES = frozenset({"http", "https", "webcal", "webcals"})
_MIN_PRINTABLE_ASCII = 32


def _validate_webcal_url(raw_url: str) -> str:
    """Validate and normalize a WebCal/iCal feed URL."""
    url = raw_url.strip()
    if not url or any(ch.isspace() or ord(ch) < _MIN_PRINTABLE_ASCII for ch in url):
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="invalid_webcal_url",
            translation_placeholders={"url": url},
        )
    try:
        parsed = urlsplit(url)
        _ = parsed.port
    except ValueError as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="invalid_webcal_url",
            translation_placeholders={"url": url},
        ) from err
    if parsed.scheme.lower() not in _ALLOWED_WEBCAL_SCHEMES or not parsed.hostname:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="invalid_webcal_url",
            translation_placeholders={"url": url},
        )
    return url


async def _async_handle_add_webcal(hass: HomeAssistant, call: ServiceCall) -> ServiceResponse:
    """Subscribe a Skylight frame to a WebCal/iCal URL."""
    device_id: str = call.data[ATTR_DEVICE_ID]
    url = _validate_webcal_url(call.data[ATTR_URL])
    extra: dict[str, Any] = {}
    if call.data.get(ATTR_FIELDS):
        extra = _validate_kwargs_dict(
            call.data[ATTR_FIELDS],
            reserved=frozenset({"self", "frame_id", "url"}),
        )
    coordinator, frame_id = _resolve_frame(hass, device_id)
    created: JsonValueType = await _async_call(
        "add_webcal_failed",
        coordinator.client.add_webcal(frame_id, url, **extra),
    )
    await coordinator.async_request_refresh()
    if not call.return_response:
        return None
    return {"webcal": {} if created is None else created}


async def _async_handle_get_event_notification_settings(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Return event notification settings for a Skylight frame."""
    device_id: str = call.data[ATTR_DEVICE_ID]
    coordinator, frame_id = _resolve_frame(hass, device_id)
    settings: JsonValueType = await _async_call(
        "get_event_notification_settings_failed",
        coordinator.client.get_event_notification_settings(frame_id),
    )
    return {"settings": {} if settings is None else settings}


async def _async_handle_update_event_notification_settings(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Update event notification settings for a Skylight frame."""
    device_id: str = call.data[ATTR_DEVICE_ID]
    settings_in = _validate_kwargs_dict(call.data[ATTR_SETTINGS])
    coordinator, frame_id = _resolve_frame(hass, device_id)
    updated: JsonValueType = await _async_call(
        "update_event_notification_settings_failed",
        coordinator.client.update_event_notification_settings(frame_id, **settings_in),
    )
    if not call.return_response:
        return None
    return {"settings": {} if updated is None else updated}


def _resolve_account(
    hass: HomeAssistant, config_entry_id: str | None = None
) -> SkylightDataUpdateCoordinator:
    """Resolve an optional Skylight config entry id to its loaded coordinator."""
    if config_entry_id is not None:
        entry_id = config_entry_id.strip()
        entry: SkylightConfigEntry | None = (
            hass.config_entries.async_get_entry(entry_id) if entry_id else None
        )
        if entry is None or entry.domain != DOMAIN:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="not_a_skylight_account",
                translation_placeholders={"config_entry_id": entry_id},
            )
        if entry.state is not ConfigEntryState.LOADED:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="account_not_loaded",
                translation_placeholders={"config_entry_id": entry_id},
            )
        return entry.runtime_data

    loaded: list[SkylightConfigEntry] = [
        entry
        for entry in hass.config_entries.async_entries(DOMAIN)
        if entry.state is ConfigEntryState.LOADED
    ]
    if not loaded:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="no_account_loaded",
        )
    if len(loaded) > 1:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="ambiguous_account",
        )
    return loaded[0].runtime_data


def _serialize_category(category: Category) -> dict[str, JsonValueType]:
    """Serialize a Category (family profile) for an action response."""
    return {
        "id": category.id,
        "label": category.label or "",
        "color": category.color,
        "selected_for_chore_chart": category.selected_for_chore_chart,
        "linked_to_profile": category.linked_to_profile,
        "profile_picture_url": profile_picture_url(category),
        "avatar_id": category.avatar_id,
    }


def _serialize_frame(frame: Frame) -> dict[str, JsonValueType]:
    """Serialize a Frame summary for an action response."""
    return {
        "id": frame.id,
        "name": frame.name,
        "household_name": frame.household_name,
        "timezone": frame.timezone,
        "access": frame.access,
        "plus": frame.plus,
        "activated": frame.activated,
        "hardware_model": frame.hardware_model,
    }


async def _async_handle_create_category(hass: HomeAssistant, call: ServiceCall) -> ServiceResponse:
    """Create a family member profile (category) on a Skylight frame."""
    device_id: str = call.data[ATTR_DEVICE_ID]
    label: str = call.data[ATTR_LABEL].strip()
    if not label:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="empty_profile_label",
        )
    color: str = call.data[ATTR_COLOR].strip()
    if not color:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="empty_profile_color",
        )
    extra: dict[str, Any] = {}
    if call.data.get(ATTR_FIELDS):
        extra = _validate_kwargs_dict(
            call.data[ATTR_FIELDS],
            reserved=frozenset({"self", "frame_id", "label", "color"}),
        )
    coordinator, frame_id = _resolve_frame(hass, device_id)
    created = await _async_call(
        "create_category_failed",
        coordinator.client.create_category(frame_id, label, color, **extra),
    )
    await coordinator.async_request_refresh()
    if not call.return_response:
        return None
    return {"category": _serialize_category(created)}


async def _async_handle_update_category(hass: HomeAssistant, call: ServiceCall) -> ServiceResponse:
    """Update a family member profile (category) on a Skylight frame."""
    device_id: str = call.data[ATTR_DEVICE_ID]
    category_id: str = call.data[ATTR_CATEGORY_ID].strip()
    if not category_id:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="empty_category_id",
        )
    fields = _validate_kwargs_dict(
        call.data[ATTR_FIELDS],
        reserved=frozenset({"self", "frame_id", "category_id"}),
    )
    coordinator, frame_id = _resolve_frame(hass, device_id)
    updated = await _async_call(
        "update_category_failed",
        coordinator.client.update_category(frame_id, category_id, **fields),
    )
    await coordinator.async_request_refresh()
    if not call.return_response:
        return None
    return {"category": _serialize_category(updated)}


async def _async_handle_delete_category(hass: HomeAssistant, call: ServiceCall) -> None:
    """Delete a family member profile (category) from a Skylight frame."""
    device_id: str = call.data[ATTR_DEVICE_ID]
    category_id: str = call.data[ATTR_CATEGORY_ID].strip()
    if not category_id:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="empty_category_id",
        )
    coordinator, frame_id = _resolve_frame(hass, device_id)
    await _async_call(
        "delete_category_failed",
        coordinator.client.delete_category(frame_id, category_id),
    )
    await coordinator.async_request_refresh()


async def _async_handle_get_household_config(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Return the household configuration for a Skylight frame."""
    coordinator, frame_id = _resolve_frame(hass, call.data[ATTR_DEVICE_ID])
    config: JsonValueType = await _async_call(
        "get_household_config_failed",
        coordinator.client.get_household_config(frame_id),
    )
    return {"config": {} if config is None else config}


async def _async_handle_update_household_config(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Update the household configuration for a Skylight frame."""
    fields = _validate_kwargs_dict(call.data[ATTR_FIELDS])
    coordinator, frame_id = _resolve_frame(hass, call.data[ATTR_DEVICE_ID])
    updated: JsonValueType = await _async_call(
        "update_household_config_failed",
        coordinator.client.update_household_config(frame_id, **fields),
    )
    await coordinator.async_request_refresh()
    if not call.return_response:
        return None
    return {"config": {} if updated is None else updated}


async def _async_handle_get_frame_users(hass: HomeAssistant, call: ServiceCall) -> ServiceResponse:
    """List users who have access to a Skylight frame."""
    coordinator, frame_id = _resolve_frame(hass, call.data[ATTR_DEVICE_ID])
    users: JsonValueType = await _async_call(
        "get_frame_users_failed",
        coordinator.client.get_frame_users(frame_id),
    )
    return {"users": {} if users is None else users}


async def _async_handle_rename_frame(hass: HomeAssistant, call: ServiceCall) -> ServiceResponse:
    """Rename a Skylight frame (only supported on frames without an activated display)."""
    name: str = call.data[ATTR_NAME].strip()
    if not name:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="empty_frame_name",
        )
    coordinator, frame_id = _resolve_frame(hass, call.data[ATTR_DEVICE_ID])
    renamed: JsonValueType = await _async_call(
        "rename_frame_failed",
        coordinator.client.rename_frame(frame_id, name),
    )
    frame_data = coordinator.data.get(frame_id)
    if frame_data is not None:
        data = dict(coordinator.data)
        data[frame_id] = replace(frame_data, frame=replace(frame_data.frame, name=name))
        coordinator.async_set_updated_data(data)
    device_registry = dr.async_get(hass)
    frame_device = device_registry.async_get_device_by_identifier(
        (DOMAIN, frame_id), coordinator.config_entry.entry_id
    )
    if frame_device is not None:
        device_registry.async_update_device(frame_device.id, name=name)
    await coordinator.async_request_refresh()
    if not call.return_response:
        return None
    return {"frame": {} if renamed is None else renamed}


async def _async_handle_get_calendar_frames(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """List frames whose calendar the account can view."""
    coordinator = _resolve_account(hass, call.data.get(ATTR_CONFIG_ENTRY_ID))
    frames = await _async_call(
        "get_calendar_frames_failed",
        coordinator.client.get_calendar_frames(),
    )
    rows: list[JsonValueType] = [_serialize_frame(frame) for frame in frames]
    return {"frames": rows}


async def _async_handle_get_photo_frames(hass: HomeAssistant, call: ServiceCall) -> ServiceResponse:
    """List frames whose photos the account can view."""
    coordinator = _resolve_account(hass, call.data.get(ATTR_CONFIG_ENTRY_ID))
    frames = await _async_call(
        "get_photo_frames_failed",
        coordinator.client.get_photo_frames(),
    )
    rows: list[JsonValueType] = [_serialize_frame(frame) for frame in frames]
    return {"frames": rows}


async def _async_handle_get_plus_access(hass: HomeAssistant, call: ServiceCall) -> ServiceResponse:
    """Return Skylight Plus subscription details for the account."""
    coordinator = _resolve_account(hass, call.data.get(ATTR_CONFIG_ENTRY_ID))
    result: JsonValueType = await _async_call(
        "get_plus_access_failed",
        coordinator.client.get_plus_access(),
    )
    return {"plus_access": {} if result is None else result}


async def _async_handle_get_activities(hass: HomeAssistant, call: ServiceCall) -> ServiceResponse:
    """Return the account's activity feed."""
    coordinator = _resolve_account(hass, call.data.get(ATTR_CONFIG_ENTRY_ID))
    result: JsonValueType = await _async_call(
        "get_activities_failed",
        coordinator.client.get_activities(),
    )
    return {"activities": {} if result is None else result}


async def _async_handle_get_colors(hass: HomeAssistant, call: ServiceCall) -> ServiceResponse:
    """Return valid colors for Skylight profiles and lists."""
    coordinator = _resolve_account(hass, call.data.get(ATTR_CONFIG_ENTRY_ID))
    result: JsonValueType = await _async_call(
        "get_colors_failed",
        coordinator.client.get_colors(),
    )
    return {"colors": {} if result is None else result}


async def _async_handle_get_avatars(hass: HomeAssistant, call: ServiceCall) -> ServiceResponse:
    """Return available Skylight profile avatars."""
    coordinator = _resolve_account(hass, call.data.get(ATTR_CONFIG_ENTRY_ID))
    result: JsonValueType = await _async_call(
        "get_avatars_failed",
        coordinator.client.get_avatars(),
    )
    return {"avatars": {} if result is None else result}


async def _async_handle_update_user(hass: HomeAssistant, call: ServiceCall) -> ServiceResponse:
    """Update fields on the logged-in Skylight user."""
    fields = _validate_kwargs_dict(call.data[ATTR_FIELDS], reserved=frozenset({"self"}))
    coordinator = _resolve_account(hass, call.data.get(ATTR_CONFIG_ENTRY_ID))
    result: JsonValueType = await _async_call(
        "update_user_failed",
        coordinator.client.update_user(**fields),
    )
    if not call.return_response:
        return None
    return {"user": {} if result is None else result}


async def _async_handle_update_user_profile(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Update profile fields on the logged-in Skylight user."""
    fields = _validate_kwargs_dict(call.data[ATTR_FIELDS], reserved=frozenset({"self"}))
    coordinator = _resolve_account(hass, call.data.get(ATTR_CONFIG_ENTRY_ID))
    result: JsonValueType = await _async_call(
        "update_user_profile_failed",
        coordinator.client.update_user_profile(**fields),
    )
    if not call.return_response:
        return None
    return {"profile": {} if result is None else result}


async def _async_handle_set_push_notifications(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Enable or disable Skylight push notifications."""
    coordinator = _resolve_account(hass, call.data.get(ATTR_CONFIG_ENTRY_ID))
    result: JsonValueType = await _async_call(
        "set_push_notifications_failed",
        coordinator.client.set_push_notifications(call.data[ATTR_ENABLED]),
    )
    if not call.return_response:
        return None
    return {"result": {} if result is None else result}


async def _async_handle_set_marketing_emails(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Enable or disable Skylight marketing emails."""
    coordinator = _resolve_account(hass, call.data.get(ATTR_CONFIG_ENTRY_ID))
    result: JsonValueType = await _async_call(
        "set_marketing_emails_failed",
        coordinator.client.set_marketing_emails(call.data[ATTR_ENABLED]),
    )
    if not call.return_response:
        return None
    return {"result": {} if result is None else result}


async def _async_handle_get_reminder_profile(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Return the account's reminder settings."""
    coordinator = _resolve_account(hass, call.data.get(ATTR_CONFIG_ENTRY_ID))
    result: JsonValueType = await _async_call(
        "get_reminder_profile_failed",
        coordinator.client.get_reminder_profile(),
    )
    return {"reminder_profile": {} if result is None else result}


async def _async_handle_update_reminder_profile(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Update the account's reminder settings."""
    fields = _validate_kwargs_dict(call.data[ATTR_FIELDS], reserved=frozenset({"self"}))
    coordinator = _resolve_account(hass, call.data.get(ATTR_CONFIG_ENTRY_ID))
    result: JsonValueType = await _async_call(
        "update_reminder_profile_failed",
        coordinator.client.update_reminder_profile(**fields),
    )
    if not call.return_response:
        return None
    return {"reminder_profile": {} if result is None else result}


_SERVICE_SPECS: tuple[
    tuple[
        str,
        Callable[[HomeAssistant, ServiceCall], Coroutine[Any, Any, ServiceResponse | None]],
        probatio.Schema,
        SupportsResponse,
    ],
    ...,
] = (
    (
        SERVICE_RENAME_DEVICE,
        _async_handle_rename_device,
        _RENAME_DEVICE_SCHEMA,
        SupportsResponse.NONE,
    ),
    (
        SERVICE_DELETE_DEVICE,
        _async_handle_delete_device,
        _DELETE_DEVICE_SCHEMA,
        SupportsResponse.NONE,
    ),
    (
        SERVICE_GET_COUNTDOWNS,
        _async_handle_get_countdowns,
        _FRAME_DEVICE_SCHEMA,
        SupportsResponse.ONLY,
    ),
    (
        SERVICE_GET_MEAL_CATEGORIES,
        _async_handle_get_meal_categories,
        _FRAME_DEVICE_SCHEMA,
        SupportsResponse.ONLY,
    ),
    (
        SERVICE_GET_MEAL_SITTINGS,
        _async_handle_get_meal_sittings,
        _GET_MEAL_SITTINGS_SCHEMA,
        SupportsResponse.ONLY,
    ),
    (
        SERVICE_CREATE_RECIPE,
        _async_handle_create_recipe,
        _CREATE_RECIPE_SCHEMA,
        SupportsResponse.OPTIONAL,
    ),
    (
        SERVICE_GET_MESSAGES,
        _async_handle_get_messages,
        _GET_MESSAGES_SCHEMA,
        SupportsResponse.ONLY,
    ),
    (
        SERVICE_UPDATE_MESSAGE_CAPTION,
        _async_handle_update_message_caption,
        _UPDATE_MESSAGE_CAPTION_SCHEMA,
        SupportsResponse.NONE,
    ),
    (
        SERVICE_DELETE_MESSAGE,
        _async_handle_delete_message,
        _DELETE_MESSAGE_SCHEMA,
        SupportsResponse.NONE,
    ),
    (
        SERVICE_GET_ALBUMS,
        _async_handle_get_albums,
        _FRAME_DEVICE_SCHEMA,
        SupportsResponse.ONLY,
    ),
    (
        SERVICE_CREATE_ALBUM,
        _async_handle_create_album,
        _CREATE_ALBUM_SCHEMA,
        SupportsResponse.OPTIONAL,
    ),
    (
        SERVICE_DELETE_ALBUM,
        _async_handle_delete_album,
        _DELETE_ALBUM_SCHEMA,
        SupportsResponse.NONE,
    ),
    (
        SERVICE_CREATE_LIST,
        _async_handle_create_list,
        _CREATE_LIST_SCHEMA,
        SupportsResponse.OPTIONAL,
    ),
    (
        SERVICE_UPDATE_LIST,
        _async_handle_update_list,
        _UPDATE_LIST_SCHEMA,
        SupportsResponse.OPTIONAL,
    ),
    (
        SERVICE_DELETE_LIST,
        _async_handle_delete_list,
        _DELETE_LIST_SCHEMA,
        SupportsResponse.NONE,
    ),
    (
        SERVICE_MOVE_LIST_ITEMS_TO_SECTION,
        _async_handle_move_list_items_to_section,
        _MOVE_LIST_ITEMS_TO_SECTION_SCHEMA,
        SupportsResponse.NONE,
    ),
    (
        SERVICE_CREATE_CHORES,
        _async_handle_create_chores,
        _CREATE_CHORES_SCHEMA,
        SupportsResponse.OPTIONAL,
    ),
    (
        SERVICE_SEARCH_CHORES,
        _async_handle_search_chores,
        _SEARCH_SCHEMA,
        SupportsResponse.ONLY,
    ),
    (
        SERVICE_GET_TASK_NOTIFICATION_SETTINGS,
        _async_handle_get_task_notification_settings,
        _FRAME_DEVICE_SCHEMA,
        SupportsResponse.ONLY,
    ),
    (
        SERVICE_UPDATE_TASK_NOTIFICATION_SETTINGS,
        _async_handle_update_task_notification_settings,
        _UPDATE_SETTINGS_SCHEMA,
        SupportsResponse.OPTIONAL,
    ),
    (
        SERVICE_CREATE_REWARDS,
        _async_handle_create_rewards,
        _CREATE_REWARDS_SCHEMA,
        SupportsResponse.OPTIONAL,
    ),
    (
        SERVICE_DELETE_REWARD,
        _async_handle_delete_reward,
        _REWARD_ID_SCHEMA,
        SupportsResponse.NONE,
    ),
    (
        SERVICE_UNREDEEM_REWARD,
        _async_handle_unredeem_reward,
        _REWARD_ID_SCHEMA,
        SupportsResponse.NONE,
    ),
    (
        SERVICE_SEARCH_CALENDAR_EVENTS,
        _async_handle_search_calendar_events,
        _SEARCH_SCHEMA,
        SupportsResponse.ONLY,
    ),
    (
        SERVICE_GET_SOURCE_CALENDARS,
        _async_handle_get_source_calendars,
        _FRAME_DEVICE_SCHEMA,
        SupportsResponse.ONLY,
    ),
    (
        SERVICE_UPDATE_SOURCE_CALENDAR,
        _async_handle_update_source_calendar,
        _UPDATE_SOURCE_CALENDAR_SCHEMA,
        SupportsResponse.OPTIONAL,
    ),
    (
        SERVICE_DELETE_SOURCE_CALENDAR,
        _async_handle_delete_source_calendar,
        _DELETE_SOURCE_CALENDAR_SCHEMA,
        SupportsResponse.NONE,
    ),
    (
        SERVICE_GET_CALENDAR_ACCOUNTS,
        _async_handle_get_calendar_accounts,
        _FRAME_DEVICE_SCHEMA,
        SupportsResponse.ONLY,
    ),
    (
        SERVICE_ADD_WEBCAL,
        _async_handle_add_webcal,
        _ADD_WEBCAL_SCHEMA,
        SupportsResponse.OPTIONAL,
    ),
    (
        SERVICE_GET_EVENT_NOTIFICATION_SETTINGS,
        _async_handle_get_event_notification_settings,
        _FRAME_DEVICE_SCHEMA,
        SupportsResponse.ONLY,
    ),
    (
        SERVICE_UPDATE_EVENT_NOTIFICATION_SETTINGS,
        _async_handle_update_event_notification_settings,
        _UPDATE_SETTINGS_SCHEMA,
        SupportsResponse.OPTIONAL,
    ),
    (
        SERVICE_CREATE_CATEGORY,
        _async_handle_create_category,
        _CREATE_CATEGORY_SCHEMA,
        SupportsResponse.OPTIONAL,
    ),
    (
        SERVICE_UPDATE_CATEGORY,
        _async_handle_update_category,
        _UPDATE_CATEGORY_SCHEMA,
        SupportsResponse.OPTIONAL,
    ),
    (
        SERVICE_DELETE_CATEGORY,
        _async_handle_delete_category,
        _DELETE_CATEGORY_SCHEMA,
        SupportsResponse.NONE,
    ),
    (
        SERVICE_GET_HOUSEHOLD_CONFIG,
        _async_handle_get_household_config,
        _FRAME_DEVICE_SCHEMA,
        SupportsResponse.ONLY,
    ),
    (
        SERVICE_UPDATE_HOUSEHOLD_CONFIG,
        _async_handle_update_household_config,
        _FRAME_FIELDS_SCHEMA,
        SupportsResponse.OPTIONAL,
    ),
    (
        SERVICE_GET_FRAME_USERS,
        _async_handle_get_frame_users,
        _FRAME_DEVICE_SCHEMA,
        SupportsResponse.ONLY,
    ),
    (
        SERVICE_RENAME_FRAME,
        _async_handle_rename_frame,
        _RENAME_FRAME_SCHEMA,
        SupportsResponse.OPTIONAL,
    ),
    (
        SERVICE_GET_CALENDAR_FRAMES,
        _async_handle_get_calendar_frames,
        _ACCOUNT_SCHEMA,
        SupportsResponse.ONLY,
    ),
    (
        SERVICE_GET_PHOTO_FRAMES,
        _async_handle_get_photo_frames,
        _ACCOUNT_SCHEMA,
        SupportsResponse.ONLY,
    ),
    (
        SERVICE_GET_PLUS_ACCESS,
        _async_handle_get_plus_access,
        _ACCOUNT_SCHEMA,
        SupportsResponse.ONLY,
    ),
    (
        SERVICE_GET_ACTIVITIES,
        _async_handle_get_activities,
        _ACCOUNT_SCHEMA,
        SupportsResponse.ONLY,
    ),
    (
        SERVICE_GET_COLORS,
        _async_handle_get_colors,
        _ACCOUNT_SCHEMA,
        SupportsResponse.ONLY,
    ),
    (
        SERVICE_GET_AVATARS,
        _async_handle_get_avatars,
        _ACCOUNT_SCHEMA,
        SupportsResponse.ONLY,
    ),
    (
        SERVICE_UPDATE_USER,
        _async_handle_update_user,
        _ACCOUNT_FIELDS_SCHEMA,
        SupportsResponse.OPTIONAL,
    ),
    (
        SERVICE_UPDATE_USER_PROFILE,
        _async_handle_update_user_profile,
        _ACCOUNT_FIELDS_SCHEMA,
        SupportsResponse.OPTIONAL,
    ),
    (
        SERVICE_SET_PUSH_NOTIFICATIONS,
        _async_handle_set_push_notifications,
        _ACCOUNT_TOGGLE_SCHEMA,
        SupportsResponse.OPTIONAL,
    ),
    (
        SERVICE_SET_MARKETING_EMAILS,
        _async_handle_set_marketing_emails,
        _ACCOUNT_TOGGLE_SCHEMA,
        SupportsResponse.OPTIONAL,
    ),
    (
        SERVICE_GET_REMINDER_PROFILE,
        _async_handle_get_reminder_profile,
        _ACCOUNT_SCHEMA,
        SupportsResponse.ONLY,
    ),
    (
        SERVICE_UPDATE_REMINDER_PROFILE,
        _async_handle_update_reminder_profile,
        _ACCOUNT_FIELDS_SCHEMA,
        SupportsResponse.OPTIONAL,
    ),
)


def _make_handler(
    hass: HomeAssistant,
    handler: Callable[[HomeAssistant, ServiceCall], Coroutine[Any, Any, ServiceResponse | None]],
) -> Callable[[ServiceCall], Coroutine[Any, Any, ServiceResponse | None]]:
    """Bind `hass` to a domain service handler."""

    async def _wrapped(call: ServiceCall) -> ServiceResponse | None:
        return await handler(hass, call)

    return _wrapped


def async_register_services(hass: HomeAssistant) -> None:
    """Register domain-level Skylight actions once."""
    for name, handler, schema, supports_response in _SERVICE_SPECS:
        if not hass.services.has_service(DOMAIN, name):
            hass.services.async_register(
                DOMAIN,
                name,
                _make_handler(hass, handler),
                schema=schema,
                supports_response=supports_response,
            )
