"""Validation of the `ir.model` rows answered by Odoo, shared by both adapters."""

from domain.errors import OdooUnreachable
from domain.odoo import OdooModelInfo


def model_infos(rows: object) -> list[OdooModelInfo]:
    """Map `ir.model` rows to OdooModelInfo; fail closed on any unexpected shape."""
    if not isinstance(rows, list):
        raise OdooUnreachable("Unexpected answer from Odoo (unexpected model list)")
    infos = []
    for row in rows:
        if not (
            isinstance(row, dict)
            and isinstance(row.get("model"), str)
            and row["model"]
        ):
            raise OdooUnreachable("Unexpected answer from Odoo (unexpected model list)")
        name = row.get("name")
        infos.append(
            OdooModelInfo(model=row["model"], name=name if isinstance(name, str) else "")
        )
    return infos
