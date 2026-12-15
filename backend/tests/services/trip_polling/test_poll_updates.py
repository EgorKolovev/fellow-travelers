"""poll_due_trips: изменения рейса, статусы и отсутствие изменений."""

from datetime import UTC, date, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    ActorKind,
    AuditAction,
    AuditReason,
    Event,
    JobKind,
    JobStatus,
    Notification,
    TripSource,
    TripStatus,
)
from app.services.trips_provider import poll_due_trips
from tests.helpers.audit_replay import audit_rows
from tests.helpers.jobs import jobs_of, shared_session_factory
from tests.helpers.metrics import sample
from tests.services.trip_polling.helpers import (
    ARRIVAL,
    DELAYED_ARRIVAL,
    NOW,
    FakeProvider,
    fresh_trip,
    provider_trip,
    trip_changed_of,
    trip_info,
)

# ---------------------------------------------------------------- poll_due_trips


async def test_changed_arrival_updates_trip_history_job_and_notification(
    db_session: AsyncSession, event: Event
) -> None:
    trip = await provider_trip(db_session, event)
    provider = FakeProvider({"ref-1": trip_info(scheduled_arrival=DELAYED_ARRIVAL)})

    polled = await poll_due_trips(shared_session_factory(db_session), provider, now=NOW)

    assert polled == 1
    fresh = await fresh_trip(db_session, trip.id)
    assert (fresh.scheduled_arrival, fresh.status) == (DELAYED_ARRIVAL, TripStatus.SCHEDULED)
    assert fresh.source == TripSource.PROVIDER
    assert provider.refresh_calls[0].on_date == date(2026, 11, 12)

    (row,) = await audit_rows(db_session, event.id)
    assert (row.action, row.reason, row.actor_kind) == (
        AuditAction.TRIP_UPDATED,
        AuditReason.PROVIDER_UPDATE,
        ActorKind.SYSTEM,
    )
    assert (row.trip_id, row.actor_user_id) == (trip.id, None)
    assert row.details["changed_fields"] == ["scheduled_arrival"]
    assert row.details["effective_arrival_before"] == ARRIVAL.isoformat()
    assert row.details["effective_arrival_after"] == DELAYED_ARRIVAL.isoformat()

    (job,) = await jobs_of(db_session, event.id)
    assert (job.kind, job.status, job.attempts) == (
        JobKind.RECONCILE_TRIP,
        JobStatus.PENDING,
        0,
    )
    assert job.trip_id == trip.id

    (notification,) = await trip_changed_of(db_session, event.id)
    assert (notification.status, notification.trip_id) == (JobStatus.PENDING, trip.id)


async def test_poll_derives_landed_status(db_session: AsyncSession, event: Event) -> None:
    departure = datetime(2026, 11, 12, 0, 30, tzinfo=UTC)
    arrival = datetime(2026, 11, 12, 2, 0, tzinfo=UTC)
    trip = await provider_trip(
        db_session,
        event,
        scheduled_departure=departure,
        scheduled_arrival=arrival,
        updated_at=datetime(2026, 11, 11, 23, 0, tzinfo=UTC),
    )
    provider = FakeProvider(
        {"ref-1": trip_info(scheduled_departure=departure, scheduled_arrival=arrival)}
    )

    assert (
        await poll_due_trips(
            shared_session_factory(db_session),
            provider,
            now=datetime(2026, 11, 12, 3, 0, tzinfo=UTC),
        )
        == 1
    )

    fresh = await fresh_trip(db_session, trip.id)
    assert fresh.status == TripStatus.LANDED
    (row,) = await audit_rows(db_session, event.id)
    assert row.details["changed_fields"] == ["status"]
    # расчётное прибытие не сдвинулось — пересчёт не нужен, уведомление об изменении есть
    assert await jobs_of(db_session, event.id) == []
    (notification,) = await trip_changed_of(db_session, event.id)
    assert notification.trip_id == trip.id


async def test_same_data_moves_updated_at_and_writes_nothing(
    db_session: AsyncSession, event: Event
) -> None:
    trip = await provider_trip(db_session, event)
    provider = FakeProvider({"ref-1": trip_info()})
    factory = shared_session_factory(db_session)

    assert await poll_due_trips(factory, provider, now=NOW) == 1

    fresh = await fresh_trip(db_session, trip.id)
    assert (fresh.status, fresh.scheduled_arrival) == (TripStatus.SCHEDULED, ARRIVAL)
    assert fresh.updated_at == NOW  # время последнего опроса сдвинуто
    assert await audit_rows(db_session, event.id) == []
    assert await jobs_of(db_session, event.id) == []
    count = await db_session.scalar(select(func.count()).select_from(Notification))
    assert count == 0

    # рейс опрошен только что: повторный скан его не берёт
    assert await poll_due_trips(factory, provider, now=NOW) == 0
    assert len(provider.refresh_calls) == 1


async def test_no_data_moves_updated_at_without_change(
    db_session: AsyncSession, event: Event
) -> None:
    trip = await provider_trip(db_session, event)
    provider = FakeProvider({})
    factory = shared_session_factory(db_session)
    no_data_before = sample("ft_trip_polls_total", outcome="no_data")

    assert await poll_due_trips(factory, provider, now=NOW) == 1

    fresh = await fresh_trip(db_session, trip.id)
    assert (fresh.status, fresh.estimated_arrival) == (TripStatus.SCHEDULED, None)
    assert fresh.updated_at == NOW
    assert sample("ft_trip_polls_total", outcome="no_data") == no_data_before + 1
    assert await audit_rows(db_session, event.id) == []
    assert await jobs_of(db_session, event.id) == []
    assert await trip_changed_of(db_session, event.id) == []


async def test_uid_change_is_updated_silently(db_session: AsyncSession, event: Event) -> None:
    trip = await provider_trip(db_session, event)
    provider = FakeProvider({"ref-1": trip_info(provider_ref="ref-new")})
    factory = shared_session_factory(db_session)

    assert await poll_due_trips(factory, provider, now=NOW) == 1

    fresh = await fresh_trip(db_session, trip.id)
    assert fresh.provider_ref == "ref-new"
    assert fresh.updated_at == NOW
    assert await audit_rows(db_session, event.id) == []
    assert await jobs_of(db_session, event.id) == []
    assert await trip_changed_of(db_session, event.id) == []
