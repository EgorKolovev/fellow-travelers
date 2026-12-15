"""GET /trips/search: валидация номера, маршрута и доступа."""

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Event,
    Location,
    LocationKind,
)
from tests.api.conftest import OTHER_TELEGRAM_ID
from tests.api.provider_trips.helpers import (
    FakeProvider,
    install_provider,
    search,
    train_info,
    trip_info,
)


@pytest.mark.parametrize(
    ("mode", "number"),
    [
        pytest.param("flight", "SU-1234", id="flight-bad-format"),
        pytest.param("train", "SU1234", id="train-flight-number"),
        pytest.param("train", "12", id="train-too-short"),
    ],
)
async def test_search_invalid_number_is_422(
    api_client: AsyncClient,
    event: Event,
    flight_locations: tuple[Location, Location],
    train_locations: tuple[Location, Location],
    mode: str,
    number: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    departure, arrival = flight_locations if mode == "flight" else train_locations
    provider = FakeProvider([trip_info(), train_info()])
    install_provider(monkeypatch, provider)

    response = await search(
        api_client,
        event_id=event.id,
        departure_id=departure.id,
        arrival_id=arrival.id,
        mode=mode,
        number=number,
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert "number" in response.json()["error"]["details"]["fields"]
    assert provider.search_calls == []


async def test_search_with_wrong_location_kind_is_422(
    api_client: AsyncClient,
    event: Event,
    flight_locations: tuple[Location, Location],
    train_locations: tuple[Location, Location],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    station, other_station = train_locations
    airport, other_airport = flight_locations
    install_provider(monkeypatch, FakeProvider([trip_info()]))

    as_train = await search(
        api_client,
        event_id=event.id,
        departure_id=airport.id,
        arrival_id=other_airport.id,
        mode="train",
    )
    assert as_train.status_code == 422
    assert as_train.json()["error"]["details"]["fields"] == {
        "departure_location_id": "Вокзал не найден",
        "arrival_location_id": "Вокзал не найден",
    }

    as_flight = await search(
        api_client,
        event_id=event.id,
        departure_id=station.id,
        arrival_id=other_station.id,
        mode="flight",
    )
    assert as_flight.status_code == 422
    assert as_flight.json()["error"]["details"]["fields"] == {
        "departure_location_id": "Аэропорт не найден",
        "arrival_location_id": "Аэропорт не найден",
    }


async def test_search_station_without_provider_code_is_422(
    api_client: AsyncClient,
    db_session: AsyncSession,
    event: Event,
    train_locations: tuple[Location, Location],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    departure, _ = train_locations
    station = Location(
        kind=LocationKind.STATION,
        code="NOC-1",
        name="Вокзал без кода",
        city="Москва",
        country="RU",
        timezone="Europe/Moscow",
    )
    db_session.add(station)
    await db_session.flush()
    provider = FakeProvider([train_info()])
    install_provider(monkeypatch, provider)

    response = await search(
        api_client,
        event_id=event.id,
        departure_id=departure.id,
        arrival_id=station.id,
        mode="train",
    )

    assert response.status_code == 422
    assert response.json()["error"]["details"]["fields"] == {
        "arrival_location_id": "Вокзал не поддерживается поиском"
    }
    assert provider.search_calls == []


async def test_search_stranger_and_missing_event_are_404(
    api_client: AsyncClient,
    event: Event,
    flight_locations: tuple[Location, Location],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    departure, arrival = flight_locations
    install_provider(monkeypatch, FakeProvider([trip_info()]))

    stranger = await search(
        api_client,
        event_id=event.id,
        departure_id=departure.id,
        arrival_id=arrival.id,
        telegram_id=OTHER_TELEGRAM_ID,
    )
    assert stranger.status_code == 404
    assert stranger.json()["error"]["code"] == "NOT_FOUND"

    missing = await search(
        api_client,
        event_id=uuid.uuid4(),
        departure_id=departure.id,
        arrival_id=arrival.id,
    )
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "NOT_FOUND"
