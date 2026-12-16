import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import client_ip_var, request_id_var
from app.core.logging import get_logger
from app.models import AuditLog

log = get_logger(__name__)


def record(
    session: AsyncSession,
    action: str,
    actor_id: uuid.UUID | None = None,
    entity_type: str | None = None,
    entity_id: uuid.UUID | str | None = None,
    **details: Any,
) -> None:
    """Add an audit row to the caller's transaction, so it commits (or rolls back) with the change."""
    session.add(
        AuditLog(
            actor_id=actor_id,
            action=action,
            entity_type=entity_type,
            entity_id=str(entity_id) if entity_id else None,
            ip=client_ip_var.get(),
            request_id=request_id_var.get(),
            details=details,
        )
    )
    log.info(
        "audit",
        action=action,
        actor_id=str(actor_id) if actor_id else None,
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id else None,
    )
