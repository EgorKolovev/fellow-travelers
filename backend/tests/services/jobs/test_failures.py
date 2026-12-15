"""Ошибки обработки: откат, пауза, предел попыток и бэкофф."""

import logging
from datetime import datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    ApplicationStatus,
    BackgroundJob,
    JobStatus,
    Transfer,
)
from app.observability import context
from app.services import jobs as jobs_service
from app.services import matching as matching_service
from app.services.jobs import (
    MAX_ATTEMPTS,
    JobOutcome,
    process_next,
    retry_delay,
)
from app.services.matching import ReconcileResult
from tests.factories import make_event, make_job
from tests.helpers.audit_replay import audit_rows
from tests.helpers.jobs import jobs_of, shared_session_factory
from tests.services.jobs.helpers import (
    BASE,
    SECRET,
    BoomError,
    _delay_until_run,
    _fresh_job,
    _pair,
)


async def test_failure_schedules_retry_and_keeps_only_class_name(
    db_session: AsyncSession, failing_reconcile: None, caplog: pytest.LogCaptureFixture
) -> None:
    job = await make_job(db_session)
    job_id = job.id
    caplog.set_level(logging.WARNING)

    outcome = await process_next(shared_session_factory(db_session))

    assert outcome == JobOutcome.RETRY
    stored = await _fresh_job(db_session, job_id)
    assert (stored.status, stored.attempts, stored.last_error) == (
        JobStatus.PENDING,
        1,
        "BoomError",
    )
    # пауза считается от момента ошибки (clock_timestamp), а не от начала транзакции (now)
    assert (
        timedelta(seconds=5) <= await _delay_until_run(db_session, job_id) < timedelta(seconds=10)
    )
    (record,) = [r for r in caplog.records if r.name == jobs_service.__name__]
    assert record.levelno == logging.WARNING
    assert (record.__dict__["kind"], record.__dict__["attempts"]) == ("reconcile_trip", 1)
    assert record.__dict__["outcome"] == "retry"
    assert SECRET not in record.getMessage()
    assert context.job_id.get() is None


async def test_failed_attempt_is_not_taken_before_run_after(
    db_session: AsyncSession, failing_reconcile: None
) -> None:
    await make_job(db_session)
    factory = shared_session_factory(db_session)

    assert await process_next(factory) == JobOutcome.RETRY

    assert await process_next(factory) is None  # пауза ещё не прошла


async def test_failure_rolls_back_reconcile_changes(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    event_id, first, second, trip = await _pair(db_session)
    trip.estimated_arrival = BASE + timedelta(minutes=30)
    await db_session.flush()
    job = await make_job(db_session, event_id=event_id, trip_id=trip.id)
    original = matching_service.reconcile_event
    rows_before = len(await audit_rows(db_session, event_id))

    async def apply_then_fail(*args: Any, **kwargs: Any) -> ReconcileResult:
        result = await original(*args, **kwargs)
        assert result.excluded == 1  # пересчёт действительно успел изменить состав
        raise BoomError(SECRET)

    monkeypatch.setattr(jobs_service, "reconcile_event", apply_then_fail)

    assert await process_next(shared_session_factory(db_session)) == JobOutcome.RETRY

    for member in (first, second):
        await db_session.refresh(member)
        assert member.status == ApplicationStatus.ASSIGNED
    assert len(await audit_rows(db_session, event_id)) == rows_before
    assert await db_session.scalar(select(func.count()).select_from(Transfer)) == 1
    assert (await _fresh_job(db_session, job.id)).attempts == 1


async def test_eighth_failure_marks_job_failed_and_it_is_not_taken_again(
    db_session: AsyncSession, failing_reconcile: None, caplog: pytest.LogCaptureFixture
) -> None:
    job = await make_job(db_session)
    job_id = job.id
    factory = shared_session_factory(db_session)
    caplog.set_level(logging.WARNING)

    outcomes = []
    for _ in range(MAX_ATTEMPTS):
        outcomes.append(await process_next(factory))
        # пауза до повтора кончилась: следующую попытку можно брать сразу
        await db_session.execute(
            update(BackgroundJob).where(BackgroundJob.id == job_id).values(run_after=func.now())
        )

    assert outcomes == [JobOutcome.RETRY] * (MAX_ATTEMPTS - 1) + [JobOutcome.FAILED]
    stored = await _fresh_job(db_session, job_id)
    assert (stored.status, stored.attempts, stored.last_error) == (
        JobStatus.FAILED,
        MAX_ATTEMPTS,
        "BoomError",
    )
    assert await process_next(factory) is None
    levels = [r.levelno for r in caplog.records if r.name == jobs_service.__name__]
    assert levels == [logging.WARNING] * (MAX_ATTEMPTS - 1) + [logging.ERROR]
    assert all(SECRET not in r.getMessage() for r in caplog.records)


async def test_backoff_grows_with_attempts(
    db_session: AsyncSession, failing_reconcile: None
) -> None:
    job = await make_job(db_session)
    job_id = job.id
    factory = shared_session_factory(db_session)

    delays = []
    for _ in range(4):
        await process_next(factory)
        delays.append(await _delay_until_run(db_session, job_id))
        await db_session.execute(
            update(BackgroundJob).where(BackgroundJob.id == job_id).values(run_after=func.now())
        )

    for delay, seconds in zip(delays, (5, 10, 20, 40), strict=True):
        assert timedelta(seconds=seconds) <= delay < timedelta(seconds=seconds + 5)


async def test_failed_and_future_jobs_are_skipped(db_session: AsyncSession) -> None:
    event = await make_event(db_session)
    now = await db_session.scalar(select(func.now()))
    assert now is not None
    await make_job(db_session, event_id=event.id, status=JobStatus.FAILED, attempts=MAX_ATTEMPTS)
    await make_job(db_session, event_id=event.id, run_after=now + timedelta(seconds=30))

    assert await process_next(shared_session_factory(db_session)) is None

    assert len(await jobs_of(db_session, event.id)) == 2


async def test_job_without_trip_id_runs_reconcile_without_changed_trips(
    db_session: AsyncSession,
) -> None:
    event = await make_event(db_session)
    await make_job(db_session, event_id=event.id, trip_id=None)

    assert await process_next(shared_session_factory(db_session)) == JobOutcome.DONE

    assert await jobs_of(db_session, event.id) == []


async def test_retry_pause_counts_from_the_error_not_from_job_pick_up(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`now()` стоит на начале транзакции: долгий пересчёт съел бы паузу, повтор пошёл бы сразу."""
    job = await make_job(db_session)
    job_id = job.id
    failed_at: list[datetime] = []

    async def slow_failure(session: AsyncSession, *args: Any, **kwargs: Any) -> ReconcileResult:
        await session.execute(text("SELECT pg_sleep(0.3)"))
        moment = await session.scalar(select(func.clock_timestamp()))
        assert moment is not None
        failed_at.append(moment)
        raise BoomError(SECRET)

    monkeypatch.setattr(jobs_service, "reconcile_event", slow_failure)

    assert await process_next(shared_session_factory(db_session)) == JobOutcome.RETRY

    run_after = (await _fresh_job(db_session, job_id)).run_after
    assert run_after >= failed_at[0] + retry_delay(0)
    assert run_after < failed_at[0] + retry_delay(0) + timedelta(seconds=5)
