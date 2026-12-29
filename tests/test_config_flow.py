"""Tests for the Skylight config flow."""

from __future__ import annotations

from unittest.mock import AsyncMock, create_autospec, patch

import aiohttp
import pytest
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pyskylight import (
    ApiError,
    AuthenticationError,
    ChallengeExpiredError,
    InvalidVerificationCodeError,
    LoginChallenge,
    TermsAcceptanceRequiredError,
)
from pyskylight.models import User
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.skylight.auth import token_to_dict
from custom_components.skylight.config_flow import SkylightConfigFlow
from custom_components.skylight.const import CONF_DEVICE_FINGERPRINT, CONF_TOKEN, DOMAIN

from .conftest import EMAIL, PASSWORD, TOKEN, USER_ID

pytestmark = pytest.mark.usefixtures("mock_setup_entry")

USER_INPUT = {CONF_USERNAME: EMAIL, CONF_PASSWORD: PASSWORD}


async def test_full_flow(hass: HomeAssistant, mock_client: AsyncMock) -> None:
    """A valid account creates an entry keyed on the account id."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert not result["errors"]

    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == EMAIL
    data = result["data"]
    assert {key: data[key] for key in USER_INPUT} == USER_INPUT
    # The token is kept so a restart needs no sign-in, and with it no emailed code.
    assert data[CONF_TOKEN] == token_to_dict(TOKEN)
    assert data[CONF_DEVICE_FINGERPRINT]
    assert result["result"].unique_id == USER_ID


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (AuthenticationError("nope"), "invalid_auth"),
        (ApiError(500, "boom"), "cannot_connect"),
        (aiohttp.ClientError("connection reset"), "cannot_connect"),
        (TimeoutError(), "cannot_connect"),
        (RuntimeError("surprise"), "unknown"),
    ],
)
async def test_errors_are_recoverable(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    error: Exception,
    expected: str,
) -> None:
    """A failure shows on the form, and the user can correct it in place."""
    mock_client.get_user.side_effect = error
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": expected}

    # Recover without restarting the flow.
    mock_client.get_user.side_effect = None
    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_duplicate_account_aborts(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    """The same Skylight account cannot be added twice."""
    mock_config_entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reauth_updates_password(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    """Re-authenticating rewrites the stored password in place."""
    mock_config_entry.add_to_hass(hass)
    result = await mock_config_entry.start_reauth_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reauth_confirm"
    # Home Assistant adds a "name" placeholder of its own alongside ours.
    assert result["description_placeholders"][CONF_USERNAME] == EMAIL

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "new-password"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert mock_config_entry.data[CONF_PASSWORD] == "new-password"
    assert mock_config_entry.data[CONF_USERNAME] == EMAIL


async def test_reauth_shows_errors(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    """A wrong password during reauth is reported, not stored."""
    mock_config_entry.add_to_hass(hass)
    mock_client.get_user.side_effect = AuthenticationError("nope")
    result = await mock_config_entry.start_reauth_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "wrong"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}
    assert mock_config_entry.data[CONF_PASSWORD] == PASSWORD


async def test_reauth_rejects_a_different_account(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    """Signing in as someone else would silently repoint every entity."""
    mock_config_entry.add_to_hass(hass)
    mock_client.get_user.return_value = User.from_response(
        {"id": "99999", "email": "someone.else@example.com"}
    )
    result = await mock_config_entry.start_reauth_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "another-password"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "wrong_account"
    assert mock_config_entry.data[CONF_PASSWORD] == PASSWORD


START_LOGIN = "custom_components.skylight.config_flow.SkylightAuth.start_login"


def code_challenge(*submit_results: object) -> AsyncMock:
    """A sign-in paused for Skylight's emailed code.

    `submit` answers with `submit_results` in turn: a token to accept the code,
    an exception to refuse it.
    """
    challenge = create_autospec(LoginChallenge, instance=True)
    challenge.submit.side_effect = list(submit_results)
    return challenge


async def test_a_code_is_asked_for_and_kept_out_of_the_entry(
    hass: HomeAssistant, mock_client: AsyncMock
) -> None:
    """When Skylight emails a code, the flow asks for it before creating the entry."""
    challenge = code_challenge(InvalidVerificationCodeError("no"), TOKEN)
    with patch(START_LOGIN, new=AsyncMock(return_value=challenge)):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "verify"
        assert result["description_placeholders"][CONF_USERNAME] == EMAIL

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"code": "000000"}
        )
        assert result["type"] is FlowResultType.FORM
        assert result["errors"] == {"code": "invalid_code"}

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"code": "123456"}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_TOKEN] == token_to_dict(TOKEN)
    assert "code" not in result["data"]
    assert [c.args for c in challenge.submit.await_args_list] == [("000000",), ("123456",)]


async def test_a_new_code_can_be_requested(hass: HomeAssistant, mock_client: AsyncMock) -> None:
    """Ticking "email me a new code" resends rather than submitting an empty code."""
    challenge = code_challenge(TOKEN)
    with patch(START_LOGIN, new=AsyncMock(return_value=challenge)):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"resend": True})
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "verify"
        assert not result["errors"]
        challenge.resend.assert_awaited_once()
        challenge.submit.assert_not_awaited()

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"code": "123456"}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_an_expired_sign_in_aborts(hass: HomeAssistant, mock_client: AsyncMock) -> None:
    """Skylight ending the half-finished sign-in closes it and has to start again."""
    challenge = code_challenge(ChallengeExpiredError("too late"))
    with patch(START_LOGIN, new=AsyncMock(return_value=challenge)):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"code": "123456"}
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "code_expired"
    challenge.close.assert_awaited_once()


async def test_an_expired_resend_closes_and_aborts(
    hass: HomeAssistant, mock_client: AsyncMock
) -> None:
    """If Skylight expires the challenge on resend, the session is closed and the flow aborts."""
    challenge = code_challenge()
    challenge.resend.side_effect = ChallengeExpiredError("too late")
    with patch(START_LOGIN, new=AsyncMock(return_value=challenge)):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"resend": True})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "code_expired"
    challenge.close.assert_awaited_once()


async def test_transient_finish_error_after_code_can_be_retried(
    hass: HomeAssistant, mock_client: AsyncMock
) -> None:
    """Retrying after a transient get_user error finishes without re-submitting."""
    user = mock_client.get_user.return_value
    mock_client.get_user.side_effect = [aiohttp.ClientError(), user]
    challenge = code_challenge(TOKEN)
    with patch(START_LOGIN, new=AsyncMock(return_value=challenge)):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"code": "123456"}
        )
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "verify"
        assert result["errors"] == {"base": "cannot_connect"}

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"code": "123456"}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_TOKEN] == token_to_dict(TOKEN)
    challenge.submit.assert_awaited_once_with("123456")


async def test_abandoning_the_code_step_closes_the_sign_in(
    hass: HomeAssistant, mock_client: AsyncMock
) -> None:
    """The half-signed-in session is not left open when the dialog is closed."""
    challenge = code_challenge()
    with patch(START_LOGIN, new=AsyncMock(return_value=challenge)):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
        hass.config_entries.flow.async_abort(result["flow_id"])
        await hass.async_block_till_done()
    challenge.close.assert_awaited_once()


async def test_reauth_with_a_code_stores_the_new_token(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    """Reauth asks for the code too, and keeps the entry's device id."""
    mock_config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        mock_config_entry,
        data={**mock_config_entry.data, CONF_DEVICE_FINGERPRINT: "device-1"},
    )
    challenge = code_challenge(TOKEN)
    with patch(START_LOGIN, new=AsyncMock(return_value=challenge)):
        result = await mock_config_entry.start_reauth_flow(hass)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_PASSWORD: PASSWORD}
        )
        assert result["step_id"] == "verify"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"code": "123456"}
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert mock_config_entry.data[CONF_TOKEN] == token_to_dict(TOKEN)
    assert mock_config_entry.data[CONF_DEVICE_FINGERPRINT] == "device-1"


async def test_a_refused_password_is_reported(hass: HomeAssistant, mock_client: AsyncMock) -> None:
    """Skylight refusing the password at sign-in shows on the form."""
    with patch(START_LOGIN, new=AsyncMock(side_effect=AuthenticationError("no"))):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}


async def test_updated_terms_are_explained(hass: HomeAssistant, mock_client: AsyncMock) -> None:
    """The form says to accept Skylight's terms, rather than "invalid authentication"."""
    with patch(START_LOGIN, new=AsyncMock(side_effect=TermsAcceptanceRequiredError("terms"))):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "accept_terms"}


@pytest.mark.parametrize(
    ("side_effect", "error"),
    [
        (ApiError(503, "Service Unavailable"), "cannot_connect"),
        (aiohttp.ClientError(), "cannot_connect"),
        (TimeoutError(), "cannot_connect"),
        (RuntimeError("boom"), "unknown"),
    ],
)
async def test_sign_in_failures_show_on_the_form(
    hass: HomeAssistant, mock_client: AsyncMock, side_effect: Exception, error: str
) -> None:
    """An outage or a bug at the password step leaves the form up to try again."""
    with patch(START_LOGIN, new=AsyncMock(side_effect=side_effect)):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert result["errors"] == {"base": error}


@pytest.mark.parametrize(
    ("side_effect", "error"),
    [
        (AuthenticationError("no"), "invalid_auth"),
        (aiohttp.ClientError(), "cannot_connect"),
        (RuntimeError("boom"), "unknown"),
    ],
)
async def test_code_step_failures_can_be_retried(
    hass: HomeAssistant, mock_client: AsyncMock, side_effect: Exception, error: str
) -> None:
    """A failure that is not Skylight ending the sign-in keeps the code form up."""
    challenge = code_challenge(side_effect, TOKEN)
    with patch(START_LOGIN, new=AsyncMock(return_value=challenge)):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"code": "123456"}
        )
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "verify"
        assert result["errors"] == {"base": error}

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"code": "123456"}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_updated_terms_after_the_code_abort(
    hass: HomeAssistant, mock_client: AsyncMock
) -> None:
    """Terms that turn up after the code end the flow with the explanation."""
    challenge = code_challenge(TermsAcceptanceRequiredError("terms"))
    with patch(START_LOGIN, new=AsyncMock(return_value=challenge)):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"code": "123456"}
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "accept_terms"


async def test_reauth_sign_in_failures_show_on_the_form(
    hass: HomeAssistant, mock_client: AsyncMock, mock_config_entry: MockConfigEntry
) -> None:
    """A refused password at reauth keeps the reauth form up."""
    mock_config_entry.add_to_hass(hass)
    with patch(START_LOGIN, new=AsyncMock(side_effect=AuthenticationError("no"))):
        result = await mock_config_entry.start_reauth_flow(hass)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_PASSWORD: "wrong"}
        )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reauth_confirm"
    assert result["errors"] == {"base": "invalid_auth"}


async def test_the_code_step_needs_a_sign_in_in_progress(hass: HomeAssistant) -> None:
    """Reached with nothing to finish, the code step ends the flow."""
    flow = SkylightConfigFlow()
    flow.hass = hass
    result = await flow.async_step_verify({"code": "123456"})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "code_expired"
