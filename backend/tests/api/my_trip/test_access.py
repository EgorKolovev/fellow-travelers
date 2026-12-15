"""Доступ к экрану поездки GET /my-trip."""

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Event, User
from tests.api.my_trip.helpers import (
    MISSING_ID,
    TRIP_PATH,
    get_trip,
)
from tests.helpers.contract import assert_contract

# ---------------------------------------------------------------- доступ


async def test_requires_auth(api_client: AsyncClient) -> None:
    response = await api_client.get(f"/events/{MISSING_ID}/my-trip")

    assert response.status_code == 401
    assert_contract(response, "GET", TRIP_PATH)


async def test_stranger_gets_404(api_client: AsyncClient, event: Event, other_user: User) -> None:
    response = await get_trip(api_client, event.id, 43)

    assert response.status_code == 404


async def test_unknown_event_gets_404(api_client: AsyncClient, user: User) -> None:
    assert (await get_trip(api_client, MISSING_ID)).status_code == 404


async def test_admin_without_participation(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    admin = await db_session.get(User, event.admin_id)
    assert admin is not None

    response = await get_trip(api_client, event.id, admin.telegram_id)

    assert response.status_code == 200
    data = response.json()
    assert data["application"] is None
    assert data["transfer"] is None
    assert data["event"]["is_admin"] is True
    assert data["event"]["is_participant"] is False
