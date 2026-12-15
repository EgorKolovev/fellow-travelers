"""Общие фикстуры тестов."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Event, User
from tests.api.applications.helpers import (
    join,
)
from tests.factories import (
    make_event,
    make_membership,
)


@pytest.fixture
async def event(db_session: AsyncSession, user: User) -> Event:
    """Группа с чужим админом; `user` (telegram 42) — её участник."""
    created = await make_event(db_session)
    await make_membership(db_session, event_id=created.id, user_id=user.id)
    return created


@pytest.fixture
async def p2(db_session: AsyncSession, event: Event) -> User:
    return await join(db_session, event, 101)


@pytest.fixture
async def p3(db_session: AsyncSession, event: Event) -> User:
    return await join(db_session, event, 102)


@pytest.fixture
async def admin_event(db_session: AsyncSession, user: User) -> Event:
    """Группа, где `user` — админ."""
    return await make_event(db_session, admin_id=user.id)
