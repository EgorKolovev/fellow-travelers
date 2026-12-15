"""Общие фикстуры тестов."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Event,
    Location,
    LocationKind,
    User,
)
from tests.factories import get_location, make_event


@pytest.fixture
async def event(db_session: AsyncSession, user: User) -> Event:
    return await make_event(db_session, admin_id=user.id)


@pytest.fixture
async def flight_locations(db_session: AsyncSession) -> tuple[Location, Location]:
    return (
        await get_location(db_session, "SVX"),
        await get_location(db_session, "SVO"),
    )


@pytest.fixture
async def train_locations(db_session: AsyncSession) -> tuple[Location, Location]:
    return (
        await get_location(db_session, "MOW-LEN", LocationKind.STATION),
        await get_location(db_session, "SPB-MOS", LocationKind.STATION),
    )
