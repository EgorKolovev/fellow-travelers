"""Подключение опроса рейсов в цикл воркера."""

import asyncio

import pytest

import app.worker as worker
from tests.services.trip_polling.helpers import (
    TIMEOUT,
    _StubProvider,
)

# ---------------------------------------------------------------- подключение в run


def _install_empty_queues(monkeypatch: pytest.MonkeyPatch) -> object:
    """Очереди пусты и БД не нужна: снимок, задания и уведомления подменены."""

    async def no_snapshot(session_factory: object) -> None:
        return None

    async def no_jobs(session_factory: object) -> None:
        return None

    async def no_notifications(session_factory: object) -> bool:
        return False

    factory = object()
    monkeypatch.setattr(worker, "get_session_factory", lambda: factory)
    monkeypatch.setattr(worker, "observe_queue", no_snapshot)
    monkeypatch.setattr(worker, "process_next", no_jobs)
    monkeypatch.setattr(worker, "has_pending_notification", no_notifications)
    return factory


async def test_worker_scans_trips_on_first_pass(monkeypatch: pytest.MonkeyPatch) -> None:
    factory = _install_empty_queues(monkeypatch)
    provider = _StubProvider()
    scanned = asyncio.Event()
    seen: list[tuple[object, _StubProvider]] = []

    async def fake_poll(session_factory: object, provider_arg: _StubProvider) -> int:
        seen.append((session_factory, provider_arg))
        scanned.set()
        return 0

    monkeypatch.setattr(worker, "poll_due_trips", fake_poll)
    stop = asyncio.Event()
    task = asyncio.ensure_future(
        worker.run(stop, poll_interval=60, provider_factory=lambda: provider)
    )

    await asyncio.wait_for(scanned.wait(), TIMEOUT)
    stop.set()
    await asyncio.wait_for(task, TIMEOUT)

    assert seen == [(factory, provider)]


async def test_worker_without_key_does_not_scan(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_empty_queues(monkeypatch)
    factories: list[bool] = []
    polls: list[object] = []

    def factory() -> None:
        factories.append(True)
        return None

    async def fake_poll(session_factory: object, provider_arg: object) -> int:
        polls.append((session_factory, provider_arg))
        return 0

    monkeypatch.setattr(worker, "poll_due_trips", fake_poll)
    stop = asyncio.Event()
    task = asyncio.ensure_future(worker.run(stop, poll_interval=0.01, provider_factory=factory))

    await asyncio.sleep(0.1)
    stop.set()
    await asyncio.wait_for(task, TIMEOUT)

    assert factories == [True]  # фабрика вызвана один раз при старте
    assert polls == []
