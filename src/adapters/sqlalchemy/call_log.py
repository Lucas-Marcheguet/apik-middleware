from sqlalchemy.ext.asyncio import AsyncSession

from adapters.sqlalchemy.models.call_log import CallLogModel, CallLogPayloadModel
from domain.call_log import CallPayload, CallRecord

from .base import SqlBaseRepository


class SqlCallLogRepository(SqlBaseRepository):
    def __init__(self, session: AsyncSession):
        super().__init__(session)

    async def add(self, record: CallRecord, payload: CallPayload | None) -> int:
        """Insert the entry and, when there is a payload, its row, in one
        transaction. Returns the entry id."""
        entry = CallLogModel(**vars(record), has_payload=payload is not None)
        self.db_session.add(entry)
        await self.db_session.flush()
        if payload is not None:
            self.db_session.add(
                CallLogPayloadModel(
                    log_id=entry.id, created_at=record.created_at, **vars(payload)
                )
            )
        await self.db_session.commit()
        return entry.id
