"""Общие фикстуры тестов."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Event, User
from tests.api.application_edits.helpers import (
    ADMIN_TELEGRAM_ID,
    MATE_TELEGRAM_ID,
    THIRD_TELEGRAM_ID,
)
from tests.api.applications.helpers import (
    join,
)
from tests.factories import make_event, make_membership, make_user


@pytest.fixture
async def event(db_session: AsyncSession, user: User) -> Event:
    """Группа с чужим админом; `user` (telegram 42, с телефоном) — её участник."""
    created = await make_event(db_session)
    await make_membership(db_session, event_id=created.id, user_id=user.id)
    return created


@pytest.fixture
async def p2(db_session: AsyncSession, event: Event) -> User:
    return await join(db_session, event, MATE_TELEGRAM_ID)


@pytest.fixture
async def p3(db_session: AsyncSession, event: Event) -> User:
    return await join(db_session, event, THIRD_TELEGRAM_ID)


@pytest.fixture
async def admin(db_session: AsyncSession) -> User:
    return await make_user(db_session, telegram_id=ADMIN_TELEGRAM_ID, phone="+79990000500")
