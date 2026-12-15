"""Суточный бюджет запросов к поставщику."""

from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Event,
    Trip,
)
from app.services.trips_provider import poll_due_trips
from tests.helpers.jobs import shared_session_factory
from tests.services.trip_polling.helpers import (
    NOW,
    FakeProvider,
    provider_trip,
    trip_info,
)

# ---------------------------------------------------------------- бюджет запросов


async def budget_trips(db_session: AsyncSession, event: Event) -> list[Trip]:
    """Два provider-рейса далеко впереди: оба дью при NOW и на следующие сутки."""
    departure = datetime(2026, 11, 20, 5, 0, tzinfo=UTC)
    arrival = datetime(2026, 11, 20, 8, 0, tzinfo=UTC)
    old_updated = datetime(2026, 11, 11, 22, 0, tzinfo=UTC)
    return [
        await provider_trip(
            db_session,
            event,
            number="SU1000",
            provider_ref="ref-1",
            scheduled_departure=departure,
            scheduled_arrival=arrival,
            updated_at=old_updated,
        ),
        await provider_trip(
            db_session,
            event,
            number="SU1001",
            provider_ref="ref-2",
            scheduled_departure=departure + timedelta(hours=2),
            scheduled_arrival=arrival + timedelta(hours=2),
            updated_at=old_updated,
        ),
    ]


def budget_provider() -> FakeProvider:
    departure = datetime(2026, 11, 20, 5, 0, tzinfo=UTC)
    arrival = datetime(2026, 11, 20, 8, 0, tzinfo=UTC)
    return FakeProvider(
        {
            "ref-1": trip_info(
                number="SU1000",
                scheduled_departure=departure,
                scheduled_arrival=arrival,
            ),
            "ref-2": trip_info(
                provider_ref="ref-2",
                number="SU1001",
                scheduled_departure=departure + timedelta(hours=2),
                scheduled_arrival=arrival + timedelta(hours=2),
            ),
        }
    )


async def test_budget_limits_requests_per_scan(db_session: AsyncSession, event: Event) -> None:
    await budget_trips(db_session, event)
    provider = budget_provider()

    assert (
        await poll_due_trips(shared_session_factory(db_session), provider, now=NOW, budget=1) == 1
    )
    assert len(provider.refresh_calls) == 1


async def test_zero_budget_disables_polling(db_session: AsyncSession, event: Event) -> None:
    await budget_trips(db_session, event)
    provider = budget_provider()

    assert (
        await poll_due_trips(shared_session_factory(db_session), provider, now=NOW, budget=0) == 0
    )
    assert provider.refresh_calls == []


async def test_budget_resets_on_next_utc_day(db_session: AsyncSession, event: Event) -> None:
    await budget_trips(db_session, event)
    provider = budget_provider()
    factory = shared_session_factory(db_session)
    next_day = NOW + timedelta(days=1)

    assert await poll_due_trips(factory, provider, now=NOW, budget=1) == 1
    assert len(provider.refresh_calls) == 1
    # тот же день: бюджет исчерпан, новых запросов нет
    assert await poll_due_trips(factory, provider, now=NOW, budget=1) == 0
    assert len(provider.refresh_calls) == 1
    # следующие сутки UTC: счётчик начинается заново
    assert await poll_due_trips(factory, provider, now=next_day, budget=1) == 1
    assert len(provider.refresh_calls) == 2
