"""Общие константы и хелперы тестов."""

import asyncio
from typing import Any

import pytest
from prometheus_client import REGISTRY

import app.worker as worker
from app.services.jobs import JobOutcome

TIMEOUT = 5.0
SESSION_FACTORY = object()


class Script:
    """Подмена `process_next`: отдаёт заготовленные результаты, исключения пропускает как есть."""

    def __init__(
        self, *results: JobOutcome | Exception | None, then: JobOutcome | Exception | None = None
    ):
        self._results = list(results)
        self._then = then
        self.calls = 0
        self.seen_factories: list[object] = []
        self.on_call: asyncio.Event = asyncio.Event()

    async def __call__(self, session_factory: Any) -> JobOutcome | None:
        self.calls += 1
        self.seen_factories.append(session_factory)
        self.on_call.set()
        result = self._results.pop(0) if self._results else self._then
        if isinstance(result, Exception):
            raise result
        return result


class QueuePolls:
    """Подмена `observe_queue`: считает опросы; `error` заставляет его падать, как БД без связи."""

    def __init__(self) -> None:
        self.calls = 0
        self.error: Exception | None = None

    async def __call__(self, session_factory: Any) -> None:
        self.calls += 1
        if self.error is not None:
            raise self.error


def last_poll() -> float:
    return REGISTRY.get_sample_value("ft_worker_last_poll_timestamp_seconds") or 0.0


def install(monkeypatch: pytest.MonkeyPatch, script: Script) -> None:
    monkeypatch.setattr(worker, "process_next", script)
