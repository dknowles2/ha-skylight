"""Tests for Skylight reward management actions (create, delete, unredeem)."""

from __future__ import annotations

from dataclasses import replace
from unittest.mock import AsyncMock

import probatio
import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
from pyskylight.exceptions import ApiError
from pyskylight.models import Reward
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.skylight.const import (
    ATTR_DESCRIPTION,
    ATTR_DEVICE_ID,
    ATTR_EMOJI_ICON,
    ATTR_NAME,
    ATTR_POINT_VALUE,
    ATTR_PROFILES,
    ATTR_RESPAWN_ON_REDEMPTION,
    ATTR_REWARD_ID,
    DOMAIN,
    SERVICE_CREATE_REWARDS,
    SERVICE_DELETE_REWARD,
    SERVICE_UNREDEEM_REWARD,
)

from .conftest import (
    BUCKET_CATEGORY_ID,
    CATEGORY_ID,
    DEVICE_ID,
    FRAME_ID,
    OTHER_CATEGORY_ID,
    SECOND_FRAME_ID,
    _reward,
    async_poll,
    setup_integration,
)


@pytest.mark.freeze_time("2026-08-07 12:00:00+00:00")
async def test_create_delete_unredeem_reward_actions_and_entity_reconciler(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """Reward actions update entities via reconciler without emitting spurious events."""
    created = [
        Reward.from_resource(
            {
                "type": "reward",
                "id": "950",
                "attributes": {
                    "name": "Ice cream",
                    "description": "One scoop",
                    "emoji_icon": "🍦",
                    "point_value": 15,
                    "redeemed_at": None,
                    "respawn_on_redemption": True,
                },
                "relationships": {"category": {"data": {"type": "category", "id": CATEGORY_ID}}},
            }
        ),
        Reward.from_resource(
            {
                "type": "reward",
                "id": "951",
                "attributes": {"name": None, "point_value": 15, "redeemed_at": None},
                "relationships": {
                    "category": {"data": {"type": "category", "id": OTHER_CATEGORY_ID}}
                },
            }
        ),
    ]
    mock_client.create_rewards.return_value = created
    await setup_integration(hass, mock_config_entry)
    display_entry = device_registry.async_get_device_by_identifier(
        (DOMAIN, f"device_{DEVICE_ID}"), mock_config_entry.entry_id
    )
    assert display_entry is not None
    assert hass.states.get("event.kitchen_reward_redeemed").state == STATE_UNKNOWN

    coordinator = mock_config_entry.runtime_data
    coordinator.async_request_refresh = AsyncMock()

    resp = await hass.services.async_call(
        DOMAIN,
        SERVICE_CREATE_REWARDS,
        {
            ATTR_DEVICE_ID: display_entry.id,
            ATTR_NAME: "  Ice cream  ",
            ATTR_POINT_VALUE: 15,
            ATTR_PROFILES: ["Alex", OTHER_CATEGORY_ID, CATEGORY_ID],
            ATTR_DESCRIPTION: "One scoop",
            ATTR_EMOJI_ICON: "🍦",
            ATTR_RESPAWN_ON_REDEMPTION: True,
        },
        blocking=True,
        return_response=True,
    )
    await hass.async_block_till_done()
    mock_client.create_rewards.assert_awaited_once_with(
        FRAME_ID,
        "Ice cream",
        15,
        [CATEGORY_ID, OTHER_CATEGORY_ID],
        description="One scoop",
        emoji_icon="🍦",
        respawn_on_redemption=True,
    )
    assert [r["id"] for r in resp["rewards"]] == ["950", "951"]
    assert resp["rewards"][0]["name"] == "Ice cream"
    assert resp["rewards"][1]["name"] == ""
    assert {"950", "951"} <= {r.id for r in coordinator.data[FRAME_ID].rewards}
    coordinator.async_request_refresh.assert_awaited_once()
    # _RewardReconciler builds the new reward's number entity without emitting a redemption event.
    assert hass.states.get("number.kitchen_alex_ice_cream").state == "15"
    assert hass.states.get("event.kitchen_reward_redeemed").state == STATE_UNKNOWN

    # Second create_rewards call: point_value=0, scalar profile, falsy optional fields, no response.
    mock_client.create_rewards.reset_mock()
    coordinator.async_request_refresh.reset_mock()
    no_resp = await hass.services.async_call(
        DOMAIN,
        SERVICE_CREATE_REWARDS,
        {
            ATTR_DEVICE_ID: display_entry.id,
            ATTR_NAME: "Ice cream",
            ATTR_POINT_VALUE: 0,
            ATTR_PROFILES: "Sam",
            ATTR_DESCRIPTION: "",
            ATTR_EMOJI_ICON: "",
            ATTR_RESPAWN_ON_REDEMPTION: False,
        },
        blocking=True,
        return_response=False,
    )
    assert no_resp is None
    mock_client.create_rewards.assert_awaited_once_with(
        FRAME_ID,
        "Ice cream",
        0,
        [OTHER_CATEGORY_ID],
        description="",
        emoji_icon="",
        respawn_on_redemption=False,
    )
    assert len([r for r in coordinator.data[FRAME_ID].rewards if r.id == "950"]) == 1
    coordinator.async_request_refresh.assert_awaited_once()

    # Empty created response skips no-op async_set_updated_data.
    mock_client.create_rewards.reset_mock()
    mock_client.create_rewards.return_value = []
    coordinator.async_request_refresh.reset_mock()
    await hass.services.async_call(
        DOMAIN,
        SERVICE_CREATE_REWARDS,
        {
            ATTR_DEVICE_ID: display_entry.id,
            ATTR_NAME: "Nothing",
            ATTR_POINT_VALUE: 1,
            ATTR_PROFILES: ["Alex"],
        },
        blocking=True,
    )
    coordinator.async_request_refresh.assert_awaited_once()

    # Delete an active reward ("900") splices it out and marks its number entity unavailable.
    coordinator.async_request_refresh.reset_mock()
    await hass.services.async_call(
        DOMAIN,
        SERVICE_DELETE_REWARD,
        {ATTR_DEVICE_ID: display_entry.id, ATTR_REWARD_ID: " 900 "},
        blocking=True,
    )
    mock_client.delete_reward.assert_awaited_once_with(FRAME_ID, "900")
    assert "900" not in {r.id for r in coordinator.data[FRAME_ID].rewards}
    assert hass.states.get("number.kitchen_alex_extra_screen_time").state == STATE_UNAVAILABLE
    coordinator.async_request_refresh.assert_awaited_once()

    # Deleting an unmatched reward id skips no-op splice and still requests refresh.
    coordinator.async_request_refresh.reset_mock()
    await hass.services.async_call(
        DOMAIN,
        SERVICE_DELETE_REWARD,
        {ATTR_DEVICE_ID: display_entry.id, ATTR_REWARD_ID: "not-present"},
        blocking=True,
    )
    coordinator.async_request_refresh.assert_awaited_once()

    # Unredeem reward calls pyskylight and requests a refresh.
    coordinator.async_request_refresh.reset_mock()
    await hass.services.async_call(
        DOMAIN,
        SERVICE_UNREDEEM_REWARD,
        {ATTR_DEVICE_ID: display_entry.id, ATTR_REWARD_ID: " 901 "},
        blocking=True,
    )
    mock_client.unredeem_reward.assert_awaited_once_with(FRAME_ID, "901")
    coordinator.async_request_refresh.assert_awaited_once()


@pytest.mark.freeze_time("2026-08-07 12:00:00+00:00")
async def test_unredeem_then_re_redeem_fires_reward_event(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
    rewards: list[Reward],
    freezer: FrozenDateTimeFactory,
) -> None:
    """Unredeeming a reward and refreshing re-arms `reward_redeemed` for a later redemption."""
    await setup_integration(hass, mock_config_entry)
    frame_entry = device_registry.async_get_device_by_identifier(
        (DOMAIN, FRAME_ID), mock_config_entry.entry_id
    )
    assert frame_entry is not None
    assert hass.states.get("event.kitchen_reward_redeemed").state == STATE_UNKNOWN

    # Unredeem "901" and poll: reward comes back unredeemed, clearing it from _seen.
    mock_client.get_rewards.return_value = [
        rewards[0],
        replace(rewards[1], redeemed_at=None),
        rewards[2],
    ]
    await hass.services.async_call(
        DOMAIN,
        SERVICE_UNREDEEM_REWARD,
        {ATTR_DEVICE_ID: frame_entry.id, ATTR_REWARD_ID: "901"},
        blocking=True,
    )
    await async_poll(hass, freezer)
    assert hass.states.get("event.kitchen_reward_redeemed").state == STATE_UNKNOWN

    # Redeeming "901" later fires the event again.
    mock_client.get_rewards.return_value = [
        rewards[0],
        _reward("901", "Pizza night", 25, CATEGORY_ID, redeemed_at="2026-08-07T12:05:00Z"),
        rewards[2],
    ]
    await async_poll(hass, freezer)
    event_state = hass.states.get("event.kitchen_reward_redeemed")
    assert event_state.attributes["event_type"] == "redeemed"
    assert event_state.attributes["reward_id"] == "901"


async def test_reward_actions_multi_frame_isolation(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
    two_frames: list,
) -> None:
    """Reward actions target the owning frame in a multi-frame household."""
    mock_client.get_frames.return_value = two_frames
    mock_client.create_rewards.return_value = [_reward("960", "Movie", 10, CATEGORY_ID)]
    await setup_integration(hass, mock_config_entry)

    playroom = device_registry.async_get_device_by_identifier(
        (DOMAIN, SECOND_FRAME_ID), mock_config_entry.entry_id
    )
    assert playroom is not None
    await hass.services.async_call(
        DOMAIN,
        SERVICE_CREATE_REWARDS,
        {
            ATTR_DEVICE_ID: playroom.id,
            ATTR_NAME: "Movie",
            ATTR_POINT_VALUE: 10,
            ATTR_PROFILES: ["Alex"],
        },
        blocking=True,
    )
    mock_client.create_rewards.assert_awaited_once_with(SECOND_FRAME_ID, "Movie", 10, [CATEGORY_ID])


async def test_reward_actions_validation_errors_and_vanished_frame(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """Schema validation, blank inputs, API errors, and vanished frames are handled cleanly."""
    await setup_integration(hass, mock_config_entry)
    frame_entry = device_registry.async_get_device_by_identifier(
        (DOMAIN, FRAME_ID), mock_config_entry.entry_id
    )
    assert frame_entry is not None
    coordinator = mock_config_entry.runtime_data
    coordinator.async_request_refresh = AsyncMock()

    for bad_create in (
        {ATTR_DEVICE_ID: frame_entry.id, ATTR_NAME: "", ATTR_POINT_VALUE: 5, ATTR_PROFILES: ["A"]},
        {
            ATTR_DEVICE_ID: frame_entry.id,
            ATTR_NAME: "X",
            ATTR_POINT_VALUE: -1,
            ATTR_PROFILES: ["A"],
        },
        {ATTR_DEVICE_ID: frame_entry.id, ATTR_NAME: "X", ATTR_POINT_VALUE: 5, ATTR_PROFILES: []},
    ):
        with pytest.raises(probatio.Invalid):
            await hass.services.async_call(
                DOMAIN, SERVICE_CREATE_REWARDS, bad_create, blocking=True
            )

    for service in (SERVICE_DELETE_REWARD, SERVICE_UNREDEEM_REWARD):
        with pytest.raises(probatio.Invalid):
            await hass.services.async_call(
                DOMAIN,
                service,
                {ATTR_DEVICE_ID: frame_entry.id, ATTR_REWARD_ID: ""},
                blocking=True,
            )
        with pytest.raises(ServiceValidationError):
            await hass.services.async_call(
                DOMAIN,
                service,
                {ATTR_DEVICE_ID: frame_entry.id, ATTR_REWARD_ID: "900"},
                blocking=True,
                return_response=True,
            )

    with pytest.raises(HomeAssistantError, match="reward name cannot be blank"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_CREATE_REWARDS,
            {
                ATTR_DEVICE_ID: frame_entry.id,
                ATTR_NAME: "   ",
                ATTR_POINT_VALUE: 5,
                ATTR_PROFILES: ["Alex"],
            },
            blocking=True,
        )

    for bad_profile in ("   ", "Nobody", BUCKET_CATEGORY_ID):
        with pytest.raises(HomeAssistantError, match="No Skylight family profile matches"):
            await hass.services.async_call(
                DOMAIN,
                SERVICE_CREATE_REWARDS,
                {
                    ATTR_DEVICE_ID: frame_entry.id,
                    ATTR_NAME: "X",
                    ATTR_POINT_VALUE: 5,
                    ATTR_PROFILES: [bad_profile],
                },
                blocking=True,
            )

    for service in (SERVICE_DELETE_REWARD, SERVICE_UNREDEEM_REWARD):
        with pytest.raises(HomeAssistantError, match="reward id cannot be blank"):
            await hass.services.async_call(
                DOMAIN,
                service,
                {ATTR_DEVICE_ID: frame_entry.id, ATTR_REWARD_ID: "   "},
                blocking=True,
            )

    mock_client.create_rewards.assert_not_awaited()
    mock_client.delete_reward.assert_not_awaited()
    mock_client.unredeem_reward.assert_not_awaited()

    initial_ids = [r.id for r in coordinator.data[FRAME_ID].rewards]

    mock_client.create_rewards.side_effect = ApiError(422, "bad")
    with pytest.raises(HomeAssistantError, match="Could not create the Skylight reward"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_CREATE_REWARDS,
            {
                ATTR_DEVICE_ID: frame_entry.id,
                ATTR_NAME: "X",
                ATTR_POINT_VALUE: 5,
                ATTR_PROFILES: ["Alex"],
            },
            blocking=True,
        )

    mock_client.delete_reward.side_effect = ApiError(500, "boom")
    with pytest.raises(HomeAssistantError, match="Could not delete the Skylight reward"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_DELETE_REWARD,
            {ATTR_DEVICE_ID: frame_entry.id, ATTR_REWARD_ID: "900"},
            blocking=True,
        )

    mock_client.unredeem_reward.side_effect = ApiError(400, "not redeemed")
    with pytest.raises(HomeAssistantError, match="Could not undo the Skylight reward redemption"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_UNREDEEM_REWARD,
            {ATTR_DEVICE_ID: frame_entry.id, ATTR_REWARD_ID: "900"},
            blocking=True,
        )

    assert [r.id for r in coordinator.data[FRAME_ID].rewards] == initial_ids
    coordinator.async_request_refresh.assert_not_awaited()

    # Vanished frame during create_rewards and delete_reward does not crash and still refreshes.
    snapshot_data = dict(coordinator.data)

    async def _drop_create(*_args: object, **_kwargs: object) -> list[Reward]:
        coordinator.async_set_updated_data({})
        return [_reward("999", "Ghost", 5, CATEGORY_ID)]

    async def _drop_delete(*_args: object, **_kwargs: object) -> None:
        coordinator.async_set_updated_data({})

    mock_client.create_rewards.side_effect = _drop_create
    await hass.services.async_call(
        DOMAIN,
        SERVICE_CREATE_REWARDS,
        {
            ATTR_DEVICE_ID: frame_entry.id,
            ATTR_NAME: "Ghost",
            ATTR_POINT_VALUE: 5,
            ATTR_PROFILES: ["Alex"],
        },
        blocking=True,
    )
    assert coordinator.data == {}
    assert coordinator.async_request_refresh.await_count == 1

    coordinator.async_set_updated_data(snapshot_data)
    mock_client.delete_reward.side_effect = _drop_delete
    await hass.services.async_call(
        DOMAIN,
        SERVICE_DELETE_REWARD,
        {ATTR_DEVICE_ID: frame_entry.id, ATTR_REWARD_ID: "900"},
        blocking=True,
    )
    assert coordinator.data == {}
    assert coordinator.async_request_refresh.await_count == 2
