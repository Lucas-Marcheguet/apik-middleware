import hashlib
import hmac
import logging
import secrets
import unicodedata
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import httpx
from authlib.common.security import generate_token
from authlib.integrations.base_client import OAuthError
from authlib.integrations.httpx_client import AsyncOAuth2Client
from authlib.oidc.core import CodeIDToken
from joserfc import jwt
from joserfc.errors import JoseError
from joserfc.jwk import KeySet
from joserfc.jws import JWSRegistry

from config.settings import Settings, SsoProvider
from domain.errors import SsoFailure, UserAlreadyExists
from domain.sso import SsoStateRepository, UserIdentityRepository
from domain.user import User, UserRepository

from .auth import AuthService

_logger = logging.getLogger(__name__)

STATE_TTL = timedelta(minutes=10)
# Asymmetric algorithms only: never "none", never HMAC with a public key.
_ID_TOKEN_ALGORITHMS = [
    "RS256", "RS384", "RS512", "PS256", "PS384", "PS512",
    "ES256", "ES384", "ES512", "EdDSA",
]
_USERNAME_MAX = 64
_MAX_USERNAME_ATTEMPTS = 100
# Failures of the provider or of its answer (network, bad token, bad JSON).
_PROVIDER_ERRORS = (
    httpx.HTTPError,
    OAuthError,
    JoseError,
    ValueError,
    KeyError,
    TypeError,
    AttributeError,
)
# Unauthenticated login starts: refuse beyond this many pending states.
MAX_LIVE_STATES = 1000
BINDING_COOKIE = "sso_binding"


def _normalize_issuer(value: str) -> str:
    return value.rstrip("/")


def hash_state(state: str) -> str:
    """The state (and the binding cookie) is a high-entropy random value: a plain
    SHA-256 is enough."""
    return hashlib.sha256(state.encode()).hexdigest()


class SsoService:
    def __init__(
        self,
        settings: Settings,
        auth: AuthService,
        users: UserRepository,
        identities: UserIdentityRepository,
        states: SsoStateRepository,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.settings = settings
        self.auth = auth
        self.users = users
        self.identities = identities
        self.states = states
        self.transport = transport

    # --- public API -------------------------------------------------------------

    def get_provider(self, provider_id: str) -> SsoProvider | None:
        return next((p for p in self.settings.sso_providers if p.id == provider_id), None)

    def error_url(self, code: str) -> str:
        return f"{self.settings.public_url}/login?{urlencode({'sso_error': code})}"

    def success_url(self, token: str, expires_at: datetime) -> str:
        fragment = urlencode(
            {
                "token": token,
                "expires_at": expires_at.astimezone(self.settings.tzinfo).isoformat(),
            }
        )
        return f"{self.settings.public_url}/login/sso#{fragment}"

    def callback_url(self, provider: SsoProvider) -> str:
        s = self.settings
        return f"{s.public_url}{s.api_prefix}/auth/sso/{provider.id}/callback"

    async def start_login(self, provider: SsoProvider) -> tuple[str, str]:
        """Create a one-time state; return (authorization URL, binding cookie value).

        The cookie value binds the state to this browser (login CSRF): only its
        hash is stored. Raises SsoFailure (never a provider message) on failure."""
        try:
            await self.states.purge_expired()
            if await self.states.count_live() >= MAX_LIVE_STATES:
                raise SsoFailure("provider_error")
            async with self._client(provider) as client:
                metadata = await self._discover(client, provider)
                state = secrets.token_urlsafe(32)
                nonce = secrets.token_urlsafe(32)
                verifier = generate_token(64)
                binding = secrets.token_urlsafe(32)
                await self.states.create(
                    state_hash=hash_state(state),
                    provider_id=provider.id,
                    nonce=nonce,
                    code_verifier=verifier,
                    binding_hash=hash_state(binding),
                    expires_at=datetime.now(timezone.utc) + STATE_TTL,
                )
                url, _ = client.create_authorization_url(
                    metadata["authorization_endpoint"],
                    state=state,
                    code_verifier=verifier,
                    nonce=nonce,
                )
                return url, binding
        except SsoFailure:
            raise
        except Exception as exc:
            raise self._failure(provider, exc) from None

    async def finish_login(
        self,
        provider: SsoProvider,
        state: str | None,
        code: str | None,
        provider_error: str | None,
        binding: str | None,
    ) -> tuple[str, datetime]:
        """Handle the callback; return (session token, expiry) or raise SsoFailure."""
        try:
            if not state:
                raise SsoFailure("invalid_state")
            stored = await self.states.consume(hash_state(state), provider.id)
            if stored is None:
                raise SsoFailure("invalid_state")
            # Before anything else: a callback not started by this browser is refused.
            if not binding or not hmac.compare_digest(
                hash_state(binding), stored.binding_hash
            ):
                raise SsoFailure("invalid_state")
            if provider_error or not code:
                raise SsoFailure("provider_error")
            claims = await self._exchange_code(provider, code, stored.nonce, stored.code_verifier)
            user = await self._resolve_user(provider, claims)
            token, session = await self.auth.create_session(user.id)
            return token, session.expires_at
        except SsoFailure as exc:
            _logger.warning("SSO login refused: provider=%s code=%s", provider.id, exc.code)
            raise
        except Exception as exc:
            raise self._failure(provider, exc) from None

    # --- internals --------------------------------------------------------------

    @staticmethod
    def _failure(provider: SsoProvider, exc: Exception) -> SsoFailure:
        # Only the class name: messages and URLs may carry codes or secrets.
        _logger.warning(
            "SSO login failed: provider=%s error=%s", provider.id, type(exc).__name__
        )
        return SsoFailure("provider_error" if isinstance(exc, _PROVIDER_ERRORS) else "unknown")

    def _client(self, provider: SsoProvider, **kwargs) -> AsyncOAuth2Client:
        return AsyncOAuth2Client(
            client_id=provider.client_id,
            client_secret=provider.client_secret.get_secret_value(),
            scope=provider.scopes,
            redirect_uri=self.callback_url(provider),
            code_challenge_method="S256",
            transport=self.transport,
            timeout=self.settings.odoo_timeout_seconds,
            follow_redirects=False,
            trust_env=False,
            **kwargs,
        )

    @staticmethod
    async def _get_json(client: AsyncOAuth2Client, url: str) -> dict:
        response = await client.request("GET", url, withhold_token=True)
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict):
            raise ValueError("unexpected JSON document")
        return data

    async def _discover(self, client: AsyncOAuth2Client, provider: SsoProvider) -> dict:
        metadata = await self._get_json(
            client, f"{provider.issuer}/.well-known/openid-configuration"
        )
        for name in ("issuer", "authorization_endpoint", "token_endpoint", "jwks_uri"):
            if not isinstance(metadata.get(name), str) or not metadata[name]:
                raise ValueError(f"invalid {name} in discovery document")
        if _normalize_issuer(metadata["issuer"]) != _normalize_issuer(provider.issuer):
            raise ValueError("issuer mismatch in discovery document")
        return metadata

    async def _exchange_code(
        self, provider: SsoProvider, code: str, nonce: str, verifier: str
    ) -> dict:
        async with self._client(provider) as client:
            metadata = await self._discover(client, provider)
            methods = metadata.get("token_endpoint_auth_methods_supported")
            if methods and "client_secret_basic" not in methods and "client_secret_post" in methods:
                client.token_endpoint_auth_method = "client_secret_post"
            token = await client.fetch_token(
                metadata["token_endpoint"],
                grant_type="authorization_code",
                code=code,
                code_verifier=verifier,
            )
            id_token = token.get("id_token")
            if not id_token:
                raise ValueError("no id_token in the token response")
            key_set = KeySet.import_key_set(await self._get_json(client, metadata["jwks_uri"]))
            decoded = jwt.decode(
                id_token,
                key_set,
                registry=JWSRegistry(algorithms=_ID_TOKEN_ALGORITHMS),
            )
            claims = CodeIDToken(
                decoded.claims,
                decoded.header,
                {
                    "aud": {"essential": True, "value": provider.client_id},
                },
                {
                    "nonce": nonce,
                    "client_id": provider.client_id,
                    "access_token": token.get("access_token"),
                },
            )
            claims.validate()
            iss = claims.get("iss")
            if not isinstance(iss, str) or _normalize_issuer(iss) != _normalize_issuer(
                provider.issuer
            ):
                raise ValueError("unexpected issuer")
            subject = claims.get("sub")
            if not isinstance(subject, str) or not subject:
                raise ValueError("missing subject")
            return dict(claims)

    async def _resolve_user(self, provider: SsoProvider, claims: dict) -> User:
        subject = claims["sub"]
        user_id = await self.identities.get_user_id(provider.id, subject)
        if user_id is not None:
            user = await self.users.get_by_id(user_id)
            if user is None:
                raise SsoFailure("unknown")
            return user

        email = claims.get("email")
        verified = claims.get("email_verified")
        verified = verified is True or verified == "true"
        if not isinstance(email, str) or not email.strip() or not verified:
            raise SsoFailure("email_unverified")
        email = email.strip()

        user = await self.users.find_by_email_insensitive(email)
        if user is None:
            user = await self._create_user(claims.get("preferred_username"), email)
        else:
            _logger.info(
                "SSO identity linked to existing user: provider=%s user_id=%s",
                provider.id,
                user.id,
            )
        await self.identities.create(user.id, provider.id, subject)
        return user

    @staticmethod
    def _clean(value: object) -> str:
        """Printable text only: control and format characters are dropped."""
        if not isinstance(value, str):
            return ""
        return "".join(
            c for c in value if unicodedata.category(c)[0] != "C"
        ).strip()

    async def _create_user(self, preferred: object, email: str) -> User:
        base = self._clean(preferred) or self._clean(email.split("@")[0]) or "user"
        for attempt in range(1, _MAX_USERNAME_ATTEMPTS + 1):
            suffix = "" if attempt == 1 else str(attempt)
            username = base[: _USERNAME_MAX - len(suffix)] + suffix
            try:
                return await self.users.create(username, email, None)
            except UserAlreadyExists as exc:
                if exc.field != "username":
                    raise
        raise SsoFailure("unknown")
