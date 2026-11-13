from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, true
from sqlalchemy.orm import Mapped, mapped_column, relationship

from . import BaseModel

if TYPE_CHECKING:
    from .api_key import ApiKeyModel
    from .instance import InstanceModel


class AppModel(BaseModel):
    __tablename__ = "apps"

    instance_id: Mapped[int] = mapped_column(
        ForeignKey("instances.id", ondelete="RESTRICT"), index=True
    )
    instance: Mapped["InstanceModel"] = relationship(back_populates="apps")
    name: Mapped[str] = mapped_column()
    is_active: Mapped[bool] = mapped_column(default=True, server_default=true())

    # passive_deletes: the DB cascade (api_keys.app_id ON DELETE CASCADE)
    # removes the keys; the ORM does not load them first.
    api_keys: Mapped[list["ApiKeyModel"]] = relationship(
        back_populates="app", passive_deletes=True
    )
