import logging
from collections.abc import Callable

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from domain.call_log import CallLogRepository, CallPayload, CallRecord

_logger = logging.getLogger(__name__)


class CallRecorder:
    """Writes call logs on its own session: it outlives the request's session
    and must never change the response."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        repository_factory: Callable[[AsyncSession], CallLogRepository],
    ):
        self.session_factory = session_factory
        self.repository_factory = repository_factory

    async def record(self, record: CallRecord, payload: CallPayload | None) -> None:
        try:
            async with self.session_factory() as session:
                await self.repository_factory(session).add(record, payload)
        except Exception as exc:
            # The class only: a message could quote data.
            _logger.warning("call log write failed: %s", type(exc).__name__)
