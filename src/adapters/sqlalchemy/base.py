from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

# Postgres SQLSTATE codes (https://www.postgresql.org/docs/current/errcodes-appendix.html)
UNIQUE_VIOLATION = "23505"
RESTRICT_VIOLATION = "23001"
FOREIGN_KEY_VIOLATION = "23503"


def violation(exc: IntegrityError) -> tuple[str | None, str | None]:
    """(sqlstate, constraint name) of a psycopg IntegrityError.

    Constraint names come from NAMING_CONVENTION (models/__init__.py), so they
    are stable and can be matched to turn DB errors into domain errors.
    """
    orig = exc.orig
    diag = getattr(orig, "diag", None)
    return getattr(orig, "sqlstate", None), getattr(diag, "constraint_name", None)


class SqlBaseRepository:
    def __init__(self, session: AsyncSession):
        self.db_session = session

    async def get(self, model, **kwargs):
        return await self.db_session.scalar(select(model).filter_by(**kwargs))

    async def search(self, model, **kwargs):
        result = await self.db_session.scalars(select(model).filter_by(**kwargs))
        return result.all()

    async def create(self, instance):
        if instance is None:
            raise ValueError("Instance cannot be None")
        if instance.id is not None:
            raise ValueError("Do not provide an ID for a new record")
        # The id is assigned by the database (SERIAL sequence) at INSERT time:
        # atomic, so concurrent inserts can never get the same id.
        self.db_session.add(instance)
        await self.db_session.commit()
        await self.db_session.refresh(instance)
        return instance

    async def update(self, instance):
        instance = await self.db_session.merge(instance)
        await self.db_session.commit()
        await self.db_session.refresh(instance)
        return instance

    async def delete(self, instance):
        await self.db_session.delete(instance)
        await self.db_session.commit()
