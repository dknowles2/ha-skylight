"""Tests for Skylight list management actions, sections, and attributes."""

from __future__ import annotations

from dataclasses import replace
from unittest.mock import AsyncMock

import probatio
import pytest
from homeassistant.components.todo import DOMAIN as TODO_DOMAIN
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from pyskylight.exceptions import ApiError
from pyskylight.models import ListItem, SkylightList
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.skylight.const import (
    ATTR_COLOR,
    ATTR_DEFAULT_GROCERY_LIST,
    ATTR_DEVICE_ID,
    ATTR_HIDE_ON_DEVICE,
    ATTR_ITEM_IDS,
    ATTR_KIND,
    ATTR_LABEL,
    ATTR_LIST_ID,
    ATTR_SECTION,
    DOMAIN,
    SERVICE_CREATE_LIST,
    SERVICE_DELETE_LIST,
    SERVICE_MOVE_LIST_ITEMS_TO_SECTION,
    SERVICE_UPDATE_LIST,
)

from .conftest import DEVICE_ID, FRAME_ID, LIST_ID, OTHER_LIST_ID, setup_integration


async def test_list_attributes_item_sections_and_todo_section_writes(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    lists: list[SkylightList],
    hass_ws_client,
) -> None:
    """Todo list entities expose list metadata, sections, and map description <-> section."""
    sectioned_item = ListItem.from_resource(
        {
            "type": "list_item",
            "id": "101",
            "attributes": {"label": "Milk", "status": "pending", "section": "Dairy"},
        }
    )
    sectioned_list = replace(
        lists[0],
        items=[sectioned_item, *lists[0].items[1:]],
        sections=[{"name": "Dairy"}, {"name": "Produce"}],
    )
    mock_client.get_list.side_effect = lambda _frame, lid: (
        sectioned_list if lid == LIST_ID else lists[1]
    )
    await setup_integration(hass, mock_config_entry)

    state = hass.states.get("todo.kitchen_grocery_list")
    assert state is not None
    assert state.attributes["list_id"] == LIST_ID
    assert state.attributes["kind"] == "shopping"
    assert state.attributes["color"] == "#00526D"
    assert state.attributes["default_grocery_list"] is True
    assert state.attributes["hide_on_device"] is None
    assert state.attributes["sections"] == [{"name": "Dairy"}, {"name": "Produce"}]

    client = await hass_ws_client()
    await client.send_json_auto_id(
        {"type": "todo/item/list", "entity_id": "todo.kitchen_grocery_list"}
    )
    result = await client.receive_json()
    assert result["result"]["items"][0]["description"] == "Dairy"
    assert "description" not in result["result"]["items"][1]

    # Adding an item with description passes section.
    await hass.services.async_call(
        TODO_DOMAIN,
        "add_item",
        {ATTR_ENTITY_ID: "todo.kitchen_grocery_list", "item": "Apples", "description": " Produce "},
        blocking=True,
    )
    mock_client.create_list_item.assert_awaited_once_with(
        FRAME_ID, LIST_ID, "Apples", section="Produce"
    )

    # Updating an item with unchanged description does not call move_list_items_to_section.
    await hass.services.async_call(
        TODO_DOMAIN,
        "update_item",
        {
            ATTR_ENTITY_ID: "todo.kitchen_grocery_list",
            "item": "Milk",
            "description": "Dairy",
            "status": "completed",
        },
        blocking=True,
    )
    mock_client.move_list_items_to_section.assert_not_awaited()

    # Updating an item with a changed description calls move_list_items_to_section.
    await hass.services.async_call(
        TODO_DOMAIN,
        "update_item",
        {
            ATTR_ENTITY_ID: "todo.kitchen_grocery_list",
            "item": "Milk",
            "description": "Cold",
        },
        blocking=True,
    )
    mock_client.move_list_items_to_section.assert_awaited_once_with(
        FRAME_ID, LIST_ID, ["101"], "Cold"
    )

    # Clearing description via None (UI editor) when status is unchanged clears the section.
    mock_client.move_list_items_to_section.reset_mock()
    await hass.services.async_call(
        TODO_DOMAIN,
        "update_item",
        {
            ATTR_ENTITY_ID: "todo.kitchen_grocery_list",
            "item": "Milk",
            "description": None,
        },
        blocking=True,
    )
    mock_client.move_list_items_to_section.assert_awaited_once_with(FRAME_ID, LIST_ID, ["101"], "")

    # Completing an item with description=None (voice intent) does NOT wipe its section.
    mock_client.move_list_items_to_section.reset_mock()
    await hass.services.async_call(
        TODO_DOMAIN,
        "update_item",
        {
            ATTR_ENTITY_ID: "todo.kitchen_grocery_list",
            "item": "Milk",
            "status": "completed",
            "description": None,
        },
        blocking=True,
    )
    mock_client.move_list_items_to_section.assert_not_awaited()

    # Clearing description via empty string "" also clears the section.
    await hass.services.async_call(
        TODO_DOMAIN,
        "update_item",
        {
            ATTR_ENTITY_ID: "todo.kitchen_grocery_list",
            "item": "Milk",
            "description": "",
        },
        blocking=True,
    )
    mock_client.move_list_items_to_section.assert_awaited_once_with(FRAME_ID, LIST_ID, ["101"], "")

    # Bulk delete surfaces ApiError cleanly.
    mock_client.delete_list_items.side_effect = ApiError(500, "boom")
    with pytest.raises(HomeAssistantError, match="Could not delete the Skylight list item"):
        await hass.services.async_call(
            TODO_DOMAIN,
            "remove_item",
            {ATTR_ENTITY_ID: "todo.kitchen_grocery_list", "item": ["Milk", "Bread"]},
            blocking=True,
        )


async def test_create_update_delete_list_actions_and_default_grocery_toggling(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
    lists: list[SkylightList],
) -> None:
    """`create_list`, `update_list`, and `delete_list` splice, preserve items, toggle default."""
    created = SkylightList.from_resource(
        {
            "type": "list",
            "id": "7248099",
            "attributes": {
                "label": "Costco",
                "kind": "shopping",
                "color": "#00526D",
                "default_grocery_list": True,
                "hide_on_device": True,
            },
        }
    )
    mock_client.create_list.return_value = created
    await setup_integration(hass, mock_config_entry)
    display_entry = device_registry.async_get_device_by_identifier(
        (DOMAIN, f"device_{DEVICE_ID}"), mock_config_entry.entry_id
    )
    assert display_entry is not None

    coordinator = mock_config_entry.runtime_data
    coordinator.async_request_refresh = AsyncMock()

    # Creating a new default grocery list clears default_grocery_list on the previous one.
    create_resp = await hass.services.async_call(
        DOMAIN,
        SERVICE_CREATE_LIST,
        {
            ATTR_DEVICE_ID: display_entry.id,
            ATTR_LABEL: "  Costco  ",
            ATTR_KIND: "shopping",
            ATTR_COLOR: " #00526D ",
            ATTR_DEFAULT_GROCERY_LIST: True,
            ATTR_HIDE_ON_DEVICE: True,
        },
        blocking=True,
        return_response=True,
    )
    mock_client.create_list.assert_awaited_once_with(
        FRAME_ID,
        "Costco",
        "shopping",
        "#00526D",
        default_grocery_list=True,
        hide_on_device=True,
    )
    assert create_resp == {
        "list": {
            "id": "7248099",
            "label": "Costco",
            "kind": "shopping",
            "color": "#00526D",
            "default_grocery_list": True,
            "hide_on_device": True,
        }
    }
    assert coordinator.data[FRAME_ID].default_grocery_list.id == "7248099"
    assert coordinator.data[FRAME_ID].lists_by_id[LIST_ID].default_grocery_list is False

    # Re-creating with an existing id deduplicates cleanly and supports return_response=False.
    no_resp = await hass.services.async_call(
        DOMAIN,
        SERVICE_CREATE_LIST,
        {
            ATTR_DEVICE_ID: display_entry.id,
            ATTR_LABEL: "Costco",
            ATTR_KIND: "shopping",
            ATTR_COLOR: "#00526D",
        },
        blocking=True,
        return_response=False,
    )
    assert no_resp is None
    assert len([lst for lst in coordinator.data[FRAME_ID].lists if lst.id == "7248099"]) == 1

    # Updating LIST_ID preserves its items/sections, updates entity friendly_name,
    # and clears default_grocery_list on other lists when promoted back to default.
    frame_data = coordinator.data[FRAME_ID]
    coordinator.async_set_updated_data(
        {
            FRAME_ID: replace(
                frame_data,
                lists=[
                    replace(lst, sections=[{"name": "Dairy"}]) if lst.id == LIST_ID else lst
                    for lst in frame_data.lists
                ],
            )
        }
    )
    updated_groceries = replace(
        lists[0],
        label="Weekly Groceries",
        color="#123456",
        default_grocery_list=True,
        hide_on_device=False,
        items=[],
        sections=[],
    )
    mock_client.update_list.return_value = updated_groceries
    update_resp = await hass.services.async_call(
        DOMAIN,
        SERVICE_UPDATE_LIST,
        {
            ATTR_DEVICE_ID: display_entry.id,
            ATTR_LIST_ID: f" {LIST_ID} ",
            ATTR_LABEL: " Weekly Groceries ",
            ATTR_COLOR: " #123456 ",
            ATTR_DEFAULT_GROCERY_LIST: True,
            ATTR_HIDE_ON_DEVICE: False,
        },
        blocking=True,
        return_response=True,
    )
    assert update_resp["list"]["label"] == "Weekly Groceries"
    spliced = coordinator.data[FRAME_ID].lists_by_id[LIST_ID]
    assert len(spliced.items) == 3
    assert spliced.sections == [{"name": "Dairy"}]
    assert coordinator.data[FRAME_ID].default_grocery_list.id == LIST_ID
    assert coordinator.data[FRAME_ID].lists_by_id["7248099"].default_grocery_list is False
    assert (
        hass.states.get("todo.kitchen_grocery_list").attributes["friendly_name"]
        == "Kitchen Weekly Groceries"
    )

    # Update without response (non-default update leaves others untouched).
    mock_client.update_list.return_value = replace(created, default_grocery_list=False)
    assert (
        await hass.services.async_call(
            DOMAIN,
            SERVICE_UPDATE_LIST,
            {
                ATTR_DEVICE_ID: display_entry.id,
                ATTR_LIST_ID: "7248099",
                ATTR_HIDE_ON_DEVICE: True,
            },
            blocking=True,
            return_response=False,
        )
        is None
    )
    assert coordinator.data[FRAME_ID].lists_by_id[LIST_ID].default_grocery_list is True

    # Delete list removes it from coordinator data.
    await hass.services.async_call(
        DOMAIN,
        SERVICE_DELETE_LIST,
        {ATTR_DEVICE_ID: display_entry.id, ATTR_LIST_ID: " 7248099 "},
        blocking=True,
    )
    mock_client.delete_list.assert_awaited_once_with(FRAME_ID, "7248099")
    assert "7248099" not in coordinator.data[FRAME_ID].lists_by_id


async def test_move_list_items_to_section_action(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """Moving items to a section strips/deduplicates inputs and splices item sections."""
    await setup_integration(hass, mock_config_entry)
    frame_entry = device_registry.async_get_device_by_identifier(
        (DOMAIN, FRAME_ID), mock_config_entry.entry_id
    )
    assert frame_entry is not None
    coordinator = mock_config_entry.runtime_data
    coordinator.async_request_refresh = AsyncMock()

    await hass.services.async_call(
        DOMAIN,
        SERVICE_MOVE_LIST_ITEMS_TO_SECTION,
        {
            ATTR_DEVICE_ID: frame_entry.id,
            ATTR_LIST_ID: LIST_ID,
            ATTR_ITEM_IDS: [" 101 ", "103", "101"],
            ATTR_SECTION: "  Produce  ",
        },
        blocking=True,
    )
    mock_client.move_list_items_to_section.assert_awaited_once_with(
        FRAME_ID, LIST_ID, ["101", "103"], "Produce"
    )
    items = {i.id: i for i in coordinator.data[FRAME_ID].lists_by_id[LIST_ID].items}
    assert items["101"].section == "Produce"
    assert items["102"].section is None
    assert items["103"].section == "Produce"

    # Whitespace-only section clears section cleanly.
    mock_client.move_list_items_to_section.reset_mock()
    await hass.services.async_call(
        DOMAIN,
        SERVICE_MOVE_LIST_ITEMS_TO_SECTION,
        {
            ATTR_DEVICE_ID: frame_entry.id,
            ATTR_LIST_ID: LIST_ID,
            ATTR_ITEM_IDS: "101",
            ATTR_SECTION: "   ",
        },
        blocking=True,
    )
    mock_client.move_list_items_to_section.assert_awaited_once_with(FRAME_ID, LIST_ID, ["101"], "")
    items = {i.id: i for i in coordinator.data[FRAME_ID].lists_by_id[LIST_ID].items}
    assert items["101"].section is None


async def test_list_actions_validation_errors_and_vanished_frame(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """Validation errors, API errors, and vanished frames on all 4 actions are handled cleanly."""
    await setup_integration(hass, mock_config_entry)
    frame_entry = device_registry.async_get_device_by_identifier(
        (DOMAIN, FRAME_ID), mock_config_entry.entry_id
    )
    assert frame_entry is not None

    with pytest.raises(probatio.Invalid):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_CREATE_LIST,
            {
                ATTR_DEVICE_ID: frame_entry.id,
                ATTR_LABEL: "Costco",
                ATTR_KIND: "invalid_kind",
                ATTR_COLOR: "#00526D",
            },
            blocking=True,
        )

    with pytest.raises(probatio.Invalid):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_MOVE_LIST_ITEMS_TO_SECTION,
            {
                ATTR_DEVICE_ID: frame_entry.id,
                ATTR_LIST_ID: LIST_ID,
                ATTR_ITEM_IDS: [],
            },
            blocking=True,
        )

    with pytest.raises(HomeAssistantError, match="list name cannot be blank"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_CREATE_LIST,
            {
                ATTR_DEVICE_ID: frame_entry.id,
                ATTR_LABEL: "   ",
                ATTR_KIND: "shopping",
                ATTR_COLOR: "#00526D",
            },
            blocking=True,
        )
    with pytest.raises(HomeAssistantError, match="list color cannot be blank"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_CREATE_LIST,
            {
                ATTR_DEVICE_ID: frame_entry.id,
                ATTR_LABEL: "Costco",
                ATTR_KIND: "shopping",
                ATTR_COLOR: "   ",
            },
            blocking=True,
        )
    with pytest.raises(HomeAssistantError, match="list id cannot be blank"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_UPDATE_LIST,
            {ATTR_DEVICE_ID: frame_entry.id, ATTR_LIST_ID: "   ", ATTR_LABEL: "X"},
            blocking=True,
        )
    with pytest.raises(HomeAssistantError, match="list name cannot be blank"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_UPDATE_LIST,
            {ATTR_DEVICE_ID: frame_entry.id, ATTR_LIST_ID: LIST_ID, ATTR_LABEL: "   "},
            blocking=True,
        )
    with pytest.raises(HomeAssistantError, match="list color cannot be blank"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_UPDATE_LIST,
            {ATTR_DEVICE_ID: frame_entry.id, ATTR_LIST_ID: LIST_ID, ATTR_COLOR: "   "},
            blocking=True,
        )
    with pytest.raises(HomeAssistantError, match="at least one field"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_UPDATE_LIST,
            {ATTR_DEVICE_ID: frame_entry.id, ATTR_LIST_ID: LIST_ID},
            blocking=True,
        )
    with pytest.raises(HomeAssistantError, match="list id cannot be blank"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_DELETE_LIST,
            {ATTR_DEVICE_ID: frame_entry.id, ATTR_LIST_ID: "   "},
            blocking=True,
        )
    with pytest.raises(HomeAssistantError, match="list id cannot be blank"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_MOVE_LIST_ITEMS_TO_SECTION,
            {
                ATTR_DEVICE_ID: frame_entry.id,
                ATTR_LIST_ID: "   ",
                ATTR_ITEM_IDS: ["101"],
                ATTR_SECTION: "A",
            },
            blocking=True,
        )
    with pytest.raises(HomeAssistantError, match="At least one list item id"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_MOVE_LIST_ITEMS_TO_SECTION,
            {
                ATTR_DEVICE_ID: frame_entry.id,
                ATTR_LIST_ID: LIST_ID,
                ATTR_ITEM_IDS: ["101", "   "],
                ATTR_SECTION: "A",
            },
            blocking=True,
        )

    mock_client.create_list.side_effect = ApiError(422, "bad color")
    with pytest.raises(HomeAssistantError, match="Could not create the Skylight list"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_CREATE_LIST,
            {
                ATTR_DEVICE_ID: frame_entry.id,
                ATTR_LABEL: "Costco",
                ATTR_KIND: "shopping",
                ATTR_COLOR: "#00526D",
            },
            blocking=True,
        )

    mock_client.update_list.side_effect = ApiError(500, "boom")
    with pytest.raises(HomeAssistantError, match="Could not update the Skylight list"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_UPDATE_LIST,
            {ATTR_DEVICE_ID: frame_entry.id, ATTR_LIST_ID: LIST_ID, ATTR_LABEL: "X"},
            blocking=True,
        )

    mock_client.delete_list.side_effect = ApiError(500, "boom")
    with pytest.raises(HomeAssistantError, match="Could not delete the Skylight list"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_DELETE_LIST,
            {ATTR_DEVICE_ID: frame_entry.id, ATTR_LIST_ID: OTHER_LIST_ID},
            blocking=True,
        )

    mock_client.move_list_items_to_section.side_effect = ApiError(500, "boom")
    with pytest.raises(HomeAssistantError, match="Could not move the Skylight list items"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_MOVE_LIST_ITEMS_TO_SECTION,
            {
                ATTR_DEVICE_ID: frame_entry.id,
                ATTR_LIST_ID: LIST_ID,
                ATTR_ITEM_IDS: ["101"],
                ATTR_SECTION: "Dairy",
            },
            blocking=True,
        )


async def test_list_actions_survive_vanished_frame(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """Vanished frame during create, update, delete, or move does not crash."""
    await setup_integration(hass, mock_config_entry)
    frame_entry = device_registry.async_get_device_by_identifier(
        (DOMAIN, FRAME_ID), mock_config_entry.entry_id
    )
    assert frame_entry is not None
    coordinator = mock_config_entry.runtime_data
    snapshot_data = dict(coordinator.data)
    coordinator.async_request_refresh = AsyncMock()
    ghost = SkylightList.from_resource({"type": "list", "id": "99", "attributes": {"label": "G"}})

    async def _drop_and_return(*_args: object, **_kwargs: object) -> SkylightList:
        coordinator.async_set_updated_data({})
        return ghost

    async def _drop_none(*_args: object, **_kwargs: object) -> None:
        coordinator.async_set_updated_data({})

    mock_client.create_list.side_effect = _drop_and_return
    await hass.services.async_call(
        DOMAIN,
        SERVICE_CREATE_LIST,
        {
            ATTR_DEVICE_ID: frame_entry.id,
            ATTR_LABEL: "Ghost",
            ATTR_KIND: "to_do",
            ATTR_COLOR: "#00526D",
        },
        blocking=True,
    )

    coordinator.async_set_updated_data(snapshot_data)
    mock_client.update_list.side_effect = _drop_and_return
    await hass.services.async_call(
        DOMAIN,
        SERVICE_UPDATE_LIST,
        {ATTR_DEVICE_ID: frame_entry.id, ATTR_LIST_ID: LIST_ID, ATTR_LABEL: "Ghost"},
        blocking=True,
    )

    coordinator.async_set_updated_data(snapshot_data)
    mock_client.delete_list.side_effect = _drop_none
    await hass.services.async_call(
        DOMAIN,
        SERVICE_DELETE_LIST,
        {ATTR_DEVICE_ID: frame_entry.id, ATTR_LIST_ID: LIST_ID},
        blocking=True,
    )

    coordinator.async_set_updated_data(snapshot_data)
    mock_client.move_list_items_to_section.side_effect = _drop_none
    await hass.services.async_call(
        DOMAIN,
        SERVICE_MOVE_LIST_ITEMS_TO_SECTION,
        {
            ATTR_DEVICE_ID: frame_entry.id,
            ATTR_LIST_ID: LIST_ID,
            ATTR_ITEM_IDS: ["101"],
            ATTR_SECTION: "A",
        },
        blocking=True,
    )
