"""GET /events/{id}/trips: список рейсов и права доступа."""

from datetime import UTC, datetime

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Event, User
from tests.api.conftest import auth_headers
from tests.api.trips.helpers import (
    OTHER_TELEGRAM_ID,
)
from tests.factories import (
    make_event,
    make_membership,
    make_trip,
)
from tests.helpers.contract import assert_contract

# ---------------------------------------------------------------- GET list


async def test_list_trips_for_member_sorted(
    api_client: AsyncClient, db_session: AsyncSession, user: User, other_user: User
) -> None:
    event = await make_event(db_session, admin_id=user.id)
    await make_membership(db_session, event_id=event.id, user_id=other_user.id)
    late = datetime(2026, 11, 12, 9, 0, tzinfo=UTC)
    early = datetime(2026, 11, 12, 5, 0, tzinfo=UTC)
    departure = datetime(2026, 11, 12, 1, 0, tzinfo=UTC)
    for number, arrival in (("SU9", late), ("SU2", early), ("SU1", early)):
        await make_trip(
            db_session,
            event_id=event.id,
            number=number,
            scheduled_departure=departure,
            scheduled_arrival=arrival,
        )
    await make_trip(db_session)  # рейс чужой группы

    response = await api_client.get(
        f"/events/{event.id}/trips", headers=auth_headers(OTHER_TELEGRAM_ID)
    )

    assert response.status_code == 200
    assert_contract(response, "GET", "/events/{event_id}/trips")
    assert [t["number"] for t in response.json()] == ["SU1", "SU2", "SU9"]
    first = response.json()[0]
    assert first["departure_location"]["code"] == "SVX"
    assert first["scheduled_departure"] == "2026-11-12T06:00:00+05:00"
    assert first["scheduled_arrival"] == "2026-11-12T08:00:00+03:00"


async def test_list_trips_for_admin_empty(api_client: AsyncClient, event: Event) -> None:
    response = await api_client.get(f"/events/{event.id}/trips", headers=auth_headers())

    assert response.status_code == 200
    assert_contract(response, "GET", "/events/{event_id}/trips")
    assert response.json() == []


async def test_list_trips_for_stranger_is_404(
    api_client: AsyncClient, other_user: User, event: Event
) -> None:
    response = await api_client.get(
        f"/events/{event.id}/trips", headers=auth_headers(OTHER_TELEGRAM_ID)
    )

    assert response.status_code == 404
    assert_contract(response, "GET", "/events/{event_id}/trips")
