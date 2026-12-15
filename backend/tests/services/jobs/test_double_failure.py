"""Двойной сбой: задание не теряется и пауза в памяти."""

import logging
import time
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    JobStatus,
)
from app.observability import context
from app.services import jobs as jobs_service
from app.services.jobs import (
    JobOutcome,
    process_next,
    retry_delay,
)
from app.services.matching import ReconcileResult
from tests.factories import make_job
from tests.helpers.jobs import shared_session_factory
from tests.services.jobs.helpers import (
    SECRET,
    BoomError,
    LostCommitError,
    _fresh_job,
)


async def test_double_failure_keeps_job_and_skips_the_tick(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Двойной сбой (пересчёт и запись ошибки): задание не тронуто, опросы пропускаются.

    Регистрацию ошибки сымитировать коммитом: `commit` любой сессии падает, как при потере
    соединения. В БД ничего не меняется, воркер держит паузу в памяти и не берёт то же задание
    на каждом опросе; когда пауза кончилась, задание берётся снова.
    """
    job = await make_job(db_session)
    job_id = job.id
    factory = shared_session_factory(db_session)
    monkeypatch.setattr(jobs_service, "_paused_until", {})
    caplog.set_level(logging.ERROR)

    async def fail(*args: Any, **kwargs: Any) -> ReconcileResult:
        raise BoomError(SECRET)

    async def lost_commit(self: AsyncSession) -> None:
        raise LostCommitError()

    monkeypatch.setattr(jobs_service, "reconcile_event", fail)
    with pytest.MonkeyPatch.context() as broken_commit:
        broken_commit.setattr(AsyncSession, "commit", lost_commit)

        assert await process_next(factory) is None  # тик пропущен: записать ошибку не удалось
        stored = await _fresh_job(db_session, job_id)
        assert (stored.status, stored.attempts, stored.last_error) == (
            JobStatus.PENDING,
            0,
            None,
        )

        # пауза в памяти: следующие опросы задание не берут
        assert await process_next(factory) is None

    # пауза кончилась: задание снова берётся, и теперь регистрация ошибки проходит
    real_monotonic = time.monotonic
    monkeypatch.setattr(
        jobs_service,
        "time",
        SimpleNamespace(monotonic=lambda: real_monotonic() + 60, perf_counter=time.perf_counter),
    )
    assert await process_next(factory) == JobOutcome.RETRY
    assert (await _fresh_job(db_session, job_id)).attempts == 1

    (record,) = [
        r for r in caplog.records if r.name == jobs_service.__name__ and r.levelno == logging.ERROR
    ]
    assert "LostCommitError" in record.getMessage()
    assert SECRET not in record.getMessage()  # и в traceback не попадает: только кадры стека
    assert context.job_id.get() is None


async def test_pause_after_double_failure_expires_with_retry_delay(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Пауза в памяти после двойного сбоя — `retry_delay(0)`, как у обычного повтора в БД."""
    job = await make_job(db_session)
    job_id = job.id
    factory = shared_session_factory(db_session)
    monkeypatch.setattr(jobs_service, "_paused_until", {})

    async def fail(*args: Any, **kwargs: Any) -> ReconcileResult:
        raise BoomError(SECRET)

    async def lost_commit(self: AsyncSession) -> None:
        raise LostCommitError()

    def shifted_time(shift: float) -> SimpleNamespace:
        real = time.monotonic
        return SimpleNamespace(monotonic=lambda: real() + shift, perf_counter=time.perf_counter)

    monkeypatch.setattr(jobs_service, "reconcile_event", fail)
    with pytest.MonkeyPatch.context() as broken_commit:
        broken_commit.setattr(AsyncSession, "commit", lost_commit)
        assert await process_next(factory) is None

        # чуть меньше паузы — задание ещё не берётся
        monkeypatch.setattr(jobs_service, "time", shifted_time(retry_delay(0).total_seconds() - 1))
        assert await process_next(factory) is None

        # чуть больше — уже берётся
        monkeypatch.setattr(jobs_service, "time", shifted_time(retry_delay(0).total_seconds() + 1))
        assert await process_next(factory) is None  # commit снова сломан, но задание взято

    assert (await _fresh_job(db_session, job_id)).attempts == 0  # регистрация всё ещё не удалась
