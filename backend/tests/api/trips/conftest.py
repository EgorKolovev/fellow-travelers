"""Общие фикстуры тестов."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Event, User
from tests.factories import (
    make_event,
)


@pytest.fixture
async def event(db_session: AsyncSession, user: User) -> Event:
    return await make_event(db_session, admin_id=user.id)
