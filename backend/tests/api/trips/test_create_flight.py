"""POST /events/{id}/trips: создание ручного авиарейса."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Event, Trip, User
from tests.api.trips.helpers import (
    MISSING_ID,
    fields,
    post_trip,
    trip_payload,
)
from tests.factories import (
    get_location,
    make_event,
)

# ---------------------------------------------------------------- POST


async def test_create_trip_naive_times_are_airport_local(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    response = await post_trip(api_client, event.id, await trip_payload(db_session))

    assert response.status_code == 201
    body = response.json()
    assert body["number"] == "SU1234"
    assert body["mode"] == "flight"
    assert body["event_id"] == str(event.id)
    assert body["scheduled_departure"] == "2026-11-12T07:30:00+07:00"
    assert body["scheduled_arrival"] == "2026-11-12T10:05:00+03:00"
    assert body["estimated_arrival"] is None
    assert body["effective_arrival"] == body["scheduled_arrival"]
    assert body["status"] == "scheduled"
    assert body["source"] == "manual"
    assert body["departure_location"]["code"] == "OVB"
    assert body["arrival_location"]["code"] == "SVO"
    assert datetime.fromisoformat(body["updated_at"]).utcoffset() == timedelta(0)
    stored = (
        await db_session.execute(select(Trip).where(Trip.id == uuid.UUID(body["id"])))
    ).scalar_one()
    assert stored.scheduled_departure == datetime(2026, 11, 12, 0, 30, tzinfo=UTC)
    assert stored.scheduled_arrival == datetime(2026, 11, 12, 7, 5, tzinfo=UTC)


async def test_create_trip_with_explicit_offsets(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    payload = await trip_payload(
        db_session,
        scheduled_departure="2026-11-12T00:30:00Z",
        scheduled_arrival="2026-11-12T10:05:00+03:00",
    )

    response = await post_trip(api_client, event.id, payload)

    assert response.status_code == 201
    body = response.json()
    assert body["scheduled_departure"] == "2026-11-12T07:30:00+07:00"
    assert body["scheduled_arrival"] == "2026-11-12T10:05:00+03:00"


async def test_create_trip_across_midnight(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    payload = await trip_payload(
        db_session,
        scheduled_departure="2026-11-12T22:00:00",
        scheduled_arrival="2026-11-13T00:40:00",
    )

    response = await post_trip(api_client, event.id, payload)

    assert response.status_code == 201
    body = response.json()
    assert body["scheduled_departure"] == "2026-11-12T22:00:00+07:00"
    assert body["scheduled_arrival"] == "2026-11-13T00:40:00+03:00"


@pytest.mark.parametrize(
    ("number", "expected"),
    [("su 1234", "SU1234"), (" Su1234 ", "SU1234"), ("s7 12", "S712"), ("U6123", "U6123")],
)
async def test_create_trip_normalizes_number(
    api_client: AsyncClient,
    db_session: AsyncSession,
    event: Event,
    number: str,
    expected: str,
) -> None:
    response = await post_trip(api_client, event.id, await trip_payload(db_session, number=number))

    assert response.status_code == 201
    assert response.json()["number"] == expected


@pytest.mark.parametrize("number", ["S", "SU", "SU1234567", "SU  1234", "SU-1234", "123456789", ""])
async def test_create_trip_invalid_number(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, number: str
) -> None:
    response = await post_trip(api_client, event.id, await trip_payload(db_session, number=number))

    assert response.status_code == 422
    assert "number" in fields(response)


async def test_create_trip_unknown_location(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    payload = await trip_payload(
        db_session, departure_location_id=MISSING_ID, arrival_location_id=MISSING_ID
    )

    response = await post_trip(api_client, event.id, payload)

    assert response.status_code == 422
    assert fields(response) == {
        "departure_location_id": "Аэропорт не найден",
        "arrival_location_id": "Аэропорт не найден",
    }


async def test_create_trip_unknown_arrival_only(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    payload = await trip_payload(db_session, arrival_location_id=MISSING_ID)

    response = await post_trip(api_client, event.id, payload)

    assert response.status_code == 422
    assert fields(response) == {"arrival_location_id": "Аэропорт не найден"}


async def test_create_trip_same_airports(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    svo = str((await get_location(db_session, "SVO")).id)
    payload = await trip_payload(db_session, departure_location_id=svo, arrival_location_id=svo)

    response = await post_trip(api_client, event.id, payload)

    assert response.status_code == 422
    assert list(fields(response)) == ["arrival_location_id"]


@pytest.mark.parametrize(
    ("departure", "arrival"),
    [
        ("2026-11-12T10:00:00+03:00", "2026-11-12T10:00:00+03:00"),
        # 10:00 по Новосибирску = 06:00 по Москве; 05:00 по Москве раньше вылета
        ("2026-11-12T10:00:00", "2026-11-12T05:00:00"),
        ("2026-11-12T10:00:00+07:00", "2026-11-12T03:00:00Z"),
    ],
)
async def test_create_trip_arrival_not_after_departure(
    api_client: AsyncClient,
    db_session: AsyncSession,
    event: Event,
    departure: str,
    arrival: str,
) -> None:
    payload = await trip_payload(
        db_session, scheduled_departure=departure, scheduled_arrival=arrival
    )

    response = await post_trip(api_client, event.id, payload)

    assert response.status_code == 422
    assert fields(response) == {"scheduled_arrival": "Прилёт должен быть позже вылета"}


async def test_create_trip_duplicate(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    payload = await trip_payload(db_session)
    assert (await post_trip(api_client, event.id, payload)).status_code == 201

    response = await post_trip(api_client, event.id, {**payload, "number": "su1234"})

    assert response.status_code == 422
    assert fields(response) == {"number": "Такой рейс уже добавлен"}
    # сессия остаётся рабочей: другой рейс создаётся
    other = await post_trip(api_client, event.id, {**payload, "number": "SU1235"})
    assert other.status_code == 201


async def test_create_trip_same_number_in_other_event(
    api_client: AsyncClient, db_session: AsyncSession, user: User, event: Event
) -> None:
    other_event = await make_event(db_session, admin_id=user.id)
    payload = await trip_payload(db_session)
    assert (await post_trip(api_client, event.id, payload)).status_code == 201

    assert (await post_trip(api_client, other_event.id, payload)).status_code == 201
