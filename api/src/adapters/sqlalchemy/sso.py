from datetime import datetime, timezone

from fastapi import Depends
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from adapters.sqlalchemy.database import get_session
from adapters.sqlalchemy.models.user import SsoStateModel, UserIdentityModel
from domain.sso import SsoState, SsoStateRepository, UserIdentityRepository

from .base import SqlBaseRepository


class SqlSsoStateRepository(SqlBaseRepository):
    async def create(
        self,
        state_hash: str,
        provider_id: str,
        nonce: str,
        code_verifier: str,
        binding_hash: str,
        expires_at: datetime,
    ) -> None:
        await super().create(
            SsoStateModel(
                id=None,
                state_hash=state_hash,
                provider_id=provider_id,
                nonce=nonce,
                code_verifier=code_verifier,
                binding_hash=binding_hash,
                expires_at=expires_at,
            )
        )

    async def consume(self, state_hash: str, provider_id: str) -> SsoState | None:
        # DELETE ... RETURNING: of two concurrent callbacks, only one gets the row.
        result = await self.db_session.execute(
            delete(SsoStateModel)
            .where(
                SsoStateModel.state_hash == state_hash,
                SsoStateModel.provider_id == provider_id,
                SsoStateModel.expires_at > datetime.now(timezone.utc),
            )
            .returning(
                SsoStateModel.provider_id,
                SsoStateModel.nonce,
                SsoStateModel.code_verifier,
                SsoStateModel.binding_hash,
            )
        )
        row = result.first()
        await self.db_session.commit()
        return SsoState(row[0], row[1], row[2], row[3]) if row else None

    async def purge_expired(self) -> None:
        await self.db_session.execute(
            delete(SsoStateModel).where(
                SsoStateModel.expires_at <= datetime.now(timezone.utc)
            )
        )
        await self.db_session.commit()

    async def count_live(self) -> int:
        return await self.db_session.scalar(
            select(func.count())
            .select_from(SsoStateModel)
            .where(SsoStateModel.expires_at > datetime.now(timezone.utc))
        )


class SqlUserIdentityRepository(SqlBaseRepository):
    async def get_user_id(self, provider_id: str, subject: str) -> int | None:
        return await self.db_session.scalar(
            select(UserIdentityModel.user_id).where(
                UserIdentityModel.provider_id == provider_id,
                UserIdentityModel.subject == subject,
            )
        )

    async def create(self, user_id: int, provider_id: str, subject: str) -> None:
        await super().create(
            UserIdentityModel(
                id=None,
                user_id=user_id,
                provider_id=provider_id,
                subject=subject,
                created_at=datetime.now(timezone.utc),
            )
        )


def get_sso_state_repository(
    session: AsyncSession = Depends(get_session),
) -> SsoStateRepository:
    return SqlSsoStateRepository(session)


def get_user_identity_repository(
    session: AsyncSession = Depends(get_session),
) -> UserIdentityRepository:
    return SqlUserIdentityRepository(session)
