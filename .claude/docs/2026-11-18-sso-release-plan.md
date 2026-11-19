# OIDC single sign-on and release preparation — design and plan

Date: 2026-11-18. Approved by the owner in conversation. Compact on purpose: one document for the design and the plan.

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development. Owner's instruction: keep token use low, and do **one** independent review per task (no re-review when the first review is clean).

## Owner's decisions

1. **OpenID Connect only.** Any provider is configured through settings and environment variables, with no code change. SAML is out of scope.
2. **Accounts.** The first SSO login creates an account. If the provider reports a **verified** email equal to an existing account's email, the SSO identity is linked to that account. An unverified email never links.
3. **Local login.** As soon as at least one provider is configured, password login and signup are off. Escape hatch (**author's call**): `APP_LOCAL_LOGIN_FALLBACK=true` keeps them on. It is off by default, so the owner's choice applies unless it is set.
4. **Release** means: version, changelog and tag (no push); deployment documentation; production checks (refuse unsafe settings at start, health endpoints). **No Docker images** and no Dockerfile or production compose file.

## Design

**Flow** (authorization code with PKCE, driven by the backend):
1. `GET /auth/providers` (public) returns `{providers: [{id, name}], password_login: bool, signup: bool}`.
2. `GET /auth/sso/{provider_id}/login` creates a one-time state (random state, nonce and PKCE verifier, stored with a 10-minute expiry) and redirects (302) to the provider's authorization endpoint. An unknown provider gives 404.
3. `GET /auth/sso/{provider_id}/callback?code&state` checks and consumes the state, exchanges the code at the token endpoint (client secret and PKCE verifier), and validates the ID token: signature through the provider's JWKS, `iss`, `aud`, `exp`, and `nonce`. It then resolves the user (decision 2) and opens a normal session.
4. The backend redirects the browser to the UI at `{APP_PUBLIC_URL}/login/sso#token=<token>&expires_at=<iso>` (a fragment, so the token never reaches server logs). Any failure redirects to `{APP_PUBLIC_URL}/login?sso_error=<code>` with a short code, never a message from the provider.

**Account resolution**, in order:
- an identity `(provider_id, subject)` exists: use its user;
- else, if `email_verified` is true and a user has that email (case-insensitive): link the identity to that user;
- else create the user (username from `preferred_username`, or the email's local part, made unique by a numeric suffix), and the identity. A missing or unverified email creates no user: error code `email_unverified`.
- Users created by SSO have no password (`password_hash` becomes nullable); password login refuses them.

**Configuration** (all `APP_*`):
- `APP_PUBLIC_URL`: browser-facing root of the UI, no trailing slash. Required when a provider is set.
- `APP_API_PREFIX`: default `/api`. The callback URL a provider must allow is `{APP_PUBLIC_URL}{APP_API_PREFIX}/auth/sso/{id}/callback`.
- `APP_SSO_PROVIDERS`: a JSON list, for example `[{"id":"google","name":"Google","issuer":"https://accounts.google.com","client_id":"…","client_secret":"…","scopes":"openid email profile"}]`. `id` matches `^[a-z0-9-]{1,32}$` and is unique. `client_secret` is a `SecretStr`, also readable from `/run/secrets` like the other settings. Invalid config stops the start with a clear error.
- `APP_LOCAL_LOGIN_FALLBACK`: default false.

**Security rules**
- The state is single-use and expires; the callback refuses an unknown, used or expired state.
- Provider discovery and JWKS fetches use the existing guarded outbound client's policy only if it already allows operator-configured hosts; otherwise a plain `httpx` client with the Odoo timeout. Redirect following is off.
- Client secrets and tokens never appear in logs, errors or responses.
- The existing login timing protection does not apply to SSO.

## Tasks

### Task S1: backend SSO

**Files:** `pyproject.toml` (authlib, pinned), settings, a migration (`user_identities`, `sso_states`, `users.password_hash` nullable), `domain/`, `adapters/sqlalchemy/`, `services/sso.py`, `routes/auth.py` (or `routes/sso.py`), `main.py`, `tests/test_sso.py`.

**Interfaces:** the three routes above, exactly. `AuthService.create_session(user_id)` already exists and must be reused.

- [ ] Tests, with a fake provider (RSA key generated in the test, served discovery and JWKS and token endpoints through an `httpx.MockTransport`, no network):
  - providers route lists configured providers and the two flags;
  - a full flow creates a user, opens a session, and redirects with the fragment;
  - a second login reuses the identity;
  - link by verified email; no link when unverified (error `email_unverified`);
  - bad state, reused state, expired state;
  - ID token with wrong `iss`, `aud`, `nonce`, expired, bad signature (each refused);
  - username collision gets a suffix;
  - SSO user cannot password-login; with a provider configured, `/auth/login` and `/auth/signup` return 403 `{"detail": "Password sign-in is disabled; use single sign-on"}`, and work with `APP_LOCAL_LOGIN_FALLBACK=true`;
  - invalid provider config stops settings validation; no secret in any response or log line (assert on `caplog`).
- [ ] Implement, run the full suite once, commit `feat: OIDC single sign-on`.

### Task S2: client login

**Files:** `web/src/views/LoginView.vue`, a new `web/src/views/SsoCallbackView.vue`, `router/index.ts` (route `/login/sso`, guest only), `stores/auth.ts`, `api/` (providers call).

- [ ] The login page loads `GET /auth/providers` and shows one "Sign in with <name>" button per provider (a full-page navigation to `{API base}/auth/sso/<id>/login`). The password form and the signup link show only when `password_login` / `signup` are true. When the providers call fails, show the password form (fail open on the UI only; the server enforces).
- [ ] `SsoCallbackView` reads `token` and `expires_at` from the URL fragment, stores the session as the password login does, clears the fragment (`history.replaceState`), and goes to the app. `?sso_error=<code>` on the login page shows a fixed English message per code (`email_unverified`, `invalid_state`, `provider_error`, `unknown`), never raw text.
- [ ] Verify: type-check, lint, build all exit 0. No commit (client is not a git repo).

### Task R1: release preparation

**Files:** `pyproject.toml` / `web/package.json` (version 1.0.0), `CHANGELOG.md`, `README.md` (deployment section), `src/config/settings.py` (production checks), `src/main.py` + a small route (health), tests.

- [ ] **Production checks.** With `APP_ENV` not `dev`, startup refuses (clear message, no secret printed): missing `APP_ENCRYPTION_KEY`; default DB password; `APP_DB_SSLMODE` `disable` is a warning only; SSO providers set without `APP_PUBLIC_URL`. Tests for each.
- [ ] **Health.** `GET /health` (200 `{"status":"ok"}`, no DB) and `GET /health/ready` (checks the DB with `SELECT 1`; 503 on failure). Public, no data. Documented as not exposing the API docs.
- [ ] **Changelog.** `CHANGELOG.md` in Keep a Changelog format, written from the git log and the design documents: Lots 1 to 5, UUID URL and Docs page, UI rework, SSO.
- [ ] **README, deployment section:** every `APP_*` setting with default and meaning (read it from `settings.py`, never invent), the migration step, PostgreSQL ≥ 13 and the `pg_trgm` extension, a reverse proxy with the `/api` rule and a request body limit of at least `APP_JSON2_MAX_REQUEST_BYTES`, https, the SSO setup with a Google or Keycloak example, `APP_LOCAL_LOGIN_FALLBACK`, backups of `APP_ENCRYPTION_KEY`, the log retention settings.
- [ ] Version 1.0.0 in both manifests. Create the annotated tag `v1.0.0` on the final commit **only after** the owner chooses to merge (do not tag the feature branch).
- [ ] Commit `chore: release 1.0.0 preparation`.
