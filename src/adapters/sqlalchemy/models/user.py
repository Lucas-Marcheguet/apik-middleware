from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship

from . import BaseModel

if TYPE_CHECKING:
    from .instance import InstanceModel


class UserModel(BaseModel):
    __tablename__ = "users"

    username: Mapped[str] = mapped_column(unique=True)
    email: Mapped[str] = mapped_column(unique=True)
    password_hash: Mapped[str] = mapped_column()

    # Many-to-many through the `instance_users` link table (models/instance.py).
    instances: Mapped[list["InstanceModel"]] = relationship(
        secondary="instance_users", back_populates="users"
    )

    def __repr__(self) -> str:
        return f"<{self.__class__.__name__}(id={self.id}, username={self.username}, email={self.email})>"


class UserSessionModel(BaseModel):
    __tablename__ = "user_sessions"

    # Indexed: clear_user_sessions() and the CASCADE delete look up by user_id.
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    # Unique constraint also creates the index used by the token lookup.
    token_hash: Mapped[str] = mapped_column(unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
