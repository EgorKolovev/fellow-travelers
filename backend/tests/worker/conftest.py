"""Общие фикстуры тестов."""

import pytest

import app.worker as worker
from tests.worker.helpers import SESSION_FACTORY, QueuePolls


@pytest.fixture(autouse=True)
def fake_session_factory(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(worker, "get_session_factory", lambda: SESSION_FACTORY)


@pytest.fixture(autouse=True)
def queue_polls(monkeypatch: pytest.MonkeyPatch) -> QueuePolls:
    polls = QueuePolls()
    monkeypatch.setattr(worker, "observe_queue", polls)
    return polls
