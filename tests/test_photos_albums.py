"""Tests for Skylight photo image entity, album selector, and photo/album actions."""

from __future__ import annotations

from dataclasses import replace
from unittest.mock import AsyncMock, patch

import probatio
import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.image import DEFAULT_CONTENT_TYPE, Image
from homeassistant.components.select import ATTR_OPTION
from homeassistant.components.select import DOMAIN as SELECT_DOMAIN
from homeassistant.const import ATTR_ENTITY_ID, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.httpx_client import get_async_client
from pyskylight.exceptions import ApiError
from pyskylight.models import Device, Message
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.skylight.const import (
    ATTR_ALBUM_ID,
    ATTR_CAPTION,
    ATTR_DEVICE_ID,
    ATTR_MESSAGE_ID,
    ATTR_PAGE,
    ATTR_TITLE,
    DOMAIN,
    SERVICE_CREATE_ALBUM,
    SERVICE_DELETE_ALBUM,
    SERVICE_DELETE_MESSAGE,
    SERVICE_GET_ALBUMS,
    SERVICE_GET_MESSAGES,
    SERVICE_UPDATE_MESSAGE_CAPTION,
)
from custom_components.skylight.coordinator import parse_album, parse_albums
from custom_components.skylight.select import ALL_PHOTOS_OPTION

from .conftest import DEVICE_ID, FRAME_ID, async_poll, setup_integration

LATEST_PHOTO = "image.kitchen_latest_photo"
CURRENT_ALBUM = "select.kitchen_calendar_current_album"


async def test_latest_photo_image_entity_caching_tls_and_video_handling(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """`SkylightLatestPhotoImage` verifies TLS, invalidates cache, rotates tokens, handles video."""
    await setup_integration(hass, mock_config_entry)

    state = hass.states.get(LATEST_PHOTO)
    assert state is not None
    assert state.state == "2026-08-07T10:00:00+00:00"
    assert state.attributes["message_id"] == "m1"
    assert state.attributes["caption"] == "At the beach"
    assert state.attributes["asset_type"] == "photo"
    assert state.attributes["created_at"] == "2026-08-07T10:00:00+00:00"

    entity = hass.data["entity_components"]["image"].get_entity(LATEST_PHOTO)
    assert entity._client is get_async_client(hass, verify_ssl=True)
    assert entity.image_url == "https://cdn.example.com/m1.jpg"
    first_token = entity.access_tokens[-1]

    # Mock image download and verify async_image fetches bytes, caches, and clears on change.
    with patch.object(
        entity,
        "_async_load_image_from_url",
        AsyncMock(return_value=Image(content_type="image/png", content=b"png-1")),
    ) as load_mock:
        assert await entity.async_image() == b"png-1"
        assert entity.content_type == "image/png"
        # Same photo with a freshly signed CloudFront query string keeps cache and token.
        mock_client.get_messages.return_value = [
            replace(
                mock_client.get_messages.return_value[0],
                asset_url="https://cdn.example.com/m1.jpg?Expires=9999&Signature=rotated",
            )
        ]
        await async_poll(hass, freezer)
        assert entity.image_url == "https://cdn.example.com/m1.jpg?Expires=9999&Signature=rotated"
        assert await entity.async_image() == b"png-1"
        assert load_mock.await_count == 1
        assert entity.access_tokens[-1] == first_token

        # Video message with thumbnail_url uses thumbnail_url (not video asset_url),
        # clears cached bytes, and rotates token even when created_at is None.
        # Non-photo without thumbnail_url and URL-less photo are skipped.
        mock_client.get_messages.return_value = [
            Message.from_resource(
                {
                    "type": "message",
                    "id": "m_del",
                    "attributes": {
                        "asset_url": "https://cdn.example.com/del.jpg",
                        "destroyed_at": "2026-08-07T11:00:00Z",
                    },
                }
            ),
            Message.from_resource(
                {
                    "type": "message",
                    "id": "m_empty",
                    "attributes": {"asset_type": "photo"},
                }
            ),
            Message.from_resource(
                {
                    "type": "message",
                    "id": "m_vid_no_thumb",
                    "attributes": {
                        "asset_type": "video",
                        "asset_url": "https://cdn.example.com/v1.mp4",
                    },
                }
            ),
            Message.from_resource(
                {
                    "type": "message",
                    "id": "m_vid",
                    "attributes": {
                        "asset_type": "video",
                        "asset_url": "https://cdn.example.com/v2.mp4",
                        "thumbnail_url": "https://cdn.example.com/v2_thumb.jpg",
                        "created_at": None,
                    },
                }
            ),
        ]
        load_mock.return_value = Image(content_type="image/jpeg", content=b"jpg-2")
        await async_poll(hass, freezer)

        assert entity.image_url == "https://cdn.example.com/v2_thumb.jpg"
        assert entity.access_tokens[-1] != first_token
        assert await entity.async_image() == b"jpg-2"
        assert load_mock.await_count == 2
        assert hass.states.get(LATEST_PHOTO).attributes["message_id"] == "m_vid"
        assert hass.states.get(LATEST_PHOTO).attributes["created_at"] is None

    # No photos -> clears cache, resets content type, returns None.
    mock_client.get_messages.return_value = []
    await async_poll(hass, freezer)
    assert entity.image_url is None
    assert entity.image_last_updated is None
    assert await entity.async_image() is None
    assert entity.content_type == DEFAULT_CONTENT_TYPE
    state = hass.states.get(LATEST_PHOTO)
    assert state.state == STATE_UNKNOWN
    assert state.attributes["message_id"] is None

    # Vanished frame handles direct property reads safely.
    mock_config_entry.runtime_data.async_set_updated_data({})
    assert entity.image_url is None
    assert entity.image_last_updated is None


async def test_album_select_entity_and_collision_handling(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    devices: list[Device],
    freezer: FrozenDateTimeFactory,
) -> None:
    """The album selector handles All photos, selection, collisions, and non-numeric ids."""
    await setup_integration(hass, mock_config_entry)

    state = hass.states.get(CURRENT_ALBUM)
    assert state is not None
    assert state.state == ALL_PHOTOS_OPTION
    assert state.attributes["options"] == [ALL_PHOTOS_OPTION, "Vacation", "Holidays"]

    mock_client.update_device.return_value = replace(devices[0], current_album_id=42)
    await hass.services.async_call(
        SELECT_DOMAIN,
        "select_option",
        {ATTR_ENTITY_ID: CURRENT_ALBUM, ATTR_OPTION: "Vacation"},
        blocking=True,
    )
    mock_client.update_device.assert_awaited_once_with(FRAME_ID, DEVICE_ID, current_album_id=42)
    assert hass.states.get(CURRENT_ALBUM).state == "Vacation"

    # Selecting "All photos" writes current_album_id=-1.
    mock_client.update_device.reset_mock()
    mock_client.update_device.return_value = replace(devices[0], current_album_id=-1)
    await hass.services.async_call(
        SELECT_DOMAIN,
        "select_option",
        {ATTR_ENTITY_ID: CURRENT_ALBUM, ATTR_OPTION: ALL_PHOTOS_OPTION},
        blocking=True,
    )
    mock_client.update_device.assert_awaited_once_with(FRAME_ID, DEVICE_ID, current_album_id=-1)
    assert hass.states.get(CURRENT_ALBUM).state == ALL_PHOTOS_OPTION

    # `current_album_id=None` also reports All photos.
    mock_client.get_devices.return_value = [replace(devices[0], current_album_id=None)]
    await async_poll(hass, freezer)
    assert hass.states.get(CURRENT_ALBUM).state == ALL_PHOTOS_OPTION

    # Label collision with literal "Kids (11)" never overwrites album 11, and
    # non-numeric album sharing a title with a numeric album does not trigger disambiguation.
    mock_client.get_albums.return_value = {
        "data": [
            {"id": "10", "type": "album", "attributes": {"title": "All photos"}},
            {"id": "11", "type": "album", "attributes": {"title": "Kids"}},
            {"id": "12", "type": "album", "attributes": {"title": "Kids"}},
            {"id": "99", "type": "album", "attributes": {"title": "Kids (11)"}},
            {"id": "13", "type": "album", "attributes": {"title": "Solo"}},
            {"id": "abc", "type": "album", "attributes": {"title": "Solo"}},
        ]
    }
    mock_client.get_devices.return_value = [replace(devices[0], current_album_id=11)]
    await async_poll(hass, freezer)

    state = hass.states.get(CURRENT_ALBUM)
    assert state.attributes["options"] == [
        ALL_PHOTOS_OPTION,
        "All photos (10)",
        "Kids (11)",
        "Kids (12)",
        "Kids (11) (99)",
        "Solo",
    ]
    assert state.state == "Kids (11)"

    # Unknown current_album_id reports unknown.
    mock_client.get_devices.return_value = [replace(devices[0], current_album_id=999)]
    await async_poll(hass, freezer)
    assert hass.states.get(CURRENT_ALBUM).state == STATE_UNKNOWN

    entity = hass.data["entity_components"][SELECT_DOMAIN].get_entity(CURRENT_ALBUM)
    with pytest.raises(HomeAssistantError, match="No Skylight album is named"):
        await entity.async_select_option("Missing")

    mock_config_entry.runtime_data.async_set_updated_data({})
    assert entity.options == [ALL_PHOTOS_OPTION]


def test_parse_albums_and_parse_album_edge_cases() -> None:
    """`parse_albums` and `parse_album` tolerate malformed, whitespace, and bool values."""
    assert parse_albums(None) == []
    assert parse_albums({}) == []
    assert parse_albums({"data": "not-a-list"}) == []
    assert parse_albums(
        {
            "data": [
                "not-a-dict",
                {"id": "", "attributes": {"title": "Empty"}},
                {"id": "   ", "attributes": {"title": "Spaces"}},
                {"id": True, "attributes": {"title": "Bool"}},
                {"id": "5", "attributes": None},
                {"id": "6", "attributes": {"title": "   "}},
                {"id": " 7 ", "attributes": {"title": "  Summer  "}},
            ]
        }
    ) == [
        {"id": "5", "title": "5"},
        {"id": "6", "title": "6"},
        {"id": "7", "title": "Summer"},
    ]

    assert parse_album(None) == {}
    assert parse_album({"data": "bad"}) == {}
    assert parse_album({"data": {"id": ""}}) == {}
    assert parse_album({"data": {"id": "44", "attributes": {}}}, fallback_title="Trip") == {
        "id": "44",
        "title": "Trip",
    }
    assert parse_album({"data": {"id": "44", "attributes": {"title": "Real"}}}, "Trip") == {
        "id": "44",
        "title": "Real",
    }


async def test_photo_actions(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """`get_messages`, `update_message_caption`, and `delete_message` call pyskylight & splice."""
    await setup_integration(hass, mock_config_entry)
    display_entry = device_registry.async_get_device_by_identifier(
        (DOMAIN, f"device_{DEVICE_ID}"), mock_config_entry.entry_id
    )
    assert display_entry is not None

    # Default page=1 and destroyed_at filtering.
    mock_client.get_messages.return_value = [
        *mock_client.get_messages.return_value,
        Message.from_resource(
            {
                "type": "message",
                "id": "m_gone",
                "attributes": {"destroyed_at": "2026-08-07T12:00:00Z"},
            }
        ),
    ]
    resp = await hass.services.async_call(
        DOMAIN,
        SERVICE_GET_MESSAGES,
        {ATTR_DEVICE_ID: display_entry.id},
        blocking=True,
        return_response=True,
    )
    mock_client.get_messages.assert_awaited_with(FRAME_ID, page=1)
    assert [m["id"] for m in resp["messages"]] == ["m1"]

    await hass.services.async_call(
        DOMAIN,
        SERVICE_GET_MESSAGES,
        {ATTR_DEVICE_ID: display_entry.id, ATTR_PAGE: 2},
        blocking=True,
        return_response=True,
    )
    mock_client.get_messages.assert_awaited_with(FRAME_ID, page=2)

    with pytest.raises(probatio.Invalid):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_GET_MESSAGES,
            {ATTR_DEVICE_ID: display_entry.id, ATTR_PAGE: 0},
            blocking=True,
            return_response=True,
        )

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_GET_MESSAGES,
            {ATTR_DEVICE_ID: display_entry.id},
            blocking=True,
            return_response=False,
        )

    # Suppress refresh so we can assert immediate splicing on caption update & delete.
    coordinator = mock_config_entry.runtime_data
    coordinator.async_request_refresh = AsyncMock()

    await hass.services.async_call(
        DOMAIN,
        SERVICE_UPDATE_MESSAGE_CAPTION,
        {ATTR_DEVICE_ID: display_entry.id, ATTR_MESSAGE_ID: " m1 ", ATTR_CAPTION: ""},
        blocking=True,
    )
    mock_client.update_message_caption.assert_awaited_once_with(FRAME_ID, "m1", "")
    assert coordinator.data[FRAME_ID].latest_message.caption == ""

    # Updating a non-latest message leaves latest_message untouched.
    await hass.services.async_call(
        DOMAIN,
        SERVICE_UPDATE_MESSAGE_CAPTION,
        {ATTR_DEVICE_ID: display_entry.id, ATTR_MESSAGE_ID: "other", ATTR_CAPTION: "Hi"},
        blocking=True,
    )
    assert coordinator.data[FRAME_ID].latest_message.caption == ""

    # Deleting a non-latest message leaves latest_message untouched; deleting latest clears it.
    await hass.services.async_call(
        DOMAIN,
        SERVICE_DELETE_MESSAGE,
        {ATTR_DEVICE_ID: display_entry.id, ATTR_MESSAGE_ID: "other"},
        blocking=True,
    )
    assert coordinator.data[FRAME_ID].latest_message is not None

    await hass.services.async_call(
        DOMAIN,
        SERVICE_DELETE_MESSAGE,
        {ATTR_DEVICE_ID: display_entry.id, ATTR_MESSAGE_ID: " m1 "},
        blocking=True,
    )
    mock_client.delete_message.assert_awaited_with(FRAME_ID, "m1")
    assert coordinator.data[FRAME_ID].latest_message is None

    with pytest.raises(HomeAssistantError, match="photo id cannot be blank"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_UPDATE_MESSAGE_CAPTION,
            {ATTR_DEVICE_ID: display_entry.id, ATTR_MESSAGE_ID: "   ", ATTR_CAPTION: "x"},
            blocking=True,
        )
    with pytest.raises(HomeAssistantError, match="photo id cannot be blank"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_DELETE_MESSAGE,
            {ATTR_DEVICE_ID: display_entry.id, ATTR_MESSAGE_ID: "   "},
            blocking=True,
        )

    mock_client.get_messages.side_effect = ApiError(500, "boom")
    with pytest.raises(HomeAssistantError, match="Could not load Skylight photos"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_GET_MESSAGES,
            {ATTR_DEVICE_ID: display_entry.id},
            blocking=True,
            return_response=True,
        )

    mock_client.update_message_caption.side_effect = ApiError(500, "boom")
    with pytest.raises(HomeAssistantError, match="Could not update the Skylight photo caption"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_UPDATE_MESSAGE_CAPTION,
            {ATTR_DEVICE_ID: display_entry.id, ATTR_MESSAGE_ID: "m1", ATTR_CAPTION: "x"},
            blocking=True,
        )

    mock_client.delete_message.side_effect = ApiError(500, "boom")
    with pytest.raises(HomeAssistantError, match="Could not delete the Skylight photo"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_DELETE_MESSAGE,
            {ATTR_DEVICE_ID: display_entry.id, ATTR_MESSAGE_ID: "m1"},
            blocking=True,
        )


async def test_album_actions(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """`get_albums`, `create_album`, and `delete_album` call pyskylight, splice, and validate."""
    await setup_integration(hass, mock_config_entry)
    frame_entry = device_registry.async_get_device_by_identifier(
        (DOMAIN, FRAME_ID), mock_config_entry.entry_id
    )
    assert frame_entry is not None

    albums_resp = await hass.services.async_call(
        DOMAIN,
        SERVICE_GET_ALBUMS,
        {ATTR_DEVICE_ID: frame_entry.id},
        blocking=True,
        return_response=True,
    )
    assert albums_resp == {
        "albums": [
            {"id": "42", "title": "Vacation"},
            {"id": "43", "title": "Holidays"},
        ]
    }

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_GET_ALBUMS,
            {ATTR_DEVICE_ID: frame_entry.id},
            blocking=True,
            return_response=False,
        )

    coordinator = mock_config_entry.runtime_data
    coordinator.async_request_refresh = AsyncMock()

    created_resp = await hass.services.async_call(
        DOMAIN,
        SERVICE_CREATE_ALBUM,
        {ATTR_DEVICE_ID: frame_entry.id, ATTR_TITLE: "  Road Trip  "},
        blocking=True,
        return_response=True,
    )
    mock_client.create_album.assert_awaited_once_with(FRAME_ID, "Road Trip")
    assert created_resp == {"album": {"id": "44", "title": "New Album"}}
    assert [a["id"] for a in coordinator.data[FRAME_ID].albums] == ["42", "43", "44"]

    mock_client.create_album.return_value = None
    no_resp = await hass.services.async_call(
        DOMAIN,
        SERVICE_CREATE_ALBUM,
        {ATTR_DEVICE_ID: frame_entry.id, ATTR_TITLE: "Weekend"},
        blocking=True,
        return_response=False,
    )
    assert no_resp is None

    await hass.services.async_call(
        DOMAIN,
        SERVICE_DELETE_ALBUM,
        {ATTR_DEVICE_ID: frame_entry.id, ATTR_ALBUM_ID: " 42 "},
        blocking=True,
    )
    mock_client.delete_album.assert_awaited_once_with(FRAME_ID, "42")
    assert [a["id"] for a in coordinator.data[FRAME_ID].albums] == ["43", "44"]

    with pytest.raises(HomeAssistantError, match="album title cannot be blank"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_CREATE_ALBUM,
            {ATTR_DEVICE_ID: frame_entry.id, ATTR_TITLE: "   "},
            blocking=True,
        )
    with pytest.raises(HomeAssistantError, match="album id cannot be blank"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_DELETE_ALBUM,
            {ATTR_DEVICE_ID: frame_entry.id, ATTR_ALBUM_ID: "   "},
            blocking=True,
        )

    mock_client.get_albums.side_effect = ApiError(500, "boom")
    with pytest.raises(HomeAssistantError, match="Could not load Skylight albums"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_GET_ALBUMS,
            {ATTR_DEVICE_ID: frame_entry.id},
            blocking=True,
            return_response=True,
        )

    mock_client.create_album.side_effect = ApiError(422, "bad")
    with pytest.raises(HomeAssistantError, match="Could not create the Skylight album"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_CREATE_ALBUM,
            {ATTR_DEVICE_ID: frame_entry.id, ATTR_TITLE: "Oops"},
            blocking=True,
        )

    mock_client.delete_album.side_effect = ApiError(500, "boom")
    with pytest.raises(HomeAssistantError, match="Could not delete the Skylight album"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_DELETE_ALBUM,
            {ATTR_DEVICE_ID: frame_entry.id, ATTR_ALBUM_ID: "43"},
            blocking=True,
        )

    # Vanished frame during delete_album does not crash.
    async def _delete_and_drop(*_args: object, **_kwargs: object) -> None:
        coordinator.async_set_updated_data({})

    mock_client.delete_album.side_effect = _delete_and_drop
    await hass.services.async_call(
        DOMAIN,
        SERVICE_DELETE_ALBUM,
        {ATTR_DEVICE_ID: frame_entry.id, ATTR_ALBUM_ID: "43"},
        blocking=True,
    )
