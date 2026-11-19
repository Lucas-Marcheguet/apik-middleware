"""OIDC single sign-on: a fake provider (test-generated RSA key) served through an
httpx.MockTransport injected as the SSO transport, so no test touches the network."""

import base64
import hashlib
import json
import logging
import time
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from joserfc import jwt
from joserfc.jwk import OctKey, RSAKey
from pydantic import ValidationError
from sqlalchemy import text

from config.settings import Settings, SsoProvider
from main import app
from services import get_sso_transport

ISSUER = "http://localhost:9911/realms/test"
CLIENT_ID = "client-1"
CLIENT_SECRET = "s3cr3t-client-secret-value"
PUBLIC_URL = "http://ui.test"
DISABLED = {"detail": "Password sign-in is disabled; use single sign-on"}


class FakeProvider:
    def __init__(self) -> None:
        self.key = RSAKey.generate_key(2048, parameters={"kid": "k1"})
        self.other_key = RSAKey.generate_key(2048, parameters={"kid": "k1"})
        self.sign_key = self.key
        self.nonce: str | None = None
        self.overrides: dict = {}
        self.drop: set[str] = set()
        self.token_requests: list[httpx.Request] = []
        self.requested_urls: list[str] = []
        self.token_status = 200
        self.id_token_value: str | None = None
        self.access_token = "access-token-value-xyz"
        self.raw_id_token = ""
        self.trailing_slash = False
        self.metadata_issuer = None

    def claims(self) -> dict:
        now = int(time.time())
        base = {
            "iss": ISSUER + ("/" if self.trailing_slash else ""),
            "aud": CLIENT_ID,
            "sub": "subject-1",
            "iat": now,
            "exp": now + 300,
            "nonce": self.nonce,
            "email": "jane@example.com",
            "email_verified": True,
            "preferred_username": "jane",
        }
        base.update(self.overrides)
        for name in self.drop:
            base.pop(name, None)
        return base

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requested_urls.append(str(request.url))
        path = request.url.path
        if path.endswith("/.well-known/openid-configuration"):
            return httpx.Response(
                200,
                json={
                    "issuer": self.metadata_issuer
                    if self.metadata_issuer is not None
                    else ISSUER + ("/" if self.trailing_slash else ""),
                    "authorization_endpoint": f"{ISSUER}/authorize",
                    "token_endpoint": f"{ISSUER}/token",
                    "jwks_uri": f"{ISSUER}/jwks",
                },
            )
        if path.endswith("/jwks"):
            return httpx.Response(200, json={"keys": [self.key.as_dict(private=False)]})
        if path.endswith("/token"):
            self.token_requests.append(request)
            if self.token_status != 200:
                return httpx.Response(self.token_status, json={"error": "invalid_grant"})
            self.raw_id_token = self.id_token_value or jwt.encode(
                {"alg": "RS256", "kid": "k1"}, self.claims(), self.sign_key
            )
            return httpx.Response(
                200,
                json={
                    "access_token": self.access_token,
                    "token_type": "Bearer",
                    "expires_in": 300,
                    "id_token": self.raw_id_token,
                },
            )
        return httpx.Response(404)


@pytest.fixture
def provider() -> FakeProvider:
    return FakeProvider()


def _install(provider: FakeProvider, fallback: bool):
    previous = app.state.settings
    app.state.settings = previous.model_copy(
        update={
            "public_url": PUBLIC_URL,
            "sso_providers": [
                SsoProvider(
                    id="fake",
                    name="Fake IdP",
                    issuer=ISSUER,
                    client_id=CLIENT_ID,
                    client_secret=CLIENT_SECRET,
                )
            ],
            "local_login_fallback": fallback,
        }
    )
    app.dependency_overrides[get_sso_transport] = lambda: httpx.MockTransport(
        provider.handler
    )
    return previous


@pytest.fixture
def sso(provider):
    previous = _install(provider, fallback=False)
    yield provider
    app.state.settings = previous
    app.dependency_overrides.pop(get_sso_transport, None)


@pytest.fixture
def fallback_on(sso):
    app.state.settings = app.state.settings.model_copy(
        update={"local_login_fallback": True}
    )


BINDINGS: dict[str, str] = {}


async def start(client, provider: FakeProvider, pid: str = "fake") -> dict:
    r = await client.get(f"/auth/sso/{pid}/login")
    assert r.status_code == 302, r.text
    query = {k: v[0] for k, v in parse_qs(urlsplit(r.headers["location"]).query).items()}
    provider.nonce = query["nonce"]
    cookie = r.cookies.get("sso_binding")
    # The cookie path is the /api-prefixed callback, which the test client (no
    # proxy) does not hit: the tests send the cookie by hand.
    cookie = cookie or _cookie_value(r.headers["set-cookie"])
    BINDINGS[query["state"]] = cookie
    return query


def _cookie_value(set_cookie: str) -> str:
    return set_cookie.split(";")[0].split("=", 1)[1]


_UNSET = object()


async def callback(
    client, state: str | None, code: str | None = "the-code", pid: str = "fake",
    binding=_UNSET, **extra
):
    params = {k: v for k, v in {"code": code, "state": state, **extra}.items() if v}
    if binding is _UNSET:
        binding = BINDINGS.get(state)
    headers = {"Cookie": f"sso_binding={binding}"} if binding else {}
    return await client.get(f"/auth/sso/{pid}/callback", params=params, headers=headers)


def error_of(response) -> str:
    assert response.status_code == 302, response.text
    location = response.headers["location"]
    assert location.startswith(f"{PUBLIC_URL}/login?sso_error="), location
    return parse_qs(urlsplit(location).query)["sso_error"][0]


def fragment_of(response) -> dict:
    assert response.status_code == 302, response.text
    location = response.headers["location"]
    assert location.startswith(f"{PUBLIC_URL}/login/sso#"), location
    return {k: v[0] for k, v in parse_qs(urlsplit(location).fragment).items()}


async def login_ok(client, provider) -> dict:
    query = await start(client, provider)
    r = await callback(client, query["state"])
    return fragment_of(r)


# --- providers and login start -------------------------------------------------


async def test_providers_route_lists_providers_and_flags(client, sso):
    r = await client.get("/auth/providers")
    assert r.status_code == 200
    body = r.json()
    assert body == {
        "providers": [{"id": "fake", "name": "Fake IdP"}],
        "password_login": False,
        "signup": False,
    }
    assert CLIENT_SECRET not in r.text and ISSUER not in r.text


async def test_providers_route_without_providers(client):
    r = await client.get("/auth/providers")
    assert r.json() == {"providers": [], "password_login": True, "signup": True}


async def test_providers_route_with_fallback(client, fallback_on):
    body = (await client.get("/auth/providers")).json()
    assert body["password_login"] is True and body["signup"] is True
    assert [p["id"] for p in body["providers"]] == ["fake"]


async def test_login_redirects_to_provider_with_pkce(client, sso):
    r = await client.get("/auth/sso/fake/login")
    assert r.status_code == 302
    location = r.headers["location"]
    assert location.startswith(f"{ISSUER}/authorize?")
    q = {k: v[0] for k, v in parse_qs(urlsplit(location).query).items()}
    assert q["response_type"] == "code"
    assert q["client_id"] == CLIENT_ID
    assert q["redirect_uri"] == f"{PUBLIC_URL}/api/auth/sso/fake/callback"
    assert q["code_challenge_method"] == "S256"
    assert q["state"] and q["nonce"] and q["code_challenge"]
    assert "openid" in q["scope"]
    assert CLIENT_SECRET not in location


async def test_login_unknown_provider_is_404(client, sso):
    r = await client.get("/auth/sso/nope/login")
    assert r.status_code == 404
    r = await client.get("/auth/sso/nope/callback", params={"code": "c", "state": "s"})
    assert r.status_code == 404


async def test_state_is_stored_hashed_with_encrypted_verifier(client, sso):
    q = await start(client, sso)
    async with app.state.session_factory() as session:
        rows = (
            await session.execute(
                text("SELECT state_hash, nonce, code_verifier, expires_at FROM sso_states")
            )
        ).all()
    assert len(rows) == 1
    state_hash, nonce, verifier, _ = rows[0]
    assert state_hash == hashlib.sha256(q["state"].encode()).hexdigest()
    assert q["state"] not in (state_hash, nonce, verifier)
    assert nonce == q["nonce"]
    # Encrypted at rest: a Fernet token, not a raw PKCE verifier.
    assert verifier.startswith("gAAAA")


async def test_login_start_purges_expired_states(client, sso):
    await start(client, sso)
    async with app.state.session_factory() as session:
        await session.execute(text("UPDATE sso_states SET expires_at = now() - interval '1 minute'"))
        await session.commit()
    await start(client, sso)
    async with app.state.session_factory() as session:
        count = (await session.execute(text("SELECT count(*) FROM sso_states"))).scalar()
    assert count == 1


# --- full flow -----------------------------------------------------------------


async def test_full_flow_creates_user_and_session(client, sso):
    q = await start(client, sso)
    r = await callback(client, q["state"])
    fragment = fragment_of(r)
    assert fragment["token"] and fragment["expires_at"]
    assert "token" not in urlsplit(r.headers["location"]).query

    me = await client.get(
        "/auth/me", headers={"Authorization": f"Bearer {fragment['token']}"}
    )
    assert me.status_code == 200
    assert me.json()["username"] == "jane"
    assert me.json()["email"] == "jane@example.com"

    # The token request carried the client secret and the PKCE verifier.
    token_request = sso.token_requests[0]
    body = parse_qs(token_request.content.decode())
    assert body["code"] == ["the-code"]
    verifier = body["code_verifier"][0]
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        .rstrip(b"=")
        .decode()
    )
    assert challenge == q["code_challenge"]
    sent = token_request.headers.get("authorization", "") + token_request.content.decode()
    assert CLIENT_SECRET in sent or base64.b64encode(
        f"{CLIENT_ID}:{CLIENT_SECRET}".encode()
    ).decode() in sent


async def test_second_login_reuses_identity(client, sso):
    first = await login_ok(client, sso)
    # The provider now reports a different email: the identity still wins.
    sso.overrides = {"email": "other@example.com", "email_verified": False}
    second = await login_ok(client, sso)
    assert first["token"] != second["token"]
    async with app.state.session_factory() as session:
        users = (await session.execute(text("SELECT count(*) FROM users"))).scalar()
        idents = (await session.execute(text("SELECT count(*) FROM user_identities"))).scalar()
    assert users == 1 and idents == 1


async def test_links_existing_user_by_verified_email_case_insensitive(client, sso, fallback_on, make_user):
    existing = await make_user("jane-local", "Jane@Example.com")
    fragment = await login_ok(client, sso)
    me = await client.get("/auth/me", headers={"Authorization": f"Bearer {fragment['token']}"})
    assert me.json()["id"] == existing.id
    async with app.state.session_factory() as session:
        users = (await session.execute(text("SELECT count(*) FROM users"))).scalar()
        idents = (await session.execute(text("SELECT user_id FROM user_identities"))).all()
    assert users == 1 and idents == [(existing.id,)]


async def test_unverified_email_never_links(client, sso, fallback_on, make_user):
    await make_user("jane-local", "jane@example.com")
    sso.overrides = {"email_verified": False}
    q = await start(client, sso)
    assert error_of(await callback(client, q["state"])) == "email_unverified"
    async with app.state.session_factory() as session:
        idents = (await session.execute(text("SELECT count(*) FROM user_identities"))).scalar()
        users = (await session.execute(text("SELECT count(*) FROM users"))).scalar()
    assert idents == 0 and users == 1


async def test_missing_email_creates_no_user(client, sso):
    sso.drop = {"email", "email_verified"}
    q = await start(client, sso)
    assert error_of(await callback(client, q["state"])) == "email_unverified"
    async with app.state.session_factory() as session:
        assert (await session.execute(text("SELECT count(*) FROM users"))).scalar() == 0


async def test_username_collision_gets_numeric_suffix(client, sso, fallback_on, make_user):
    await make_user("jane", "someone-else@example.com")
    fragment = await login_ok(client, sso)
    me = await client.get("/auth/me", headers={"Authorization": f"Bearer {fragment['token']}"})
    assert me.json()["username"] == "jane2"


async def test_username_falls_back_to_email_local_part(client, sso):
    sso.drop = {"preferred_username"}
    fragment = await login_ok(client, sso)
    me = await client.get("/auth/me", headers={"Authorization": f"Bearer {fragment['token']}"})
    assert me.json()["username"] == "jane"


# --- state ----------------------------------------------------------------------


async def test_bad_state_is_refused(client, sso):
    await start(client, sso)
    assert error_of(await callback(client, "not-a-real-state")) == "invalid_state"
    assert error_of(await callback(client, None)) == "invalid_state"
    assert sso.token_requests == []


async def test_reused_state_is_refused(client, sso):
    q = await start(client, sso)
    fragment_of(await callback(client, q["state"]))
    assert error_of(await callback(client, q["state"])) == "invalid_state"


async def test_expired_state_is_refused(client, sso):
    q = await start(client, sso)
    async with app.state.session_factory() as session:
        await session.execute(text("UPDATE sso_states SET expires_at = now() - interval '1 second'"))
        await session.commit()
    assert error_of(await callback(client, q["state"])) == "invalid_state"
    assert sso.token_requests == []


async def test_state_expiry_is_ten_minutes(client, sso):
    await start(client, sso)
    async with app.state.session_factory() as session:
        seconds = (
            await session.execute(
                text("SELECT extract(epoch FROM expires_at - now()) FROM sso_states")
            )
        ).scalar()
    assert 540 < seconds <= 600


async def test_provider_error_param_is_provider_error(client, sso):
    q = await start(client, sso)
    r = await callback(client, q["state"], code=None, error="access_denied")
    assert error_of(r) == "provider_error"
    assert "access_denied" not in r.headers["location"]


# --- ID token validation --------------------------------------------------------


@pytest.mark.parametrize(
    "overrides",
    [
        {"iss": "http://localhost:9911/realms/evil"},
        {"aud": "another-client"},
        {"nonce": "wrong-nonce"},
        {"exp": int(time.time()) - 3600},
    ],
    ids=["iss", "aud", "nonce", "expired"],
)
async def test_invalid_claims_are_refused(client, sso, overrides):
    sso.overrides = overrides
    q = await start(client, sso)
    # `start` sets provider.nonce; an explicit nonce override must win.
    assert error_of(await callback(client, q["state"])) == "provider_error"
    async with app.state.session_factory() as session:
        assert (await session.execute(text("SELECT count(*) FROM users"))).scalar() == 0


async def test_missing_nonce_is_refused(client, sso):
    sso.drop = {"nonce"}
    q = await start(client, sso)
    assert error_of(await callback(client, q["state"])) == "provider_error"


async def test_bad_signature_is_refused(client, sso):
    sso.sign_key = sso.other_key
    q = await start(client, sso)
    assert error_of(await callback(client, q["state"])) == "provider_error"


async def test_unsigned_token_is_refused(client, sso):
    q = await start(client, sso)
    header = base64.urlsafe_b64encode(b'{"alg":"none"}').rstrip(b"=").decode()
    payload = base64.urlsafe_b64encode(json.dumps(sso.claims()).encode()).rstrip(b"=").decode()
    sso.id_token_value = f"{header}.{payload}."
    assert error_of(await callback(client, q["state"])) == "provider_error"


async def test_token_endpoint_failure_is_provider_error(client, sso):
    sso.token_status = 400
    q = await start(client, sso)
    assert error_of(await callback(client, q["state"])) == "provider_error"


# --- browser binding (login CSRF) -----------------------------------------------


async def test_callback_without_binding_cookie_is_refused(client, sso):
    q = await start(client, sso)
    r = await callback(client, q["state"], binding=None)
    assert error_of(r) == "invalid_state"
    assert sso.token_requests == []


async def test_callback_with_wrong_binding_cookie_is_refused(client, sso):
    q = await start(client, sso)
    assert error_of(await callback(client, q["state"], binding="forged")) == "invalid_state"
    assert sso.token_requests == []


async def test_binding_cookie_of_another_state_is_refused(client, sso):
    victim = await start(client, sso)
    attacker = await start(client, sso)
    # The attacker's state fed to the victim's browser (which holds its own cookie).
    r = await callback(client, attacker["state"], binding=BINDINGS[victim["state"]])
    assert error_of(r) == "invalid_state"
    assert sso.token_requests == []


async def test_right_binding_cookie_succeeds_and_is_cleared(client, sso):
    q = await start(client, sso)
    r = await callback(client, q["state"])
    fragment_of(r)
    cleared = r.headers["set-cookie"]
    assert cleared.startswith("sso_binding=")
    assert "Max-Age=0" in cleared or "expires=" in cleared.lower()


async def test_binding_cookie_is_cleared_on_failure(client, sso):
    q = await start(client, sso)
    r = await callback(client, q["state"], binding="forged")
    assert r.headers["set-cookie"].startswith("sso_binding=")


async def test_binding_cookie_attributes(client, sso):
    r = await client.get("/auth/sso/fake/login")
    cookie = r.headers["set-cookie"]
    value = _cookie_value(cookie)
    assert len(value) >= 40
    assert "HttpOnly" in cookie
    assert "SameSite=lax" in cookie or "SameSite=Lax" in cookie
    assert "Path=/api/auth/sso/fake/callback" in cookie
    assert "Max-Age=600" in cookie
    assert "Secure" not in cookie  # http public URL


async def test_binding_cookie_is_secure_with_https_public_url(client, sso):
    app.state.settings = app.state.settings.model_copy(
        update={"public_url": "https://ui.test"}
    )
    r = await client.get("/auth/sso/fake/login")
    assert "Secure" in r.headers["set-cookie"]


async def test_binding_hash_is_stored_not_the_cookie(client, sso):
    q = await start(client, sso)
    async with app.state.session_factory() as session:
        stored = (await session.execute(text("SELECT binding_hash FROM sso_states"))).scalar()
    assert stored == hashlib.sha256(BINDINGS[q["state"]].encode()).hexdigest()


async def test_login_start_refused_when_too_many_pending_states(client, sso):
    async with app.state.session_factory() as session:
        await session.execute(
            text(
                "INSERT INTO sso_states (state_hash, provider_id, nonce, code_verifier, "
                "binding_hash, expires_at) SELECT 'h' || g, 'fake', 'n', 'v', 'b', "
                "now() + interval '5 minutes' FROM generate_series(1, 1000) g"
            )
        )
        await session.commit()
    r = await client.get("/auth/sso/fake/login")
    assert error_of(r) == "provider_error"
    assert "set-cookie" not in r.headers


async def test_state_of_provider_a_is_refused_at_provider_b(client, sso):
    app.state.settings = app.state.settings.model_copy(
        update={
            "sso_providers": [
                *app.state.settings.sso_providers,
                SsoProvider(
                    id="fake2", name="Second", issuer=ISSUER,
                    client_id=CLIENT_ID, client_secret=CLIENT_SECRET,
                ),
            ]
        }
    )
    q = await start(client, sso)
    assert error_of(await callback(client, q["state"], pid="fake2")) == "invalid_state"
    assert sso.token_requests == []


async def test_unexpected_exception_maps_to_unknown(client, sso, monkeypatch):
    import services.sso as sso_module

    async def boom(*args, **kwargs):
        raise RuntimeError("kaboom with a secret detail")

    q = await start(client, sso)
    monkeypatch.setattr(sso_module.SsoService, "_resolve_user", boom)
    r = await callback(client, q["state"])
    assert error_of(r) == "unknown"
    assert "kaboom" not in r.headers["location"]


async def test_hs256_alg_confusion_token_is_refused(client, sso):
    q = await start(client, sso)
    # Signed with the provider's PUBLIC key material as an HMAC secret.
    secret = OctKey.import_key(json.dumps(sso.key.as_dict(private=False)).encode())
    sso.id_token_value = jwt.encode({"alg": "HS256", "kid": "k1"}, sso.claims(), secret)
    assert error_of(await callback(client, q["state"])) == "provider_error"
    async with app.state.session_factory() as session:
        assert (await session.execute(text("SELECT count(*) FROM users"))).scalar() == 0


async def test_multiple_audiences_with_azp_are_accepted(client, sso):
    sso.overrides = {"aud": [CLIENT_ID, "other"], "azp": CLIENT_ID}
    await login_ok(client, sso)


async def test_multiple_audiences_without_azp_are_refused(client, sso):
    sso.overrides = {"aud": [CLIENT_ID, "other"]}
    q = await start(client, sso)
    assert error_of(await callback(client, q["state"])) == "provider_error"


async def test_foreign_azp_is_refused(client, sso):
    sso.overrides = {"aud": [CLIENT_ID, "other"], "azp": "other"}
    q = await start(client, sso)
    assert error_of(await callback(client, q["state"])) == "provider_error"


@pytest.mark.parametrize("value", ["false", "true ", 1, "1", None], ids=["false", "true-space", "int1", "str1", "null"])
async def test_email_verified_must_be_true_or_true_string(client, sso, value):
    sso.overrides = {"email_verified": value}
    q = await start(client, sso)
    assert error_of(await callback(client, q["state"])) == "email_unverified"


async def test_email_verified_as_string_true_is_accepted(client, sso):
    sso.overrides = {"email_verified": "true"}
    await login_ok(client, sso)


async def test_discovery_issuer_mismatch_is_refused(client, sso):
    sso.metadata_issuer = "http://localhost:9911/realms/other"
    r = await client.get("/auth/sso/fake/login")
    assert error_of(r) == "provider_error"


async def test_trailing_slash_issuer_works(client, sso):
    # Auth0-style: the discovery document and the token use a trailing slash.
    sso.trailing_slash = True
    await login_ok(client, sso)


async def test_discovery_with_non_string_endpoint_is_refused(client, sso, monkeypatch):
    original = sso.handler

    def handler(request):
        if request.url.path.endswith("/.well-known/openid-configuration"):
            return httpx.Response(200, json={"issuer": ISSUER, "authorization_endpoint": 5,
                                             "token_endpoint": "x", "jwks_uri": "y"})
        return original(request)

    sso.handler = handler
    assert error_of(await client.get("/auth/sso/fake/login")) == "provider_error"


async def test_second_provider_with_same_verified_email_links_same_user(client, sso):
    app.state.settings = app.state.settings.model_copy(
        update={
            "sso_providers": [
                *app.state.settings.sso_providers,
                SsoProvider(
                    id="fake2", name="Second", issuer=ISSUER,
                    client_id=CLIENT_ID, client_secret=CLIENT_SECRET,
                ),
            ]
        }
    )
    await login_ok(client, sso)
    q = await start(client, sso, "fake2")
    sso.overrides = {"sub": "other-subject"}
    fragment_of(await callback(client, q["state"], pid="fake2"))
    async with app.state.session_factory() as session:
        users = (await session.execute(text("SELECT count(*) FROM users"))).scalar()
        idents = (await session.execute(text("SELECT provider_id FROM user_identities ORDER BY id"))).all()
    assert users == 1 and idents == [("fake",), ("fake2",)]


async def test_linking_logs_provider_and_user_id_only(client, sso, fallback_on, make_user, caplog):
    caplog.set_level(logging.INFO)
    existing = await make_user("jane-local", "jane@example.com")
    await login_ok(client, sso)
    lines = [r.getMessage() for r in caplog.records if "linked" in r.getMessage()]
    assert lines == [f"SSO identity linked to existing user: provider=fake user_id={existing.id}"]
    assert "example.com" not in caplog.text


async def test_derived_username_strips_control_chars_and_caps_length(client, sso, fallback_on, make_user):
    sso.overrides = {"preferred_username": "ja\x00ne\n" + "x" * 100}
    fragment = await login_ok(client, sso)
    me = await client.get("/auth/me", headers={"Authorization": f"Bearer {fragment['token']}"})
    assert me.json()["username"] == ("jane" + "x" * 100)[:64]


async def test_suffixed_username_stays_within_64_chars(client, sso, fallback_on, make_user):
    long = "u" * 64
    await make_user(long, "other@example.com")
    sso.overrides = {"preferred_username": long}
    fragment = await login_ok(client, sso)
    me = await client.get("/auth/me", headers={"Authorization": f"Bearer {fragment['token']}"})
    assert me.json()["username"] == "u" * 63 + "2"


# --- password login policy ------------------------------------------------------


async def test_sso_user_cannot_password_login(client, sso, fallback_on):
    await login_ok(client, sso)
    r = await client.post("/auth/login", json={"username": "jane", "password": "anything"})
    assert r.status_code == 401
    assert r.json() == {"detail": "Invalid credentials provided"}
    unknown = await client.post("/auth/login", json={"username": "ghost", "password": "anything"})
    assert unknown.status_code == r.status_code and unknown.json() == r.json()


async def test_password_login_and_signup_disabled_with_provider(client, sso):
    r = await client.post("/auth/login", json={"username": "u", "password": "p"})
    assert r.status_code == 403 and r.json() == DISABLED
    r = await client.post(
        "/auth/signup", json={"username": "u", "password": "p", "email": "u@x.io"}
    )
    assert r.status_code == 403 and r.json() == DISABLED


async def test_disabled_login_refuses_before_credential_work(client, sso, monkeypatch):
    import services.auth as auth_module

    calls = []
    monkeypatch.setattr(
        auth_module.AuthService, "_check_credentials_and_open_session",
        lambda *a, **k: calls.append(1),
    )
    r = await client.post("/auth/login", json={"username": "u", "password": "p"})
    assert r.status_code == 403 and calls == []


async def test_password_login_works_with_fallback(client, fallback_on):
    r = await client.post(
        "/auth/signup", json={"username": "bob", "password": "pw", "email": "bob@x.io"}
    )
    assert r.status_code == 201
    r = await client.post("/auth/login", json={"username": "bob", "password": "pw"})
    assert r.status_code == 200


# --- secrets and logs ----------------------------------------------------------


async def test_no_secret_in_responses_or_logs(client, sso, caplog):
    caplog.set_level(logging.DEBUG)
    responses = []
    q = await start(client, sso)
    responses.append(await callback(client, q["state"]))
    q = await start(client, sso)
    responses.append(await callback(client, q["state"]))  # id token for same user
    sso.overrides = {"aud": "other"}
    q = await start(client, sso)
    responses.append(await callback(client, q["state"]))
    responses.append(await client.get("/auth/providers"))
    sso.token_status = 400
    q = await start(client, sso)
    responses.append(await callback(client, q["state"], code="code-must-not-leak"))

    # The test client's own request lines (http://test/...) echo what the test
    # sent itself; everything the application logged is checked.
    app_log = "\n".join(
        r.getMessage() for r in caplog.records if "http://test/" not in r.getMessage()
    )
    haystack = app_log
    for r in responses:
        haystack += r.text + json.dumps(dict(r.headers)).replace(r.headers.get("location", "#"), "")
    for secret in (CLIENT_SECRET, "code-must-not-leak", sso.access_token, sso.raw_id_token):
        assert secret and secret not in app_log
    assert CLIENT_SECRET not in haystack
    assert "code-must-not-leak" not in haystack


# --- settings validation --------------------------------------------------------


def _provider(**over) -> dict:
    return {
        "id": "g",
        "name": "G",
        "issuer": "https://accounts.example.com",
        "client_id": "c",
        "client_secret": "s",
        **over,
    }


def test_settings_accept_valid_provider():
    s = Settings(public_url="https://app.example.com", sso_providers=[_provider()])
    assert s.sso_providers[0].scopes == "openid email profile"
    assert "s" not in repr(s.sso_providers[0].client_secret)
    assert s.api_prefix == "/api" and s.local_login_fallback is False


def test_settings_providers_from_environment(monkeypatch):
    monkeypatch.setenv("APP_PUBLIC_URL", "https://app.example.com")
    monkeypatch.setenv("APP_SSO_PROVIDERS", json.dumps([_provider(id="google")]))
    s = Settings()
    assert s.sso_providers[0].id == "google"
    assert s.sso_providers[0].client_secret.get_secret_value() == "s"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"public_url": None, "sso_providers": [_provider()]},
        {"public_url": "https://a.io", "sso_providers": [_provider(), _provider()]},
        {"public_url": "https://a.io", "sso_providers": [_provider(id="Bad_Id")]},
        {"public_url": "https://a.io", "sso_providers": [_provider(id="")]},
        {"public_url": "https://a.io", "sso_providers": [_provider(id="x" * 33)]},
        {"public_url": "https://a.io", "sso_providers": [_provider(issuer="http://idp.example.com")]},
        {"public_url": "https://a.io", "sso_providers": [_provider(issuer="ftp://idp")]},
        {"public_url": "https://a.io/", "sso_providers": [_provider()]},
    ],
    ids=["no-public-url", "duplicate-id", "bad-id", "empty-id", "long-id", "http-issuer", "ftp-issuer", "trailing-slash"],
)
def test_settings_reject_invalid_provider_config(kwargs):
    with pytest.raises(ValidationError) as exc:
        Settings(**kwargs)
    assert "client_secret" not in str(exc.value) or "'s'" not in str(exc.value)


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "[::1]"])
def test_settings_allow_http_issuer_on_loopback(host):
    Settings(
        public_url="https://a.io",
        sso_providers=[_provider(issuer=f"http://{host}:9000/realm")],
    )
