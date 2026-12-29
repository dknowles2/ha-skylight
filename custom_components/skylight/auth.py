"""Token serialisation for Skylight config entries.

The sign-in flow itself — emailed verification codes, terms checks, and token
refresh — lives in ``pyskylight.SkylightAuth``. This module only converts
``pyskylight.Token`` values to and from the JSON-safe dicts stored in a config
entry's data.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pyskylight import Token

# Sent with the OAuth code exchange so Skylight labels this session clearly.
DEVICE_NAME = "Home Assistant"


def token_to_dict(token: Token) -> dict[str, Any]:
    """Serialise a token for a config entry."""
    return {
        "access_token": token.access_token,
        "refresh_token": token.refresh_token,
        "expires_at": token.expires_at.isoformat() if token.expires_at else None,
        "token_type": token.token_type,
    }


def token_from_dict(data: Any) -> Token | None:
    """Read a stored token back; anything malformed counts as no token."""
    if not isinstance(data, dict) or not data.get("access_token"):
        return None
    expires_at = None
    if raw := data.get("expires_at"):
        try:
            expires_at = datetime.fromisoformat(raw)
        except TypeError, ValueError:
            expires_at = None
    return Token(
        access_token=data["access_token"],
        refresh_token=data.get("refresh_token"),
        expires_at=expires_at,
        token_type=data.get("token_type") or "Bearer",
    )
