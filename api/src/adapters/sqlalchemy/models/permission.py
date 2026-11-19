from sqlalchemy import Column, ForeignKey, String, Table

from . import BaseModel

# Rights of an API key on a catalogue model: one row per (key, model, method).
# Rows go away with the key or the model.
api_key_permissions = Table(
    "api_key_permissions",
    BaseModel.metadata,
    Column("api_key_id", ForeignKey("api_keys.id", ondelete="CASCADE"), primary_key=True),
    Column(
        "instance_model_id",
        ForeignKey("instance_models.id", ondelete="CASCADE"),
        primary_key=True,
        # The PK index starts with api_key_id: lookups by model need their own.
        index=True,
    ),
    Column("method", String, primary_key=True),
)
