"""Общие константы и хелперы тестов."""

import uuid
from datetime import UTC, date, datetime
from typing import Any

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    TransportMode,
    Trip,
    TripStatus,
)
from app.providers import TripInfo, TripQuery
from app.schemas.trip import normalize_trip_number
from app.services import trips_provider
from tests.api.conftest import auth_headers
from tests.helpers.contract import assert_contract

ON_DATE = "2026-11-12"
ON_DATE_VALUE = date(2026, 11, 12)
DEPARTURE_AT = datetime(2026, 11, 12, 7, 0, tzinfo=UTC)
ARRIVAL_AT = datetime(2026, 11, 12, 9, 0, tzinfo=UTC)
# те же моменты в поясах точек: SVX — UTC+5, SVO — UTC+3
DEPARTURE_LOCAL = "2026-11-12T12:00:00+05:00"
ARRIVAL_LOCAL = "2026-11-12T12:00:00+03:00"
# Москва и Петербург — один пояс UTC+3
TRAIN_DEPARTURE_LOCAL = "2026-11-12T08:00:00+03:00"
TRAIN_ARRIVAL_LOCAL = "2026-11-12T12:00:00+03:00"


class FakeProvider:
    """Фейковый поставщик: отдаёт заготовленные рейсы или имитирует недоступность."""

    def __init__(self, trips: list[TripInfo] | None = None, error: Exception | None = None) -> None:
        self.trips = trips if trips is not None else []
        self.error = error
        self.search_calls: list[TripQuery] = []

    async def search(self, query: TripQuery) -> list[TripInfo]:
        self.search_calls.append(query)
        if self.error is not None:
            raise self.error
        found = [trip for trip in self.trips if trip.mode is query.mode]
        if query.number is not None:
            wanted = normalize_trip_number(query.number, query.mode)
            found = [trip for trip in found if trip.number == wanted]
        return found

    async def refresh(self, ref: Any) -> TripInfo | None:
        raise AssertionError("сохранение поиском не обновляет рейсы опросом")


def install_provider(monkeypatch: pytest.MonkeyPatch, provider: FakeProvider | None) -> None:
    monkeypatch.setattr(trips_provider, "get_provider", lambda: provider)


def trip_info(
    *,
    provider_ref: str = "ref-1",
    mode: TransportMode = TransportMode.FLIGHT,
    number: str = "SU1234",
    departure_code: str = "SVX",
    arrival_code: str = "SVO",
    departure_at: datetime = DEPARTURE_AT,
    arrival_at: datetime = ARRIVAL_AT,
    estimated_at: datetime | None = None,
    status: TripStatus = TripStatus.SCHEDULED,
) -> TripInfo:
    return TripInfo(
        provider_ref=provider_ref,
        mode=mode,
        number=number,
        departure_code=departure_code,
        arrival_code=arrival_code,
        scheduled_departure=departure_at,
        scheduled_arrival=arrival_at,
        estimated_arrival=estimated_at,
        status=status,
    )


def train_info(
    *,
    provider_ref: str = "train-ref",
    departure_at: datetime = datetime(2026, 11, 12, 5, 0, tzinfo=UTC),
    arrival_at: datetime = datetime(2026, 11, 12, 9, 0, tzinfo=UTC),
) -> TripInfo:
    return trip_info(
        provider_ref=provider_ref,
        mode=TransportMode.TRAIN,
        number="038А",
        departure_code="s2006004",
        arrival_code="s9602494",
        departure_at=departure_at,
        arrival_at=arrival_at,
    )


async def search(
    client: AsyncClient,
    *,
    event_id: uuid.UUID,
    departure_id: uuid.UUID,
    arrival_id: uuid.UUID,
    mode: str = "flight",
    on_date: str = ON_DATE,
    number: str | None = None,
    telegram_id: int = 42,
) -> Response:
    params: dict[str, str] = {
        "mode": mode,
        "departure_location_id": str(departure_id),
        "arrival_location_id": str(arrival_id),
        "date": on_date,
    }
    if number is not None:
        params["number"] = number
    response = await client.get(
        f"/events/{event_id}/trips/search", params=params, headers=auth_headers(telegram_id)
    )
    assert_contract(response, "GET", "/events/{event_id}/trips/search")
    return response


async def save(
    client: AsyncClient,
    *,
    event_id: uuid.UUID,
    departure_id: uuid.UUID,
    arrival_id: uuid.UUID,
    mode: str = "flight",
    provider_ref: str = "ref-1",
    number: str = "SU1234",
    scheduled_departure: str = DEPARTURE_LOCAL,
    scheduled_arrival: str = ARRIVAL_LOCAL,
    telegram_id: int = 42,
) -> Response:
    response = await client.post(
        f"/events/{event_id}/trips/provider",
        json={
            "mode": mode,
            "provider_ref": provider_ref,
            "number": number,
            "departure_location_id": str(departure_id),
            "arrival_location_id": str(arrival_id),
            "scheduled_departure": scheduled_departure,
            "scheduled_arrival": scheduled_arrival,
        },
        headers=auth_headers(telegram_id),
    )
    assert_contract(response, "POST", "/events/{event_id}/trips/provider")
    return response


async def trip_count(db_session: AsyncSession) -> int:
    count = await db_session.scalar(select(func.count()).select_from(Trip))
    return count if count is not None else 0
