"""Общие фикстуры тестов."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Event,
    User,
)
from tests.api.admin.helpers import ADMIN_TELEGRAM_ID
from tests.factories import (
    make_event,
    make_user,
)


@pytest.fixture
async def admin(db_session: AsyncSession) -> User:
    return await make_user(db_session, telegram_id=ADMIN_TELEGRAM_ID, first_name="Ivan")


@pytest.fixture
async def event(db_session: AsyncSession, admin: User) -> Event:
    return await make_event(db_session, admin_id=admin.id)
