"""POST /events/{id}/trips: создание поезда и общие ошибки валидации."""

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Event, LocationKind, Trip, User
from tests.api.trips.helpers import (
    MISSING_ID,
    OTHER_TELEGRAM_ID,
    fields,
    post_trip,
    train_payload,
    trip_payload,
)
from tests.factories import (
    get_location,
    make_membership,
)

# ---------------------------------------------------------------- POST: поезд


async def test_create_train_with_stations(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    response = await post_trip(api_client, event.id, await train_payload(db_session))

    assert response.status_code == 201
    body = response.json()
    assert body["mode"] == "train"
    assert body["number"] == "001А"
    assert body["departure_location"]["code"] == "MOW-LEN"
    assert body["departure_location"]["kind"] == "station"
    assert body["arrival_location"]["code"] == "SPB-MOS"
    assert body["scheduled_departure"] == "2026-11-12T07:30:00+03:00"
    assert body["scheduled_arrival"] == "2026-11-12T11:05:00+03:00"


async def test_create_train_naive_times_are_station_local(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    kgd = await get_location(db_session, "KGD-YUZ", LocationKind.STATION)
    payload = await train_payload(
        db_session,
        arrival_location_id=str(kgd.id),
        scheduled_departure="2026-11-12T20:00:00",
        scheduled_arrival="2026-11-13T02:00:00",
    )

    response = await post_trip(api_client, event.id, payload)

    assert response.status_code == 201
    body = response.json()
    # Москва — UTC+3, Калининград — UTC+2
    assert body["scheduled_departure"] == "2026-11-12T20:00:00+03:00"
    assert body["scheduled_arrival"] == "2026-11-13T02:00:00+02:00"
    stored = (
        await db_session.execute(select(Trip).where(Trip.id == uuid.UUID(body["id"])))
    ).scalar_one()
    assert stored.scheduled_departure == datetime(2026, 11, 12, 17, 0, tzinfo=UTC)
    assert stored.scheduled_arrival == datetime(2026, 11, 13, 0, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("number", "expected"),
    [("001а", "001А"), ("001a", "001А"), ("724", "724"), ("7001", "7001")],
)
async def test_create_train_normalizes_number(
    api_client: AsyncClient,
    db_session: AsyncSession,
    event: Event,
    number: str,
    expected: str,
) -> None:
    response = await post_trip(api_client, event.id, await train_payload(db_session, number=number))

    assert response.status_code == 201
    assert response.json()["number"] == expected


@pytest.mark.parametrize("number", ["SU1234", "SU 1234", "12", "12345", "001_А"])
async def test_create_train_invalid_number(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, number: str
) -> None:
    response = await post_trip(api_client, event.id, await train_payload(db_session, number=number))

    assert response.status_code == 422
    assert fields(response) == {"number": "Номер поезда — например, 001А"}


async def test_create_trip_rejects_station_locations(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    station = str((await get_location(db_session, "MOW-LEN", LocationKind.STATION)).id)
    payload = await trip_payload(
        db_session, departure_location_id=station, arrival_location_id=station
    )

    response = await post_trip(api_client, event.id, payload)

    assert response.status_code == 422
    assert fields(response) == {
        "departure_location_id": "Аэропорт не найден",
        "arrival_location_id": "Аэропорт не найден",
    }


async def test_create_train_rejects_airport_locations(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    airport = str((await get_location(db_session, "SVO")).id)
    payload = await train_payload(
        db_session, departure_location_id=airport, arrival_location_id=airport
    )

    response = await post_trip(api_client, event.id, payload)

    assert response.status_code == 422
    assert fields(response) == {
        "departure_location_id": "Вокзал не найден",
        "arrival_location_id": "Вокзал не найден",
    }


async def test_create_train_same_stations(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    station = str((await get_location(db_session, "MOW-LEN", LocationKind.STATION)).id)
    payload = await train_payload(
        db_session, departure_location_id=station, arrival_location_id=station
    )

    response = await post_trip(api_client, event.id, payload)

    assert response.status_code == 422
    assert fields(response) == {
        "arrival_location_id": "Вокзалы отправления и прибытия должны различаться"
    }


async def test_create_train_arrival_not_after_departure(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    payload = await train_payload(
        db_session,
        scheduled_departure="2026-11-12T10:00:00",
        scheduled_arrival="2026-11-12T09:00:00",
    )

    response = await post_trip(api_client, event.id, payload)

    assert response.status_code == 422
    assert fields(response) == {"scheduled_arrival": "Прибытие должно быть позже отправления"}


async def test_create_train_duplicate(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    payload = await train_payload(db_session)
    assert (await post_trip(api_client, event.id, payload)).status_code == 201

    response = await post_trip(api_client, event.id, {**payload, "number": "001А"})

    assert response.status_code == 422
    assert fields(response) == {"number": "Такой рейс уже добавлен"}


@pytest.mark.parametrize("mode", ["", "bus", None])
async def test_create_trip_invalid_mode(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, mode: Any
) -> None:
    response = await post_trip(api_client, event.id, await trip_payload(db_session, mode=mode))

    assert response.status_code == 422
    assert "mode" in fields(response)


async def test_create_trip_rejects_extra_and_missing_fields(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    payload = await trip_payload(db_session, status="landed")
    del payload["number"]

    response = await post_trip(api_client, event.id, payload)

    assert response.status_code == 422
    assert set(fields(response)) == {"status", "number"}


async def test_create_trip_by_member_is_403(
    api_client: AsyncClient, db_session: AsyncSession, other_user: User, event: Event
) -> None:
    await make_membership(db_session, event_id=event.id, user_id=other_user.id)

    response = await post_trip(
        api_client, event.id, await trip_payload(db_session), OTHER_TELEGRAM_ID
    )

    assert response.status_code == 403


async def test_create_trip_by_stranger_is_404(
    api_client: AsyncClient, db_session: AsyncSession, other_user: User, event: Event
) -> None:
    response = await post_trip(
        api_client, event.id, await trip_payload(db_session), OTHER_TELEGRAM_ID
    )

    assert response.status_code == 404


async def test_create_trip_unknown_event_is_404(
    api_client: AsyncClient, db_session: AsyncSession, user: User
) -> None:
    response = await post_trip(api_client, MISSING_ID, await trip_payload(db_session))

    assert response.status_code == 404
