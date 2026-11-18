from fastapi import APIRouter, Depends
from fastapi.responses import RedirectResponse

from config.settings import Settings
from domain.errors import NotFound, SsoFailure
from schemas.auth.providers import ProviderOut, ProvidersResponse
from services import SsoService, get_settings, get_sso_service

router = APIRouter(prefix="/auth", tags=["auth"])

# The redirect may carry a session token in its fragment: never cache it and
# never leak the URL through a Referer header.
_REDIRECT_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}


class ProviderNotFound(NotFound):
    message = "Provider not found"


def _redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=302, headers=_REDIRECT_HEADERS)


@router.get("/providers", response_model=ProvidersResponse)
async def providers(settings: Settings = Depends(get_settings)):
    return ProvidersResponse(
        providers=[ProviderOut(id=p.id, name=p.name) for p in settings.sso_providers],
        password_login=settings.password_login_enabled,
        signup=settings.password_login_enabled,
    )


@router.get("/sso/{provider_id}/login")
async def sso_login(provider_id: str, service: SsoService = Depends(get_sso_service)):
    provider = service.get_provider(provider_id)
    if provider is None:
        raise ProviderNotFound()
    try:
        return _redirect(await service.start_login(provider))
    except SsoFailure as exc:
        return _redirect(service.error_url(exc.code))


@router.get("/sso/{provider_id}/callback")
async def sso_callback(
    provider_id: str,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    service: SsoService = Depends(get_sso_service),
):
    provider = service.get_provider(provider_id)
    if provider is None:
        raise ProviderNotFound()
    try:
        token, expires_at = await service.finish_login(provider, state, code, error)
    except SsoFailure as exc:
        return _redirect(service.error_url(exc.code))
    return _redirect(service.success_url(token, expires_at))
