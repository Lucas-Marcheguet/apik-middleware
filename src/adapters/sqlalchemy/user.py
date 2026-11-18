from datetime import datetime, timezone

from fastapi import Depends
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from adapters.sqlalchemy.database import get_session
from adapters.sqlalchemy.models.user import UserModel, UserSessionModel
from domain.errors import UserAlreadyExists
from domain.user import User, UserRepository, UserSession, UserSessionRepository

from .base import UNIQUE_VIOLATION, SqlBaseRepository, violation

_UNIQUE_CONSTRAINT_FIELDS = {
    "uq_users_username": "username",
    "uq_users_email": "email",
}


class SqlUserRepository(SqlBaseRepository):
    @staticmethod
    def _to_domain(model: UserModel) -> User:
        return User(
            id=model.id,
            username=model.username,
            email=model.email,
        )

    async def get_by_id(self, id: int) -> User | None:
        model = await self.get(UserModel, id=id)
        return self._to_domain(model) if model else None

    async def get_by_username(self, username: str) -> User | None:
        model = await self.get(UserModel, username=username)
        return self._to_domain(model) if model else None

    async def get_by_email(self, email: str) -> User | None:
        model = await self.get(UserModel, email=email)
        return self._to_domain(model) if model else None

    async def find_by_email_insensitive(self, email: str) -> User | None:
        # Emails are only unique case-sensitively: take the oldest match.
        model = await self.db_session.scalar(
            select(UserModel)
            .where(func.lower(UserModel.email) == email.lower())
            .order_by(UserModel.id)
            .limit(1)
        )
        return self._to_domain(model) if model else None

    async def create(
        self, username: str, email: str, password_hash: str | None
    ) -> User:
        model = UserModel(
            id=None,
            username=username,
            email=email,
            password_hash=password_hash,
        )
        # No "SELECT then INSERT" check: two concurrent signups could both pass
        # it. The unique constraints are the only race-free source of truth.
        try:
            await super().create(model)
        except IntegrityError as exc:
            await self.db_session.rollback()
            sqlstate, constraint = violation(exc)
            if sqlstate != UNIQUE_VIOLATION:
                raise
            raise UserAlreadyExists(_UNIQUE_CONSTRAINT_FIELDS.get(constraint)) from exc
        return self._to_domain(model)

    async def get_password_hash(self, username: str) -> str | None:
        model = await self.get(UserModel, username=username)
        return model.password_hash if model else None


def get_user_repository(session: AsyncSession = Depends(get_session)) -> UserRepository:
    return SqlUserRepository(session)


class SqlUserSessionRepository(SqlBaseRepository):
    @staticmethod
    def _to_domain(model: UserSessionModel) -> UserSession:
        return UserSession(
            user_id=model.user_id,
            token_hash=model.token_hash,
            created_at=model.created_at,
            expires_at=model.expires_at,
        )

    async def get_by_token_hash(self, token_hash: str) -> UserSession | None:
        model = await self.get(UserSessionModel, token_hash=token_hash)
        return self._to_domain(model) if model else None

    async def get_by_user_id(self, user_id: int) -> UserSession | None:
        model = await self.get(UserSessionModel, user_id=user_id)
        return self._to_domain(model) if model else None

    async def clear_user_sessions(self, user_id: int) -> None:
        await self.db_session.execute(
            delete(UserSessionModel).where(UserSessionModel.user_id == user_id)
        )
        await self.db_session.commit()

    async def create(
        self, user_id: int, token_hash: str, created_at: datetime, expires_at: datetime
    ) -> UserSession:
        model = UserSessionModel(
            user_id=user_id,
            token_hash=token_hash,
            created_at=created_at,
            expires_at=expires_at,
        )
        await super().create(model)
        return self._to_domain(model)

    async def delete(self, token_hash: str) -> None:
        await self.db_session.execute(
            delete(UserSessionModel).where(UserSessionModel.token_hash == token_hash)
        )
        await self.db_session.commit()

    async def delete_expired(self) -> None:
        await self.db_session.execute(
            delete(UserSessionModel).where(
                UserSessionModel.expires_at < datetime.now(timezone.utc)
            )
        )
        await self.db_session.commit()


def get_user_session_repository(
    session: AsyncSession = Depends(get_session),
) -> UserSessionRepository:
    return SqlUserSessionRepository(session)
