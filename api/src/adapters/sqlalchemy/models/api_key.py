from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship

from . import BaseModel

if TYPE_CHECKING:
    from .app import AppModel


class ApiKeyModel(BaseModel):
    __tablename__ = "api_keys"

    # CASCADE: an app's keys are deleted with the app.
    app_id: Mapped[int] = mapped_column(
        ForeignKey("apps.id", ondelete="CASCADE"), index=True
    )
    app: Mapped["AppModel"] = relationship(back_populates="api_keys")
    # SHA-256 of the raw key (never stored). Unique constraint = lookup index.
    key_hash: Mapped[str] = mapped_column(unique=True)
    # First characters of the raw key, safe to display ("apk_AbCd1234").
    prefix: Mapped[str] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # NULL = never expires / not revoked.
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
