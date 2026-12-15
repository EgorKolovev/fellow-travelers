"""Опрос сдвигает рейс, а воркер исключает несовместимого участника."""

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Application,
    ApplicationStatus,
    AuditAction,
    AuditReason,
)
from app.services.jobs import JobOutcome, process_next
from app.services.matching import match_application
from app.services.trips_provider import poll_due_trips
from tests.factories import make_application, make_event, make_trip, make_user
from tests.helpers.audit_replay import audit_rows
from tests.helpers.jobs import jobs_of, shared_session_factory
from tests.services.trip_polling.helpers import (
    ADMIN_TELEGRAM_ID,
    ARRIVAL,
    DEPARTURE,
    NOW,
    SHIFTED_ARRIVAL,
    FakeProvider,
    provider_trip,
    trip_info,
)


async def test_poll_shift_then_worker_excludes_changed_member(
    db_session: AsyncSession,
) -> None:
    admin = await make_user(db_session, telegram_id=ADMIN_TELEGRAM_ID)
    event = await make_event(db_session, admin_id=admin.id)
    poll_trip = await provider_trip(db_session, event)
    other_trip = await make_trip(
        db_session,
        event_id=event.id,
        scheduled_departure=DEPARTURE + timedelta(minutes=10),
        scheduled_arrival=ARRIVAL + timedelta(minutes=10),
    )
    changed = await make_application(db_session, event_id=event.id, trip_id=poll_trip.id)
    waiting = await make_application(db_session, event_id=event.id, trip_id=other_trip.id)
    assert await match_application(db_session, waiting) is not None

    provider = FakeProvider({"ref-1": trip_info(scheduled_arrival=SHIFTED_ARRIVAL)})
    assert await poll_due_trips(shared_session_factory(db_session), provider, now=NOW) == 1

    # опрос состав не пересчитывает: только задание, это дело воркера
    (job,) = await jobs_of(db_session, event.id)
    assert job.trip_id == poll_trip.id
    still = (
        await db_session.scalars(
            select(Application)
            .where(Application.event_id == event.id)
            .execution_options(populate_existing=True)
        )
    ).all()
    assert {app.status for app in still} == {ApplicationStatus.ASSIGNED}

    assert await process_next(shared_session_factory(db_session)) == JobOutcome.DONE
    assert await jobs_of(db_session, event.id) == []

    apps = (
        await db_session.scalars(
            select(Application)
            .where(Application.event_id == event.id)
            .execution_options(populate_existing=True)
        )
    ).all()
    assert {app.status for app in apps} == {ApplicationStatus.SEARCHING}
    assert all(app.transfer_id is None for app in apps)

    left = [
        row
        for row in await audit_rows(db_session, event.id)
        if row.action == AuditAction.TRANSFER_LEFT
        and row.reason == AuditReason.INCOMPATIBLE_AFTER_CHANGE
    ]
    assert len(left) == 1
    assert left[0].application_id == changed.id
    assert left[0].trip_id == poll_trip.id  # видно, какая правка рейса вызвала исключение
    assert left[0].job_id == job.id  # записи воркера помечены заданием
