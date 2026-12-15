"""Обработка SIGTERM и SIGINT в воркере."""

import asyncio
import os
import signal
import sys

import pytest

import app.worker.__main__ as worker_main
from tests.worker.helpers import (
    TIMEOUT,
)


# Windows: os.kill(pid, SIGTERM) — это TerminateProcess: убивает pytest, сигнал не доставляется.
@pytest.mark.skipif(sys.platform == "win32", reason="os.kill SIGTERM работает только на POSIX")
@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGINT])
async def test_signals_only_set_the_stop_event(sig: signal.Signals) -> None:
    loop = asyncio.get_running_loop()
    stop = asyncio.Event()
    worker_main._stop_on_signals(loop, stop)
    try:
        os.kill(os.getpid(), sig)
        await asyncio.wait_for(stop.wait(), TIMEOUT)
    finally:
        for registered in (signal.SIGTERM, signal.SIGINT):
            loop.remove_signal_handler(registered)

    assert stop.is_set()
