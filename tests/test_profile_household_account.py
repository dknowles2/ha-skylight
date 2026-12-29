"""Tests for profile, household, frame, account, and utility actions and profile metadata."""

from __future__ import annotations

from unittest.mock import AsyncMock

import probatio
import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
from pyskylight.exceptions import ApiError
from pyskylight.models import Category, Frame
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.skylight.const import (
    ATTR_CATEGORY_ID,
    ATTR_COLOR,
    ATTR_CONFIG_ENTRY_ID,
    ATTR_DEVICE_ID,
    ATTR_ENABLED,
    ATTR_FIELDS,
    ATTR_LABEL,
    ATTR_NAME,
    DOMAIN,
    SERVICE_CREATE_CATEGORY,
    SERVICE_DELETE_CATEGORY,
    SERVICE_GET_ACTIVITIES,
    SERVICE_GET_AVATARS,
    SERVICE_GET_CALENDAR_FRAMES,
    SERVICE_GET_COLORS,
    SERVICE_GET_FRAME_USERS,
    SERVICE_GET_HOUSEHOLD_CONFIG,
    SERVICE_GET_PHOTO_FRAMES,
    SERVICE_GET_PLUS_ACCESS,
    SERVICE_GET_REMINDER_PROFILE,
    SERVICE_RENAME_FRAME,
    SERVICE_SET_MARKETING_EMAILS,
    SERVICE_SET_PUSH_NOTIFICATIONS,
    SERVICE_UPDATE_CATEGORY,
    SERVICE_UPDATE_HOUSEHOLD_CONFIG,
    SERVICE_UPDATE_REMINDER_PROFILE,
    SERVICE_UPDATE_USER,
    SERVICE_UPDATE_USER_PROFILE,
)

from .conftest import (
    CATEGORY_ID,
    DEVICE_ID,
    FRAME_ID,
    OTHER_CATEGORY_ID,
    PASSWORD,
    SECOND_FRAME_ID,
    async_poll,
    setup_integration,
)


async def test_profile_picture_and_chore_chart_metadata(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Profile picture URL and chore-chart metadata work, including null URLs."""
    profile_with_pic = Category.from_resource(
        {
            "type": "category",
            "id": CATEGORY_ID,
            "attributes": {
                "id": int(CATEGORY_ID),
                "label": "Alex",
                "color": "#00526D",
                "selected_for_chore_chart": True,
                "linked_to_profile": True,
                "profile_picture_urls": {"large": "https://cdn.example.com/alex.jpg"},
            },
        }
    )
    profile_null_pics = Category.from_resource(
        {
            "type": "category",
            "id": OTHER_CATEGORY_ID,
            "attributes": {
                "id": int(OTHER_CATEGORY_ID),
                "label": "Sam",
                "color": "#112233",
                "selected_for_chore_chart": False,
                "linked_to_profile": True,
                "profile_picture_urls": None,
            },
        }
    )
    mock_client.get_categories.return_value = [profile_with_pic, profile_null_pics]
    await setup_integration(hass, mock_config_entry)

    sensor_state = hass.states.get("sensor.kitchen_alex_chores_due")
    assert sensor_state is not None
    assert sensor_state.attributes["entity_picture"] == "https://cdn.example.com/alex.jpg"

    todo_state = hass.states.get("todo.kitchen_alex_chores")
    assert todo_state is not None
    assert todo_state.attributes["entity_picture"] == "https://cdn.example.com/alex.jpg"
    assert todo_state.attributes["category_id"] == CATEGORY_ID
    assert todo_state.attributes["color"] == "#00526D"
    assert todo_state.attributes["selected_for_chore_chart"] is True

    # `profile_picture_urls: null` does not raise AttributeError and omits entity_picture.
    sam_sensor = hass.states.get("sensor.kitchen_sam_chores_due")
    sam_todo = hass.states.get("todo.kitchen_sam_chores")
    assert sam_sensor is not None
    assert "entity_picture" not in sam_sensor.attributes
    assert sam_todo is not None
    assert "entity_picture" not in sam_todo.attributes
    assert sam_todo.attributes["selected_for_chore_chart"] is False

    # When profile disappears, entity_picture and extra_state_attributes return None safely.
    mock_client.get_categories.return_value = []
    await async_poll(hass, freezer)
    sensor_entity = hass.data["entity_components"]["sensor"].get_entity(
        "sensor.kitchen_alex_chores_due"
    )
    todo_entity = hass.data["entity_components"]["todo"].get_entity("todo.kitchen_alex_chores")
    assert sensor_entity.entity_picture is None
    assert todo_entity.entity_picture is None
    assert todo_entity.extra_state_attributes is None


async def test_category_crud_actions(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """`create_category`, `update_category`, and `delete_category` call pyskylight and validate."""
    cat = Category.from_resource(
        {
            "type": "category",
            "id": "88",
            "attributes": {
                "label": "Jordan",
                "color": "#00526D",
                "selected_for_chore_chart": True,
                "linked_to_profile": True,
                "profile_picture_urls": None,
            },
        }
    )
    mock_client.create_category.return_value = cat
    mock_client.update_category.return_value = cat
    await setup_integration(hass, mock_config_entry)
    display_entry = device_registry.async_get_device_by_identifier(
        (DOMAIN, f"device_{DEVICE_ID}"), mock_config_entry.entry_id
    )
    assert display_entry is not None
    coordinator = mock_config_entry.runtime_data
    coordinator.async_request_refresh = AsyncMock()

    created = await hass.services.async_call(
        DOMAIN,
        SERVICE_CREATE_CATEGORY,
        {
            ATTR_DEVICE_ID: display_entry.id,
            ATTR_LABEL: "  Jordan  ",
            ATTR_COLOR: " #00526D ",
            ATTR_FIELDS: {"selected_for_chore_chart": True},
        },
        blocking=True,
        return_response=True,
    )
    mock_client.create_category.assert_awaited_once_with(
        FRAME_ID, "Jordan", "#00526D", selected_for_chore_chart=True
    )
    assert created["category"]["id"] == "88"
    assert created["category"]["label"] == "Jordan"
    assert created["category"]["profile_picture_url"] is None
    coordinator.async_request_refresh.assert_awaited_once()

    mock_client.create_category.reset_mock()
    coordinator.async_request_refresh.reset_mock()
    assert (
        await hass.services.async_call(
            DOMAIN,
            SERVICE_CREATE_CATEGORY,
            {
                ATTR_DEVICE_ID: display_entry.id,
                ATTR_LABEL: "Jordan",
                ATTR_COLOR: "#00526D",
                ATTR_FIELDS: {},
            },
            blocking=True,
            return_response=False,
        )
        is None
    )
    mock_client.create_category.assert_awaited_once_with(FRAME_ID, "Jordan", "#00526D")
    coordinator.async_request_refresh.assert_awaited_once()

    coordinator.async_request_refresh.reset_mock()
    updated = await hass.services.async_call(
        DOMAIN,
        SERVICE_UPDATE_CATEGORY,
        {
            ATTR_DEVICE_ID: display_entry.id,
            ATTR_CATEGORY_ID: " 88 ",
            ATTR_FIELDS: {"label": "Jordy"},
        },
        blocking=True,
        return_response=True,
    )
    mock_client.update_category.assert_awaited_once_with(FRAME_ID, "88", label="Jordy")
    assert updated["category"]["id"] == "88"
    coordinator.async_request_refresh.assert_awaited_once()

    coordinator.async_request_refresh.reset_mock()
    assert (
        await hass.services.async_call(
            DOMAIN,
            SERVICE_UPDATE_CATEGORY,
            {
                ATTR_DEVICE_ID: display_entry.id,
                ATTR_CATEGORY_ID: "88",
                ATTR_FIELDS: {"label": "J"},
            },
            blocking=True,
            return_response=False,
        )
        is None
    )
    coordinator.async_request_refresh.assert_awaited_once()

    coordinator.async_request_refresh.reset_mock()
    await hass.services.async_call(
        DOMAIN,
        SERVICE_DELETE_CATEGORY,
        {ATTR_DEVICE_ID: display_entry.id, ATTR_CATEGORY_ID: " 88 "},
        blocking=True,
    )
    mock_client.delete_category.assert_awaited_once_with(FRAME_ID, "88")
    coordinator.async_request_refresh.assert_awaited_once()

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_DELETE_CATEGORY,
            {ATTR_DEVICE_ID: display_entry.id, ATTR_CATEGORY_ID: "88"},
            blocking=True,
            return_response=True,
        )


async def test_category_crud_validation_and_errors(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """Category CRUD actions validate inputs and translate API errors without refreshing."""
    await setup_integration(hass, mock_config_entry)
    display_entry = device_registry.async_get_device_by_identifier(
        (DOMAIN, f"device_{DEVICE_ID}"), mock_config_entry.entry_id
    )
    assert display_entry is not None
    coordinator = mock_config_entry.runtime_data
    coordinator.async_request_refresh = AsyncMock()

    with pytest.raises(probatio.Invalid):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_CREATE_CATEGORY,
            {ATTR_DEVICE_ID: display_entry.id, ATTR_LABEL: "", ATTR_COLOR: "#00526D"},
            blocking=True,
        )
    with pytest.raises(HomeAssistantError, match="profile name cannot be blank"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_CREATE_CATEGORY,
            {ATTR_DEVICE_ID: display_entry.id, ATTR_LABEL: "   ", ATTR_COLOR: "#00526D"},
            blocking=True,
        )
    with pytest.raises(HomeAssistantError, match="profile color cannot be blank"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_CREATE_CATEGORY,
            {ATTR_DEVICE_ID: display_entry.id, ATTR_LABEL: "Jordan", ATTR_COLOR: "   "},
            blocking=True,
        )
    with pytest.raises(HomeAssistantError, match="not a valid setting name"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_CREATE_CATEGORY,
            {
                ATTR_DEVICE_ID: display_entry.id,
                ATTR_LABEL: "Jordan",
                ATTR_COLOR: "#00526D",
                ATTR_FIELDS: {"label": "dup"},
            },
            blocking=True,
        )
    for service, extra in (
        (SERVICE_UPDATE_CATEGORY, {ATTR_FIELDS: {"label": "X"}}),
        (SERVICE_DELETE_CATEGORY, {}),
    ):
        with pytest.raises(HomeAssistantError, match="category id cannot be blank"):
            await hass.services.async_call(
                DOMAIN,
                service,
                {ATTR_DEVICE_ID: display_entry.id, ATTR_CATEGORY_ID: "   ", **extra},
                blocking=True,
            )
    with pytest.raises(HomeAssistantError, match="at least one field"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_UPDATE_CATEGORY,
            {ATTR_DEVICE_ID: display_entry.id, ATTR_CATEGORY_ID: "88", ATTR_FIELDS: {}},
            blocking=True,
        )

    mock_client.create_category.side_effect = ApiError(422, "bad")
    with pytest.raises(HomeAssistantError, match="Could not create the Skylight profile"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_CREATE_CATEGORY,
            {ATTR_DEVICE_ID: display_entry.id, ATTR_LABEL: "Jordan", ATTR_COLOR: "#00526D"},
            blocking=True,
        )
    mock_client.update_category.side_effect = ApiError(500, "boom")
    with pytest.raises(HomeAssistantError, match="Could not update the Skylight profile"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_UPDATE_CATEGORY,
            {
                ATTR_DEVICE_ID: display_entry.id,
                ATTR_CATEGORY_ID: "88",
                ATTR_FIELDS: {"label": "X"},
            },
            blocking=True,
        )
    mock_client.delete_category.side_effect = ApiError(500, "boom")
    with pytest.raises(HomeAssistantError, match="Could not delete the Skylight profile"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_DELETE_CATEGORY,
            {ATTR_DEVICE_ID: display_entry.id, ATTR_CATEGORY_ID: "88"},
            blocking=True,
        )
    coordinator.async_request_refresh.assert_not_awaited()


async def test_frame_and_household_actions(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
    two_frames: list[Frame],
) -> None:
    """Household config, frame users, and rename_frame update HA registry and isolate frames."""
    mock_client.get_frames.return_value = two_frames
    mock_client.get_household_config.return_value = {"chore_chart": True}
    mock_client.update_household_config.return_value = {"chore_chart": False}
    mock_client.get_frame_users.return_value = {"data": [{"id": "u1"}]}
    mock_client.rename_frame.return_value = {"data": {"id": FRAME_ID}}
    await setup_integration(hass, mock_config_entry)
    display_entry = device_registry.async_get_device_by_identifier(
        (DOMAIN, f"device_{DEVICE_ID}"), mock_config_entry.entry_id
    )
    frame_entry = device_registry.async_get_device_by_identifier(
        (DOMAIN, FRAME_ID), mock_config_entry.entry_id
    )
    playroom_entry = device_registry.async_get_device_by_identifier(
        (DOMAIN, SECOND_FRAME_ID), mock_config_entry.entry_id
    )
    assert display_entry is not None
    assert frame_entry is not None
    assert playroom_entry is not None
    coordinator = mock_config_entry.runtime_data
    coordinator.async_request_refresh = AsyncMock()

    assert await hass.services.async_call(
        DOMAIN,
        SERVICE_GET_HOUSEHOLD_CONFIG,
        {ATTR_DEVICE_ID: playroom_entry.id},
        blocking=True,
        return_response=True,
    ) == {"config": {"chore_chart": True}}
    mock_client.get_household_config.assert_awaited_once_with(SECOND_FRAME_ID)

    mock_client.get_household_config.return_value = None
    assert await hass.services.async_call(
        DOMAIN,
        SERVICE_GET_HOUSEHOLD_CONFIG,
        {ATTR_DEVICE_ID: frame_entry.id},
        blocking=True,
        return_response=True,
    ) == {"config": {}}

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_GET_HOUSEHOLD_CONFIG,
            {ATTR_DEVICE_ID: frame_entry.id},
            blocking=True,
            return_response=False,
        )

    assert await hass.services.async_call(
        DOMAIN,
        SERVICE_UPDATE_HOUSEHOLD_CONFIG,
        {ATTR_DEVICE_ID: frame_entry.id, ATTR_FIELDS: {"chore_chart": False}},
        blocking=True,
        return_response=True,
    ) == {"config": {"chore_chart": False}}
    mock_client.update_household_config.assert_awaited_once_with(FRAME_ID, chore_chart=False)
    coordinator.async_request_refresh.assert_awaited_once()

    mock_client.update_household_config.return_value = None
    assert (
        await hass.services.async_call(
            DOMAIN,
            SERVICE_UPDATE_HOUSEHOLD_CONFIG,
            {ATTR_DEVICE_ID: frame_entry.id, ATTR_FIELDS: {"chore_chart": True}},
            blocking=True,
            return_response=False,
        )
        is None
    )

    assert await hass.services.async_call(
        DOMAIN,
        SERVICE_GET_FRAME_USERS,
        {ATTR_DEVICE_ID: frame_entry.id},
        blocking=True,
        return_response=True,
    ) == {"users": {"data": [{"id": "u1"}]}}
    mock_client.get_frame_users.assert_awaited_once_with(FRAME_ID)

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_GET_FRAME_USERS,
            {ATTR_DEVICE_ID: frame_entry.id},
            blocking=True,
            return_response=False,
        )

    # Targeting via child display device updates the parent FRAME device in registry, not display.
    coordinator.async_request_refresh.reset_mock()
    assert await hass.services.async_call(
        DOMAIN,
        SERVICE_RENAME_FRAME,
        {ATTR_DEVICE_ID: display_entry.id, ATTR_NAME: "  Family Hub  "},
        blocking=True,
        return_response=True,
    ) == {"frame": {"data": {"id": FRAME_ID}}}
    mock_client.rename_frame.assert_awaited_once_with(FRAME_ID, "Family Hub")
    assert device_registry.async_get(frame_entry.id).name == "Family Hub"
    assert device_registry.async_get(display_entry.id).name == "Kitchen Calendar"
    assert coordinator.data[FRAME_ID].frame.name == "Family Hub"
    coordinator.async_request_refresh.assert_awaited_once()

    assert (
        await hass.services.async_call(
            DOMAIN,
            SERVICE_RENAME_FRAME,
            {ATTR_DEVICE_ID: frame_entry.id, ATTR_NAME: "Hub"},
            blocking=True,
            return_response=False,
        )
        is None
    )


async def test_frame_and_household_errors(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
    two_frames: list[Frame],
) -> None:
    """Household and frame actions translate errors and tolerate vanished frames/devices."""
    mock_client.get_frames.return_value = two_frames
    await setup_integration(hass, mock_config_entry)
    frame_entry = device_registry.async_get_device_by_identifier(
        (DOMAIN, FRAME_ID), mock_config_entry.entry_id
    )
    playroom_entry = device_registry.async_get_device_by_identifier(
        (DOMAIN, SECOND_FRAME_ID), mock_config_entry.entry_id
    )
    assert frame_entry is not None
    assert playroom_entry is not None
    coordinator = mock_config_entry.runtime_data

    with pytest.raises(HomeAssistantError, match="frame name cannot be blank"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_RENAME_FRAME,
            {ATTR_DEVICE_ID: frame_entry.id, ATTR_NAME: "   "},
            blocking=True,
        )

    mock_client.get_household_config.side_effect = ApiError(500, "boom")
    with pytest.raises(HomeAssistantError, match="Could not load Skylight household config"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_GET_HOUSEHOLD_CONFIG,
            {ATTR_DEVICE_ID: frame_entry.id},
            blocking=True,
            return_response=True,
        )
    mock_client.update_household_config.side_effect = ApiError(422, "bad")
    with pytest.raises(HomeAssistantError, match="Could not update Skylight household config"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_UPDATE_HOUSEHOLD_CONFIG,
            {ATTR_DEVICE_ID: frame_entry.id, ATTR_FIELDS: {"chore_chart": True}},
            blocking=True,
        )
    mock_client.get_frame_users.side_effect = ApiError(500, "boom")
    with pytest.raises(HomeAssistantError, match="Could not load Skylight frame users"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_GET_FRAME_USERS,
            {ATTR_DEVICE_ID: frame_entry.id},
            blocking=True,
            return_response=True,
        )
    mock_client.rename_frame.side_effect = ApiError(422, "Contact help@myskylight.com")
    with pytest.raises(HomeAssistantError, match="Could not rename the Skylight frame"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_RENAME_FRAME,
            {ATTR_DEVICE_ID: frame_entry.id, ATTR_NAME: "Nope"},
            blocking=True,
        )

    # Vanished frame/device entry during rename_frame does not crash.
    async def _rename_and_drop(*_args: object, **_kwargs: object) -> None:
        coordinator.async_set_updated_data({})
        device_registry.async_remove_device(frame_entry.id)

    mock_client.rename_frame.side_effect = _rename_and_drop
    assert await hass.services.async_call(
        DOMAIN,
        SERVICE_RENAME_FRAME,
        {ATTR_DEVICE_ID: playroom_entry.id, ATTR_NAME: "Ghost"},
        blocking=True,
        return_response=True,
    ) == {"frame": {}}


async def test_account_and_utility_actions(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    frames: list[Frame],
) -> None:
    """All account-level read, toggle, and update actions verify exact calls and error paths."""
    mock_client.get_calendar_frames.return_value = frames
    mock_client.get_photo_frames.return_value = frames
    mock_client.get_plus_access.return_value = {"active": True}
    mock_client.get_activities.return_value = {"data": []}
    mock_client.get_colors.return_value = ["#00526D"]
    mock_client.get_avatars.return_value = [{"id": "av1"}]
    mock_client.update_user.return_value = {"ok": True}
    mock_client.update_user_profile.return_value = {"name": "Alex"}
    mock_client.set_push_notifications.return_value = {"enabled": True}
    mock_client.set_marketing_emails.return_value = {"enabled": False}
    mock_client.get_reminder_profile.return_value = {"enabled": True}
    mock_client.update_reminder_profile.return_value = {"enabled": False}
    await setup_integration(hass, mock_config_entry)

    # Read-only account actions (with padded config_entry_id too).
    cal_frames = await hass.services.async_call(
        DOMAIN, SERVICE_GET_CALENDAR_FRAMES, {}, blocking=True, return_response=True
    )
    mock_client.get_calendar_frames.assert_awaited_once_with()
    assert cal_frames["frames"][0]["id"] == FRAME_ID

    photo_frames = await hass.services.async_call(
        DOMAIN,
        SERVICE_GET_PHOTO_FRAMES,
        {ATTR_CONFIG_ENTRY_ID: f" {mock_config_entry.entry_id} "},
        blocking=True,
        return_response=True,
    )
    mock_client.get_photo_frames.assert_awaited_once_with()
    assert photo_frames["frames"][0]["id"] == FRAME_ID

    for service, method_name, key, expected in (
        (SERVICE_GET_PLUS_ACCESS, "get_plus_access", "plus_access", {"active": True}),
        (SERVICE_GET_ACTIVITIES, "get_activities", "activities", {"data": []}),
        (SERVICE_GET_COLORS, "get_colors", "colors", ["#00526D"]),
        (SERVICE_GET_AVATARS, "get_avatars", "avatars", [{"id": "av1"}]),
        (
            SERVICE_GET_REMINDER_PROFILE,
            "get_reminder_profile",
            "reminder_profile",
            {"enabled": True},
        ),
    ):
        assert await hass.services.async_call(
            DOMAIN, service, {}, blocking=True, return_response=True
        ) == {key: expected}
        getattr(mock_client, method_name).assert_awaited_once_with()
        getattr(mock_client, method_name).return_value = None
        assert await hass.services.async_call(
            DOMAIN, service, {}, blocking=True, return_response=True
        ) == {key: {}}
        with pytest.raises(ServiceValidationError):
            await hass.services.async_call(
                DOMAIN, service, {}, blocking=True, return_response=False
            )

    # Account write & toggle actions verify exact arguments and optional responses.
    assert await hass.services.async_call(
        DOMAIN,
        SERVICE_UPDATE_USER,
        {ATTR_FIELDS: {"phone": "555-0100"}},
        blocking=True,
        return_response=True,
    ) == {"user": {"ok": True}}
    mock_client.update_user.assert_awaited_once_with(phone="555-0100")
    assert (
        await hass.services.async_call(
            DOMAIN,
            SERVICE_UPDATE_USER,
            {ATTR_FIELDS: {"phone": "555-0100"}},
            blocking=True,
            return_response=False,
        )
        is None
    )

    assert await hass.services.async_call(
        DOMAIN,
        SERVICE_UPDATE_USER_PROFILE,
        {ATTR_FIELDS: {"name": "Alex"}},
        blocking=True,
        return_response=True,
    ) == {"profile": {"name": "Alex"}}
    mock_client.update_user_profile.assert_awaited_once_with(name="Alex")
    assert (
        await hass.services.async_call(
            DOMAIN,
            SERVICE_UPDATE_USER_PROFILE,
            {ATTR_FIELDS: {"name": "Alex"}},
            blocking=True,
            return_response=False,
        )
        is None
    )

    assert await hass.services.async_call(
        DOMAIN,
        SERVICE_SET_PUSH_NOTIFICATIONS,
        {ATTR_ENABLED: True},
        blocking=True,
        return_response=True,
    ) == {"result": {"enabled": True}}
    mock_client.set_push_notifications.assert_awaited_once_with(True)
    assert (
        await hass.services.async_call(
            DOMAIN,
            SERVICE_SET_PUSH_NOTIFICATIONS,
            {ATTR_ENABLED: False},
            blocking=True,
            return_response=False,
        )
        is None
    )
    mock_client.set_push_notifications.assert_awaited_with(False)

    assert await hass.services.async_call(
        DOMAIN,
        SERVICE_SET_MARKETING_EMAILS,
        {ATTR_ENABLED: False},
        blocking=True,
        return_response=True,
    ) == {"result": {"enabled": False}}
    mock_client.set_marketing_emails.assert_awaited_once_with(False)
    assert (
        await hass.services.async_call(
            DOMAIN,
            SERVICE_SET_MARKETING_EMAILS,
            {ATTR_ENABLED: True},
            blocking=True,
            return_response=False,
        )
        is None
    )
    mock_client.set_marketing_emails.assert_awaited_with(True)

    assert await hass.services.async_call(
        DOMAIN,
        SERVICE_UPDATE_REMINDER_PROFILE,
        {ATTR_FIELDS: {"enabled": False}},
        blocking=True,
        return_response=True,
    ) == {"reminder_profile": {"enabled": False}}
    mock_client.update_reminder_profile.assert_awaited_once_with(enabled=False)
    assert (
        await hass.services.async_call(
            DOMAIN,
            SERVICE_UPDATE_REMINDER_PROFILE,
            {ATTR_FIELDS: {"enabled": True}},
            blocking=True,
            return_response=False,
        )
        is None
    )

    # API error translation across account actions.
    mock_client.get_colors.side_effect = ApiError(500, "boom")
    with pytest.raises(HomeAssistantError, match="Could not load Skylight colors"):
        await hass.services.async_call(
            DOMAIN, SERVICE_GET_COLORS, {}, blocking=True, return_response=True
        )
    mock_client.set_push_notifications.side_effect = ApiError(500, "boom")
    with pytest.raises(HomeAssistantError, match="Could not update Skylight push notification"):
        await hass.services.async_call(
            DOMAIN, SERVICE_SET_PUSH_NOTIFICATIONS, {ATTR_ENABLED: True}, blocking=True
        )


async def test_account_resolution_edge_cases(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Account actions reject missing, blank, wrong-domain, unloaded, and ambiguous accounts."""
    mock_client.get_colors.return_value = ["#00526D"]
    await setup_integration(hass, mock_config_entry)

    other_entry = MockConfigEntry(domain="other_domain", unique_id="other")
    other_entry.add_to_hass(hass)

    # Unknown, blank, and wrong-domain config_entry_id raise not_a_skylight_account.
    for bad_entry_id in ("nonexistent", "", "   ", other_entry.entry_id):
        with pytest.raises(HomeAssistantError, match="not a Skylight account"):
            await hass.services.async_call(
                DOMAIN,
                SERVICE_GET_COLORS,
                {ATTR_CONFIG_ENTRY_ID: bad_entry_id},
                blocking=True,
                return_response=True,
            )

    # Two loaded accounts: omitted config_entry_id is ambiguous, explicit selects one.
    second_entry = MockConfigEntry(
        domain=DOMAIN,
        title="second@example.com",
        unique_id="99999",
        data={CONF_USERNAME: "second@example.com", CONF_PASSWORD: PASSWORD},
    )
    await setup_integration(hass, second_entry)

    with pytest.raises(HomeAssistantError, match="Multiple Skylight accounts"):
        await hass.services.async_call(
            DOMAIN, SERVICE_GET_COLORS, {}, blocking=True, return_response=True
        )

    assert await hass.services.async_call(
        DOMAIN,
        SERVICE_GET_COLORS,
        {ATTR_CONFIG_ENTRY_ID: second_entry.entry_id},
        blocking=True,
        return_response=True,
    ) == {"colors": ["#00526D"]}

    # Unload one -> explicit unloaded entry_id raises account_not_loaded.
    await hass.config_entries.async_unload(second_entry.entry_id)
    await hass.async_block_till_done()
    with pytest.raises(HomeAssistantError, match="not currently loaded"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_GET_COLORS,
            {ATTR_CONFIG_ENTRY_ID: second_entry.entry_id},
            blocking=True,
            return_response=True,
        )

    # Unload remaining -> no_account_loaded.
    await hass.config_entries.async_unload(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    with pytest.raises(HomeAssistantError, match="No Skylight account is currently loaded"):
        await hass.services.async_call(
            DOMAIN, SERVICE_GET_COLORS, {}, blocking=True, return_response=True
        )
