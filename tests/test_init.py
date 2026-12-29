"""Tests for setting up and tearing down the Skylight config entry."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import aiohttp
import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from pyskylight import SkylightAuth
from pyskylight.exceptions import ApiError, AuthenticationError, NotAuthorizedError
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
)

from custom_components.skylight.auth import token_to_dict
from custom_components.skylight.const import (
    CONF_DEVICE_FINGERPRINT,
    CONF_TOKEN,
    DOMAIN,
    TOLERATED_FAILURES,
)

from .conftest import FRAME_ID, SECOND_FRAME_ID, TOKEN, async_poll, setup_integration


async def test_setup_and_unload(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    """The entry loads, then unloads cleanly."""
    await setup_integration(hass, mock_config_entry)
    assert mock_config_entry.state is ConfigEntryState.LOADED

    assert await hass.config_entries.async_unload(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert mock_config_entry.state is ConfigEntryState.NOT_LOADED


async def test_device_registered_per_frame(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """Each frame becomes one device."""
    await setup_integration(hass, mock_config_entry)

    device = device_registry.async_get_device_by_identifier(
        (DOMAIN, FRAME_ID), mock_config_entry.entry_id
    )
    assert device is not None
    assert device.manufacturer == "Skylight"
    assert device.name == "Kitchen"
    assert device.model == "15-CAL-2.0"


@pytest.mark.parametrize("error", [ApiError(500, "boom"), ApiError(429, "slow down")])
async def test_api_failure_retries(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    error: Exception,
) -> None:
    """A transient API failure leaves the entry in retry, not failed."""
    mock_client.get_frames.side_effect = error
    await setup_integration(hass, mock_config_entry)
    assert mock_config_entry.state is ConfigEntryState.SETUP_RETRY


@pytest.mark.parametrize(
    "error", [AuthenticationError("nope"), NotAuthorizedError(401, "Invalid token")]
)
async def test_auth_failure_starts_reauth(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    error: Exception,
) -> None:
    """Bad credentials ask the user to re-authenticate rather than retrying."""
    mock_client.get_frames.side_effect = error
    await setup_integration(hass, mock_config_entry)
    assert mock_config_entry.state is ConfigEntryState.SETUP_ERROR

    flows = [
        flow
        for flow in hass.config_entries.flow.async_progress()
        if flow["context"].get("source") == "reauth"
    ]
    assert len(flows) == 1


async def test_polling_updates_state(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    chores: list,
) -> None:
    """State follows the API on the next poll."""
    await setup_integration(hass, mock_config_entry)
    assert hass.states.get("sensor.kitchen_alex_chores_due").state == "2"

    # Alex finishes the dishes.
    mock_client.get_chores.return_value = chores[1:]
    await async_poll(hass, freezer)

    assert hass.states.get("sensor.kitchen_alex_chores_due").state == "1"


async def test_a_single_failed_poll_keeps_the_last_state(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Skylight returns the occasional 500; a wall calendar should not blink out."""
    await setup_integration(hass, mock_config_entry)
    assert hass.states.get("sensor.kitchen_alex_chores_due").state == "2"

    mock_client.get_frames.side_effect = ApiError(500, "boom")
    await async_poll(hass, freezer)

    assert hass.states.get("sensor.kitchen_alex_chores_due").state == "2"


@pytest.mark.parametrize("error", [aiohttp.ClientError("connection reset"), TimeoutError()])
async def test_a_network_failure_keeps_the_last_state(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    error: Exception,
) -> None:
    """A dropped connection or timeout is ridden out exactly like a SkylightError.

    `pyskylight` only translates a non-2xx response into a `SkylightError`; a
    connection reset or a timed-out request propagates from `aiohttp` as-is. Without
    catching those too, a single network blip would skip the tolerance machinery
    entirely and blank every entity immediately.
    """
    await setup_integration(hass, mock_config_entry)
    assert hass.states.get("sensor.kitchen_alex_chores_due").state == "2"

    mock_client.get_frames.side_effect = error
    await async_poll(hass, freezer)

    assert hass.states.get("sensor.kitchen_alex_chores_due").state == "2"


async def test_entities_go_unavailable_once_the_failures_persist(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Stale data is a stopgap, not a story: past the tolerance, say so."""
    await setup_integration(hass, mock_config_entry)
    mock_client.get_frames.side_effect = ApiError(500, "boom")

    for _ in range(TOLERATED_FAILURES):
        await async_poll(hass, freezer)
    assert hass.states.get("sensor.kitchen_alex_chores_due").state == "2"

    await async_poll(hass, freezer)

    assert hass.states.get("sensor.kitchen_alex_chores_due").state == "unavailable"


async def test_recovering_resets_the_tolerance(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Failures have to be consecutive; an occasional 500 forever is survivable."""
    await setup_integration(hass, mock_config_entry)

    for _ in range(TOLERATED_FAILURES * 2):
        mock_client.get_frames.side_effect = ApiError(500, "boom")
        await async_poll(hass, freezer)
        mock_client.get_frames.side_effect = None
        await async_poll(hass, freezer)

    assert hass.states.get("sensor.kitchen_alex_chores_due").state == "2"


async def test_an_auth_failure_is_not_ridden_out(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Bad credentials will not fix themselves; holding stale data delays reauth."""
    await setup_integration(hass, mock_config_entry)
    mock_client.get_frames.side_effect = AuthenticationError("nope")

    await async_poll(hass, freezer)

    assert any(
        flow["handler"] == DOMAIN and flow["context"]["source"] == SOURCE_REAUTH
        for flow in hass.config_entries.flow.async_progress()
    )


async def test_one_frame_failing_keeps_its_last_state(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    two_frames: list,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Tolerance is per frame, so a bad frame does not lose its own entities."""
    mock_client.get_frames.return_value = two_frames
    await setup_integration(hass, mock_config_entry)
    assert hass.states.get("sensor.playroom_alex_chores_due").state == "2"

    mock_client.get_categories.side_effect = [
        ApiError(500, "boom"),
        mock_client.get_categories.return_value,
    ]
    await async_poll(hass, freezer)

    assert hass.states.get("sensor.kitchen_alex_chores_due").state == "2"
    assert hass.states.get("sensor.playroom_alex_chores_due").state == "2"


async def test_one_frame_failing_does_not_blank_the_others(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    two_frames: list,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """An account can hold several frames; one erroring must not take out the rest."""
    mock_client.get_frames.return_value = two_frames

    def categories_for(frame_id: str) -> list:
        if frame_id == SECOND_FRAME_ID:
            raise ApiError(500, "that frame is having a bad day")
        return mock_client.get_categories.return_value

    mock_client.get_categories.side_effect = categories_for
    await setup_integration(hass, mock_config_entry)

    assert mock_config_entry.state is ConfigEntryState.LOADED
    # The healthy frame is fully present...
    assert hass.states.get("sensor.kitchen_alex_chores_due").state == "2"
    # ...and the broken one simply is not in the snapshot.
    coordinator = mock_config_entry.runtime_data
    assert list(coordinator.data) == [FRAME_ID]
    assert "Could not update Skylight frame 5594280" in caplog.text


async def test_one_frame_timing_out_does_not_blank_the_others(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    two_frames: list,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """One frame's timeout must not abort the other frames' fetches.

    Before frames were isolated from raw transport errors, a `TimeoutError` on one
    frame propagated out of the whole update instead of being caught per-frame,
    taking every other frame down with it.
    """
    mock_client.get_frames.return_value = two_frames

    def categories_for(frame_id: str) -> list:
        if frame_id == SECOND_FRAME_ID:
            raise TimeoutError
        return mock_client.get_categories.return_value

    mock_client.get_categories.side_effect = categories_for
    await setup_integration(hass, mock_config_entry)

    assert mock_config_entry.state is ConfigEntryState.LOADED
    # The healthy frame is fully present...
    assert hass.states.get("sensor.kitchen_alex_chores_due").state == "2"
    # ...and the one that timed out simply is not in the snapshot.
    coordinator = mock_config_entry.runtime_data
    assert list(coordinator.data) == [FRAME_ID]
    assert "Could not update Skylight frame 5594280" in caplog.text


async def test_every_frame_failing_is_an_update_failure(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """If nothing could be fetched, back off rather than report an empty account."""
    mock_client.get_categories.side_effect = ApiError(500, "boom")
    await setup_integration(hass, mock_config_entry)

    assert mock_config_entry.state is ConfigEntryState.SETUP_RETRY


async def test_auth_failure_on_one_frame_starts_reauth(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    two_frames: list,
) -> None:
    """A rejected token is an account-level problem, not a per-frame one."""
    mock_client.get_frames.return_value = two_frames
    mock_client.get_categories.side_effect = NotAuthorizedError(401, "Invalid token")
    await setup_integration(hass, mock_config_entry)

    assert mock_config_entry.state is ConfigEntryState.SETUP_ERROR
    assert [
        flow
        for flow in hass.config_entries.flow.async_progress()
        if flow["context"].get("source") == "reauth"
    ]


async def test_a_frame_recovering_comes_back(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    two_frames: list,
    freezer: FrozenDateTimeFactory,
    categories: list,
) -> None:
    """A frame that failed once reappears on the next successful poll."""
    mock_client.get_frames.return_value = two_frames
    mock_client.get_categories.side_effect = ApiError(500, "boom")
    await setup_integration(hass, mock_config_entry)
    assert mock_config_entry.state is ConfigEntryState.SETUP_RETRY

    mock_client.get_categories.side_effect = None
    mock_client.get_categories.return_value = categories
    await hass.config_entries.async_reload(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    assert mock_config_entry.state is ConfigEntryState.LOADED
    assert sorted(mock_config_entry.runtime_data.data) == sorted([FRAME_ID, SECOND_FRAME_ID])


async def test_a_vanished_frame_does_not_raise_in_any_entity(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Every entity has to survive its frame leaving the snapshot.

    Home Assistant catches exceptions raised while updating listeners and logs
    them, so a crash here fails nothing on its own — which is how a KeyError in
    the calendar entity reached production. The assertion is on the log.

    The calendar is the awkward one: `CalendarEntity._async_write_ha_state`
    reads `self.event` before consulting `available`, so it is the one place a
    missing frame is reached without an availability check in front of it.
    """
    await setup_integration(hass, mock_config_entry)
    entities = hass.states.async_entity_ids()
    assert entities

    caplog.clear()
    # Tolerance keeps the last snapshot for a failure; an account that genuinely
    # no longer has the frame is what drops it.
    mock_client.get_frames.return_value = []
    await async_poll(hass, freezer)

    assert "Unexpected error updating listener" not in caplog.text
    assert "KeyError" not in caplog.text
    for entity_id in entities:
        assert hass.states.get(entity_id).state == "unavailable"


async def test_the_calendar_survives_a_vanished_frame(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Pinned directly, since it is read outside the availability check."""
    await setup_integration(hass, mock_config_entry)
    entity = hass.data["entity_components"]["calendar"].get_entity("calendar.kitchen_calendar")

    mock_client.get_frames.return_value = []
    await async_poll(hass, freezer)

    assert entity.event is None
    # Falls back to Home Assistant's own timezone rather than raising.
    assert entity._timezone


async def test_the_stored_token_is_used_and_new_ones_are_kept(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    """A restart starts from the stored token, and each refreshed one is stored.

    Storing it changes the entry's data, which must not reload the integration:
    that would rebuild every entity each time the token is refreshed.
    """
    mock_config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        mock_config_entry,
        data={**mock_config_entry.data, CONF_TOKEN: token_to_dict(TOKEN)},
    )
    with patch(
        "custom_components.skylight.SkylightAuth", autospec=True, wraps=SkylightAuth
    ) as auth_class:
        await hass.config_entries.async_setup(mock_config_entry.entry_id)
        await hass.async_block_till_done()
    assert mock_config_entry.state is ConfigEntryState.LOADED

    kwargs = auth_class.call_args.kwargs
    assert kwargs["token"] == TOKEN
    # Entries from before the emailed code get a device id on their first start.
    assert kwargs["device_fingerprint"] == mock_config_entry.data[CONF_DEVICE_FINGERPRINT]

    coordinator = mock_config_entry.runtime_data
    refreshed = TOKEN.__class__(access_token="access-2", refresh_token="refresh-2")
    with patch.object(hass.config_entries, "async_reload") as reload:
        kwargs["on_token"](refreshed)
        await hass.async_block_till_done()
    assert mock_config_entry.data[CONF_TOKEN] == token_to_dict(refreshed)
    reload.assert_not_called()
    assert mock_config_entry.runtime_data is coordinator


async def test_changing_the_options_still_reloads(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    """The guard against token-only updates leaves real option changes alone."""
    await setup_integration(hass, mock_config_entry)
    with patch.object(hass.config_entries, "async_reload") as reload:
        hass.config_entries.async_update_entry(mock_config_entry, options={"frames": [FRAME_ID]})
        await hass.async_block_till_done()
    reload.assert_called_once_with(mock_config_entry.entry_id)
