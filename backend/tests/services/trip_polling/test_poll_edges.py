"""poll_due_trips: недоступность поставщика и ручные рейсы."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Event,
    TripSource,
    TripStatus,
)
from app.providers import ProviderUnavailableError
from app.services.trips_provider import poll_due_trips
from tests.factories import make_trip
from tests.helpers.audit_replay import audit_rows
from tests.helpers.jobs import jobs_of, shared_session_factory
from tests.helpers.metrics import sample
from tests.services.trip_polling.helpers import (
    DELAYED_ARRIVAL,
    NOW,
    OLD_UPDATED,
    FakeProvider,
    fresh_trip,
    provider_trip,
    trip_changed_of,
    trip_info,
)


async def test_provider_unavailable_backs_off_and_counts_error(
    db_session: AsyncSession, event: Event
) -> None:
    trip = await provider_trip(db_session, event)
    provider = FakeProvider({}, error=ProviderUnavailableError("boom"))
    factory = shared_session_factory(db_session)
    errors_before = sample("ft_trip_polls_total", outcome="error")

    assert await poll_due_trips(factory, provider, now=NOW) == 0

    fresh = await fresh_trip(db_session, trip.id)
    assert (fresh.status, fresh.estimated_arrival) == (TripStatus.SCHEDULED, None)
    assert fresh.updated_at == OLD_UPDATED  # время опроса не двигалось: рейс остаётся дью
    assert sample("ft_trip_polls_total", outcome="error") == errors_before + 1

    # бэкофф: рейс всё ещё дью, но поставщик для него больше не вызывается
    assert await poll_due_trips(factory, provider, now=NOW) == 0
    assert len(provider.refresh_calls) == 1


async def test_manual_trip_is_not_polled(db_session: AsyncSession, event: Event) -> None:
    await make_trip(db_session, event_id=event.id)  # source=manual, без provider_ref
    provider = FakeProvider({"ref-1": trip_info()})

    assert await poll_due_trips(shared_session_factory(db_session), provider, now=NOW) == 0
    assert provider.refresh_calls == []


async def test_manual_source_with_provider_ref_is_refreshed_by_provider(
    db_session: AsyncSession, event: Event
) -> None:
    """Ручная правка provider-рейса не отменяет опрос: данные поставщика снова главные."""
    trip = await provider_trip(db_session, event, source=TripSource.MANUAL)
    provider = FakeProvider({"ref-1": trip_info(scheduled_arrival=DELAYED_ARRIVAL)})

    assert await poll_due_trips(shared_session_factory(db_session), provider, now=NOW) == 1

    fresh = await fresh_trip(db_session, trip.id)
    assert (
        fresh.scheduled_arrival,
        fresh.status,
        fresh.source,
    ) == (DELAYED_ARRIVAL, TripStatus.SCHEDULED, TripSource.PROVIDER)
    (row,) = await audit_rows(db_session, event.id)
    assert row.details["changed_fields"] == ["scheduled_arrival"]
    (notification,) = await trip_changed_of(db_session, event.id)
    assert notification.trip_id == trip.id


async def test_manual_source_flips_to_provider_without_data_change(
    db_session: AsyncSession, event: Event
) -> None:
    """Совпавшие данные не создают сообщение, но источник всё равно становится provider."""
    trip = await provider_trip(db_session, event, source=TripSource.MANUAL)
    provider = FakeProvider({"ref-1": trip_info()})

    assert await poll_due_trips(shared_session_factory(db_session), provider, now=NOW) == 1

    fresh = await fresh_trip(db_session, trip.id)
    assert fresh.source == TripSource.PROVIDER
    assert fresh.updated_at == NOW
    assert await audit_rows(db_session, event.id) == []
    assert await jobs_of(db_session, event.id) == []
    assert await trip_changed_of(db_session, event.id) == []
