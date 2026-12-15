"""GET /trips/search: превью расписания поставщика без сохранения."""

from datetime import UTC, datetime

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Event,
    Location,
    TransportMode,
)
from app.providers import TripQuery
from tests.api.provider_trips.helpers import (
    ON_DATE_VALUE,
    FakeProvider,
    install_provider,
    search,
    train_info,
    trip_count,
    trip_info,
)

# ---------------------------------------------------------------- поиск (preview)


async def test_search_returns_sorted_preview_and_saves_nothing(
    api_client: AsyncClient,
    db_session: AsyncSession,
    event: Event,
    flight_locations: tuple[Location, Location],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    departure, arrival = flight_locations
    provider = FakeProvider(
        [
            trip_info(
                provider_ref="ref-late",
                departure_at=datetime(2026, 11, 12, 10, 0, tzinfo=UTC),
                arrival_at=datetime(2026, 11, 12, 12, 0, tzinfo=UTC),
                estimated_at=datetime(2026, 11, 12, 12, 15, tzinfo=UTC),
            ),
            trip_info(provider_ref="ref-early"),
        ]
    )
    install_provider(monkeypatch, provider)

    response = await search(
        api_client, event_id=event.id, departure_id=departure.id, arrival_id=arrival.id
    )

    assert response.status_code == 200
    body = response.json()
    assert [trip["provider_ref"] for trip in body] == ["ref-early", "ref-late"]
    first, second = body
    assert first["mode"] == "flight"
    assert first["number"] == "SU1234"
    assert first["departure_location"]["code"] == "SVX"
    assert first["arrival_location"]["code"] == "SVO"
    assert first["scheduled_departure"] == "2026-11-12T12:00:00+05:00"
    assert first["scheduled_arrival"] == "2026-11-12T12:00:00+03:00"
    assert first["estimated_arrival"] is None
    assert first["effective_arrival"] == first["scheduled_arrival"]
    assert first["status"] == "scheduled"
    assert first["source"] == "provider"
    assert second["effective_arrival"] == "2026-11-12T15:15:00+03:00"
    # preview не сохраняет рейсы в группу
    assert await trip_count(db_session) == 0
    assert provider.search_calls == [
        TripQuery(
            mode=TransportMode.FLIGHT,
            departure_code="SVX",
            arrival_code="SVO",
            on_date=ON_DATE_VALUE,
        )
    ]


async def test_search_train_uses_station_provider_codes(
    api_client: AsyncClient,
    event: Event,
    train_locations: tuple[Location, Location],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    departure, arrival = train_locations
    provider = FakeProvider([train_info()])
    install_provider(monkeypatch, provider)

    response = await search(
        api_client,
        event_id=event.id,
        departure_id=departure.id,
        arrival_id=arrival.id,
        mode="train",
    )

    assert response.status_code == 200
    (body_trip,) = response.json()
    assert body_trip["mode"] == "train"
    assert body_trip["number"] == "038А"
    assert body_trip["departure_location"]["code"] == "MOW-LEN"
    assert body_trip["arrival_location"]["code"] == "SPB-MOS"
    assert body_trip["scheduled_departure"] == "2026-11-12T08:00:00+03:00"
    assert body_trip["scheduled_arrival"] == "2026-11-12T12:00:00+03:00"
    assert provider.search_calls == [
        TripQuery(
            mode=TransportMode.TRAIN,
            departure_code="s2006004",
            arrival_code="s9602494",
            on_date=ON_DATE_VALUE,
        )
    ]


async def test_search_with_number_filters_and_normalizes(
    api_client: AsyncClient,
    event: Event,
    flight_locations: tuple[Location, Location],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    departure, arrival = flight_locations
    provider = FakeProvider(
        [trip_info(number="SU1234"), trip_info(provider_ref="ref-2", number="SU5678")]
    )
    install_provider(monkeypatch, provider)

    response = await search(
        api_client,
        event_id=event.id,
        departure_id=departure.id,
        arrival_id=arrival.id,
        number=" su 1234 ",
    )

    assert response.status_code == 200
    assert [trip["number"] for trip in response.json()] == ["SU1234"]
    assert provider.search_calls[0].number == "SU1234"


async def test_search_without_number_returns_all(
    api_client: AsyncClient,
    event: Event,
    flight_locations: tuple[Location, Location],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    departure, arrival = flight_locations
    install_provider(
        monkeypatch,
        FakeProvider(
            [trip_info(number="SU1234"), trip_info(provider_ref="ref-2", number="SU5678")]
        ),
    )

    response = await search(
        api_client, event_id=event.id, departure_id=departure.id, arrival_id=arrival.id
    )

    assert response.status_code == 200
    assert [trip["number"] for trip in response.json()] == ["SU1234", "SU5678"]
