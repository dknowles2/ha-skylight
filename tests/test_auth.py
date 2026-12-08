"""Tests for signing in to Skylight, against a fake of its sign-in pages.

The fake follows the flow verified live on 2026-11-11: the Rails sign-in form,
the password POST, the emailed-code challenge when Skylight wants one, then the
OAuth authorize and token steps. It counts the emails it would have sent, which
is the one thing a background sign-in must never do.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
from collections.abc import AsyncGenerator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from pyskylight.const import REDIRECT_URI
from pyskylight.exceptions import ApiError, AuthenticationError
from pyskylight.models import Token

from custom_components.skylight.auth import (
    ChallengeExpired,
    InvalidVerificationCode,
    LoginChallenge,
    SkylightAuth,
    TermsAcceptanceRequired,
    VerificationRequired,
    token_from_dict,
    token_to_dict,
)

EMAIL = "user@example.com"
PASSWORD = "hunter2"
CODE = "123456"
FINGERPRINT = "device-1"


@dataclass
class FakeSkylight:
    """What the fake server has seen and decided."""

    wants_code: bool = False
    success_query: str = ""
    password_status: int | None = None
    wants_terms: bool = False
    emails_sent: int = 0
    wrong_codes: int = 0
    form_round: int = 0
    signed_in: set[str] = field(default_factory=set)
    pending: set[str] = field(default_factory=set)
    challenges: dict[str, str] = field(default_factory=dict)
    refresh_tokens: set[str] = field(default_factory=lambda: {"refresh-0"})
    token_requests: list[dict[str, str]] = field(default_factory=list)
    issued: int = 0

    def app(self) -> web.Application:
        app = web.Application()
        app.router.add_get("/auth/session/new", self.sign_in_form)
        app.router.add_post("/auth/session", self.sign_in)
        app.router.add_get("/auth/mfa_challenge/start", self.challenge_start)
        app.router.add_get("/auth/mfa_challenge/new", self.challenge_form)
        app.router.add_post("/auth/mfa_challenge", self.challenge_submit)
        app.router.add_get("/auth/session/success", self.success)
        app.router.add_get("/oauth/authorize", self.authorize)
        app.router.add_post("/oauth/token", self.token)
        return app

    @staticmethod
    def _sid(request: web.Request) -> str:
        return request.cookies.get("sid", "")

    @staticmethod
    def _redirect(path: str, sid: str | None = None) -> web.Response:
        response = web.Response(status=302, headers={"Location": path})
        if sid:
            response.set_cookie("sid", sid)
        return response

    async def sign_in_form(self, request: web.Request) -> web.Response:
        sid = secrets.token_hex(8)
        # Both tokens, as the real page serves them; only the form's is accepted.
        response = web.Response(
            content_type="text/html",
            text=(
                '<meta name="csrf-token" content="meta-token">'
                '<form><input type="hidden" name="authenticity_token" value="form-token">'
                '<input name="email"><input name="password" type="password"></form>'
            ),
        )
        response.set_cookie("sid", sid)
        return response

    async def sign_in(self, request: web.Request) -> web.Response:
        if self.password_status:
            return web.Response(status=self.password_status, text="Service Unavailable")
        form = await request.post()
        sid = self._sid(request)
        if form.get("authenticity_token") != "form-token" or not sid:
            return web.Response(status=422, text="InvalidAuthenticityToken")
        if form.get("email") != EMAIL or form.get("password") != PASSWORD:
            return self._redirect("/auth/session/new")
        if self.wants_terms:
            return self._redirect("/auth/terms_acceptance/new")
        if self.wants_code:
            self.pending.add(sid)
            return self._redirect("/auth/mfa_challenge/start")
        self.signed_in.add(sid)
        return self._redirect("/auth/session/success")

    async def challenge_start(self, request: web.Request) -> web.Response:
        if self._sid(request) not in self.pending:
            return self._redirect("/auth/session/new")
        self.emails_sent += 1
        return self._redirect("/auth/mfa_challenge/new")

    async def challenge_form(self, request: web.Request) -> web.Response:
        sid = self._sid(request)
        if sid not in self.pending:
            return self._redirect("/auth/session/new")
        self.form_round += 1
        self.challenges[sid] = f"mfa-token-{self.form_round}"
        return web.Response(
            content_type="text/html",
            text=(
                f'<input value="{self.challenges[sid]}" name="authenticity_token" type="hidden">'
                '<input name="code">'
            ),
        )

    async def challenge_submit(self, request: web.Request) -> web.Response:
        form = await request.post()
        sid = self._sid(request)
        if sid not in self.pending or form.get("authenticity_token") != self.challenges.get(sid):
            return self._redirect("/auth/session/new")
        if form.get("code") != CODE:
            self.wrong_codes += 1
            if self.wrong_codes >= 3:
                self.pending.discard(sid)
                return self._redirect("/auth/session/new")
            return self._redirect("/auth/mfa_challenge/new")
        self.pending.discard(sid)
        self.signed_in.add(sid)
        return self._redirect(f"/auth/session/success{self.success_query}")

    async def success(self, request: web.Request) -> web.Response:
        return web.Response(text="signed in")

    async def authorize(self, request: web.Request) -> web.Response:
        if self._sid(request) not in self.signed_in:
            return self._redirect("/auth/session/new")
        query = request.query
        if query.get("code_challenge_method") != "S256" or not query.get("code_challenge"):
            return web.Response(status=400, text="Code challenge is required.")
        self.issued_challenge = query["code_challenge"]
        target = f"{REDIRECT_URI}?{urlencode({'code': 'auth-code', 'state': query['state']})}"
        return self._redirect(target)

    async def token(self, request: web.Request) -> web.Response:
        form = dict(await request.post())
        self.token_requests.append(form)
        if form["grant_type"] == "authorization_code":
            digest = hashlib.sha256(form["code_verifier"].encode()).digest()
            challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
            if form["code"] != "auth-code" or challenge != self.issued_challenge:
                return web.json_response({"error": "invalid_grant"}, status=400)
        elif form["refresh_token"] not in self.refresh_tokens:
            return web.json_response({"error": "invalid_grant"}, status=400)
        else:
            # Skylight rotates refresh tokens: the old one stops working.
            self.refresh_tokens.discard(form["refresh_token"])
        self.issued += 1
        refresh = f"refresh-{self.issued}"
        self.refresh_tokens.add(refresh)
        return web.json_response(
            {"access_token": f"access-{self.issued}", "refresh_token": refresh, "expires_in": 7200}
        )


@pytest.fixture
def skylight() -> FakeSkylight:
    """The fake's state."""
    return FakeSkylight()


@pytest.fixture
async def base_url(skylight: FakeSkylight, socket_enabled: None) -> AsyncGenerator[str]:
    """Serve the fake on localhost (the harness allows 127.0.0.1 once sockets are on)."""
    server = TestServer(skylight.app(), host="127.0.0.1")
    await server.start_server()
    yield str(server.make_url("")).rstrip("/")
    await server.close()


@pytest.fixture
async def session() -> AsyncGenerator[aiohttp.ClientSession]:
    """The session refresh grants go through (Home Assistant's, in real use)."""
    async with aiohttp.ClientSession() as client_session:
        yield client_session


def make_auth(
    base_url: str,
    session: aiohttp.ClientSession,
    *,
    password: str = PASSWORD,
    token: Token | None = None,
    stored: list[Token] | None = None,
) -> SkylightAuth:
    # aiohttp refuses cookies for a bare IP address unless the jar is unsafe.
    return SkylightAuth(
        EMAIL,
        password,
        device_fingerprint=FINGERPRINT,
        token=token,
        on_token=stored.append if stored is not None else None,
        session=session,
        base_url=base_url,
        cookie_jar=aiohttp.CookieJar(unsafe=True),
    )


async def test_signing_in_without_a_code(
    skylight: FakeSkylight, base_url: str, session: aiohttp.ClientSession
) -> None:
    """With no challenge, the interactive sign-in returns a token straight away."""
    stored: list[Token] = []
    auth = make_auth(base_url, session, stored=stored)

    token = await auth.start_login()

    assert isinstance(token, Token)
    assert token.access_token == "access-1"
    assert stored == [token]
    assert skylight.emails_sent == 0
    exchange = skylight.token_requests[-1]
    assert exchange["skylight_api_client_device_fingerprint"] == FINGERPRINT
    assert exchange["redirect_uri"] == REDIRECT_URI


async def test_a_background_sign_in_never_sends_a_code(
    skylight: FakeSkylight, base_url: str, session: aiohttp.ClientSession
) -> None:
    """A poll that needs a sign-in stops before Skylight mails anything."""
    skylight.wants_code = True
    auth = make_auth(base_url, session)

    with pytest.raises(VerificationRequired):
        await auth.access_token()

    assert skylight.emails_sent == 0
    # A reauth is what the coordinator makes of it.
    assert issubclass(VerificationRequired, AuthenticationError)


async def test_signing_in_with_the_emailed_code(
    skylight: FakeSkylight, base_url: str, session: aiohttp.ClientSession
) -> None:
    """The challenge holds the session open; a wrong code can be retried."""
    skylight.wants_code = True
    stored: list[Token] = []
    auth = make_auth(base_url, session, stored=stored)

    challenge = await auth.start_login()
    assert isinstance(challenge, LoginChallenge)
    assert skylight.emails_sent == 1
    assert stored == []

    with pytest.raises(InvalidVerificationCode):
        await challenge.submit("000000")
    # The retry posts the form's fresh CSRF token, not the stale one.
    token = await challenge.submit(" 123 456 ")

    assert token.access_token == "access-1"
    assert auth.token == token
    assert stored == [token]
    assert skylight.emails_sent == 1
    assert await auth.access_token() == "access-1"


async def test_a_malformed_code_is_refused_without_asking_skylight(
    skylight: FakeSkylight, base_url: str, session: aiohttp.ClientSession
) -> None:
    """Six digits or nothing; a typo costs no attempt."""
    skylight.wants_code = True
    challenge = await make_auth(base_url, session).start_login()
    assert isinstance(challenge, LoginChallenge)

    with pytest.raises(InvalidVerificationCode):
        await challenge.submit("12ab56")
    assert skylight.wrong_codes == 0
    await challenge.close()


async def test_a_new_code_can_be_requested(
    skylight: FakeSkylight, base_url: str, session: aiohttp.ClientSession
) -> None:
    """Resending mails again and keeps the challenge usable."""
    skylight.wants_code = True
    challenge = await make_auth(base_url, session).start_login()
    assert isinstance(challenge, LoginChallenge)

    await challenge.resend()
    assert skylight.emails_sent == 2
    assert (await challenge.submit(CODE)).access_token == "access-1"


async def test_too_many_wrong_codes_end_the_sign_in(
    skylight: FakeSkylight, base_url: str, session: aiohttp.ClientSession
) -> None:
    """Skylight dropping the challenge is reported as expired, not as a bad code."""
    skylight.wants_code = True
    challenge = await make_auth(base_url, session).start_login()
    assert isinstance(challenge, LoginChallenge)

    for _ in range(2):
        with pytest.raises(InvalidVerificationCode):
            await challenge.submit("000000")
    with pytest.raises(ChallengeExpired):
        await challenge.submit("000000")


async def test_a_wrong_password_is_not_mistaken_for_a_code_request(
    skylight: FakeSkylight, base_url: str, session: aiohttp.ClientSession
) -> None:
    """A refused password says so, and mails nothing."""
    skylight.wants_code = True
    auth = make_auth(base_url, session, password="wrong")

    with pytest.raises(AuthenticationError) as err:
        await auth.start_login()

    assert not isinstance(err.value, VerificationRequired)
    assert skylight.emails_sent == 0


async def test_a_stored_token_needs_no_sign_in(
    skylight: FakeSkylight, base_url: str, session: aiohttp.ClientSession
) -> None:
    """After a restart the stored token is used as is."""
    skylight.wants_code = True
    stored: list[Token] = []
    token = Token(
        access_token="stored",
        refresh_token="refresh-0",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    auth = make_auth(base_url, session, token=token, stored=stored)

    assert await auth.access_token() == "stored"
    assert stored == []
    assert skylight.token_requests == []


async def test_an_expired_token_is_refreshed_and_stored(
    skylight: FakeSkylight, base_url: str, session: aiohttp.ClientSession
) -> None:
    """The rotated refresh token is handed over, so the next restart can use it."""
    skylight.wants_code = True
    stored: list[Token] = []
    token = Token(
        access_token="stored",
        refresh_token="refresh-0",
        expires_at=datetime.now(UTC) - timedelta(minutes=1),
    )
    auth = make_auth(base_url, session, token=token, stored=stored)

    assert await auth.access_token() == "access-1"
    assert [t.refresh_token for t in stored] == ["refresh-1"]
    assert skylight.emails_sent == 0

    # A 401 forces another refresh, with the rotated token.
    assert await auth.refresh() == "access-2"
    assert [t.refresh_token for t in stored] == ["refresh-1", "refresh-2"]


async def test_a_refused_refresh_token_asks_for_reauth(
    skylight: FakeSkylight, base_url: str, session: aiohttp.ClientSession
) -> None:
    """A revoked refresh token falls back to a sign-in, which needs the code."""
    skylight.wants_code = True
    token = Token(
        access_token="stored",
        refresh_token="revoked",
        expires_at=datetime.now(UTC) - timedelta(minutes=1),
    )
    auth = make_auth(base_url, session, token=token)

    with pytest.raises(VerificationRequired):
        await auth.access_token()
    assert skylight.emails_sent == 0


def test_tokens_survive_the_config_entry() -> None:
    """Stored and read back, a token is unchanged; anything malformed is no token."""
    token = Token(
        access_token="a",
        refresh_token="r",
        expires_at=datetime(2026, 12, 8, 12, tzinfo=UTC),
    )
    assert token_from_dict(token_to_dict(token)) == token
    assert token_from_dict(token_to_dict(Token(access_token="a"))) == Token(access_token="a")
    for junk in (None, {}, {"access_token": ""}, "token", ["a"]):
        assert token_from_dict(junk) is None
    assert token_from_dict({"access_token": "a", "expires_at": "soon"}) == Token(access_token="a")


async def test_a_query_on_the_success_redirect_is_fine(
    skylight: FakeSkylight, base_url: str, session: aiohttp.ClientSession
) -> None:
    """Steps are matched on the path, so a query string does not derail them."""
    skylight.wants_code = True
    skylight.success_query = "?from=mfa"
    challenge = await make_auth(base_url, session).start_login()
    assert isinstance(challenge, LoginChallenge)

    assert (await challenge.submit(CODE)).access_token == "access-1"


async def test_an_outage_is_not_reported_as_a_wrong_password(
    skylight: FakeSkylight, base_url: str, session: aiohttp.ClientSession
) -> None:
    """A 5xx on the password step is a connection problem, which the flow retries."""
    skylight.password_status = 503
    with pytest.raises(ApiError) as err:
        await make_auth(base_url, session).start_login()
    assert not isinstance(err.value, AuthenticationError)


async def test_updated_terms_are_named_not_mistaken_for_a_wrong_password(
    skylight: FakeSkylight, base_url: str, session: aiohttp.ClientSession
) -> None:
    """Skylight's terms page blocks every sign-in until accepted in a browser."""
    skylight.wants_terms = True
    for interactive in (True, False):
        auth = make_auth(base_url, session)
        with pytest.raises(TermsAcceptanceRequired):
            if interactive:
                await auth.start_login()
            else:
                await auth.access_token()
    assert skylight.emails_sent == 0
