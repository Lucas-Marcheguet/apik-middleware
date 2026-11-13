from fastapi import APIRouter, Depends, status

from config.settings import Settings
from domain.user import User
from schemas.auth.login import LoginRequest, LoginResponse
from schemas.auth.me import MeResponse
from schemas.auth.signup import SignupRequest, SignupResponse
from services import (
    AuthService,
    get_auth_service,
    get_bearer_token,
    get_current_user,
    get_settings,
)

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=LoginResponse)
async def login(
    body: LoginRequest,
    service: AuthService = Depends(get_auth_service),
    settings: Settings = Depends(get_settings),
):
    token, session = await service.login(body.username, body.password)
    return LoginResponse(
        access_token=token,
        expires_at=session.expires_at.astimezone(settings.tzinfo),
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    token: str = Depends(get_bearer_token),
    service: AuthService = Depends(get_auth_service),
):
    await service.logout(token)


@router.post(
    "/signup", status_code=status.HTTP_201_CREATED, response_model=SignupResponse
)
async def signup(body: SignupRequest, service: AuthService = Depends(get_auth_service)):
    # Duplicate username/email -> UserAlreadyExists -> 409 (handler in main.py).
    return await service.register(body.username, body.password, body.email)


@router.get("/me", response_model=MeResponse)
async def me(user: User = Depends(get_current_user)):
    return user
