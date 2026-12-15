"""DELETE /trips/{id}: удаление рейса и ограничения."""

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Event, Trip, User
from tests.api.trips.helpers import (
    OTHER_TELEGRAM_ID,
    delete_trip,
)
from tests.factories import (
    make_application,
    make_membership,
    make_trip,
)

# ---------------------------------------------------------------- DELETE


async def test_delete_trip(api_client: AsyncClient, db_session: AsyncSession, event: Event) -> None:
    trip = await make_trip(db_session, event_id=event.id)
    trip_id = trip.id

    response = await delete_trip(api_client, trip_id)

    assert response.status_code == 204
    assert await db_session.get(Trip, trip_id, populate_existing=True) is None


async def test_delete_trip_with_application_is_409(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    trip = await make_trip(db_session, event_id=event.id)
    await make_application(db_session, event_id=event.id, trip_id=trip.id)

    response = await delete_trip(api_client, trip.id)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "TRIP_IN_USE"
    assert await db_session.get(Trip, trip.id) is not None


async def test_delete_trip_foreign_key_race_is_409(
    api_client: AsyncClient,
    db_session: AsyncSession,
    event: Event,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    trip = await make_trip(db_session, event_id=event.id)
    await make_application(db_session, event_id=event.id, trip_id=trip.id)

    async def no_application_found(*args: Any, **kwargs: Any) -> bool:
        return False

    monkeypatch.setattr(db_session, "scalar", no_application_found)
    response = await delete_trip(api_client, trip.id)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "TRIP_IN_USE"


async def test_delete_trip_by_member_and_stranger(
    api_client: AsyncClient, db_session: AsyncSession, other_user: User, event: Event
) -> None:
    trip = await make_trip(db_session, event_id=event.id)

    assert (await delete_trip(api_client, trip.id, OTHER_TELEGRAM_ID)).status_code == 404

    await make_membership(db_session, event_id=event.id, user_id=other_user.id)
    assert (await delete_trip(api_client, trip.id, OTHER_TELEGRAM_ID)).status_code == 403
    assert await db_session.get(Trip, trip.id) is not None
