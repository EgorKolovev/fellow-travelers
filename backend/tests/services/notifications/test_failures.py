"""process_next_notification: повторы и предел попыток при сбоях."""

import logging
from datetime import timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    JobStatus,
    Notification,
    NotifyKind,
)
from app.services import notifications as notifications_service
from app.services.jobs import MAX_ATTEMPTS
from app.services.notifications import enqueue_notification, process_next_notification
from tests.factories import (
    make_event,
    make_notification,
    make_user,
)
from tests.helpers.jobs import shared_session_factory
from tests.helpers.metrics import sample, total
from tests.services.notifications.helpers import (
    ADMIN_TELEGRAM_ID,
    SECRET,
    FakeBot,
    _fresh,
    notifications_of,
)

# ---------------------------------------------------------------- ошибка обработки


async def test_processing_failure_schedules_retry_and_counts_attempt(
    db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING)
    admin = await make_user(db_session, telegram_id=ADMIN_TELEGRAM_ID)
    event = await make_event(db_session, admin_id=admin.id)
    await enqueue_notification(db_session, event_id=event.id, kind=NotifyKind.TRANSFERS_CHANGED)
    await db_session.commit()
    retries = sample("ft_notifications_total", kind="transfers_changed", outcome="retry")
    sent = total("ft_notifications_sent_total")

    bot = FakeBot(fail_hard_for={ADMIN_TELEGRAM_ID})
    assert await process_next_notification(shared_session_factory(db_session), bot) is True

    (notification,) = await notifications_of(db_session, event.id)
    assert (notification.status, notification.attempts, notification.last_error) == (
        JobStatus.PENDING,
        1,
        "BoomError",
    )
    delay: object = await db_session.scalar(
        select(Notification.run_after - func.now()).where(Notification.id == notification.id)
    )
    assert isinstance(delay, timedelta)
    assert timedelta(seconds=5) <= delay < timedelta(seconds=10)  # retry_delay(0) = 5 секунд
    assert (
        sample("ft_notifications_total", kind="transfers_changed", outcome="retry") == retries + 1
    )
    assert total("ft_notifications_sent_total") == sent  # неудачная попытка ничего не доставила
    (record,) = [r for r in caplog.records if r.name == notifications_service.__name__]
    assert record.levelno == logging.WARNING
    assert (record.__dict__["kind"], record.__dict__["attempts"]) == ("transfers_changed", 1)
    assert record.__dict__["outcome"] == "retry"
    assert SECRET not in record.getMessage()


async def test_last_failure_marks_notification_failed_and_it_is_not_taken_again(
    db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING)
    admin = await make_user(db_session, telegram_id=ADMIN_TELEGRAM_ID)
    event = await make_event(db_session, admin_id=admin.id)
    notification = await make_notification(db_session, event_id=event.id, attempts=MAX_ATTEMPTS - 1)
    await db_session.commit()
    factory = shared_session_factory(db_session)
    bot = FakeBot(fail_hard_for={ADMIN_TELEGRAM_ID})
    failures = sample("ft_notifications_total", kind="transfers_changed", outcome="failed")

    assert await process_next_notification(factory, bot) is True

    stored = await _fresh(db_session, notification.id)
    assert (stored.status, stored.attempts, stored.last_error) == (
        JobStatus.FAILED,
        MAX_ATTEMPTS,
        "BoomError",
    )
    assert (
        sample("ft_notifications_total", kind="transfers_changed", outcome="failed") == failures + 1
    )
    (record,) = [r for r in caplog.records if r.name == notifications_service.__name__]
    assert record.levelno == logging.ERROR
    # failed не берётся: очередь пуста
    assert await process_next_notification(factory, bot) is False
