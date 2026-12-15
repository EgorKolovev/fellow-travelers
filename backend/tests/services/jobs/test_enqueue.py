"""Очередь заданий: пауза повтора и постановка enqueue_reconcile."""

import uuid
from datetime import timedelta

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    JobKind,
    JobStatus,
)
from app.services.jobs import (
    MAX_ATTEMPTS,
    JobOutcome,
    enqueue_reconcile,
    process_next,
    retry_delay,
)
from tests.factories import make_event, make_job
from tests.helpers.jobs import jobs_of, shared_session_factory

# ---------------------------------------------------------------- пауза и постановка


@pytest.mark.parametrize(
    ("attempts", "seconds"),
    [(0, 5), (1, 10), (2, 20), (3, 40), (4, 80), (5, 160), (6, 320), (7, 640), (8, 900), (40, 900)],
)
def test_retry_delay_doubles_and_is_capped(attempts: int, seconds: int) -> None:
    assert retry_delay(attempts) == timedelta(seconds=seconds)


async def test_enqueue_adds_pending_job_in_the_callers_transaction(
    db_session: AsyncSession,
) -> None:
    event = await make_event(db_session)
    trip_id = uuid.uuid4()

    savepoint = await db_session.begin_nested()
    await enqueue_reconcile(db_session, event_id=event.id, trip_id=trip_id)
    (job,) = await jobs_of(db_session, event.id)
    assert (job.status, job.kind, job.trip_id) == (
        JobStatus.PENDING,
        JobKind.RECONCILE_TRIP,
        trip_id,
    )

    await savepoint.rollback()

    # откат транзакции вызывающего уносит и задание
    assert await jobs_of(db_session, event.id) == []


async def test_second_enqueue_merges_into_the_pending_job(db_session: AsyncSession) -> None:
    event = await make_event(db_session)
    first_trip, second_trip = uuid.uuid4(), uuid.uuid4()

    await enqueue_reconcile(db_session, event_id=event.id, trip_id=first_trip)
    await enqueue_reconcile(db_session, event_id=event.id, trip_id=second_trip)

    (job,) = await jobs_of(db_session, event.id)
    assert job.trip_id == second_trip  # при слиянии trip_id уходит к последней правке


async def test_enqueue_in_other_group_is_not_merged(db_session: AsyncSession) -> None:
    first, second = await make_event(db_session), await make_event(db_session)

    await enqueue_reconcile(db_session, event_id=first.id, trip_id=uuid.uuid4())
    await enqueue_reconcile(db_session, event_id=second.id, trip_id=uuid.uuid4())

    assert len(await jobs_of(db_session, first.id)) == 1
    assert len(await jobs_of(db_session, second.id)) == 1


async def test_failed_job_does_not_block_a_new_pending_one(db_session: AsyncSession) -> None:
    event = await make_event(db_session)
    await make_job(db_session, event_id=event.id, status=JobStatus.FAILED, attempts=MAX_ATTEMPTS)

    await enqueue_reconcile(db_session, event_id=event.id, trip_id=uuid.uuid4())
    await enqueue_reconcile(db_session, event_id=event.id, trip_id=uuid.uuid4())

    jobs = await jobs_of(db_session, event.id)
    assert sorted(job.status for job in jobs) == [JobStatus.FAILED, JobStatus.PENDING]


async def test_new_pending_job_is_possible_once_the_old_one_is_done(
    db_session: AsyncSession,
) -> None:
    event = await make_event(db_session)
    await enqueue_reconcile(db_session, event_id=event.id, trip_id=uuid.uuid4())
    assert await process_next(shared_session_factory(db_session)) == JobOutcome.DONE

    await enqueue_reconcile(db_session, event_id=event.id, trip_id=uuid.uuid4())

    assert len(await jobs_of(db_session, event.id)) == 1


async def test_database_forbids_two_pending_jobs_of_one_kind(db_session: AsyncSession) -> None:
    event = await make_event(db_session)
    await make_job(db_session, event_id=event.id)

    with pytest.raises(IntegrityError, match="uq_background_jobs_event_kind_pending"):
        async with db_session.begin_nested():
            await make_job(db_session, event_id=event.id)

    # а несколько failed подряд индекс допускает
    await make_job(db_session, event_id=event.id, status=JobStatus.FAILED)
    await make_job(db_session, event_id=event.id, status=JobStatus.FAILED)
