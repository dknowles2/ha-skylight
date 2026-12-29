"""Tests for Skylight calendar countdown sensor and get_countdowns action."""

from __future__ import annotations

from dataclasses import replace
from unittest.mock import AsyncMock

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import ATTR_ENTITY_ID, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.util import dt as dt_util
from pyskylight.models import CalendarEvent
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.skylight.const import (
    ATTR_DEVICE_ID,
    ATTR_POINTS,
    DOMAIN,
    SERVICE_AWARD_POINTS,
    SERVICE_DEDUCT_POINTS,
    SERVICE_GET_COUNTDOWNS,
)

from .conftest import (
    DEVICE_ID,
    FRAME_ID,
    SECOND_FRAME_ID,
    _event,
    _frame,
    async_poll,
    setup_integration,
)

NEXT_COUNTDOWN = "sensor.kitchen_next_countdown"


@pytest.mark.freeze_time("2026-08-07 12:00:00+00:00")
async def test_next_countdown_sensor_reports_days_and_compact_attributes(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """The countdown sensor picks the soonest upcoming countdown with compact attributes."""
    mock_client.get_countdowns.return_value = [
        _event(
            "past",
            "Yesterday",
            "2026-08-06T00:00:00+00:00",
            "2026-08-07T00:00:00+00:00",
            all_day=True,
        ),
        _event(
            "later",
            "Vacation",
            "2026-08-17T00:00:00+00:00",
            "2026-08-18T00:00:00+00:00",
            all_day=True,
            description="Long notes that belong in get_countdowns, not state attributes.",
        ),
        _event(
            "soon_b",
            "zeta Party",
            "2026-08-09T18:00:00+00:00",
            "2026-08-09T20:00:00+00:00",
            all_day=False,
            location="Park",
        ),
        _event(
            "soon_a",
            "Alpha Party",
            "2026-08-09T18:00:00+00:00",
            "2026-08-09T20:00:00+00:00",
            all_day=False,
        ),
        CalendarEvent.from_resource(
            {"type": "calendar_event", "id": "malformed", "attributes": {"summary": "No start"}}
        ),
    ]
    await setup_integration(hass, mock_config_entry)

    mock_client.get_countdowns.assert_awaited_once_with(FRAME_ID, "America/New_York")
    state = hass.states.get(NEXT_COUNTDOWN)
    assert state is not None
    assert state.state == "2"
    assert state.attributes["event"] == "Alpha Party"
    assert state.attributes["date"] == "2026-08-09"
    assert [c["id"] for c in state.attributes["countdowns"]] == ["soon_a", "soon_b", "later"]
    # Compact rows omit arbitrary free-text description to stay under HA's 16 KB attribute cap.
    assert "description" not in state.attributes["countdowns"][2]


@pytest.mark.freeze_time("2026-08-07 12:00:00+00:00")
async def test_next_countdown_today_past_only_and_empty(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Today reports 0 days; past-only and empty countdowns report unknown."""
    mock_client.get_countdowns.return_value = [
        _event(
            "today",
            "Launch Day",
            "2026-08-07T00:00:00+00:00",
            "2026-08-08T00:00:00+00:00",
            all_day=True,
        )
    ]
    await setup_integration(hass, mock_config_entry)
    assert hass.states.get(NEXT_COUNTDOWN).state == "0"

    mock_client.get_countdowns.return_value = [
        _event(
            "past",
            "Yesterday",
            "2026-08-06T00:00:00+00:00",
            "2026-08-07T00:00:00+00:00",
            all_day=True,
        )
    ]
    await async_poll(hass, freezer)
    state = hass.states.get(NEXT_COUNTDOWN)
    assert state is not None
    assert state.state == STATE_UNKNOWN
    assert state.attributes["event"] is None
    assert state.attributes["date"] is None
    assert state.attributes["countdowns"] == []

    mock_client.get_countdowns.return_value = []
    await async_poll(hass, freezer)
    assert hass.states.get(NEXT_COUNTDOWN).state == STATE_UNKNOWN


@pytest.mark.freeze_time("2026-08-08 02:00:00+00:00")
async def test_countdown_respects_frame_timezone_and_utc_all_day_boundaries(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """UTC date vs local date differences and Berlin local-midnight UTC all-day events decode."""
    # 2026-08-08 02:00Z is 2026-08-07 22:00 in America/New_York.
    mock_client.get_countdowns.return_value = [
        _event(
            "timed",
            "Late Night",
            "2026-08-08T03:00:00+00:00",  # 23:00 EDT on Aug 7 -> 0 days remaining
            "2026-08-08T04:00:00+00:00",
            all_day=False,
        ),
        CalendarEvent.from_resource(
            {
                "type": "calendar_event",
                "id": "naive",
                "attributes": {
                    "summary": None,
                    "starts_at": "2026-08-09T10:00:00",
                    "ends_at": None,
                    "all_day": False,
                },
            }
        ),
    ]
    await setup_integration(hass, mock_config_entry)

    state = hass.states.get(NEXT_COUNTDOWN)
    assert state is not None
    assert state.state == "0"
    assert state.attributes["countdowns"][0]["date"] == "2026-08-07"
    assert state.attributes["countdowns"][1]["date"] == "2026-08-09"
    assert state.attributes["countdowns"][1]["days_remaining"] == 2
    assert state.attributes["countdowns"][1]["summary"] == ""


@pytest.mark.freeze_time("2026-08-07 23:00:00+00:00")
async def test_countdown_all_day_east_of_utc_and_missing_frame_timezone(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """East-of-UTC all-day boundaries decode properly, and missing timezone uses HA default."""
    # First: Europe/Berlin at 2026-08-07 23:00Z is 2026-08-08 01:00 CEST.
    # An all-day event for Aug 12 encoded as Berlin local midnight in UTC is 2026-08-11T22:00:00Z.
    mock_client.get_frames.return_value = [_frame(timezone="Europe/Berlin")]
    mock_client.get_countdowns.return_value = [
        _event(
            "berlin",
            "Holiday",
            "2026-08-11T22:00:00+00:00",
            "2026-08-12T22:00:00+00:00",
            all_day=True,
        )
    ]
    await setup_integration(hass, mock_config_entry)
    assert hass.states.get(NEXT_COUNTDOWN).state == "4"
    assert hass.states.get(NEXT_COUNTDOWN).attributes["date"] == "2026-08-12"

    # Second: frame.timezone is None -> falls back to dt_util.DEFAULT_TIME_ZONE consistently
    # for both `today` and `target`, ignoring an unrelated event.timezone.
    mock_client.get_frames.return_value = [_frame(timezone=None)]
    mock_client.get_countdowns.return_value = [
        _event(
            "default_tz",
            "Soon",
            "2026-08-08T01:00:00+00:00",
            "2026-08-08T02:00:00+00:00",
            all_day=False,
            timezone="Europe/Berlin",
        )
    ]
    await async_poll(hass, freezer)
    mock_client.get_countdowns.assert_awaited_with(FRAME_ID, str(dt_util.DEFAULT_TIME_ZONE))
    # Default HA test timezone is US/Pacific: 2026-08-07 23:00Z = Aug 7 16:00 PDT,
    # 2026-08-08 01:00Z = Aug 7 18:00 PDT -> 0 days remaining.
    assert hass.states.get(NEXT_COUNTDOWN).state == "0"


@pytest.mark.freeze_time("2026-08-07 12:00:00+00:00")
async def test_countdown_sensor_refuses_points_actions(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Points actions are registered on the whole sensor platform and must refuse countdowns."""
    await setup_integration(hass, mock_config_entry)

    for service in (SERVICE_AWARD_POINTS, SERVICE_DEDUCT_POINTS):
        with pytest.raises(HomeAssistantError, match="not a reward points sensor"):
            await hass.services.async_call(
                DOMAIN,
                service,
                {ATTR_ENTITY_ID: NEXT_COUNTDOWN, ATTR_POINTS: 1},
                blocking=True,
            )


@pytest.mark.freeze_time("2026-08-07 12:00:00+00:00")
async def test_get_countdowns_action_accepts_frame_or_display_and_includes_details(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """`skylight.get_countdowns` returns full details and works on frame or display targets."""
    mock_client.get_countdowns.return_value = [
        _event(
            "past",
            "Past Event",
            "2026-08-05T00:00:00+00:00",
            "2026-08-06T00:00:00+00:00",
            all_day=True,
            description="Past notes",
            location="Home",
        ),
        CalendarEvent.from_resource(
            {
                "type": "calendar_event",
                "id": "future",
                "attributes": {
                    "summary": "Vacation",
                    "starts_at": "2026-08-17T00:00:00+00:00",
                    "ends_at": None,
                    "all_day": True,
                },
            }
        ),
    ]
    await setup_integration(hass, mock_config_entry)

    frame_entry = device_registry.async_get_device_by_identifier(
        (DOMAIN, FRAME_ID), mock_config_entry.entry_id
    )
    display_entry = device_registry.async_get_device_by_identifier(
        (DOMAIN, f"device_{DEVICE_ID}"), mock_config_entry.entry_id
    )
    assert frame_entry is not None
    assert display_entry is not None

    for target in (frame_entry.id, display_entry.id):
        response = await hass.services.async_call(
            DOMAIN,
            SERVICE_GET_COUNTDOWNS,
            {ATTR_DEVICE_ID: target},
            blocking=True,
            return_response=True,
        )
        assert response is not None
        assert [c["id"] for c in response["countdowns"]] == ["past", "future"]
        assert response["countdowns"][0]["days_remaining"] == -2
        assert response["countdowns"][0]["description"] == "Past notes"
        assert response["countdowns"][0]["location"] == "Home"
        assert response["countdowns"][1]["days_remaining"] == 10
        assert response["countdowns"][1]["ends_at"] is None

    # SupportsResponse.ONLY rejects calls without return_response=True.
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_GET_COUNTDOWNS,
            {ATTR_DEVICE_ID: frame_entry.id},
            blocking=True,
            return_response=False,
        )


@pytest.mark.freeze_time("2026-08-07 12:00:00+00:00")
async def test_get_countdowns_empty_and_multi_frame_isolation(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
    two_frames: list,
) -> None:
    """Empty countdowns return an empty list and multi-frame countdowns stay isolated."""
    mock_client.get_frames.return_value = two_frames
    mock_client.get_countdowns.side_effect = lambda fid, _tz: (
        []
        if fid == FRAME_ID
        else [
            _event(
                "playroom_cd",
                "Camp",
                "2026-08-10T00:00:00+00:00",
                "2026-08-11T00:00:00+00:00",
                all_day=True,
            )
        ]
    )
    await setup_integration(hass, mock_config_entry)

    assert hass.states.get(NEXT_COUNTDOWN).state == STATE_UNKNOWN
    assert hass.states.get("sensor.playroom_next_countdown").state == "3"

    kitchen_frame = device_registry.async_get_device_by_identifier(
        (DOMAIN, FRAME_ID), mock_config_entry.entry_id
    )
    playroom_frame = device_registry.async_get_device_by_identifier(
        (DOMAIN, SECOND_FRAME_ID), mock_config_entry.entry_id
    )
    assert kitchen_frame is not None
    assert playroom_frame is not None

    kitchen_resp = await hass.services.async_call(
        DOMAIN,
        SERVICE_GET_COUNTDOWNS,
        {ATTR_DEVICE_ID: kitchen_frame.id},
        blocking=True,
        return_response=True,
    )
    playroom_resp = await hass.services.async_call(
        DOMAIN,
        SERVICE_GET_COUNTDOWNS,
        {ATTR_DEVICE_ID: playroom_frame.id},
        blocking=True,
        return_response=True,
    )
    assert kitchen_resp == {"countdowns": []}
    assert [c["id"] for c in playroom_resp["countdowns"]] == ["playroom_cd"]


async def test_get_countdowns_action_error_cases(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """Unknown, foreign, malformed, missing, and unloaded targets fail cleanly."""
    await setup_integration(hass, mock_config_entry)
    frame_entry = device_registry.async_get_device_by_identifier(
        (DOMAIN, FRAME_ID), mock_config_entry.entry_id
    )
    assert frame_entry is not None

    other_entry = MockConfigEntry(domain="other_domain", unique_id="other")
    other_entry.add_to_hass(hass)
    foreign_device = device_registry.async_get_or_create(
        config_entry_id=other_entry.entry_id,
        identifiers={("other_domain", "1")},
    )
    empty_id_device = device_registry.async_get_or_create(
        config_entry_id=mock_config_entry.entry_id,
        identifiers={("other_domain", "2")},
    )
    blank_suffix_device = device_registry.async_get_or_create(
        config_entry_id=mock_config_entry.entry_id,
        identifiers={(DOMAIN, "device_")},
    )

    for bad_id in ("nonexistent", foreign_device.id, empty_id_device.id, blank_suffix_device.id):
        with pytest.raises(HomeAssistantError, match="not a Skylight frame or display"):
            await hass.services.async_call(
                DOMAIN,
                SERVICE_GET_COUNTDOWNS,
                {ATTR_DEVICE_ID: bad_id},
                blocking=True,
                return_response=True,
            )

    # Loaded entry, frame missing from coordinator data.
    mock_config_entry.runtime_data.async_set_updated_data({})
    with pytest.raises(HomeAssistantError, match="not currently loaded"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_GET_COUNTDOWNS,
            {ATTR_DEVICE_ID: frame_entry.id},
            blocking=True,
            return_response=True,
        )

    # Unloaded config entry.
    display_entry = device_registry.async_get_device_by_identifier(
        (DOMAIN, f"device_{DEVICE_ID}"), mock_config_entry.entry_id
    )
    assert display_entry is not None
    await hass.config_entries.async_unload(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    with pytest.raises(HomeAssistantError, match="not currently loaded"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_GET_COUNTDOWNS,
            {ATTR_DEVICE_ID: display_entry.id},
            blocking=True,
            return_response=True,
        )


@pytest.mark.freeze_time("2026-08-07 12:00:00+00:00")
async def test_get_countdowns_handles_display_missing_from_loaded_frame(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """A display not in any loaded frame's devices raises frame_not_loaded."""
    await setup_integration(hass, mock_config_entry)
    display_entry = device_registry.async_get_device_by_identifier(
        (DOMAIN, f"device_{DEVICE_ID}"), mock_config_entry.entry_id
    )
    assert display_entry is not None

    frame_data = mock_config_entry.runtime_data.data[FRAME_ID]
    mock_config_entry.runtime_data.async_set_updated_data(
        {FRAME_ID: replace(frame_data, devices=[])}
    )
    with pytest.raises(HomeAssistantError, match="not currently loaded"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_GET_COUNTDOWNS,
            {ATTR_DEVICE_ID: display_entry.id},
            blocking=True,
            return_response=True,
        )
