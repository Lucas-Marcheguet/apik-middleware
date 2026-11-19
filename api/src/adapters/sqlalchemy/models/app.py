from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import Column, DateTime, ForeignKey, Table, func, true
from sqlalchemy.orm import Mapped, mapped_column, relationship

from . import BaseModel

if TYPE_CHECKING:
    from .api_key import ApiKeyModel
    from .instance import InstanceModel


# App members: users who see the app (and its instance) and manage its keys,
# without being admins of the instance. Rows go away with the app or the user.
app_users = Table(
    "app_users",
    BaseModel.metadata,
    Column("app_id", ForeignKey("apps.id", ondelete="CASCADE"), primary_key=True),
    Column(
        "user_id",
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
        # The PK index starts with app_id: lookups by user need their own.
        index=True,
    ),
)


class AppModel(BaseModel):
    __tablename__ = "apps"

    instance_id: Mapped[int] = mapped_column(
        ForeignKey("instances.id", ondelete="RESTRICT"), index=True
    )
    instance: Mapped["InstanceModel"] = relationship(back_populates="apps")
    name: Mapped[str] = mapped_column()
    # Public identifier, named in the JSON-2 URL; never the database id.
    # Immutable: no API accepts it as input.
    uuid: Mapped[UUID] = mapped_column(
        unique=True, default=uuid4, server_default=func.gen_random_uuid()
    )
    is_active: Mapped[bool] = mapped_column(default=True, server_default=true())
    # End of the app's debug window (bodies recorded until then); NULL = off.
    debug_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # passive_deletes: the DB cascade (api_keys.app_id ON DELETE CASCADE)
    # removes the keys; the ORM does not load them first.
    api_keys: Mapped[list["ApiKeyModel"]] = relationship(
        back_populates="app", passive_deletes=True
    )
