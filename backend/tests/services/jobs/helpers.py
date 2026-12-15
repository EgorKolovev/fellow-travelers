"""Общие константы и хелперы тестов."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Application,
    BackgroundJob,
    Trip,
)
from app.services.matching import match_application
from tests.factories import make_application, make_event, make_trip

BASE = datetime(2026, 11, 12, 5, 5, tzinfo=UTC)
SECRET = "+79991234567 Ivan Ivanov"


class BoomError(Exception):
    pass


class LostCommitError(Exception):
    pass


async def _pair(session: AsyncSession) -> tuple[uuid.UUID, Application, Application, Trip]:
    """Пара в одном трансфере; второй из пары прилетает на своём рейсе."""
    event = await make_event(session)
    first_trip = await make_trip(session, event_id=event.id, scheduled_arrival=BASE)
    second_trip = await make_trip(session, event_id=event.id, scheduled_arrival=BASE)
    first = await make_application(
        session, event_id=event.id, trip_id=first_trip.id, baggage_count=0
    )
    second = await make_application(
        session, event_id=event.id, trip_id=second_trip.id, baggage_count=0
    )
    assert await match_application(session, second) is not None
    return event.id, first, second, second_trip


async def _delay_until_run(session: AsyncSession, job_id: uuid.UUID) -> timedelta:
    """На сколько `run_after` задания позже начала транзакции теста (`now()`)."""
    value: object = await session.scalar(
        select(BackgroundJob.run_after - func.now()).where(BackgroundJob.id == job_id)
    )
    assert isinstance(value, timedelta)
    return value


async def _fresh_job(session: AsyncSession, job_id: uuid.UUID) -> BackgroundJob:
    stmt = (
        select(BackgroundJob)
        .where(BackgroundJob.id == job_id)
        .execution_options(populate_existing=True)
    )
    return (await session.execute(stmt)).scalar_one()
