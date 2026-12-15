"""GET /trips/search: права участника, отсутствие ключа и сбои поставщика."""

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Event,
    Location,
    User,
)
from app.providers import ProviderUnavailableError
from tests.api.conftest import OTHER_TELEGRAM_ID
from tests.api.provider_trips.helpers import (
    ON_DATE,
    FakeProvider,
    install_provider,
    search,
    trip_count,
    trip_info,
)
from tests.factories import make_membership
from tests.helpers.contract import assert_contract


async def test_search_member_can(
    api_client: AsyncClient,
    db_session: AsyncSession,
    other_user: User,
    event: Event,
    flight_locations: tuple[Location, Location],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    departure, arrival = flight_locations
    await make_membership(db_session, event_id=event.id, user_id=other_user.id)
    install_provider(monkeypatch, FakeProvider([trip_info()]))

    response = await search(
        api_client,
        event_id=event.id,
        departure_id=departure.id,
        arrival_id=arrival.id,
        telegram_id=OTHER_TELEGRAM_ID,
    )

    assert response.status_code == 200
    assert [trip["number"] for trip in response.json()] == ["SU1234"]


async def test_search_without_key_is_503(
    api_client: AsyncClient,
    event: Event,
    flight_locations: tuple[Location, Location],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    departure, arrival = flight_locations
    install_provider(monkeypatch, None)

    response = await search(
        api_client, event_id=event.id, departure_id=departure.id, arrival_id=arrival.id
    )

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "TRIP_PROVIDER_UNAVAILABLE"


async def test_search_provider_error_is_503(
    api_client: AsyncClient,
    db_session: AsyncSession,
    event: Event,
    flight_locations: tuple[Location, Location],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    departure, arrival = flight_locations
    install_provider(monkeypatch, FakeProvider(error=ProviderUnavailableError("TimeoutError")))

    response = await search(
        api_client, event_id=event.id, departure_id=departure.id, arrival_id=arrival.id
    )

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "TRIP_PROVIDER_UNAVAILABLE"
    assert await trip_count(db_session) == 0


async def test_search_requires_auth(
    api_client: AsyncClient, flight_locations: tuple[Location, Location]
) -> None:
    departure, arrival = flight_locations
    response = await api_client.get(
        f"/events/{uuid.uuid4()}/trips/search",
        params={
            "mode": "flight",
            "departure_location_id": str(departure.id),
            "arrival_location_id": str(arrival.id),
            "date": ON_DATE,
        },
    )

    assert response.status_code == 401
    assert_contract(response, "GET", "/events/{event_id}/trips/search")
