"""Instance admins and app members (admin-only), for authenticated users."""

from typing import Annotated

from fastapi import APIRouter, Depends, status

from domain.user import User
from schemas.common import DbId
from schemas.instances.member import MemberAdd, MemberResponse
from services import get_current_user, get_member_service
from services.members import MemberService

router = APIRouter(prefix="/instances", tags=["members"])

CurrentUser = Annotated[User, Depends(get_current_user)]
Members = Annotated[MemberService, Depends(get_member_service)]


# ------------------------------------------------------------------ admins


@router.get("/{instance_id}/admins", response_model=list[MemberResponse])
async def list_admins(instance_id: DbId, user: CurrentUser, service: Members):
    return await service.list_admins(user, instance_id)


@router.post(
    "/{instance_id}/admins",
    status_code=status.HTTP_201_CREATED,
    response_model=MemberResponse,
)
async def add_admin(
    instance_id: DbId, body: MemberAdd, user: CurrentUser, service: Members
):
    return await service.add_admin(user, instance_id, body.user)


@router.delete(
    "/{instance_id}/admins/{user_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def remove_admin(
    instance_id: DbId, user_id: DbId, user: CurrentUser, service: Members
):
    # 409 when user_id is the last admin (LastInstanceAdmin).
    await service.remove_admin(user, instance_id, user_id)


# ------------------------------------------------------------- app members


@router.get(
    "/{instance_id}/apps/{app_id}/members", response_model=list[MemberResponse]
)
async def list_app_members(
    instance_id: DbId, app_id: DbId, user: CurrentUser, service: Members
):
    return await service.list_app_members(user, instance_id, app_id)


@router.post(
    "/{instance_id}/apps/{app_id}/members",
    status_code=status.HTTP_201_CREATED,
    response_model=MemberResponse,
)
async def add_app_member(
    instance_id: DbId,
    app_id: DbId,
    body: MemberAdd,
    user: CurrentUser,
    service: Members,
):
    return await service.add_app_member(user, instance_id, app_id, body.user)


@router.delete(
    "/{instance_id}/apps/{app_id}/members/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_app_member(
    instance_id: DbId, app_id: DbId, user_id: DbId, user: CurrentUser, service: Members
):
    await service.remove_app_member(user, instance_id, app_id, user_id)
