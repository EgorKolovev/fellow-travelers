"""Обработка успешного задания: reconcile, слияние правок и порядок."""

import logging
from datetime import timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    ApplicationStatus,
)
from app.observability import context
from app.services import jobs as jobs_service
from app.services.jobs import (
    JobOutcome,
    enqueue_reconcile,
    process_next,
)
from tests.factories import make_event, make_job
from tests.helpers.audit_replay import assert_history_matches_transfers, audit_rows
from tests.helpers.jobs import jobs_of, shared_session_factory
from tests.services.jobs.helpers import (
    BASE,
    _pair,
)

# ---------------------------------------------------------------- успех


async def test_process_next_on_empty_queue_returns_none(db_session: AsyncSession) -> None:
    assert await process_next(shared_session_factory(db_session)) is None


async def test_success_applies_reconcile_and_deletes_job(
    db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    event_id, first, second, trip = await _pair(db_session)
    trip.estimated_arrival = BASE + timedelta(minutes=30)  # ожидание 15 минут
    await db_session.flush()
    job = await make_job(db_session, event_id=event_id, trip_id=trip.id)
    job_id = job.id

    outcome = await process_next(shared_session_factory(db_session))

    assert outcome == JobOutcome.DONE
    assert await jobs_of(db_session, event_id) == []
    for member in (first, second):
        await db_session.refresh(member)
        assert (member.status, member.transfer_id) == (ApplicationStatus.SEARCHING, None)
    assert context.job_id.get() is None
    rows = await audit_rows(db_session, event_id)
    assert [(row.action, row.job_id) for row in rows] == [
        ("transfer_created", None),
        ("transfer_left", job_id),
        ("transfer_left", job_id),
        ("transfer_dissolved", job_id),
    ]
    assert rows[1].reason == "incompatible_after_change"
    assert rows[1].trip_id == trip.id
    await assert_history_matches_transfers(db_session, event_id)
    (summary,) = [r for r in caplog.records if r.name == jobs_service.__name__]
    assert summary.getMessage() == (
        "Пересчёт трансферов выполнен: исключено заявок 1, расформировано трансферов 1,"
        " размещено заявок 0"
    )


async def test_merged_job_attributes_exclusions_to_the_latest_edit(
    db_session: AsyncSession,
) -> None:
    """Склейка правок: исключение приписывается последней правке, а не первой.

    Первая правка безобидна (в пределах ожидания), вторая делает пару несовместимой: причина
    выхода — она, поэтому `trip_id` в записях истории исключений должен указывать на второй рейс.
    """
    event_id, first, second, second_trip = await _pair(db_session)
    await enqueue_reconcile(db_session, event_id=event_id, trip_id=first.trip_id)
    second_trip.estimated_arrival = BASE + timedelta(minutes=30)  # ожидание 15 минут
    await db_session.flush()
    await enqueue_reconcile(db_session, event_id=event_id, trip_id=second_trip.id)

    (job,) = await jobs_of(db_session, event_id)
    assert job.trip_id == second_trip.id

    assert await process_next(shared_session_factory(db_session)) == JobOutcome.DONE

    rows = await audit_rows(db_session, event_id)
    (excluded,) = [row for row in rows if row.reason == "incompatible_after_change"]
    assert (excluded.application_id, excluded.trip_id) == (second.id, second_trip.id)
    await assert_history_matches_transfers(db_session, event_id)


async def test_success_without_changes_deletes_job_and_writes_nothing(
    db_session: AsyncSession,
) -> None:
    event_id, first, _, trip = await _pair(db_session)
    trip.estimated_arrival = BASE + timedelta(minutes=10)  # в пределах ожидания
    await db_session.flush()
    await make_job(db_session, event_id=event_id, trip_id=trip.id)
    before = len(await audit_rows(db_session, event_id))

    outcome = await process_next(shared_session_factory(db_session))

    assert outcome == JobOutcome.DONE
    assert await jobs_of(db_session, event_id) == []
    assert len(await audit_rows(db_session, event_id)) == before
    await db_session.refresh(first)
    assert first.status == ApplicationStatus.ASSIGNED


async def test_second_job_for_same_trip_changes_nothing(db_session: AsyncSession) -> None:
    event_id, _, _, trip = await _pair(db_session)
    trip.estimated_arrival = BASE + timedelta(minutes=30)
    await db_session.flush()
    await make_job(db_session, event_id=event_id, trip_id=trip.id)
    factory = shared_session_factory(db_session)

    assert await process_next(factory) == JobOutcome.DONE
    rows_before = len(await audit_rows(db_session, event_id))
    # то же задание приходит снова (повторная доставка): первое уже выполнено и удалено
    await make_job(db_session, event_id=event_id, trip_id=trip.id)
    assert await process_next(factory) == JobOutcome.DONE

    assert len(await audit_rows(db_session, event_id)) == rows_before
    assert await process_next(factory) is None


async def test_jobs_are_taken_oldest_first(db_session: AsyncSession) -> None:
    later, earlier = await make_event(db_session), await make_event(db_session)
    now = await db_session.scalar(select(func.now()))
    assert now is not None
    late = await make_job(db_session, event_id=later.id, run_after=now - timedelta(minutes=1))
    await make_job(db_session, event_id=earlier.id, run_after=now - timedelta(hours=1))
    factory = shared_session_factory(db_session)

    assert await process_next(factory) == JobOutcome.DONE
    assert await jobs_of(db_session, earlier.id) == []
    assert [job.id for job in await jobs_of(db_session, later.id)] == [late.id]
    assert await process_next(factory) == JobOutcome.DONE
    assert await jobs_of(db_session, later.id) == []
