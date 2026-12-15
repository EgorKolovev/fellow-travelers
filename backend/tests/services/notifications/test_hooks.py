"""Постановка уведомлений из сценариев заявок и рейсов."""

from datetime import datetime, timedelta

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    JobKind,
    JobStatus,
    Notification,
    NotifyKind,
    Trip,
    User,
)
from app.schemas.application import MarksInput
from app.schemas.trip import TripUpdate
from app.services.applications import cancel_my_application, go_solo, set_my_marks
from app.services.audit import SYSTEM
from app.services.matching import match_application, reconcile_event
from app.services.trips import update_trip
from tests.factories import (
    make_event,
    make_trip,
    make_user,
)
from tests.helpers.jobs import jobs_of
from tests.services.notifications.helpers import (
    ADMIN_TELEGRAM_ID,
    BASE,
    _member_with_trip,
    _pair,
    notifications_of,
)

# ---------------------------------------------------------------- хуки постановки


async def test_go_solo_enqueues_one_pending_transfers_changed(db_session: AsyncSession) -> None:
    event, first, _ = await _pair(db_session)
    first_user = await db_session.get(User, first.user_id)
    assert first_user is not None

    await go_solo(db_session, event, first_user)

    (notification,) = await notifications_of(db_session, event.id)
    assert (notification.kind, notification.status, notification.trip_id) == (
        NotifyKind.TRANSFERS_CHANGED,
        JobStatus.PENDING,
        None,
    )


async def test_cancel_enqueues_one_pending_transfers_changed(db_session: AsyncSession) -> None:
    event, first, _ = await _pair(db_session)
    first_user = await db_session.get(User, first.user_id)
    assert first_user is not None

    await cancel_my_application(db_session, event, first_user)

    (notification,) = await notifications_of(db_session, event.id)
    assert (notification.kind, notification.status) == (
        NotifyKind.TRANSFERS_CHANGED,
        JobStatus.PENDING,
    )


async def test_last_departure_marks_transfer_departed_and_enqueues(
    db_session: AsyncSession,
) -> None:
    event, first, second = await _pair(db_session)
    first_user = await db_session.get(User, first.user_id)
    second_user = await db_session.get(User, second.user_id)
    assert first_user is not None
    assert second_user is not None
    marks = MarksInput(departed=True)

    await set_my_marks(db_session, event, first_user, marks)
    await set_my_marks(db_session, event, second_user, marks)

    # уведомление ровно одно: пока ехал только первый, состав ещё не изменился
    (notification,) = await notifications_of(db_session, event.id)
    assert notification.kind == NotifyKind.TRANSFERS_CHANGED


async def test_reconcile_with_two_changes_enqueues_one_notification(
    db_session: AsyncSession,
) -> None:
    """Несколько постановок одной транзакции пересчёта дают одну рассылку (Review Focus п.2).

    Две пары (вторая собирается после первой, набитой пассажирами, чтобы к ней не
    присоединились); в каждой сдвигаем рейс одного участника за пределы ожидания: два реальных
    выхода `leave_transfer` плюс пересборка — все постановки одной транзакции дедуплицируются
    в одну строку.
    """
    admin = await make_user(db_session, telegram_id=ADMIN_TELEGRAM_ID)
    event = await make_event(db_session, admin_id=admin.id)
    first = await _member_with_trip(db_session, event, 101, with_companion=True)
    second = await _member_with_trip(db_session, event, 102)
    assert await match_application(db_session, second) is not None  # пара first + second: 3 места
    third = await _member_with_trip(db_session, event, 103)
    fourth = await _member_with_trip(db_session, event, 104)
    assert await match_application(db_session, fourth) is not None  # пара third + fourth
    changed = []
    for application in (first, third):
        trip = await db_session.get(Trip, application.trip_id)
        assert trip is not None
        trip.estimated_arrival = BASE + timedelta(hours=3)  # ожидание 15 минут
        changed.append(trip.id)
    await db_session.flush()
    await db_session.execute(delete(Notification))

    await reconcile_event(db_session, event.id, changed_trip_ids=frozenset(changed))

    (notification,) = await notifications_of(db_session, event.id)
    assert notification.kind == NotifyKind.TRANSFERS_CHANGED


async def test_update_trip_with_shifted_arrival_enqueues_trip_changed(
    db_session: AsyncSession,
) -> None:
    admin = await make_user(db_session)
    event = await make_event(db_session, admin_id=admin.id)
    trip = await make_trip(db_session, event_id=event.id)

    await update_trip(
        db_session, trip, TripUpdate(estimated_arrival=datetime(2026, 11, 12, 9, 15)), SYSTEM
    )

    (notification,) = await notifications_of(db_session, event.id)
    assert (notification.kind, notification.status, notification.trip_id) == (
        NotifyKind.TRIP_CHANGED,
        JobStatus.PENDING,
        trip.id,
    )
    # в той же транзакции ставится и задание пересчёта трансферов
    (job,) = await jobs_of(db_session, event.id)
    assert (job.kind, job.status) == (JobKind.RECONCILE_TRIP, JobStatus.PENDING)


async def test_update_trip_without_arrival_change_enqueues_nothing(
    db_session: AsyncSession,
) -> None:
    admin = await make_user(db_session)
    event = await make_event(db_session, admin_id=admin.id)
    trip = await make_trip(db_session, event_id=event.id)

    await update_trip(db_session, trip, TripUpdate(number=f"  {trip.number.lower()} "), SYSTEM)

    assert await notifications_of(db_session, event.id) == []
