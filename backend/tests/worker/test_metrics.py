"""Метрики цикла воркера и снимок очереди."""

import asyncio
import time
from typing import Any

import pytest

import app.worker as worker
from app.observability import metrics
from app.services.jobs import JobOutcome
from tests.worker.helpers import (
    TIMEOUT,
    QueuePolls,
    Script,
    install,
    last_poll,
)

# ---------------------------------------------------------------- метрики цикла


async def test_each_poll_snapshots_queue_and_stamps_last_poll(
    monkeypatch: pytest.MonkeyPatch, queue_polls: QueuePolls
) -> None:
    script = Script(then=None)
    install(monkeypatch, script)
    started = time.time()
    stop = asyncio.Event()
    task = asyncio.ensure_future(worker.run(stop, poll_interval=0.01))

    for _ in range(300):
        if script.calls >= 3:
            break
        await asyncio.sleep(0.01)
    stop.set()
    await asyncio.wait_for(task, TIMEOUT)

    assert queue_polls.calls >= 3  # снимок очереди на каждом опросе
    assert started <= last_poll() <= time.time()


async def test_queue_snapshot_comes_before_taking_jobs(monkeypatch: pytest.MonkeyPatch) -> None:
    order: list[str] = []

    async def snapshot(session_factory: Any) -> None:
        order.append("snapshot")

    async def process(session_factory: Any) -> JobOutcome | None:
        order.append("job")
        return None

    monkeypatch.setattr(worker, "observe_queue", snapshot)
    monkeypatch.setattr(worker, "process_next", process)
    stop = asyncio.Event()
    task = asyncio.ensure_future(worker.run(stop, poll_interval=60))
    for _ in range(200):
        if len(order) >= 2:
            break
        await asyncio.sleep(0.01)
    stop.set()
    await asyncio.wait_for(task, TIMEOUT)

    assert order == ["snapshot", "job"]


async def test_last_poll_is_not_stamped_while_database_is_unreachable(
    monkeypatch: pytest.MonkeyPatch, queue_polls: QueuePolls
) -> None:
    script = Script(then=None)
    install(monkeypatch, script)
    queue_polls.error = ConnectionRefusedError("db is down")
    metrics.worker_last_poll_timestamp_seconds.set(0)
    stop = asyncio.Event()
    task = asyncio.ensure_future(worker.run(stop, poll_interval=0.01))

    for _ in range(300):
        if queue_polls.calls >= 3:
            break
        await asyncio.sleep(0.01)
    stop.set()
    await asyncio.wait_for(task, TIMEOUT)

    assert queue_polls.calls >= 3
    assert last_poll() == 0  # цикл жив, но БД не видит: healthcheck должен покраснеть
    assert script.calls == 0
