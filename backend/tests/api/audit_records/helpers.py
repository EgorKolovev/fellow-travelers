"""Общие константы и хелперы тестов."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog, Event
from tests.helpers.audit_replay import audit_rows

# ключи details, разрешённые таблицей в docs/contracts/README.md, §11
ALLOWED_DETAILS = {
    "status",
    "changed_fields",
    "from_status",
    "to_status",
    "at_meeting_point",
    "departed",
    "application_ids",
    "effective_arrival_before",
    "effective_arrival_after",
}


def brief(row: AuditLog) -> tuple[str, str | None, str, uuid.UUID | None, uuid.UUID | None]:
    """action, reason, actor_kind, actor_user_id, subject_user_id."""
    return row.action, row.reason, row.actor_kind, row.actor_user_id, row.subject_user_id


async def rows(session: AsyncSession, event: Event) -> list[AuditLog]:
    return await audit_rows(session, event.id)
