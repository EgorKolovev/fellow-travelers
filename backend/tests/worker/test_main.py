"""Точка входа воркера: метрики, run и очистка."""

import asyncio

import pytest

import app.worker.__main__ as worker_main
from app.config import get_settings


async def test_main_starts_metrics_server_runs_worker_and_cleans_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []

    class FakeServer:
        def shutdown(self) -> None:
            events.append("server shutdown")

    def start_http_server(port: int) -> tuple[FakeServer, object]:
        events.append(f"server start {port}")
        return FakeServer(), object()

    async def fake_run(stop: asyncio.Event) -> None:
        events.append("run")

    async def fake_dispose() -> None:
        events.append("dispose")

    monkeypatch.setattr(worker_main, "start_http_server", start_http_server)
    monkeypatch.setattr(worker_main, "run", fake_run)
    monkeypatch.setattr(worker_main, "dispose_engine", fake_dispose)
    monkeypatch.setattr(worker_main, "configure_logging", lambda level: None)
    monkeypatch.setattr(worker_main, "_stop_on_signals", lambda loop, stop: None)

    await worker_main.main()

    port = get_settings().worker_metrics_port
    assert events == [f"server start {port}", "run", "server shutdown", "dispose"]
