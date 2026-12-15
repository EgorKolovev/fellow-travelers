"""Общие фикстуры тестов."""

from collections.abc import Iterator

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Event,
)
from app.services import trips_provider
from app.services.trips_provider import reset_poll_budget
from tests.factories import make_event


@pytest.fixture(autouse=True)
def reset_poll_state() -> Iterator[None]:
    """Бэкофф и бюджет опроса — память процесса: тест начинается и кончается без чужих пауз."""
    trips_provider._poll_backoff_until.clear()
    trips_provider._poll_backoff_failures.clear()
    reset_poll_budget()
    yield
    trips_provider._poll_backoff_until.clear()
    trips_provider._poll_backoff_failures.clear()
    reset_poll_budget()


@pytest.fixture
async def event(db_session: AsyncSession) -> Event:
    return await make_event(db_session)
