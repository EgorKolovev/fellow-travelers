"""Общие константы и хелперы тестов."""

import uuid
from datetime import UTC, datetime
from typing import Any

from aiogram.exceptions import TelegramForbiddenError
from aiogram.methods import SendMessage
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Application,
    Event,
    Notification,
    User,
)
from app.services.matching import match_application
from tests.factories import (
    make_application,
    make_event,
    make_membership,
    make_trip,
    make_user,
)

BASE = datetime(2026, 11, 12, 5, 5, tzinfo=UTC)
ADMIN_TELEGRAM_ID = 900
SECRET = "+79991234567 Ivan Ivanov"


class BoomError(Exception):
    """Сбой обработки: в `last_error` должно попасть только имя класса, не текст."""


FORBIDDEN = TelegramForbiddenError(
    method=SendMessage(chat_id=1, text="x"),
    message="Forbidden: bot was blocked by the user",
)


class FakeBot:
    """Фейк бота: запоминает отправки; отклоняет их только заданным chat_id.

    `fail_for` — TelegramForbiddenError («заблокировал бота»), не мешает остальным;
    `fail_hard_for` — любой другой сбой, который должен привести к повтору уведомления.
    """

    def __init__(
        self, fail_for: set[int] | None = None, fail_hard_for: set[int] | None = None
    ) -> None:
        self.sent: list[tuple[int, str, str | None]] = []
        self.fail_for = fail_for or set()
        self.fail_hard_for = fail_hard_for or set()

    async def send_message(self, chat_id: int, text: str, *, reply_markup: Any = None) -> object:
        if chat_id in self.fail_hard_for:
            raise BoomError(SECRET)
        if chat_id in self.fail_for:
            raise FORBIDDEN
        url = None
        if reply_markup is not None:
            url = reply_markup.inline_keyboard[0][0].url
        self.sent.append((chat_id, text, url))
        return object()


def sent_by_chat(bot: FakeBot) -> dict[int, tuple[str, str | None]]:
    """Отправки по chat_id: текст и адрес кнопки (ссылка t.me)."""
    return {chat_id: (text, url) for chat_id, text, url in bot.sent}


async def _fresh(session: AsyncSession, notification_id: uuid.UUID) -> Notification:
    stmt = (
        select(Notification)
        .where(Notification.id == notification_id)
        .execution_options(populate_existing=True)
    )
    return (await session.execute(stmt)).scalar_one()


async def notifications_of(session: AsyncSession, event_id: uuid.UUID) -> list[Notification]:
    """Уведомления группы, свежие из БД, от старых к новым."""
    stmt = (
        select(Notification)
        .where(Notification.event_id == event_id)
        .order_by(Notification.created_at, Notification.id)
        .execution_options(populate_existing=True)
    )
    return list((await session.scalars(stmt)).all())


async def _member(session: AsyncSession, event: Event, telegram_id: int) -> User:
    user = await make_user(session, telegram_id=telegram_id, first_name=f"User{telegram_id}")
    await make_membership(session, event_id=event.id, user_id=user.id)
    return user


async def _member_with_trip(
    session: AsyncSession, event: Event, telegram_id: int, *, with_companion: bool = False
) -> Application:
    """Член группы с заявкой на свой рейс (багаж 0): заготовка для сборки трансферов."""
    user = await _member(session, event, telegram_id)
    trip = await make_trip(session, event_id=event.id, scheduled_arrival=BASE)
    return await make_application(
        session,
        event_id=event.id,
        user_id=user.id,
        trip_id=trip.id,
        baggage_count=0,
        with_companion=with_companion,
    )


async def _pair(session: AsyncSession) -> tuple[Event, Application, Application]:
    """Двое в одном трансфере; уведомления от подбора убраны — тестируются хуки сценариев."""
    admin = await make_user(session, telegram_id=ADMIN_TELEGRAM_ID)
    event = await make_event(session, admin_id=admin.id)
    first = await _member_with_trip(session, event, telegram_id=101)
    second = await _member_with_trip(session, event, telegram_id=102)
    assert await match_application(session, second) is not None
    await session.execute(delete(Notification))
    return event, first, second
