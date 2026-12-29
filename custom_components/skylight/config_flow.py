"""Config flow for the Skylight integration."""

from __future__ import annotations

import logging
import uuid
from collections import Counter
from collections.abc import Mapping
from typing import Any

import probatio
from homeassistant.components.person.const import DOMAIN as PERSON_DOMAIN
from homeassistant.config_entries import (
    SOURCE_REAUTH,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
from pyskylight import (
    AuthenticationError,
    ChallengeExpiredError,
    InvalidVerificationCodeError,
    LoginChallenge,
    Skylight,
    SkylightAuth,
    TermsAcceptanceRequiredError,
    Token,
)

from .auth import DEVICE_NAME, token_to_dict
from .const import (
    CONF_DEVICE_FINGERPRINT,
    CONF_FRAMES,
    CONF_PROFILE_MAP,
    CONF_TOKEN,
    DOMAIN,
)
from .coordinator import SkylightConfigEntry
from .errors import SKYLIGHT_CONNECTION_ERRORS
from .profiles import profile_map

_LOGGER = logging.getLogger(__name__)

CONF_CODE = "code"
CONF_RESEND = "resend"

STEP_VERIFY_DATA_SCHEMA = probatio.Schema(
    {
        probatio.Optional(CONF_CODE): TextSelector(
            TextSelectorConfig(type=TextSelectorType.TEXT, autocomplete="one-time-code")
        ),
        probatio.Optional(CONF_RESEND, default=False): BooleanSelector(),
    }
)

STEP_USER_DATA_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_USERNAME): TextSelector(
            TextSelectorConfig(type=TextSelectorType.EMAIL, autocomplete="username")
        ),
        probatio.Required(CONF_PASSWORD): TextSelector(
            TextSelectorConfig(type=TextSelectorType.PASSWORD, autocomplete="current-password")
        ),
    }
)


class SkylightConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Skylight."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: SkylightConfigEntry) -> SkylightOptionsFlow:
        """Return the options flow, which maps people to Skylight profiles."""
        return SkylightOptionsFlow()

    def __init__(self) -> None:
        """Start with no sign-in in progress."""
        self._data: dict[str, Any] = {}
        self._auth: SkylightAuth | None = None
        self._token: Token | None = None
        self._challenge: LoginChallenge | None = None

    async def _async_sign_in(self, data: Mapping[str, Any]) -> dict[str, str]:
        """Start signing in with the email and password.

        Returns form errors. On success either `_token` is set, or `_challenge`
        is, when Skylight has emailed a code that the `verify` step asks for.
        """
        self._data = {
            CONF_USERNAME: data[CONF_USERNAME],
            CONF_PASSWORD: data[CONF_PASSWORD],
            CONF_DEVICE_FINGERPRINT: data.get(CONF_DEVICE_FINGERPRINT) or str(uuid.uuid4()),
        }
        self._auth = SkylightAuth(
            self._data[CONF_USERNAME],
            self._data[CONF_PASSWORD],
            device_fingerprint=self._data[CONF_DEVICE_FINGERPRINT],
            device_name=DEVICE_NAME,
            session=async_get_clientsession(self.hass),
        )
        self._token = None
        try:
            result = await self._auth.start_login()
        except TermsAcceptanceRequiredError:
            return {"base": "accept_terms"}
        except AuthenticationError:
            return {"base": "invalid_auth"}
        except SKYLIGHT_CONNECTION_ERRORS:
            return {"base": "cannot_connect"}
        except Exception:
            _LOGGER.exception("Unexpected error signing in to Skylight")
            return {"base": "unknown"}
        if isinstance(result, LoginChallenge):
            self._challenge = result
        else:
            self._token = result
        return {}

    async def _async_validate(self) -> tuple[str | None, dict[str, str]]:
        """Confirm the signed-in account works.

        Returns the account's user id and a dict of form errors; exactly one of
        the two is meaningful.
        """
        assert self._auth is not None
        client = Skylight(self._auth, session=async_get_clientsession(self.hass))
        try:
            user = await client.get_user()
        except AuthenticationError:
            return None, {"base": "invalid_auth"}
        except SKYLIGHT_CONNECTION_ERRORS:
            return None, {"base": "cannot_connect"}
        except Exception:
            _LOGGER.exception("Unexpected error validating Skylight credentials")
            return None, {"base": "unknown"}
        return user.id, {}

    async def _async_finish(self) -> tuple[ConfigFlowResult | None, dict[str, str]]:
        """Create or update the entry once signed in; or return the errors."""
        unique_id, errors = await self._async_validate()
        if errors:
            return None, errors
        data = dict(self._data)
        if self._token is not None:
            data[CONF_TOKEN] = token_to_dict(self._token)
        await self.async_set_unique_id(unique_id)
        if self.source == SOURCE_REAUTH:
            # Re-authenticating into a different account would silently
            # repoint every entity, so require the same one.
            self._abort_if_unique_id_mismatch(reason="wrong_account")
            reauth_entry = self._get_reauth_entry()
            return self.async_update_reload_and_abort(
                reauth_entry, data={**reauth_entry.data, **data}
            ), {}
        # The account id is stable across email changes, unlike the address
        # the user typed.
        self._abort_if_unique_id_configured()
        return self.async_create_entry(title=data[CONF_USERNAME], data=data), {}

    async def _async_after_sign_in(self) -> tuple[ConfigFlowResult | None, dict[str, str]]:
        """Go to the code step if Skylight asked for one, else finish."""
        if self._challenge is not None:
            return await self.async_step_verify(), {}
        return await self._async_finish()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Handle the initial step."""
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = await self._async_sign_in(user_input)
            if not errors:
                result, errors = await self._async_after_sign_in()
                if result is not None:
                    return result

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(STEP_USER_DATA_SCHEMA, user_input),
            errors=errors,
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """Handle a token or password that stopped working."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the password again, then for Skylight's emailed code if it wants one."""
        errors: dict[str, str] = {}
        reauth_entry = self._get_reauth_entry()

        if user_input is not None:
            errors = await self._async_sign_in({**reauth_entry.data, **user_input})
            if not errors:
                result, errors = await self._async_after_sign_in()
                if result is not None:
                    return result

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=probatio.Schema(
                {
                    probatio.Required(CONF_PASSWORD): TextSelector(
                        TextSelectorConfig(
                            type=TextSelectorType.PASSWORD, autocomplete="current-password"
                        )
                    )
                }
            ),
            description_placeholders={CONF_USERNAME: reauth_entry.data[CONF_USERNAME]},
            errors=errors,
        )

    async def async_step_verify(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for the six-digit code Skylight emailed, and finish signing in."""
        errors: dict[str, str] = {}
        if self._challenge is None and self._token is None:
            return self.async_abort(reason="code_expired")

        if user_input is not None:
            if self._token is not None:
                # The code was already accepted on an earlier attempt, and only
                # the final account check failed; retry that without re-submitting.
                result, errors = await self._async_finish()
            else:
                assert self._challenge is not None
                result, errors = await self._async_use_code(self._challenge, user_input)
            if result is not None:
                return result

        return self.async_show_form(
            step_id="verify",
            data_schema=STEP_VERIFY_DATA_SCHEMA,
            description_placeholders={CONF_USERNAME: self._data[CONF_USERNAME]},
            errors=errors,
        )

    async def _async_use_code(
        self, challenge: LoginChallenge, user_input: dict[str, Any]
    ) -> tuple[ConfigFlowResult | None, dict[str, str]]:
        """Submit the code (or ask for a new one); return the result or the form errors."""
        resend = bool(user_input.get(CONF_RESEND))
        errors: dict[str, str] = {}
        try:
            if resend:
                await challenge.resend()
            else:
                self._token = await challenge.submit(user_input.get(CONF_CODE) or "")
        except InvalidVerificationCodeError:
            errors = {CONF_CODE: "invalid_code"}
        except (ChallengeExpiredError, TermsAcceptanceRequiredError) as err:
            # Skylight dropped the half-finished sign-in; it has to begin again
            # from the password (which mails a new code), or after the terms.
            await challenge.close()
            self._challenge = None
            reason = (
                "accept_terms" if isinstance(err, TermsAcceptanceRequiredError) else "code_expired"
            )
            return self.async_abort(reason=reason), {}
        except AuthenticationError:
            errors = {"base": "invalid_auth"}
        except SKYLIGHT_CONNECTION_ERRORS:
            errors = {"base": "cannot_connect"}
        except Exception:
            _LOGGER.exception("Unexpected error checking the Skylight code")
            errors = {"base": "unknown"}
        if errors or resend:
            return None, errors
        self._challenge = None
        return await self._async_finish()

    @callback
    def async_remove(self) -> None:
        """Close a half-finished sign-in when the flow is abandoned."""
        if self._challenge is not None:
            self.hass.async_create_task(self._challenge.close())
            self._challenge = None


class SkylightOptionsFlow(OptionsFlow):
    """Pair each Skylight family profile with a Home Assistant person.

    Only needed for "Up for Grabs" chores: those belong to nobody, and the API
    refuses a completion that does not say who claimed it. Assigned chores are
    credited automatically and need no mapping.
    """

    def _fields(self) -> dict[str, str]:
        """Return {form field label: category id} for every family profile.

        The form is keyed by the profile's name rather than its id. Home
        Assistant labels a field from `strings.json` and falls back to the raw
        key when there is no entry — and there cannot be one for something as
        dynamic as a category id, so the form read "21504448" instead of "Jacob".

        Names are unique only in practice, not by construction, so a repeated one
        is qualified by its frame, and a name repeated within a frame by its id.
        Both are ugly; neither loses the mapping.
        """
        entry: SkylightConfigEntry = self.config_entry
        profiles = [
            (frame_data.frame.name or frame_id, category)
            for frame_id, frame_data in entry.runtime_data.data.items()
            for category in frame_data.profiles
        ]
        repeated = Counter(category.label for _, category in profiles)

        fields: dict[str, str] = {}
        for frame_name, category in profiles:
            label = category.label or category.id
            if repeated[category.label] > 1:
                label = f"{label} ({frame_name})"
            if label in fields:
                label = f"{label} [{category.id}]"
            fields[label] = category.id
        return fields

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Choose which settings to change."""
        return self.async_show_menu(step_id="init", menu_options=["frames", "profiles"])

    async def async_step_frames(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Pick which of the account's frames Home Assistant should expose.

        The choices come from the coordinator's `available_frames` rather than
        its data, because data holds only the frames already being exposed —
        offering an excluded frame back is the whole point of the form.
        """
        entry: SkylightConfigEntry = self.config_entry
        frames = entry.runtime_data.available_frames
        if not frames:
            return self.async_abort(reason="no_frames")

        if user_input is not None:
            # Selecting every frame is stored as "all of them", so a frame added
            # to the account later appears instead of being silently excluded by
            # a choice made before it existed.
            chosen = user_input.get(CONF_FRAMES) or []
            return self._save({CONF_FRAMES: [] if set(chosen) == set(frames) else chosen})

        return self.async_show_form(
            step_id="frames",
            data_schema=probatio.Schema(
                {
                    probatio.Optional(
                        CONF_FRAMES,
                        description={
                            "suggested_value": entry.options.get(CONF_FRAMES) or list(frames)
                        },
                    ): SelectSelector(
                        SelectSelectorConfig(
                            options=[
                                SelectOptionDict(value=frame_id, label=name)
                                for frame_id, name in frames.items()
                            ],
                            multiple=True,
                            mode=SelectSelectorMode.LIST,
                        )
                    )
                }
            ),
        )

    def _save(self, changed: dict[str, Any]) -> ConfigFlowResult:
        """Store one step's answers without discarding the other step's.

        `async_create_entry` replaces the whole options dict, so a step that
        passed only its own key would wipe whatever the other step had set.
        """
        return self.async_create_entry(data={**self.config_entry.options, **changed})

    async def async_step_profiles(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show one person picker per profile."""
        entry: SkylightConfigEntry = self.config_entry
        fields = self._fields()
        if not fields:
            return self.async_abort(reason="no_profiles")

        if user_input is not None:
            # Cleared pickers arrive as absent keys; store only real answers so
            # a profile someone deliberately unmapped does not linger.
            return self._save(
                {
                    CONF_PROFILE_MAP: {
                        category_id: user_input[label]
                        for label, category_id in fields.items()
                        if user_input.get(label)
                    }
                }
            )

        current = profile_map(entry)
        return self.async_show_form(
            step_id="profiles",
            data_schema=probatio.Schema(
                {
                    probatio.Optional(
                        label,
                        description={"suggested_value": current.get(category_id)},
                    ): EntitySelector(EntitySelectorConfig(domain=PERSON_DOMAIN))
                    for label, category_id in fields.items()
                }
            ),
        )
