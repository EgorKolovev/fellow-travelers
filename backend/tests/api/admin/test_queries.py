"""Админские списки без N+1: число запросов не растёт с размером группы."""

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import event as sa_event
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.models import Event, User
from tests.api.admin.helpers import (
    ADMIN_TELEGRAM_ID,
    applied,
    person,
)
from tests.api.conftest import auth_headers
from tests.factories import (
    make_event,
    make_transfer,
)

# ---------------------------------------------------------------- без N+1


async def _count_queries(engine: AsyncEngine, client: AsyncClient, event: Event, path: str) -> int:
    statements: list[str] = []

    def record(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
        statements.append(statement)

    sa_event.listen(engine.sync_engine, "before_cursor_execute", record)
    try:
        response = await client.get(
            f"/events/{event.id}/admin/{path}", headers=auth_headers(ADMIN_TELEGRAM_ID)
        )
    finally:
        sa_event.remove(engine.sync_engine, "before_cursor_execute", record)
    assert response.status_code == 200
    return len(statements)


async def _group(session: AsyncSession, admin: User, size: int) -> Event:
    group = await make_event(session, admin_id=admin.id)
    transfer = await make_transfer(session, event_id=group.id)
    await person(session, group, "NoApp")
    for i in range(size):
        await applied(
            session,
            group,
            f"P{i}",
            i * 5,
            transfer_id=transfer.id if i % 2 == 0 else None,
            with_companion=i % 3 == 0,
        )
    return group


@pytest.mark.parametrize("path", ["participants", "transfers"])
async def test_query_count_does_not_grow(
    api_client: AsyncClient,
    db_session: AsyncSession,
    db_engine: AsyncEngine,
    admin: User,
    path: str,
) -> None:
    small = await _group(db_session, admin, 2)
    large = await _group(db_session, admin, 6)

    # прогрев: первый запрос админа ещё обновляет его запись при аутентификации
    await _count_queries(db_engine, api_client, small, path)
    few = await _count_queries(db_engine, api_client, small, path)
    many = await _count_queries(db_engine, api_client, large, path)

    assert few == many
