"""Общие константы и хелперы тестов."""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Event,
    Notification,
    NotifyKind,
    TransportMode,
    Trip,
    TripSource,
    TripStatus,
)
from app.providers import ProviderTripRef, TripInfo, TripQuery
from tests.factories import make_trip

DEPARTURE = datetime(2026, 11, 12, 2, 30, tzinfo=UTC)
ARRIVAL = datetime(2026, 11, 12, 5, 5, tzinfo=UTC)
DELAYED_ARRIVAL = datetime(2026, 11, 12, 6, 30, tzinfo=UTC)
SHIFTED_ARRIVAL = datetime(2026, 11, 12, 5, 40, tzinfo=UTC)
NOW = datetime(2026, 11, 12, 1, 30, tzinfo=UTC)  # за час до вылета: интервал 15 минут
OLD_UPDATED = datetime(2026, 11, 12, 1, 0, tzinfo=UTC)  # NOW − 30 минут: дью для всех интервалов
ADMIN_TELEGRAM_ID = 700
TIMEOUT = 5.0


class FakeProvider:
    """Фейковый поставщик: отдаёт заготовленные данные по `provider_ref` и считает вызовы."""

    def __init__(
        self,
        trips: dict[str, TripInfo | None] | None = None,
        error: Exception | None = None,
    ) -> None:
        self.trips = trips if trips is not None else {}
        self.error = error
        self.refresh_calls: list[ProviderTripRef] = []

    async def search(self, query: TripQuery) -> list[TripInfo]:
        return []

    async def refresh(self, ref: ProviderTripRef) -> TripInfo | None:
        self.refresh_calls.append(ref)
        if self.error is not None:
            raise self.error
        result: TripInfo | None = self.trips.get(ref.provider_ref)
        return result


class _StubProvider:
    """Пустой поставщик для цикла воркера: `poll_due_trips` подменён, до данных не доходит."""

    async def search(self, query: TripQuery) -> list[TripInfo]:
        return []

    async def refresh(self, ref: ProviderTripRef) -> TripInfo | None:
        return None


def trip_info(
    *,
    provider_ref: str = "ref-1",
    number: str = "SU1234",
    scheduled_departure: datetime = DEPARTURE,
    scheduled_arrival: datetime = ARRIVAL,
    estimated_arrival: datetime | None = None,
    status: TripStatus = TripStatus.SCHEDULED,
) -> TripInfo:
    return TripInfo(
        provider_ref=provider_ref,
        mode=TransportMode.FLIGHT,
        number=number,
        departure_code="SVX",
        arrival_code="SVO",
        scheduled_departure=scheduled_departure,
        scheduled_arrival=scheduled_arrival,
        estimated_arrival=estimated_arrival,
        status=status,
    )


async def provider_trip(session: AsyncSession, event: Event, **kw: Any) -> Trip:
    """Provider-рейс с устаревшим `updated_at`: дью для всех интервалов при `NOW`."""
    kw.setdefault("number", "SU1234")
    kw.setdefault("source", TripSource.PROVIDER)
    kw.setdefault("provider_ref", "ref-1")
    kw.setdefault("updated_at", OLD_UPDATED)
    return await make_trip(session, event_id=event.id, **kw)


async def fresh_trip(session: AsyncSession, trip_id: uuid.UUID) -> Trip:
    stmt = select(Trip).where(Trip.id == trip_id).execution_options(populate_existing=True)
    return (await session.execute(stmt)).scalar_one()


async def trip_changed_of(session: AsyncSession, event_id: uuid.UUID) -> list[Notification]:
    stmt = (
        select(Notification)
        .where(Notification.event_id == event_id, Notification.kind == NotifyKind.TRIP_CHANGED)
        .order_by(Notification.created_at, Notification.id)
        .execution_options(populate_existing=True)
    )
    return list((await session.scalars(stmt)).all())
