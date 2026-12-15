"""Экран поездки без трансфера: такси и поиск."""

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Event
from tests.api.applications.helpers import (
    apply,
)
from tests.api.conftest import USER_TELEGRAM_ID
from tests.api.my_trip.helpers import (
    get_trip,
)

# ---------------------------------------------------------------- без трансфера


async def test_member_without_application(api_client: AsyncClient, event: Event) -> None:
    response = await get_trip(api_client, event.id)

    assert response.status_code == 200
    data = response.json()
    assert data["application"] is None
    assert data["transfer"] is None
    assert data["event"]["is_participant"] is True
    assert data["event"]["is_admin"] is False
    # pickup_point не задан — посадка в месте сбора
    assert data["taxi"] == {
        "from": {"address": "Терминал D", "lat": 55.97, "lon": 37.41},
        "to": {"address": "Отель", "lat": 55.75, "lon": 37.62},
        "yandex_go_url": None,
    }


async def test_taxi_uses_pickup_point(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    event.pickup_point = {"address": "Парковка P1", "lat": None, "lon": None}
    await db_session.flush()

    data = (await get_trip(api_client, event.id)).json()

    assert data["taxi"]["from"]["address"] == "Парковка P1"
    assert data["taxi"]["to"]["address"] == "Отель"


async def test_searching_has_no_transfer(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    await apply(api_client, db_session, event, USER_TELEGRAM_ID)

    data = (await get_trip(api_client, event.id)).json()

    assert data["application"]["status"] == "searching"
    assert data["transfer"] is None
    assert data["taxi"]["yandex_go_url"] is None
