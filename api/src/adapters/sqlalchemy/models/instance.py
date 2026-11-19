from typing import TYPE_CHECKING

from datetime import datetime

from sqlalchemy import CheckConstraint, Column, DateTime, ForeignKey, Table
from sqlalchemy.orm import Mapped, mapped_column, relationship

from domain.instance import ApiType

from . import BaseModel, EncryptedString

if TYPE_CHECKING:
    from .app import AppModel
    from .user import UserModel


instance_users = Table(
    "instance_users",
    BaseModel.metadata,
    Column(
        "instance_id",
        ForeignKey("instances.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "user_id",
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
        # The PK index starts with instance_id: lookups by user need their own.
        index=True,
    ),
)


class InstanceModel(BaseModel):
    __tablename__ = "instances"
    __table_args__ = (
        # Named "ck_instances_api_type" by NAMING_CONVENTION. Values come from
        # domain.ApiType: adding a type there needs a migration of this check.
        CheckConstraint(
            "api_type IN ({})".format(", ".join(f"'{t.value}'" for t in ApiType)),
            name="api_type",
        ),
    )

    name: Mapped[str] = mapped_column(unique=True)
    odoo_db: Mapped[str] = mapped_column()
    url: Mapped[str] = mapped_column()
    api_key: Mapped[str] = mapped_column(EncryptedString(512))
    api_type: Mapped[str] = mapped_column()
    odoo_login: Mapped[str | None] = mapped_column()
    models_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    models_sync_error: Mapped[str | None] = mapped_column()

    apps: Mapped[list["AppModel"]] = relationship(
        back_populates="instance", passive_deletes="all"
    )
    users: Mapped[list["UserModel"]] = relationship(
        secondary=instance_users, back_populates="instances"
    )
