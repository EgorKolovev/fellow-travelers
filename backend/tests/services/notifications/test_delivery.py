"""process_next_notification: доставка, адресаты, блокировки и текст."""

import uuid
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.bot import texts
from app.models import (
    NotifyKind,
)
from app.services.notifications import enqueue_notification, process_next_notification
from app.timezones import to_local
from tests.factories import (
    get_location,
    make_event,
    make_membership,
    make_trip,
    make_user,
)
from tests.helpers.jobs import shared_session_factory
from tests.services.notifications.helpers import (
    ADMIN_TELEGRAM_ID,
    FakeBot,
    _member,
    notifications_of,
    sent_by_chat,
)

# ---------------------------------------------------------------- успешная рассылка


async def test_empty_queue_returns_false(db_session: AsyncSession) -> None:
    assert await process_next_notification(shared_session_factory(db_session), FakeBot()) is False


async def test_sends_to_members_and_to_non_member_admin(db_session: AsyncSession) -> None:
    admin = await make_user(db_session, telegram_id=ADMIN_TELEGRAM_ID)
    event = await make_event(db_session, admin_id=admin.id, title="Конференция")
    await _member(db_session, event, telegram_id=101)
    await _member(db_session, event, telegram_id=102)
    await enqueue_notification(db_session, event_id=event.id, kind=NotifyKind.TRANSFERS_CHANGED)
    await db_session.commit()

    bot = FakeBot()
    assert await process_next_notification(shared_session_factory(db_session), bot) is True

    sent = sent_by_chat(bot)
    assert set(sent) == {101, 102, ADMIN_TELEGRAM_ID}
    message = f"{event.title}\n{texts.NOTIFY_TRANSFERS_CHANGED}"
    assert all(text == message for text, _ in sent.values())
    member_urls = [url for chat_id in (101, 102) for url in [sent[chat_id][1]]]
    assert all(
        url is not None and url.endswith(f"startapp=event_{event.id}") for url in member_urls
    )
    admin_url = sent[ADMIN_TELEGRAM_ID][1]
    assert admin_url is not None
    assert admin_url.endswith(f"startapp=admin_{event.id}")
    # успех удаляет строку уведомления
    assert await notifications_of(db_session, event.id) == []


async def test_admin_who_is_member_receives_one_message_with_member_link(
    db_session: AsyncSession,
) -> None:
    admin = await make_user(db_session, telegram_id=ADMIN_TELEGRAM_ID)
    event = await make_event(db_session, admin_id=admin.id)
    await make_membership(db_session, event_id=event.id, user_id=admin.id)
    await enqueue_notification(db_session, event_id=event.id, kind=NotifyKind.TRANSFERS_CHANGED)
    await db_session.commit()

    bot = FakeBot()
    assert await process_next_notification(shared_session_factory(db_session), bot) is True

    assert len(bot.sent) == 1  # дедупликация адресатов по id: админ-участник получает одно
    (chat_id, _, url) = bot.sent[0]
    assert chat_id == ADMIN_TELEGRAM_ID
    assert url is not None
    assert url.endswith(f"startapp=event_{event.id}")


async def test_blocked_recipient_does_not_break_the_rest(db_session: AsyncSession) -> None:
    admin = await make_user(db_session, telegram_id=ADMIN_TELEGRAM_ID)
    event = await make_event(db_session, admin_id=admin.id)
    await _member(db_session, event, telegram_id=101)
    await _member(db_session, event, telegram_id=102)
    await enqueue_notification(db_session, event_id=event.id, kind=NotifyKind.TRANSFERS_CHANGED)
    await db_session.commit()

    bot = FakeBot(fail_for={102})
    assert await process_next_notification(shared_session_factory(db_session), bot) is True

    assert set(sent_by_chat(bot)) == {101, ADMIN_TELEGRAM_ID}
    assert await notifications_of(db_session, event.id) == []


async def test_trip_changed_of_deleted_trip_is_processed_without_sending(
    db_session: AsyncSession,
) -> None:
    event = await make_event(db_session)
    await enqueue_notification(
        db_session, event_id=event.id, kind=NotifyKind.TRIP_CHANGED, trip_id=uuid.uuid4()
    )
    await db_session.commit()

    bot = FakeBot()
    assert await process_next_notification(shared_session_factory(db_session), bot) is True

    assert bot.sent == []
    assert await notifications_of(db_session, event.id) == []


async def test_trip_changed_message_names_number_and_local_arrival(
    db_session: AsyncSession,
) -> None:
    admin = await make_user(db_session, telegram_id=ADMIN_TELEGRAM_ID)
    event = await make_event(db_session, admin_id=admin.id)
    arrival = datetime(2026, 11, 12, 6, 40, tzinfo=UTC)
    trip = await make_trip(db_session, event_id=event.id, estimated_arrival=arrival)
    await enqueue_notification(
        db_session, event_id=event.id, kind=NotifyKind.TRIP_CHANGED, trip_id=trip.id
    )
    await db_session.commit()

    bot = FakeBot()
    assert await process_next_notification(shared_session_factory(db_session), bot) is True

    airport = await get_location(db_session, "SVO")
    local = to_local(arrival, airport.timezone).strftime("%d.%m %H:%M")
    (chat_id, text, _) = bot.sent[0]
    assert chat_id == ADMIN_TELEGRAM_ID
    assert text == (
        f"{event.title}\n{texts.NOTIFY_TRIP_CHANGED.format(number=trip.number, arrival=local)}"
    )
