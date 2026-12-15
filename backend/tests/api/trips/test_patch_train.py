"""PATCH /trips/{id}: правка поезда, станций и режима."""

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Event, LocationKind, TransportMode, User
from tests.api.trips.helpers import (
    MISSING_ID,
    OTHER_TELEGRAM_ID,
    fields,
    make_train,
    patch_trip,
)
from tests.factories import (
    get_location,
    make_membership,
    make_trip,
)

# ---------------------------------------------------------------- PATCH: поезд


async def test_patch_train_number_station_and_time(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    trip = await make_train(db_session, event)
    kgd = await get_location(db_session, "KGD-YUZ", LocationKind.STATION)

    response = await patch_trip(
        api_client,
        trip.id,
        {
            "number": "724",
            "arrival_location_id": str(kgd.id),
            "scheduled_arrival": "2026-11-12T12:00:00",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == "train"
    assert body["number"] == "724"
    assert body["departure_location"]["code"] == "MOW-LEN"
    assert body["arrival_location"]["code"] == "KGD-YUZ"
    # вылет 02:30 UTC = 05:30 по Москве; прибытие без смещения — по Калининграду (UTC+2)
    assert body["scheduled_departure"] == "2026-11-12T05:30:00+03:00"
    assert body["scheduled_arrival"] == "2026-11-12T12:00:00+02:00"


async def test_patch_train_invalid_number(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    trip = await make_train(db_session, event)

    response = await patch_trip(api_client, trip.id, {"number": "SU1234"})

    assert response.status_code == 422
    assert fields(response) == {"number": "Номер поезда — например, 001А"}


async def test_patch_train_breaking_time_order(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    trip = await make_train(db_session, event)

    response = await patch_trip(api_client, trip.id, {"scheduled_departure": "2026-11-12T20:00:00"})

    assert response.status_code == 422
    assert fields(response) == {"scheduled_arrival": "Прибытие должно быть позже отправления"}


async def test_patch_train_estimated_arrival_before_departure(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    trip = await make_train(db_session, event)  # отправление 02:30 UTC

    response = await patch_trip(api_client, trip.id, {"estimated_arrival": "2026-11-12T04:00:00"})

    assert response.status_code == 422
    assert fields(response) == {
        "estimated_arrival": "Расчётное прибытие должно быть позже отправления"
    }


async def test_patch_train_same_stations(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    trip = await make_train(db_session, event)

    response = await patch_trip(
        api_client, trip.id, {"departure_location_id": str(trip.arrival_location_id)}
    )

    assert response.status_code == 422
    assert fields(response) == {
        "arrival_location_id": "Вокзалы отправления и прибытия должны различаться"
    }


async def test_patch_train_rejects_airport(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    trip = await make_train(db_session, event)
    svo = await get_location(db_session, "SVO")

    response = await patch_trip(api_client, trip.id, {"arrival_location_id": str(svo.id)})

    assert response.status_code == 422
    assert fields(response) == {"arrival_location_id": "Вокзал не найден"}


@pytest.mark.parametrize("mode", ["flight", "train"])
async def test_patch_rejects_mode(
    api_client: AsyncClient, db_session: AsyncSession, event: Event, mode: str
) -> None:
    trip = await make_trip(db_session, event_id=event.id)

    response = await patch_trip(api_client, trip.id, {"mode": mode})

    assert response.status_code == 422
    assert "mode" in fields(response)
    await db_session.refresh(trip)
    assert trip.mode == TransportMode.FLIGHT


async def test_patch_train_mode_is_immutable(
    api_client: AsyncClient, db_session: AsyncSession, event: Event
) -> None:
    trip = await make_train(db_session, event)

    response = await patch_trip(api_client, trip.id, {"mode": "flight"})

    assert response.status_code == 422
    assert "mode" in fields(response)
    await db_session.refresh(trip)
    assert trip.mode == TransportMode.TRAIN


async def test_patch_by_member_is_403_and_stranger_is_404(
    api_client: AsyncClient, db_session: AsyncSession, other_user: User, event: Event
) -> None:
    trip = await make_trip(db_session, event_id=event.id)

    stranger = await patch_trip(api_client, trip.id, {"number": "SU7"}, OTHER_TELEGRAM_ID)
    assert stranger.status_code == 404
    assert stranger.json()["error"]["message"] == "Рейс не найден"

    await make_membership(db_session, event_id=event.id, user_id=other_user.id)
    member = await patch_trip(api_client, trip.id, {"number": "SU7"}, OTHER_TELEGRAM_ID)
    assert member.status_code == 403


async def test_patch_missing_trip_is_404(api_client: AsyncClient, user: User) -> None:
    response = await patch_trip(api_client, MISSING_ID, {"number": "SU7"})

    assert response.status_code == 404
    assert response.json()["error"]["message"] == "Рейс не найден"
