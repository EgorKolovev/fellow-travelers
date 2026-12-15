"""Экран поездки без N+1: число запросов не растёт с составом."""

from datetime import timedelta
from typing import Any

from httpx import AsyncClient
from sqlalchemy import event as sa_event
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.models import Event
from tests.api.applications.helpers import (
    BASE_ARRIVAL,
    join,
)
from tests.api.my_trip.helpers import get_trip
from tests.factories import (
    make_application,
    make_transfer,
    make_trip,
)

# ---------------------------------------------------------------- без N+1


async def _count_get_queries(
    engine: AsyncEngine, client: AsyncClient, event: Event, telegram_id: int
) -> int:
    statements: list[str] = []

    def record(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
        statements.append(statement)

    sa_event.listen(engine.sync_engine, "before_cursor_execute", record)
    try:
        response = await get_trip(client, event.id, telegram_id)
    finally:
        sa_event.remove(engine.sync_engine, "before_cursor_execute", record)
    assert response.status_code == 200
    assert response.json()["transfer"] is not None
    return len(statements)


async def _make_group_transfer(
    session: AsyncSession, event: Event, first_id: int, size: int
) -> None:
    transfer = await make_transfer(session, event_id=event.id)
    for i in range(size):
        person = await join(session, event, first_id + i)
        trip = await make_trip(
            session, event_id=event.id, scheduled_arrival=BASE_ARRIVAL + timedelta(minutes=i)
        )
        await make_application(
            session,
            event_id=event.id,
            user_id=person.id,
            trip_id=trip.id,
            transfer_id=transfer.id,
            baggage_count=0,
        )


async def test_query_count_does_not_grow_with_members(
    api_client: AsyncClient, db_session: AsyncSession, db_engine: AsyncEngine, event: Event
) -> None:
    await _make_group_transfer(db_session, event, 201, 2)
    await _make_group_transfer(db_session, event, 301, 3)

    two = await _count_get_queries(db_engine, api_client, event, 201)
    three = await _count_get_queries(db_engine, api_client, event, 301)

    assert three <= two
