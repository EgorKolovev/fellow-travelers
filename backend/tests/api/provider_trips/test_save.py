"""POST /trips/provider: сохранение рейса из preview и идемпотентность."""

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Event,
    JobKind,
    Location,
    Trip,
    TripSource,
)
from tests.api.provider_trips.helpers import (
    ARRIVAL_AT,
    ARRIVAL_LOCAL,
    DEPARTURE_AT,
    DEPARTURE_LOCAL,
    TRAIN_ARRIVAL_LOCAL,
    TRAIN_DEPARTURE_LOCAL,
    FakeProvider,
    install_provider,
    save,
    trip_count,
    trip_info,
)
from tests.helpers.jobs import jobs_of

# ---------------------------------------------------------------- сохранение


async def test_save_creates_provider_trip(
    api_client: AsyncClient,
    db_session: AsyncSession,
    event: Event,
    flight_locations: tuple[Location, Location],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    departure, arrival = flight_locations
    provider = FakeProvider([trip_info()])
    install_provider(monkeypatch, provider)

    response = await save(
        api_client, event_id=event.id, departure_id=departure.id, arrival_id=arrival.id
    )

    assert response.status_code == 201
    body = response.json()
    assert body["mode"] == "flight"
    assert body["number"] == "SU1234"
    assert body["source"] == "provider"
    assert body["status"] == "scheduled"
    assert body["departure_location"]["code"] == "SVX"
    assert body["arrival_location"]["code"] == "SVO"
    # времена — ровно из preview, в поясах своих точек
    assert body["scheduled_departure"] == DEPARTURE_LOCAL
    assert body["scheduled_arrival"] == ARRIVAL_LOCAL
    assert body["estimated_arrival"] is None
    assert body["effective_arrival"] == body["scheduled_arrival"]
    stored = (
        await db_session.execute(select(Trip).where(Trip.id == uuid.UUID(body["id"])))
    ).scalar_one()
    assert (stored.source, stored.provider_ref) == (TripSource.PROVIDER, "ref-1")
    # в БД — те же моменты в UTC
    assert stored.scheduled_departure == DEPARTURE_AT
    assert stored.scheduled_arrival == ARRIVAL_AT
    # сохранение не ходит к поставщику
    assert provider.search_calls == []


async def test_save_without_key_uses_preview_data(
    api_client: AsyncClient,
    db_session: AsyncSession,
    event: Event,
    flight_locations: tuple[Location, Location],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    departure, arrival = flight_locations
    install_provider(monkeypatch, None)

    response = await save(
        api_client, event_id=event.id, departure_id=departure.id, arrival_id=arrival.id
    )

    assert response.status_code == 201
    body = response.json()
    assert body["scheduled_departure"] == DEPARTURE_LOCAL
    assert body["scheduled_arrival"] == ARRIVAL_LOCAL
    assert body["source"] == "provider"
    assert await trip_count(db_session) == 1


async def test_save_naive_times_are_location_local(
    api_client: AsyncClient,
    db_session: AsyncSession,
    event: Event,
    flight_locations: tuple[Location, Location],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    departure, arrival = flight_locations
    install_provider(monkeypatch, None)

    response = await save(
        api_client,
        event_id=event.id,
        departure_id=departure.id,
        arrival_id=arrival.id,
        scheduled_departure="2026-11-12T12:00:00",
        scheduled_arrival="2026-11-12T12:00:00",
    )

    assert response.status_code == 201
    body = response.json()
    # без смещения — местное время своей точки: 12:00 в SVX (+5) и в SVO (+3)
    assert body["scheduled_departure"] == DEPARTURE_LOCAL
    assert body["scheduled_arrival"] == ARRIVAL_LOCAL
    stored = (
        await db_session.execute(select(Trip).where(Trip.id == uuid.UUID(body["id"])))
    ).scalar_one()
    assert stored.scheduled_departure == DEPARTURE_AT
    assert stored.scheduled_arrival == ARRIVAL_AT


async def test_save_train_trip(
    api_client: AsyncClient,
    db_session: AsyncSession,
    event: Event,
    train_locations: tuple[Location, Location],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    departure, arrival = train_locations
    install_provider(monkeypatch, None)

    response = await save(
        api_client,
        event_id=event.id,
        departure_id=departure.id,
        arrival_id=arrival.id,
        mode="train",
        provider_ref="train-ref",
        number="038a",
        scheduled_departure=TRAIN_DEPARTURE_LOCAL,
        scheduled_arrival=TRAIN_ARRIVAL_LOCAL,
    )

    assert response.status_code == 201
    body = response.json()
    assert (body["mode"], body["number"]) == ("train", "038А")
    assert body["departure_location"]["code"] == "MOW-LEN"
    assert body["arrival_location"]["code"] == "SPB-MOS"
    assert body["scheduled_departure"] == TRAIN_DEPARTURE_LOCAL
    assert body["scheduled_arrival"] == TRAIN_ARRIVAL_LOCAL
    stored = (await db_session.scalars(select(Trip))).all()
    assert [trip.number for trip in stored] == ["038А"]


async def test_repeated_save_is_idempotent(
    api_client: AsyncClient,
    db_session: AsyncSession,
    event: Event,
    flight_locations: tuple[Location, Location],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    departure, arrival = flight_locations
    install_provider(monkeypatch, None)

    first = await save(
        api_client, event_id=event.id, departure_id=departure.id, arrival_id=arrival.id
    )
    second = await save(
        api_client, event_id=event.id, departure_id=departure.id, arrival_id=arrival.id
    )

    assert first.status_code == 201
    assert second.status_code == 201
    assert first.json()["id"] == second.json()["id"]
    assert await trip_count(db_session) == 1


async def test_shifted_effective_arrival_enqueues_reconcile(
    api_client: AsyncClient,
    db_session: AsyncSession,
    event: Event,
    flight_locations: tuple[Location, Location],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    departure, arrival = flight_locations
    install_provider(monkeypatch, None)
    first = await save(
        api_client, event_id=event.id, departure_id=departure.id, arrival_id=arrival.id
    )
    assert first.status_code == 201

    # тот же рейс (номер и вылет те же), но в preview прилёт сдвинулся позже
    second = await save(
        api_client,
        event_id=event.id,
        departure_id=departure.id,
        arrival_id=arrival.id,
        scheduled_arrival="2026-11-12T15:00:00+03:00",
    )

    assert second.status_code == 201
    body = second.json()
    assert body["id"] == first.json()["id"]
    assert body["scheduled_arrival"] == "2026-11-12T15:00:00+03:00"
    assert body["estimated_arrival"] is None
    assert body["effective_arrival"] == body["scheduled_arrival"]
    (job,) = await jobs_of(db_session, event.id)
    assert job.kind is JobKind.RECONCILE_TRIP
    assert str(job.trip_id) == body["id"]
