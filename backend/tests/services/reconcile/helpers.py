"""Общие константы и хелперы тестов."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Application,
    AuditLog,
    Transfer,
    Trip,
)
from app.services.matching import (
    ReconcileResult,
    match_application,
    reconcile_event,
)
from tests.factories import (
    make_application,
    make_trip,
)
from tests.helpers.audit_replay import audit_rows

BASE = datetime(2026, 11, 12, 5, 5, tzinfo=UTC)
NOTHING = ReconcileResult(excluded=0, dissolved=0, placed=0)

Snapshot = tuple[
    list[tuple[uuid.UUID, str, uuid.UUID | None, datetime | None]],
    list[tuple[uuid.UUID, str, str]],
    list[int],
]


async def _app(
    session: AsyncSession,
    event_id: uuid.UUID,
    minutes: int = 0,
    *,
    trip: Trip | None = None,
    **kw: Any,
) -> Application:
    """Заявка на свой рейс через `minutes` после базового либо на общий рейс `trip`."""
    if trip is None:
        trip = await make_trip(
            session, event_id=event_id, scheduled_arrival=BASE + timedelta(minutes=minutes)
        )
    kw.setdefault("baggage_count", 0)
    return await make_application(session, event_id=event_id, trip_id=trip.id, **kw)


async def _trip_of(session: AsyncSession, application: Application) -> Trip:
    trip = await session.get(Trip, application.trip_id)
    assert trip is not None
    return trip


async def _delay(session: AsyncSession, trip: Trip, minutes: int) -> None:
    """Рейс прилетает через `minutes` после базового (расчётное время), как после правки админа."""
    trip.estimated_arrival = BASE + timedelta(minutes=minutes)
    await session.flush()


async def _reconcile(session: AsyncSession, event_id: uuid.UUID, *trips: Trip) -> ReconcileResult:
    return await reconcile_event(
        session, event_id, changed_trip_ids=frozenset(trip.id for trip in trips)
    )


async def _triple(
    session: AsyncSession, event_id: uuid.UUID
) -> tuple[Application, Application, Application, uuid.UUID]:
    """Тройка: двое на общем рейсе и третий на своём, все в одно время."""
    shared = await make_trip(session, event_id=event_id, scheduled_arrival=BASE)
    first = await _app(session, event_id, trip=shared)
    second = await _app(session, event_id, trip=shared)
    third = await _app(session, event_id)
    transfer = await match_application(session, third)
    assert transfer is not None
    for member in (first, second, third):
        assert member.transfer_id == transfer.id
    return first, second, third, transfer.id


async def _snapshot(session: AsyncSession, event_id: uuid.UUID) -> Snapshot:
    applications = await session.execute(
        select(Application.id, Application.status, Application.transfer_id, Application.departed_at)
        .where(Application.event_id == event_id)
        .order_by(Application.id)
    )
    transfers = await session.execute(
        select(Transfer.id, Transfer.status, Transfer.origin)
        .where(Transfer.event_id == event_id)
        .order_by(Transfer.id)
    )
    return (
        [(row.id, row.status, row.transfer_id, row.departed_at) for row in applications],
        [(row.id, row.status, row.origin) for row in transfers],
        [row.id for row in await audit_rows(session, event_id)],
    )


async def _assert_rerun_changes_nothing(
    session: AsyncSession, event_id: uuid.UUID, *trips: Trip
) -> None:
    before = await _snapshot(session, event_id)

    assert await _reconcile(session, event_id, *trips) == NOTHING

    assert await _snapshot(session, event_id) == before


def _brief(row: AuditLog) -> tuple[str, str | None, str]:
    return row.action, row.reason, row.actor_kind
