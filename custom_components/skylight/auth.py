"""Signing in to Skylight, including the code Skylight emails since November 2026.

`pyskylight.PasswordAuth` (0.6.0) signs in with the email and password alone.
Skylight now answers a correct password with a six-digit code mailed to the
account, and that flow cannot finish it: the password step redirects to
``/auth/mfa_challenge/start``, which sends the mail, and the session never
reaches the OAuth authorization code. Worse, pyskylight keeps tokens only in
memory, so every Home Assistant restart signed in again from scratch.

This module extends it rather than replacing it:

* :class:`SkylightAuth` starts from a stored token and refreshes it, reporting
  every new token through ``on_token`` so the caller can store it. A restart
  then needs no sign-in at all.
* When a sign-in is unavoidable in the background (no token, or the refresh
  token was refused), it stops *before* ``/auth/mfa_challenge/start``: a poll
  must never mail a code nobody is waiting for. It raises
  :class:`VerificationRequired`, which the coordinator turns into a reauth.
* :meth:`SkylightAuth.start_login` is the interactive sign-in the config flow
  uses. When Skylight asks for a code it returns a :class:`LoginChallenge`,
  which holds the half-signed-in session open until the code is typed in.

The order of the steps follows the flow verified live against
app.ourskylight.com on 2026-11-11 (chrischall/skylight-mcp#276/#277): the
sign-in form first, then the password, the code if asked, and only then
``/oauth/authorize``.
"""

from __future__ import annotations

import html
import re
import secrets
from collections.abc import Callable
from datetime import datetime
from typing import Any
from urllib.parse import parse_qs, urljoin, urlsplit

import aiohttp
from pyskylight import PasswordAuth
from pyskylight.auth import _csrf_token, _pkce_pair
from pyskylight.const import BASE_URL, CLIENT_ID, DEFAULT_TIMEOUT, REDIRECT_URI, SCOPE
from pyskylight.exceptions import ApiError, AuthenticationError
from pyskylight.models import Token

# The browser the live-verified flow presents as. The sign-in pages are the web
# app's; the API calls keep pyskylight's own user agent.
LOGIN_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

# Sent with the code exchange, as the web app does. The fingerprint stays the
# same for an entry, so Skylight sees one device rather than a new one per
# sign-in — which is what decides whether it asks for a code again.
DEVICE_PARAMS = {
    "skylight_api_client_device_platform": "web",
    "skylight_api_client_device_name": "Home Assistant",
    "skylight_api_client_device_os_version": "unknown",
    "skylight_api_client_device_app_version": "unknown",
    "skylight_api_client_device_hardware": "Home Assistant",
    "source": "js-mobile",
}

_SIGNED_IN = "/auth/session/success"
_SIGN_IN_FORM = "/auth/session/new"
_CHALLENGE = "/auth/mfa_challenge"
_TERMS = "/auth/terms_acceptance"
_REDIRECTS = (301, 302, 303, 307, 308)
_HTTP_ERROR = 400
_INPUT_RE = re.compile(r"<input\b[^>]*>", re.IGNORECASE)
_TOKEN_NAME_RE = re.compile(r"""\bname\s*=\s*["']authenticity_token["']""", re.IGNORECASE)
_VALUE_RE = re.compile(r"""\bvalue\s*=\s*["']([^"']*)["']""", re.IGNORECASE)
_PASSWORD_FIELD_RE = re.compile(r"""\bname\s*=\s*["']password["']""", re.IGNORECASE)
_CODE_RE = re.compile(r"^\d{6}$")


class VerificationRequired(AuthenticationError):
    """Skylight wants the code it emails, and nobody is there to type it in."""


class InvalidVerificationCode(AuthenticationError):
    """Skylight refused the code; the challenge is still open for another try."""


class TermsAcceptanceRequired(AuthenticationError):
    """Skylight wants the account holder to accept updated terms in its app first."""


class ChallengeExpired(AuthenticationError):
    """Skylight ended the half-finished sign-in; it has to start again."""


def _form_token(page: str) -> str:
    """Return the CSRF token a Rails form posts.

    The form's hidden ``authenticity_token`` input is preferred: Skylight's pages
    carry both it and a ``csrf-token`` meta tag, with different values, and the
    POST was verified against the input. The meta tag is the fallback.
    """
    for tag in _INPUT_RE.findall(page):
        if _TOKEN_NAME_RE.search(tag) and (value := _VALUE_RE.search(tag)):
            return html.unescape(value.group(1))
    return _csrf_token(page)


def _bare(path: str | None) -> str | None:
    """Return a redirect path without its query, for comparing and for messages."""
    return path.split("?", 1)[0] if path is not None else None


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


class SkylightAuth(PasswordAuth):
    """`PasswordAuth` that starts from a stored token and handles the emailed code.

    Args:
        email: Skylight account email.
        password: Skylight account password.
        device_fingerprint: A stable id for this installation.
        token: A previously stored token to start from.
        on_token: Called with every new token, so it can be stored.
        session, base_url, cookie_jar, timeout: as for `PasswordAuth`.
    """

    def __init__(
        self,
        email: str,
        password: str,
        *,
        device_fingerprint: str,
        token: Token | None = None,
        on_token: Callable[[Token], None] | None = None,
        session: aiohttp.ClientSession | None = None,
        base_url: str = BASE_URL,
        cookie_jar: aiohttp.abc.AbstractCookieJar | None = None,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        super().__init__(
            email,
            password,
            session=session,
            base_url=base_url,
            cookie_jar=cookie_jar,
            timeout=timeout,
        )
        self._token = token
        self._on_token = on_token
        self._device_fingerprint = device_fingerprint

    async def access_token(self) -> str:
        """Return a valid access token, refreshing (and reporting) as needed."""
        before = self._token
        try:
            return await super().access_token()
        finally:
            self._report(before)

    async def refresh(self) -> str:
        """Mint a new access token after a 401, reporting it."""
        before = self._token
        try:
            return await super().refresh()
        finally:
            self._report(before)

    def _report(self, before: Token | None) -> None:
        if self._token is not None and self._token is not before and self._on_token:
            self._on_token(self._token)

    async def _login(self) -> Token:
        """Sign in without anyone at the keyboard.

        Called by `PasswordAuth` when there is no token or the refresh token
        was refused. If Skylight wants a code this raises
        :class:`VerificationRequired` without asking for one to be sent.
        """
        result = await self._sign_in(interactive=False)
        assert isinstance(result, Token)  # interactive=False never returns a challenge
        return result

    async def start_login(self) -> Token | LoginChallenge:
        """Sign in with someone at the keyboard.

        Returns the token, or a :class:`LoginChallenge` when Skylight has emailed
        a code. The challenge owns an open session: call its `submit` with the
        code, or `close` it.
        """
        result = await self._sign_in(interactive=True)
        if isinstance(result, Token):
            self._accept(result)
        return result

    def _accept(self, token: Token) -> None:
        before = self._token
        self._token = token
        self._report(before)

    async def _sign_in(self, *, interactive: bool) -> Token | LoginChallenge:
        session = aiohttp.ClientSession(
            headers={"User-Agent": LOGIN_USER_AGENT}, cookie_jar=self._cookie_jar
        )
        handed_over = False
        try:
            page, landed = await self._get(session, f"{self._base_url}{_SIGN_IN_FORM}")
            if page is None:
                raise AuthenticationError(f"the sign-in page redirected to {landed}")
            status, path, body = await self._post(
                session,
                "/auth/session",
                {
                    "authenticity_token": _form_token(page),
                    "email": self._email,
                    "password": self._password,
                },
                referer=_SIGN_IN_FORM,
            )
            step = _bare(path)
            if step == _SIGNED_IN:
                return await self._authorize(session)
            if step is not None and step.startswith(_SIGN_IN_FORM):
                raise AuthenticationError("Skylight rejected the email or password")
            if path is not None and step is not None and step.startswith(_CHALLENGE):
                if not interactive:
                    raise VerificationRequired(
                        "Skylight wants the verification code it emails; re-authenticate"
                        " in Home Assistant to enter it"
                    )
                # GETting the start URL is what sends the email.
                form = await self._load_form(session, urljoin(f"{self._base_url}/", path))
                handed_over = True
                return LoginChallenge(self, session, form)
            if step is not None and step.startswith(_TERMS):
                # Seen live on 2026-12-08: updated terms block every sign-in,
                # headless or not, until someone accepts them in a browser.
                raise TermsAcceptanceRequired(
                    "Skylight wants updated terms accepted; sign in at"
                    " app.ourskylight.com, accept them, then re-authenticate"
                )
            if path is None and _PASSWORD_FIELD_RE.search(body or ""):
                # The form re-rendered rather than redirecting: still a refusal.
                raise AuthenticationError("Skylight rejected the email or password")
            if path is None and status >= _HTTP_ERROR:
                raise ApiError(status, f"/auth/session returned HTTP {status}")
            raise AuthenticationError(
                f"sign-in stopped at an unexpected step (HTTP {status}"
                + (f" redirect to {step})" if step else ")")
            )
        finally:
            if not handed_over:
                await session.close()

    def _path(self, location: str, base: str) -> str:
        """Return a same-origin redirect's path; refuse any other redirect."""
        target = urlsplit(urljoin(base, location))
        origin = urlsplit(self._base_url)
        if (target.scheme, target.netloc) != (origin.scheme, origin.netloc):
            raise AuthenticationError("sign-in redirected off Skylight; refusing to follow")
        return target.path + (f"?{target.query}" if target.query else "")

    async def _get(self, session: aiohttp.ClientSession, url: str) -> tuple[str | None, str]:
        """GET a page without following redirects: (body, its path) or (None, redirect path)."""
        async with session.get(url, allow_redirects=False, timeout=self._timeout) as resp:
            if resp.status in _REDIRECTS:
                return None, self._path(resp.headers.get("Location", ""), url)
            if resp.status >= _HTTP_ERROR:
                # An outage or an edge block, not a verdict on the password.
                raise ApiError(resp.status, f"{urlsplit(url).path} returned HTTP {resp.status}")
            return await resp.text(), urlsplit(url).path

    async def _post(
        self,
        session: aiohttp.ClientSession,
        path: str,
        data: dict[str, str],
        *,
        referer: str,
    ) -> tuple[int, str | None, str | None]:
        """POST a form: (status, redirect path or None, body when not a redirect)."""
        url = f"{self._base_url}{path}"
        async with session.post(
            url,
            data=data,
            allow_redirects=False,
            timeout=self._timeout,
            headers={"Origin": self._base_url, "Referer": f"{self._base_url}{referer}"},
        ) as resp:
            if resp.status in _REDIRECTS:
                return resp.status, self._path(resp.headers.get("Location", ""), url), None
            return resp.status, None, await resp.text()

    async def _load_form(self, session: aiohttp.ClientSession, url: str) -> str:
        """Follow same-origin redirects to the code form and return its CSRF token."""
        for _ in range(4):
            page, path = await self._get(session, url)
            if page is not None:
                return _form_token(page)
            if path.startswith(_SIGN_IN_FORM):
                raise ChallengeExpired("Skylight ended the sign-in before the code was entered")
            url = urljoin(f"{self._base_url}/", path)
        raise AuthenticationError("too many redirects loading the verification-code form")

    async def _authorize(self, session: aiohttp.ClientSession) -> Token:
        """Trade the signed-in session for an authorization code, then tokens."""
        verifier, challenge = _pkce_pair()
        state = secrets.token_urlsafe(24)
        url = f"{self._base_url}/oauth/authorize"
        params: dict[str, str] | None = {
            "client_id": CLIENT_ID,
            "response_type": "code",
            "scope": SCOPE,
            "redirect_uri": REDIRECT_URI,
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        code = None
        for _ in range(4):
            async with session.get(
                url, params=params, allow_redirects=False, timeout=self._timeout
            ) as resp:
                location = resp.headers.get("Location", "")
                if resp.status not in _REDIRECTS or not location:
                    raise AuthenticationError(
                        f"/oauth/authorize answered HTTP {resp.status} without a code"
                    )
                target = urljoin(str(resp.url), location)
            if target.startswith(REDIRECT_URI):
                query = parse_qs(urlsplit(target).query)
                if error := query.get("error"):
                    raise AuthenticationError(f"authorization denied: {error[0]}")
                if query.get("state", [None])[0] != state:
                    raise AuthenticationError("OAuth state mismatch; aborting sign-in")
                code = query.get("code", [None])[0]
                break
            url, params = urljoin(f"{self._base_url}/", self._path(location, url)), None
        if not code:
            raise AuthenticationError("/oauth/authorize did not return an authorization code")

        return await self._exchange(
            session,
            {
                "grant_type": "authorization_code",
                "client_id": CLIENT_ID,
                "scope": SCOPE,
                "code": code,
                "redirect_uri": REDIRECT_URI,
                "code_verifier": verifier,
                "skylight_api_client_device_fingerprint": self._device_fingerprint,
                **DEVICE_PARAMS,
            },
        )


class LoginChallenge:
    """A sign-in paused at Skylight's emailed-code form.

    Holds the session that passed the password step. `submit` finishes the
    sign-in; a wrong code leaves the challenge open for another try.
    """

    def __init__(self, auth: SkylightAuth, session: aiohttp.ClientSession, form_token: str) -> None:
        self._auth = auth
        self._session = session
        self._form_token = form_token

    async def submit(self, code: str) -> Token:
        """Send the code; return the token and hand it to the auth object."""
        code = re.sub(r"\s+", "", code or "")
        if not _CODE_RE.match(code):
            raise InvalidVerificationCode("the code Skylight emails is six digits")
        auth = self._auth
        status, path, _ = await auth._post(
            self._session,
            _CHALLENGE,
            {"authenticity_token": self._form_token, "code": code},
            referer=f"{_CHALLENGE}/new",
        )
        step = _bare(path)
        if path is not None and step is not None and step.startswith(_CHALLENGE):
            # A wrong code redirects back to the form, with a fresh CSRF token.
            self._form_token = await auth._load_form(
                self._session, urljoin(f"{auth._base_url}/", path)
            )
            raise InvalidVerificationCode("Skylight did not accept that code")
        if step is not None and step.startswith(_SIGN_IN_FORM):
            await self.close()
            raise ChallengeExpired("Skylight ended the sign-in before the code was accepted")
        if step is not None and step.startswith(_TERMS):
            await self.close()
            raise TermsAcceptanceRequired(
                "Skylight wants updated terms accepted; sign in at app.ourskylight.com,"
                " accept them, then re-authenticate"
            )
        if step is None:
            if status >= _HTTP_ERROR:
                raise ApiError(status, f"{_CHALLENGE} returned HTTP {status}")
            raise AuthenticationError(
                f"the verification step answered HTTP {status} instead of redirecting"
            )
        # Verified live, a right code lands on /auth/session/success. Any other
        # same-origin landing is tried too: if the session is signed in,
        # authorize hands out a code; if not, it says so.
        token = await auth._authorize(self._session)
        auth._accept(token)
        await self.close()
        return token

    async def resend(self) -> None:
        """Ask Skylight to email a new code."""
        self._form_token = await self._auth._load_form(
            self._session, f"{self._auth._base_url}{_CHALLENGE}/start?resend=true"
        )

    async def close(self) -> None:
        """Drop the half-signed-in session."""
        if not self._session.closed:
            await self._session.close()
