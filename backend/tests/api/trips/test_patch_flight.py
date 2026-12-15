"""PATCH /trips/{id}: правка авиарейса и пересчёт времени."""

from datetime import UTC, datetime

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Event, TripSource
from tests.api.trips.helpers import (
    MISSING_ID,
    fields,
    patch_trip,
)
from tests.factories import (
    get_location,
    make_trip,
)

# ---------------------------------------------------------------- PATCH


async def test_patch_single_field(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    trip = await make_trip(db_session, event_id=event.id, source=TripSource.PROVIDER)
    before = trip.scheduled_arrival

    response = await patch_trip(api_client, trip.id, {"number": "dp 55"})

    assert response.status_code == 200
    body = response.json()
    assert body["number"] == "DP55"
    assert body["source"] == "manual"
    assert datetime.fromisoformat(body["scheduled_arrival"]) == before


async def test_patch_estimated_arrival_set_and_reset(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    trip = await make_trip(db_session, event_id=event.id)

    set_response = await patch_trip(
        api_client, trip.id, {"estimated_arrival": "2026-11-12T09:15:00"}
    )

    assert set_response.status_code == 200
    body = set_response.json()
    assert body["estimated_arrival"] == "2026-11-12T09:15:00+03:00"
    assert body["effective_arrival"] == "2026-11-12T09:15:00+03:00"
    assert body["scheduled_arrival"] == "2026-11-12T08:05:00+03:00"

    reset_response = await patch_trip(api_client, trip.id, {"estimated_arrival": None})

    assert reset_response.status_code == 200
    body = reset_response.json()
    assert body["estimated_arrival"] is None
    assert body["effective_arrival"] == "2026-11-12T08:05:00+03:00"


@pytest.mark.parametrize(
    "field",
    [
        "number",
        "departure_location_id",
        "arrival_location_id",
        "scheduled_departure",
        "scheduled_arrival",
    ],
)
async def test_patch_null_only_allowed_for_estimated_arrival(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, field: str
) -> None:
    trip = await make_trip(db_session, event_id=event.id)

    response = await patch_trip(api_client, trip.id, {field: None})

    assert response.status_code == 422
    assert field in fields(response)


async def test_patch_breaking_time_order(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    trip = await make_trip(db_session, event_id=event.id)

    response = await patch_trip(api_client, trip.id, {"scheduled_departure": "2026-11-12T20:00:00"})

    assert response.status_code == 422
    assert fields(response) == {"scheduled_arrival": "Прилёт должен быть позже вылета"}


async def test_patch_change_arrival_airport_with_naive_time(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    trip = await make_trip(db_session, event_id=event.id)  # SVX -> SVO
    kgd = await get_location(db_session, "KGD")

    response = await patch_trip(
        api_client,
        trip.id,
        {"arrival_location_id": str(kgd.id), "scheduled_arrival": "2026-11-12T09:00:00"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["arrival_location"]["code"] == "KGD"
    # Калининград — UTC+2
    assert body["scheduled_arrival"] == "2026-11-12T09:00:00+02:00"
    assert body["scheduled_departure"] == "2026-11-12T07:30:00+05:00"


async def test_patch_change_airport_without_time_keeps_moment(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    trip = await make_trip(db_session, event_id=event.id)  # прилёт 05:05 UTC
    kgd = await get_location(db_session, "KGD")

    response = await patch_trip(api_client, trip.id, {"arrival_location_id": str(kgd.id)})

    assert response.status_code == 200
    body = response.json()
    assert body["scheduled_arrival"] == "2026-11-12T07:05:00+02:00"
    assert datetime.fromisoformat(body["scheduled_arrival"]) == datetime(
        2026, 11, 12, 5, 5, tzinfo=UTC
    )


async def test_patch_unknown_and_same_airport(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    trip = await make_trip(db_session, event_id=event.id)

    unknown = await patch_trip(api_client, trip.id, {"departure_location_id": MISSING_ID})
    assert unknown.status_code == 422
    assert fields(unknown) == {"departure_location_id": "Аэропорт не найден"}

    same = await patch_trip(
        api_client, trip.id, {"departure_location_id": str(trip.arrival_location_id)}
    )
    assert same.status_code == 422
    assert list(fields(same)) == ["arrival_location_id"]


async def test_patch_duplicate(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    first = await make_trip(db_session, event_id=event.id, number="SU1")
    second = await make_trip(db_session, event_id=event.id, number="SU2")

    response = await patch_trip(api_client, second.id, {"number": first.number})

    assert response.status_code == 422
    assert fields(response) == {"number": "Такой рейс уже добавлен"}
