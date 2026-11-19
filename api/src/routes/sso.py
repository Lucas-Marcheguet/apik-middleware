from fastapi import APIRouter, Cookie, Depends
from fastapi.responses import RedirectResponse

from config.settings import Settings
from domain.errors import NotFound, SsoFailure
from schemas.auth.providers import ProviderOut, ProvidersResponse
from services import SsoService, get_settings, get_sso_service
from services.sso import BINDING_COOKIE, STATE_TTL

router = APIRouter(prefix="/auth", tags=["auth"])

# The redirect may carry a session token in its fragment: never cache it and
# never leak the URL through a Referer header.
_REDIRECT_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}


class ProviderNotFound(NotFound):
    message = "Provider not found"


def _redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=302, headers=_REDIRECT_HEADERS)


def _binding_path(settings: Settings, provider_id: str) -> str:
    return f"{settings.api_prefix}/auth/sso/{provider_id}/callback"


@router.get("/providers", response_model=ProvidersResponse)
async def providers(settings: Settings = Depends(get_settings)):
    return ProvidersResponse(
        providers=[ProviderOut(id=p.id, name=p.name) for p in settings.sso_providers],
        password_login=settings.password_login_enabled,
        signup=settings.password_login_enabled,
    )


@router.get("/sso/{provider_id}/login")
async def sso_login(
    provider_id: str,
    service: SsoService = Depends(get_sso_service),
    settings: Settings = Depends(get_settings),
):
    provider = service.get_provider(provider_id)
    if provider is None:
        raise ProviderNotFound()
    try:
        url, binding = await service.start_login(provider)
    except SsoFailure as exc:
        return _redirect(service.error_url(exc.code))
    response = _redirect(url)
    response.set_cookie(
        BINDING_COOKIE,
        binding,
        max_age=int(STATE_TTL.total_seconds()),
        path=_binding_path(settings, provider_id),
        httponly=True,
        samesite="lax",
        secure=(settings.public_url or "").startswith("https://"),
    )
    return response


@router.get("/sso/{provider_id}/callback")
async def sso_callback(
    provider_id: str,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    sso_binding: str | None = Cookie(default=None),
    service: SsoService = Depends(get_sso_service),
    settings: Settings = Depends(get_settings),
):
    provider = service.get_provider(provider_id)
    if provider is None:
        raise ProviderNotFound()
    try:
        token, expires_at = await service.finish_login(
            provider, state, code, error, sso_binding
        )
        response = _redirect(service.success_url(token, expires_at))
    except SsoFailure as exc:
        response = _redirect(service.error_url(exc.code))
    # The binding is single-use too: cleared on every outcome.
    response.delete_cookie(
        BINDING_COOKIE,
        path=_binding_path(settings, provider_id),
        httponly=True,
        samesite="lax",
        secure=(settings.public_url or "").startswith("https://"),
    )
    return response
