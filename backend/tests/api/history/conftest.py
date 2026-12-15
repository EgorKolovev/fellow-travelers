"""Общие фикстуры тестов."""

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Event, User
from tests.api.applications.helpers import act, apply, join
from tests.api.conftest import USER_TELEGRAM_ID
from tests.api.history.helpers import ADMIN_TELEGRAM_ID, MATE_TELEGRAM_ID, Group
from tests.api.trips.helpers import patch_trip
from tests.factories import make_event, make_membership, make_trip, make_user


@pytest.fixture
async def admin(db_session: AsyncSession) -> User:
    return await make_user(
        db_session, telegram_id=ADMIN_TELEGRAM_ID, first_name="Ivan", phone="+79990000500"
    )


@pytest.fixture
async def event(db_session: AsyncSession, admin: User) -> Event:
    return await make_event(db_session, admin_id=admin.id)


@pytest.fixture
async def member(db_session: AsyncSession, event: Event, user: User) -> User:
    """`user` (telegram 42) — участник группы без прав админа."""
    await make_membership(db_session, event_id=event.id, user_id=user.id)
    return user


@pytest.fixture
async def mate(db_session: AsyncSession, event: Event) -> User:
    return await join(db_session, event, MATE_TELEGRAM_ID)


@pytest.fixture
async def group(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, member: User, mate: User
) -> Group:
    """Семь записей: две заявки, пара, выход одного через go-solo, расформирование, правка рейса."""
    await apply(api_client, db_session, event, MATE_TELEGRAM_ID)
    await apply(api_client, db_session, event, USER_TELEGRAM_ID, minutes=5)
    await act(api_client, db_session, event, "go-solo")
    trip = await make_trip(db_session, event_id=event.id)
    response = await patch_trip(
        api_client, trip.id, {"estimated_arrival": "2026-11-12T09:15:00"}, ADMIN_TELEGRAM_ID
    )
    assert response.status_code == 200
    # initData перезаписывает имя и username при каждом запросе: задаём свои после действий
    member.first_name, member.last_name = "Anna", "Smirnova"
    member.username = "anna_login"
    mate.first_name, mate.last_name = "Boris", None
    mate.username = "boris_login"
    await db_session.flush()
    return Group(member=member, mate=mate, trip_id=trip.id)
