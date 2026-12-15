"""Общие константы и хелперы тестов."""

import uuid
from typing import Any, NamedTuple

from httpx import AsyncClient, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ActorKind, AuditAction, AuditLog, Event, User
from tests.api.conftest import auth_headers
from tests.helpers.contract import assert_contract

MISSING_ID = "6f1b7a52-3c9e-4f5a-9d44-1a2b3c4d5e6f"
HISTORY_PATH = "/events/{event_id}/admin/history"
ADMIN_TELEGRAM_ID = 500
MATE_TELEGRAM_ID = 101

ENTRY_KEYS = {
    "seq",
    "occurred_at",
    "action",
    "reason",
    "actor_kind",
    "actor",
    "subject",
    "application_id",
    "transfer_id",
    "trip_id",
    "details",
}

# что происходит в группе (см. фикстуру `group`), от новых записей к старым
GROUP_ACTIONS_NEWEST_FIRST = [
    "trip_updated",
    "transfer_dissolved",
    "transfer_left",
    "transfer_left",
    "transfer_created",
    "application_submitted",
    "application_submitted",
]


async def get_history(
    client: AsyncClient,
    event_id: uuid.UUID | str,
    telegram_id: int = ADMIN_TELEGRAM_ID,
    params: Any = None,
) -> Response:
    response = await client.get(
        f"/events/{event_id}/admin/history", params=params, headers=auth_headers(telegram_id)
    )
    assert_contract(response, "GET", HISTORY_PATH)
    return response


def items_of(response: Response) -> list[dict[str, Any]]:
    assert response.status_code == 200
    items: list[dict[str, Any]] = response.json()["items"]
    return items


def person(user: User) -> dict[str, Any]:
    return {"user_id": str(user.id), "first_name": user.first_name, "last_name": user.last_name}


def only(items: list[dict[str, Any]], action: str) -> dict[str, Any]:
    (found,) = (item for item in items if item["action"] == action)
    return found


def add_record(session: AsyncSession, event: Event, **fields: Any) -> AuditLog:
    """Запись истории напрямую: для случаев, которые действиями через API не получить."""
    fields.setdefault("action", AuditAction.TRANSFER_DEPARTED)
    fields.setdefault("actor_kind", ActorKind.SYSTEM)
    record = AuditLog(event_id=event.id, **fields)
    session.add(record)
    return record


class Group(NamedTuple):
    member: User
    mate: User
    trip_id: uuid.UUID
