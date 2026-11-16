from functools import cache

from cryptography.fernet import Fernet
from sqlalchemy import MetaData
from sqlalchemy.ext.asyncio import AsyncAttrs
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import String, TypeDecorator

from config.settings import Settings

# Deterministic constraint names, so Alembic migrations can reliably
# alter/drop constraints (otherwise Postgres picks the names itself).
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


@cache
def _fernet() -> Fernet:
    """Built on first use (not at import), from the same sources as every other
    setting: APP_* env vars, .env and /run/secrets."""
    key = Settings().encryption_key
    if key is None:
        raise RuntimeError(
            "APP_ENCRYPTION_KEY is not set: run `uv run dev` once to generate it "
            "into .env, or provide it explicitly (env var / Docker secret)."
        )
    return Fernet(key.get_secret_value())


class EncryptedString(TypeDecorator):
    impl = String
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return _fernet().encrypt(value.encode()).decode() if value is not None else None

    def process_result_value(self, value, dialect):
        return _fernet().decrypt(value.encode()).decode() if value is not None else None


class BaseModel(AsyncAttrs, DeclarativeBase):
    """Base of every mapped class.

    Conventions:
    - class `<Name>Model`, table = plural snake_case (`instances`, `user_sessions`);
    - `id` is inherited: never redeclare it;
    - FK column `<target>_id`, relationship named after the target:
      `instance` (many-to-one), `apps` / `users` (collections).

    AsyncAttrs: lazy relationships can't be loaded implicitly with an
    AsyncSession (MissingGreenlet). Load them with
    `select(...).options(selectinload(InstanceModel.apps))` or
    `await instance.awaitable_attrs.apps`.
    """

    metadata = MetaData(naming_convention=NAMING_CONVENTION)

    id: Mapped[int] = mapped_column(primary_key=True)

    def __repr__(self) -> str:
        return f"<{self.__class__.__name__}(id={self.id})>"


# Import every model module so all classes are registered before the mappers
# are configured: relationships reference each other by class name across
# modules (e.g. UserModel.instances -> InstanceModel), and the app itself only
# imports models.user. Kept at the bottom: the modules import BaseModel above.
from . import api_key, app, call_log, catalogue, instance, permission, user  # noqa: E402, F401
