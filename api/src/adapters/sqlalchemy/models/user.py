from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from . import BaseModel, EncryptedString

if TYPE_CHECKING:
    from .instance import InstanceModel


class UserModel(BaseModel):
    __tablename__ = "users"

    username: Mapped[str] = mapped_column(unique=True)
    email: Mapped[str] = mapped_column(unique=True)
    # NULL for users created by single sign-on: they can never password-login.
    password_hash: Mapped[str | None] = mapped_column()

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


class UserIdentityModel(BaseModel):
    """A user's account at an SSO provider: (provider_id, subject) is unique."""

    __tablename__ = "user_identities"
    __table_args__ = (UniqueConstraint("provider_id", "subject"),)

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    provider_id: Mapped[str] = mapped_column()
    subject: Mapped[str] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SsoStateModel(BaseModel):
    """A pending SSO login. Only the SHA-256 of the state is stored; the PKCE
    verifier is encrypted at rest."""

    __tablename__ = "sso_states"

    state_hash: Mapped[str] = mapped_column(unique=True)
    provider_id: Mapped[str] = mapped_column()
    nonce: Mapped[str] = mapped_column()
    # SHA-256 of the browser-binding cookie set at login start (login CSRF).
    binding_hash: Mapped[str] = mapped_column()
    code_verifier: Mapped[str] = mapped_column(EncryptedString)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
