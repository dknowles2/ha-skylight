"""Tests for multi-profile chore creation, chore search, and task notification settings."""

from __future__ import annotations

from datetime import UTC, date, datetime
from unittest.mock import AsyncMock

import probatio
import pytest
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
from pyskylight.exceptions import ApiError
from pyskylight.models import Chore
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.skylight.const import (
    ATTR_DEVICE_ID,
    ATTR_EMOJI_ICON,
    ATTR_PROFILES,
    ATTR_QUERY,
    ATTR_RECURRENCE_SET,
    ATTR_RECURRING,
    ATTR_REWARD_POINTS,
    ATTR_ROUTINE,
    ATTR_SETTINGS,
    ATTR_START,
    ATTR_START_TIME,
    ATTR_SUMMARY,
    DOMAIN,
    SERVICE_CREATE_CHORES,
    SERVICE_GET_TASK_NOTIFICATION_SETTINGS,
    SERVICE_SEARCH_CHORES,
    SERVICE_UPDATE_TASK_NOTIFICATION_SETTINGS,
)

from .conftest import (
    BUCKET_CATEGORY_ID,
    CATEGORY_ID,
    DEVICE_ID,
    FRAME_ID,
    OTHER_CATEGORY_ID,
    SECOND_FRAME_ID,
    _chore,
    setup_integration,
)


async def test_create_chores_for_multiple_profiles(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """`create_chores` resolves profiles, serializes fields, and refreshes without future leak."""
    created = [
        Chore.from_resource(
            {
                "type": "chore",
                "id": "20-2026-08-20",
                "attributes": {
                    "group": "20",
                    "summary": "Clean room",
                    "status": "pending",
                    "start": "2026-08-20",
                    "start_time": "08:30",
                    "recurring": True,
                    "recurrence_set": ["RRULE:FREQ=DAILY"],
                    "reward_points": 5,
                    "emoji_icon": "🧹",
                    "routine": True,
                },
                "relationships": {"category": {"data": {"type": "category", "id": CATEGORY_ID}}},
            }
        ),
        _chore("21", "Clean room", OTHER_CATEGORY_ID, completed=False),
    ]
    mock_client.create_chores.return_value = created
    await setup_integration(hass, mock_config_entry)
    display_entry = device_registry.async_get_device_by_identifier(
        (DOMAIN, f"device_{DEVICE_ID}"), mock_config_entry.entry_id
    )
    assert display_entry is not None

    coordinator = mock_config_entry.runtime_data
    coordinator.async_request_refresh = AsyncMock()

    resp = await hass.services.async_call(
        DOMAIN,
        SERVICE_CREATE_CHORES,
        {
            ATTR_DEVICE_ID: display_entry.id,
            ATTR_SUMMARY: "  Clean room  ",
            ATTR_PROFILES: ["  alex ", OTHER_CATEGORY_ID, CATEGORY_ID],
            ATTR_START: datetime(2026, 8, 20, 15, 0, tzinfo=UTC),
            ATTR_START_TIME: "08:30:00",
            ATTR_RECURRING: True,
            ATTR_RECURRENCE_SET: " RRULE:FREQ=DAILY ",
            ATTR_REWARD_POINTS: 5,
            ATTR_EMOJI_ICON: "🧹",
            ATTR_ROUTINE: True,
        },
        blocking=True,
        return_response=True,
    )
    mock_client.create_chores.assert_awaited_once_with(
        FRAME_ID,
        "Clean room",
        [CATEGORY_ID, OTHER_CATEGORY_ID],
        start=date(2026, 8, 20),
        start_time="08:30",
        recurring=True,
        recurrence_set=["RRULE:FREQ=DAILY"],
        reward_points=5,
        emoji_icon="🧹",
        routine=True,
    )
    assert [c["chore_id"] for c in resp["chores"]] == ["20", "21"]
    assert resp["chores"][0]["recurrence_set"] == ["RRULE:FREQ=DAILY"]
    assert resp["chores"][0]["emoji_icon"] == "🧹"
    # Future chore is not spliced into FrameData.chores; refresh handles windowing.
    assert "20-2026-08-20" not in {c.id for c in coordinator.data[FRAME_ID].chores}
    coordinator.async_request_refresh.assert_awaited_once()

    # Scalar profile string, falsy optional fields (reward_points=0, routine=False), no response.
    mock_client.create_chores.reset_mock()
    no_resp = await hass.services.async_call(
        DOMAIN,
        SERVICE_CREATE_CHORES,
        {
            ATTR_DEVICE_ID: display_entry.id,
            ATTR_SUMMARY: "Sweep",
            ATTR_PROFILES: "Sam",
            ATTR_REWARD_POINTS: 0,
            ATTR_ROUTINE: False,
        },
        blocking=True,
        return_response=False,
    )
    assert no_resp is None
    mock_client.create_chores.assert_awaited_once_with(
        FRAME_ID,
        "Sweep",
        [OTHER_CATEGORY_ID],
        start=None,
        start_time=None,
        recurring=None,
        recurrence_set=None,
        reward_points=0,
        routine=False,
    )


async def test_create_chores_validation_and_api_errors(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """Schema validation, blank summary/rules, unknown profile, and API errors fail cleanly."""
    await setup_integration(hass, mock_config_entry)
    frame_entry = device_registry.async_get_device_by_identifier(
        (DOMAIN, FRAME_ID), mock_config_entry.entry_id
    )
    assert frame_entry is not None

    for bad_payload in (
        {ATTR_DEVICE_ID: frame_entry.id, ATTR_SUMMARY: "", ATTR_PROFILES: ["Alex"]},
        {ATTR_DEVICE_ID: frame_entry.id, ATTR_SUMMARY: "X", ATTR_PROFILES: []},
        {
            ATTR_DEVICE_ID: frame_entry.id,
            ATTR_SUMMARY: "X",
            ATTR_PROFILES: ["Alex"],
            ATTR_REWARD_POINTS: -1,
        },
    ):
        with pytest.raises(probatio.Invalid):
            await hass.services.async_call(
                DOMAIN, SERVICE_CREATE_CHORES, bad_payload, blocking=True
            )

    with pytest.raises(HomeAssistantError, match="chore name cannot be blank"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_CREATE_CHORES,
            {ATTR_DEVICE_ID: frame_entry.id, ATTR_SUMMARY: "   ", ATTR_PROFILES: ["Alex"]},
            blocking=True,
        )

    for bad_profile in ("   ", "Nobody", BUCKET_CATEGORY_ID):
        with pytest.raises(HomeAssistantError, match="No Skylight family profile matches"):
            await hass.services.async_call(
                DOMAIN,
                SERVICE_CREATE_CHORES,
                {
                    ATTR_DEVICE_ID: frame_entry.id,
                    ATTR_SUMMARY: "Sweep",
                    ATTR_PROFILES: [bad_profile],
                },
                blocking=True,
            )

    for bad_rules in (None, [], [""], ["   "]):
        with pytest.raises(HomeAssistantError, match="non-empty RRULE string"):
            await hass.services.async_call(
                DOMAIN,
                SERVICE_CREATE_CHORES,
                {
                    ATTR_DEVICE_ID: frame_entry.id,
                    ATTR_SUMMARY: "Sweep",
                    ATTR_PROFILES: ["Alex"],
                    ATTR_RECURRENCE_SET: bad_rules,
                },
                blocking=True,
            )

    mock_client.create_chores.assert_not_awaited()

    mock_client.create_chores.side_effect = ApiError(422, "bad")
    with pytest.raises(HomeAssistantError, match="Could not create the Skylight chore"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_CREATE_CHORES,
            {ATTR_DEVICE_ID: frame_entry.id, ATTR_SUMMARY: "Sweep", ATTR_PROFILES: ["Alex"]},
            blocking=True,
        )


async def test_search_chores_action(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
    chores: list[Chore],
) -> None:
    """`search_chores` strips query, handles start=None/empty, accepts display target."""
    undated = Chore.from_resource(
        {"type": "chore", "id": "u1", "attributes": {"group": "u1", "summary": "Undated"}}
    )
    mock_client.search_chores.return_value = [chores[0], undated]
    await setup_integration(hass, mock_config_entry)
    display_entry = device_registry.async_get_device_by_identifier(
        (DOMAIN, f"device_{DEVICE_ID}"), mock_config_entry.entry_id
    )
    assert display_entry is not None

    resp = await hass.services.async_call(
        DOMAIN,
        SERVICE_SEARCH_CHORES,
        {ATTR_DEVICE_ID: display_entry.id, ATTR_QUERY: "  Dishes  "},
        blocking=True,
        return_response=True,
    )
    mock_client.search_chores.assert_awaited_once_with(FRAME_ID, "Dishes")
    assert resp["chores"][0]["summary"] == "Dishes"
    assert resp["chores"][1]["start"] is None

    mock_client.search_chores.return_value = []
    assert await hass.services.async_call(
        DOMAIN,
        SERVICE_SEARCH_CHORES,
        {ATTR_DEVICE_ID: display_entry.id, ATTR_QUERY: "None"},
        blocking=True,
        return_response=True,
    ) == {"chores": []}

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_SEARCH_CHORES,
            {ATTR_DEVICE_ID: display_entry.id, ATTR_QUERY: "Dishes"},
            blocking=True,
            return_response=False,
        )

    with pytest.raises(probatio.Invalid):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_SEARCH_CHORES,
            {ATTR_DEVICE_ID: display_entry.id, ATTR_QUERY: ""},
            blocking=True,
            return_response=True,
        )

    with pytest.raises(HomeAssistantError, match="search query cannot be blank"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_SEARCH_CHORES,
            {ATTR_DEVICE_ID: display_entry.id, ATTR_QUERY: "   "},
            blocking=True,
            return_response=True,
        )

    mock_client.search_chores.side_effect = ApiError(500, "boom")
    with pytest.raises(HomeAssistantError, match="Could not search Skylight chores"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_SEARCH_CHORES,
            {ATTR_DEVICE_ID: display_entry.id, ATTR_QUERY: "Dishes"},
            blocking=True,
            return_response=True,
        )


async def test_task_notification_settings_actions_and_key_validation(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
    two_frames: list,
) -> None:
    """Task notification settings validate keys, isolate frames, and handle errors."""
    mock_client.get_frames.return_value = two_frames
    mock_client.get_task_notification_settings.side_effect = lambda fid: (
        {"enabled": True} if fid == FRAME_ID else None
    )
    mock_client.update_task_notification_settings.return_value = {"enabled": False}
    await setup_integration(hass, mock_config_entry)

    kitchen_display = device_registry.async_get_device_by_identifier(
        (DOMAIN, f"device_{DEVICE_ID}"), mock_config_entry.entry_id
    )
    playroom_frame = device_registry.async_get_device_by_identifier(
        (DOMAIN, SECOND_FRAME_ID), mock_config_entry.entry_id
    )
    assert kitchen_display is not None
    assert playroom_frame is not None

    assert await hass.services.async_call(
        DOMAIN,
        SERVICE_GET_TASK_NOTIFICATION_SETTINGS,
        {ATTR_DEVICE_ID: kitchen_display.id},
        blocking=True,
        return_response=True,
    ) == {"settings": {"enabled": True}}

    assert await hass.services.async_call(
        DOMAIN,
        SERVICE_GET_TASK_NOTIFICATION_SETTINGS,
        {ATTR_DEVICE_ID: playroom_frame.id},
        blocking=True,
        return_response=True,
    ) == {"settings": {}}

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_GET_TASK_NOTIFICATION_SETTINGS,
            {ATTR_DEVICE_ID: kitchen_display.id},
            blocking=True,
            return_response=False,
        )

    updated = await hass.services.async_call(
        DOMAIN,
        SERVICE_UPDATE_TASK_NOTIFICATION_SETTINGS,
        {ATTR_DEVICE_ID: playroom_frame.id, ATTR_SETTINGS: {"enabled": False}},
        blocking=True,
        return_response=True,
    )
    mock_client.update_task_notification_settings.assert_awaited_once_with(
        SECOND_FRAME_ID, enabled=False
    )
    assert updated == {"settings": {"enabled": False}}

    assert (
        await hass.services.async_call(
            DOMAIN,
            SERVICE_UPDATE_TASK_NOTIFICATION_SETTINGS,
            {ATTR_DEVICE_ID: kitchen_display.id, ATTR_SETTINGS: {"enabled": True}},
            blocking=True,
            return_response=False,
        )
        is None
    )

    with pytest.raises(HomeAssistantError, match="at least one field"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_UPDATE_TASK_NOTIFICATION_SETTINGS,
            {ATTR_DEVICE_ID: kitchen_display.id, ATTR_SETTINGS: {}},
            blocking=True,
        )

    # Non-string, blank, and reserved parameter names are rejected cleanly instead of TypeError.
    for bad_settings in ({1: True}, {"": True}, {"   ": True}, {"frame_id": "x"}, {"self": "x"}):
        with pytest.raises(HomeAssistantError, match="not a valid setting name"):
            await hass.services.async_call(
                DOMAIN,
                SERVICE_UPDATE_TASK_NOTIFICATION_SETTINGS,
                {ATTR_DEVICE_ID: kitchen_display.id, ATTR_SETTINGS: bad_settings},
                blocking=True,
            )

    with pytest.raises(probatio.Invalid):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_UPDATE_TASK_NOTIFICATION_SETTINGS,
            {ATTR_DEVICE_ID: kitchen_display.id, ATTR_SETTINGS: "not-a-dict"},
            blocking=True,
        )

    mock_client.get_task_notification_settings.side_effect = ApiError(500, "boom")
    with pytest.raises(HomeAssistantError, match="Could not load Skylight task notification"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_GET_TASK_NOTIFICATION_SETTINGS,
            {ATTR_DEVICE_ID: kitchen_display.id},
            blocking=True,
            return_response=True,
        )

    mock_client.update_task_notification_settings.side_effect = ApiError(422, "bad")
    with pytest.raises(HomeAssistantError, match="Could not update Skylight task notification"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_UPDATE_TASK_NOTIFICATION_SETTINGS,
            {ATTR_DEVICE_ID: kitchen_display.id, ATTR_SETTINGS: {"enabled": False}},
            blocking=True,
        )
