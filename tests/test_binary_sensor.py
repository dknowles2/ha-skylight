"""Tests for device binary sensors, slideshow_style sensor, and device actions."""

from __future__ import annotations

from dataclasses import replace
from unittest.mock import AsyncMock, patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pyskylight.exceptions import ApiError
from pyskylight.models import Device
from pytest_homeassistant_custom_component.common import MockConfigEntry, snapshot_platform
from syrupy.assertion import SnapshotAssertion

from custom_components.skylight.const import (
    ATTR_DEVICE_ID,
    ATTR_NAME,
    DOMAIN,
    SERVICE_DELETE_DEVICE,
    SERVICE_RENAME_DEVICE,
)
from custom_components.skylight.services import async_register_services

from .conftest import DEVICE_ID, FRAME_ID, SECOND_FRAME_ID, async_poll, setup_integration

SLEEPING = "binary_sensor.kitchen_calendar_sleeping"
SLEEP_SCHEDULE = "binary_sensor.kitchen_calendar_sleep_schedule"
ACTIVATED = "binary_sensor.kitchen_calendar_activated"
SLIDESHOW_STYLE = "sensor.kitchen_calendar_slideshow_style"


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_all_binary_sensor_entities(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    snapshot: SnapshotAssertion,
) -> None:
    """Every binary sensor entity is pinned to a snapshot."""
    with patch("custom_components.skylight.PLATFORMS", [Platform.BINARY_SENSOR]):
        await setup_integration(hass, mock_config_entry)

    await snapshot_platform(hass, entity_registry, snapshot, mock_config_entry.entry_id)


async def test_diagnostic_entities_disabled_by_default(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
) -> None:
    """`activated` and `slideshow_style` ship disabled by default."""
    await setup_integration(hass, mock_config_entry)

    activated = entity_registry.async_get(ACTIVATED)
    slideshow_style = entity_registry.async_get(SLIDESHOW_STYLE)
    assert activated is not None
    assert activated.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    assert slideshow_style is not None
    assert slideshow_style.disabled_by is er.RegistryEntryDisabler.INTEGRATION


async def test_binary_sensors_reflect_device_state(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    devices: list[Device],
    freezer: FrozenDateTimeFactory,
    entity_registry_enabled_by_default: None,
) -> None:
    """Binary sensors and slideshow_style track the physical device."""
    await setup_integration(hass, mock_config_entry)

    assert hass.states.get(SLEEPING).state == STATE_OFF
    assert hass.states.get(SLEEP_SCHEDULE).state == STATE_ON
    assert hass.states.get(ACTIVATED).state == STATE_ON
    assert hass.states.get(SLIDESHOW_STYLE).state == "0"

    mock_client.get_devices.return_value = [
        replace(devices[0], currently_sleeping=True, sleep_mode_on=False, slideshow_style=2)
    ]
    await async_poll(hass, freezer)

    assert hass.states.get(SLEEPING).state == STATE_ON
    assert hass.states.get(SLEEP_SCHEDULE).state == STATE_OFF
    assert hass.states.get(SLIDESHOW_STYLE).state == "2"

    mock_client.get_devices.return_value = [
        replace(
            devices[0],
            currently_sleeping=None,
            sleep_mode_on=None,
            activated=None,
            slideshow_style=None,
        )
    ]
    await async_poll(hass, freezer)

    assert hass.states.get(SLEEPING).state == STATE_UNKNOWN
    assert hass.states.get(SLEEP_SCHEDULE).state == STATE_UNKNOWN
    assert hass.states.get(ACTIVATED).state == STATE_UNKNOWN
    assert hass.states.get(SLIDESHOW_STYLE).state == STATE_UNKNOWN

    mock_client.get_devices.return_value = []
    await async_poll(hass, freezer)

    assert hass.states.get(SLEEPING).state == STATE_UNAVAILABLE
    assert hass.states.get(SLEEP_SCHEDULE).state == STATE_UNAVAILABLE
    assert hass.states.get(ACTIVATED).state == STATE_UNAVAILABLE


async def test_rename_device_action(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
    devices: list[Device],
) -> None:
    """Renaming a display calls pyskylight, updates coordinator state, and updates registry."""
    await setup_integration(hass, mock_config_entry)
    device_entry = device_registry.async_get_device_by_identifier(
        (DOMAIN, f"device_{DEVICE_ID}"), mock_config_entry.entry_id
    )
    assert device_entry is not None
    mock_client.rename_device.return_value = replace(devices[0], name="Hallway Display")

    await hass.services.async_call(
        DOMAIN,
        SERVICE_RENAME_DEVICE,
        {ATTR_DEVICE_ID: device_entry.id, ATTR_NAME: "  Hallway Display  "},
        blocking=True,
    )

    mock_client.rename_device.assert_awaited_once_with(FRAME_ID, DEVICE_ID, "Hallway Display")
    updated = device_registry.async_get(device_entry.id)
    assert updated is not None
    assert updated.name == "Hallway Display"


async def test_rename_device_falls_back_to_requested_name(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
    devices: list[Device],
) -> None:
    """If the API echoes no name, the requested name is written to the registry."""
    await setup_integration(hass, mock_config_entry)
    device_entry = device_registry.async_get_device_by_identifier(
        (DOMAIN, f"device_{DEVICE_ID}"), mock_config_entry.entry_id
    )
    assert device_entry is not None
    mock_client.rename_device.return_value = replace(devices[0], name=None)

    await hass.services.async_call(
        DOMAIN,
        SERVICE_RENAME_DEVICE,
        {ATTR_DEVICE_ID: device_entry.id, ATTR_NAME: "Fallback Name"},
        blocking=True,
    )

    updated = device_registry.async_get(device_entry.id)
    assert updated is not None
    assert updated.name == "Fallback Name"


async def test_rename_device_rejects_blank_name(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """Whitespace-only names are refused before calling Skylight."""
    await setup_integration(hass, mock_config_entry)
    device_entry = device_registry.async_get_device_by_identifier(
        (DOMAIN, f"device_{DEVICE_ID}"), mock_config_entry.entry_id
    )
    assert device_entry is not None

    with pytest.raises(HomeAssistantError, match="cannot be blank"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_RENAME_DEVICE,
            {ATTR_DEVICE_ID: device_entry.id, ATTR_NAME: "   "},
            blocking=True,
        )

    mock_client.rename_device.assert_not_awaited()


async def test_delete_device_action_removes_from_registry(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """Removing a display calls pyskylight, splices coordinator data, and removes the device."""
    await setup_integration(hass, mock_config_entry)
    device_entry = device_registry.async_get_device_by_identifier(
        (DOMAIN, f"device_{DEVICE_ID}"), mock_config_entry.entry_id
    )
    assert device_entry is not None
    mock_client.get_devices.return_value = []
    mock_client.get_devices.reset_mock()

    await hass.services.async_call(
        DOMAIN,
        SERVICE_DELETE_DEVICE,
        {ATTR_DEVICE_ID: device_entry.id},
        blocking=True,
    )

    mock_client.delete_device.assert_awaited_once_with(FRAME_ID, DEVICE_ID)
    assert device_registry.async_get(device_entry.id) is None
    assert mock_client.get_devices.await_count == 1


async def test_delete_device_handles_vanished_frame_and_registry(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """Concurrent removal of the frame or device entry does not crash delete_device."""
    await setup_integration(hass, mock_config_entry)
    device_entry = device_registry.async_get_device_by_identifier(
        (DOMAIN, f"device_{DEVICE_ID}"), mock_config_entry.entry_id
    )
    assert device_entry is not None

    async def _delete_and_vanish(*_args: object, **_kwargs: object) -> None:
        mock_config_entry.runtime_data.async_set_updated_data({})
        device_registry.async_remove_device(device_entry.id)

    mock_client.delete_device.side_effect = _delete_and_vanish

    await hass.services.async_call(
        DOMAIN,
        SERVICE_DELETE_DEVICE,
        {ATTR_DEVICE_ID: device_entry.id},
        blocking=True,
    )
    assert device_registry.async_get(device_entry.id) is None


async def test_device_action_resolves_across_multiple_frames(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
    two_frames: list,
    devices: list[Device],
) -> None:
    """A display on a second frame is resolved to its owning frame."""
    second_device = Device.from_resource(
        {
            "type": "device",
            "id": "5759999",
            "attributes": {"name": "Playroom Display"},
        }
    )
    mock_client.get_frames.return_value = two_frames
    mock_client.get_devices.side_effect = lambda fid: (
        devices if fid == FRAME_ID else [second_device]
    )
    mock_client.rename_device.return_value = replace(second_device, name="Den Display")
    await setup_integration(hass, mock_config_entry)

    device_entry = device_registry.async_get_device_by_identifier(
        (DOMAIN, "device_5759999"), mock_config_entry.entry_id
    )
    assert device_entry is not None

    await hass.services.async_call(
        DOMAIN,
        SERVICE_RENAME_DEVICE,
        {ATTR_DEVICE_ID: device_entry.id, ATTR_NAME: "Den Display"},
        blocking=True,
    )
    mock_client.rename_device.assert_awaited_once_with(SECOND_FRAME_ID, "5759999", "Den Display")


@pytest.mark.parametrize(
    ("service", "extra"),
    [
        (SERVICE_DELETE_DEVICE, {}),
        (SERVICE_RENAME_DEVICE, {ATTR_NAME: "New Name"}),
    ],
)
async def test_device_action_rejects_non_display_and_unknown_devices(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
    service: str,
    extra: dict,
) -> None:
    """Targeting an unknown device, a frame, or another integration's device fails."""
    await setup_integration(hass, mock_config_entry)
    frame_entry = device_registry.async_get_device_by_identifier(
        (DOMAIN, FRAME_ID), mock_config_entry.entry_id
    )
    assert frame_entry is not None

    other_entry = MockConfigEntry(domain="other_domain", unique_id="other")
    other_entry.add_to_hass(hass)
    foreign_device = device_registry.async_get_or_create(
        config_entry_id=other_entry.entry_id,
        identifiers={(DOMAIN, "device_999")},
    )

    for bad_id in ("nonexistent", frame_entry.id, foreign_device.id):
        with pytest.raises(HomeAssistantError, match="not a physical Skylight display"):
            await hass.services.async_call(
                DOMAIN,
                service,
                {ATTR_DEVICE_ID: bad_id, **extra},
                blocking=True,
            )


async def test_device_action_when_entry_unloaded_or_device_missing_from_data(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """Targeting a display missing from coordinator data or on an unloaded entry fails."""
    await setup_integration(hass, mock_config_entry)
    device_entry = device_registry.async_get_device_by_identifier(
        (DOMAIN, f"device_{DEVICE_ID}"), mock_config_entry.entry_id
    )
    assert device_entry is not None

    # Loaded entry, but the display is no longer present in coordinator data.
    frame_data = mock_config_entry.runtime_data.data[FRAME_ID]
    mock_config_entry.runtime_data.async_set_updated_data(
        {FRAME_ID: replace(frame_data, devices=[])}
    )
    with pytest.raises(HomeAssistantError, match="not currently loaded"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_DELETE_DEVICE,
            {ATTR_DEVICE_ID: device_entry.id},
            blocking=True,
        )

    # Unloaded entry.
    await hass.config_entries.async_unload(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    with pytest.raises(HomeAssistantError, match="not currently loaded"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_DELETE_DEVICE,
            {ATTR_DEVICE_ID: device_entry.id},
            blocking=True,
        )


@pytest.mark.parametrize("error", [ApiError(422, "bad"), TimeoutError()])
async def test_device_actions_surface_errors(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
    error: Exception,
) -> None:
    """API and transport errors on rename_device and delete_device become HomeAssistantError."""
    await setup_integration(hass, mock_config_entry)
    device_entry = device_registry.async_get_device_by_identifier(
        (DOMAIN, f"device_{DEVICE_ID}"), mock_config_entry.entry_id
    )
    assert device_entry is not None

    mock_client.rename_device.side_effect = error
    with pytest.raises(HomeAssistantError, match="Could not rename the Skylight display"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_RENAME_DEVICE,
            {ATTR_DEVICE_ID: device_entry.id, ATTR_NAME: "New Name"},
            blocking=True,
        )

    mock_client.delete_device.side_effect = error
    with pytest.raises(HomeAssistantError, match="Could not remove the Skylight display"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_DELETE_DEVICE,
            {ATTR_DEVICE_ID: device_entry.id},
            blocking=True,
        )


async def test_rename_device_survives_vanished_frame_and_registry_entry(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
    devices: list[Device],
) -> None:
    """If the frame or device entry vanishes mid-rename, no error is raised."""
    await setup_integration(hass, mock_config_entry)
    device_entry = device_registry.async_get_device_by_identifier(
        (DOMAIN, f"device_{DEVICE_ID}"), mock_config_entry.entry_id
    )
    assert device_entry is not None

    async def _rename_and_drop(*_args: object, **_kwargs: object) -> Device:
        mock_config_entry.runtime_data.async_set_updated_data({})
        device_registry.async_remove_device(device_entry.id)
        return replace(devices[0], name="Ghost")

    mock_client.rename_device.side_effect = _rename_and_drop

    await hass.services.async_call(
        DOMAIN,
        SERVICE_RENAME_DEVICE,
        {ATTR_DEVICE_ID: device_entry.id, ATTR_NAME: "Ghost"},
        blocking=True,
    )
    assert device_registry.async_get(device_entry.id) is None


async def test_register_services_is_idempotent(hass: HomeAssistant) -> None:
    """Calling async_register_services repeatedly leaves services registered."""
    async_register_services(hass)
    async_register_services(hass)
    assert hass.services.has_service(DOMAIN, SERVICE_RENAME_DEVICE)
    assert hass.services.has_service(DOMAIN, SERVICE_DELETE_DEVICE)
