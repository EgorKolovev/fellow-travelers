"""POST /trips/provider: ошибки валидации и доступ."""

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Event,
    Location,
    User,
)
from tests.api.conftest import OTHER_TELEGRAM_ID
from tests.api.provider_trips.helpers import (
    ARRIVAL_LOCAL,
    DEPARTURE_LOCAL,
    TRAIN_DEPARTURE_LOCAL,
    FakeProvider,
    install_provider,
    save,
    trip_count,
    trip_info,
)
from tests.factories import make_membership
from tests.helpers.contract import assert_contract


@pytest.mark.parametrize(
    ("mode", "number", "scheduled_departure", "scheduled_arrival", "message"),
    [
        pytest.param(
            "flight",
            "SU1234",
            DEPARTURE_LOCAL,
            "2026-11-12T10:00:00+03:00",
            "Прилёт должен быть позже вылета",
            id="flight",
        ),
        pytest.param(
            "train",
            "038А",
            TRAIN_DEPARTURE_LOCAL,
            TRAIN_DEPARTURE_LOCAL,
            "Прибытие должно быть позже отправления",
            id="train",
        ),
    ],
)
async def test_save_arrival_not_after_departure_is_422(
    api_client: AsyncClient,
    db_session: AsyncSession,
    event: Event,
    flight_locations: tuple[Location, Location],
    train_locations: tuple[Location, Location],
    mode: str,
    number: str,
    scheduled_departure: str,
    scheduled_arrival: str,
    message: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    departure, arrival = flight_locations if mode == "flight" else train_locations
    install_provider(monkeypatch, None)

    response = await save(
        api_client,
        event_id=event.id,
        departure_id=departure.id,
        arrival_id=arrival.id,
        mode=mode,
        number=number,
        scheduled_departure=scheduled_departure,
        scheduled_arrival=scheduled_arrival,
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert response.json()["error"]["details"]["fields"] == {"scheduled_arrival": message}
    assert await trip_count(db_session) == 0


@pytest.mark.parametrize("number", ["SU-1234", "123456789"])
async def test_save_invalid_number_is_422(
    api_client: AsyncClient,
    db_session: AsyncSession,
    event: Event,
    flight_locations: tuple[Location, Location],
    number: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    departure, arrival = flight_locations
    provider = FakeProvider([trip_info()])
    install_provider(monkeypatch, provider)

    response = await save(
        api_client,
        event_id=event.id,
        departure_id=departure.id,
        arrival_id=arrival.id,
        number=number,
    )

    assert response.status_code == 422
    assert "number" in response.json()["error"]["details"]["fields"]
    assert await trip_count(db_session) == 0
    assert provider.search_calls == []


async def test_save_member_can(
    api_client: AsyncClient,
    db_session: AsyncSession,
    other_user: User,
    event: Event,
    flight_locations: tuple[Location, Location],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    departure, arrival = flight_locations
    await make_membership(db_session, event_id=event.id, user_id=other_user.id)
    install_provider(monkeypatch, None)

    response = await save(
        api_client,
        event_id=event.id,
        departure_id=departure.id,
        arrival_id=arrival.id,
        telegram_id=OTHER_TELEGRAM_ID,
    )

    assert response.status_code == 201
    assert response.json()["number"] == "SU1234"


async def test_save_requires_auth(
    api_client: AsyncClient, flight_locations: tuple[Location, Location]
) -> None:
    departure, arrival = flight_locations
    response = await api_client.post(
        f"/events/{uuid.uuid4()}/trips/provider",
        json={
            "mode": "flight",
            "provider_ref": "ref-1",
            "number": "SU1234",
            "departure_location_id": str(departure.id),
            "arrival_location_id": str(arrival.id),
            "scheduled_departure": DEPARTURE_LOCAL,
            "scheduled_arrival": ARRIVAL_LOCAL,
        },
    )

    assert response.status_code == 401
    assert_contract(response, "POST", "/events/{event_id}/trips/provider")
