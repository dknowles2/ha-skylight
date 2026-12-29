"""Tests for calendar search, source calendars, WebCal, and event notification actions."""

from __future__ import annotations

from unittest.mock import AsyncMock

import probatio
import pytest
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
from pyskylight.exceptions import ApiError
from pyskylight.models import CalendarEvent, SourceCalendar
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.skylight.const import (
    ATTR_CALENDAR_ID,
    ATTR_DEVICE_ID,
    ATTR_FIELDS,
    ATTR_QUERY,
    ATTR_SETTINGS,
    ATTR_URL,
    DOMAIN,
    SERVICE_ADD_WEBCAL,
    SERVICE_DELETE_SOURCE_CALENDAR,
    SERVICE_GET_CALENDAR_ACCOUNTS,
    SERVICE_GET_EVENT_NOTIFICATION_SETTINGS,
    SERVICE_GET_SOURCE_CALENDARS,
    SERVICE_SEARCH_CALENDAR_EVENTS,
    SERVICE_UPDATE_EVENT_NOTIFICATION_SETTINGS,
    SERVICE_UPDATE_SOURCE_CALENDAR,
)

from .conftest import DEVICE_ID, FRAME_ID, SECOND_FRAME_ID, _event, setup_integration


async def test_search_calendar_events_action(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """`search_calendar_events` strips query, serializes all fields, and validates errors."""
    mock_client.search_calendar_events.return_value = [
        _event(
            "e1",
            "Dentist",
            "2026-08-07T14:00:00+00:00",
            "2026-08-07T15:00:00+00:00",
            location="Main St",
            description="Bring form",
            timezone="America/New_York",
            calendar_id="sc1",
            master_event_id="m1",
            recurring=True,
            rrule=["RRULE:FREQ=YEARLY"],
            countdown_enabled=False,
            editable=True,
        ),
        CalendarEvent.from_resource(
            {"type": "calendar_event", "id": "e_empty", "attributes": {"summary": None}}
        ),
    ]
    await setup_integration(hass, mock_config_entry)
    display_entry = device_registry.async_get_device_by_identifier(
        (DOMAIN, f"device_{DEVICE_ID}"), mock_config_entry.entry_id
    )
    assert display_entry is not None

    resp = await hass.services.async_call(
        DOMAIN,
        SERVICE_SEARCH_CALENDAR_EVENTS,
        {ATTR_DEVICE_ID: display_entry.id, ATTR_QUERY: "  Dentist  "},
        blocking=True,
        return_response=True,
    )
    mock_client.search_calendar_events.assert_awaited_once_with(FRAME_ID, "Dentist")
    assert resp["events"][0] == {
        "id": "e1",
        "summary": "Dentist",
        "description": "Bring form",
        "starts_at": "2026-08-07T14:00:00+00:00",
        "ends_at": "2026-08-07T15:00:00+00:00",
        "all_day": False,
        "timezone": "America/New_York",
        "location": "Main St",
        "kind": "event",
        "status": "confirmed",
        "calendar_id": "sc1",
        "master_event_id": "m1",
        "recurring": True,
        "rrule": ["RRULE:FREQ=YEARLY"],
        "countdown_enabled": False,
        "editable": True,
        "category_id": None,
        "category_ids": [],
        "calendar_account_id": None,
    }
    assert resp["events"][1]["summary"] == ""
    assert resp["events"][1]["all_day"] is None
    assert resp["events"][1]["starts_at"] is None
    assert resp["events"][1]["ends_at"] is None

    mock_client.search_calendar_events.return_value = []
    assert await hass.services.async_call(
        DOMAIN,
        SERVICE_SEARCH_CALENDAR_EVENTS,
        {ATTR_DEVICE_ID: display_entry.id, ATTR_QUERY: "None"},
        blocking=True,
        return_response=True,
    ) == {"events": []}

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_SEARCH_CALENDAR_EVENTS,
            {ATTR_DEVICE_ID: display_entry.id, ATTR_QUERY: "Dentist"},
            blocking=True,
            return_response=False,
        )

    with pytest.raises(probatio.Invalid):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_SEARCH_CALENDAR_EVENTS,
            {ATTR_DEVICE_ID: display_entry.id, ATTR_QUERY: ""},
            blocking=True,
            return_response=True,
        )

    with pytest.raises(HomeAssistantError, match="search query cannot be blank"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_SEARCH_CALENDAR_EVENTS,
            {ATTR_DEVICE_ID: display_entry.id, ATTR_QUERY: "   "},
            blocking=True,
            return_response=True,
        )

    mock_client.search_calendar_events.side_effect = ApiError(500, "boom")
    with pytest.raises(HomeAssistantError, match="Could not search Skylight calendar events"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_SEARCH_CALENDAR_EVENTS,
            {ATTR_DEVICE_ID: display_entry.id, ATTR_QUERY: "Dentist"},
            blocking=True,
            return_response=True,
        )


async def test_source_calendar_actions(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """`get_source_calendars`, `update_source_calendar`, and `delete_source_calendar` work."""
    source_cal = SourceCalendar.from_resource(
        {
            "type": "source_calendar",
            "id": "sc1",
            "attributes": {
                "label": "Family Google",
                "kind": "google",
                "role": "owner",
                "source_id": "primary",
                "editable": True,
                "default_for_new_events": True,
            },
            "relationships": {
                "calendar_account": {"data": {"type": "calendar_account", "id": "a1"}}
            },
        }
    )
    unnamed_cal = SourceCalendar.from_resource(
        {"type": "source_calendar", "id": "sc2", "attributes": {"label": None}}
    )
    mock_client.get_source_calendars.return_value = [source_cal, unnamed_cal]
    mock_client.update_source_calendar.return_value = source_cal
    await setup_integration(hass, mock_config_entry)
    frame_entry = device_registry.async_get_device_by_identifier(
        (DOMAIN, FRAME_ID), mock_config_entry.entry_id
    )
    assert frame_entry is not None
    coordinator = mock_config_entry.runtime_data
    coordinator.async_request_refresh = AsyncMock()

    got = await hass.services.async_call(
        DOMAIN,
        SERVICE_GET_SOURCE_CALENDARS,
        {ATTR_DEVICE_ID: frame_entry.id},
        blocking=True,
        return_response=True,
    )
    assert got == {
        "source_calendars": [
            {
                "id": "sc1",
                "label": "Family Google",
                "kind": "google",
                "role": "owner",
                "source_id": "primary",
                "editable": True,
                "default_for_new_events": True,
                "calendar_account_id": "a1",
            },
            {
                "id": "sc2",
                "label": "",
                "kind": None,
                "role": None,
                "source_id": None,
                "editable": None,
                "default_for_new_events": None,
                "calendar_account_id": None,
            },
        ]
    }

    mock_client.get_source_calendars.return_value = []
    assert await hass.services.async_call(
        DOMAIN,
        SERVICE_GET_SOURCE_CALENDARS,
        {ATTR_DEVICE_ID: frame_entry.id},
        blocking=True,
        return_response=True,
    ) == {"source_calendars": []}

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_GET_SOURCE_CALENDARS,
            {ATTR_DEVICE_ID: frame_entry.id},
            blocking=True,
            return_response=False,
        )

    updated = await hass.services.async_call(
        DOMAIN,
        SERVICE_UPDATE_SOURCE_CALENDAR,
        {
            ATTR_DEVICE_ID: frame_entry.id,
            ATTR_CALENDAR_ID: " sc1 ",
            ATTR_FIELDS: {"default_for_new_events": True},
        },
        blocking=True,
        return_response=True,
    )
    mock_client.update_source_calendar.assert_awaited_once_with(
        FRAME_ID, "sc1", default_for_new_events=True
    )
    assert updated["source_calendar"]["id"] == "sc1"
    coordinator.async_request_refresh.assert_awaited_once()

    mock_client.update_source_calendar.reset_mock()
    coordinator.async_request_refresh.reset_mock()
    assert (
        await hass.services.async_call(
            DOMAIN,
            SERVICE_UPDATE_SOURCE_CALENDAR,
            {
                ATTR_DEVICE_ID: frame_entry.id,
                ATTR_CALENDAR_ID: "sc1",
                ATTR_FIELDS: {"label": "Home"},
            },
            blocking=True,
            return_response=False,
        )
        is None
    )
    mock_client.update_source_calendar.assert_awaited_once_with(FRAME_ID, "sc1", label="Home")
    coordinator.async_request_refresh.assert_awaited_once()

    coordinator.async_request_refresh.reset_mock()
    await hass.services.async_call(
        DOMAIN,
        SERVICE_DELETE_SOURCE_CALENDAR,
        {ATTR_DEVICE_ID: frame_entry.id, ATTR_CALENDAR_ID: " sc1 "},
        blocking=True,
    )
    mock_client.delete_source_calendar.assert_awaited_once_with(FRAME_ID, "sc1")
    coordinator.async_request_refresh.assert_awaited_once()

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_DELETE_SOURCE_CALENDAR,
            {ATTR_DEVICE_ID: frame_entry.id, ATTR_CALENDAR_ID: "sc1"},
            blocking=True,
            return_response=True,
        )

    # Schema, validation, and API errors.
    coordinator.async_request_refresh.reset_mock()
    for bad_call in (
        (SERVICE_UPDATE_SOURCE_CALENDAR, {ATTR_CALENDAR_ID: "", ATTR_FIELDS: {"label": "X"}}),
        (SERVICE_UPDATE_SOURCE_CALENDAR, {ATTR_CALENDAR_ID: "sc1", ATTR_FIELDS: "bad"}),
        (SERVICE_DELETE_SOURCE_CALENDAR, {ATTR_CALENDAR_ID: ""}),
    ):
        with pytest.raises(probatio.Invalid):
            await hass.services.async_call(
                DOMAIN,
                bad_call[0],
                {ATTR_DEVICE_ID: frame_entry.id, **bad_call[1]},
                blocking=True,
            )

    for service, extra in (
        (SERVICE_UPDATE_SOURCE_CALENDAR, {ATTR_FIELDS: {"label": "X"}}),
        (SERVICE_DELETE_SOURCE_CALENDAR, {}),
    ):
        with pytest.raises(HomeAssistantError, match="calendar id cannot be blank"):
            await hass.services.async_call(
                DOMAIN,
                service,
                {ATTR_DEVICE_ID: frame_entry.id, ATTR_CALENDAR_ID: "   ", **extra},
                blocking=True,
            )

    with pytest.raises(HomeAssistantError, match="at least one field"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_UPDATE_SOURCE_CALENDAR,
            {ATTR_DEVICE_ID: frame_entry.id, ATTR_CALENDAR_ID: "sc1", ATTR_FIELDS: {}},
            blocking=True,
        )

    with pytest.raises(HomeAssistantError, match="not a valid setting name"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_UPDATE_SOURCE_CALENDAR,
            {
                ATTR_DEVICE_ID: frame_entry.id,
                ATTR_CALENDAR_ID: "sc1",
                ATTR_FIELDS: {"calendar_id": "x"},
            },
            blocking=True,
        )

    mock_client.get_source_calendars.side_effect = ApiError(500, "boom")
    with pytest.raises(HomeAssistantError, match="Could not load Skylight synced calendars"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_GET_SOURCE_CALENDARS,
            {ATTR_DEVICE_ID: frame_entry.id},
            blocking=True,
            return_response=True,
        )

    mock_client.update_source_calendar.side_effect = ApiError(422, "bad")
    with pytest.raises(HomeAssistantError, match="Could not update the Skylight synced calendar"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_UPDATE_SOURCE_CALENDAR,
            {
                ATTR_DEVICE_ID: frame_entry.id,
                ATTR_CALENDAR_ID: "sc1",
                ATTR_FIELDS: {"label": "X"},
            },
            blocking=True,
        )

    mock_client.delete_source_calendar.side_effect = ApiError(500, "boom")
    with pytest.raises(HomeAssistantError, match="Could not remove the Skylight synced calendar"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_DELETE_SOURCE_CALENDAR,
            {ATTR_DEVICE_ID: frame_entry.id, ATTR_CALENDAR_ID: "sc1"},
            blocking=True,
        )

    coordinator.async_request_refresh.assert_not_awaited()


async def test_calendar_accounts_and_webcal_actions(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
    two_frames: list,
) -> None:
    """`get_calendar_accounts` and `add_webcal` validate URLs/fields and isolate frames."""
    mock_client.get_frames.return_value = two_frames
    mock_client.get_calendar_accounts.side_effect = lambda fid: (
        [{"id": "acc1"}] if fid == FRAME_ID else None
    )
    mock_client.add_webcal.return_value = {"data": {"id": "wc1"}}
    await setup_integration(hass, mock_config_entry)
    kitchen_frame = device_registry.async_get_device_by_identifier(
        (DOMAIN, FRAME_ID), mock_config_entry.entry_id
    )
    playroom_frame = device_registry.async_get_device_by_identifier(
        (DOMAIN, SECOND_FRAME_ID), mock_config_entry.entry_id
    )
    assert kitchen_frame is not None
    assert playroom_frame is not None
    coordinator = mock_config_entry.runtime_data
    coordinator.async_request_refresh = AsyncMock()

    assert await hass.services.async_call(
        DOMAIN,
        SERVICE_GET_CALENDAR_ACCOUNTS,
        {ATTR_DEVICE_ID: kitchen_frame.id},
        blocking=True,
        return_response=True,
    ) == {"calendar_accounts": [{"id": "acc1"}]}

    assert await hass.services.async_call(
        DOMAIN,
        SERVICE_GET_CALENDAR_ACCOUNTS,
        {ATTR_DEVICE_ID: playroom_frame.id},
        blocking=True,
        return_response=True,
    ) == {"calendar_accounts": {}}

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_GET_CALENDAR_ACCOUNTS,
            {ATTR_DEVICE_ID: kitchen_frame.id},
            blocking=True,
            return_response=False,
        )

    # Valid webcal, webcals, http, and https URLs (including explicit empty fields dict).
    added = await hass.services.async_call(
        DOMAIN,
        SERVICE_ADD_WEBCAL,
        {
            ATTR_DEVICE_ID: playroom_frame.id,
            ATTR_URL: "  webcal://example.com/cal.ics  ",
            ATTR_FIELDS: {"label": "Sports"},
        },
        blocking=True,
        return_response=True,
    )
    mock_client.add_webcal.assert_awaited_once_with(
        SECOND_FRAME_ID, "webcal://example.com/cal.ics", label="Sports"
    )
    assert added == {"webcal": {"data": {"id": "wc1"}}}
    coordinator.async_request_refresh.assert_awaited_once()

    mock_client.add_webcal.reset_mock()
    mock_client.add_webcal.return_value = None
    assert await hass.services.async_call(
        DOMAIN,
        SERVICE_ADD_WEBCAL,
        {
            ATTR_DEVICE_ID: kitchen_frame.id,
            ATTR_URL: "webcals://example.com/secure.ics",
            ATTR_FIELDS: {},
        },
        blocking=True,
        return_response=True,
    ) == {"webcal": {}}
    mock_client.add_webcal.assert_awaited_once_with(FRAME_ID, "webcals://example.com/secure.ics")

    mock_client.add_webcal.reset_mock()
    assert (
        await hass.services.async_call(
            DOMAIN,
            SERVICE_ADD_WEBCAL,
            {ATTR_DEVICE_ID: kitchen_frame.id, ATTR_URL: "http://example.com:8080/a.ics"},
            blocking=True,
            return_response=False,
        )
        is None
    )
    mock_client.add_webcal.assert_awaited_once_with(FRAME_ID, "http://example.com:8080/a.ics")

    # Malformed URLs, invalid ports, IPv6 parse errors, and embedded whitespace/control chars.
    coordinator.async_request_refresh.reset_mock()
    for bad_url in (
        "   ",
        "ftp://example.com/a.ics",
        "not-a-url",
        "https://",
        "https://[",
        "https://:8080/a.ics",
        "https://@",
        "https://example.com:abc/a.ics",
        "http://exa mple.com/a.ics",
        "https://foo\tbar.com/a.ics",
        "https://example.com/\r\nfoo",
    ):
        with pytest.raises(HomeAssistantError, match="not a valid http, https, webcal, or webcals"):
            await hass.services.async_call(
                DOMAIN,
                SERVICE_ADD_WEBCAL,
                {ATTR_DEVICE_ID: kitchen_frame.id, ATTR_URL: bad_url},
                blocking=True,
            )

    for bad_schema in ({ATTR_URL: ""}, {ATTR_URL: "https://example.com/a.ics", ATTR_FIELDS: "bad"}):
        with pytest.raises(probatio.Invalid):
            await hass.services.async_call(
                DOMAIN,
                SERVICE_ADD_WEBCAL,
                {ATTR_DEVICE_ID: kitchen_frame.id, **bad_schema},
                blocking=True,
            )

    for bad_fields in ({"url": "override"}, {"frame_id": "x"}, {"self": "x"}, {"": "x"}, {1: "x"}):
        with pytest.raises(HomeAssistantError, match="not a valid setting name"):
            await hass.services.async_call(
                DOMAIN,
                SERVICE_ADD_WEBCAL,
                {
                    ATTR_DEVICE_ID: kitchen_frame.id,
                    ATTR_URL: "https://example.com/a.ics",
                    ATTR_FIELDS: bad_fields,
                },
                blocking=True,
            )

    mock_client.get_calendar_accounts.side_effect = ApiError(500, "boom")
    with pytest.raises(HomeAssistantError, match="Could not load Skylight calendar accounts"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_GET_CALENDAR_ACCOUNTS,
            {ATTR_DEVICE_ID: kitchen_frame.id},
            blocking=True,
            return_response=True,
        )

    mock_client.add_webcal.side_effect = ApiError(422, "bad feed")
    with pytest.raises(HomeAssistantError, match="Could not subscribe to the WebCal URL"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_ADD_WEBCAL,
            {ATTR_DEVICE_ID: kitchen_frame.id, ATTR_URL: "https://example.com/a.ics"},
            blocking=True,
        )

    coordinator.async_request_refresh.assert_not_awaited()


async def test_event_notification_settings_actions(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """`get_event_notification_settings` and `update_event_notification_settings` work."""
    mock_client.get_event_notification_settings.return_value = {"enabled": True}
    mock_client.update_event_notification_settings.return_value = {"enabled": False}
    await setup_integration(hass, mock_config_entry)
    frame_entry = device_registry.async_get_device_by_identifier(
        (DOMAIN, FRAME_ID), mock_config_entry.entry_id
    )
    assert frame_entry is not None

    assert await hass.services.async_call(
        DOMAIN,
        SERVICE_GET_EVENT_NOTIFICATION_SETTINGS,
        {ATTR_DEVICE_ID: frame_entry.id},
        blocking=True,
        return_response=True,
    ) == {"settings": {"enabled": True}}

    mock_client.get_event_notification_settings.return_value = None
    assert await hass.services.async_call(
        DOMAIN,
        SERVICE_GET_EVENT_NOTIFICATION_SETTINGS,
        {ATTR_DEVICE_ID: frame_entry.id},
        blocking=True,
        return_response=True,
    ) == {"settings": {}}

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_GET_EVENT_NOTIFICATION_SETTINGS,
            {ATTR_DEVICE_ID: frame_entry.id},
            blocking=True,
            return_response=False,
        )

    updated = await hass.services.async_call(
        DOMAIN,
        SERVICE_UPDATE_EVENT_NOTIFICATION_SETTINGS,
        {ATTR_DEVICE_ID: frame_entry.id, ATTR_SETTINGS: {"enabled": False}},
        blocking=True,
        return_response=True,
    )
    mock_client.update_event_notification_settings.assert_awaited_once_with(FRAME_ID, enabled=False)
    assert updated == {"settings": {"enabled": False}}

    mock_client.update_event_notification_settings.return_value = None
    assert await hass.services.async_call(
        DOMAIN,
        SERVICE_UPDATE_EVENT_NOTIFICATION_SETTINGS,
        {ATTR_DEVICE_ID: frame_entry.id, ATTR_SETTINGS: {"enabled": True}},
        blocking=True,
        return_response=True,
    ) == {"settings": {}}

    assert (
        await hass.services.async_call(
            DOMAIN,
            SERVICE_UPDATE_EVENT_NOTIFICATION_SETTINGS,
            {ATTR_DEVICE_ID: frame_entry.id, ATTR_SETTINGS: {"enabled": True}},
            blocking=True,
            return_response=False,
        )
        is None
    )

    with pytest.raises(HomeAssistantError, match="at least one field"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_UPDATE_EVENT_NOTIFICATION_SETTINGS,
            {ATTR_DEVICE_ID: frame_entry.id, ATTR_SETTINGS: {}},
            blocking=True,
        )

    with pytest.raises(HomeAssistantError, match="not a valid setting name"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_UPDATE_EVENT_NOTIFICATION_SETTINGS,
            {ATTR_DEVICE_ID: frame_entry.id, ATTR_SETTINGS: {"frame_id": "x"}},
            blocking=True,
        )

    with pytest.raises(probatio.Invalid):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_UPDATE_EVENT_NOTIFICATION_SETTINGS,
            {ATTR_DEVICE_ID: frame_entry.id, ATTR_SETTINGS: "bad"},
            blocking=True,
        )

    mock_client.get_event_notification_settings.side_effect = ApiError(500, "boom")
    with pytest.raises(HomeAssistantError, match="Could not load Skylight event notification"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_GET_EVENT_NOTIFICATION_SETTINGS,
            {ATTR_DEVICE_ID: frame_entry.id},
            blocking=True,
            return_response=True,
        )

    mock_client.update_event_notification_settings.side_effect = ApiError(422, "bad")
    with pytest.raises(HomeAssistantError, match="Could not update Skylight event notification"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_UPDATE_EVENT_NOTIFICATION_SETTINGS,
            {ATTR_DEVICE_ID: frame_entry.id, ATTR_SETTINGS: {"enabled": False}},
            blocking=True,
        )
