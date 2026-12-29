"""Tests for Skylight meal planning actions (categories, sittings, recipe creation)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from unittest.mock import AsyncMock

import probatio
import pytest
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
from pyskylight.exceptions import ApiError
from pyskylight.models import MealCategory, Recipe
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.skylight.const import (
    ATTR_DATE_MAX,
    ATTR_DATE_MIN,
    ATTR_DESCRIPTION,
    ATTR_DEVICE_ID,
    ATTR_DRAFT,
    ATTR_MEAL_CATEGORY,
    ATTR_SUMMARY,
    DOMAIN,
    SERVICE_CREATE_RECIPE,
    SERVICE_GET_MEAL_CATEGORIES,
    SERVICE_GET_MEAL_SITTINGS,
)

from .conftest import DEVICE_ID, FRAME_ID, SECOND_FRAME_ID, _recipe, setup_integration


async def test_get_meal_categories_sorted_by_position_and_display_target(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """Meal categories sort by position (None last, label tie-break) and accept display targets."""
    mock_client.get_meal_categories.return_value = [
        MealCategory.from_resource(
            {"type": "meal_category", "id": "4", "attributes": {"label": None, "position": None}}
        ),
        MealCategory.from_resource(
            {"type": "meal_category", "id": "3", "attributes": {"label": "Snack", "position": 1}}
        ),
        MealCategory.from_resource(
            {"type": "meal_category", "id": "2", "attributes": {"label": "Lunch", "position": 1}}
        ),
        MealCategory.from_resource(
            {
                "type": "meal_category",
                "id": "1",
                "attributes": {
                    "label": "Breakfast",
                    "color": "#F5A623",
                    "enabled": True,
                    "position": 0,
                },
            }
        ),
    ]
    await setup_integration(hass, mock_config_entry)
    display_entry = device_registry.async_get_device_by_identifier(
        (DOMAIN, f"device_{DEVICE_ID}"), mock_config_entry.entry_id
    )
    assert display_entry is not None

    response = await hass.services.async_call(
        DOMAIN,
        SERVICE_GET_MEAL_CATEGORIES,
        {ATTR_DEVICE_ID: display_entry.id},
        blocking=True,
        return_response=True,
    )
    assert [c["id"] for c in response["meal_categories"]] == ["1", "2", "3", "4"]
    assert response["meal_categories"][3]["label"] == ""

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_GET_MEAL_CATEGORIES,
            {ATTR_DEVICE_ID: display_entry.id},
            blocking=True,
            return_response=False,
        )


async def test_get_meal_categories_empty_and_multi_frame_isolation(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
    two_frames: list,
    meal_categories: list[MealCategory],
) -> None:
    """Empty meal categories return [] and multi-frame frames stay isolated."""
    mock_client.get_frames.return_value = two_frames
    mock_client.get_meal_categories.side_effect = lambda fid: (
        [] if fid == FRAME_ID else meal_categories
    )
    await setup_integration(hass, mock_config_entry)

    kitchen = device_registry.async_get_device_by_identifier(
        (DOMAIN, FRAME_ID), mock_config_entry.entry_id
    )
    playroom = device_registry.async_get_device_by_identifier(
        (DOMAIN, SECOND_FRAME_ID), mock_config_entry.entry_id
    )
    assert kitchen is not None
    assert playroom is not None

    assert await hass.services.async_call(
        DOMAIN,
        SERVICE_GET_MEAL_CATEGORIES,
        {ATTR_DEVICE_ID: kitchen.id},
        blocking=True,
        return_response=True,
    ) == {"meal_categories": []}
    playroom_resp = await hass.services.async_call(
        DOMAIN,
        SERVICE_GET_MEAL_CATEGORIES,
        {ATTR_DEVICE_ID: playroom.id},
        blocking=True,
        return_response=True,
    )
    assert [c["id"] for c in playroom_resp["meal_categories"]] == ["301", "300"]


async def test_get_meal_sittings_queries_date_range_and_handles_edge_cases(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """`get_meal_sittings` supports date/datetime inputs, equal dates, display targets, and None."""
    payload = {"data": [{"id": "1", "type": "meal_sitting", "attributes": {"date": "2026-08-07"}}]}
    mock_client.get_meal_sittings.return_value = payload
    await setup_integration(hass, mock_config_entry)
    display_entry = device_registry.async_get_device_by_identifier(
        (DOMAIN, f"device_{DEVICE_ID}"), mock_config_entry.entry_id
    )
    assert display_entry is not None

    response = await hass.services.async_call(
        DOMAIN,
        SERVICE_GET_MEAL_SITTINGS,
        {
            ATTR_DEVICE_ID: display_entry.id,
            ATTR_DATE_MIN: "2026-08-07",
            ATTR_DATE_MAX: "2026-08-07",
        },
        blocking=True,
        return_response=True,
    )
    assert response == {"sittings": payload}
    mock_client.get_meal_sittings.assert_awaited_once_with(
        FRAME_ID, date(2026, 8, 7), date(2026, 8, 7)
    )

    # `datetime` objects are normalized to plain `date` and None response normalizes to `{}`.
    mock_client.get_meal_sittings.reset_mock()
    mock_client.get_meal_sittings.return_value = None
    none_resp = await hass.services.async_call(
        DOMAIN,
        SERVICE_GET_MEAL_SITTINGS,
        {
            ATTR_DEVICE_ID: display_entry.id,
            ATTR_DATE_MIN: datetime(2026, 8, 7, 14, 0, tzinfo=UTC),
            ATTR_DATE_MAX: date(2026, 8, 14),
        },
        blocking=True,
        return_response=True,
    )
    assert none_resp == {"sittings": {}}
    mock_client.get_meal_sittings.assert_awaited_once_with(
        FRAME_ID, date(2026, 8, 7), date(2026, 8, 14)
    )

    # SupportsResponse.ONLY rejects calls without return_response=True.
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_GET_MEAL_SITTINGS,
            {
                ATTR_DEVICE_ID: display_entry.id,
                ATTR_DATE_MIN: "2026-08-07",
                ATTR_DATE_MAX: "2026-08-14",
            },
            blocking=True,
            return_response=False,
        )

    # Invalid date string rejected by schema.
    with pytest.raises(probatio.Invalid):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_GET_MEAL_SITTINGS,
            {
                ATTR_DEVICE_ID: display_entry.id,
                ATTR_DATE_MIN: "not-a-date",
                ATTR_DATE_MAX: "2026-08-14",
            },
            blocking=True,
            return_response=True,
        )


async def test_get_meal_sittings_rejects_inverted_dates_and_surfaces_errors(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """Inverted date ranges fail before calling Skylight; API errors translate."""
    await setup_integration(hass, mock_config_entry)
    frame_entry = device_registry.async_get_device_by_identifier(
        (DOMAIN, FRAME_ID), mock_config_entry.entry_id
    )
    assert frame_entry is not None

    with pytest.raises(HomeAssistantError, match="on or before the end date"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_GET_MEAL_SITTINGS,
            {
                ATTR_DEVICE_ID: frame_entry.id,
                ATTR_DATE_MIN: "2026-08-14",
                ATTR_DATE_MAX: "2026-08-07",
            },
            blocking=True,
            return_response=True,
        )
    mock_client.get_meal_sittings.assert_not_awaited()

    mock_client.get_meal_sittings.side_effect = ApiError(500, "boom")
    with pytest.raises(HomeAssistantError, match="Could not load Skylight planned meals"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_GET_MEAL_SITTINGS,
            {
                ATTR_DEVICE_ID: frame_entry.id,
                ATTR_DATE_MIN: "2026-08-07",
                ATTR_DATE_MAX: "2026-08-14",
            },
            blocking=True,
            return_response=True,
        )


async def test_create_recipe_splices_deduplicates_and_handles_optional_response(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
    recipes: list[Recipe],
) -> None:
    """`create_recipe` resolves category, splices and deduplicates state, and handles responses."""
    created = Recipe.from_resource(
        {
            "type": "meal_recipe",
            "id": "502",
            "attributes": {
                "summary": "Chili",
                "description": "Ingredients:\n- Beans",
                "draft": True,
            },
        }
    )
    mock_client.create_meal_recipe.return_value = created
    await setup_integration(hass, mock_config_entry)
    display_entry = device_registry.async_get_device_by_identifier(
        (DOMAIN, f"device_{DEVICE_ID}"), mock_config_entry.entry_id
    )
    assert display_entry is not None

    # Suppress refresh overwrite so we can assert on the immediate splice.
    coordinator = mock_config_entry.runtime_data
    coordinator.async_request_refresh = AsyncMock()

    response = await hass.services.async_call(
        DOMAIN,
        SERVICE_CREATE_RECIPE,
        {
            ATTR_DEVICE_ID: display_entry.id,
            ATTR_SUMMARY: "  Chili  ",
            ATTR_MEAL_CATEGORY: "  dinner ",
            ATTR_DESCRIPTION: "Ingredients:\n- Beans",
            ATTR_DRAFT: True,
        },
        blocking=True,
        return_response=True,
    )
    mock_client.create_meal_recipe.assert_awaited_once_with(
        FRAME_ID,
        "Chili",
        "300",
        description="Ingredients:\n- Beans",
        draft=True,
    )
    # `created.meal_category_id` was None; response falls back to resolved category.id ("300").
    assert response == {
        "recipe": {
            "id": "502",
            "name": "Chili",
            "description": "Ingredients:\n- Beans",
            "draft": True,
            "meal_category_id": "300",
        }
    }
    assert [r.id for r in coordinator.data[FRAME_ID].recipes] == ["500", "501", "502"]
    coordinator.async_request_refresh.assert_awaited_once()

    # Creating again with an existing id deduplicates rather than duplicating in coordinator.data.
    mock_client.create_meal_recipe.reset_mock()
    no_resp = await hass.services.async_call(
        DOMAIN,
        SERVICE_CREATE_RECIPE,
        {
            ATTR_DEVICE_ID: display_entry.id,
            ATTR_SUMMARY: "Chili",
            ATTR_MEAL_CATEGORY: "300",
            ATTR_DESCRIPTION: "",
            ATTR_DRAFT: False,
        },
        blocking=True,
        return_response=False,
    )
    assert no_resp is None
    assert [r.id for r in coordinator.data[FRAME_ID].recipes] == ["500", "501", "502"]
    mock_client.create_meal_recipe.assert_awaited_once_with(
        FRAME_ID, "Chili", "300", description="", draft=False
    )


async def test_create_recipe_validation_errors_and_vanished_frame(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """Blank summary, blank/unknown meal category, API errors, and vanished frame are handled."""
    # Include a malformed category with blank id and None label to verify blank input won't match.
    mock_client.get_meal_categories.return_value = [
        MealCategory.from_resource(
            {"type": "meal_category", "id": "", "attributes": {"label": None}}
        ),
        MealCategory.from_resource(
            {"type": "meal_category", "id": "300", "attributes": {"label": "Dinner"}}
        ),
    ]
    await setup_integration(hass, mock_config_entry)
    frame_entry = device_registry.async_get_device_by_identifier(
        (DOMAIN, FRAME_ID), mock_config_entry.entry_id
    )
    assert frame_entry is not None

    with pytest.raises(HomeAssistantError, match="cannot be blank"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_CREATE_RECIPE,
            {
                ATTR_DEVICE_ID: frame_entry.id,
                ATTR_SUMMARY: "   ",
                ATTR_MEAL_CATEGORY: "Dinner",
            },
            blocking=True,
        )

    for bad_category in ("   ", "Midnight Snack"):
        with pytest.raises(HomeAssistantError, match="No Skylight meal category matches"):
            await hass.services.async_call(
                DOMAIN,
                SERVICE_CREATE_RECIPE,
                {
                    ATTR_DEVICE_ID: frame_entry.id,
                    ATTR_SUMMARY: "Soup",
                    ATTR_MEAL_CATEGORY: bad_category,
                },
                blocking=True,
            )

    mock_client.create_meal_recipe.assert_not_awaited()

    mock_client.create_meal_recipe.side_effect = ApiError(422, "bad")
    with pytest.raises(HomeAssistantError, match="Could not create the Skylight recipe"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_CREATE_RECIPE,
            {
                ATTR_DEVICE_ID: frame_entry.id,
                ATTR_SUMMARY: "Soup",
                ATTR_MEAL_CATEGORY: "Dinner",
            },
            blocking=True,
        )

    async def _create_and_drop(*_args: object, **_kwargs: object) -> Recipe:
        mock_config_entry.runtime_data.async_set_updated_data({})
        return _recipe("503", "Ghost Soup", "- Water")

    mock_client.create_meal_recipe.side_effect = _create_and_drop
    resp = await hass.services.async_call(
        DOMAIN,
        SERVICE_CREATE_RECIPE,
        {
            ATTR_DEVICE_ID: frame_entry.id,
            ATTR_SUMMARY: "Ghost Soup",
            ATTR_MEAL_CATEGORY: "Dinner",
        },
        blocking=True,
        return_response=True,
    )
    assert resp is not None
    assert resp["recipe"]["id"] == "503"
