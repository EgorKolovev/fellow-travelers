"""Цикл воркера: остановка, паузы, ошибки и невалидный токен бота."""

import asyncio
import logging
from typing import Any

import pytest
from aiogram.utils.token import TokenValidationError

import app.worker as worker
from app.services.jobs import JobOutcome
from tests.worker.helpers import (
    SESSION_FACTORY,
    TIMEOUT,
    Script,
    install,
)


async def test_run_exits_at_once_when_stop_is_already_set(monkeypatch: pytest.MonkeyPatch) -> None:
    script = Script()
    install(monkeypatch, script)
    stop = asyncio.Event()
    stop.set()

    await asyncio.wait_for(worker.run(stop, poll_interval=60), TIMEOUT)

    assert script.calls == 0


async def test_stop_interrupts_the_wait_between_polls(monkeypatch: pytest.MonkeyPatch) -> None:
    script = Script(then=None)
    install(monkeypatch, script)
    stop = asyncio.Event()
    task = asyncio.ensure_future(worker.run(stop, poll_interval=60))

    await asyncio.wait_for(script.on_call.wait(), TIMEOUT)
    assert not task.done()  # после пустого опроса воркер ждёт, а не крутится
    stop.set()
    await asyncio.wait_for(task, TIMEOUT)

    assert script.calls == 1
    assert script.seen_factories == [SESSION_FACTORY]


async def test_run_drains_the_queue_before_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    script = Script(JobOutcome.DONE, JobOutcome.RETRY, JobOutcome.FAILED, None)
    install(monkeypatch, script)
    stop = asyncio.Event()
    task = asyncio.ensure_future(worker.run(stop, poll_interval=60))

    for _ in range(200):
        if script.calls >= 4:
            break
        await asyncio.sleep(0.01)
    stop.set()
    await asyncio.wait_for(task, TIMEOUT)

    # три задания подряд без пауз, пустой опрос — и ожидание до stop
    assert script.calls == 4


async def test_run_polls_again_after_the_interval(monkeypatch: pytest.MonkeyPatch) -> None:
    script = Script(then=None)
    install(monkeypatch, script)
    stop = asyncio.Event()
    task = asyncio.ensure_future(worker.run(stop, poll_interval=0.01))

    for _ in range(300):
        if script.calls >= 3:
            break
        await asyncio.sleep(0.01)
    stop.set()
    await asyncio.wait_for(task, TIMEOUT)

    assert script.calls >= 3


async def test_run_finishes_the_current_job_and_does_not_take_next_after_stop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stop = asyncio.Event()
    calls = 0

    async def process(session_factory: Any) -> JobOutcome | None:
        nonlocal calls
        calls += 1
        stop.set()  # SIGTERM пришёл посреди задания
        await asyncio.sleep(0.01)
        return JobOutcome.DONE  # задание дошло до конца, а в очереди есть следующее

    monkeypatch.setattr(worker, "process_next", process)

    await asyncio.wait_for(worker.run(stop, poll_interval=60), TIMEOUT)

    assert calls == 1


async def test_run_survives_loop_error_logs_it_and_continues(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    script = Script(ConnectionRefusedError("db is down"), then=None)
    install(monkeypatch, script)
    caplog.set_level(logging.ERROR)
    stop = asyncio.Event()
    task = asyncio.ensure_future(worker.run(stop, poll_interval=0.01))

    for _ in range(300):
        if script.calls >= 3:
            break
        await asyncio.sleep(0.01)
    assert not task.done()  # ошибка цикла не завершила воркер
    stop.set()
    await asyncio.wait_for(task, TIMEOUT)

    assert script.calls >= 3
    (record,) = [r for r in caplog.records if r.name == worker.__name__]
    assert record.levelno == logging.ERROR
    assert record.exc_info is not None
    assert record.exc_info[0] is ConnectionRefusedError


async def test_run_pauses_after_error_instead_of_spinning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    script = Script(then=RuntimeError("always"))
    install(monkeypatch, script)
    stop = asyncio.Event()
    task = asyncio.ensure_future(worker.run(stop, poll_interval=0.2))

    await asyncio.sleep(0.5)
    stop.set()
    await asyncio.wait_for(task, TIMEOUT)

    assert 1 <= script.calls <= 4  # с паузой 0,2 с за 0,5 с не больше нескольких попыток


async def test_invalid_bot_token_disables_notifications_and_worker_continues(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Невалидный BOT_TOKEN — один WARNING, рассылка выключается, цикл продолжает работу."""
    calls = 0

    async def process(session_factory: Any) -> None:
        nonlocal calls
        calls += 1

    async def pending(session_factory: Any) -> bool:
        return True

    def invalid_bot() -> Any:
        raise TokenValidationError("bad token")

    async def retention(session_factory: Any) -> int:
        return 0

    monkeypatch.setattr(worker, "process_next", process)
    monkeypatch.setattr(worker, "has_pending_notification", pending)
    monkeypatch.setattr(worker, "build_bot", invalid_bot)
    monkeypatch.setattr(worker, "_delete_expired", retention)
    caplog.set_level(logging.WARNING)
    stop = asyncio.Event()
    task = asyncio.ensure_future(
        worker.run(stop, poll_interval=0.01, provider_factory=lambda: None)
    )

    for _ in range(300):
        warnings = [r for r in caplog.records if r.name == worker.__name__]
        if calls >= 3 and warnings:
            break
        await asyncio.sleep(0.01)
    stop.set()
    await asyncio.wait_for(task, TIMEOUT)

    assert calls >= 3
    (record,) = [r for r in caplog.records if r.name == worker.__name__]
    assert record.levelno == logging.WARNING
    assert "BOT_TOKEN" in record.getMessage()
    assert "рассылка уведомлений отключена" in record.getMessage()
