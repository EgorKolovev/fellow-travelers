"""История без N+1: число запросов не растёт с размером группы."""

from typing import Any

from httpx import AsyncClient
from sqlalchemy import event as sa_event
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.models import ActorKind, AuditAction, Event, User
from tests.api.conftest import auth_headers
from tests.api.history.helpers import (
    ADMIN_TELEGRAM_ID,
    add_record,
)
from tests.factories import make_event, make_user

# ---------------------------------------------------------------- без N+1


async def _count_queries(engine: AsyncEngine, client: AsyncClient, event: Event) -> int:
    statements: list[str] = []

    def record(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
        statements.append(statement)

    sa_event.listen(engine.sync_engine, "before_cursor_execute", record)
    try:
        response = await client.get(
            f"/events/{event.id}/admin/history", headers=auth_headers(ADMIN_TELEGRAM_ID)
        )
    finally:
        sa_event.remove(engine.sync_engine, "before_cursor_execute", record)
    assert response.status_code == 200
    return len(statements)


async def _group_with_records(session: AsyncSession, admin: User, size: int) -> Event:
    group = await make_event(session, admin_id=admin.id)
    for _ in range(size):
        actor = await make_user(session)
        subject = await make_user(session)
        add_record(
            session,
            group,
            action=AuditAction.TRANSFER_LEFT,
            actor_kind=ActorKind.PARTICIPANT,
            actor_user_id=actor.id,
            subject_user_id=subject.id,
        )
    await session.flush()
    return group


async def test_query_count_does_not_grow(
    api_client: AsyncClient, db_session: AsyncSession, db_engine: AsyncEngine, admin: User
) -> None:
    small = await _group_with_records(db_session, admin, 2)
    large = await _group_with_records(db_session, admin, 30)

    # прогрев: первый запрос админа ещё обновляет его запись при аутентификации
    await _count_queries(db_engine, api_client, small)
    few = await _count_queries(db_engine, api_client, small)
    many = await _count_queries(db_engine, api_client, large)

    assert few == many
