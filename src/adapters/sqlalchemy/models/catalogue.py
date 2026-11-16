from sqlalchemy import CheckConstraint, ForeignKey, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from . import BaseModel


class CatalogueEntryModel(BaseModel):
    """One Odoo model of an instance's catalogue (table `instance_models`).

    Not named InstanceModelModel: `InstanceModel` is already the `instances` table.
    """

    __tablename__ = "instance_models"
    __table_args__ = (
        # Named "uq_instance_models_instance_id" and "ck_instance_models_source".
        UniqueConstraint("instance_id", "model"),
        CheckConstraint("source IN ('sync', 'manual')", name="source"),
    )

    instance_id: Mapped[int] = mapped_column(
        ForeignKey("instances.id", ondelete="CASCADE"), index=True
    )
    model: Mapped[str] = mapped_column()
    name: Mapped[str | None] = mapped_column()
    source: Mapped[str] = mapped_column()
    is_available: Mapped[bool] = mapped_column(server_default=text("true"))
    # Allow-list: apps may only use models the instance admin switched on.
    is_allowed: Mapped[bool] = mapped_column(server_default=text("false"))
