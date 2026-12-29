"""Tests for Skylight token serialisation."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from pyskylight import Token

from custom_components.skylight.auth import token_from_dict, token_to_dict


def test_token_round_trip() -> None:
    """A token with expiry survives serialisation for config entry storage."""
    expires = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)
    token = Token(
        access_token="access-1",
        refresh_token="refresh-1",
        expires_at=expires,
        token_type="Bearer",
    )
    assert token_from_dict(token_to_dict(token)) == token


def test_token_round_trip_without_expiry() -> None:
    """A token without expires_at or refresh_token round-trips cleanly."""
    token = Token(access_token="access-1")
    assert token_from_dict(token_to_dict(token)) == token


@pytest.mark.parametrize(
    "raw",
    [None, "not-a-dict", {}, {"access_token": ""}, {"refresh_token": "r"}],
)
def test_malformed_token_counts_as_none(raw: Any) -> None:
    """Corrupt or missing stored data is ignored rather than crashing setup."""
    assert token_from_dict(raw) is None


def test_malformed_expires_at_is_dropped() -> None:
    """An unparseable expiry does not throw away an otherwise valid token."""
    token = token_from_dict(
        {
            "access_token": "access-1",
            "refresh_token": "refresh-1",
            "expires_at": "not-a-date",
            "token_type": "",
        }
    )
    assert token == Token(
        access_token="access-1",
        refresh_token="refresh-1",
        expires_at=None,
        token_type="Bearer",
    )
